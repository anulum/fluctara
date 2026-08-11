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
from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime
from pathlib import Path
from typing import Any, cast

from sqlalchemy import delete, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from fluctara.config import (
    auth_db_path,
    billing_db_path,
    mail_db_path,
    otel_endpoint,
    sentry_dsn,
)
from fluctara.db import field_seal
from fluctara.db.models import (
    AnalyticsEvent,
    AuditEntry,
    BiometricRecord,
    BodyProfileRecord,
    BodyProfileRevisionRecord,
    ClinicalOutcome,
    ConsentRecord,
    ContextEventRecord,
    ContextProfileRecord,
    EntSession,
    GenericStore,
    GroupSession,
    Notification,
    NotificationEscalationPolicy,
    NotificationPreference,
    NotificationRule,
    PersonalDataFieldTombstoneRecord,
    Preset,
    Profile,
    QuestionnaireResponseRecord,
    Report,
    TenantMember,
    User,
)
from fluctara.privacy.registry import MANIFEST_VERSION
from fluctara.privacy.rights import (
    AdapterResult,
    ComponentStatus,
    RightsAdapter,
    RightsJobStore,
    RightsOperation,
)
from fluctara.privacy.sovereignty import personal_profile_export

_READ_OPERATIONS = frozenset({RightsOperation.ACCESS, RightsOperation.PORTABILITY})
_NO_VALUE_COLUMNS = frozenset(
    {
        "password_hash",
        "token_hash",
        "lookup_hash",
        "secret_sealed",
        "pending_sealed",
        "recovery_json",
        "public_key",
        "challenge",
        "requested_ip_hash",
        "user_agent_hash",
        "ip_address",
        "user_agent",
        "url",
    }
)


def _json_value(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, bytes):
        return {"binary_length": len(value)}
    return value


def _mapping_without_secrets(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: _json_value(value)
        for key, value in row.items()
        if key not in _NO_VALUE_COLUMNS and not key.endswith("_sealed")
    }


def _value_without_secrets(value: Any) -> Any:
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
    if isinstance(value, Mapping):
        return any(_contains_identifier(nested, identifiers) for nested in value.values())
    if isinstance(value, list):
        return any(_contains_identifier(item, identifiers) for item in value)
    return isinstance(value, str) and value in identifiers


class SQLAlchemyRightsAdapter:
    """Export and erase owner-scoped rows in the primary ORM store."""

    component_id = "CMP-ORM"
    manifest_version = MANIFEST_VERSION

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
    )

    _DELETE_ORDER = (
        PersonalDataFieldTombstoneRecord,
        ContextEventRecord,
        ContextProfileRecord,
        BodyProfileRevisionRecord,
        BodyProfileRecord,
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
        self._db = db
        self._rights_store = rights_store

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
        if model is User:
            return User.id == subject_id
        if model is GroupSession:
            return GroupSession.host_user_id == subject_id
        if model in {
            BodyProfileRecord,
            BodyProfileRevisionRecord,
            ContextProfileRecord,
            ContextEventRecord,
            PersonalDataFieldTombstoneRecord,
        }:
            return model.owner_id == subject_id
        return model.user_id == subject_id

    def _export(self, subject_id: str) -> dict[str, list[dict[str, Any]]]:
        artifact: dict[str, list[dict[str, Any]]] = {}
        for model in self._DIRECT_TABLES:
            rows = self._db.execute(
                select(model.__table__).where(self._subject_clause(model, subject_id))
            ).mappings()
            values = [_mapping_without_secrets(dict(row)) for row in rows]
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
            retained = int(
                self._db.scalar(
                    select(AuditEntry.id).where(AuditEntry.user_id == subject_id).limit(1)
                )
                is not None
            )
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        return deleted, retained


class GenericStoreRightsAdapter:
    """Cover every GenericStore row through its authoritative owner column."""

    component_id = "CMP-GENERIC"
    manifest_version = MANIFEST_VERSION

    def __init__(self, db: Session) -> None:
        self._db = db

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Apply this adapter's privacy operation to one subject-scoped request."""
        del job_id
        if operation in _READ_OPERATIONS:
            rows = self._db.execute(
                select(GenericStore.__table__).where(GenericStore.user_id == subject_id)
            ).mappings()
            artifact = [
                {
                    "engine": row["engine"],
                    "entity_type": row["entity_type"],
                    "entity_id": row["entity_id"],
                    "created_at": _json_value(row["created_at"]),
                    "updated_at": _json_value(row["updated_at"]),
                    "data": _value_without_secrets(
                        json.loads(field_seal.unseal(str(row["data_json"])))
                    ),
                }
                for row in rows
            ]
            return AdapterResult(
                ComponentStatus.COMPLETED,
                "generic.exported",
                len(artifact),
                artifact=artifact,
            )
        if operation == RightsOperation.ERASURE:
            try:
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
                int(result.rowcount or 0),
            )
        return AdapterResult(ComponentStatus.COMPLETED, "generic.central_state_applied")


class AuxiliaryStoreRightsAdapter:
    """Cover the raw SQLite session/recording store used by session routes."""

    component_id = "CMP-AUXILIARY"
    manifest_version = MANIFEST_VERSION

    def __init__(self, store_getter: Callable[[], Any]) -> None:
        self._store_getter = store_getter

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
        if operation in _READ_OPERATIONS:
            artifact = []
            count = 0
            for session in sessions:
                recordings = [
                    store.recording_sample_to_dict(row) for row in store.get_recording(session.id)
                ]
                artifact.append({"session": store.to_dict(session), "recording": recordings})
                count += 1 + len(recordings)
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
            return AdapterResult(ComponentStatus.COMPLETED, "auxiliary.erased", count)
        return AdapterResult(ComponentStatus.COMPLETED, "auxiliary.central_state_applied")


class SQLiteRightsAdapter:
    """Base for current auth, mail and billing SQLite stores."""

    manifest_version = MANIFEST_VERSION
    component_id = ""

    def __init__(self, path: str) -> None:
        self._path = path

    def _connect(self) -> sqlite3.Connection | None:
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
        return {
            str(row[0]) for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }

    @staticmethod
    def _rows(
        conn: sqlite3.Connection,
        table: str,
        column: str,
        value: str,
    ) -> list[dict[str, Any]]:
        # Table and column names are fixed constants owned by each subclass.
        rows = conn.execute(
            f'SELECT * FROM "{table}" WHERE "{column}" = ?',  # noqa: S608  # nosec B608
            (value,),
        ).fetchall()
        return [_mapping_without_secrets(dict(row)) for row in rows]

    @staticmethod
    def _delete(
        conn: sqlite3.Connection,
        table: str,
        column: str,
        value: str,
    ) -> int:
        cursor = conn.execute(
            f'DELETE FROM "{table}" WHERE "{column}" = ?',  # noqa: S608  # nosec B608
            (value,),
        )
        return int(cursor.rowcount or 0)


class SQLiteAuthRightsAdapter(SQLiteRightsAdapter):
    """Cover account credentials and security records in auth.db."""

    component_id = "CMP-AUTH"
    _USER_TABLES = (
        ("refresh_tokens", "user_id"),
        ("mfa_attempts", "user_id"),
        ("mfa", "user_id"),
        ("email_verification_events", "user_id"),
        ("email_verification_tokens", "user_id"),
        ("passkey_challenges", "user_id"),
        ("passkey_credentials", "user_id"),
        ("passkey_security_epochs", "user_id"),
    )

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
                for table, column in self._USER_TABLES:
                    if table in tables:
                        rows = self._rows(conn, table, column, subject_id)
                        if rows:
                            artifact[table] = rows
                if email is not None and "login_attempts" in tables:
                    rows = self._rows(conn, "login_attempts", "email", email)
                    if rows:
                        artifact["login_attempts"] = rows
                if "auth_audit_events" in tables:
                    rows = self._rows(conn, "auth_audit_events", "user_id", subject_id)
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
                for table, column in self._USER_TABLES:
                    if table in tables:
                        deleted += self._delete(conn, table, column, subject_id)
                if email is not None and "login_attempts" in tables:
                    deleted += self._delete(conn, "login_attempts", "email", email)
                if "users" in tables:
                    deleted += self._delete(conn, "users", "id", subject_id)
                retained = 0
                if "auth_audit_events" in tables:
                    retained = len(self._rows(conn, "auth_audit_events", "user_id", subject_id))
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
        ("mail_preferences", "user_id"),
        ("mail_consents", "user_id"),
        ("mail_unsubscribe_tokens", "user_id"),
        ("mail_unsubscribe_events", "user_id"),
        ("mail_outbox", "user_id"),
    )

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
                for table, column in self._USER_TABLES:
                    if table in tables:
                        rows = self._rows(conn, table, column, subject_id)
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
                for table, column in reversed(self._USER_TABLES):
                    if table in tables:
                        deleted += self._delete(conn, table, column, subject_id)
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
    """Export billing rows and fail closed to retained pending a legal profile."""

    component_id = "CMP-BILLING"
    _USER_TABLES = (
        ("checkout_sessions", "user_id"),
        ("subscriptions", "user_id"),
        ("invoices", "user_id"),
    )

    def __init__(
        self,
        path: str,
        email_getter: Callable[[str], str | None] | None = None,
    ) -> None:
        super().__init__(path)
        self._email_getter = email_getter or (lambda _subject_id: None)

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
            return AdapterResult(ComponentStatus.NOT_APPLICABLE, "billing.store_not_active")
        try:
            tables = self._tables(conn)
            artifact: dict[str, list[dict[str, Any]]] = {}
            identifiers = {subject_id}
            for table, column in self._USER_TABLES:
                if table in tables:
                    rows = self._rows(conn, table, column, subject_id)
                    if rows:
                        artifact[table] = rows
                        for row in rows:
                            identifiers.update(
                                str(value)
                                for key, value in row.items()
                                if key.endswith("_id") and value
                            )
            email = self._email_getter(subject_id)
            if email:
                identifiers.add(email)
                if "grants" in tables:
                    grants = self._rows(conn, "grants", "email", email)
                    if grants:
                        artifact["grants"] = grants
            if "webhook_events" in tables:
                related_events = []
                for event in conn.execute("SELECT * FROM webhook_events").fetchall():
                    event_row = dict(event)
                    try:
                        payload = json.loads(str(event_row.pop("payload_json")))
                    except (TypeError, ValueError, json.JSONDecodeError):
                        continue
                    if _contains_identifier(payload, frozenset(identifiers)):
                        clean_event = _mapping_without_secrets(event_row)
                        clean_event["payload"] = _value_without_secrets(payload)
                        related_events.append(clean_event)
                if related_events:
                    artifact["webhook_events"] = related_events
            count = sum(len(rows) for rows in artifact.values())
            if operation in _READ_OPERATIONS:
                return AdapterResult(
                    ComponentStatus.COMPLETED,
                    "billing.exported",
                    count,
                    artifact=artifact,
                )
            if operation == RightsOperation.ERASURE and count:
                return AdapterResult(
                    ComponentStatus.RETAINED,
                    "billing.owner_decision_required",
                    count,
                    next_review_at="market_profile_owner_decision_required",
                )
            return AdapterResult(ComponentStatus.COMPLETED, "billing.no_subject_rows", count)
        finally:
            conn.close()


class DeviceRightsAdapter:
    """Bridge to the process-local compatibility device authority."""

    component_id = "CMP-DEVICE"
    manifest_version = MANIFEST_VERSION

    def __init__(self, service_getter: Callable[[], Any]) -> None:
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
        self._store = store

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
            return AdapterResult(
                ComponentStatus.RETAINED,
                "rights.choices_erased_request_evidence_retained",
                deleted + 1,
                next_review_at="rights_evidence_owner_decision_required",
            )
        return AdapterResult(ComponentStatus.COMPLETED, "rights.central_state_applied")


class BackupTombstoneAdapter:
    """Persist erasure tombstones and block restore claims until reconciliation."""

    component_id = "CMP-BACKUP"
    manifest_version = MANIFEST_VERSION

    def __init__(self, store: RightsJobStore) -> None:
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


def build_default_adapters(db: Session, store: RightsJobStore) -> list[RightsAdapter]:
    """Build every mandatory manifest adapter from current authorities."""

    from fluctara.api.v1.sessions import get_store as get_session_store
    from fluctara.devices.wearables_compat import get_wearables_compat_service

    def email_for_subject(subject_id: str) -> str | None:
        return db.scalar(select(User.email).where(User.id == subject_id))

    return [
        SQLAlchemyRightsAdapter(db, store),
        SQLiteAuthRightsAdapter(auth_db_path()),
        SQLiteMailRightsAdapter(mail_db_path()),
        SQLiteBillingRightsAdapter(billing_db_path(), email_for_subject),
        AuxiliaryStoreRightsAdapter(get_session_store),
        GenericStoreRightsAdapter(db),
        DeviceRightsAdapter(get_wearables_compat_service),
        ProcessorRightsAdapter(enabled_telemetry_processors),
        CentralRightsAdapter(store),
        BackupTombstoneAdapter(store),
    ]


__all__ = [
    "AuxiliaryStoreRightsAdapter",
    "BackupTombstoneAdapter",
    "CentralRightsAdapter",
    "DeviceRightsAdapter",
    "GenericStoreRightsAdapter",
    "ProcessorRightsAdapter",
    "SQLAlchemyRightsAdapter",
    "SQLiteAuthRightsAdapter",
    "SQLiteBillingRightsAdapter",
    "SQLiteMailRightsAdapter",
    "build_default_adapters",
    "enabled_telemetry_processors",
]
