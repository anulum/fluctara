# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy Rights Adapters
"""Bounded adapters from CTX-RIGHTS to current FLUCTARA data stores."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast

from sqlalchemy import String, delete, select
from sqlalchemy import cast as sa_cast
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from fluctara.billing.resource_ledger import ResourceOperation
from fluctara.billing.resource_queue import ResourceQueue
from fluctara.billing.resource_results import ResourceResults, result_identity
from fluctara.config import (
    auth_db_path,
    billing_db_path,
    mail_db_path,
    otel_endpoint,
    sentry_dsn,
)
from fluctara.db import field_seal
from fluctara.db.field_seal import PHISealError, PHISealKeyUnset
from fluctara.db.models import (
    AnalyticsEvent,
    AuditEntry,
    BiometricRecord,
    BodyProfileRecord,
    BodyProfileRevisionRecord,
    ClinicalOutcome,
    ConsentRecord,
    ConstraintCandidateRecord,
    ContextEventRecord,
    ContextProfileRecord,
    CosmicLabExplorationRecord,
    CosmicLabRevisionRecord,
    CosmicLabTombstoneRecord,
    EntSession,
    EvidenceFindingHeadRecord,
    EvidenceFindingRevisionRecord,
    EvidenceFrameKeyRecord,
    EvidenceFrameRecord,
    GenericStore,
    GroupSession,
    MeasureQualificationRevisionRecord,
    Notification,
    NotificationEscalationPolicy,
    NotificationPreference,
    NotificationRule,
    OperationalAlertRecord,
    OperationalObservationRecord,
    OperationalPageRecord,
    OperationalProjectionRecord,
    OperationalReconciliationRecord,
    OutcomeRegistryRevisionRecord,
    PersonalDataFieldTombstoneRecord,
    Preset,
    Profile,
    ProgrammeAssetRecord,
    ProgrammeAuditRecord,
    ProgrammeCollectionRecord,
    ProgrammeCollectionRevisionRecord,
    ProgrammeIdempotencyRecord,
    ProgrammeRecord,
    ProgrammeSkuRecord,
    ProgrammeVersionRecord,
    ProgrammeVersionStateRecord,
    QualificationAuditRecord,
    QualificationClaimRecord,
    QuestionnaireResponseRecord,
    Report,
    SelfTrackingEventRecord,
    SelfTrackingPeriodRecord,
    SelfTrackingStudyRecord,
    SessionHistoryAnnotationRecord,
    SessionHistoryRecord,
    SessionHistorySyncRecord,
    StudioProjectRecord,
    StudioRevisionRecord,
    TenantMember,
    User,
)
from fluctara.platform.erasure_tombstones import account_epoch, record_erasure
from fluctara.privacy.consent_proof import ConsentProof, as_code, as_time, datacollection_proof
from fluctara.privacy.integrity_adapter import build_integrity_adapter
from fluctara.privacy.registry import MANIFEST_VERSION
from fluctara.privacy.rights import (
    AdapterResult,
    ComponentStatus,
    RightsAdapter,
    RightsJobStore,
    RightsOperation,
)
from fluctara.privacy.sovereignty import personal_profile_export
from fluctara.studio.export_privacy import (
    retire_studio_export_processing,
    studio_export_privacy_count,
    studio_export_privacy_records,
)

_READ_OPERATIONS = frozenset({RightsOperation.ACCESS, RightsOperation.PORTABILITY})
# Credentials, key material and values that work as credentials stay in their store. A provider
# checkout ``url`` embeds the checkout's client secret, and a rendered mail body that is still
# queued or failed carries live verification, reset and unsubscribe links. Network values
# recorded about the subject, such as a consent's ``ip_address`` and ``user_agent`` or a
# request fingerprint, are the subject's personal data and are exported. The same names are
# withheld as top-level columns and as keys nested in stored JSON.
_NO_VALUE_COLUMNS = frozenset(
    {
        "api_key",
        "password_hash",
        "token_hash",
        "lookup_hash",
        "secret_sealed",
        "pending_sealed",
        "recovery_json",
        "public_key",
        "challenge",
        "url",
        "text_body",
        "html_body",
    }
)


def _json_value(value: Any) -> Any:
    """Render dates as ISO text and binary values as their length only."""
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, bytes):
        return {"binary_length": len(value)}
    return value


def _mapping_without_secrets(row: Mapping[str, Any]) -> dict[str, Any]:
    """Copy one stored row without credential, key-material or sealed columns."""
    return {
        key: _json_value(value)
        for key, value in row.items()
        if key not in _NO_VALUE_COLUMNS and not key.endswith("_sealed")
    }


def _value_without_secrets(value: Any) -> Any:
    """Copy a JSON value recursively without credential, secret or token keys."""
    if isinstance(value, Mapping):
        return {
            str(key): _value_without_secrets(nested)
            for key, nested in value.items()
            if str(key).lower() not in _NO_VALUE_COLUMNS
            and not str(key).lower().endswith(("_sealed", "_secret", "_token"))
        }
    if isinstance(value, list):
        return [_value_without_secrets(item) for item in value]
    return _json_value(value)


def _contains_identifier(value: Any, identifiers: frozenset[str]) -> bool:
    """Report whether any string leaf of a JSON value equals one of the identifiers."""
    if isinstance(value, Mapping):
        return any(_contains_identifier(nested, identifiers) for nested in value.values())
    if isinstance(value, list):
        return any(_contains_identifier(item, identifiers) for item in value)
    return isinstance(value, str) and value in identifiers


#: Inclusive UTC holding interval ``(arrival_dt, departure_dt)``; ``departure_dt=None`` is active.
AddressWindow = tuple[datetime, datetime | None]


def _parse_iso_utc(raw: object) -> datetime | None:
    """Parse an ISO-8601 string or datetime to an aware UTC datetime, or None if invalid."""
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
    text = str(raw).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _matches_windowed_identifier(
    payload: Any,
    received_at_raw: str,
    windows: Mapping[str, Sequence[AddressWindow]],
) -> bool:
    """Match a payload against addresses whose bounded holding window covers ``received_at``."""
    received_dt = _parse_iso_utc(received_at_raw)
    if received_dt is None:
        return False
    active = frozenset(
        addr
        for addr, spans in windows.items()
        if any(
            received_dt >= start_dt and (end_dt is None or received_dt <= end_dt)
            for start_dt, end_dt in spans
        )
    )
    return bool(active) and _contains_identifier(payload, active)


# Tables intentionally outside SQLAlchemyRightsAdapter because they are owned by
# a dedicated adapter (generic_store), hold non-personal system/catalogue rows,
# or belong to merchant/statutory commerce retention custody.
NON_PERSONAL_OR_SEPARATE_AUTHORITY_TABLES: frozenset[str] = frozenset(
    {
        "generic_store",
        "tenants",
        "research_studies",
        "evidence_migrations",
        "integration_service_keys",
        "commerce_orders",
        "commerce_payment_attempts",
        "commerce_entitlements",
        "commerce_download_grants",
        "commerce_events",
        "commerce_replays",
        "commerce_checkouts",
        "commerce_provider_events",
        "commerce_deliveries",
        "commerce_purchase_access",
        "commerce_purchase_assets",
        "commerce_withdrawals",
        # Aggregate daily account counts only: no identifier, address or other
        # personal data, so nothing in it belongs to one person to export or erase.
        "user_statistics_snapshots",
    }
)


class SQLAlchemyRightsAdapter:
    """Export and erase owner-scoped rows in the primary ORM store."""

    component_id = "CMP-ORM"
    manifest_version = MANIFEST_VERSION

    _OWNER_ID_MODELS = frozenset(
        {
            BodyProfileRecord,
            BodyProfileRevisionRecord,
            ContextProfileRecord,
            ContextEventRecord,
            PersonalDataFieldTombstoneRecord,
            ConstraintCandidateRecord,
            SessionHistoryRecord,
            SessionHistoryAnnotationRecord,
            SessionHistorySyncRecord,
            CosmicLabExplorationRecord,
            CosmicLabRevisionRecord,
            CosmicLabTombstoneRecord,
            OutcomeRegistryRevisionRecord,
            SelfTrackingStudyRecord,
            SelfTrackingPeriodRecord,
            SelfTrackingEventRecord,
            StudioProjectRecord,
            StudioRevisionRecord,
            EvidenceFrameKeyRecord,
            EvidenceFrameRecord,
            EvidenceFindingHeadRecord,
            EvidenceFindingRevisionRecord,
            MeasureQualificationRevisionRecord,
            QualificationClaimRecord,
            QualificationAuditRecord,
            OperationalObservationRecord,
            OperationalAlertRecord,
            OperationalPageRecord,
            OperationalProjectionRecord,
            OperationalReconciliationRecord,
            ProgrammeRecord,
            ProgrammeVersionRecord,
            ProgrammeVersionStateRecord,
            ProgrammeAssetRecord,
            ProgrammeSkuRecord,
            ProgrammeCollectionRecord,
            ProgrammeCollectionRevisionRecord,
            ProgrammeAuditRecord,
            ProgrammeIdempotencyRecord,
        }
    )

    _RETAINED_AUDIT_MODELS = (
        AuditEntry,
        QualificationAuditRecord,
        ProgrammeAuditRecord,
    )

    _UNSEALED_EXPORT_COLUMNS = frozenset({"observation_json", "event_json"})

    _DIRECT_TABLES = (
        User,
        Profile,
        EntSession,
        Preset,
        ClinicalOutcome,
        ConsentRecord,
        Notification,
        NotificationPreference,
        NotificationRule,
        NotificationEscalationPolicy,
        TenantMember,
        Report,
        AnalyticsEvent,
        QuestionnaireResponseRecord,
        ConstraintCandidateRecord,
        SessionHistoryRecord,
        SessionHistoryAnnotationRecord,
        SessionHistorySyncRecord,
        CosmicLabExplorationRecord,
        CosmicLabRevisionRecord,
        CosmicLabTombstoneRecord,
        OutcomeRegistryRevisionRecord,
        SelfTrackingStudyRecord,
        SelfTrackingPeriodRecord,
        SelfTrackingEventRecord,
        StudioProjectRecord,
        StudioRevisionRecord,
        EvidenceFrameKeyRecord,
        EvidenceFrameRecord,
        EvidenceFindingHeadRecord,
        EvidenceFindingRevisionRecord,
        MeasureQualificationRevisionRecord,
        QualificationClaimRecord,
        QualificationAuditRecord,
        OperationalObservationRecord,
        OperationalAlertRecord,
        OperationalPageRecord,
        OperationalProjectionRecord,
        OperationalReconciliationRecord,
        ProgrammeRecord,
        ProgrammeVersionRecord,
        ProgrammeVersionStateRecord,
        ProgrammeAssetRecord,
        ProgrammeSkuRecord,
        ProgrammeCollectionRecord,
        ProgrammeCollectionRevisionRecord,
        ProgrammeAuditRecord,
        ProgrammeIdempotencyRecord,
        AuditEntry,
    )

    _DELETE_ORDER = (
        PersonalDataFieldTombstoneRecord,
        ContextEventRecord,
        ContextProfileRecord,
        BodyProfileRevisionRecord,
        BodyProfileRecord,
        ConstraintCandidateRecord,
        SessionHistoryAnnotationRecord,
        SessionHistorySyncRecord,
        SessionHistoryRecord,
        CosmicLabTombstoneRecord,
        CosmicLabRevisionRecord,
        CosmicLabExplorationRecord,
        SelfTrackingEventRecord,
        SelfTrackingPeriodRecord,
        SelfTrackingStudyRecord,
        OutcomeRegistryRevisionRecord,
        StudioRevisionRecord,
        StudioProjectRecord,
        EvidenceFrameRecord,
        EvidenceFrameKeyRecord,
        EvidenceFindingRevisionRecord,
        EvidenceFindingHeadRecord,
        MeasureQualificationRevisionRecord,
        QualificationClaimRecord,
        OperationalPageRecord,
        OperationalAlertRecord,
        OperationalObservationRecord,
        OperationalProjectionRecord,
        OperationalReconciliationRecord,
        ProgrammeIdempotencyRecord,
        ProgrammeCollectionRevisionRecord,
        ProgrammeCollectionRecord,
        ProgrammeSkuRecord,
        ProgrammeAssetRecord,
        ProgrammeVersionStateRecord,
        ProgrammeVersionRecord,
        ProgrammeRecord,
        AnalyticsEvent,
        NotificationEscalationPolicy,
        NotificationRule,
        NotificationPreference,
        Notification,
        QuestionnaireResponseRecord,
        ClinicalOutcome,
        Preset,
        TenantMember,
        Report,
        ConsentRecord,
        Profile,
        GroupSession,
        EntSession,
        User,
    )

    def __init__(self, db: Session, rights_store: RightsJobStore | None = None) -> None:
        """Bind the ORM session and the rights journal holding rectification evidence."""
        self._db = db
        self._rights_store = rights_store

    def consent_proofs(self, subject_id: str) -> list[ConsentProof]:
        """Return the subject's ``consent_records`` decisions as proofs, before erasure.

        Parameters
        ----------
        subject_id : str
            The account being erased.

        Returns
        -------
        list[ConsentProof]
            Purpose, consent-text hash as the notice version, decision and withdrawal times;
            the record's IP address is not kept.
        """
        records = self._db.execute(
            select(ConsentRecord).where(ConsentRecord.user_id == subject_id)
        ).scalars()
        return [
            ConsentProof(
                component_id=self.component_id,
                purpose_id=as_code(record.purpose, missing="purpose.unknown"),
                notice_version=as_code(record.consent_text_hash, missing="notice.unversioned"),
                granted=bool(record.granted),
                decided_at=as_time(record.created_at) or "time.unknown",
                withdrawn_at=as_time(record.withdrawn_at),
            )
            for record in records
        ]

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Apply this adapter's privacy operation to one subject-scoped request."""
        if operation in _READ_OPERATIONS:
            artifact = self._export(subject_id)
            count = sum(len(rows) for rows in artifact.values())
            return AdapterResult(
                ComponentStatus.COMPLETED,
                "orm.exported",
                count,
                artifact=artifact,
            )
        if operation == RightsOperation.ERASURE:
            deleted, retained = self._erase(subject_id)
            if retained:
                return AdapterResult(
                    ComponentStatus.RETAINED,
                    "orm.erased_audit_retained",
                    deleted + retained,
                    next_review_at="owner_decision_required",
                )
            return AdapterResult(ComponentStatus.COMPLETED, "orm.erased", deleted)
        if operation in {
            RightsOperation.RESTRICTION,
            RightsOperation.OBJECTION,
            RightsOperation.WITHDRAWAL,
            RightsOperation.RETENTION,
        }:
            return AdapterResult(ComponentStatus.COMPLETED, "orm.central_state_applied")
        if operation == RightsOperation.RECTIFICATION:
            evidence = (
                self._rights_store.rectification_evidence(subject_id, job_id)
                if self._rights_store is not None
                else None
            )
            if evidence is None:
                return AdapterResult(
                    ComponentStatus.FAILED,
                    "orm.rectification_evidence_missing",
                    exception_code="rectification.evidence_missing",
                )
            return AdapterResult(
                ComponentStatus.COMPLETED,
                "orm.rectification_boundary_applied",
                len(evidence["fields"]),
                artifact_digest=str(evidence["artifact_digest"]),
                prior_artifact_digest=str(evidence["prior_artifact_digest"]),
            )
        return AdapterResult(ComponentStatus.NOT_APPLICABLE, "orm.operation_not_supported")

    def _subject_clause(self, model: type[Any], subject_id: str) -> Any:
        """Return the owner predicate of one model through its authoritative column."""
        if model is User:
            return User.id == subject_id
        if model is GroupSession:
            return GroupSession.host_user_id == subject_id
        if model in self._OWNER_ID_MODELS:
            return model.owner_id == subject_id
        return model.user_id == subject_id

    def _export(self, subject_id: str) -> dict[str, list[dict[str, Any]]]:
        """Collect the subject's rows per table without credentials, omitting empty tables."""
        artifact: dict[str, list[dict[str, Any]]] = {}
        for model in self._DIRECT_TABLES:
            rows = self._db.execute(
                select(model.__table__).where(self._subject_clause(model, subject_id))
            ).mappings()
            values = []
            for row in rows:
                cleaned = _mapping_without_secrets(dict(row))
                for col in self._UNSEALED_EXPORT_COLUMNS:
                    raw_col = cleaned.get(col)
                    if isinstance(raw_col, str):
                        cleaned[col] = field_seal.unseal(raw_col)
                values.append(cleaned)
            if values:
                artifact[model.__tablename__] = values
        session_ids = self._db.scalars(
            select(EntSession.id).where(EntSession.user_id == subject_id)
        ).all()
        if session_ids:
            biometric_rows = self._db.execute(
                select(BiometricRecord.__table__).where(BiometricRecord.session_id.in_(session_ids))
            ).mappings()
            values = [_mapping_without_secrets(dict(row)) for row in biometric_rows]
            if values:
                artifact[BiometricRecord.__tablename__] = values
        group_rows = self._db.execute(
            select(GroupSession.__table__).where(GroupSession.host_user_id == subject_id)
        ).mappings()
        values = [_mapping_without_secrets(dict(row)) for row in group_rows]
        if values:
            artifact[GroupSession.__tablename__] = values
        personal = personal_profile_export(self._db, subject_id)
        if (
            personal["body_and_sensory_profile"] is not None
            or personal["context_profile"] is not None
            or personal["field_deletion_tombstones"]
        ):
            artifact["personal_profiles"] = [personal]
        return artifact

    def _erase(self, subject_id: str) -> tuple[int, int]:
        """Delete the subject's rows in dependency order; return deleted and retained counts."""
        session_ids = self._db.scalars(
            select(EntSession.id).where(EntSession.user_id == subject_id)
        ).all()
        deleted = 0
        try:
            if session_ids:
                result = cast(
                    CursorResult[Any],
                    self._db.execute(
                        delete(BiometricRecord).where(BiometricRecord.session_id.in_(session_ids))
                    ),
                )
                deleted += int(result.rowcount or 0)
            for model in self._DELETE_ORDER:
                result = cast(
                    CursorResult[Any],
                    self._db.execute(delete(model).where(self._subject_clause(model, subject_id))),
                )
                deleted += int(result.rowcount or 0)
            retained = sum(
                int(
                    self._db.scalar(
                        select(1)
                        .select_from(model.__table__)
                        .where(self._subject_clause(model, subject_id))
                        .limit(1)
                    )
                    is not None
                )
                for model in self._RETAINED_AUDIT_MODELS
            )
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        from fluctara.api.v1.scpn import erase_user_bridge

        erase_user_bridge(subject_id)
        return deleted, retained


class GenericStoreRightsAdapter:
    """Cover every GenericStore row through its authoritative owner column.

    One kind of row holds other subjects' data: a group room, owned by its host, holds
    each participant's seat. A room the subject hosts is exported as the host's own view of
    it (:func:`fluctara.sessions.group.export_hosted_room`: another member's score, calm,
    alert and note only as shared with the host, never their sharing choices or the
    room's release state) and erased whole. The subject's places in rooms other accounts
    host are exported with the subject's rows and removed on erasure
    (:func:`fluctara.sessions.group.export_group_seats` / ``erase_group_seats``); the
    rooms stay for their other members.
    """

    component_id = "CMP-GENERIC"
    manifest_version = MANIFEST_VERSION

    def __init__(self, db: Session) -> None:
        """Bind the ORM session that owns GenericStore rows."""
        self._db = db

    def consent_proofs(self, subject_id: str) -> list[ConsentProof]:
        """Return the subject's data-collection consents as proofs, before erasure.

        Parameters
        ----------
        subject_id : str
            The account being erased.

        Returns
        -------
        list[ConsentProof]
            One proof per sealed ``datacollection`` consent entity. A row that cannot be
            unsealed or parsed yields no proof: the erasure, which deletes the row without
            reading it, must not fail for the sake of the controller's evidence.
        """
        rows: Iterable[str] = self._db.execute(
            select(GenericStore.__table__.c.data_json).where(
                GenericStore.user_id == subject_id,
                GenericStore.engine == "datacollection",
                GenericStore.entity_type == "consent",
            )
        ).scalars()
        proofs: list[ConsentProof] = []
        for raw in rows:
            try:
                data = json.loads(field_seal.unseal(str(raw)))
            except PHISealError, PHISealKeyUnset, ValueError:
                continue
            if isinstance(data, dict):
                proofs.append(datacollection_proof(data))
        return proofs

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Apply this adapter's privacy operation to one subject-scoped request."""
        del job_id
        if operation in _READ_OPERATIONS:
            from fluctara.sessions.group import export_group_seats, export_hosted_room

            rows = self._db.execute(
                select(GenericStore.__table__).where(GenericStore.user_id == subject_id)
            ).mappings()
            artifact = []
            for row in rows:
                data = json.loads(field_seal.unseal(str(row["data_json"])))
                if row["engine"] == "group" and row["entity_type"] == "room":
                    # A hosted room holds other members' seats: only the host's own view.
                    data = export_hosted_room(data, subject_id)
                artifact.append(
                    {
                        "engine": row["engine"],
                        "entity_type": row["entity_type"],
                        "entity_id": row["entity_id"],
                        "created_at": _json_value(row["created_at"]),
                        "updated_at": _json_value(row["updated_at"]),
                        "data": _value_without_secrets(data),
                    }
                )

            artifact.extend(
                {
                    "engine": "group",
                    "entity_type": "room_seat",
                    "entity_id": place["room_id"],
                    "created_at": None,
                    "updated_at": None,
                    "data": _value_without_secrets(place),
                }
                for place in export_group_seats(subject_id, self._db)
            )
            return AdapterResult(
                ComponentStatus.COMPLETED,
                "generic.exported",
                len(artifact),
                artifact=artifact,
            )
        if operation == RightsOperation.ERASURE:
            from fluctara.sessions.group import erase_group_seats

            try:
                seats = erase_group_seats(subject_id, self._db)
                result = cast(
                    CursorResult[Any],
                    self._db.execute(
                        delete(GenericStore).where(GenericStore.user_id == subject_id)
                    ),
                )
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise
            return AdapterResult(
                ComponentStatus.COMPLETED,
                "generic.erased",
                int(result.rowcount or 0) + seats,
            )
        return AdapterResult(ComponentStatus.COMPLETED, "generic.central_state_applied")


class AuxiliaryStoreRightsAdapter:
    """Cover the raw SQLite side stores: sessions with recordings, session outcomes, ARSIS profiles.

    Since component manifest ``2026-11-24.3`` the component also exports and erases the
    subject's rows in ``outcomes.db`` (:class:`fluctara.clinical.outcomes.OutcomeTracker`) and
    their profile in ``arsis_profiles.db`` (:class:`fluctara.intelligence.arsis.ARSISService`);
    before, account erasure reached neither. A getter that answers ``None`` means the store
    was never created, so there is nothing to export or erase.
    """

    component_id = "CMP-AUXILIARY"
    manifest_version = MANIFEST_VERSION

    def __init__(
        self,
        store_getter: Callable[[], Any],
        outcome_tracker_getter: Callable[[], Any | None] | None = None,
        arsis_service_getter: Callable[[], Any | None] | None = None,
    ) -> None:
        """Bind the session-store getter and, optionally, the outcome and ARSIS getters."""
        self._store_getter = store_getter
        self._outcome_tracker_getter = outcome_tracker_getter
        self._arsis_service_getter = arsis_service_getter

    def _side_stores(self) -> tuple[Any | None, Any | None]:
        """Return the outcome tracker and ARSIS service, using ``None`` for either if absent."""
        tracker = self._outcome_tracker_getter() if self._outcome_tracker_getter else None
        arsis = self._arsis_service_getter() if self._arsis_service_getter else None
        return tracker, arsis

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Apply this adapter's privacy operation to one subject-scoped request."""
        del job_id
        store = self._store_getter()
        sessions = store.list_recent_for_user(subject_id, limit=2_147_483_647)
        tracker, arsis = self._side_stores()
        if operation in _READ_OPERATIONS:
            artifact: list[dict[str, Any]] = []
            count = 0
            for session in sessions:
                recordings = [
                    store.recording_sample_to_dict(row) for row in store.get_recording(session.id)
                ]
                artifact.append({"session": store.to_dict(session), "recording": recordings})
                count += 1 + len(recordings)
            if tracker is not None:
                for outcome in tracker.export_subject(subject_id):
                    artifact.append({"clinical_session_outcome": outcome})
                    count += 1
            if arsis is not None:
                profile = arsis.export_user(subject_id)
                if profile is not None:
                    artifact.append({"arsis_profile": profile})
                    count += 1
            return AdapterResult(
                ComponentStatus.COMPLETED,
                "auxiliary.exported",
                count,
                artifact=artifact,
            )
        if operation == RightsOperation.ERASURE:
            count = 0
            for session in sessions:
                count += store.recording_sample_count(session.id)
                count += int(store.delete(session.id))
            if tracker is not None:
                count += int(tracker.erase_subject(subject_id))
            if arsis is not None:
                count += int(arsis.forget_user(subject_id))
            return AdapterResult(ComponentStatus.COMPLETED, "auxiliary.erased", count)
        return AdapterResult(ComponentStatus.COMPLETED, "auxiliary.central_state_applied")


class SQLiteRightsAdapter:
    """Base for current auth, mail and billing SQLite stores."""

    manifest_version = MANIFEST_VERSION
    component_id = ""

    def __init__(self, path: str) -> None:
        """Bind the adapter to one SQLite database path without opening it."""
        self._path = path

    def _connect(self) -> sqlite3.Connection | None:
        """Open the store, or return None when it is volatile or was never created."""
        if self._path == ":memory:":
            return None
        if not Path(self._path).is_file():
            return None
        conn = sqlite3.connect(self._path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    @staticmethod
    def _tables(conn: sqlite3.Connection) -> set[str]:
        """Return the table names present in this database."""
        return {
            str(row[0]) for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }

    @staticmethod
    def _rows(conn: sqlite3.Connection, query: str, value: str) -> list[dict[str, Any]]:
        """Run one fixed subject query to completion, then drop credential columns from its rows."""
        rows = conn.execute(query, (value,)).fetchall()
        return [_mapping_without_secrets(dict(row)) for row in rows]

    @staticmethod
    def _delete(conn: sqlite3.Connection, statement: str, value: str) -> int:
        """Run one fixed subject deletion and return the number of removed rows."""
        return int(conn.execute(statement, (value,)).rowcount or 0)


class SQLiteAuthRightsAdapter(SQLiteRightsAdapter):
    """Cover account credentials and security records in auth.db."""

    component_id = "CMP-AUTH"
    _USER_TABLES = (
        (
            "refresh_tokens",
            "SELECT * FROM refresh_tokens WHERE user_id=? ORDER BY rowid",
            "DELETE FROM refresh_tokens WHERE user_id=?",
        ),
        (
            "mfa_attempts",
            "SELECT * FROM mfa_attempts WHERE user_id=? ORDER BY rowid",
            "DELETE FROM mfa_attempts WHERE user_id=?",
        ),
        (
            "mfa_used_challenges",
            "SELECT * FROM mfa_used_challenges WHERE user_id=? ORDER BY rowid",
            "DELETE FROM mfa_used_challenges WHERE user_id=?",
        ),
        (
            "security_notice_outbox",
            "SELECT * FROM security_notice_outbox WHERE user_id=? ORDER BY rowid",
            "DELETE FROM security_notice_outbox WHERE user_id=?",
        ),
        (
            "mfa",
            "SELECT * FROM mfa WHERE user_id=? ORDER BY rowid",
            "DELETE FROM mfa WHERE user_id=?",
        ),
        (
            "email_verification_events",
            "SELECT * FROM email_verification_events WHERE user_id=? ORDER BY rowid",
            "DELETE FROM email_verification_events WHERE user_id=?",
        ),
        (
            "email_verification_tokens",
            "SELECT * FROM email_verification_tokens WHERE user_id=? ORDER BY rowid",
            "DELETE FROM email_verification_tokens WHERE user_id=?",
        ),
        (
            "email_change_reservations",
            "SELECT * FROM email_change_reservations WHERE user_id=? ORDER BY rowid",
            "DELETE FROM email_change_reservations WHERE user_id=?",
        ),
        (
            "email_change_requests",
            "SELECT * FROM email_change_requests WHERE user_id=? ORDER BY rowid",
            "DELETE FROM email_change_requests WHERE user_id=?",
        ),
        (
            "passkey_challenges",
            "SELECT * FROM passkey_challenges WHERE user_id=? ORDER BY rowid",
            "DELETE FROM passkey_challenges WHERE user_id=?",
        ),
        (
            "passkey_credentials",
            "SELECT * FROM passkey_credentials WHERE user_id=? ORDER BY rowid",
            "DELETE FROM passkey_credentials WHERE user_id=?",
        ),
        (
            "passkey_security_epochs",
            "SELECT * FROM passkey_security_epochs WHERE user_id=? ORDER BY rowid",
            "DELETE FROM passkey_security_epochs WHERE user_id=?",
        ),
        (
            "passkey_recovery_handoffs",
            "SELECT * FROM passkey_recovery_handoffs WHERE user_id=? ORDER BY rowid",
            "DELETE FROM passkey_recovery_handoffs WHERE user_id=?",
        ),
    )
    _AUDIT_QUERY = "SELECT * FROM auth_audit_events WHERE user_id=? ORDER BY rowid"

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Apply this adapter's privacy operation to one subject-scoped request."""
        del job_id
        conn = self._connect()
        if conn is None:
            return AdapterResult(ComponentStatus.NOT_APPLICABLE, "auth.store_not_active")
        try:
            tables = self._tables(conn)
            user = (
                conn.execute("SELECT * FROM users WHERE id=?", (subject_id,)).fetchone()
                if "users" in tables
                else None
            )
            email = str(user["email"]) if user is not None else None
            if operation in _READ_OPERATIONS:
                artifact: dict[str, list[dict[str, Any]]] = {}
                if user is not None:
                    artifact["users"] = [_mapping_without_secrets(dict(user))]
                for table, query, _statement in self._USER_TABLES:
                    if table in tables:
                        rows = self._rows(conn, query, subject_id)
                        if rows:
                            artifact[table] = rows
                if email is not None and "login_attempts" in tables:
                    rows = self._rows(
                        conn, "SELECT * FROM login_attempts WHERE email=? ORDER BY rowid", email
                    )
                    if rows:
                        artifact["login_attempts"] = rows
                if "email_change_approvals" in tables and "email_change_requests" in tables:
                    rows = self._rows(
                        conn,
                        "SELECT a.* FROM email_change_approvals a "
                        "JOIN email_change_requests r ON a.change_id = r.id "
                        "WHERE r.user_id=? ORDER BY a.rowid",
                        subject_id,
                    )
                    if rows:
                        artifact["email_change_approvals"] = rows
                if "auth_audit_events" in tables:
                    rows = self._rows(conn, self._AUDIT_QUERY, subject_id)
                    if rows:
                        artifact["auth_audit_events"] = rows
                return AdapterResult(
                    ComponentStatus.COMPLETED,
                    "auth.exported",
                    sum(len(rows) for rows in artifact.values()),
                    artifact=artifact,
                )
            if operation == RightsOperation.ERASURE:
                deleted = 0
                conn.execute("BEGIN IMMEDIATE")
                if "email_change_approvals" in tables and "email_change_requests" in tables:
                    deleted += self._delete(
                        conn,
                        "DELETE FROM email_change_approvals "
                        "WHERE change_id IN (SELECT id FROM email_change_requests WHERE user_id=?)",
                        subject_id,
                    )
                for table, _query, statement in self._USER_TABLES:
                    if table in tables:
                        deleted += self._delete(conn, statement, subject_id)
                if email is not None and "login_attempts" in tables:
                    deleted += self._delete(conn, "DELETE FROM login_attempts WHERE email=?", email)
                prior_epoch = account_epoch(conn, subject_id) if "users" in tables else 0
                if "users" in tables:
                    deleted += self._delete(conn, "DELETE FROM users WHERE id=?", subject_id)
                # Tokens already issued would otherwise stay valid: a missing row reads
                # as epoch 0, the epoch they carry. The tombstone keeps the id, the time
                # and the epoch, so only this erasure can still be resumed with them.
                record_erasure(conn, subject_id, prior_epoch)
                retained = 0
                if "auth_audit_events" in tables:
                    retained = len(self._rows(conn, self._AUDIT_QUERY, subject_id))
                conn.commit()
                status = ComponentStatus.RETAINED if retained else ComponentStatus.COMPLETED
                action = "auth.credentials_erased_audit_retained" if retained else "auth.erased"
                return AdapterResult(
                    status,
                    action,
                    deleted + retained,
                    next_review_at="owner_decision_required" if retained else None,
                )
            return AdapterResult(ComponentStatus.COMPLETED, "auth.central_state_applied")
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


class SQLiteMailRightsAdapter(SQLiteRightsAdapter):
    """Cover durable mail choices, outbox, events and suppressions."""

    component_id = "CMP-MAIL"
    _USER_TABLES = (
        (
            "mail_preferences",
            "SELECT * FROM mail_preferences WHERE user_id=? ORDER BY rowid",
            "DELETE FROM mail_preferences WHERE user_id=?",
        ),
        (
            "mail_consents",
            "SELECT * FROM mail_consents WHERE user_id=? ORDER BY rowid",
            "DELETE FROM mail_consents WHERE user_id=?",
        ),
        (
            "mail_unsubscribe_tokens",
            "SELECT * FROM mail_unsubscribe_tokens WHERE user_id=? ORDER BY rowid",
            "DELETE FROM mail_unsubscribe_tokens WHERE user_id=?",
        ),
        (
            "mail_unsubscribe_events",
            "SELECT * FROM mail_unsubscribe_events WHERE user_id=? ORDER BY rowid",
            "DELETE FROM mail_unsubscribe_events WHERE user_id=?",
        ),
        (
            "mail_outbox",
            "SELECT * FROM mail_outbox WHERE user_id=? ORDER BY rowid",
            "DELETE FROM mail_outbox WHERE user_id=?",
        ),
    )

    def consent_proofs(self, subject_id: str) -> list[ConsentProof]:
        """Return the subject's ``mail_consents`` decisions as proofs, before erasure.

        Parameters
        ----------
        subject_id : str
            The account being erased.

        Returns
        -------
        list[ConsentProof]
            Purpose, consent-text hash as the notice version, decision and withdrawal times;
            the e-mail address, IP address and user agent are not kept. Empty when the mail
            store is not active.
        """
        conn = self._connect()
        if conn is None:
            return []
        try:
            if "mail_consents" not in self._tables(conn):
                return []
            rows = conn.execute(
                """
                SELECT purpose, granted, consent_text_hash, created_at, withdrawn_at
                FROM mail_consents WHERE user_id=? ORDER BY created_at
                """,
                (subject_id,),
            ).fetchall()
        finally:
            conn.close()
        return [
            ConsentProof(
                component_id=self.component_id,
                purpose_id=as_code(row["purpose"], missing="purpose.unknown"),
                notice_version=as_code(row["consent_text_hash"], missing="notice.unversioned"),
                granted=bool(row["granted"]),
                decided_at=as_time(row["created_at"]) or "time.unknown",
                withdrawn_at=as_time(row["withdrawn_at"]),
            )
            for row in rows
        ]

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Apply this adapter's privacy operation to one subject-scoped request."""
        del job_id
        conn = self._connect()
        if conn is None:
            return AdapterResult(ComponentStatus.NOT_APPLICABLE, "mail.store_not_active")
        try:
            tables = self._tables(conn)
            outbox_ids = (
                [
                    str(row[0])
                    for row in conn.execute(
                        "SELECT id FROM mail_outbox WHERE user_id=?", (subject_id,)
                    ).fetchall()
                ]
                if "mail_outbox" in tables
                else []
            )
            emails: set[str] = set()
            if "mail_consents" in tables:
                emails.update(
                    str(row[0])
                    for row in conn.execute(
                        "SELECT DISTINCT email FROM mail_consents WHERE user_id=?",
                        (subject_id,),
                    ).fetchall()
                    if row[0]
                )
            if "mail_unsubscribe_tokens" in tables:
                emails.update(
                    str(row[0])
                    for row in conn.execute(
                        "SELECT DISTINCT email FROM mail_unsubscribe_tokens WHERE user_id=?",
                        (subject_id,),
                    ).fetchall()
                    if row[0]
                )
            if "mail_outbox" in tables:
                emails.update(
                    str(row[0])
                    for row in conn.execute(
                        "SELECT DISTINCT to_email FROM mail_outbox WHERE user_id=?",
                        (subject_id,),
                    ).fetchall()
                    if row[0]
                )
            if operation in _READ_OPERATIONS:
                artifact: dict[str, list[dict[str, Any]]] = {}
                for table, query, _statement in self._USER_TABLES:
                    if table in tables:
                        rows = self._rows(conn, query, subject_id)
                        if rows:
                            artifact[table] = rows
                if "mail_events" in tables and outbox_ids:
                    rows = [
                        row
                        for outbox_id in outbox_ids
                        for row in conn.execute(
                            "SELECT * FROM mail_events WHERE outbox_id=?",
                            (outbox_id,),
                        ).fetchall()
                    ]
                    artifact["mail_events"] = [_mapping_without_secrets(dict(row)) for row in rows]
                return AdapterResult(
                    ComponentStatus.COMPLETED,
                    "mail.exported",
                    sum(len(rows) for rows in artifact.values()),
                    artifact=artifact,
                )
            if operation == RightsOperation.ERASURE:
                deleted = 0
                conn.execute("BEGIN IMMEDIATE")
                if "mail_events" in tables and outbox_ids:
                    for outbox_id in outbox_ids:
                        cursor = conn.execute(
                            "DELETE FROM mail_events WHERE outbox_id=?",
                            (outbox_id,),
                        )
                        deleted += int(cursor.rowcount or 0)
                for table, _query, statement in reversed(self._USER_TABLES):
                    if table in tables:
                        deleted += self._delete(conn, statement, subject_id)
                retained = 0
                if "mail_suppressions" in tables and emails:
                    retained = sum(
                        int(
                            conn.execute(
                                "SELECT COUNT(*) FROM mail_suppressions WHERE email=?",
                                (email,),
                            ).fetchone()[0]
                        )
                        for email in sorted(emails)
                    )
                conn.commit()
                return AdapterResult(
                    ComponentStatus.RETAINED if retained else ComponentStatus.COMPLETED,
                    "mail.erased_suppression_retained" if retained else "mail.erased",
                    deleted + retained,
                    next_review_at="suppression_expiry_or_owner_review" if retained else None,
                )
            return AdapterResult(ComponentStatus.COMPLETED, "mail.central_state_applied")
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


class SQLiteBillingRightsAdapter(SQLiteRightsAdapter):
    """Export billing, admission and render custody; fail closed to retained on erasure."""

    component_id = "CMP-BILLING"
    _USER_TABLES = (
        ("checkout_sessions", "SELECT * FROM checkout_sessions WHERE user_id=? ORDER BY rowid"),
        ("subscriptions", "SELECT * FROM subscriptions WHERE user_id=? ORDER BY rowid"),
        ("invoices", "SELECT * FROM invoices WHERE user_id=? ORDER BY rowid"),
        (
            "stripe_subscription_state",
            "SELECT * FROM stripe_subscription_state WHERE user_id=? ORDER BY rowid",
        ),
        (
            "listening_admissions",
            "SELECT * FROM listening_admissions WHERE user_id=? ORDER BY rowid",
        ),
        ("resource_windows", "SELECT * FROM resource_windows WHERE owner=? ORDER BY rowid"),
        (
            "resource_operations",
            "SELECT operation_id, owner, intent, resource, request_sha256, policy, tier, "
            "window_start, window_end, admitted_limit, units, status, artifact, artifact_sha256 "
            "FROM resource_operations WHERE owner=? ORDER BY operation_id",
        ),
    )
    # Only server- and provider-generated identifiers correlate webhook events. Client-chosen
    # values, such as listening and render intents, could otherwise name another customer's
    # events or match common payload strings.
    _CORRELATION_COLUMNS: Mapping[str, tuple[str, ...]] = {
        "checkout_sessions": ("session_id",),
        "subscriptions": ("subscription_id", "stripe_subscription_id", "stripe_customer_id"),
        "invoices": ("invoice_id", "subscription_id"),
        "stripe_subscription_state": ("stripe_subscription_id", "event_id"),
    }
    _QUEUE_PAGE_QUERY = (
        "SELECT o.*, q.request AS queued_request, q.failure AS queued_failure "
        "FROM resource_operations o JOIN resource_queue q USING(operation_id) "
        "WHERE o.owner=? AND o.operation_id>? ORDER BY o.operation_id LIMIT ?"
    )
    _WEBHOOK_PAGE_QUERY = (
        "SELECT rowid AS page_rowid, * FROM webhook_events WHERE rowid>? ORDER BY rowid LIMIT ?"
    )
    # Pages are read to completion before any row is parsed or decrypted, so on a
    # rollback-journal database no statement keeps its shared lock while work happens.
    _PAGE_ROWS = 256
    _QUEUE_COUNT_QUERY = (
        "SELECT COALESCE(SUM((q.request IS NOT NULL) + (q.failure IS NOT NULL)), 0) "
        "FROM resource_operations o JOIN resource_queue q USING(operation_id) WHERE o.owner=?"
    )

    def __init__(
        self,
        path: str,
        email_getter: Callable[[str], str | None] | None = None,
        *,
        job_email_getter: Callable[[str, str], str | None] | None = None,
        prepare_erasure_hook: Callable[[str, str], None] | None = None,
        holding_windows_getter: Callable[[str], Mapping[str, Sequence[AddressWindow]] | None]
        | None = None,
        job_holding_windows_getter: Callable[
            [str, str], Mapping[str, Sequence[AddressWindow]] | None
        ]
        | None = None,
    ) -> None:
        """Bind the billing database and durable pre-erasure subject email attribution."""
        super().__init__(path)
        self._email_getter = email_getter or (lambda _subject_id: None)
        self._job_email_getter = job_email_getter
        self._prepare_erasure_hook = prepare_erasure_hook
        self._holding_windows_getter = holding_windows_getter
        self._job_holding_windows_getter = job_holding_windows_getter

    def prepare_erasure(self, subject_id: str, job_id: str) -> None:
        """Capture durable pre-erasure identity attribution before any component deletes users."""
        if self._prepare_erasure_hook is not None:
            self._prepare_erasure_hook(subject_id, job_id)

    def retire_held_processing(self, subject_id: str) -> None:
        """Retire optional Studio work while a legal hold retains billing content.

        Do not create an inactive billing database. An active store preserves all
        original billing/result records and acquires the same durable fence used
        by ordinary erasure. The read probe closes before the ledger write, so a
        rollback-journal read cannot obstruct retirement's transaction.
        """
        conn = self._connect()
        if conn is None:
            return
        conn.close()
        retire_studio_export_processing(self._path, subject_id)

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Apply this adapter's privacy operation to one subject-scoped request.

        Reads use a read-only connection. In write-ahead-log mode they share one
        snapshot, which never blocks writers. A rollback-journal database, which the
        resource stores create when the billing store has not opened it yet, is read
        one statement at a time instead, because a snapshot there would hold its
        shared lock and stall render admission and webhook writes for the whole
        export; rows read by different statements there may come from different
        moments, which affects only the completeness of that one export. Webhook
        events and render custody are read in pages that finish before their rows
        are processed. Access and portability decrypt queued render requests,
        failure reasons and result receipts through their custody validators, so
        unreadable custody fails the component instead of being exported as absent:
        a missing key is a retryable failure, changed or corrupt custody is not and
        needs operator review. Erasure counts custody without decrypting and retains
        private inputs and completed assets pending the owner's retention decision.
        Optional Studio export processing is durably retired: queued reservations
        are cancelled through the ledger, running children receive cancellation,
        and original billing/result custody is preserved without claiming deletion.
        """
        conn = self._connect()
        if conn is None:
            return AdapterResult(ComponentStatus.NOT_APPLICABLE, "billing.store_not_active")
        try:
            conn.execute("PRAGMA query_only = ON")
            if str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower() == "wal":
                conn.execute("BEGIN")
            tables = self._tables(conn)
            artifact: dict[str, list[dict[str, Any]]] = {}
            identifiers = {subject_id}
            for table, query in self._USER_TABLES:
                if table in tables:
                    rows = self._rows(conn, query, subject_id)
                    if rows:
                        artifact[table] = rows
                        identifiers.update(
                            str(row[column])
                            for row in rows
                            for column in self._CORRELATION_COLUMNS.get(table, ())
                            if row.get(column)
                        )
            email = (
                self._job_email_getter(subject_id, job_id)
                if self._job_email_getter is not None
                else self._email_getter(subject_id)
            )
            if email and not self._address_has_foreign_owner(conn, tables, subject_id, email):
                identifiers.add(email)
                if "grants" in tables:
                    grants = self._rows(conn, "SELECT * FROM grants WHERE email=?", email)
                    if grants:
                        artifact["grants"] = grants
            (
                grant_lifecycle,
                unbounded_emails,
                billing_retired_windows,
                retired_old_emails,
            ) = self._grant_lifecycle_records(conn, tables, subject_id, email)
            artifact.update(grant_lifecycle)
            identifiers.update(unbounded_emails)
            identifiers.difference_update(retired_old_emails)
            auth_windows = (
                self._job_holding_windows_getter(subject_id, job_id)
                if self._job_holding_windows_getter is not None
                else (
                    self._holding_windows_getter(subject_id)
                    if self._holding_windows_getter is not None
                    else None
                )
            )
            effective_windows: dict[str, Sequence[AddressWindow]] = dict(billing_retired_windows)
            if auth_windows is not None:
                effective_windows.update(auth_windows)
                identifiers.difference_update(effective_windows)
                identifiers.difference_update(unbounded_emails)
                if email:
                    identifiers.discard(email)
            events = self._webhook_events(conn, tables, frozenset(identifiers), effective_windows)
            if events:
                artifact["webhook_events"] = events
            if operation in _READ_OPERATIONS:
                try:
                    artifact.update(self._render_custody(conn, tables, subject_id, artifact))
                except PHISealKeyUnset:
                    return AdapterResult(
                        ComponentStatus.FAILED,
                        "billing.custody_key_unset",
                        exception_code="custody.key_unset",
                        retryable=True,
                    )
                except PHISealError:
                    return AdapterResult(
                        ComponentStatus.FAILED,
                        "billing.custody_unreadable",
                        exception_code="custody.unreadable",
                        retryable=False,
                        next_review_at="operator_custody_review",
                    )
                return AdapterResult(
                    ComponentStatus.COMPLETED,
                    "billing.exported",
                    sum(len(rows) for rows in artifact.values()),
                    artifact=artifact,
                )
            count = sum(len(rows) for rows in artifact.values())
            count += self._render_custody_count(conn, tables, subject_id, artifact)
            count += studio_export_privacy_count(conn, tables, subject_id)
            if operation == RightsOperation.ERASURE:
                retire_studio_export_processing(self._path, subject_id)
            if operation == RightsOperation.ERASURE and count:
                return AdapterResult(
                    ComponentStatus.RETAINED,
                    "billing.owner_decision_required",
                    count,
                    next_review_at="market_profile_owner_decision_required",
                )
            return AdapterResult(ComponentStatus.COMPLETED, "billing.no_subject_rows", count)
        finally:
            conn.rollback()
            conn.close()

    @staticmethod
    def _address_has_foreign_owner(
        conn: sqlite3.Connection,
        tables: set[str],
        subject_id: str,
        address: str,
    ) -> bool:
        """Return True if another subject owns a grant binding, revocation, or action on address."""
        if "grant_bindings" in tables and (
            conn.execute(
                "SELECT 1 FROM grant_bindings WHERE email=? AND user_id!=? LIMIT 1",
                (address, subject_id),
            ).fetchone()
            is not None
        ):
            return True
        if "grant_revocations" in tables and (
            conn.execute(
                "SELECT 1 FROM grant_revocations WHERE email=? AND user_id!=? LIMIT 1",
                (address, subject_id),
            ).fetchone()
            is not None
        ):
            return True
        return "grant_actions" in tables and (
            conn.execute(
                "SELECT 1 FROM grant_actions WHERE email=? AND target_user_id!=? LIMIT 1",
                (address, subject_id),
            ).fetchone()
            is not None
        )

    @classmethod
    def _grant_lifecycle_records(
        cls,
        conn: sqlite3.Connection,
        tables: set[str],
        subject_id: str,
        email: str | None,
    ) -> tuple[
        dict[str, list[dict[str, Any]]],
        set[str],
        dict[str, tuple[AddressWindow, ...]],
        set[str],
    ]:
        """Collect subject-scoped grant lifecycle rows and bounded retired-address windows.

        ``grant_bindings``, ``grant_revocations``, and ``grant_actions`` are queried
        strictly by ``user_id`` / ``target_user_id`` so an email address later reused
        by another account can never pull another subject's rows into access or
        portability exports or inflate erasure counts.

        ``grant_retirements`` rows created under schema v5+ carry a nullable
        ``user_id`` column and are matched directly by ``user_id == subject_id``.
        For legacy unattributed rows (``user_id IS NULL`` or pre-v5 tables lacking
        the column), the walk follows ``new_email`` backwards to ``old_email`` from
        the subject's non-foreign addresses and stops fail-closed at any address
        holding a binding, revocation, or action owned by another subject.

        Retired addresses (``old_email`` of any collected retirement row) are never
        returned as unbounded webhook identifiers. A retired address is included in
        billing-derived webhook windows only when BOTH its arrival timestamp (from
        an earlier retirement step) and its departure timestamp are known. When an
        initial address has no arrival timestamp in ``billing.db`` and no identity
        store holding windows are wired, webhook correlation for that retired
        address fails closed so events of an earlier ungranted holder cannot leak
        into this subject's export; the retirement row itself is still exported.
        """
        bindings: list[dict[str, Any]] = []
        revocations: list[dict[str, Any]] = []
        actions: list[dict[str, Any]] = []
        retirements: dict[str, dict[str, Any]] = {}
        subject_emails: set[str] = set()

        if "grant_bindings" in tables:
            bindings = cls._rows(
                conn,
                "SELECT * FROM grant_bindings WHERE user_id=? ORDER BY rowid",
                subject_id,
            )
            subject_emails.update(str(row["email"]) for row in bindings)
        if "grant_revocations" in tables:
            revocations = cls._rows(
                conn,
                "SELECT * FROM grant_revocations WHERE user_id=? ORDER BY rowid",
                subject_id,
            )
            subject_emails.update(str(row["email"]) for row in revocations)
        if "grant_actions" in tables:
            actions = cls._rows(
                conn,
                "SELECT * FROM grant_actions WHERE target_user_id=? ORDER BY rowid",
                subject_id,
            )
            subject_emails.update(str(row["email"]) for row in actions)

        candidate_seeds = set(subject_emails)
        if email:
            candidate_seeds.add(email)
        safe_emails = {
            addr
            for addr in candidate_seeds
            if not cls._address_has_foreign_owner(conn, tables, subject_id, addr)
        }

        if "grant_retirements" in tables:
            retire_cols = {
                str(row[1]) for row in conn.execute("PRAGMA table_info(grant_retirements)")
            }
            has_user_col = "user_id" in retire_cols
            if has_user_col:
                for raw_row in conn.execute(
                    "SELECT * FROM grant_retirements WHERE user_id=? ORDER BY rowid",
                    (subject_id,),
                ).fetchall():
                    clean = _mapping_without_secrets(dict(raw_row))
                    retirements[str(clean["change_id"])] = clean
                    for col in ("old_email", "new_email"):
                        linked = str(clean[col])
                        if not cls._address_has_foreign_owner(conn, tables, subject_id, linked):
                            safe_emails.add(linked)

            legacy_sql = (
                "SELECT * FROM grant_retirements "
                "WHERE new_email=? AND user_id IS NULL ORDER BY rowid"
                if has_user_col
                else "SELECT * FROM grant_retirements WHERE new_email=? ORDER BY rowid"
            )
            frontier = sorted(safe_emails)
            visited = set(frontier)
            while frontier:
                curr = frontier.pop()
                for raw_row in conn.execute(legacy_sql, (curr,)).fetchall():
                    prev = str(raw_row["old_email"])
                    if cls._address_has_foreign_owner(conn, tables, subject_id, prev):
                        continue
                    clean = _mapping_without_secrets(dict(raw_row))
                    retirements.setdefault(str(clean["change_id"]), clean)
                    safe_emails.add(prev)
                    if prev not in visited:
                        visited.add(prev)
                        frontier.append(prev)

        departed_at: dict[str, datetime] = {}
        arrived_at: dict[str, datetime] = {}
        retired_old_emails: set[str] = set()
        for row in retirements.values():
            old_addr = str(row["old_email"])
            new_addr = str(row["new_email"])
            retired_old_emails.add(old_addr)
            created_dt = _parse_iso_utc(row.get("created_at"))
            if created_dt is not None:
                departed_at[old_addr] = created_dt
                arrived_at[new_addr] = created_dt

        retired_windows: dict[str, tuple[AddressWindow, ...]] = {}
        for addr, dep_dt in departed_at.items():
            arr_dt = arrived_at.get(addr)
            if arr_dt is not None and addr != email:
                retired_windows[addr] = ((arr_dt, dep_dt),)
        unbounded_emails = {
            addr for addr in safe_emails if addr not in retired_old_emails or addr == email
        }
        strictly_retired = retired_old_emails - ({email} if email else set())

        collected: dict[str, list[dict[str, Any]]] = {}
        if bindings:
            collected["grant_bindings"] = bindings
        if revocations:
            collected["grant_revocations"] = revocations
        if actions:
            collected["grant_actions"] = actions
        if retirements:
            collected["grant_retirements"] = list(retirements.values())
        return collected, unbounded_emails, retired_windows, strictly_retired

    @staticmethod
    def _webhook_events(
        conn: sqlite3.Connection,
        tables: set[str],
        identifiers: frozenset[str],
        retired_windows: Mapping[str, Sequence[AddressWindow]] | None = None,
    ) -> list[dict[str, Any]]:
        """Page provider events matching unbounded or windowed identifiers."""
        if "webhook_events" not in tables:
            return []
        windows = retired_windows or {}
        all_candidates = identifiers | frozenset(windows)
        related: list[dict[str, Any]] = []
        after = 0
        while page := conn.execute(
            SQLiteBillingRightsAdapter._WEBHOOK_PAGE_QUERY,
            (after, SQLiteBillingRightsAdapter._PAGE_ROWS),
        ).fetchall():
            for event in page:
                event_row = dict(event)
                after = int(event_row.pop("page_rowid"))
                try:
                    payload = json.loads(str(event_row.pop("payload_json")))
                except ValueError:
                    continue
                if not _contains_identifier(payload, all_candidates):
                    continue
                if not (
                    _contains_identifier(payload, identifiers)
                    or _matches_windowed_identifier(
                        payload, str(event_row.get("received_at", "")), windows
                    )
                ):
                    continue
                clean_event = _mapping_without_secrets(event_row)
                clean_event["payload"] = _value_without_secrets(payload)
                related.append(clean_event)
        return related

    @classmethod
    def _render_custody(
        cls,
        conn: sqlite3.Connection,
        tables: set[str],
        subject_id: str,
        artifact: Mapping[str, list[dict[str, Any]]],
    ) -> dict[str, list[dict[str, Any]]]:
        """Decrypt the subject's queued requests, failure reasons and result receipts.

        Worker settlement tokens and retained audio bytes are never exported; the
        audio stays downloadable through the owner's authenticated result route.
        """
        requests: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        results: list[dict[str, Any]] = []
        if "resource_operations" in tables and "resource_queue" in tables:
            for row in cls._queue_rows(conn, subject_id):
                operation = ResourceOperation(
                    **{name: row[name] for name in ResourceOperation.__dataclass_fields__}
                )
                if row["queued_request"] is not None:
                    request = ResourceQueue.decode_request(
                        operation, row["request_sha256"], row["queued_request"]
                    )
                    requests.append(
                        {
                            "operation_id": operation.operation_id,
                            "request": _value_without_secrets(request),
                        }
                    )
                failure = ResourceQueue.decode_failure(
                    operation.operation_id, row["queued_failure"]
                )
                if failure is not None:
                    failures.append(
                        {
                            "operation_id": operation.operation_id,
                            "status": failure.status,
                            "detail": _value_without_secrets(failure.detail),
                        }
                    )
        if "resource_results" in tables:
            for owned in artifact.get("resource_operations", []):
                try:
                    receipt = ResourceResults.read_receipt(
                        conn, subject_id, str(owned["operation_id"])
                    )
                except KeyError:
                    continue
                results.append(
                    {
                        "operation_id": receipt.operation_id,
                        "media_type": receipt.media_type,
                        "sha256": receipt.sha256,
                        "size": receipt.size,
                        "chunks": receipt.chunks,
                        "headers": dict(receipt.headers),
                    }
                )
        custody = {
            "render_requests": requests,
            "render_failures": failures,
            "render_results": results,
        }
        exported = {name: rows for name, rows in custody.items() if rows}
        exported.update(studio_export_privacy_records(conn, tables, subject_id))
        return exported

    @classmethod
    def _queue_rows(cls, conn: sqlite3.Connection, subject_id: str) -> Iterator[sqlite3.Row]:
        """Yield the subject's queue rows from pages read to completion before use."""
        after = ""
        while page := conn.execute(
            cls._QUEUE_PAGE_QUERY, (subject_id, after, cls._PAGE_ROWS)
        ).fetchall():
            after = str(page[-1]["operation_id"])
            yield from page

    @classmethod
    def _render_custody_count(
        cls,
        conn: sqlite3.Connection,
        tables: set[str],
        subject_id: str,
        artifact: Mapping[str, list[dict[str, Any]]],
    ) -> int:
        """Count the render custody an export would decrypt, without decrypting it."""
        count = 0
        if "resource_operations" in tables and "resource_queue" in tables:
            count += int(conn.execute(cls._QUEUE_COUNT_QUERY, (subject_id,)).fetchone()[0])
        if "resource_results" in tables:
            count += sum(
                conn.execute(
                    "SELECT 1 FROM resource_results WHERE identity=?",
                    (result_identity(subject_id, str(owned["operation_id"])),),
                ).fetchone()
                is not None
                for owned in artifact.get("resource_operations", [])
            )
        return count


class BiometricForgetterRightsAdapter:
    """Run every declared biometric forgetter when an account is erased.

    The forgetters of :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`
    remove the account's biometric readings wherever a store keeps them, including the
    readings streaming engines and compatibility routes hold in process memory, which no
    database adapter reaches. ``PUR-BIOMETRIC`` withdrawal already runs them; erasure
    runs them too (since manifest ``2026-11-24.1``), so no reading outlives the account
    until the process restarts. The record count is the number of readings or rows the
    forgetters report removed. A forgetter that raises rolls the shared session back before
    the error reaches the coordinator, as the ORM and generic adapters do, so the job's
    later components still get a working session.
    """

    component_id = "CMP-BIOMETRIC"
    manifest_version = MANIFEST_VERSION

    def __init__(
        self,
        db: Session,
        before_process: Callable[[str, str], None] | None = None,
    ) -> None:
        """Bind the request session and an optional pre-erasure identity snapshot hook."""
        self._db = db
        self._before_process = before_process

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Snapshot subject identity if configured, then forget biometric readings on erasure."""
        if self._before_process is not None:
            self._before_process(subject_id, job_id)
        if operation != RightsOperation.ERASURE:
            return AdapterResult(ComponentStatus.NOT_APPLICABLE, "biometric.no_action")
        from fluctara.privacy.admissions import choice_admissions
        from fluctara.privacy.biometric_retention import forget_biometric_data

        try:
            removed = choice_admissions.erase(
                subject_id, "PUR-BIOMETRIC", lambda: forget_biometric_data(subject_id, self._db)
            )
        except Exception:
            # The job's later components share this session; leave it usable for them.
            self._db.rollback()
            raise
        return AdapterResult(
            ComponentStatus.COMPLETED, "biometric.forgotten", sum(removed.values())
        )


class CompatMemoryRightsAdapter:
    """Erase non-biometric per-account compatibility state held in the serving process.

    Runs every hook declared in
    :data:`fluctara.privacy.compat_memory_erasure.COMPAT_MEMORY_ERASERS` for modules
    currently loaded in the serving process (since manifest ``2026-11-24.2``). Runs after
    ``CMP-BIOMETRIC`` so biometric readings are counted once by the biometric component
    and the remaining non-biometric account records are cleared here without importing
    dormant compatibility routers.
    """

    component_id = "CMP-COMPAT-MEMORY"
    manifest_version = MANIFEST_VERSION

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Erase the subject's process-memory compatibility records on erasure."""
        del job_id
        if operation != RightsOperation.ERASURE:
            return AdapterResult(ComponentStatus.NOT_APPLICABLE, "compat_memory.no_action")
        from fluctara.privacy.compat_memory_erasure import erase_compat_memory_data

        removed = erase_compat_memory_data(subject_id)
        return AdapterResult(
            ComponentStatus.COMPLETED, "compat_memory.erased", sum(removed.values())
        )


class DeviceRightsAdapter:
    """Bridge to the process-local compatibility device authority."""

    component_id = "CMP-DEVICE"
    manifest_version = MANIFEST_VERSION

    def __init__(self, service_getter: Callable[[], Any]) -> None:
        """Bind a getter that returns the current device compatibility service."""
        self._service_getter = service_getter

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Apply this adapter's privacy operation to one subject-scoped request."""
        service = self._service_getter()
        if not hasattr(service, "rights_process"):
            return AdapterResult(
                ComponentStatus.FAILED,
                "device.adapter_contract_missing",
                exception_code="contract.missing",
            )
        result = service.rights_process(operation.value, subject_id, job_id)
        if not isinstance(result, Mapping):
            raise TypeError("device rights result must be a mapping")
        status = ComponentStatus(str(result["status"]))
        return AdapterResult(
            status,
            str(result["action_code"]),
            int(result.get("record_count", 0)),
            artifact=result.get("artifact"),
            retryable=bool(result.get("retryable", False)),
            exception_code=result.get("exception_code"),
            next_review_at=result.get("next_review_at"),
        )


class ProcessorRightsAdapter:
    """Fail closed when an enabled external telemetry processor lacks a hook."""

    component_id = "CMP-TELEMETRY"
    manifest_version = MANIFEST_VERSION

    def __init__(self, enabled_getter: Callable[[], Iterable[str]]) -> None:
        """Bind a getter that names the enabled external telemetry processors."""
        self._enabled_getter = enabled_getter

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Apply this adapter's privacy operation to one subject-scoped request."""
        del operation, subject_id, job_id
        enabled = sorted(set(self._enabled_getter()))
        if not enabled:
            return AdapterResult(ComponentStatus.NOT_APPLICABLE, "telemetry.disabled")
        return AdapterResult(
            ComponentStatus.FAILED,
            "telemetry.processor_reconciliation_required",
            len(enabled),
            exception_code="processor.hook_required",
            retryable=False,
        )


class CentralRightsAdapter:
    """Cover the grants, restrictions, and bounded request-evidence authority."""

    component_id = "CMP-RIGHTS"
    manifest_version = MANIFEST_VERSION

    def __init__(self, store: RightsJobStore) -> None:
        """Bind the durable rights journal."""
        self._store = store

    def consent_proofs(self, subject_id: str) -> list[ConsentProof]:
        """Return every purpose decision of the subject as a proof, before erasure.

        Parameters
        ----------
        subject_id : str
            The account being erased.

        Returns
        -------
        list[ConsentProof]
            One proof per recorded decision in ``rights_grants``.
        """
        return self._store.grant_decisions(subject_id)

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Apply this adapter's privacy operation to one subject-scoped request."""
        del job_id
        if operation in _READ_OPERATIONS:
            grants = self._store.latest_grants(subject_id)
            restrictions = self._store.latest_restrictions(subject_id)
            return AdapterResult(
                ComponentStatus.COMPLETED,
                "rights.choices_exported",
                len(grants) + len(restrictions),
                artifact={"grants": grants, "restrictions": restrictions},
            )
        if operation == RightsOperation.ERASURE:
            deleted = self._store.purge_subject_choices(subject_id)
            # The coordinator kept the minimised consent proofs (RET-CONSENT-PROOF) before
            # any component erased; the request evidence still awaits its retention decision.
            return AdapterResult(
                ComponentStatus.RETAINED,
                "rights.choices_erased_consent_proofs_and_request_evidence_retained",
                deleted + 1,
                next_review_at="rights_evidence_owner_decision_required",
            )
        return AdapterResult(ComponentStatus.COMPLETED, "rights.central_state_applied")


class BackupTombstoneAdapter:
    """Persist erasure tombstones and block restore claims until reconciliation."""

    component_id = "CMP-BACKUP"
    manifest_version = MANIFEST_VERSION

    def __init__(self, store: RightsJobStore) -> None:
        """Bind the durable rights journal."""
        self._store = store

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Apply this adapter's privacy operation to one subject-scoped request."""
        if operation == RightsOperation.ERASURE:
            self._store.add_tombstone(subject_id, self.component_id, job_id)
            return AdapterResult(
                ComponentStatus.DELAYED,
                "backup.tombstone_recorded",
                1,
                next_review_at="next_restore_or_backup_expiry",
            )
        pending = self._store.pending_tombstones(subject_id)
        if operation == RightsOperation.RESTORE_RECONCILIATION and pending:
            return AdapterResult(
                ComponentStatus.DELAYED,
                "backup.restore_reconciliation_required",
                pending,
                next_review_at="operator_restore_reconciliation",
            )
        return AdapterResult(
            ComponentStatus.COMPLETED,
            "backup.no_pending_tombstone" if not pending else "backup.tombstone_visible",
            pending,
        )


def enabled_telemetry_processors() -> list[str]:
    """Return enabled processor names without exposing endpoint values."""
    enabled = []
    if sentry_dsn():
        enabled.append("sentry")
    if otel_endpoint():
        enabled.append("otlp")
    return enabled


def _existing_outcome_tracker() -> Any | None:
    """Return the clinical outcome store if it exists (imported on first use, as routes do)."""
    from fluctara.api.v1.clinical import existing_outcome_tracker

    return existing_outcome_tracker()


def _existing_arsis_service() -> Any | None:
    """Return the ARSIS profile service if its store exists (imported on first use)."""
    from fluctara.intelligence.arsis import existing_arsis_service

    return existing_arsis_service()


def _snapshot_subject_email(db: Session, auth_path: str, subject_id: str) -> str | None:
    """Resolve the subject email from authoritative ``auth.db`` first, falling back to ORM."""
    if auth_path != ":memory:" and Path(auth_path).is_file():
        conn = sqlite3.connect(auth_path, timeout=5.0)
        try:
            tables = {
                str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if "users" in tables:
                row = conn.execute("SELECT email FROM users WHERE id=?", (subject_id,)).fetchone()
                if row and row[0]:
                    return str(row[0])
        finally:
            conn.close()
    orm_email = db.scalar(select(User.email).where(User.id == subject_id))
    return str(orm_email) if orm_email else None


def read_auth_db_holding_windows(
    auth_path: str,
    subject_id: str,
    *,
    cap_open_at: datetime | None = None,
) -> dict[str, list[AddressWindow]] | None:
    """Derive bounded ``(arrival_dt, departure_dt)`` email holding windows from ``auth.db``.

    Combines ``users.created_at`` with completed ``email_change_requests`` rows
    (``consumed_at IS NOT NULL`` ordered chronologically) so every address ever
    held by ``subject_id`` — including its first address and its current address
    — carries a concrete lower bound. Returns ``None`` when ``auth.db`` is
    inactive or lacks the user row, and returns ``{}`` (fail closed) when a
    stored ``created_at`` or ``consumed_at`` timestamp cannot be parsed.
    """
    if auth_path == ":memory:" or not Path(auth_path).is_file():
        return None
    conn = sqlite3.connect(auth_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        tables = {
            str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "users" not in tables:
            return None
        user_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(users)")}
        if "created_at" not in user_cols:
            return None
        user = conn.execute(
            "SELECT email, created_at FROM users WHERE id=?", (subject_id,)
        ).fetchone()
        if user is None:
            return None
        created_dt = _parse_iso_utc(user["created_at"])
        if created_dt is None:
            return {}
        transitions: list[sqlite3.Row] = []
        if "email_change_requests" in tables:
            transitions = conn.execute(
                "SELECT old_email, new_email, consumed_at FROM email_change_requests "
                "WHERE user_id=? AND consumed_at IS NOT NULL ORDER BY consumed_at ASC, rowid ASC",
                (subject_id,),
            ).fetchall()
    finally:
        conn.close()

    windows: dict[str, list[AddressWindow]] = {}
    cursor_dt = created_dt
    for row in transitions:
        consumed_dt = _parse_iso_utc(row["consumed_at"])
        if consumed_dt is None:
            return {}
        old_addr = str(row["old_email"])
        windows.setdefault(old_addr, []).append((cursor_dt, consumed_dt))
        cursor_dt = consumed_dt
    current_email = str(user["email"]).strip()
    if current_email:
        windows.setdefault(current_email, []).append((cursor_dt, cap_open_at))
    return windows


def _snapshot_subject_holding_windows(
    db: Session,
    auth_path: str,
    subject_id: str,
    *,
    cap_open_at: datetime | None = None,
) -> dict[str, list[AddressWindow]] | None:
    """Resolve email holding windows from ``auth.db`` first, falling back to ORM ``User``."""
    auth_windows = read_auth_db_holding_windows(auth_path, subject_id, cap_open_at=cap_open_at)
    if auth_windows is not None:
        return auth_windows
    orm_row = db.execute(
        select(User.email, sa_cast(User.created_at, String)).where(User.id == subject_id)
    ).first()
    if orm_row is None or not orm_row[0]:
        return None
    created_dt = _parse_iso_utc(orm_row[1])
    if created_dt is None:
        return {}
    return {str(orm_row[0]): [(created_dt, cap_open_at)]}


def _serialise_holding_windows(
    windows: Mapping[str, Sequence[AddressWindow]],
) -> dict[str, list[tuple[str, str | None]]]:
    """Serialise aware UTC holding windows to ISO-8601 string tuples for durable storage."""
    return {
        addr: [
            (start.isoformat(), end.isoformat() if end is not None else None)
            for start, end in spans
        ]
        for addr, spans in windows.items()
    }


def _deserialise_holding_windows(
    raw: Mapping[str, Sequence[tuple[str, str | None]]],
) -> dict[str, list[AddressWindow]]:
    """Parse stored ISO-8601 holding window tuples back into aware UTC datetimes."""
    parsed: dict[str, list[AddressWindow]] = {}
    for addr, spans in raw.items():
        addr_windows: list[AddressWindow] = []
        for start_raw, end_raw in spans:
            start_dt = _parse_iso_utc(start_raw)
            if start_dt is None:
                return {}
            end_dt = _parse_iso_utc(end_raw) if end_raw is not None else None
            if end_raw is not None and end_dt is None:
                return {}
            addr_windows.append((start_dt, end_dt))
        parsed[addr] = addr_windows
    return parsed


def build_default_adapters(db: Session, store: RightsJobStore) -> list[RightsAdapter]:
    """Build every mandatory manifest adapter from current authorities."""
    from fluctara.api.v1.sessions import get_store as get_session_store
    from fluctara.devices.wearables_compat import get_wearables_compat_service

    auth_path = auth_db_path()
    email_snapshot: dict[tuple[str, str], str | None] = {}
    windows_snapshot: dict[tuple[str, str], dict[str, list[AddressWindow]] | None] = {}

    def capture_subject_email(subject_id: str, job_id: str) -> None:
        """Persist subject email and bounded holding windows before user rows are erased."""
        key = (subject_id, job_id)
        if key in email_snapshot:
            return
        email = store.erasure_billing_email(subject_id, job_id)
        persisted_raw = store.erasure_billing_windows(subject_id, job_id)
        windows = (
            _deserialise_holding_windows(persisted_raw)
            if persisted_raw is not None
            else _snapshot_subject_holding_windows(
                db, auth_path, subject_id, cap_open_at=datetime.now(UTC)
            )
        )
        if email is None:
            email = _snapshot_subject_email(db, auth_path, subject_id)
        if email:
            store.record_erasure_billing_email(
                subject_id,
                job_id,
                email,
                holding_windows=(
                    _serialise_holding_windows(windows) if windows is not None else None
                ),
            )
        email_snapshot[key] = email
        windows_snapshot[key] = windows

    def email_for_subject_job(subject_id: str, job_id: str) -> str | None:
        """Return the durable pre-erasure email for ``(subject_id, job_id)``."""
        key = (subject_id, job_id)
        if key in email_snapshot and email_snapshot[key]:
            return email_snapshot[key]
        persisted = store.erasure_billing_email(subject_id, job_id)
        if persisted:
            email_snapshot[key] = persisted
            return persisted
        live = _snapshot_subject_email(db, auth_path, subject_id)
        if live:
            email_snapshot[key] = live
        return live

    def windows_for_subject_job(
        subject_id: str, job_id: str
    ) -> dict[str, list[AddressWindow]] | None:
        """Return durable pre-erasure or live email holding windows for ``(subject_id, job_id)``."""
        key = (subject_id, job_id)
        if key in windows_snapshot:
            return windows_snapshot[key]
        persisted_raw = store.erasure_billing_windows(subject_id, job_id)
        if persisted_raw is not None:
            parsed = _deserialise_holding_windows(persisted_raw)
            windows_snapshot[key] = parsed
            return parsed
        live = _snapshot_subject_holding_windows(db, auth_path, subject_id)
        if live is not None:
            windows_snapshot[key] = live
        return live

    return [
        BiometricForgetterRightsAdapter(db, before_process=capture_subject_email),
        CompatMemoryRightsAdapter(),
        SQLAlchemyRightsAdapter(db, store),
        SQLiteAuthRightsAdapter(auth_path),
        SQLiteMailRightsAdapter(mail_db_path()),
        SQLiteBillingRightsAdapter(
            billing_db_path(),
            job_email_getter=email_for_subject_job,
            prepare_erasure_hook=capture_subject_email,
            job_holding_windows_getter=windows_for_subject_job,
        ),
        AuxiliaryStoreRightsAdapter(
            get_session_store, _existing_outcome_tracker, _existing_arsis_service
        ),
        build_integrity_adapter(),
        GenericStoreRightsAdapter(db),
        DeviceRightsAdapter(get_wearables_compat_service),
        ProcessorRightsAdapter(enabled_telemetry_processors),
        CentralRightsAdapter(store),
        BackupTombstoneAdapter(store),
    ]


__all__ = [
    "AddressWindow",
    "AuxiliaryStoreRightsAdapter",
    "BackupTombstoneAdapter",
    "BiometricForgetterRightsAdapter",
    "CentralRightsAdapter",
    "CompatMemoryRightsAdapter",
    "DeviceRightsAdapter",
    "GenericStoreRightsAdapter",
    "NON_PERSONAL_OR_SEPARATE_AUTHORITY_TABLES",
    "ProcessorRightsAdapter",
    "SQLAlchemyRightsAdapter",
    "SQLiteAuthRightsAdapter",
    "SQLiteBillingRightsAdapter",
    "SQLiteMailRightsAdapter",
    "build_default_adapters",
    "enabled_telemetry_processors",
    "read_auth_db_holding_windows",
]
