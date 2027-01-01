# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recovery Reconciliation
"""Domain reconciliation for restored privacy and commerce authorities."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import closing
from datetime import datetime
from heapq import merge
from itertools import groupby
from operator import itemgetter
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from fluctara.commerce.delivery import CommerceDelivery, DeliveryError
from fluctara.commerce.store import CommerceStore
from fluctara.contracts.commerce_delivery import DeliveryTicketCreate
from fluctara.contracts.recovery import CheckState, RecoveryCheck, RecoveryPlan
from fluctara.privacy.rights import RIGHTS_SCHEMA_VERSION

DELETION_CHECK = "deletion_tombstone_reconciliation"

_TOMBSTONES = """
    SELECT tombstone_id, subject_ref, component_id, source_job_id,
           status, created_at, reconciled_at, reconciled_by
    FROM rights_tombstones
    ORDER BY tombstone_id
"""


def reconcile_recovery(
    plan: RecoveryPlan,
    database_targets: Mapping[str, str],
    resource_targets: Mapping[str, Path],
    *,
    recovery_key: bytes,
    rights_journal: Path | None = None,
) -> tuple[RecoveryCheck, ...]:
    """Check the isolated commerce canary and compare the restored and current erasures.

    Parameters
    ----------
    plan : RecoveryPlan
        Authenticated plan naming the restored rights database and recovery point.
    database_targets : Mapping[str, str]
        Isolated database URLs keyed by role.
    resource_targets : Mapping[str, Path]
        Restored resource trees keyed by role.
    recovery_key : bytes
        Key for the isolated commerce canary.
    rights_journal : Path | None
        Independently retained current rights journal. Without it the deletion check fails.

    Returns
    -------
    tuple[RecoveryCheck, ...]
        Deletion and commerce outcomes without account or tombstone identifiers.
    """
    commerce = _commerce_checks(plan, database_targets, resource_targets, recovery_key)
    deletion = _deletion_check(
        database_targets[plan.deletion_guard.database_role],
        rights_journal,
        plan.recovery_point_at,
    )
    return (deletion, *commerce)


def _ordered(rows: Iterable[Sequence[object]]) -> Iterator[tuple[str, tuple[object, ...]]]:
    """Reject duplicate or unordered identifiers before merging the two cursors."""
    previous = ""
    for row in rows:
        key = row[0]
        if not isinstance(key, str) or key <= previous:
            raise ValueError("invalid tombstone sequence")
        yield key, tuple(row)
        previous = key


def _settled(row: tuple[object, ...], recovery_point: datetime) -> bool:
    """Require a complete operator decision before the earliest state the plan promises."""
    if row[4] != "reconciled" or not all(isinstance(v, str) and v.strip() for v in row):
        return False
    try:
        created = datetime.fromisoformat(str(row[5]))
        settled = datetime.fromisoformat(str(row[6]))
    except ValueError:
        return False
    return (
        created.tzinfo is not None
        and settled.tzinfo is not None
        and created <= settled <= recovery_point
    )


def _disagreements(
    restored: Connection,
    journal: sqlite3.Connection,
    recovery_point: datetime,
) -> int:
    """Count each missing, changed or unsettled deletion once in bounded memory."""
    version = journal.execute(
        "SELECT version FROM rights_schema WHERE component='rights'"
    ).fetchone()
    if version != (RIGHTS_SCHEMA_VERSION,):
        raise ValueError("unsupported rights journal")
    query = text(_TOMBSTONES).execution_options(yield_per=256)
    with closing(journal.execute(_TOMBSTONES)) as current, restored.execute(query) as saved:
        identity = itemgetter(0)
        rows = merge(_ordered(current), _ordered(saved), key=identity)
        failures = 0
        for _, entries in groupby(rows, key=identity):
            pair = tuple(entries)
            if len(pair) != 2 or pair[0] != pair[1] or not _settled(pair[0][1], recovery_point):
                failures += 1
        return failures


def _deletion_check(
    database_target: str,
    rights_journal: Path | None,
    recovery_point: datetime,
) -> RecoveryCheck:
    """Read the independent SQLite authority without creating a file or opening it for writes."""
    failed = RecoveryCheck(name=DELETION_CHECK, state=CheckState.FAILED, count=0)
    if rights_journal is None:
        return failed
    try:
        path = rights_journal.resolve(strict=True)
        if not path.is_file() or path.stat().st_nlink != 1:
            return failed
        engine = create_engine(database_target, pool_pre_ping=True)
        try:
            with (
                engine.connect() as restored,
                closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as current,
            ):
                if restored.dialect.name == "sqlite" and path.samefile(
                    restored.exec_driver_sql("PRAGMA database_list").one()[2]
                ):
                    return failed
                current.execute("PRAGMA trusted_schema=OFF")
                current.execute("BEGIN")
                failures = _disagreements(restored, current, recovery_point)
        finally:
            engine.dispose()
    except OSError, SQLAlchemyError, sqlite3.Error, ValueError:
        return failed
    return RecoveryCheck(
        name=DELETION_CHECK,
        state=CheckState.FAILED if failures else CheckState.PASSED,
        count=failures,
    )


def _commerce_checks(
    plan: RecoveryPlan,
    database_targets: Mapping[str, str],
    resource_targets: Mapping[str, Path],
    recovery_key: bytes,
) -> tuple[RecoveryCheck, ...]:
    """Check entitlements, downloads and purchase exports for the restored canary."""
    canary = plan.commerce_canary
    database_target = database_targets[canary.database_role]
    asset_root = resource_targets[canary.asset_resource_role]
    token_key = hashlib.sha256(b"fluctara-recovery-commerce-v1\0" + recovery_key).digest()
    engine = create_engine(database_target, pool_pre_ping=True)
    try:
        with Session(engine) as session:
            store = CommerceStore(session, token_key=token_key)
            delivery = CommerceDelivery(
                session,
                store=store,
                token_key=token_key,
                asset_root=asset_root,
            )
            passports = delivery.list_assets(
                canary.merchant_id,
                canary.subject_user_id,
                canary.entitlement_id,
            )
            passport = next(
                (candidate for candidate in passports if candidate.asset_id == canary.asset_id),
                None,
            )
            if passport is None:
                return _failed_commerce_checks()
            issued = delivery.issue_ticket(
                canary.merchant_id,
                canary.subject_user_id,
                DeliveryTicketCreate(
                    idempotency_key="isolated-recovery-canary",
                    entitlement_id=canary.entitlement_id,
                    asset_id=canary.asset_id,
                ),
            )
            prepared = delivery.open_download(
                canary.merchant_id,
                canary.subject_user_id,
                issued.ticket.delivery_id,
                issued.token,
                None,
            )
            downloaded = hashlib.sha256()
            byte_count = 0
            for chunk in delivery.iter_bytes(prepared):
                downloaded.update(chunk)
                byte_count += len(chunk)
            purchase_export = delivery.purchase_export(
                canary.merchant_id,
                canary.subject_user_id,
            )
    except DeliveryError, SQLAlchemyError, ValidationError, ValueError:
        return _failed_commerce_checks()
    finally:
        engine.dispose()
    download_digest = downloaded.hexdigest()
    if byte_count != passport.byte_length or download_digest != passport.artifact_sha256:
        return _failed_commerce_checks()
    export_asset_count = len(purchase_export.export.assets)
    return (
        RecoveryCheck(
            name="entitlement_continuity",
            state=CheckState.PASSED,
            count=len(passports),
        ),
        RecoveryCheck(
            name="download_continuity",
            state=CheckState.PASSED,
            count=byte_count,
            digest=download_digest,
        ),
        RecoveryCheck(
            name="purchase_export_continuity",
            state=CheckState.PASSED,
            count=export_asset_count,
            digest=purchase_export.export_sha256,
        ),
    )


def _failed_commerce_checks() -> tuple[RecoveryCheck, ...]:
    """Mark all three commerce checks as failed with zero verified items."""
    return tuple(
        RecoveryCheck(name=name, state=CheckState.FAILED, count=0)
        for name in (
            "entitlement_continuity",
            "download_continuity",
            "purchase_export_continuity",
        )
    )


__all__ = ["DELETION_CHECK", "reconcile_recovery"]
