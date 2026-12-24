# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recovery Reconciliation
"""Domain reconciliation for restored privacy and commerce authorities."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Mapping
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from fluctara.commerce.delivery import CommerceDelivery, DeliveryError
from fluctara.commerce.store import CommerceStore
from fluctara.contracts.commerce_delivery import DeliveryTicketCreate
from fluctara.contracts.recovery import CheckState, RecoveryCheck, RecoveryPlan


def reconcile_recovery(
    plan: RecoveryPlan,
    database_targets: Mapping[str, str],
    resource_targets: Mapping[str, Path],
    *,
    recovery_key: bytes,
) -> tuple[RecoveryCheck, ...]:
    """Prove deletion safety, entitlement custody, export, and byte delivery."""
    deletion = _deletion_check(database_targets[plan.deletion_guard.database_role])
    commerce = _commerce_checks(plan, database_targets, resource_targets, recovery_key)
    return (deletion, *commerce)


def _deletion_check(database_target: str) -> RecoveryCheck:
    """Fail if any deletion tombstone awaits reconciliation or the query fails."""
    try:
        engine = create_engine(database_target, pool_pre_ping=True)
        try:
            with engine.connect() as connection:
                pending: int = connection.execute(
                    text(
                        "SELECT COUNT(*) FROM rights_tombstones "
                        "WHERE status='pending_restore_reconciliation'"
                    )
                ).scalar_one()
        finally:
            engine.dispose()
    except SQLAlchemyError, sqlite3.Error:
        return RecoveryCheck(
            name="deletion_tombstone_reconciliation",
            state=CheckState.FAILED,
            count=0,
        )
    pending_count = int(pending)
    return RecoveryCheck(
        name="deletion_tombstone_reconciliation",
        state=CheckState.PASSED if pending_count == 0 else CheckState.FAILED,
        count=pending_count,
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


__all__ = ["reconcile_recovery"]
