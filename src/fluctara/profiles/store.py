# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body and sensory profile store
"""Transactional encrypted persistence for Body and Sensory Profile revisions."""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import cast

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.db.field_seal import EncryptionKeyUnavailable, ensure_writable, phi_seal_enabled
from fluctara.db.models import (
    BodyProfileRecord,
    BodyProfileRevisionRecord,
    PersonalDataFieldTombstoneRecord,
)
from fluctara.profiles.codec import (
    aware_utc,
    canonical_json,
    content_digest,
    seal_fields,
    unseal_fields,
)
from fluctara.profiles.contracts import (
    ProfileAuditEvent,
    ProfileField,
    ProfileFieldDeletionRequest,
    ProfileFieldDeletionResult,
    ProfileRevision,
    ProfileRevisionCreate,
    ProfileValueState,
    SelectiveProfileResponse,
)
from fluctara.profiles.policy import executable_field, field_policies, validate_registry_versions
from fluctara.profiles.validation import normalize_fields
from fluctara.refusals import refusal_detail


class ProfileNotFoundError(LookupError):
    """No Body and Sensory Profile exists in the caller's owner scope."""


class ProfileConflictError(RuntimeError):
    """Optimistic revision or idempotency evidence conflicts."""


class ProfilePolicyError(ValueError):
    """A field violates the reviewed taxonomy or purpose boundary."""


class ProfileKeyUnavailable(EncryptionKeyUnavailable, ProfilePolicyError):
    """The profile store needs the unset PHI encryption key (server setup, not caller input)."""


class BodyProfileStore:
    """Append-only owner profile store with encrypted values and value-free audit."""

    _LOCK_COUNT = 64
    _locks = tuple(threading.RLock() for _ in range(_LOCK_COUNT))

    def __init__(self, db: Session, *, now: Callable[[], datetime] | None = None) -> None:
        """Configure persistence and timestamps for encrypted profile revisions."""
        self._db = db
        self._now = now or (lambda: datetime.now(UTC))

    def append(self, owner_id: str, request: ProfileRevisionCreate) -> ProfileRevision:
        """Append or exactly replay one complete immutable snapshot."""
        ensure_writable()
        if not phi_seal_enabled():
            raise ProfileKeyUnavailable("profile encryption key is required")
        try:
            validate_registry_versions(
                request.schema_version, request.notice_version, request.purpose_id
            )
            normalized = normalize_fields(request.fields, request.purpose_id, self._now())
        except ValueError as exc:
            raise ProfilePolicyError(refusal_detail(exc, "Invalid profile fields")) from exc
        request_sha256 = content_digest(canonical_json(request))
        with self._lock(owner_id):
            replay = self._replay(owner_id, request.idempotency_key, request_sha256)
            if replay is not None:
                return replay
            profile = self._profile(owner_id)
            current = 0 if profile is None else profile.current_revision
            if current != request.expected_revision:
                raise ProfileConflictError(
                    f"expected revision {request.expected_revision}, current revision is {current}"
                )
            previous = self._revision(owner_id, current) if current else None
            self._validate_corrections(owner_id, current, normalized)
            merged = self._merge(previous.fields if previous else (), normalized)
            revision = current + 1
            profile_id = profile.profile_id if profile else self._profile_id(owner_id)
            now = aware_utc(self._now())
            ciphertext = seal_fields(merged)
            previous_digest = previous.digest if previous else None
            digest = content_digest(
                canonical_json(
                    {
                        "profile_id": profile_id,
                        "revision": revision,
                        "schema_version": request.schema_version,
                        "notice_version": request.notice_version,
                        "purpose_id": request.purpose_id,
                        "ciphertext": ciphertext,
                        "previous_digest": previous_digest,
                        "created_at": now.isoformat(),
                    }
                )
            )
            result = ProfileRevision(
                profile_id=profile_id,
                revision=revision,
                schema_version=request.schema_version,
                notice_version=request.notice_version,
                purpose_id=request.purpose_id,
                fields=merged,
                created_at=now,
                previous_digest=previous_digest,
                digest=digest,
            )
            try:
                if profile is None:
                    profile = BodyProfileRecord(
                        profile_id=profile_id,
                        owner_id=owner_id,
                        current_revision=0,
                        created_at=now,
                        updated_at=now,
                    )
                    self._db.add(profile)
                    self._db.flush()
                updated = (
                    self._db.query(BodyProfileRecord)
                    .filter(
                        BodyProfileRecord.owner_id == owner_id,
                        BodyProfileRecord.current_revision == current,
                    )
                    .update({"current_revision": revision, "updated_at": now})
                )
                if updated != 1:
                    raise ProfileConflictError("profile changed concurrently")
                self._db.add(
                    BodyProfileRevisionRecord(
                        row_id=uuid.uuid4().hex,
                        profile_id=profile_id,
                        owner_id=owner_id,
                        revision=revision,
                        schema_version=request.schema_version,
                        notice_version=request.notice_version,
                        purpose_id=request.purpose_id,
                        idempotency_key=request.idempotency_key,
                        request_sha256=request_sha256,
                        fields_ciphertext=ciphertext,
                        field_ids_json=canonical_json(sorted(field.field_id for field in merged)),
                        previous_digest=previous_digest,
                        digest=digest,
                        created_at=now,
                    )
                )
                self._db.commit()
            except (IntegrityError, ProfileConflictError) as exc:
                self._db.rollback()
                if isinstance(exc, ProfileConflictError):
                    raise
                raise ProfileConflictError("profile changed concurrently") from exc
            return result

    def latest(self, owner_id: str) -> ProfileRevision:
        """Return the latest decrypted snapshot for one authenticated owner."""
        profile = self._profile(owner_id)
        if profile is None:
            raise ProfileNotFoundError("profile not found")
        return self._revision(owner_id, profile.current_revision)

    def revisions(self, owner_id: str) -> tuple[ProfileRevision, ...]:
        """Return every retained, owner-visible profile revision."""
        profile = self._profile(owner_id)
        if profile is None:
            raise ProfileNotFoundError("profile not found")
        return tuple(
            self._revision(owner_id, revision)
            for revision in range(1, profile.current_revision + 1)
        )

    def delete_fields(
        self,
        owner_id: str,
        request: ProfileFieldDeletionRequest,
    ) -> ProfileFieldDeletionResult:
        """Redact selected values from all revisions and append a reset revision.

        The encrypted snapshots remain revision-addressable, but the selected
        values are removed from every retained ciphertext. A value-free
        tombstone binds the prior and resulting tips so restore tooling can
        suppress reintroduction without retaining the deleted values.
        """
        ensure_writable()
        if not phi_seal_enabled():
            raise ProfileKeyUnavailable("profile encryption key is required")
        targets = set(request.field_ids)
        unknown = targets - field_policies().keys()
        if unknown:
            raise ProfilePolicyError(f"unknown profile fields: {sorted(unknown)}")
        request_sha256 = content_digest(canonical_json(request))
        with self._lock(owner_id):
            replay = self._deletion_replay(owner_id, request, request_sha256)
            if replay is not None:
                return replay
            profile = self._profile(owner_id)
            if profile is None:
                raise ProfileNotFoundError("profile not found")
            if profile.current_revision != request.expected_revision:
                raise ProfileConflictError(
                    f"expected revision {request.expected_revision}, current revision is "
                    f"{profile.current_revision}"
                )
            rows = (
                self._db.query(BodyProfileRevisionRecord)
                .filter(BodyProfileRevisionRecord.owner_id == owner_id)
                .order_by(BodyProfileRevisionRecord.revision)
                .all()
            )
            if not rows:
                raise ProfileNotFoundError("profile revisions not found")
            prior_digest = rows[-1].digest
            previous_digest: str | None = None
            redacted_revisions = 0
            for row in rows:
                fields = unseal_fields(row.fields_ciphertext)
                remaining = tuple(field for field in fields if field.field_id not in targets)
                if len(remaining) != len(fields):
                    redacted_revisions += 1
                ciphertext = seal_fields(remaining)
                digest = self._revision_digest(
                    profile_id=row.profile_id,
                    revision=row.revision,
                    schema_version=row.schema_version,
                    notice_version=row.notice_version,
                    purpose_id=row.purpose_id,
                    ciphertext=ciphertext,
                    previous_digest=previous_digest,
                    created_at=aware_utc(row.created_at),
                )
                row.fields_ciphertext = ciphertext
                row.field_ids_json = canonical_json(sorted(field.field_id for field in remaining))
                row.previous_digest = previous_digest
                row.digest = digest
                previous_digest = digest
            latest = rows[-1]
            latest_fields = unseal_fields(latest.fields_ciphertext)
            now = aware_utc(self._now())
            revision = profile.current_revision + 1
            ciphertext = seal_fields(latest_fields)
            digest = self._revision_digest(
                profile_id=profile.profile_id,
                revision=revision,
                schema_version=latest.schema_version,
                notice_version=latest.notice_version,
                purpose_id=latest.purpose_id,
                ciphertext=ciphertext,
                previous_digest=previous_digest,
                created_at=now,
            )
            tombstone_id = f"profile-field-{uuid.uuid4().hex}"
            self._db.add(
                BodyProfileRevisionRecord(
                    row_id=uuid.uuid4().hex,
                    profile_id=profile.profile_id,
                    owner_id=owner_id,
                    revision=revision,
                    schema_version=latest.schema_version,
                    notice_version=latest.notice_version,
                    purpose_id=latest.purpose_id,
                    idempotency_key=request.idempotency_key,
                    request_sha256=request_sha256,
                    fields_ciphertext=ciphertext,
                    field_ids_json=canonical_json(
                        sorted(field.field_id for field in latest_fields)
                    ),
                    previous_digest=previous_digest,
                    digest=digest,
                    created_at=now,
                )
            )
            self._db.add(
                PersonalDataFieldTombstoneRecord(
                    tombstone_id=tombstone_id,
                    owner_id=owner_id,
                    domain="body_profile",
                    idempotency_key=request.idempotency_key,
                    request_sha256=request_sha256,
                    field_ids_json=canonical_json(sorted(targets)),
                    redacted_records=redacted_revisions,
                    previous_revision=profile.current_revision,
                    resulting_revision=revision,
                    prior_digest=prior_digest,
                    resulting_digest=digest,
                    created_at=now,
                )
            )
            profile.current_revision = revision
            profile.updated_at = now
            try:
                self._db.commit()
            except IntegrityError as exc:
                self._db.rollback()
                raise ProfileConflictError("profile changed concurrently") from exc
            return ProfileFieldDeletionResult(
                tombstone_id=tombstone_id,
                profile_id=profile.profile_id,
                deleted_field_ids=tuple(sorted(targets)),
                redacted_revisions=redacted_revisions,
                previous_revision=request.expected_revision,
                revision=revision,
                prior_digest=prior_digest,
                digest=digest,
                created_at=now,
            )

    def disclose(self, owner_id: str, purpose_id: str) -> SelectiveProfileResponse:
        """Return only live fields authorised for one exact processing purpose."""
        latest = self.latest(owner_id)
        now = aware_utc(self._now())
        visible: list[ProfileField] = []
        expired: list[str] = []
        for field in latest.fields:
            try:
                executable_field(field.field_id, purpose_id)
            except ValueError:
                continue
            if field.expires_at is not None and field.expires_at <= now:
                expired.append(field.field_id)
            elif field.state is not ProfileValueState.CLEARED:
                visible.append(field)
        return SelectiveProfileResponse(
            profile_id=latest.profile_id,
            revision=latest.revision,
            purpose_id=purpose_id,
            fields=tuple(visible),
            omitted_expired=tuple(sorted(expired)),
        )

    def audit(self, owner_id: str) -> tuple[ProfileAuditEvent, ...]:
        """Return append-only revision evidence without decrypted field values."""
        rows = (
            self._db.query(BodyProfileRevisionRecord)
            .filter(BodyProfileRevisionRecord.owner_id == owner_id)
            .order_by(BodyProfileRevisionRecord.revision)
            .all()
        )
        return tuple(
            ProfileAuditEvent(
                profile_id=row.profile_id,
                revision=row.revision,
                purpose_id=row.purpose_id,
                field_ids=tuple(cast(list[str], json.loads(row.field_ids_json))),
                field_count=len(cast(list[object], json.loads(row.field_ids_json))),
                actor_matches_owner=True,
                created_at=aware_utc(row.created_at),
                digest=row.digest,
            )
            for row in rows
        )

    @staticmethod
    def _merge(
        previous: Iterable[ProfileField], updates: Iterable[ProfileField]
    ) -> tuple[ProfileField, ...]:
        result = {field.field_id: field for field in previous}
        result.update({field.field_id: field for field in updates})
        return tuple(result[key] for key in sorted(result))

    def _validate_corrections(
        self,
        owner_id: str,
        current_revision: int,
        fields: Iterable[ProfileField],
    ) -> None:
        for field in fields:
            correction = field.correction_of_revision
            if correction is None:
                continue
            if correction > current_revision:
                raise ProfilePolicyError("correction references a future profile revision")
            prior = self._revision(owner_id, correction)
            if field.field_id not in {item.field_id for item in prior.fields}:
                raise ProfilePolicyError("correction references a revision without that field")

    def _profile(self, owner_id: str) -> BodyProfileRecord | None:
        return (
            self._db.query(BodyProfileRecord)
            .filter(BodyProfileRecord.owner_id == owner_id)
            .one_or_none()
        )

    def _revision(self, owner_id: str, revision: int) -> ProfileRevision:
        row = (
            self._db.query(BodyProfileRevisionRecord)
            .filter(
                BodyProfileRevisionRecord.owner_id == owner_id,
                BodyProfileRevisionRecord.revision == revision,
            )
            .one_or_none()
        )
        if row is None:
            raise ProfileNotFoundError("profile revision not found")
        fields = unseal_fields(row.fields_ciphertext)
        return ProfileRevision(
            profile_id=row.profile_id,
            revision=row.revision,
            schema_version=row.schema_version,
            notice_version=row.notice_version,
            purpose_id=row.purpose_id,
            fields=fields,
            created_at=aware_utc(row.created_at),
            previous_digest=row.previous_digest,
            digest=row.digest,
        )

    def _replay(
        self, owner_id: str, idempotency_key: str, request_sha256: str
    ) -> ProfileRevision | None:
        row = (
            self._db.query(BodyProfileRevisionRecord)
            .filter(
                BodyProfileRevisionRecord.owner_id == owner_id,
                BodyProfileRevisionRecord.idempotency_key == idempotency_key,
            )
            .one_or_none()
        )
        if row is None:
            return None
        if row.request_sha256 != request_sha256:
            raise ProfileConflictError("idempotency key was reused with different input")
        return self._revision(owner_id, row.revision)

    def _deletion_replay(
        self,
        owner_id: str,
        request: ProfileFieldDeletionRequest,
        request_sha256: str,
    ) -> ProfileFieldDeletionResult | None:
        row = (
            self._db.query(PersonalDataFieldTombstoneRecord)
            .filter(
                PersonalDataFieldTombstoneRecord.owner_id == owner_id,
                PersonalDataFieldTombstoneRecord.domain == "body_profile",
                PersonalDataFieldTombstoneRecord.idempotency_key == request.idempotency_key,
            )
            .one_or_none()
        )
        if row is None:
            return None
        if row.request_sha256 != request_sha256:
            raise ProfileConflictError("idempotency key was reused with different input")
        return ProfileFieldDeletionResult(
            tombstone_id=row.tombstone_id,
            profile_id=self._profile_id(owner_id),
            deleted_field_ids=tuple(cast(list[str], json.loads(row.field_ids_json))),
            redacted_revisions=row.redacted_records,
            previous_revision=row.previous_revision,
            revision=row.resulting_revision,
            prior_digest=row.prior_digest,
            digest=row.resulting_digest,
            created_at=aware_utc(row.created_at),
        )

    @staticmethod
    def _revision_digest(
        *,
        profile_id: str,
        revision: int,
        schema_version: str,
        notice_version: str,
        purpose_id: str,
        ciphertext: str,
        previous_digest: str | None,
        created_at: datetime,
    ) -> str:
        return content_digest(
            canonical_json(
                {
                    "profile_id": profile_id,
                    "revision": revision,
                    "schema_version": schema_version,
                    "notice_version": notice_version,
                    "purpose_id": purpose_id,
                    "ciphertext": ciphertext,
                    "previous_digest": previous_digest,
                    "created_at": created_at.isoformat(),
                }
            )
        )

    @classmethod
    def _lock(cls, owner_id: str) -> threading.RLock:
        return cls._locks[hash(owner_id) % cls._LOCK_COUNT]

    @staticmethod
    def _profile_id(owner_id: str) -> str:
        return "profile-" + content_digest(f"fluctara-profile-v1:{owner_id}")[:32]
