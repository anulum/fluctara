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
from datetime import UTC, datetime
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
    ContextSnapshot,
    ContextValueState,
    ReadinessInputRequest,
    ReadinessInputs,
    ReadinessInputState,
)
from fluctara.context.policy import context_policies, validate_versions
from fluctara.context.validation import normalize_fields
from fluctara.db.field_seal import ensure_writable, phi_seal_enabled
from fluctara.db.models import ContextEventRecord, ContextProfileRecord


class ContextNotFoundError(LookupError):
    """No context stream exists in the caller's owner scope."""


class ContextConflictError(RuntimeError):
    """Optimistic revision, replay, or observation ordering conflicts."""


class ContextPolicyError(ValueError):
    """A context field violates a purpose, provenance, or retention boundary."""


class ContextProfileStore:
    """Append-only encrypted events with a retention-bounded live projection."""

    _LOCK_COUNT = 64
    _locks = tuple(threading.RLock() for _ in range(_LOCK_COUNT))

    def __init__(self, db: Session, *, now: Callable[[], datetime] | None = None) -> None:
        self._db = db
        self._now = now or (lambda: datetime.now(UTC))

    def append(self, owner_id: str, request: ContextEventCreate) -> ContextEvent:
        """Append or exactly replay one bounded context event."""

        ensure_writable()
        if not phi_seal_enabled():
            raise ContextPolicyError("context encryption key is required")
        try:
            validate_versions(request.schema_version, request.notice_version)
            fields = normalize_fields(request.fields, self._now())
        except ValueError as exc:
            raise ContextPolicyError(str(exc)) from exc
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

    @classmethod
    def _lock(cls, owner_id: str) -> threading.RLock:
        return cls._locks[hash(owner_id) % cls._LOCK_COUNT]

    @staticmethod
    def _context_id(owner_id: str) -> str:
        return "context-" + content_digest(f"fluctara-context-v1:{owner_id}")[:32]
