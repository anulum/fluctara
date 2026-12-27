# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recovery Drill CLI Tests
"""Real commerce backup-to-download, tombstone, key-loss, and rollback journeys."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sqlite3
import threading
from contextlib import closing
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from jsonschema import Draft202012Validator
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.cli import main
from fluctara.commerce.delivery import CommerceDelivery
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
    BundleFileKind,
    CommerceContinuityCanary,
    ConfigReference,
    ContinuityStep,
    DeletionGuard,
    FilesystemResourceSource,
    RecoveryPlan,
    ResourceClass,
    S3ResourceSource,
    SQLiteDatabaseSource,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import (
    Base,
    ProgrammeAssetRecord,
    ProgrammeSkuRecord,
    ProgrammeVersionStateRecord,
)
from fluctara.ops import recovery_restore
from fluctara.ops.recovery_restore import RecoveryDrillError, run_recovery_drill

MERCHANT = "merchant-main"
USER = "alice"
ASSET_ID = "asset-recovery-flac"
CONTENT = b"Fluctara recovery canary asset bytes."
DIGEST = hashlib.sha256(CONTENT).hexdigest()
RECOVERY_KEY = b"R" * 32
ROOT = Path(__file__).resolve().parents[2]


def _seed_commerce(
    path: Path,
    *,
    pending_tombstone: bool,
    include_rights_table: bool = True,
) -> str:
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
        store = CommerceStore(session, token_key=b"initial-commerce-test-key-32-byte")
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
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute(
                """
                CREATE TABLE rights_tombstones (
                    tombstone_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL
                )
                """
            )
            if pending_tombstone:
                connection.execute(
                    "INSERT INTO rights_tombstones VALUES (?, ?)",
                    ("tombstone-canary", "pending_restore_reconciliation"),
                )
    return entitlement_id


def _resource_sources(tmp_path: Path) -> tuple[FilesystemResourceSource, ...]:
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


def _plan(tmp_path: Path, entitlement_id: str) -> RecoveryPlan:
    return RecoveryPlan(
        schema_version="fluctara.recovery-plan.v1",
        plan_id="commerce-provider-exit-drill",
        recovery_point_at=datetime.now(UTC).replace(microsecond=0),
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


def _write_plan(path: Path, plan: RecoveryPlan) -> None:
    path.write_text(plan.model_dump_json(indent=2) + "\n")
    path.chmod(0o600)


def _create_bundle(plan: RecoveryPlan, root: Path) -> tuple[Path, Path]:
    plan_path = root / "recovery-plan.json"
    bundle = root / "bundle"
    _write_plan(plan_path, plan)
    assert (
        main(["ops", "recovery-bundle", "--plan", str(plan_path), "--bundle-root", str(bundle)])
        == 0
    )
    return plan_path, bundle / "recovery-manifest.json"


def _resign_manifest(path: Path, raw: dict[str, object]) -> None:
    rendered = (json.dumps(raw, sort_keys=True, separators=(",", ":")) + "\n").encode()
    auth_key = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=b"fluctara-recovery-manifest-auth-v1",
    ).derive(RECOVERY_KEY)
    signature = hmac.new(auth_key, rendered, hashlib.sha256).hexdigest()
    path.write_bytes(rendered)
    (path.parent / "recovery-manifest.hmac").write_text(signature + "\n")


@pytest.fixture(autouse=True)
def _keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "FLUCTARA_OFFLINE_RECOVERY_KEY",
        base64.b64encode(RECOVERY_KEY).decode(),
    )
    monkeypatch.delenv("FLUCTARA_PRIMARY_DATA_KEY", raising=False)


#: A drill directory whose name carries URL delimiters; Windows paths cannot hold ``?``.
DELIMITED_DRILL = "drill %3F#" + ("?" if os.name != "nt" else "")


@pytest.mark.parametrize("drill_name", ["drill", DELIMITED_DRILL], ids=["plain", "delimited"])
def test_cli_backup_verify_restore_delivery_report_and_rollback(
    tmp_path: Path, drill_name: str
) -> None:
    """Bundle, verify, drill, report and roll back; the drill root may carry URL delimiters.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable directory for the sources, bundle, drill and report.
    drill_name : str
        Name of the drill root. The delimited name proves the restored databases
        are reconciled at their real paths.
    """
    entitlement = _seed_commerce(tmp_path / "commerce.db", pending_tombstone=False)
    plan = _plan(tmp_path, entitlement)
    plan_path = tmp_path / "recovery-plan.json"
    bundle = tmp_path / "bundle"
    drill = tmp_path / drill_name
    report = tmp_path / "report.json"
    _write_plan(plan_path, plan)

    assert (
        main(["ops", "recovery-bundle", "--plan", str(plan_path), "--bundle-root", str(bundle)])
        == 0
    )
    manifest = bundle / "recovery-manifest.json"
    assert (
        main(["ops", "recovery-verify", "--plan", str(plan_path), "--manifest", str(manifest)]) == 0
    )
    assert (
        main(
            [
                "ops",
                "recovery-drill",
                "--plan",
                str(plan_path),
                "--manifest",
                str(manifest),
                "--drill-root",
                str(drill),
                "--report",
                str(report),
            ]
        )
        == 0
    )
    receipt = json.loads(report.read_text())
    schema = json.loads((ROOT / "schemas/fluctara.recovery.v1.schema.json").read_text())
    validator = Draft202012Validator(schema)
    validator.validate(json.loads(manifest.read_text()))
    validator.validate(receipt)
    assert receipt["passed"] is True
    assert {check["name"] for check in receipt["checks"]} >= {
        "bundle_authentication",
        "database_restore",
        "resource_restore",
        "deletion_tombstone_reconciliation",
        "entitlement_continuity",
        "download_continuity",
        "purchase_export_continuity",
        "recovery_time_objective",
    }
    assert all(item["state"] == "prepared_not_sent" for item in receipt["communications"])
    assert oct(report.stat().st_mode & 0o777) == "0o600"
    bundle_bytes = b"".join(path.read_bytes() for path in bundle.rglob("*") if path.is_file())
    assert CONTENT not in bundle_bytes
    assert base64.b64encode(RECOVERY_KEY) not in bundle_bytes
    assert main(["ops", "recovery-rollback", "--drill-root", str(drill)]) == 0
    assert not drill.exists()


def test_pending_deletion_tombstone_fails_closed_with_report(tmp_path: Path) -> None:
    entitlement = _seed_commerce(tmp_path / "commerce.db", pending_tombstone=True)
    plan = _plan(tmp_path, entitlement)
    plan_path = tmp_path / "recovery-plan.json"
    bundle = tmp_path / "bundle"
    drill = tmp_path / "drill"
    report = tmp_path / "report.json"
    _write_plan(plan_path, plan)
    assert (
        main(["ops", "recovery-bundle", "--plan", str(plan_path), "--bundle-root", str(bundle)])
        == 0
    )
    assert (
        main(
            [
                "ops",
                "recovery-drill",
                "--plan",
                str(plan_path),
                "--manifest",
                str(bundle / "recovery-manifest.json"),
                "--drill-root",
                str(drill),
                "--report",
                str(report),
            ]
        )
        == 1
    )
    receipt = json.loads(report.read_text())
    deletion = next(
        check for check in receipt["checks"] if check["name"] == "deletion_tombstone_reconciliation"
    )
    assert deletion == {
        "name": "deletion_tombstone_reconciliation",
        "state": "failed",
        "count": 1,
        "digest": None,
    }
    assert main(["ops", "recovery-rollback", "--drill-root", str(drill)]) == 0


def test_key_loss_requires_primary_absence_and_rollback_requires_marker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entitlement = _seed_commerce(tmp_path / "commerce.db", pending_tombstone=False)
    plan = _plan(tmp_path, entitlement)
    plan_path = tmp_path / "recovery-plan.json"
    bundle = tmp_path / "bundle"
    _write_plan(plan_path, plan)
    assert (
        main(["ops", "recovery-bundle", "--plan", str(plan_path), "--bundle-root", str(bundle)])
        == 0
    )
    monkeypatch.setenv("FLUCTARA_PRIMARY_DATA_KEY", "still-available")
    assert (
        main(
            [
                "ops",
                "recovery-drill",
                "--plan",
                str(plan_path),
                "--manifest",
                str(bundle / "recovery-manifest.json"),
                "--drill-root",
                str(tmp_path / "blocked-drill"),
                "--report",
                str(tmp_path / "blocked-report.json"),
            ]
        )
        == 1
    )
    unmarked = tmp_path / "unmarked"
    unmarked.mkdir()
    assert main(["ops", "recovery-rollback", "--drill-root", str(unmarked)]) == 1
    assert unmarked.exists()


@pytest.mark.parametrize("failure", ("missing-rights", "missing-asset", "corrupt-asset"))
def test_domain_reconciliation_failure_modes(tmp_path: Path, failure: str) -> None:
    entitlement = _seed_commerce(
        tmp_path / "commerce.db",
        pending_tombstone=False,
        include_rights_table=failure != "missing-rights",
    )
    plan = _plan(tmp_path, entitlement)
    if failure == "missing-asset":
        plan = plan.model_copy(
            update={
                "commerce_canary": plan.commerce_canary.model_copy(
                    update={"asset_id": "asset-not-present"}
                )
            }
        )
    elif failure == "corrupt-asset":
        asset_path = tmp_path / "source-object_masters" / DIGEST[:2] / DIGEST
        asset_path.write_bytes(b"corrupt but portable provider bytes")
    plan_path, manifest = _create_bundle(plan, tmp_path)
    report = tmp_path / "report.json"
    drill = tmp_path / "drill"
    assert (
        main(
            [
                "ops",
                "recovery-drill",
                "--plan",
                str(plan_path),
                "--manifest",
                str(manifest),
                "--drill-root",
                str(drill),
                "--report",
                str(report),
            ]
        )
        == 1
    )
    checks = {item["name"]: item["state"] for item in json.loads(report.read_text())["checks"]}
    if failure == "missing-rights":
        assert checks["deletion_tombstone_reconciliation"] == "failed"
        assert checks["download_continuity"] == "passed"
    else:
        assert checks["entitlement_continuity"] == "failed"
        assert checks["download_continuity"] == "failed"
        assert checks["purchase_export_continuity"] == "failed"


def test_download_digest_reconciliation_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entitlement = _seed_commerce(tmp_path / "commerce.db", pending_tombstone=False)
    plan = _plan(tmp_path, entitlement)
    _, manifest = _create_bundle(plan, tmp_path)

    def wrong_bytes(self: CommerceDelivery, delivery: object) -> object:
        yield b"wrong-restored-bytes"

    monkeypatch.setattr(CommerceDelivery, "iter_bytes", wrong_bytes)
    report = run_recovery_drill(plan, manifest, tmp_path / "drill")
    assert report.passed is False
    assert (
        next(check for check in report.checks if check.name == "download_continuity").state
        == "failed"
    )


def test_drill_rejects_tamper_plan_mismatch_existing_and_overlapping_roots(
    tmp_path: Path,
) -> None:
    entitlement = _seed_commerce(tmp_path / "commerce.db", pending_tombstone=False)
    plan = _plan(tmp_path, entitlement)
    _, manifest = _create_bundle(plan, tmp_path)
    with pytest.raises(RecoveryDrillError, match="does not match"):
        run_recovery_drill(
            plan.model_copy(update={"plan_id": "different-provider-exit"}),
            manifest,
            tmp_path / "mismatch",
        )
    existing = tmp_path / "existing-drill"
    existing.mkdir()
    with pytest.raises(RecoveryDrillError, match="already exists"):
        run_recovery_drill(plan, manifest, existing)
    with pytest.raises(RecoveryDrillError, match="must be separate"):
        run_recovery_drill(plan, manifest, manifest.parent / "nested-drill")
    original = manifest.read_bytes()
    manifest.write_bytes(original + b"tamper")
    with pytest.raises(RecoveryDrillError, match="metadata|authentication"):
        run_recovery_drill(plan, manifest, tmp_path / "tampered")


def test_drill_rejects_authenticated_duplicate_and_incomplete_targets(tmp_path: Path) -> None:
    entitlement = _seed_commerce(tmp_path / "commerce.db", pending_tombstone=False)
    plan = _plan(tmp_path, entitlement)
    _, manifest = _create_bundle(plan, tmp_path)
    raw = json.loads(manifest.read_text())
    raw["entries"][1]["relative_path"] = raw["entries"][0]["relative_path"]
    _resign_manifest(manifest, raw)
    with pytest.raises(RecoveryDrillError, match="duplicate target"):
        run_recovery_drill(plan, manifest, tmp_path / "duplicate-drill")

    second_root = tmp_path / "second"
    second_root.mkdir()
    second_db = second_root / "commerce.db"
    second_entitlement = _seed_commerce(second_db, pending_tombstone=False)
    second_plan = _plan(second_root, second_entitlement)
    _, second_manifest = _create_bundle(second_plan, second_root)
    second_raw = json.loads(second_manifest.read_text())
    second_raw["entries"] = [
        entry for entry in second_raw["entries"] if entry["role"] != "resource-user-export"
    ]
    _resign_manifest(second_manifest, second_raw)
    with pytest.raises(RecoveryDrillError, match="every planned source"):
        run_recovery_drill(second_plan, second_manifest, second_root / "incomplete-drill")


def test_drill_wraps_decryption_failure_and_rejects_naive_start(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entitlement = _seed_commerce(tmp_path / "commerce.db", pending_tombstone=False)
    plan = _plan(tmp_path, entitlement)
    _, manifest = _create_bundle(plan, tmp_path)
    with pytest.raises(RecoveryDrillError, match="UTC offset"):
        run_recovery_drill(plan, manifest, tmp_path / "naive", now=datetime(2026, 8, 27))

    def fail_decryption(*args: object, **kwargs: object) -> None:
        from fluctara.ops.recovery_bundle import RecoveryBundleError

        raise RecoveryBundleError("injected authenticated decryption failure")

    monkeypatch.setattr(recovery_restore, "decrypt_bundle_entry", fail_decryption)
    with pytest.raises(RecoveryDrillError, match="isolated recovery execution"):
        run_recovery_drill(plan, manifest, tmp_path / "decrypt-failure")


def test_drill_rejects_failed_sqlite_integrity_and_database_kind_drift(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entitlement = _seed_commerce(tmp_path / "commerce.db", pending_tombstone=False)
    plan = _plan(tmp_path, entitlement)
    _, manifest_path = _create_bundle(plan, tmp_path)
    from fluctara.ops.sqlite_backup import sqlite_integrity_check

    monkeypatch.setattr(
        "fluctara.ops.recovery_restore.sqlite_integrity_check",
        lambda path: "corrupt",
    )
    with pytest.raises(RecoveryDrillError, match="integrity"):
        run_recovery_drill(plan, manifest_path, tmp_path / "integrity-failure")

    monkeypatch.setattr(
        "fluctara.ops.recovery_restore.sqlite_integrity_check",
        sqlite_integrity_check,
    )
    from fluctara.ops.recovery_bundle import verify_recovery_bundle

    manifest = verify_recovery_bundle(
        manifest_path,
        recovery_key_env=plan.recovery_key_env,
    )
    forged_entry = manifest.entries[0].model_copy(
        update={"file_kind": BundleFileKind.POSTGRES_ARCHIVE}
    )
    forged_manifest = manifest.model_copy(update={"entries": (forged_entry, *manifest.entries[1:])})
    monkeypatch.setattr(
        recovery_restore, "verify_recovery_bundle", lambda *args, **kwargs: forged_manifest
    )

    def materialise_archive(
        root: Path,
        entry: object,
        destination: Path,
        *,
        recovery_key: bytes,
    ) -> None:
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        destination.write_bytes(b"authenticated test archive")

    monkeypatch.setattr(recovery_restore, "decrypt_bundle_entry", materialise_archive)
    with pytest.raises(RecoveryDrillError, match="no matching plan source"):
        run_recovery_drill(plan, manifest_path, tmp_path / "kind-drift")


def test_rto_failure_is_reported_without_hiding_other_checks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entitlement = _seed_commerce(tmp_path / "commerce.db", pending_tombstone=False)
    plan = _plan(tmp_path, entitlement)
    _, manifest = _create_bundle(plan, tmp_path)
    ticks = iter((0, (plan.maximum_rto_seconds + 1) * 1_000_000_000))
    monkeypatch.setattr(
        "fluctara.ops.recovery_restore.time.monotonic_ns",
        lambda: next(ticks),
    )
    report = run_recovery_drill(plan, manifest, tmp_path / "slow-drill")
    assert report.passed is False
    timing = next(check for check in report.checks if check.name == "recovery_time_objective")
    assert timing.state == "failed"


def test_rollback_rejects_invalid_unreadable_and_bundle_markers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalid = tmp_path / "invalid"
    invalid.mkdir()
    marker = invalid / ".fluctara-recovery-drill"
    marker.write_text("wrong\n")
    assert main(["ops", "recovery-rollback", "--drill-root", str(invalid)]) == 1

    unreadable = tmp_path / "unreadable"
    unreadable.mkdir()
    unreadable_marker = unreadable / ".fluctara-recovery-drill"
    unreadable_marker.write_text("fluctara.recovery-report.v1\n")
    original_read_text = Path.read_text

    def unreadable_marker_only(
        path: Path,
        encoding: str | None = None,
        errors: str | None = None,
    ) -> str:
        if path == unreadable_marker:
            raise OSError("injected unreadable marker")
        return original_read_text(path, encoding, errors)

    monkeypatch.setattr(Path, "read_text", unreadable_marker_only)
    assert main(["ops", "recovery-rollback", "--drill-root", str(unreadable)]) == 1
    monkeypatch.setattr(Path, "read_text", original_read_text)

    disguised = tmp_path / "disguised"
    disguised.mkdir()
    (disguised / ".fluctara-recovery-drill").write_text("fluctara.recovery-report.v1\n")
    (disguised / ".fluctara-recovery-bundle").write_text("fluctara.recovery-manifest.v1\n")
    assert main(["ops", "recovery-rollback", "--drill-root", str(disguised)]) == 1

    rollback_failure = tmp_path / "rollback-failure"
    rollback_failure.mkdir()
    (rollback_failure / ".fluctara-recovery-drill").write_text("fluctara.recovery-report.v1\n")

    def fail_rollback(path: Path) -> None:
        raise OSError("injected rollback failure")

    monkeypatch.setattr("fluctara.ops.recovery_restore.shutil.rmtree", fail_rollback)
    assert main(["ops", "recovery-rollback", "--drill-root", str(rollback_failure)]) == 1
    assert rollback_failure.exists()


def _postgres_adapter_plan(
    tmp_path: Path,
    entitlement: str,
    dump_tool: Path,
    restore_tool: Path,
) -> RecoveryPlan:
    plan = _plan(tmp_path, entitlement)
    database = {
        "kind": "postgres_custom",
        "role": "commerce",
        "source_url_env": "FLUCTARA_SOURCE_PG_URL",
        "restore_url_env": "FLUCTARA_RESTORE_PG_URL",
        "dump_executable": str(dump_tool),
        "restore_executable": str(restore_tool),
    }
    return RecoveryPlan.model_validate({**plan.model_dump(), "databases": (database,)})


def _write_database_adapter_tools(
    tmp_path: Path, *, restore_mode: str = "pass"
) -> tuple[Path, Path]:
    dump_tool = tmp_path / "portable-pg-dump"
    dump_tool.write_text(
        "#!/usr/bin/env python3\n"
        "import os, pathlib, shutil, sys, urllib.parse\n"
        "assert os.environ['PGDATABASE'] not in ' '.join(sys.argv)\n"
        "url = os.environ['PGDATABASE'].removeprefix('sqlite:///')\n"
        "source = pathlib.Path(urllib.parse.unquote(url))\n"
        "argument = next(x for x in sys.argv if x.startswith('--file='))\n"
        "target = pathlib.Path(argument.split('=', 1)[1])\n"
        "shutil.copyfile(source, target)\n"
    )
    dump_tool.chmod(0o700)
    restore_tool = tmp_path / "portable-pg-restore"
    restore_tool.write_text(
        "#!/usr/bin/env python3\n"
        "import os, pathlib, shutil, sys, urllib.parse\n"
        f"mode = {restore_mode!r}\n"
        "if '--list' in sys.argv:\n"
        "    print('portable database archive') if mode != 'list-fail' else None\n"
        "    raise SystemExit(4 if mode == 'list-fail' else 0)\n"
        "if mode == 'restore-fail': raise SystemExit(5)\n"
        "assert os.environ['PGDATABASE'] not in ' '.join(sys.argv)\n"
        "source = pathlib.Path(sys.argv[-1])\n"
        "url = os.environ['PGDATABASE'].removeprefix('sqlite:///')\n"
        "target = pathlib.Path(urllib.parse.unquote(url))\n"
        "shutil.copyfile(source, target)\n"
    )
    restore_tool.chmod(0o700)
    return dump_tool, restore_tool


def test_postgres_custom_adapter_runs_complete_provider_exit_drill(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "commerce.db"
    entitlement = _seed_commerce(source, pending_tombstone=False)
    dump_tool, restore_tool = _write_database_adapter_tools(tmp_path)
    target = tmp_path / "restored-postgres-compatible.db"
    monkeypatch.setenv("FLUCTARA_SOURCE_PG_URL", sqlite_url_for_path(source))
    monkeypatch.setenv("FLUCTARA_RESTORE_PG_URL", sqlite_url_for_path(target))
    plan = _postgres_adapter_plan(tmp_path, entitlement, dump_tool, restore_tool)
    _, manifest = _create_bundle(plan, tmp_path)
    report = run_recovery_drill(plan, manifest, tmp_path / "drill")
    assert report.passed is True
    assert target.is_file()


@pytest.mark.parametrize("failure", ("missing-url", "list-fail", "restore-fail"))
def test_postgres_custom_restore_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    source = tmp_path / "commerce.db"
    entitlement = _seed_commerce(source, pending_tombstone=False)
    mode = failure if failure != "missing-url" else "pass"
    dump_tool, restore_tool = _write_database_adapter_tools(tmp_path, restore_mode=mode)
    monkeypatch.setenv("FLUCTARA_SOURCE_PG_URL", sqlite_url_for_path(source))
    if failure != "missing-url":
        monkeypatch.setenv(
            "FLUCTARA_RESTORE_PG_URL",
            sqlite_url_for_path(tmp_path / "restore-target.db"),
        )
    plan = _postgres_adapter_plan(tmp_path, entitlement, dump_tool, restore_tool)
    _, manifest = _create_bundle(plan, tmp_path)
    with pytest.raises(RecoveryDrillError, match="PostgreSQL"):
        run_recovery_drill(plan, manifest, tmp_path / "drill")


class _S3OriginHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_HEAD(self) -> None:
        if self.path != f"/private-media/masters/{DIGEST[:2]}/{DIGEST}":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(CONTENT)))
        self.send_header("Content-Type", "audio/flac")
        self.send_header("x-amz-meta-sha256", DIGEST)
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path == "/private-media" and query.get("list-type") == ["2"]:
            key = f"masters/{DIGEST[:2]}/{DIGEST}"
            payload = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                "<Name>private-media</Name><Prefix>masters/</Prefix><KeyCount>1</KeyCount>"
                "<MaxKeys>1000</MaxKeys><IsTruncated>false</IsTruncated><Contents>"
                f"<Key>{key}</Key><LastModified>2026-08-27T21:00:00.000Z</LastModified>"
                f'<ETag>"{DIGEST}"</ETag><Size>{len(CONTENT)}</Size>'
                "<StorageClass>STANDARD</StorageClass></Contents></ListBucketResult>"
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/xml")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if parsed.path == f"/private-media/masters/{DIGEST[:2]}/{DIGEST}":
            self.send_response(200)
            self.send_header("Content-Type", "audio/flac")
            self.send_header("Content-Length", str(len(CONTENT)))
            self.send_header("x-amz-meta-sha256", DIGEST)
            self.end_headers()
            self.wfile.write(CONTENT)
            return
        self.send_error(404)

    def log_message(self, format: str, *args: object) -> None:
        return


def test_real_s3_compatible_export_restores_entitled_download(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "commerce.db"
    entitlement = _seed_commerce(source, pending_tombstone=False)
    plan = _plan(tmp_path, entitlement)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _S3OriginHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv("FLUCTARA_S3_ACCESS_KEY", "local-access")
        monkeypatch.setenv("FLUCTARA_S3_SECRET_KEY", "local-secret")
        resources = list(plan.resources)
        resources[0] = S3ResourceSource(
            kind="s3_compatible",
            role="resource-object-masters",
            resource_class=ResourceClass.OBJECT_MASTERS,
            endpoint_url=f"http://127.0.0.1:{server.server_port}",
            region="local-test",
            bucket="private-media",
            prefix="masters",
            access_key_env="FLUCTARA_S3_ACCESS_KEY",
            secret_key_env="FLUCTARA_S3_SECRET_KEY",
        )
        s3_plan = RecoveryPlan.model_validate({**plan.model_dump(), "resources": resources})
        _, manifest = _create_bundle(s3_plan, tmp_path)
        report = run_recovery_drill(s3_plan, manifest, tmp_path / "drill")
        assert report.passed is True
        download = next(check for check in report.checks if check.name == "download_continuity")
        assert download.digest == DIGEST
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)


def test_recovery_verify_cli_refuses_mismatched_plan_digest(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """recovery-verify fails closed when the supplied plan digest differs from the manifest."""
    source = tmp_path / "commerce.db"
    entitlement = _seed_commerce(source, pending_tombstone=False)
    plan = _plan(tmp_path, entitlement)
    _, manifest = _create_bundle(plan, tmp_path)
    other_plan = plan.model_copy(update={"plan_id": "different-recovery-plan"})
    other_plan_path = tmp_path / "other-plan.json"
    _write_plan(other_plan_path, other_plan)
    capsys.readouterr()

    ret = main(
        ["ops", "recovery-verify", "--plan", str(other_plan_path), "--manifest", str(manifest)]
    )
    assert ret == 1
    assert "recovery plan does not match the authenticated manifest" in capsys.readouterr().err
