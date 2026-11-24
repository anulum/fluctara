# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy-rights job journal contracts
"""Job, lease, component and finalisation contracts of the rights journal.

Every test drives the real SQLite journal. Where a write must fail, a trigger makes
SQLite itself reject it, so the store's rollback runs against a genuine database error.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from fluctara.privacy.registry import COMPONENTS
from fluctara.privacy.rights import (
    AdapterResult,
    ComponentStatus,
    RightsCoordinator,
    RightsJobStore,
    RightsOperation,
)
from tests.unit.privacy_rights_support import (
    TEST_HMAC_KEY,
    ManualClock,
    ScriptedAdapter,
    execute_sql,
    open_store,
    query_one,
    scripted_adapters,
)


def test_adapter_result_rejects_a_negative_record_count() -> None:
    """A component cannot report fewer than zero records."""
    with pytest.raises(ValueError, match="record_count must be non-negative"):
        AdapterResult(ComponentStatus.COMPLETED, "scripted.completed", record_count=-1)


def test_adapter_result_rejects_an_uncontrolled_action_code() -> None:
    """Action codes are controlled identifiers, never free text."""
    with pytest.raises(ValueError, match="action_code is not a controlled code"):
        AdapterResult(ComponentStatus.COMPLETED, "Deleted rows for Alice!")


def test_adapter_result_requires_an_exception_code_when_failed() -> None:
    """A failure must say which coded failure happened."""
    with pytest.raises(ValueError, match="failed adapter result requires exception_code"):
        AdapterResult(ComponentStatus.FAILED, "scripted.failed")


def test_adapter_result_allows_retry_only_for_failures() -> None:
    """A successful component cannot ask to be retried."""
    with pytest.raises(ValueError, match="only failed results may be retryable"):
        AdapterResult(ComponentStatus.COMPLETED, "scripted.completed", retryable=True)


def test_store_refuses_a_clock_without_a_timezone(tmp_path: Path) -> None:
    """A naive clock would make every expiry comparison ambiguous, so opening fails."""
    with pytest.raises(ValueError, match="timezone-aware"):
        RightsJobStore(
            str(tmp_path / "rights.db"),
            hmac_key=TEST_HMAC_KEY,
            clock=lambda: datetime(2026, 9, 13, 12, 0),
        )


def test_schema_upgrade_adds_contextual_columns_to_a_legacy_grant_table(tmp_path: Path) -> None:
    """Grants recorded before contextual consent keep their rows and gain the new columns."""
    path = tmp_path / "rights.db"
    execute_sql(
        path,
        """
        CREATE TABLE rights_grants (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT,
            subject_id TEXT NOT NULL,
            purpose_id TEXT NOT NULL,
            notice_version TEXT NOT NULL,
            granted INTEGER NOT NULL,
            decision_code TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
    )
    execute_sql(
        path,
        "INSERT INTO rights_grants(subject_id, purpose_id, notice_version, granted, "
        "decision_code, created_at) VALUES('subject-a', 'PUR-DEVICE', 'v1', 1, "
        "'legacy.granted', '2026-01-01T00:00:00+00:00')",
    )

    open_store(path).close()

    assert query_one(
        path,
        "SELECT policy_region, decision_source, expires_at FROM rights_grants "
        "WHERE subject_id='subject-a'",
    ) == ("unknown", "legacy.unspecified", None)


def test_failed_component_insert_leaves_no_job_behind_the_idempotency_key(
    tmp_path: Path,
) -> None:
    """If SQLite rejects the component rows, the job row is rolled back with them."""
    path = tmp_path / "rights.db"
    store = open_store(path)
    execute_sql(
        path,
        "CREATE TRIGGER reject_components BEFORE INSERT ON rights_components "
        "BEGIN SELECT RAISE(ABORT, 'component rows rejected'); END",
    )

    with pytest.raises(sqlite3.IntegrityError, match="component rows rejected"):
        store.create_job("subject-a", RightsOperation.ACCESS, "access-1")

    assert query_one(path, "SELECT COUNT(*) FROM rights_jobs") == (0,)
    execute_sql(path, "DROP TRIGGER reject_components")
    assert store.create_job("subject-a", RightsOperation.ACCESS, "access-1")["created_now"]
    store.close()


def test_lease_duration_must_be_positive(tmp_path: Path) -> None:
    """A zero-length lease would expire before any component could run."""
    store = open_store(tmp_path / "rights.db")
    job = store.create_job("subject-a", RightsOperation.ACCESS, "access-1")
    with pytest.raises(ValueError, match="lease_seconds must be positive"):
        store.acquire_lease("subject-a", job["job_id"], lease_seconds=0)
    store.close()


def test_lease_on_another_subjects_job_is_refused(tmp_path: Path) -> None:
    """A subject cannot lease a job that belongs to someone else."""
    store = open_store(tmp_path / "rights.db")
    job = store.create_job("subject-a", RightsOperation.ACCESS, "access-1")
    assert store.acquire_lease("subject-b", job["job_id"]) is None
    owned = store.get_job("subject-a", job["job_id"])
    assert owned is not None
    assert owned["status"] == "pending"
    store.close()


def test_lease_on_a_completed_job_is_refused(tmp_path: Path) -> None:
    """A finished job is never reopened for execution."""
    store = open_store(tmp_path / "rights.db")
    coordinator = RightsCoordinator(store, scripted_adapters())
    job = coordinator.create_job("subject-a", RightsOperation.ACCESS, "access-1")
    assert coordinator.run_job("subject-a", job["job_id"]) is not None
    assert store.acquire_lease("subject-a", job["job_id"]) is None
    store.close()


def test_live_lease_expires_on_the_store_clock(tmp_path: Path) -> None:
    """A second worker waits while the lease is live and takes over when it ends."""
    clock = ManualClock()
    store = open_store(tmp_path / "rights.db", clock)
    job = store.create_job("subject-a", RightsOperation.ACCESS, "access-1")
    assert store.acquire_lease("subject-a", job["job_id"], lease_seconds=30) is not None

    clock.advance(29)
    assert store.acquire_lease("subject-a", job["job_id"], lease_seconds=30) is None
    clock.advance(1)
    assert store.acquire_lease("subject-a", job["job_id"], lease_seconds=30) is not None
    store.close()


def test_in_memory_journal_needs_no_directory_or_write_ahead_log() -> None:
    """``:memory:`` opens without touching the filesystem and still runs jobs."""
    store = RightsJobStore(":memory:", hmac_key=TEST_HMAC_KEY)
    job = store.create_job("subject-a", RightsOperation.ACCESS, "access-1")
    assert store.path == ":memory:"
    assert store.acquire_lease("subject-a", job["job_id"]) is not None
    store.close()


def test_rejected_lease_update_keeps_the_job_pending(tmp_path: Path) -> None:
    """A lease write that SQLite rejects is rolled back instead of half-claiming the job."""
    path = tmp_path / "rights.db"
    store = open_store(path)
    job = store.create_job("subject-a", RightsOperation.ACCESS, "access-1")
    execute_sql(
        path,
        "CREATE TRIGGER reject_lease BEFORE UPDATE OF status ON rights_jobs "
        "WHEN NEW.status = 'running' BEGIN SELECT RAISE(ABORT, 'lease rejected'); END",
    )

    with pytest.raises(sqlite3.IntegrityError, match="lease rejected"):
        store.acquire_lease("subject-a", job["job_id"])

    execute_sql(path, "DROP TRIGGER reject_lease")
    assert query_one(
        path, "SELECT status, lease_token FROM rights_jobs WHERE job_id=?", (job["job_id"],)
    ) == ("pending", None)
    assert store.acquire_lease("subject-a", job["job_id"]) is not None
    store.close()


def test_component_rows_of_another_subjects_job_are_empty(tmp_path: Path) -> None:
    """Component progress is as invisible to a foreign subject as the job itself."""
    store = open_store(tmp_path / "rights.db")
    job = store.create_job("subject-a", RightsOperation.ACCESS, "access-1")
    assert len(store.component_rows("subject-a", job["job_id"])) == len(COMPONENTS)
    assert store.component_rows("subject-b", job["job_id"]) == []
    store.close()


def test_component_outside_the_manifest_cannot_be_journalled(tmp_path: Path) -> None:
    """Only declared manifest components may appear in a job's journal."""
    store = open_store(tmp_path / "rights.db")
    job = store.create_job("subject-a", RightsOperation.ACCESS, "access-1")
    token = store.acquire_lease("subject-a", job["job_id"])
    assert token is not None
    with pytest.raises(ValueError, match="unknown manifest component"):
        store.mark_component_running("subject-a", job["job_id"], "CMP-UNDECLARED", token)
    with pytest.raises(ValueError, match="unknown manifest component"):
        store.record_component(
            "subject-a",
            job["job_id"],
            "CMP-UNDECLARED",
            token,
            AdapterResult(ComponentStatus.COMPLETED, "scripted.completed"),
        )
    store.close()


def test_component_write_with_a_superseded_lease_is_refused(tmp_path: Path) -> None:
    """A worker whose lease was taken over cannot overwrite the new holder's progress."""
    clock = ManualClock()
    store = open_store(tmp_path / "rights.db", clock)
    job = store.create_job("subject-a", RightsOperation.ACCESS, "access-1")
    stale_token = store.acquire_lease("subject-a", job["job_id"], lease_seconds=5)
    assert stale_token is not None
    clock.advance(6)
    assert store.acquire_lease("subject-a", job["job_id"], lease_seconds=5) is not None

    with pytest.raises(RuntimeError, match="rights job lease lost"):
        store.record_component(
            "subject-a",
            job["job_id"],
            "CMP-ORM",
            stale_token,
            AdapterResult(ComponentStatus.COMPLETED, "scripted.completed"),
        )
    orm = next(
        row
        for row in store.component_rows("subject-a", job["job_id"])
        if row["component_id"] == "CMP-ORM"
    )
    assert orm["status"] == "pending"
    store.close()


def test_finalising_with_a_superseded_lease_is_refused(tmp_path: Path) -> None:
    """Only the current lease holder may derive and persist the receipt."""
    store = open_store(tmp_path / "rights.db")
    job = store.create_job("subject-a", RightsOperation.ACCESS, "access-1")
    assert store.acquire_lease("subject-a", job["job_id"]) is not None
    with pytest.raises(RuntimeError, match="rights job lease lost"):
        store.finalize("subject-a", job["job_id"], "not-the-lease-token")
    store.close()


def test_job_with_only_failed_components_is_failed_not_partial(tmp_path: Path) -> None:
    """``partial`` needs at least one successful component; all failures mean ``failed``."""
    store = open_store(tmp_path / "rights.db")
    failure = AdapterResult(
        ComponentStatus.FAILED, "scripted.failed", exception_code="provider.unavailable"
    )
    adapters = [ScriptedAdapter(component.id, failure) for component in COMPONENTS]
    coordinator = RightsCoordinator(store, adapters)
    job = coordinator.create_job("subject-a", RightsOperation.RESTRICTION, "restrict-1")

    outcome = coordinator.run_job("subject-a", job["job_id"])

    assert outcome is not None
    assert outcome.receipt["status"] == "failed"
    assert outcome.receipt["completed_at"] is None
    store.close()


def test_failures_beside_only_not_applicable_components_are_failed(tmp_path: Path) -> None:
    """Components an operation does not apply to do not turn an all-failed job into partial."""
    store = open_store(tmp_path / "rights.db")
    failure = AdapterResult(
        ComponentStatus.FAILED, "scripted.failed", exception_code="provider.unavailable"
    )
    adapters = [ScriptedAdapter(component.id, failure) for component in COMPONENTS]
    coordinator = RightsCoordinator(store, adapters)
    job = coordinator.create_job("subject-a", RightsOperation.OBJECTION, "object-1")

    outcome = coordinator.run_job("subject-a", job["job_id"])

    assert outcome is not None
    statuses = {row["component_status"] for row in outcome.receipt["components"]}
    assert statuses == {"failed", "not_applicable"}
    assert outcome.receipt["status"] == "failed"
    store.close()


def test_one_success_beside_failures_is_partial(tmp_path: Path) -> None:
    """A job with a completed component and a failed one is partial."""
    store = open_store(tmp_path / "rights.db")
    failure = AdapterResult(
        ComponentStatus.FAILED, "scripted.failed", exception_code="provider.unavailable"
    )
    adapters = [ScriptedAdapter(component.id, failure) for component in COMPONENTS]
    first_applicable = next(
        idx
        for idx, component in enumerate(COMPONENTS)
        if RightsOperation.RESTRICTION.value in component.operations
    )
    adapters[first_applicable] = ScriptedAdapter(COMPONENTS[first_applicable].id)
    coordinator = RightsCoordinator(store, adapters)
    job = coordinator.create_job("subject-a", RightsOperation.RESTRICTION, "restrict-2")

    outcome = coordinator.run_job("subject-a", job["job_id"])

    assert outcome is not None
    assert outcome.receipt["status"] == "partial"
    store.close()


def test_rejected_receipt_write_keeps_the_lease_for_a_retry(tmp_path: Path) -> None:
    """If SQLite rejects the receipt, the job stays leased and finalising again succeeds."""
    path = tmp_path / "rights.db"
    store = open_store(path)
    job = store.create_job("subject-a", RightsOperation.ACCESS, "access-1")
    token = store.acquire_lease("subject-a", job["job_id"])
    assert token is not None
    for component in COMPONENTS:
        store.record_component(
            "subject-a",
            job["job_id"],
            component.id,
            token,
            AdapterResult(ComponentStatus.COMPLETED, "scripted.completed"),
        )
    execute_sql(
        path,
        "CREATE TRIGGER reject_receipt BEFORE UPDATE OF receipt_digest ON rights_jobs "
        "WHEN NEW.receipt_digest IS NOT NULL BEGIN SELECT RAISE(ABORT, 'receipt rejected'); END",
    )

    with pytest.raises(sqlite3.IntegrityError, match="receipt rejected"):
        store.finalize("subject-a", job["job_id"], token)

    execute_sql(path, "DROP TRIGGER reject_receipt")
    assert query_one(
        path, "SELECT status, receipt_digest FROM rights_jobs WHERE job_id=?", (job["job_id"],)
    ) == ("running", None)
    assert store.finalize("subject-a", job["job_id"], token)["status"] == "completed"
    store.close()
