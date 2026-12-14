# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy rights completeness, export and erasure tests
"""Verify GDPR schema completeness, owner-scoped export and erasure, and resumable receipts."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.billing.sqlite_store import SQLiteBillingStore
from fluctara.contracts.self_tracking_results import (
    PeriodObservationCreate,
    StudyEventCreate,
)
from fluctara.contracts.self_tracking_study import (
    AdverseSeverity,
    EventKind,
    FrozenOutcomeRegistry,
    FrozenProgramme,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import SEALED_PAYLOAD_PREFIX
from fluctara.db.models import (
    Base,
    BiometricRecord,
    BodyProfileRecord,
    BodyProfileRevisionRecord,
    ConstraintCandidateRecord,
    ContextEventRecord,
    ContextProfileRecord,
    CosmicLabExplorationRecord,
    CosmicLabRevisionRecord,
    CosmicLabTombstoneRecord,
    EvidenceFrameKeyRecord,
    EvidenceFrameRecord,
    GroupSession,
    OperationalAlertRecord,
    OperationalObservationRecord,
    OperationalPageRecord,
    PersonalDataFieldTombstoneRecord,
    ProgrammeRecord,
    QualificationClaimRecord,
    SelfTrackingEventRecord,
    SelfTrackingPeriodRecord,
    SelfTrackingStudyRecord,
    SessionHistoryAnnotationRecord,
    SessionHistoryRecord,
    SessionHistorySyncRecord,
    StudioProjectRecord,
    StudioRevisionRecord,
    User,
)
from fluctara.experiments.assignment import build_protocol
from fluctara.experiments.store import SelfTrackingStudyStore
from fluctara.platform.email_change_records import (
    approve_email_change_authority,
    confirm_email_change,
    ensure_email_change_schema,
    issue_email_change,
)
from fluctara.platform.user_store_provider import get_user_store, reset_user_store
from fluctara.privacy.adapters import (
    NON_PERSONAL_OR_SEPARATE_AUTHORITY_TABLES,
    SQLAlchemyRightsAdapter,
    SQLiteAuthRightsAdapter,
    SQLiteBillingRightsAdapter,
    build_default_adapters,
)
from fluctara.privacy.rights import AdapterResult, ComponentStatus, RightsJobStore, RightsOperation
from tests.unit.test_experiment_assignment import NOW as STUDY_NOW
from tests.unit.test_experiment_assignment import _request as _study_request

_TEST_PHI_KEY = "privacy-completeness-test-phi-key-0123456789"


_NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


@pytest.fixture
def orm_db(tmp_path: Path) -> Iterator[Session]:
    """Provide an isolated SQLAlchemy SQLite session with all ORM tables created."""
    engine = create_engine(sqlite_url_for_path(tmp_path / "orm.db"))
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        yield session
    engine.dispose()


def test_every_orm_table_is_covered_or_explicitly_classified_for_privacy() -> None:
    """Every SQLAlchemy table in Base.metadata is covered by CMP-ORM or explicitly classified."""
    orm_covered: set[str] = {
        model.__tablename__ for model in SQLAlchemyRightsAdapter._DIRECT_TABLES
    }
    orm_covered.update(
        {
            BiometricRecord.__tablename__,
            GroupSession.__tablename__,
            BodyProfileRecord.__tablename__,
            BodyProfileRevisionRecord.__tablename__,
            ContextProfileRecord.__tablename__,
            ContextEventRecord.__tablename__,
            PersonalDataFieldTombstoneRecord.__tablename__,
        }
    )
    all_tables = set(Base.metadata.tables)
    unclassified = all_tables - (orm_covered | NON_PERSONAL_OR_SEPARATE_AUTHORITY_TABLES)
    assert unclassified == set(), f"Unclassified ORM tables: {sorted(unclassified)}"

    # Every non-audit table in _DIRECT_TABLES must also be deleted on erasure.
    retained_audit = {m.__tablename__ for m in SQLAlchemyRightsAdapter._RETAINED_AUDIT_MODELS}
    delete_tables = {m.__tablename__ for m in SQLAlchemyRightsAdapter._DELETE_ORDER}
    direct_deletable = {
        m.__tablename__ for m in SQLAlchemyRightsAdapter._DIRECT_TABLES
    } - retained_audit
    missing_from_delete = direct_deletable - delete_tables
    assert missing_from_delete == set(), (
        f"Missing from _DELETE_ORDER: {sorted(missing_from_delete)}"
    )


def test_post_email_change_auth_export_and_erasure_succeed_with_foreign_keys_on(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An account that completed a verified email change exports and erases without FK errors."""
    auth_db = tmp_path / "auth.db"
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    reset_user_store()
    try:
        store = get_user_store()
        user = store.create_user("before@example.test", "Owner", "strong-password-1")
        approver = store.create_user("op@example.test", "Operator", "strong-password-2")
        with closing(sqlite3.connect(auth_db)) as conn, conn:
            conn.row_factory = sqlite3.Row
            ensure_email_change_schema(conn)
            issued = issue_email_change(
                conn,
                user_id=user.id,
                new_email="after@example.test",
            )
            assert issued is not None
            confirmed = confirm_email_change(
                conn,
                user_id=user.id,
                new_email="after@example.test",
                raw_token=issued.token,
            )
            assert confirmed is not None
            assert approve_email_change_authority(
                conn,
                user_id=user.id,
                approver_user_id=approver.id,
                change_id=confirmed.id,
                authority="grant",
            )
            conn.commit()

        adapter = SQLiteAuthRightsAdapter(str(auth_db))
        exported = adapter.process(RightsOperation.ACCESS, user.id, "job-email-change-export")
        assert exported.status == ComponentStatus.COMPLETED
        assert isinstance(exported.artifact, dict)
        assert "email_change_requests" in exported.artifact
        assert "email_change_reservations" in exported.artifact
        assert "email_change_approvals" in exported.artifact

        erased = adapter.process(RightsOperation.ERASURE, user.id, "job-email-change-erase")
        assert erased.status in {ComponentStatus.COMPLETED, ComponentStatus.RETAINED}

        with closing(sqlite3.connect(auth_db)) as conn, conn:
            for tbl in (
                "users",
                "email_change_requests",
                "email_change_reservations",
            ):
                count = conn.execute(
                    f"SELECT COUNT(*) FROM {tbl} WHERE {'id' if tbl == 'users' else 'user_id'} = ?",
                    (user.id,),
                ).fetchone()[0]
                assert count == 0, f"{tbl} still holds rows for erased subject"
            approvals_left = conn.execute(
                "SELECT COUNT(*) FROM email_change_approvals WHERE change_id = ?",
                (confirmed.id,),
            ).fetchone()[0]
            assert approvals_left == 0
    finally:
        reset_user_store()


def test_orm_adapter_exports_unseals_and_erases_owner_scoped_records(
    orm_db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Owner-scoped history, studio, lab, experiments, evidence, and ops rows export and erase."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", _TEST_PHI_KEY)
    subject = "subject-1"
    other = "subject-2"

    for owner in (subject, other):
        orm_db.add(
            User(
                id=owner,
                email=f"{owner}@example.test",
                display_name=owner,
                password_hash="not-used-in-orm-rights-test",
            )
        )
        orm_db.add(
            SessionHistoryRecord(
                history_id=f"hist-{owner}",
                owner_id=owner,
                idempotency_key=f"idk-h-{owner}",
                request_sha256="a" * 64,
                snapshot_ciphertext="enc:v1:snap",
                revision=1,
                created_at=_NOW,
                updated_at=_NOW,
            )
        )
        orm_db.add(
            SessionHistoryAnnotationRecord(
                annotation_id=f"ann-{owner}",
                history_id=f"hist-{owner}",
                owner_id=owner,
                idempotency_key=f"idk-a-{owner}",
                request_sha256="b" * 64,
                kind="reflection",
                content_ciphertext="enc:v1:note",
                created_at=_NOW,
            )
        )
        orm_db.add(
            SessionHistorySyncRecord(
                owner_id=owner,
                device_id="dev-1",
                operation_id=f"op-{owner}",
                request_sha256="c" * 64,
                response_json="{}",
                created_at=_NOW,
            )
        )
        orm_db.add(
            StudioProjectRecord(
                owner_id=owner,
                project_id=f"proj-{owner}",
                current_revision=1,
                created_at=_NOW,
                updated_at=_NOW,
            )
        )
        orm_db.add(
            StudioRevisionRecord(
                owner_id=owner,
                project_id=f"proj-{owner}",
                revision=1,
                idempotency_key=f"idk-s-{owner}",
                request_sha256="d" * 64,
                content_sha256="e" * 64,
                content_ciphertext="enc:v1:proj",
                created_at=_NOW,
            )
        )
        orm_db.add(
            CosmicLabExplorationRecord(
                exploration_id=f"exp-{owner}",
                owner_id=owner,
                current_revision=1,
                created_at=_NOW,
                updated_at=_NOW,
            )
        )
        orm_db.add(
            CosmicLabRevisionRecord(
                exploration_id=f"exp-{owner}",
                owner_id=owner,
                revision=1,
                idempotency_key=f"idk-c-{owner}",
                request_sha256="f" * 64,
                content_sha256="0" * 64,
                snapshot_ciphertext="enc:v1:lab",
                created_at=_NOW,
            )
        )
        orm_db.add(
            CosmicLabTombstoneRecord(
                exploration_id=f"exp-del-{owner}",
                owner_id=owner,
                idempotency_key=f"idk-ct-{owner}",
                request_sha256="1" * 64,
                deleted_revisions=1,
                final_content_sha256="2" * 64,
                deleted_at=_NOW,
            )
        )
        orm_db.add(
            ConstraintCandidateRecord(
                owner_id=owner,
                candidate_id=f"cand-{owner}",
                programme_id="prog-1",
                programme_version="1.0.0",
                idempotency_key=f"idk-cc-{owner}",
                request_sha256="3" * 64,
                registration_json="{}",
                created_at=_NOW,
            )
        )
        orm_db.add(
            EvidenceFrameKeyRecord(
                owner_id=owner,
                frame_id=f"frame-{owner}",
                received_at=_NOW,
                payload_sha256="4" * 64,
            )
        )
        orm_db.add(
            EvidenceFrameRecord(
                received_at=_NOW,
                owner_id=owner,
                frame_id=f"frame-{owner}",
                stream_id="stream-1",
                frame_type="eeg",
                source_id="src-1",
                privacy_class="sensitive",
                time_role="sample",
                time_origin="device",
                time_domain_id="dom-1",
                time_epoch_id="ep-1",
                time_ticks="100",
                payload_sha256="4" * 64,
                payload_json="{}",
            )
        )
        orm_db.add(
            OperationalObservationRecord(
                event_id=f"obs-{owner}",
                owner_id=owner,
                idempotency_key=f"idk-oo-{owner}",
                request_sha256="5" * 64,
                domain="audio",
                signal="latency",
                severity="info",
                outcome="ok",
                correlation_sha256="6" * 64,
                occurred_at=_NOW,
                recorded_at=_NOW,
                expires_at=_NOW,
            )
        )
        orm_db.add(
            OperationalAlertRecord(
                alert_id=f"al-{owner}",
                owner_id=owner,
                incident_sha256="7" * 64,
                domain="audio",
                signal="latency",
                severity="warn",
                state="open",
                first_seen_at=_NOW,
                last_seen_at=_NOW,
            )
        )
        orm_db.add(
            OperationalPageRecord(
                page_id=f"pg-{owner}",
                owner_id=owner,
                alert_id=f"al-{owner}",
                state="queued",
                created_at=_NOW,
            )
        )
        orm_db.add(
            ProgrammeRecord(
                owner_id=owner,
                programme_id=f"prg-{owner}",
                slug=f"slug-{owner}",
                title="Custom",
            )
        )
        orm_db.add(
            QualificationClaimRecord(
                owner_id=owner,
                qualification_id=f"qual-{owner}",
                version=1,
                status="draft",
                target_sha256="8" * 64,
                claim_sha256=f"{owner[-1]}" * 64,
                claim_json="{}",
            )
        )
    orm_db.commit()

    # Seed sealed self-tracking study observation and event for subject.
    study_store = SelfTrackingStudyStore(orm_db)
    protocol = build_protocol(
        study_id="study-privacy-1",
        request=_study_request(),
        programme_a=FrozenProgramme(
            programme_id="programme.a",
            version="1.0.0",
            name="Programme A",
            content_sha256="a" * 64,
            qualification_id="qualification.a",
            qualification_version=1,
            qualification_sha256="c" * 64,
        ),
        programme_b=FrozenProgramme(
            programme_id="programme.b",
            version="1.0.0",
            name="Programme B",
            content_sha256="b" * 64,
            qualification_id="qualification.b",
            qualification_version=1,
            qualification_sha256="d" * 64,
        ),
        outcome_registry=FrozenOutcomeRegistry(
            registry_id="registry.personal",
            revision=1,
            registry_sha256="e" * 64,
            primary_outcome_id="outcome.focus",
            primary_outcome_label="Focus",
            unit="{score}",
            direction="higher_better",
        ),
        created_at=STUDY_NOW,
    )
    created = study_store.create(subject, protocol)
    first_period = protocol.schedule[0].period_index
    study_store.record_observation(
        subject,
        created.protocol.study_id,
        first_period,
        PeriodObservationCreate(
            protocol_sha256=created.protocol.protocol_sha256,
            adherence=0.0,
            missing_reason="private headache journal entry",
        ),
    )
    study_store.add_event(
        subject,
        created.protocol.study_id,
        StudyEventCreate(
            protocol_sha256=created.protocol.protocol_sha256,
            kind=EventKind.ADVERSE_EVENT,
            severity=AdverseSeverity.MILD,
            period_index=first_period,
            description="private mild tinnitus note",
        ),
    )

    # Raw self-tracking observation_json and event_json columns must be AES-GCM sealed at rest.
    raw_period = (
        orm_db.query(SelfTrackingPeriodRecord)
        .filter_by(owner_id=subject, period_index=first_period)
        .one()
    )
    raw_event = orm_db.query(SelfTrackingEventRecord).filter_by(owner_id=subject).one()
    assert raw_period.observation_json is not None
    assert raw_period.observation_json.startswith(SEALED_PAYLOAD_PREFIX)
    assert "headache" not in raw_period.observation_json
    assert raw_event.event_json.startswith(SEALED_PAYLOAD_PREFIX)
    assert "tinnitus" not in raw_event.event_json

    adapter = SQLAlchemyRightsAdapter(orm_db)
    exported = adapter.process(RightsOperation.ACCESS, subject, "job-orm-export")
    assert exported.status == ComponentStatus.COMPLETED
    assert isinstance(exported.artifact, dict)
    for expected_table in (
        "session_history_records",
        "session_history_annotations",
        "session_history_sync_operations",
        "studio_projects",
        "studio_revisions",
        "cosmic_lab_explorations",
        "cosmic_lab_revisions",
        "cosmic_lab_tombstones",
        "constraint_candidates",
        "self_tracking_studies",
        "self_tracking_periods",
        "self_tracking_events",
        "evidence_frame_keys",
        "evidence_frames",
        "operational_observations",
        "operational_alerts",
        "operational_pages",
        "programmes",
        "qualification_claims",
    ):
        assert expected_table in exported.artifact, f"Missing {expected_table} in GDPR export"
    # GDPR export unseals observation_json and event_json for the data subject.
    assert "headache" in str(exported.artifact["self_tracking_periods"])
    assert "tinnitus" in str(exported.artifact["self_tracking_events"])

    erased = adapter.process(RightsOperation.ERASURE, subject, "job-orm-erase")
    assert erased.status == ComponentStatus.COMPLETED
    assert orm_db.query(SessionHistoryRecord).filter_by(owner_id=subject).count() == 0
    assert orm_db.query(StudioProjectRecord).filter_by(owner_id=subject).count() == 0
    assert orm_db.query(SelfTrackingStudyRecord).filter_by(owner_id=subject).count() == 0
    # Other account's records stay untouched.
    assert orm_db.query(SessionHistoryRecord).filter_by(owner_id=other).count() == 1
    assert orm_db.query(StudioProjectRecord).filter_by(owner_id=other).count() == 1


def test_default_adapters_snapshot_authoritative_email_before_user_erasure(
    tmp_path: Path,
    orm_db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Billing adapter still finds email-keyed grants after ORM and auth adapters erase users."""
    auth_db = tmp_path / "auth.db"
    billing_db = tmp_path / "billing.db"
    mail_db = tmp_path / "mail.db"
    rights_db = tmp_path / "rights.db"
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(rights_db))
    reset_user_store()
    rights_store: RightsJobStore | None = None
    try:
        user = get_user_store().create_user("grant-owner@example.test", "Grant", "password-123")
        orm_db.add(
            User(
                id=user.id,
                email="grant-owner@example.test",
                display_name="Grant",
                password_hash="not-used-in-orm-rights-test",
            )
        )
        orm_db.commit()
        SQLiteBillingStore(str(billing_db))
        with closing(sqlite3.connect(billing_db)) as conn, conn:
            conn.execute(
                "INSERT INTO grants (email, tier, reason, expires_at, created_at) "
                "VALUES (?, ?, ?, NULL, ?)",
                ("grant-owner@example.test", "PRO", "statutory test", _NOW.isoformat()),
            )
            conn.commit()

        rights_store = RightsJobStore(str(rights_db))
        adapters = build_default_adapters(orm_db, rights_store)
        results = {
            adapter.component_id: adapter.process(
                RightsOperation.ERASURE, user.id, "job-email-snap"
            )
            for adapter in adapters
        }
        assert results["CMP-ORM"].status in {ComponentStatus.COMPLETED, ComponentStatus.RETAINED}
        assert results["CMP-AUTH"].status in {ComponentStatus.COMPLETED, ComponentStatus.RETAINED}
        assert results["CMP-BILLING"].status == ComponentStatus.RETAINED
        assert results["CMP-BILLING"].record_count >= 1
    finally:
        if rights_store is not None:
            rights_store.close()
        reset_user_store()


def test_resumed_erasure_with_fresh_coordinator_retains_email_keyed_billing_grant(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When billing fails after identity deletion, a fresh coordinator still attributes grants."""
    from fluctara.platform.store import UserStore as _AuthUserStore
    from fluctara.privacy.rights import JobStatus, RightsCoordinator

    auth_db = tmp_path / "auth.db"
    billing_db = tmp_path / "billing.db"
    rights_db = tmp_path / "rights.db"
    app_db = tmp_path / "app.db"
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_db))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(rights_db))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "resumed-erasure-phi-key-0123456789abcdef")

    auth_store = _AuthUserStore(str(auth_db))
    user = auth_store.create_user("billing-retry@example.test", "Retry User", "password-123456")
    SQLiteBillingStore(str(billing_db))
    with closing(sqlite3.connect(billing_db)) as bconn, bconn:
        bconn.execute(
            "INSERT INTO grants (email, tier, reason, expires_at, created_at) "
            "VALUES (?, ?, ?, NULL, ?)",
            ("billing-retry@example.test", "PRO", "resumed erasure test", _NOW.isoformat()),
        )
        bconn.commit()

    engine = create_engine(sqlite_url_for_path(app_db), connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as db:
        db.add(
            User(
                id=user.id,
                email="billing-retry@example.test",
                display_name="Retry User",
                password_hash="not-used-in-orm-rights-test",
            )
        )
        db.commit()

    rights_store = RightsJobStore(str(rights_db))
    try:
        job = rights_store.create_job(user.id, RightsOperation.ERASURE, "resume-billing-key-1")

        # Run 1: inject transient failure in CMP-BILLING AFTER CMP-ORM & CMP-AUTH delete user.
        with SessionLocal() as db1:
            adapters1 = build_default_adapters(db1, rights_store)
            for idx, ad in enumerate(adapters1):
                if ad.component_id == "CMP-BILLING":
                    assert isinstance(ad, SQLiteBillingRightsAdapter)

                    class _FailingOnceBilling:
                        """The real billing adapter, except that processing fails once."""

                        def __init__(self, wrapped: SQLiteBillingRightsAdapter) -> None:
                            self.component_id = wrapped.component_id
                            self.manifest_version = wrapped.manifest_version
                            self._wrapped = wrapped

                        def prepare_erasure(self, sid: str, jid: str) -> None:
                            self._wrapped.prepare_erasure(sid, jid)

                        def process(
                            self, operation: RightsOperation, subject_id: str, job_id: str
                        ) -> AdapterResult:
                            raise RuntimeError("transient billing store unavailable")

                    adapters1[idx] = _FailingOnceBilling(ad)
            coord1 = RightsCoordinator(rights_store, adapters1)
            run1 = coord1.run_job(user.id, job["job_id"])
            assert run1 is not None
            assert run1.receipt["status"] == JobStatus.PARTIAL.value

        # Both identity stores already deleted the user row; context retains the sealed email.
        assert auth_store.get_user(user.id) is None
        with SessionLocal() as db_chk:
            assert db_chk.get(User, user.id) is None
        assert rights_store.erasure_billing_email(user.id, job["job_id"]) == (
            "billing-retry@example.test"
        )
        raw_conn = sqlite3.connect(str(rights_db))
        try:
            raw_ctx = raw_conn.execute(
                "SELECT billing_email_sealed FROM rights_erasure_context WHERE job_id=?",
                (job["job_id"],),
            ).fetchone()
            assert raw_ctx is not None
            assert str(raw_ctx[0]).startswith("phi1:")
            assert "billing-retry@example.test" not in str(raw_ctx[0])
        finally:
            raw_conn.close()

        # Run 2: completely fresh coordinator resumes the partial job with zero in-memory snapshot.
        with SessionLocal() as db2:
            coord2 = RightsCoordinator(rights_store, build_default_adapters(db2, rights_store))
            run2 = coord2.run_job(user.id, job["job_id"])
            assert run2 is not None
            assert run2.receipt["status"] == JobStatus.COMPLETED.value
            billing_row = next(
                c for c in run2.receipt["components"] if c["component_id"] == "CMP-BILLING"
            )
            assert billing_row["component_status"] == ComponentStatus.RETAINED.value
            assert billing_row["action_code"] == "billing.owner_decision_required"
            assert billing_row["record_count"] >= 1

        # Durable lookup row is atomically destroyed once the erasure job completes.
        assert rights_store.erasure_billing_email(user.id, job["job_id"]) is None
    finally:
        rights_store.close()
        auth_store.close()
        engine.dispose()


def test_default_adapters_email_lookup_edges_and_blank_erasure_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cover auth.db missing/empty users lookup, job email fallbacks, and blank email skip."""
    auth_db = tmp_path / "empty_auth.db"
    sqlite3.connect(str(auth_db)).close()
    rights_db = tmp_path / "rights_edges.db"
    billing_db = tmp_path / "billing_edges.db"
    mail_db = tmp_path / "mail_edges.db"

    # Active billing DB with a grants table so CMP-BILLING runs its email resolution path.
    with closing(sqlite3.connect(str(billing_db))) as bconn, bconn:
        bconn.execute("CREATE TABLE grants (email TEXT, entitlement TEXT)")
        bconn.execute(
            "INSERT INTO grants (email, entitlement) VALUES (?, ?)",
            ("orm-only@example.test", "basic"),
        )
        bconn.execute(
            "INSERT INTO grants (email, entitlement) VALUES (?, ?)",
            ("persisted@example.test", "pro"),
        )
        bconn.commit()

    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(rights_db))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)

    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)
    rights_store = RightsJobStore(str(rights_db))
    try:
        # Blank email is silently ignored by record_erasure_billing_email (rights.py:509).
        job_blank = rights_store.create_job("u-missing", RightsOperation.ERASURE, "blank-email-1")
        rights_store.record_erasure_billing_email("u-missing", job_blank["job_id"], "   ")
        assert rights_store.erasure_billing_email("u-missing", job_blank["job_id"]) is None

        # Seed one user only in ORM (auth.db has no users table -> 1615->1620, 1621-1622).
        with SessionLocal() as db:
            db.add(
                User(
                    id="u-orm-only",
                    email="orm-only@example.test",
                    display_name="ORM Only",
                    password_hash="not-used",
                )
            )
            db.commit()

            adapters = build_default_adapters(db, rights_store)
            billing_ad = next(a for a in adapters if a.component_id == "CMP-BILLING")
            assert isinstance(billing_ad, SQLiteBillingRightsAdapter)

            # Live fallback lookup with ORM email (adapters.py:1659-1662) and grants hit.
            access_res = billing_ad.process(RightsOperation.ACCESS, "u-orm-only", "job-access-orm")
            assert access_res.artifact is not None
            assert access_res.artifact["grants"][0]["email"] == "orm-only@example.test"

            # Add an empty users table to auth.db so "users" in tables is True but row is None
            # (row None -> 1617->1620) and subject has no ORM email (1642->1644, 1660->1662).
            with closing(sqlite3.connect(str(auth_db))) as aconn, aconn:
                aconn.execute("CREATE TABLE users (id TEXT PRIMARY KEY, email TEXT)")
                aconn.commit()

            job_no_email = rights_store.create_job(
                "u-no-email", RightsOperation.ERASURE, "no-email-1"
            )
            billing_ad.prepare_erasure("u-no-email", job_no_email["job_id"])
            assert rights_store.erasure_billing_email("u-no-email", job_no_email["job_id"]) is None
            no_email_res = billing_ad.process(
                RightsOperation.ACCESS, "u-no-email", job_no_email["job_id"]
            )
            assert no_email_res.action_code == "billing.exported"
            assert no_email_res.record_count == 0

            # Pre-persisted job email without warm in-memory cache (adapters.py:1655-1658).
            job_persisted = rights_store.create_job(
                "u-persisted", RightsOperation.ERASURE, "persisted-email-1"
            )
            rights_store.record_erasure_billing_email(
                "u-persisted", job_persisted["job_id"], "persisted@example.test"
            )
            fresh_adapters = build_default_adapters(db, rights_store)
            fresh_billing = next(a for a in fresh_adapters if a.component_id == "CMP-BILLING")
            persisted_res = fresh_billing.process(
                RightsOperation.ACCESS, "u-persisted", job_persisted["job_id"]
            )
            assert persisted_res.artifact is not None
            assert persisted_res.artifact["grants"][0]["email"] == "persisted@example.test"
    finally:
        rights_store.close()
        engine.dispose()
