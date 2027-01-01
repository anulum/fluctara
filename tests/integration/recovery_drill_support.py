# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recovery drill test sources
"""Build isolated commerce, rights, resource and plan inputs for recovery drills."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from fluctara.cli import main
from fluctara.commerce.store import CommerceStore
from fluctara.contracts.commerce import (
    OrderCreate,
    PaymentAttemptCreate,
    PaymentEventApply,
    PaymentState,
)
from fluctara.contracts.programme_catalogue import (
    AssetRole,
    ProgrammeAsset,
    ProgrammeSku,
    TaxBehaviour,
)
from fluctara.contracts.recovery import (
    CommerceContinuityCanary,
    ConfigReference,
    ContinuityStep,
    DeletionGuard,
    FilesystemResourceSource,
    PostgreSQLDatabaseSource,
    RecoveryPlan,
    ResourceClass,
    SQLiteDatabaseSource,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import (
    Base,
    ProgrammeAssetRecord,
    ProgrammeSkuRecord,
    ProgrammeVersionStateRecord,
)
from fluctara.privacy.rights import RightsJobStore

MERCHANT = "merchant-main"
USER = "alice"
ASSET_ID = "asset-recovery-flac"
CONTENT = b"Fluctara recovery canary asset bytes."
DIGEST = hashlib.sha256(CONTENT).hexdigest()


@contextmanager
def recovery_environment() -> Iterator[bytes]:
    """Isolate the drill configuration and restore the original values on every exit.

    Yields
    ------
    bytes
        This drill's offline recovery key.
    """
    settings = (
        "FLUCTARA_OFFLINE_RECOVERY_KEY",
        "FLUCTARA_PRIMARY_DATA_KEY",
        "FLUCTARA_SOURCE_PG_URL",
        "FLUCTARA_RESTORE_PG_URL",
        "PGPORT",
        "PGHOSTADDR",
        "PGSERVICE",
    )
    previous = {name: os.environ.get(name) for name in settings}
    key = secrets.token_bytes(32)
    try:
        for name in settings:
            os.environ.pop(name, None)
        os.environ["FLUCTARA_OFFLINE_RECOVERY_KEY"] = base64.b64encode(key).decode()
        yield key
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def seed_commerce(
    path: Path,
    *,
    pending_tombstone: bool,
    include_rights_table: bool = True,
) -> str:
    """Create a captured order with a real entitlement and optional rights journal.

    Parameters
    ----------
    path : Path
        Disposable SQLite database.
    pending_tombstone : bool
        Record a pending erasure when the journal is present.
    include_rights_table : bool
        Initialise the rights store in this database.

    Returns
    -------
    str
        Entitlement identifier for the commerce canary.
    """
    now = datetime.now(UTC).replace(microsecond=0)
    engine = create_engine(sqlite_url_for_path(path))
    Base.metadata.create_all(engine)
    sku = ProgrammeSku(
        sku_id="sku-recovery-chf",
        programme_id="programme-recovery",
        version="1.0.0",
        currency="CHF",
        unit_amount_minor=4900,
        tax_behaviour=TaxBehaviour.INCLUSIVE,
        created_at=now,
    )
    asset = ProgrammeAsset(
        asset_id=ASSET_ID,
        programme_id=sku.programme_id,
        version=sku.version,
        role=AssetRole.SOURCE_MASTER,
        artifact_sha256=DIGEST,
        media_type="audio/flac",
        byte_length=len(CONTENT),
        created_at=now,
    )
    with Session(engine) as session:
        session.add_all(
            (
                ProgrammeSkuRecord(
                    owner_id=MERCHANT,
                    sku_id=sku.sku_id,
                    programme_id=sku.programme_id,
                    version=sku.version,
                    sku_json=sku.model_dump_json(),
                    created_at=now,
                ),
                ProgrammeVersionStateRecord(
                    owner_id=MERCHANT,
                    programme_id=sku.programme_id,
                    version=sku.version,
                    state_revision=1,
                    lifecycle="active",
                    reason="isolated recovery canary",
                    changed_at=now,
                ),
                ProgrammeAssetRecord(
                    owner_id=MERCHANT,
                    asset_id=asset.asset_id,
                    programme_id=asset.programme_id,
                    version=asset.version,
                    asset_json=asset.model_dump_json(),
                    artifact_sha256=asset.artifact_sha256,
                    created_at=now,
                ),
            )
        )
        session.commit()
        store = CommerceStore(session, token_key=secrets.token_bytes(32))
        order = store.create_order(
            MERCHANT,
            USER,
            OrderCreate(idempotency_key="recovery-order", sku_id=sku.sku_id),
        ).order
        view = store.create_payment_attempt(
            MERCHANT,
            "operator",
            order.order_id,
            PaymentAttemptCreate(
                idempotency_key="recovery-attempt",
                attempt_id="attempt-recovery",
            ),
        )
        for sequence, state in ((1, PaymentState.PENDING), (2, PaymentState.CAPTURED)):
            view = store.apply_payment_event(
                MERCHANT,
                "operator",
                order.order_id,
                "attempt-recovery",
                PaymentEventApply(
                    event_id=f"recovery-event-{sequence}",
                    provider_sequence=sequence,
                    target=state,
                    occurred_at=now + timedelta(seconds=sequence),
                    reason_code=f"test.{state.value}",
                ),
            )
        entitlement_id = view.entitlements[0].entitlement_id
    engine.dispose()
    if include_rights_table:
        with closing(RightsJobStore(str(path), hmac_key=secrets.token_bytes(32))) as rights:
            if pending_tombstone:
                rights.add_tombstone("deleted-account", "CMP-BACKUP", "erase-before-backup")
    return entitlement_id


def _resource_sources(tmp_path: Path) -> tuple[FilesystemResourceSource, ...]:
    """Populate all required resource classes and the canary's downloadable asset."""
    sources = []
    for resource_class in ResourceClass:
        root = tmp_path / f"source-{resource_class.value}"
        root.mkdir()
        if resource_class is ResourceClass.OBJECT_MASTERS:
            asset = root / DIGEST[:2] / DIGEST
            asset.parent.mkdir()
            asset.write_bytes(CONTENT)
        else:
            (root / f"{resource_class.value}.json").write_text(
                json.dumps({"class": resource_class.value}) + "\n"
            )
        sources.append(
            FilesystemResourceSource(
                kind="filesystem",
                role=f"resource-{resource_class.value.replace('_', '-')}",
                resource_class=resource_class,
                source_path=str(root),
            )
        )
    return tuple(sources)


def make_plan(tmp_path: Path, entitlement_id: str) -> RecoveryPlan:
    """Describe a fresh recovery point for the entitlement and its resources.

    Parameters
    ----------
    tmp_path : Path
        Parent of the commerce database and source trees.
    entitlement_id : str
        Entitlement whose delivery the drill must exercise.

    Returns
    -------
    RecoveryPlan
        Validated recovery plan for the isolated sources.
    """
    return RecoveryPlan(
        schema_version="fluctara.recovery-plan.v1",
        plan_id="commerce-provider-exit-drill",
        recovery_point_at=datetime.now(UTC),
        maximum_rpo_seconds=300,
        maximum_rto_seconds=60,
        primary_key_env="FLUCTARA_PRIMARY_DATA_KEY",
        recovery_key_env="FLUCTARA_OFFLINE_RECOVERY_KEY",
        databases=(
            SQLiteDatabaseSource(
                kind="sqlite_online",
                role="commerce",
                source_path=str(tmp_path / "commerce.db"),
            ),
        ),
        resources=_resource_sources(tmp_path),
        config_references=(
            ConfigReference(environment_name="FLUCTARA_DB_URL", purpose="database-runtime"),
            ConfigReference(
                environment_name="FLUCTARA_COMMERCE_ASSET_ROOT",
                purpose="asset-custody",
            ),
        ),
        commerce_canary=CommerceContinuityCanary(
            database_role="commerce",
            asset_resource_role="resource-object-masters",
            merchant_id=MERCHANT,
            subject_user_id=USER,
            entitlement_id=entitlement_id,
            asset_id=ASSET_ID,
        ),
        deletion_guard=DeletionGuard(database_role="commerce"),
        continuity_steps=(
            ContinuityStep(stage="incident-open", audience="operators", channel_reference="ops"),
            ContinuityStep(
                stage="restore-ready",
                audience="customers",
                channel_reference="status-page",
            ),
            ContinuityStep(
                stage="incident-close",
                audience="reviewers",
                channel_reference="reliability-ledger",
            ),
        ),
    )


def write_plan(path: Path, plan: RecoveryPlan) -> None:
    """Write the private plan for the CLI.

    Parameters
    ----------
    path : Path
        Plan destination.
    plan : RecoveryPlan
        Source plan for the bundle and drill.
    """
    path.write_text(plan.model_dump_json(indent=2) + "\n")
    path.chmod(0o600)


def create_bundle(plan: RecoveryPlan, root: Path) -> tuple[Path, Path]:
    """Create an authenticated bundle through the operator CLI.

    Parameters
    ----------
    plan : RecoveryPlan
        Private plan describing the recovery point.
    root : Path
        Fresh parent directory for the plan and bundle.

    Returns
    -------
    tuple[Path, Path]
        Plan and manifest paths for verification or restoration.
    """
    plan_path = root / "recovery-plan.json"
    bundle = root / "bundle"
    write_plan(plan_path, plan)
    assert (
        main(["ops", "recovery-bundle", "--plan", str(plan_path), "--bundle-root", str(bundle)])
        == 0
    )
    return plan_path, bundle / "recovery-manifest.json"


def seed_postgres_rights(source: Engine, journal: Path) -> int:
    """Copy more than one cursor batch of settled decisions to a PostgreSQL source.

    Parameters
    ----------
    source : Engine
        Disposable PostgreSQL database to archive.
    journal : Path
        Current SQLite rights journal outside the bundle.

    Returns
    -------
    int
        Number of decisions expected in the restored database.
    """
    total = 257
    with closing(RightsJobStore(str(journal), hmac_key=secrets.token_bytes(32))) as rights:
        for i in range(total):
            rights.add_tombstone("former-user", "CMP-BACKUP", f"earlier-erasure-{i}")
        settled = rights.reconcile_tombstones("former-user", authority_code="operator.first")
        assert settled == total
    with closing(sqlite3.connect(journal)) as db:
        db.row_factory = sqlite3.Row
        rows = [dict(row) for row in db.execute("SELECT * FROM rights_tombstones")]
    with source.begin() as connection:
        connection.exec_driver_sql(
            """CREATE TABLE rights_tombstones (
                tombstone_id TEXT PRIMARY KEY, subject_ref TEXT NOT NULL,
                component_id TEXT NOT NULL, source_job_id TEXT NOT NULL,
                status TEXT NOT NULL, created_at TEXT NOT NULL,
                reconciled_at TEXT, reconciled_by TEXT
            )"""
        )
        connection.execute(
            text(
                """INSERT INTO rights_tombstones VALUES (
                    :tombstone_id, :subject_ref, :component_id, :source_job_id, :status,
                    :created_at, :reconciled_at, :reconciled_by
                )"""
            ),
            rows,
        )
    return total


def make_postgres_plan(tmp_path: Path) -> RecoveryPlan:
    """Select the real PostgreSQL client programs for the rights archive.

    Parameters
    ----------
    tmp_path : Path
        Disposable root for the commerce source and the plan.

    Returns
    -------
    RecoveryPlan
        A SQLite commerce canary plus a PostgreSQL deletion guard.
    """
    pg_dump = shutil.which("pg_dump")
    pg_restore = shutil.which("pg_restore")
    assert pg_dump and pg_restore, "PostgreSQL client tools are required for the live drill"
    entitlement = seed_commerce(
        tmp_path / "commerce.db", pending_tombstone=False, include_rights_table=False
    )
    plan = make_plan(tmp_path, entitlement)
    rights = PostgreSQLDatabaseSource(
        kind="postgres_custom",
        role="rights",
        source_url_env="FLUCTARA_SOURCE_PG_URL",
        restore_url_env="FLUCTARA_RESTORE_PG_URL",
        dump_executable=pg_dump,
        restore_executable=pg_restore,
    )
    return plan.model_copy(
        update={
            "databases": (*plan.databases, rights),
            "deletion_guard": DeletionGuard(database_role=rights.role),
        }
    )
