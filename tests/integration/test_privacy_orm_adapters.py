# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy rights adapters over the application database and services
"""Exercise the ORM, generic, session, device, telemetry and central rights adapters.

The application schema comes from the ORM metadata on a file-backed SQLite
database, sessions from the real session store, device state from the real
compatibility service and choices from the rights journal. Store failures are
raised by SQLite triggers so rollback is observed on the tables production uses.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.billing.sqlite_store import SQLiteBillingStore
from fluctara.context.contracts import ContextEventCreate
from fluctara.context.policy import CONTEXT_SCHEMA_VERSION
from fluctara.context.store import ContextProfileStore
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import (
    AuditEntry,
    Base,
    BiometricRecord,
    ContextEventRecord,
    EntSession,
    GenericStore,
    GroupSession,
    Preset,
    User,
)
from fluctara.db.sessions import SessionStore
from fluctara.devices.wearables_compat import WearablesCompatibilityService
from fluctara.privacy.adapters import (
    AuxiliaryStoreRightsAdapter,
    CentralRightsAdapter,
    DeviceRightsAdapter,
    GenericStoreRightsAdapter,
    ProcessorRightsAdapter,
    SQLAlchemyRightsAdapter,
    SQLiteBillingRightsAdapter,
    build_default_adapters,
    enabled_telemetry_processors,
)
from fluctara.privacy.orm_store import ORMPrivacyStore
from fluctara.privacy.registry import COMPONENT_BY_ID, MANIFEST_VERSION, PURPOSE_REGISTRY_VERSION
from fluctara.privacy.rights import (
    ComponentStatus,
    RightsCoordinator,
    RightsJobStore,
    RightsOperation,
)
from tests.unit.privacy_rights_support import open_store

SUBJECT = "subject-a"
QUIET = "subject-q"
FOREIGN = "subject-b"


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Session]:
    """Open a file-backed application database created from the ORM metadata."""
    engine = create_engine(sqlite_url_for_path(tmp_path / "app.db"))
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _account(db: Session, user_id: str, *, sessions: int, samples: int) -> None:
    """Add one account with ``sessions`` sessions, each holding ``samples`` samples."""
    db.add(
        User(
            id=user_id,
            email=f"{user_id}@example.test",
            display_name=user_id,
            password_hash=f"hash-secret-{user_id}",
        )
    )
    db.flush()
    db.add(Preset(user_id=user_id, name=f"preset-{user_id}"))
    for index in range(sessions):
        session_id = f"{user_id[-1]}-session-{index}"
        db.add(EntSession(id=session_id, user_id=user_id, protocol_id="calm"))
        db.flush()
        db.add_all(
            BiometricRecord(session_id=session_id, heart_rate=60.0 + sample)
            for sample in range(samples)
        )
    db.commit()


def _count(db: Session, model: type[Any]) -> int:
    """Count every row of ``model``."""
    return int(db.scalar(select(func.count()).select_from(model)) or 0)


def test_orm_export_follows_sessions_biometrics_and_hosted_groups(db: Session) -> None:
    """Access returns only the subject's rows, without credential columns."""
    _account(db, SUBJECT, sessions=1, samples=2)
    _account(db, QUIET, sessions=1, samples=0)
    _account(db, FOREIGN, sessions=1, samples=1)
    db.add(GroupSession(host_user_id=SUBJECT, protocol_id="calm"))
    db.commit()
    adapter = SQLAlchemyRightsAdapter(db)

    exported = adapter.process(RightsOperation.ACCESS, SUBJECT, "job-a")
    assert exported.status == ComponentStatus.COMPLETED
    assert isinstance(exported.artifact, dict)
    assert {"users", "presets", "ent_sessions", "biometric_records", "group_sessions"} <= set(
        exported.artifact
    )
    assert exported.record_count == sum(len(rows) for rows in exported.artifact.values())
    assert [row["heart_rate"] for row in exported.artifact["biometric_records"]] == [60.0, 61.0]
    rendered = str(exported.artifact)
    assert "hash-secret" not in rendered
    assert FOREIGN not in rendered

    quiet = adapter.process(RightsOperation.PORTABILITY, QUIET, "job-b")
    assert isinstance(quiet.artifact, dict)
    assert "ent_sessions" in quiet.artifact
    assert "biometric_records" not in quiet.artifact
    assert "group_sessions" not in quiet.artifact
    assert adapter.process(RightsOperation.ACCESS, "nobody", "job-c").artifact == {}


def test_orm_export_includes_recorded_network_values_and_audit_metadata(db: Session) -> None:
    """Consent evidence and audit entries are exported with the IP address recorded for them."""
    _account(db, SUBJECT, sessions=0, samples=0)
    _account(db, FOREIGN, sessions=0, samples=0)
    consents = ORMPrivacyStore(db)
    consents.record_consent(SUBJECT, "analytics", True, ip_address="203.0.113.7")
    consents.record_consent(FOREIGN, "analytics", True, ip_address="198.51.100.4")

    exported = SQLAlchemyRightsAdapter(db).process(RightsOperation.ACCESS, SUBJECT, "job-a")
    assert isinstance(exported.artifact, dict)
    assert [row["ip_address"] for row in exported.artifact["consent_records"]] == ["203.0.113.7"]
    assert [
        (row["action"], row["resource_id"], row["ip_address"])
        for row in exported.artifact["audit_entries"]
    ] == [("consent_recorded", "analytics", "203.0.113.7")]
    assert "198.51.100.4" not in str(exported.artifact)


def test_orm_export_includes_personal_context_and_erasure_removes_it(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stored context event appears decrypted in the export and is erased with the account."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "privacy-orm-key")
    now = datetime(2026, 9, 15, 10, tzinfo=UTC)
    _account(db, SUBJECT, sessions=0, samples=0)
    ContextProfileStore(db, now=lambda: now).append(
        SUBJECT,
        ContextEventCreate.model_validate(
            {
                "idempotency_key": "context-1",
                "expected_revision": 0,
                "schema_version": CONTEXT_SCHEMA_VERSION,
                "notice_version": PURPOSE_REGISTRY_VERSION,
                "fields": [
                    {
                        "field_id": "CTX-SELF-REPORT",
                        "state": "value",
                        "observed_at": now,
                        "expires_at": now + timedelta(minutes=30),
                        "uncertainty": 0.1,
                        "value": "ready",
                        "source": "self_report",
                        "quality": "declared",
                    }
                ],
            }
        ),
    )
    adapter = SQLAlchemyRightsAdapter(db)

    exported = adapter.process(RightsOperation.ACCESS, SUBJECT, "job-a")
    assert isinstance(exported.artifact, dict)
    (personal,) = exported.artifact["personal_profiles"]
    assert personal["context_profile"] is not None
    assert "ready" in str(personal)

    erased = adapter.process(RightsOperation.ERASURE, SUBJECT, "job-b")
    assert erased.status == ComponentStatus.COMPLETED
    assert _count(db, ContextEventRecord) == 0


def test_orm_erasure_retains_audit_and_rolls_back_as_one_unit(db: Session) -> None:
    """Erasure is atomic, keeps audit metadata and never touches another account."""
    _account(db, SUBJECT, sessions=2, samples=1)
    _account(db, QUIET, sessions=0, samples=0)
    _account(db, FOREIGN, sessions=1, samples=1)
    db.add(AuditEntry(user_id=SUBJECT, action="privacy.export"))
    db.commit()
    adapter = SQLAlchemyRightsAdapter(db)

    db.execute(
        text(
            "CREATE TRIGGER hold_presets BEFORE DELETE ON presets "
            "BEGIN SELECT RAISE(ABORT, 'presets are held'); END"
        )
    )
    db.commit()
    with pytest.raises(IntegrityError, match="presets are held"):
        adapter.process(RightsOperation.ERASURE, SUBJECT, "job-a")
    assert _count(db, BiometricRecord) == 3
    assert db.get(User, SUBJECT) is not None
    db.execute(text("DROP TRIGGER hold_presets"))
    db.commit()

    erased = adapter.process(RightsOperation.ERASURE, SUBJECT, "job-b")
    assert erased.status == ComponentStatus.RETAINED
    assert erased.action_code == "orm.erased_audit_retained"
    assert erased.next_review_at == "owner_decision_required"
    assert erased.record_count == 1 + 2 + 1 + 2 + 1
    assert _count(db, AuditEntry) == 1
    assert _count(db, BiometricRecord) == 1
    assert db.get(User, FOREIGN) is not None

    quiet = adapter.process(RightsOperation.ERASURE, QUIET, "job-c")
    assert quiet.status == ComponentStatus.COMPLETED
    assert quiet.action_code == "orm.erased"
    assert quiet.record_count == 2


def test_orm_rectification_binds_journal_evidence_and_other_operations_are_coded(
    db: Session, tmp_path: Path
) -> None:
    """Rectification needs recorded evidence; choice operations apply centrally."""
    store = open_store(tmp_path / "rights.db")
    job = store.create_job(SUBJECT, RightsOperation.RECTIFICATION, "rectify-a")
    evidence = store.record_rectification_evidence(
        SUBJECT, job["job_id"], {"display_name": "Old"}, {"display_name": "New"}
    )

    rectified = SQLAlchemyRightsAdapter(db, store).process(
        RightsOperation.RECTIFICATION, SUBJECT, job["job_id"]
    )
    assert rectified.status == ComponentStatus.COMPLETED
    assert rectified.action_code == "orm.rectification_boundary_applied"
    assert rectified.record_count == 1
    assert rectified.artifact_digest == evidence["artifact_digest"]
    assert rectified.prior_artifact_digest == evidence["prior_artifact_digest"]
    for adapter, job_id in (
        (SQLAlchemyRightsAdapter(db, store), "other"),
        (SQLAlchemyRightsAdapter(db), job["job_id"]),
    ):
        missing = adapter.process(RightsOperation.RECTIFICATION, SUBJECT, job_id)
        assert missing.status == ComponentStatus.FAILED
        assert missing.exception_code == "rectification.evidence_missing"

    adapter = SQLAlchemyRightsAdapter(db, store)
    for operation in (
        RightsOperation.RESTRICTION,
        RightsOperation.OBJECTION,
        RightsOperation.WITHDRAWAL,
        RightsOperation.RETENTION,
    ):
        assert adapter.process(operation, SUBJECT, "job-b").action_code == (
            "orm.central_state_applied"
        )
    unsupported = adapter.process(RightsOperation.RESTORE_RECONCILIATION, SUBJECT, "job-c")
    assert unsupported.status == ComponentStatus.NOT_APPLICABLE


def test_generic_and_session_adapters_apply_choices_and_roll_back_failed_erasure(
    db: Session, tmp_path: Path
) -> None:
    """Generic erasure is atomic; choice operations change no stored rows."""
    db.add(
        GenericStore(
            engine="test", entity_type="state", entity_id="owned", user_id=SUBJECT, data_json="{}"
        )
    )
    db.execute(
        text(
            "CREATE TRIGGER hold_generic BEFORE DELETE ON generic_store "
            "BEGIN SELECT RAISE(ABORT, 'generic rows are held'); END"
        )
    )
    db.commit()
    generic = GenericStoreRightsAdapter(db)
    with pytest.raises(IntegrityError, match="generic rows are held"):
        generic.process(RightsOperation.ERASURE, SUBJECT, "job-a")
    assert _count(db, GenericStore) == 1
    assert generic.process(RightsOperation.RESTRICTION, SUBJECT, "job-b").action_code == (
        "generic.central_state_applied"
    )

    sessions = SessionStore(tmp_path / "sessions.db")
    try:
        owned = sessions.create(protocol_id="calm", user_id=SUBJECT)
        auxiliary = AuxiliaryStoreRightsAdapter(lambda: sessions)
        applied = auxiliary.process(RightsOperation.OBJECTION, SUBJECT, "job-c")
        assert applied.action_code == "auxiliary.central_state_applied"
        assert sessions.get(owned.id) is not None
    finally:
        sessions.close()


def test_device_adapter_fails_closed_on_a_broken_service_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A service without the hook fails coded; a malformed result raises at the boundary."""
    missing = DeviceRightsAdapter(object).process(RightsOperation.ACCESS, SUBJECT, "job-a")
    assert missing.status == ComponentStatus.FAILED
    assert missing.exception_code == "contract.missing"
    service = WearablesCompatibilityService()
    monkeypatch.setattr(service, "rights_process", lambda *_arguments: ["not", "a", "mapping"])
    with pytest.raises(TypeError, match="must be a mapping"):
        DeviceRightsAdapter(lambda: service).process(RightsOperation.ACCESS, SUBJECT, "job-b")


def test_telemetry_processors_are_named_from_configuration_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Processor names come from configured endpoints and gate the telemetry component."""
    monkeypatch.delenv("FLUCTARA_SENTRY_DSN", raising=False)
    monkeypatch.delenv("FLUCTARA_OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert enabled_telemetry_processors() == []
    disabled = ProcessorRightsAdapter(enabled_telemetry_processors).process(
        RightsOperation.ERASURE, SUBJECT, "job-a"
    )
    assert disabled.status == ComponentStatus.NOT_APPLICABLE
    assert disabled.action_code == "telemetry.disabled"

    monkeypatch.setenv("FLUCTARA_SENTRY_DSN", "https://key@sentry.example.test/1")
    monkeypatch.setenv("FLUCTARA_OTEL_EXPORTER_OTLP_ENDPOINT", "https://otel.example.test")
    assert enabled_telemetry_processors() == ["sentry", "otlp"]
    enabled = ProcessorRightsAdapter(enabled_telemetry_processors).process(
        RightsOperation.ACCESS, SUBJECT, "job-b"
    )
    assert enabled.status == ComponentStatus.FAILED
    assert enabled.record_count == 2
    assert "sentry.example.test" not in str(enabled)


def test_central_adapter_exports_choices_and_applies_other_operations(tmp_path: Path) -> None:
    """Choice export reads the journal; non-export operations are recorded centrally."""
    store: RightsJobStore = open_store(tmp_path / "rights.db")
    adapter = CentralRightsAdapter(store)
    exported = adapter.process(RightsOperation.PORTABILITY, SUBJECT, "job-a")
    assert exported.status == ComponentStatus.COMPLETED
    assert exported.artifact == {"grants": [], "restrictions": []}
    assert adapter.process(RightsOperation.RESTRICTION, SUBJECT, "job-b").action_code == (
        "rights.central_state_applied"
    )


def test_default_adapters_cover_the_manifest_and_bind_the_grant_email(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The production adapter set satisfies the coordinator and finds grants by account email."""
    billing_path = tmp_path / "billing.db"
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_path))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    _account(db, SUBJECT, sessions=0, samples=0)
    billing = SQLiteBillingStore(str(billing_path))
    try:
        billing.upsert_grants(
            [
                {
                    "email": f"{SUBJECT}@example.test",
                    "tier": "PRO",
                    "reason": "founder",
                    "expires_at": None,
                    "created_at": "2026-09-01T00:00:00+00:00",
                }
            ]
        )
    finally:
        billing.close()
    store = open_store(tmp_path / "rights.db")

    adapters = build_default_adapters(db, store)
    assert {adapter.component_id for adapter in adapters} == set(COMPONENT_BY_ID)
    assert {adapter.manifest_version for adapter in adapters} == {MANIFEST_VERSION}
    RightsCoordinator(store, adapters)
    billing_adapter = next(
        adapter for adapter in adapters if isinstance(adapter, SQLiteBillingRightsAdapter)
    )
    exported = billing_adapter.process(RightsOperation.ACCESS, SUBJECT, "job-a")
    assert isinstance(exported.artifact, dict)
    assert [grant["email"] for grant in exported.artifact["grants"]] == [f"{SUBJECT}@example.test"]
