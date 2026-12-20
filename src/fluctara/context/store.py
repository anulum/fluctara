# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Context profile store
"""Transactional encrypted persistence for short-lived owner context events."""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import cast

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.context.codec import (
    aware_utc,
    canonical_json,
    content_digest,
    seal_fields,
    unseal_fields,
)
from fluctara.context.contracts import (
    ContextClearResult,
    ContextEvent,
    ContextEventCreate,
    ContextField,
    ContextFieldDeletionRequest,
    ContextFieldDeletionResult,
    ContextSnapshot,
    ContextValueState,
    ReadinessInputRequest,
    ReadinessInputs,
    ReadinessInputState,
)
from fluctara.context.policy import context_policies, context_policy, validate_versions
from fluctara.context.validation import normalize_fields
from fluctara.db.field_seal import EncryptionKeyUnavailable, ensure_writable, phi_seal_enabled
from fluctara.db.models import (
    ContextEventRecord,
    ContextProfileRecord,
    PersonalDataFieldTombstoneRecord,
)
from fluctara.refusals import refusal_detail


class ContextNotFoundError(LookupError):
    """No context stream exists in the caller's owner scope."""


class ContextConflictError(RuntimeError):
    """Optimistic revision, replay, or observation ordering conflicts."""


class ContextPolicyError(ValueError):
    """A context field violates a purpose, provenance, or retention boundary."""


class ContextKeyUnavailable(EncryptionKeyUnavailable, ContextPolicyError):
    """The context store needs the unset PHI encryption key (server setup, not caller input)."""


class ContextProfileStore:
    """Append-only encrypted events with a retention-bounded live projection."""

    _LOCK_COUNT = 64
    _locks = tuple(threading.RLock() for _ in range(_LOCK_COUNT))

    def __init__(self, db: Session, *, now: Callable[[], datetime] | None = None) -> None:
        """Use the supplied session and clock for profile events and retention."""
        self._db = db
        self._now = now or (lambda: datetime.now(UTC))

    def append(self, owner_id: str, request: ContextEventCreate) -> ContextEvent:
        """Append or exactly replay one bounded context event."""
        ensure_writable()
        if not phi_seal_enabled():
            raise ContextKeyUnavailable("context encryption key is required")
        try:
            validate_versions(request.schema_version, request.notice_version)
            fields = normalize_fields(request.fields, self._now())
        except ValueError as exc:
            raise ContextPolicyError(refusal_detail(exc, "Invalid context fields")) from exc
        request_sha256 = content_digest(canonical_json(request))
        with self._lock(owner_id):
            self._purge_expired(owner_id)
            replay = self._replay(owner_id, request.idempotency_key, request_sha256)
            if replay is not None:
                return replay
            profile = self._profile(owner_id)
            current_revision = 0 if profile is None else profile.current_revision
            if request.expected_revision != current_revision:
                raise ContextConflictError(
                    f"expected revision {request.expected_revision}, current revision is "
                    f"{current_revision}"
                )
            self._validate_observation_order(owner_id, fields)
            now = aware_utc(self._now())
            revision = current_revision + 1
            context_id = profile.context_id if profile else self._context_id(owner_id)
            event_id = uuid.uuid4().hex
            ciphertext = seal_fields(fields)
            expiry = fields[0].expires_at
            previous_digest = profile.current_digest if profile else None
            digest = content_digest(
                canonical_json(
                    {
                        "context_id": context_id,
                        "event_id": event_id,
                        "revision": revision,
                        "schema_version": request.schema_version,
                        "notice_version": request.notice_version,
                        "ciphertext": ciphertext,
                        "previous_digest": previous_digest,
                        "created_at": now.isoformat(),
                        "expires_at": expiry.isoformat(),
                    }
                )
            )
            result = ContextEvent(
                context_id=context_id,
                event_id=event_id,
                revision=revision,
                schema_version=request.schema_version,
                notice_version=request.notice_version,
                fields=fields,
                created_at=now,
                expires_at=expiry,
                previous_digest=previous_digest,
                digest=digest,
            )
            try:
                if profile is None:
                    profile = ContextProfileRecord(
                        context_id=context_id,
                        owner_id=owner_id,
                        current_revision=0,
                        current_digest=None,
                        created_at=now,
                        updated_at=now,
                    )
                    self._db.add(profile)
                    self._db.flush()
                updated = (
                    self._db.query(ContextProfileRecord)
                    .filter(
                        ContextProfileRecord.owner_id == owner_id,
                        ContextProfileRecord.current_revision == current_revision,
                    )
                    .update(
                        {
                            "current_revision": revision,
                            "current_digest": digest,
                            "updated_at": now,
                        }
                    )
                )
                if updated != 1:
                    raise ContextConflictError("context changed concurrently")
                self._db.add(
                    ContextEventRecord(
                        event_id=event_id,
                        context_id=context_id,
                        owner_id=owner_id,
                        revision=revision,
                        schema_version=request.schema_version,
                        notice_version=request.notice_version,
                        idempotency_key=request.idempotency_key,
                        request_sha256=request_sha256,
                        fields_ciphertext=ciphertext,
                        field_ids_json=canonical_json(sorted(field.field_id for field in fields)),
                        expires_at=expiry,
                        previous_digest=previous_digest,
                        digest=digest,
                        created_at=now,
                    )
                )
                self._db.commit()
            except (IntegrityError, ContextConflictError) as exc:
                self._db.rollback()
                if isinstance(exc, ContextConflictError):
                    raise
                raise ContextConflictError("context changed concurrently") from exc
            return result

    def events(self, owner_id: str) -> tuple[ContextEvent, ...]:
        """Return the owner's unexpired immutable context events."""
        with self._lock(owner_id):
            self._require_profile(owner_id)
            self._purge_expired(owner_id)
            rows = self._active_rows(owner_id)
            return tuple(self._event(row) for row in rows)

    def snapshot(self, owner_id: str) -> ContextSnapshot:
        """Project current live fields and report expired or missing inputs."""
        with self._lock(owner_id):
            profile = self._require_profile(owner_id)
            expired = self._purge_expired(owner_id)
            fields: dict[str, ContextField] = {}
            for row in self._active_rows(owner_id):
                for field in unseal_fields(row.fields_ciphertext):
                    if field.state is ContextValueState.CLEARED:
                        fields.pop(field.field_id, None)
                    else:
                        fields[field.field_id] = field
            missing = set(context_policies()) - fields.keys()
            return ContextSnapshot(
                context_id=profile.context_id,
                revision=profile.current_revision,
                as_of=aware_utc(self._now()),
                fields=tuple(fields[key] for key in sorted(fields)),
                missing_field_ids=tuple(sorted(missing)),
                expired_field_ids=tuple(sorted(expired - fields.keys())),
            )

    def readiness(self, owner_id: str, request: ReadinessInputRequest) -> ReadinessInputs:
        """Explain exact live readiness inputs under dominant stop constraints."""
        snapshot = self.snapshot(owner_id)
        if request.context_revision != snapshot.revision:
            raise ContextConflictError(
                f"requested context revision {request.context_revision}, current revision is "
                f"{snapshot.revision}"
            )
        fields = {field.field_id: field for field in snapshot.fields}
        reasons: list[str] = []
        state = ReadinessInputState.AVAILABLE
        if request.user_stop_active:
            reasons.append("user_stop_active")
        if request.contraindication_refs:
            reasons.append("contraindication_present")
        self_report = fields.get("CTX-SELF-REPORT")
        if self_report is not None and self_report.value in {"not_ready", "prefer_rest"}:
            reasons.append("self_report_not_ready")
        if reasons:
            state = ReadinessInputState.BLOCKED
        else:
            required = {
                policy.id for policy in context_policies().values() if policy.required_for_readiness
            }
            unusable = {
                field_id
                for field_id in required
                if field_id not in fields or fields[field_id].state is not ContextValueState.VALUE
            }
            sensor = fields.get("CTX-SENSOR-QUALITY")
            if sensor is not None and sensor.value in {"invalid", "conflicting", "unavailable"}:
                unusable.add("CTX-SENSOR-QUALITY")
            if unusable:
                state = ReadinessInputState.INSUFFICIENT
                reasons.append("required_context_missing_or_unusable")
            else:
                activity = fields["CTX-ACTIVITY"]
                if activity.value in {"walking", "active"} or (
                    sensor is not None and sensor.value == "degraded"
                ):
                    state = ReadinessInputState.CAUTION
                    reasons.append("context_requires_conservative_handling")
                else:
                    reasons.append("live_context_inputs_available")
        return ReadinessInputs(
            context_id=snapshot.context_id,
            revision=snapshot.revision,
            state=state,
            reasons=tuple(reasons),
            fields=snapshot.fields,
            missing_field_ids=snapshot.missing_field_ids,
            expired_field_ids=snapshot.expired_field_ids,
            user_stop_active=request.user_stop_active,
            contraindication_refs=request.contraindication_refs,
        )

    def clear(self, owner_id: str) -> ContextClearResult:
        """Delete the owner's complete transient context stream."""
        ensure_writable()
        with self._lock(owner_id):
            deleted = (
                self._db.query(ContextEventRecord)
                .filter(ContextEventRecord.owner_id == owner_id)
                .delete(synchronize_session=False)
            )
            self._db.query(ContextProfileRecord).filter(
                ContextProfileRecord.owner_id == owner_id
            ).delete(synchronize_session=False)
            self._db.commit()
            return ContextClearResult(deleted_events=deleted)

    def delete_fields(
        self,
        owner_id: str,
        request: ContextFieldDeletionRequest,
    ) -> ContextFieldDeletionResult:
        """Redact selected values from all retained events and advance revision."""
        ensure_writable()
        if not phi_seal_enabled():
            raise ContextKeyUnavailable("context encryption key is required")
        try:
            targets = {context_policy(field_id).id for field_id in request.field_ids}
        except ValueError as exc:
            raise ContextPolicyError(refusal_detail(exc, "Invalid context fields")) from exc
        request_sha256 = content_digest(canonical_json(request))
        with self._lock(owner_id):
            replay = self._deletion_replay(owner_id, request, request_sha256)
            if replay is not None:
                return replay
            profile = self._require_profile(owner_id)
            if profile.current_revision != request.expected_revision:
                raise ContextConflictError(
                    f"expected revision {request.expected_revision}, current revision is "
                    f"{profile.current_revision}"
                )
            rows = (
                self._db.query(ContextEventRecord)
                .filter(ContextEventRecord.owner_id == owner_id)
                .order_by(ContextEventRecord.revision)
                .all()
            )
            if not rows:
                raise ContextNotFoundError("context events not found")
            prior_digest = rows[-1].digest
            previous_digest: str | None = None
            redacted_events = 0
            for row in rows:
                fields = unseal_fields(row.fields_ciphertext)
                remaining = tuple(field for field in fields if field.field_id not in targets)
                if len(remaining) != len(fields):
                    redacted_events += 1
                ciphertext = seal_fields(remaining)
                digest = self._event_digest(
                    context_id=row.context_id,
                    event_id=row.event_id,
                    revision=row.revision,
                    schema_version=row.schema_version,
                    notice_version=row.notice_version,
                    ciphertext=ciphertext,
                    previous_digest=previous_digest,
                    created_at=aware_utc(row.created_at),
                    expires_at=aware_utc(row.expires_at),
                )
                row.fields_ciphertext = ciphertext
                row.field_ids_json = canonical_json(sorted(field.field_id for field in remaining))
                row.previous_digest = previous_digest
                row.digest = digest
                previous_digest = digest
            now = aware_utc(self._now())
            revision = profile.current_revision + 1
            event_id = uuid.uuid4().hex
            expiry = now + timedelta(minutes=1)
            ciphertext = seal_fields(())
            digest = self._event_digest(
                context_id=profile.context_id,
                event_id=event_id,
                revision=revision,
                schema_version=rows[-1].schema_version,
                notice_version=rows[-1].notice_version,
                ciphertext=ciphertext,
                previous_digest=previous_digest,
                created_at=now,
                expires_at=expiry,
            )
            tombstone_id = f"context-field-{uuid.uuid4().hex}"
            self._db.add(
                ContextEventRecord(
                    event_id=event_id,
                    context_id=profile.context_id,
                    owner_id=owner_id,
                    revision=revision,
                    schema_version=rows[-1].schema_version,
                    notice_version=rows[-1].notice_version,
                    idempotency_key=request.idempotency_key,
                    request_sha256=request_sha256,
                    fields_ciphertext=ciphertext,
                    field_ids_json="[]",
                    expires_at=expiry,
                    previous_digest=previous_digest,
                    digest=digest,
                    created_at=now,
                )
            )
            self._db.add(
                PersonalDataFieldTombstoneRecord(
                    tombstone_id=tombstone_id,
                    owner_id=owner_id,
                    domain="context_profile",
                    idempotency_key=request.idempotency_key,
                    request_sha256=request_sha256,
                    field_ids_json=canonical_json(sorted(targets)),
                    redacted_records=redacted_events,
                    previous_revision=profile.current_revision,
                    resulting_revision=revision,
                    prior_digest=prior_digest,
                    resulting_digest=digest,
                    created_at=now,
                )
            )
            profile.current_revision = revision
            profile.current_digest = digest
            profile.updated_at = now
            try:
                self._db.commit()
            except IntegrityError as exc:
                self._db.rollback()
                raise ContextConflictError("context changed concurrently") from exc
            return ContextFieldDeletionResult(
                tombstone_id=tombstone_id,
                context_id=profile.context_id,
                deleted_field_ids=tuple(sorted(targets)),
                redacted_events=redacted_events,
                previous_revision=request.expected_revision,
                revision=revision,
                prior_digest=prior_digest,
                digest=digest,
                created_at=now,
            )

    def active_purposes(self, owner_id: str) -> tuple[str, ...]:
        """Return purposes represented anywhere in the still-live event stream."""
        with self._lock(owner_id):
            self._require_profile(owner_id)
            self._purge_expired(owner_id)
            policies = context_policies()
            field_ids: set[str] = set()
            for row in self._active_rows(owner_id):
                field_ids.update(cast(list[str], json.loads(row.field_ids_json)))
            return tuple(sorted({policies[field_id].purpose_id for field_id in field_ids}))

    def _validate_observation_order(
        self, owner_id: str, incoming: tuple[ContextField, ...]
    ) -> None:
        latest: dict[str, ContextField] = {}
        for row in self._active_rows(owner_id):
            for field in unseal_fields(row.fields_ciphertext):
                latest[field.field_id] = field
        for field in incoming:
            current = latest.get(field.field_id)
            if current is not None and field.observed_at <= current.observed_at:
                raise ContextConflictError(
                    f"field {field.field_id} is not newer than the current observation"
                )

    def _profile(self, owner_id: str) -> ContextProfileRecord | None:
        return (
            self._db.query(ContextProfileRecord)
            .filter(ContextProfileRecord.owner_id == owner_id)
            .one_or_none()
        )

    def _require_profile(self, owner_id: str) -> ContextProfileRecord:
        profile = self._profile(owner_id)
        if profile is None:
            raise ContextNotFoundError("context profile not found")
        return profile

    def _active_rows(self, owner_id: str) -> list[ContextEventRecord]:
        now = aware_utc(self._now())
        return (
            self._db.query(ContextEventRecord)
            .filter(
                ContextEventRecord.owner_id == owner_id,
                ContextEventRecord.expires_at > now,
            )
            .order_by(ContextEventRecord.revision)
            .all()
        )

    def _purge_expired(self, owner_id: str) -> set[str]:
        now = aware_utc(self._now())
        rows = (
            self._db.query(ContextEventRecord)
            .filter(
                ContextEventRecord.owner_id == owner_id,
                ContextEventRecord.expires_at <= now,
            )
            .all()
        )
        expired: set[str] = set()
        for row in rows:
            expired.update(cast(list[str], json.loads(row.field_ids_json)))
            self._db.delete(row)
        if rows:
            self._db.commit()
        return expired

    def _event(self, row: ContextEventRecord) -> ContextEvent:
        return ContextEvent(
            context_id=row.context_id,
            event_id=row.event_id,
            revision=row.revision,
            schema_version=row.schema_version,
            notice_version=row.notice_version,
            fields=unseal_fields(row.fields_ciphertext),
            created_at=aware_utc(row.created_at),
            expires_at=aware_utc(row.expires_at),
            previous_digest=row.previous_digest,
            digest=row.digest,
        )

    def _replay(
        self, owner_id: str, idempotency_key: str, request_sha256: str
    ) -> ContextEvent | None:
        row = (
            self._db.query(ContextEventRecord)
            .filter(
                ContextEventRecord.owner_id == owner_id,
                ContextEventRecord.idempotency_key == idempotency_key,
            )
            .one_or_none()
        )
        if row is None:
            return None
        if row.request_sha256 != request_sha256:
            raise ContextConflictError("idempotency key was reused with different input")
        return self._event(row)

    def _deletion_replay(
        self,
        owner_id: str,
        request: ContextFieldDeletionRequest,
        request_sha256: str,
    ) -> ContextFieldDeletionResult | None:
        row = (
            self._db.query(PersonalDataFieldTombstoneRecord)
            .filter(
                PersonalDataFieldTombstoneRecord.owner_id == owner_id,
                PersonalDataFieldTombstoneRecord.domain == "context_profile",
                PersonalDataFieldTombstoneRecord.idempotency_key == request.idempotency_key,
            )
            .one_or_none()
        )
        if row is None:
            return None
        if row.request_sha256 != request_sha256:
            raise ContextConflictError("idempotency key was reused with different input")
        return ContextFieldDeletionResult(
            tombstone_id=row.tombstone_id,
            context_id=self._context_id(owner_id),
            deleted_field_ids=tuple(cast(list[str], json.loads(row.field_ids_json))),
            redacted_events=row.redacted_records,
            previous_revision=row.previous_revision,
            revision=row.resulting_revision,
            prior_digest=row.prior_digest,
            digest=row.resulting_digest,
            created_at=aware_utc(row.created_at),
        )

    @staticmethod
    def _event_digest(
        *,
        context_id: str,
        event_id: str,
        revision: int,
        schema_version: str,
        notice_version: str,
        ciphertext: str,
        previous_digest: str | None,
        created_at: datetime,
        expires_at: datetime,
    ) -> str:
        return content_digest(
            canonical_json(
                {
                    "context_id": context_id,
                    "event_id": event_id,
                    "revision": revision,
                    "schema_version": schema_version,
                    "notice_version": notice_version,
                    "ciphertext": ciphertext,
                    "previous_digest": previous_digest,
                    "created_at": created_at.isoformat(),
                    "expires_at": expires_at.isoformat(),
                }
            )
        )

    @classmethod
    def _lock(cls, owner_id: str) -> threading.RLock:
        return cls._locks[hash(owner_id) % cls._LOCK_COUNT]

    @staticmethod
    def _context_id(owner_id: str) -> str:
        return "context-" + content_digest(f"fluctara-context-v1:{owner_id}")[:32]
