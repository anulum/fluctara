# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cross-store privacy rights tests
"""Security and recovery contracts for the CTX-RIGHTS authority."""

from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.db import field_seal
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.db.sessions import RecordingSample, SessionStore
from fluctara.privacy import registry as registry_mod
from fluctara.privacy.adapters import (
    AuxiliaryStoreRightsAdapter,
    BackupTombstoneAdapter,
    CentralRightsAdapter,
    GenericStoreRightsAdapter,
    ProcessorRightsAdapter,
    SQLiteAuthRightsAdapter,
    SQLiteBillingRightsAdapter,
    SQLiteMailRightsAdapter,
)
from fluctara.privacy.registry import (
    COMPONENTS,
    MANIFEST_VERSION,
    PURPOSE_REGISTRY_VERSION,
    PURPOSES,
    RETENTION_PROFILES,
    ProcessingAction,
    generate_privacy_copy,
    notice_version_for,
    registry_projection,
    validate_registry,
)
from fluctara.privacy.rights import (
    AdapterResult,
    ArtifactRehydrationError,
    ComponentStatus,
    GrantStatus,
    ProcessingGate,
    RightsCoordinator,
    RightsJobStore,
    RightsOperation,
    validate_receipt,
)
from fluctara.sessions.group import GroupRoomManager
from tests.unit.privacy_rights_support import ManualClock, open_store


class StubAdapter:
    """A ``RightsAdapter`` that always returns one configured result."""

    manifest_version = MANIFEST_VERSION

    def __init__(self, component_id: str, result: AdapterResult | None = None) -> None:
        """Serve ``component_id`` with ``result`` (a completed result by default)."""
        self.component_id = component_id
        self.result = result or AdapterResult(ComponentStatus.COMPLETED, "stub.completed")
        self.calls = 0

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Count the call and return the configured result."""
        del operation, subject_id, job_id
        self.calls += 1
        return self.result


class FailOnceAdapter(StubAdapter):
    """A ``RightsAdapter`` whose first call raises and later calls succeed."""

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Raise a connection error on the first call, then report recovery."""
        del operation, subject_id, job_id
        self.calls += 1
        if self.calls == 1:
            raise ConnectionError("synthetic provider failure")
        return AdapterResult(ComponentStatus.COMPLETED, "stub.recovered")


def _store(path: Path) -> RightsJobStore:
    """Open a rights journal at ``path`` with the test HMAC key."""
    return RightsJobStore(str(path), hmac_key=b"rights-test-key")


def _adapters(replacement: StubAdapter | None = None) -> list[StubAdapter]:
    """Return one stub adapter per manifest component, substituting ``replacement``."""
    return [
        replacement
        if replacement and component.id == replacement.component_id
        else StubAdapter(component.id)
        for component in COMPONENTS
    ]


def test_registry_is_closed_and_privacy_copy_is_generated_from_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The registry projection is closed, fail-closed on breaks, and generates privacy copy."""
    projection = registry_projection()
    assert len(projection["components"]) == 13
    assert {row["id"] for row in projection["purposes"]} == set(PURPOSES)
    assert {row["id"] for row in projection["retention_profiles"]} == set(RETENTION_PROFILES)
    copy = generate_privacy_copy()
    assert copy["registry_schema"] == projection["schema_version"]
    assert copy["effective_versions"]["purposes"] == PURPOSE_REGISTRY_VERSION

    with monkeypatch.context() as patch:
        patch.setattr(registry_mod, "COMPONENTS", (*COMPONENTS, COMPONENTS[0]))
        with pytest.raises(RuntimeError, match="duplicate data-subject manifest component"):
            validate_registry()
    with monkeypatch.context() as patch:
        patch.setattr(registry_mod, "RETENTION_PROFILES", {})
        with pytest.raises(RuntimeError, match="missing retention profiles"):
            validate_registry()
    with monkeypatch.context() as patch:
        broken_purposes = {
            **PURPOSES,
            "PUR-ACCOUNT": replace(PURPOSES["PUR-ACCOUNT"], allowed_actions=frozenset()),
        }
        patch.setattr(registry_mod, "PURPOSES", broken_purposes)
        with pytest.raises(RuntimeError, match="purpose PUR-ACCOUNT has no allowed action"):
            validate_registry()


def test_the_collective_room_retention_decision_is_recorded_and_approved() -> None:
    """Owner decision 2026-11-23: kept until the host deletes; solo sessions stay undecided."""
    group = RETENTION_PROFILES["RET-GROUP-SESSION"]
    assert group.approved and group.action == "delete"
    assert group.period == "kept_until_the_host_deletes_the_room"
    assert RETENTION_PROFILES["RET-SESSION"].approved is False
    assert registry_projection()["retention_registry_version"] == "2026-12-15.1"
    integrity = RETENTION_PROFILES["RET-INTEGRITY"]
    assert (integrity.action, integrity.period, integrity.approved) == (
        "retain_under_stated_legal_basis",
        "owner_decision_required",
        False,
    )


def test_production_rights_authority_requires_explicit_hmac_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production refuses a missing or short HMAC key and accepts an explicit 32-byte key.

    The 32-byte floor holds for a key the caller passes as well as for the environment key.
    """
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY", raising=False)
    with pytest.raises(RuntimeError, match="FLUCTARA_PRIVACY_HMAC_KEY"):
        RightsJobStore(str(tmp_path / "rights.db"))
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        RightsJobStore(str(tmp_path / "rights.db"), hmac_key=b"x" * 31)
    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "too-short")
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        RightsJobStore(str(tmp_path / "rights.db"))
    store = RightsJobStore(str(tmp_path / "rights.db"), hmac_key=b"x" * 32)
    store.close()


def test_idempotency_keys_are_opaque_controlled_identifiers(tmp_path: Path) -> None:
    """Idempotency keys cannot carry personal values such as an email address."""
    store = _store(tmp_path / "rights.db")
    with pytest.raises(ValueError, match="opaque controlled identifier"):
        store.create_job("subject-a", RightsOperation.ACCESS, "subject@example.test / export")


def test_schema_upgrade_adds_rights_and_consent_authority_columns(tmp_path: Path) -> None:
    """Opening a legacy journal adds every later column and table and records schema version 4."""
    path = tmp_path / "rights.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE rights_components(
            job_id TEXT, component_id TEXT, status TEXT, action_code TEXT,
            record_count INTEGER, artifact_digest TEXT, exception_code TEXT,
            retryable INTEGER, next_review_at TEXT, updated_at TEXT
        );
        CREATE TABLE rights_tombstones(
            tombstone_id TEXT, subject_ref TEXT, component_id TEXT,
            source_job_id TEXT, status TEXT, created_at TEXT, reconciled_at TEXT
        );
        """
    )
    conn.close()
    store = _store(path)
    store.close()
    conn = sqlite3.connect(path)
    component_columns = {row[1] for row in conn.execute("PRAGMA table_info(rights_components)")}
    tombstone_columns = {row[1] for row in conn.execute("PRAGMA table_info(rights_tombstones)")}
    grant_columns = {row[1] for row in conn.execute("PRAGMA table_info(rights_grants)")}
    assert "prior_artifact_digest" in component_columns
    assert "reconciled_by" in tombstone_columns
    assert {"policy_region", "decision_source", "expires_at"} <= grant_columns
    proof_columns = {row[1] for row in conn.execute("PRAGMA table_info(rights_consent_proofs)")}
    assert proof_columns == {
        "proof_id",
        "subject_ref",
        "component_id",
        "purpose_id",
        "notice_version",
        "granted",
        "decided_at",
        "withdrawn_at",
        "source_job_id",
        "retained_until",
    }
    assert conn.execute(
        "SELECT version FROM rights_schema WHERE component='rights'"
    ).fetchone() == (4,)
    conn.close()


def test_processing_gate_defaults_closed_then_honours_grant_withdrawal_and_restriction(
    tmp_path: Path,
) -> None:
    """The gate denies by default, then follows grants, notices, withdrawal and restriction."""
    store = _store(tmp_path / "rights.db")
    gate = ProcessingGate(store)
    missing = gate.check(
        "subject-a",
        "PUR-DEVICE",
        notice_version_for("PUR-DEVICE"),
        ProcessingAction.COLLECT,
    )
    assert (missing.allowed, missing.reason) == (False, "missing_grant")

    store.record_grant(
        "subject-a",
        "PUR-DEVICE",
        notice_version_for("PUR-DEVICE"),
        granted=True,
        decision_code="test.granted",
    )
    assert gate.check(
        "subject-a",
        "PUR-DEVICE",
        notice_version_for("PUR-DEVICE"),
        ProcessingAction.COLLECT,
    ).allowed
    assert not gate.check(
        "subject-a",
        "PUR-DEVICE",
        "stale",
        ProcessingAction.COLLECT,
    ).allowed
    assert not gate.check(
        "subject-a",
        "PUR-DEVICE",
        notice_version_for("PUR-DEVICE"),
        ProcessingAction.COLLECT,
        requested_subject_id="subject-b",
    ).allowed

    store.record_grant(
        "subject-a",
        "PUR-DEVICE",
        notice_version_for("PUR-DEVICE"),
        granted=False,
        decision_code="test.withdrawn",
    )
    withdrawn = gate.check(
        "subject-a",
        "PUR-DEVICE",
        notice_version_for("PUR-DEVICE"),
        ProcessingAction.COLLECT,
    )
    assert withdrawn.reason == "withdrawn"

    store.record_grant(
        "subject-a",
        "PUR-DEVICE",
        notice_version_for("PUR-DEVICE"),
        granted=True,
        decision_code="test.regranted",
    )
    store.set_restriction(
        "subject-a",
        "PUR-DEVICE",
        "restriction",
        active=True,
        decision_code="test.restricted",
    )
    assert (
        gate.check(
            "subject-a",
            "PUR-DEVICE",
            notice_version_for("PUR-DEVICE"),
            ProcessingAction.USE,
        ).reason
        == "restricted"
    )


def test_processing_gate_rejects_expired_contextual_grant(tmp_path: Path) -> None:
    """An expired contextual grant is reported as expired and denies processing."""
    store = _store(tmp_path / "rights.db")
    store.record_grant(
        "subject-a",
        "PUR-DEVICE",
        notice_version_for("PUR-DEVICE"),
        granted=True,
        decision_code="test.granted",
        policy_region="ch",
        decision_source="user.explicit_choice",
        expires_at=(datetime.now(UTC) - timedelta(seconds=1)).isoformat(),
    )

    assert (
        store.grant_status("subject-a", "PUR-DEVICE", notice_version_for("PUR-DEVICE"))
        == GrantStatus.EXPIRED
    )
    decision = ProcessingGate(store).check(
        "subject-a",
        "PUR-DEVICE",
        notice_version_for("PUR-DEVICE"),
        ProcessingAction.COLLECT,
    )
    assert (decision.allowed, decision.reason) == (False, "expired")
    choice = store.latest_grants("subject-a")[0]
    assert choice["policy_region"] == "ch"
    assert choice["decision_source"] == "user.explicit_choice"
    assert choice["state"] == "expired"


@pytest.mark.parametrize("action", list(ProcessingAction))
def test_processing_gate_covers_every_personal_data_action(
    tmp_path: Path,
    action: ProcessingAction,
) -> None:
    """A granted optional purpose allows each personal-data action it declares."""
    store = _store(tmp_path / f"rights-{action.value}.db")
    store.record_grant(
        "subject-a",
        "PUR-DEVICE",
        notice_version_for("PUR-DEVICE"),
        granted=True,
        decision_code="test.granted",
    )
    assert (
        ProcessingGate(store)
        .check(
            "subject-a",
            "PUR-DEVICE",
            notice_version_for("PUR-DEVICE"),
            action,
        )
        .allowed
    )


def test_unapproved_optional_retention_profile_fails_closed(tmp_path: Path) -> None:
    """An optional purpose without an approved retention profile is denied despite a grant."""
    store = _store(tmp_path / "rights.db")
    store.record_grant(
        "subject-a",
        "PUR-ANALYTICS",
        notice_version_for("PUR-ANALYTICS"),
        granted=True,
        decision_code="test.granted",
    )
    decision = ProcessingGate(store).check(
        "subject-a",
        "PUR-ANALYTICS",
        notice_version_for("PUR-ANALYTICS"),
        ProcessingAction.COLLECT,
    )
    assert (decision.allowed, decision.reason) == (False, "unapproved_retention")


def test_job_lookup_is_owner_scoped_and_receipt_is_value_free(tmp_path: Path) -> None:
    """Jobs are invisible to other subjects and receipts carry no subject identifier."""
    store = _store(tmp_path / "rights.db")
    coordinator = RightsCoordinator(store, _adapters())
    job = coordinator.create_job("subject-a", RightsOperation.ACCESS, "access-1")
    assert store.get_job("subject-b", job["job_id"]) is None
    assert store.receipt("subject-b", job["job_id"]) is None

    outcome = coordinator.run_job("subject-a", job["job_id"])
    assert outcome is not None
    assert outcome.receipt["status"] == "completed"
    assert outcome.receipt["subject_ref"] != "subject-a"
    assert len(outcome.receipt["components"]) == len(COMPONENTS)
    validate_receipt(outcome.receipt)
    assert "subject-a" not in str(outcome.receipt)


def test_completed_export_rehydrates_only_the_digest_bound_artifact(tmp_path: Path) -> None:
    """Replaying a completed export returns the same artifact and refuses a changed one."""
    store = _store(tmp_path / "rights.db")
    exported = StubAdapter(
        "CMP-ORM",
        AdapterResult(
            ComponentStatus.COMPLETED,
            "stub.exported",
            1,
            artifact={"rows": [{"field": "original"}]},
        ),
    )
    coordinator = RightsCoordinator(store, _adapters(exported))
    job = coordinator.create_job("subject-a", RightsOperation.ACCESS, "export-1")
    first = coordinator.run_job("subject-a", job["job_id"])
    assert first is not None
    assert first.artifacts["CMP-ORM"] == {"rows": [{"field": "original"}]}

    replay = coordinator.run_job("subject-a", job["job_id"])
    assert replay is not None
    assert replay.artifacts == first.artifacts
    exported.result = AdapterResult(
        ComponentStatus.COMPLETED,
        "stub.exported",
        1,
        artifact={"rows": [{"field": "changed"}]},
    )
    with pytest.raises(ArtifactRehydrationError, match="artifact changed"):
        coordinator.run_job("subject-a", job["job_id"])


def test_job_creation_and_lease_are_atomic_under_concurrency(tmp_path: Path) -> None:
    """Concurrent creation yields one job and concurrent leasing yields one holder."""
    store = _store(tmp_path / "rights.db")

    def create() -> str:
        return str(store.create_job("subject-a", RightsOperation.ACCESS, "same-key")["job_id"])

    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = set(pool.map(lambda _: create(), range(32)))
    assert len(ids) == 1
    job_id = ids.pop()

    with ThreadPoolExecutor(max_workers=8) as pool:
        tokens = list(
            pool.map(
                lambda _: store.acquire_lease("subject-a", job_id, lease_seconds=30),
                range(16),
            )
        )
    assert sum(token is not None for token in tokens) == 1


@pytest.mark.parametrize(
    ("operation", "component"),
    [(RightsOperation.ACCESS, "CMP-TELEMETRY"), (RightsOperation.ERASURE, "CMP-BIOMETRIC")],
)
def test_failed_component_retries_without_rerunning_completed_components(
    tmp_path: Path, operation: RightsOperation, component: str
) -> None:
    """A retry reruns only the failed component and completes the job."""
    store = _store(tmp_path / "rights.db")
    flaky = FailOnceAdapter(component)
    adapters = _adapters(flaky)
    coordinator = RightsCoordinator(store, adapters)
    job = coordinator.create_job("subject-a", operation, "retry-1")

    first = coordinator.run_job("subject-a", job["job_id"])
    assert first is not None
    assert first.receipt["status"] == "partial"
    second = coordinator.run_job("subject-a", job["job_id"])
    assert second is not None
    assert second.receipt["status"] == "completed"
    assert flaky.calls == 2
    assert next(adapter for adapter in adapters if adapter.component_id == "CMP-ORM").calls == 1


def test_expired_running_component_resumes_after_a_crash(tmp_path: Path) -> None:
    """A component left running by a crashed worker resumes once the lease expires."""
    clock = ManualClock()
    store = open_store(tmp_path / "rights.db", clock)
    adapters = _adapters()
    coordinator = RightsCoordinator(store, adapters)
    job = coordinator.create_job("subject-a", RightsOperation.ACCESS, "crash-1")
    token = store.acquire_lease("subject-a", job["job_id"], lease_seconds=30)
    assert token is not None
    store.mark_component_running("subject-a", job["job_id"], "CMP-ORM", token)
    clock.advance(31)

    recovered = coordinator.run_job("subject-a", job["job_id"])
    assert recovered is not None
    assert recovered.receipt["status"] == "completed"
    assert next(adapter for adapter in adapters if adapter.component_id == "CMP-ORM").calls == 1


def test_manifest_drift_and_missing_adapters_fail_before_execution(tmp_path: Path) -> None:
    """Missing or stale adapters stop the coordinator before any work runs."""
    store = _store(tmp_path / "rights.db")
    with pytest.raises(RuntimeError, match="manifest mismatch"):
        RightsCoordinator(store, _adapters()[:-1])
    stale = StubAdapter("CMP-ORM")
    stale.manifest_version = "stale"
    with pytest.raises(RuntimeError, match="stale rights adapters"):
        RightsCoordinator(store, _adapters(stale))


def test_provider_failure_is_explicit_and_backup_erasure_creates_tombstone(
    tmp_path: Path,
) -> None:
    """Processor failures are coded and backup erasure leaves one reconcilable tombstone."""
    store = _store(tmp_path / "rights.db")
    processor = ProcessorRightsAdapter(lambda: ["sentry"])
    failed = processor.process(RightsOperation.ERASURE, "subject-a", "job-a")
    assert failed.status == ComponentStatus.FAILED
    assert failed.exception_code == "processor.hook_required"

    backup = BackupTombstoneAdapter(store)
    delayed = backup.process(RightsOperation.ERASURE, "subject-a", "job-a")
    assert delayed.status == ComponentStatus.DELAYED
    assert store.pending_tombstones("subject-a") == 1
    repeated = backup.process(RightsOperation.ERASURE, "subject-a", "job-a")
    assert repeated.status == ComponentStatus.DELAYED
    assert store.pending_tombstones("subject-a") == 1
    restored = backup.process(
        RightsOperation.RESTORE_RECONCILIATION,
        "subject-a",
        "restore-a",
    )
    assert restored.status == ComponentStatus.DELAYED
    assert restored.action_code == "backup.restore_reconciliation_required"
    assert store.reconcile_tombstones("subject-a", authority_code="backup.restore_operator") == 1
    completed_restore = backup.process(
        RightsOperation.RESTORE_RECONCILIATION,
        "subject-a",
        "restore-b",
    )
    assert completed_restore.status == ComponentStatus.COMPLETED
    assert completed_restore.action_code == "backup.no_pending_tombstone"


def test_billing_adapter_correlates_grants_and_provider_events_without_secrets(
    tmp_path: Path,
) -> None:
    """The billing export follows the subject's records and drops provider secrets."""
    path = tmp_path / "billing.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE checkout_sessions(session_id TEXT, user_id TEXT, url TEXT);
        CREATE TABLE subscriptions(
            subscription_id TEXT, user_id TEXT, stripe_subscription_id TEXT
        );
        CREATE TABLE invoices(invoice_id TEXT, user_id TEXT, subscription_id TEXT);
        CREATE TABLE grants(email TEXT, reason TEXT);
        CREATE TABLE webhook_events(
            event_key TEXT, provider TEXT, event_type TEXT, payload_json TEXT,
            received_at TEXT, processed_action TEXT, ok INTEGER
        );
        INSERT INTO checkout_sessions VALUES('checkout-a', 'subject-a', 'https://secret');
        INSERT INTO subscriptions VALUES('sub-a', 'subject-a', 'stripe-sub-a');
        INSERT INTO invoices VALUES('invoice-a', 'subject-a', 'sub-a');
        INSERT INTO grants VALUES('subject@example.test', 'founder');
        INSERT INTO webhook_events VALUES(
            'event-a', 'stripe', 'invoice.paid',
            '{"subscription":"stripe-sub-a","client_secret":"must-not-export"}',
            '2026-07-30T00:00:00+00:00', 'recorded', 1
        );
        INSERT INTO webhook_events VALUES(
            'event-other', 'stripe', 'invoice.paid',
            '{"subscription":"other"}',
            '2026-07-30T00:00:00+00:00', 'recorded', 1
        );
        """
    )
    conn.commit()
    conn.close()
    adapter = SQLiteBillingRightsAdapter(
        str(path),
        lambda subject_id: "subject@example.test" if subject_id == "subject-a" else None,
    )

    result = adapter.process(RightsOperation.ACCESS, "subject-a", "job-a")
    assert result.status == ComponentStatus.COMPLETED
    assert result.record_count == 5
    assert isinstance(result.artifact, dict)
    assert set(result.artifact) == {
        "checkout_sessions",
        "subscriptions",
        "invoices",
        "grants",
        "webhook_events",
    }
    rendered = str(result.artifact)
    assert "must-not-export" not in rendered
    assert "event-other" not in rendered


def test_auth_adapter_exports_without_credentials_and_retains_security_audit(
    tmp_path: Path,
) -> None:
    """The auth export omits credentials; erasure keeps the security audit trail."""
    path = tmp_path / "auth.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE users(id TEXT, email TEXT, display_name TEXT, password_hash TEXT);
        CREATE TABLE refresh_tokens(user_id TEXT, token_hash TEXT);
        CREATE TABLE login_attempts(email TEXT, failures INTEGER);
        CREATE TABLE auth_audit_events(user_id TEXT, event_type TEXT);
        INSERT INTO users VALUES('subject-a', 'subject@example.test', 'Subject', 'password-secret');
        INSERT INTO refresh_tokens VALUES('subject-a', 'refresh-secret');
        INSERT INTO login_attempts VALUES('subject@example.test', 2);
        INSERT INTO auth_audit_events VALUES('subject-a', 'login.failed');
        """
    )
    conn.commit()
    conn.close()
    adapter = SQLiteAuthRightsAdapter(str(path))

    exported = adapter.process(RightsOperation.ACCESS, "subject-a", "job-a")
    assert exported.status == ComponentStatus.COMPLETED
    rendered = str(exported.artifact)
    assert "password-secret" not in rendered
    assert "refresh-secret" not in rendered
    assert "subject@example.test" in rendered
    erased = adapter.process(RightsOperation.ERASURE, "subject-a", "job-a")
    assert erased.status == ComponentStatus.RETAINED
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM auth_audit_events").fetchone()[0] == 1
    conn.close()


def test_mail_adapter_erases_messages_but_retains_minimal_suppression(tmp_path: Path) -> None:
    """Mail erasure removes messages and events but keeps the suppression entry."""
    path = tmp_path / "mail.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE mail_consents(user_id TEXT, email TEXT, purpose TEXT);
        CREATE TABLE mail_outbox(id TEXT, user_id TEXT, to_email TEXT, text_body TEXT);
        CREATE TABLE mail_events(id TEXT, outbox_id TEXT, event_type TEXT);
        CREATE TABLE mail_suppressions(email TEXT, scope TEXT, reason TEXT);
        INSERT INTO mail_consents VALUES('subject-a', 'subject@example.test', 'marketing');
        INSERT INTO mail_outbox VALUES('mail-a', 'subject-a', 'subject@example.test', 'private');
        INSERT INTO mail_events VALUES('event-a', 'mail-a', 'delivered');
        INSERT INTO mail_suppressions VALUES('subject@example.test', 'marketing', 'withdrawn');
        """
    )
    conn.commit()
    conn.close()
    adapter = SQLiteMailRightsAdapter(str(path))

    exported = adapter.process(RightsOperation.ACCESS, "subject-a", "job-a")
    assert exported.record_count == 3
    erased = adapter.process(RightsOperation.ERASURE, "subject-a", "job-a")
    assert erased.status == ComponentStatus.RETAINED
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT COUNT(*) FROM mail_outbox").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM mail_events").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM mail_suppressions").fetchone()[0] == 1
    conn.close()


def test_generic_store_adapter_never_crosses_owner_boundary(tmp_path: Path) -> None:
    """Generic-store export and erasure touch only the subject's own rows."""
    engine = create_engine(sqlite_url_for_path(tmp_path / "app.db"))
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all(
            [
                GenericStore(
                    engine="test",
                    entity_type="state",
                    entity_id="owned",
                    user_id="subject-a",
                    data_json='{"sensor":72}',
                ),
                GenericStore(
                    engine="test",
                    entity_type="state",
                    entity_id="foreign",
                    user_id="subject-b",
                    data_json='{"sensor":99}',
                ),
            ]
        )
        db.commit()
        adapter = GenericStoreRightsAdapter(db)
        exported = adapter.process(RightsOperation.ACCESS, "subject-a", "job-a")
        assert exported.record_count == 1
        assert "owned" in str(exported.artifact)
        assert "foreign" not in str(exported.artifact)
        erased = adapter.process(RightsOperation.ERASURE, "subject-a", "job-a")
        assert erased.record_count == 1
        assert db.query(GenericStore).filter(GenericStore.user_id == "subject-b").count() == 1


def test_generic_store_adapter_covers_the_subjects_seats_in_other_hosts_rooms(
    tmp_path: Path,
) -> None:
    """A place in a room another account hosts is exported and erased with the subject.

    Only the subject's own seat goes: the room stays for its host and other members, and
    another member's note is neither exported nor touched.
    """
    families = next(c.families for c in COMPONENTS if c.id == "CMP-GENERIC")
    assert "group_room_seats_in_rooms_hosted_by_others" in families
    engine = create_engine(sqlite_url_for_path(tmp_path / "app.db"))
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        mgr = GroupRoomManager(db)
        theirs = mgr.create_room("host-b").room_id
        for uid in ("subject-a", "subject-c"):
            mgr.join_room(theirs, uid, uid)
        mgr.start_room(theirs, "host-b")
        mgr.check_in(theirs, "subject-a", calm=4, note="mine")
        mgr.check_in(theirs, "subject-c", calm=2, note="not mine")
        own = mgr.create_room("subject-a").room_id
        owned = db.query(GenericStore).filter(GenericStore.user_id == "subject-a").count()
        adapter = GenericStoreRightsAdapter(db)

        exported = adapter.process(RightsOperation.ACCESS, "subject-a", "job-a")
        seats = [row for row in exported.artifact or [] if row["entity_type"] == "room_seat"]
        assert [row["entity_id"] for row in seats] == [theirs]
        assert seats[0]["data"]["seat"]["note"] == "mine"
        assert "not mine" not in str(exported.artifact)
        assert exported.record_count == owned + 1

        erased = adapter.process(RightsOperation.ERASURE, "subject-a", "job-a")
        assert erased.record_count == owned + 1
        room = mgr.get_room(theirs)
        assert room is not None
        assert [(p.user_id, p.note) for p in room.participants] == [("subject-c", "not mine")]
        assert mgr.get_room(own) is None
        again = adapter.process(RightsOperation.ACCESS, "subject-a", "job-b")
        assert again.record_count == 0


@pytest.mark.parametrize("operation", [RightsOperation.ACCESS, RightsOperation.PORTABILITY])
def test_a_hosts_export_shows_its_rooms_only_as_the_host_may_see_them(
    tmp_path: Path, operation: RightsOperation
) -> None:
    """A hosted room is exported as the host's view: no unshared values, choices or state.

    ``b`` keeps everything private, ``c`` shares only into the averages, ``d`` shares the
    score with the room and self-report with the host: only ``d``'s values may appear.
    """
    engine = create_engine(sqlite_url_for_path(tmp_path / "app.db"))
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        mgr = GroupRoomManager(db)
        rid = mgr.create_room("host-a").room_id
        members = (
            ("guest-b", "none", "none", 81.5, 1, "B PRIVATE NOTE"),
            ("guest-c", "aggregate", "aggregate", 64.0, 3, "C AGGREGATE NOTE"),
            ("guest-d", "room", "host", 70.0, 2, "D NOTE FOR THE HOST"),
        )
        for uid, share, report_share, _, _, _ in members:
            mgr.join_room(rid, uid, uid)
            mgr.set_share(rid, uid, share)
            mgr.set_self_report_share(rid, uid, report_share)
        mgr.start_room(rid, "host-a")
        for uid, _, _, score, calm, note in members:
            mgr.update_evs(rid, uid, score)
            mgr.check_in(rid, uid, calm=calm, note=note)

        exported = GenericStoreRightsAdapter(db).process(operation, "host-a", "job-host")

    rooms = [row["data"] for row in exported.artifact or [] if row["entity_type"] == "room"]
    assert len(rooms) == 1
    seats = {seat["user_id"]: seat for seat in rooms[0]["participants"]}
    assert (seats["guest-d"]["evs_score"], seats["guest-d"]["calm"]) == (70.0, 2)
    assert seats["guest-d"]["note"] == "D NOTE FOR THE HOST"
    for uid in ("guest-b", "guest-c"):
        assert (seats[uid]["evs_score"], seats[uid]["calm"], seats[uid]["note"]) == (None,) * 3
    assert all("share" not in seat and "self_report_share" not in seat for seat in seats.values())
    text = json.dumps(exported.artifact)
    for secret in ("81.5", "64.0", "B PRIVATE NOTE", "C AGGREGATE NOTE", "release", "announced"):
        assert secret not in text


def test_generic_store_access_unseals_payload_and_redacts_credentials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sealed generic-store payloads are exported unsealed with credential fields removed."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "test-phi-key")
    engine = create_engine(sqlite_url_for_path(tmp_path / "app.db"))
    Base.metadata.create_all(engine)
    sealed = field_seal.seal(
        json.dumps(
            {
                "sensor": 72,
                "access_token": "must-not-export",
                "nested": {"refresh_token": "also-secret", "visible": True},
            }
        )
    )
    with Session(engine) as db:
        db.add(
            GenericStore(
                engine="therapy",
                entity_type="state",
                entity_id="sealed-owned",
                user_id="subject-a",
                data_json=sealed,
            )
        )
        db.commit()

        exported = GenericStoreRightsAdapter(db).process(
            RightsOperation.ACCESS,
            "subject-a",
            "job-a",
        )

    assert exported.artifact is not None
    payload = exported.artifact[0]["data"]
    assert payload == {"sensor": 72, "nested": {"visible": True}}


def test_auxiliary_session_adapter_exports_and_erases_only_owned_recordings(
    tmp_path: Path,
) -> None:
    """Session recordings are exported and erased for the owner only."""
    store = SessionStore(tmp_path / "sessions.db")
    owned = store.create(protocol_id="calm", user_id="subject-a")
    foreign = store.create(protocol_id="focus", user_id="subject-b")
    store.add_recording_sample(owned.id, RecordingSample(t_s=0.0, heart_rate=72.0))
    store.add_recording_sample(foreign.id, RecordingSample(t_s=0.0, heart_rate=99.0))
    adapter = AuxiliaryStoreRightsAdapter(lambda: store)

    exported = adapter.process(RightsOperation.ACCESS, "subject-a", "job-a")
    assert exported.record_count == 2
    assert "72.0" in str(exported.artifact)
    assert "99.0" not in str(exported.artifact)
    erased = adapter.process(RightsOperation.ERASURE, "subject-a", "job-a")
    assert erased.record_count == 2
    assert store.get(owned.id) is None
    assert store.get(foreign.id) is not None
    store.close()


def test_active_legal_hold_prevents_component_erasure_until_authorized_release(
    tmp_path: Path,
) -> None:
    """A legal hold retains the component and only its authority can release it."""
    store = _store(tmp_path / "rights.db")
    adapters = _adapters()
    coordinator = RightsCoordinator(store, adapters)
    review_at = (datetime.now(UTC) + timedelta(days=30)).isoformat()
    hold_id = store.record_hold(
        "subject-a",
        "CMP-ORM",
        reason_code="billing.statutory_record",
        authority_code="privacy.owner",
        authority_version="2026-07-30.1",
        review_at=review_at,
    )
    job = coordinator.create_job("subject-a", RightsOperation.ERASURE, "hold-1")
    outcome = coordinator.run_job("subject-a", job["job_id"])
    assert outcome is not None
    orm = next(row for row in outcome.receipt["components"] if row["component_id"] == "CMP-ORM")
    assert orm["component_status"] == "retained"
    assert orm["action_code"] == "hold.billing.statutory_record"
    assert orm["next_review_at"] == review_at
    assert next(adapter for adapter in adapters if adapter.component_id == "CMP-ORM").calls == 0
    assert not store.release_hold(hold_id, authority_code="wrong.authority")
    assert store.release_hold(hold_id, authority_code="privacy.owner")
    with pytest.raises(ValueError, match="restore tombstones"):
        store.record_hold(
            "subject-a",
            "CMP-BACKUP",
            reason_code="billing.statutory_record",
            authority_code="privacy.owner",
            authority_version="2026-07-30.1",
            review_at=review_at,
        )


def test_central_erasure_purges_choices_but_retains_coded_request_evidence(
    tmp_path: Path,
) -> None:
    """Central erasure purges grants and restrictions and keeps coded request evidence."""
    store = _store(tmp_path / "rights.db")
    store.record_grant(
        "subject-a",
        "PUR-DEVICE",
        notice_version_for("PUR-DEVICE"),
        granted=True,
        decision_code="test.granted",
    )
    store.set_restriction(
        "subject-a",
        "PUR-DEVICE",
        "objection",
        active=True,
        decision_code="test.objected",
    )
    result = CentralRightsAdapter(store).process(
        RightsOperation.ERASURE,
        "subject-a",
        "job-a",
    )
    assert result.status == ComponentStatus.RETAINED
    assert result.record_count == 3
    assert store.latest_grants("subject-a") == []
    assert store.latest_restrictions("subject-a") == []


def test_receipt_validator_rejects_personal_value_fields() -> None:
    """A receipt containing a personal-value key is rejected."""
    components = [
        {
            "component_id": component.id,
            "component_status": "completed",
            "action_code": "test.completed",
            "record_count": 0,
            "artifact_digest": None,
            "exception_code": None,
            "retryable": False,
            "next_review_at": None,
        }
        for component in COMPONENTS
    ]
    receipt: dict[str, Any] = {
        "schema_version": "fluctara.rights.receipt.v1",
        "components": components,
        "email": "must-not-appear@example.invalid",
    }
    with pytest.raises(ValueError, match="prohibited receipt field"):
        validate_receipt(receipt)


def test_component_registry_definitions_are_immutable() -> None:
    """Component definitions cannot be mutated at runtime."""
    field_name = "id"
    with pytest.raises(FrozenInstanceError):
        setattr(COMPONENTS[0], field_name, "CMP-CHANGED")
