# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Independent erasure checks during a recovery drill
"""Exercise erasures across the recovery point using disposable stores and real bundles."""

from __future__ import annotations

import os
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fluctara.cli import main
from fluctara.contracts.recovery import (
    CheckState,
    DeletionGuard,
    PostgreSQLDatabaseSource,
    RecoveryCheck,
    RecoveryReport,
    SQLiteDatabaseSource,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.ops.recovery_reconciliation import reconcile_recovery
from fluctara.ops.recovery_restore import run_recovery_drill
from fluctara.platform.store import UserStore
from fluctara.privacy.adapters import BackupTombstoneAdapter, SQLiteAuthRightsAdapter
from fluctara.privacy.rights import RightsJobStore, RightsOperation
from tests.integration.recovery_drill_support import (
    create_bundle,
    make_plan,
    recovery_environment,
    seed_commerce,
    write_plan,
)

DELETION = "deletion_tombstone_reconciliation"


@pytest.fixture(autouse=True)
def offline_key() -> Iterator[bytes]:
    """Give each drill a unique offline key and no primary key."""
    with recovery_environment() as key:
        yield key


def _check(report: RecoveryReport) -> RecoveryCheck:
    """Find the sole deletion verdict without relying on the order of other checks."""
    (check,) = (item for item in report.checks if item.name == DELETION)
    return check


def test_an_erasure_after_the_backup_blocks_the_old_account(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Block an old account after a settled erasure and accept the fresh backup without it."""
    auth = tmp_path / "accounts.db"
    journal = tmp_path / "rights %3F#.db"
    entitlement = seed_commerce(
        tmp_path / "commerce.db", pending_tombstone=False, include_rights_table=False
    )
    plan = make_plan(tmp_path, entitlement)
    sources = (
        *plan.databases,
        SQLiteDatabaseSource(kind="sqlite_online", role="accounts", source_path=str(auth)),
        SQLiteDatabaseSource(kind="sqlite_online", role="rights", source_path=str(journal)),
    )
    plan = plan.model_copy(
        update={"databases": sources, "deletion_guard": DeletionGuard(database_role="rights")}
    )
    with (
        closing(UserStore(db_path=auth)) as accounts,
        closing(RightsJobStore(str(journal), hmac_key=secrets.token_bytes(32))) as rights,
    ):
        user = accounts.create_user("before@example.test", "Before", secrets.token_urlsafe(32))
        plan = plan.model_copy(update={"recovery_point_at": datetime.now(UTC)})
        plan_path, manifest = create_bundle(plan, tmp_path)
        job = rights.create_job(user.id, RightsOperation.ERASURE, "erase-after-backup")
        task = (RightsOperation.ERASURE, user.id, str(job["job_id"]))
        assert SQLiteAuthRightsAdapter(str(auth)).process(*task).action_code == "auth.erased"
        assert accounts.get_user(user.id) is None
        result = BackupTombstoneAdapter(rights).process(*task)
        assert result.action_code == "backup.tombstone_recorded"
        assert rights.reconcile_tombstones(user.id, authority_code="operator.current") == 1
        assert rights.pending_tombstones(user.id) == 0
        subject_ref = rights.subject_ref(user.id)
        assert Path(f"{journal}-wal").stat().st_size > 0
        report = tmp_path / "report.json"
        copy = tmp_path / "drill"
        exit_code = main(
            [
                "ops",
                "recovery-drill",
                "--plan",
                str(plan_path),
                "--manifest",
                str(manifest),
                "--drill-root",
                str(copy),
                "--rights-journal",
                str(journal),
                "--report",
                str(report),
            ]
        )
        assert rights.pending_tombstones(user.id) == 0
        assert accounts.get_user(user.id) is None
    with closing(sqlite3.connect(copy / "databases/accounts.sqlite3")) as restored:
        assert restored.execute("SELECT id FROM users").fetchall() == [(user.id,)]
    with closing(sqlite3.connect(copy / "databases/rights.sqlite3")) as previous:
        assert previous.execute("SELECT count(*) FROM rights_tombstones").fetchone() == (0,)
    assert exit_code == 1
    receipt = RecoveryReport.model_validate_json(report.read_bytes())
    assert not receipt.passed
    assert _check(receipt) == RecoveryCheck(name=DELETION, state=CheckState.FAILED, count=1)
    assert all(check.state == "passed" for check in receipt.checks if check.name != DELETION)
    out, err = capsys.readouterr()
    assert "Keep the restore isolated." in err and "fresh backup" in err
    for private in (user.id, subject_ref, task[2], str(journal), "before@example.test"):
        assert private not in report.read_text() + out + err
    assert main(["ops", "recovery-rollback", "--drill-root", str(copy)]) == 0
    assert not copy.exists()

    fresh = tmp_path / "fresh"
    fresh.mkdir()
    plan = plan.model_copy(update={"recovery_point_at": datetime.now(UTC)})
    _, manifest = create_bundle(plan, fresh)
    accepted = run_recovery_drill(plan, manifest, copy, rights_journal=journal)
    assert accepted.passed
    assert _check(accepted) == RecoveryCheck(name=DELETION, state=CheckState.PASSED, count=0)
    with closing(sqlite3.connect(copy / "databases/accounts.sqlite3")) as restored:
        assert restored.execute("SELECT count(*) FROM users").fetchone() == (0,)
    assert main(["ops", "recovery-rollback", "--drill-root", str(copy)]) == 0
    assert journal.is_file()


def test_omitting_the_journal_gives_a_failed_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An older invocation must still report the missing evidence and be safe to roll back."""
    entitlement = seed_commerce(tmp_path / "commerce.db", pending_tombstone=False)
    plan_path, manifest = create_bundle(make_plan(tmp_path, entitlement), tmp_path)
    copy = tmp_path / "drill"
    report = tmp_path / "report.json"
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
                str(copy),
                "--report",
                str(report),
            ]
        )
        == 1
    )
    receipt = RecoveryReport.model_validate_json(report.read_bytes())
    assert not receipt.passed and receipt.rollback_ready
    err = capsys.readouterr().err
    assert "Keep the restore isolated." in err and "--rights-journal" in err
    assert str(tmp_path) not in err
    assert _check(receipt) == RecoveryCheck(name=DELETION, state=CheckState.FAILED, count=0)
    assert all(check.state == "passed" for check in receipt.checks if check.name != DELETION)
    assert main(["ops", "recovery-rollback", "--drill-root", str(copy)]) == 0


def test_only_an_independent_usable_journal_can_clear_the_drill(tmp_path: Path) -> None:
    """Reject incomplete evidence and aliases without creating or repairing a supplied path."""
    source = tmp_path / "commerce.db"
    plan = make_plan(tmp_path, seed_commerce(source, pending_tombstone=False))
    _, manifest = create_bundle(plan, tmp_path)
    bundle_copy = manifest.parent / "bundled.db"
    bundle_copy.write_bytes(source.read_bytes())
    alias = tmp_path / "alias.db"
    alias.symlink_to(bundle_copy)
    linked = tmp_path / "hard-link.db"
    target = tmp_path / "linked-journal.db"
    target.write_bytes(source.read_bytes())
    linked.hardlink_to(target)
    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"unreadable rights journal")
    older = tmp_path / "older.db"
    older.write_bytes(source.read_bytes())
    with closing(sqlite3.connect(older)) as legacy, legacy:
        legacy.execute("UPDATE rights_schema SET version = version - 1")
    missing = tmp_path / "missing.db"
    restored = tmp_path / "restored"
    attempts = {
        "bundle-path": bundle_copy,
        "symlink": alias,
        "hard-link": linked,
        "directory": tmp_path,
        "corrupt": corrupt,
        "legacy": older,
        "missing": missing,
        "restored": restored / "databases/commerce.sqlite3",
    }
    for name, journal in attempts.items():
        report = run_recovery_drill(plan, manifest, tmp_path / name, rights_journal=journal)
        assert not report.passed, name
        assert _check(report) == RecoveryCheck(name=DELETION, state=CheckState.FAILED, count=0)
        assert all(check.state == "passed" for check in report.checks if check.name != DELETION)
        assert str(journal) not in report.model_dump_json()
    assert not missing.exists()
    assert corrupt.read_bytes() == b"unreadable rights journal"
    assert source.read_bytes() == bundle_copy.read_bytes()
    assert run_recovery_drill(plan, manifest, tmp_path / "clean", rights_journal=source).passed


def test_one_database_cannot_attest_to_its_own_erasures(tmp_path: Path, offline_key: bytes) -> None:
    """Reject the restored database itself through the public reconciliation API."""
    source = tmp_path / "commerce.db"
    plan = make_plan(tmp_path, seed_commerce(source, pending_tombstone=False))
    _, manifest = create_bundle(plan, tmp_path)
    root = tmp_path / "isolated"
    assert run_recovery_drill(plan, manifest, root, rights_journal=source).passed
    restored = root / "databases/commerce.sqlite3"
    resources = {resource.role: root / "resources" / resource.role for resource in plan.resources}
    deletion, *_ = reconcile_recovery(
        plan,
        {"commerce": sqlite_url_for_path(restored)},
        resources,
        recovery_key=offline_key,
        rights_journal=restored,
    )
    assert deletion == RecoveryCheck(name=DELETION, state=CheckState.FAILED, count=0)


def test_equal_totals_cannot_hide_a_missing_or_changed_deletion(tmp_path: Path) -> None:
    """Match by identity and compare the entire decision, even for equal row counts."""
    source = tmp_path / "commerce.db"
    entitlement = seed_commerce(source, pending_tombstone=False)
    with closing(RightsJobStore(str(source), hmac_key=secrets.token_bytes(32))) as rights:
        for index in range(3):
            rights.add_tombstone("old-user", "CMP-BACKUP", f"job-{index}")
        assert rights.reconcile_tombstones("old-user", authority_code="operator.first") == 3
    plan = make_plan(tmp_path, entitlement)
    _, manifest = create_bundle(plan, tmp_path)
    with closing(sqlite3.connect(source)) as db, db:
        db.execute(
            "UPDATE rights_tombstones SET tombstone_id = ? WHERE source_job_id = ?",
            ("tombstone-replacement", "job-0"),
        )
        db.execute(
            "UPDATE rights_tombstones SET reconciled_by = ? WHERE source_job_id = ?",
            ("operator.second", "job-1"),
        )
    report = run_recovery_drill(plan, manifest, tmp_path / "drill", rights_journal=source)
    assert not report.passed
    # Two unmatched IDs and one modified record. The unchanged third decision is valid.
    assert _check(report) == RecoveryCheck(name=DELETION, state=CheckState.FAILED, count=3)
    for value in ("old-user", "tombstone-replacement", "job-1", "operator.second"):
        assert value not in report.model_dump_json()


def test_a_matching_journal_must_be_settled_at_the_recovery_point(tmp_path: Path) -> None:
    """Refuse a mixed-time snapshot even when both journals contain the same decision."""
    source = tmp_path / "commerce.db"
    plan = make_plan(tmp_path, seed_commerce(source, pending_tombstone=False))
    plan = plan.model_copy(update={"recovery_point_at": datetime.now(UTC) - timedelta(seconds=2)})
    with closing(RightsJobStore(str(source), hmac_key=secrets.token_bytes(32))) as rights:
        rights.add_tombstone("later", "CMP-BACKUP", "late-job")
        assert rights.reconcile_tombstones("later", authority_code="operator.later") == 1
    _, manifest = create_bundle(plan, tmp_path)
    report = run_recovery_drill(plan, manifest, tmp_path / "drill", rights_journal=source)
    assert not report.passed
    assert _check(report) == RecoveryCheck(name=DELETION, state=CheckState.FAILED, count=1)


def test_matching_incomplete_decisions_still_fail(tmp_path: Path) -> None:
    """Reject incomplete decisions, unknown states and invalid times in matching stores."""
    source = tmp_path / "commerce.db"
    entitlement = seed_commerce(source, pending_tombstone=False)
    with closing(RightsJobStore(str(source), hmac_key=secrets.token_bytes(32))) as rights:
        for index in range(6):
            rights.add_tombstone("subject", "CMP-BACKUP", f"job-{index}")
        assert rights.reconcile_tombstones("subject", authority_code="operator.first") == 6
    with closing(sqlite3.connect(source)) as db, db:
        db.execute(
            "UPDATE rights_tombstones SET reconciled_by = NULL WHERE source_job_id = 'job-0'"
        )
        db.execute("UPDATE rights_tombstones SET status = 'unknown' WHERE source_job_id = 'job-1'")
        db.executemany(
            "UPDATE rights_tombstones SET created_at = ? WHERE source_job_id = ?",
            (("2025-01-01T00:00:00", "job-2"), ("invalid", "job-5")),
        )
        db.executemany(
            "UPDATE rights_tombstones SET reconciled_at = ? WHERE source_job_id = ?",
            (("2025-01-01T00:00:00", "job-3"), ("2000-01-01T00:00:00Z", "job-4")),
        )
    plan = make_plan(tmp_path, entitlement)
    _, manifest = create_bundle(plan, tmp_path)
    report = run_recovery_drill(plan, manifest, tmp_path / "drill", rights_journal=source)
    assert not report.passed
    assert _check(report) == RecoveryCheck(name=DELETION, state=CheckState.FAILED, count=6)


def test_a_malformed_id_cannot_be_matched_as_deletion_evidence(tmp_path: Path) -> None:
    """Refuse records without a usable identifier, even if present on both sides."""
    source = tmp_path / "commerce.db"
    plan = make_plan(tmp_path, seed_commerce(source, pending_tombstone=True))
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("UPDATE rights_tombstones SET tombstone_id = ''")
    _, manifest = create_bundle(plan, tmp_path)
    report = run_recovery_drill(plan, manifest, tmp_path / "drill", rights_journal=source)
    assert not report.passed
    assert _check(report) == RecoveryCheck(name=DELETION, state=CheckState.FAILED, count=0)


def test_bad_archive_configuration_is_refused_without_disclosing_the_url(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Refuse implicit or ambiguous connections and never pass private settings to the console."""
    commerce = tmp_path / "commerce.db"
    plan = make_plan(tmp_path, seed_commerce(commerce, pending_tombstone=False))
    source = PostgreSQLDatabaseSource(
        kind="postgres_custom",
        role="rights",
        source_url_env="FLUCTARA_SOURCE_PG_URL",
        restore_url_env="FLUCTARA_RESTORE_PG_URL",
        dump_executable=str(tmp_path / "pg_dump"),
    )
    plan = plan.model_copy(
        update={
            "databases": (*plan.databases, source),
            "deletion_guard": DeletionGuard(database_role=source.role),
        }
    )
    plan_path = tmp_path / "plan.json"
    write_plan(plan_path, plan)
    private = secrets.token_hex(16)
    ambiguous = "ambiguous PostgreSQL recovery option"
    incomplete = "PostgreSQL recovery requires an explicit host and database"
    invalid = f"postgresql://{private}.invalid"
    single = "PostgreSQL recovery requires a single endpoint"
    references = [
        (f"unrecognised://{private}/db", "expected a PostgreSQL recovery URL"),
        (f"postgresql:///{private}", incomplete),
        (f"{invalid}/", incomplete),
        (f"{invalid}:invalid/db", "PostgreSQL recovery connection unavailable"),
        (f"{invalid}/db?host=another.invalid", ambiguous),
        (f"{invalid}/db?sslmode=require&sslmode=disable", ambiguous),
        (f"{invalid}/db?service=another", ambiguous),
        (f"{invalid},second.invalid/db", single),
        (f"{invalid}/db?port=5432,55471", single),
        (f"{invalid}/db?hostaddr=127.0.0.1,127.0.0.2", single),
        (f"{invalid}/db?unknown_setting=unknown", "unsupported PostgreSQL recovery option"),
        (
            f"postgresql+psycopg://operator@/{private}?host=/nonexistent&sslmode=require",
            "PostgreSQL portable export could not start",
        ),
    ]

    def refused(url: str, reason: str) -> None:
        """Prove the CLI rejects the configuration before leaving any backup behind."""
        destination = tmp_path / "rejected-bundle"
        os.environ[source.source_url_env] = url
        assert (
            main(
                [
                    "ops",
                    "recovery-bundle",
                    "--plan",
                    str(plan_path),
                    "--bundle-root",
                    str(destination),
                ]
            )
            == 1
        )
        out, err = capsys.readouterr()
        assert reason in err
        assert private not in out + err
        assert not destination.exists()

    for url, reason in references:
        refused(url, reason)

    os.environ["PGSERVICE"] = private
    refused("postgresql://example.invalid/db", "clear libpq connection defaults")
    assert os.environ["PGSERVICE"] == private
