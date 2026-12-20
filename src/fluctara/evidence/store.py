# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measurement Frame Evidence Store
"""Owner-scoped frame persistence for SQLite, PostgreSQL and TimescaleDB."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.contracts.frames import FrameEnvelope, PrivacyClass, parse_frame
from fluctara.db import field_seal
from fluctara.db.models import EvidenceFrameKeyRecord, EvidenceFrameRecord

_IDENTIFIER = re.compile(r"^[^\x00-\x1f\x7f-\x9f]{1,128}$")
_EXPORT_SCHEMA = "fluctara.evidence-frame-export.v1"
_MAX_QUERY = 1_000
_MAX_RETENTION_BATCH = 10_000


class EvidenceStoreError(RuntimeError):
    """Base class for frame evidence-store failures."""


class EvidenceFrameConflict(EvidenceStoreError):
    """An owner/frame identity was reused with different canonical content."""


class EvidenceIntegrityError(EvidenceStoreError):
    """Stored frame metadata or ciphertext disagrees with its digest."""


@dataclass(frozen=True)
class StoredEvidenceFrame:
    """One validated frame plus its owner and operational receipt metadata.

    Attributes
    ----------
    owner_id : str
        Account or service authority that owns the frame.
    tenant_id : str | None
        Optional tenant boundary within the owner authority.
    received_at : datetime
        UTC database-ingest time. It does not replace the frame's scientific
        clock-domain time.
    frame : FrameEnvelope
        Validated canonical measurement frame.
    payload_sha256 : str
        SHA-256 of canonical plaintext JSON.
    migration_id : str | None
        Cutover receipt that imported the row, when applicable.
    """

    owner_id: str
    tenant_id: str | None
    received_at: datetime
    frame: FrameEnvelope
    payload_sha256: str
    migration_id: str | None


@dataclass(frozen=True)
class EvidenceExport:
    """Bounded owner export with a digest over its canonical frame list."""

    owner_id: str
    tenant_id: str | None
    frames: tuple[StoredEvidenceFrame, ...]
    sha256: str
    truncated: bool

    def to_json(self) -> dict[str, Any]:
        """Return the portable JSON projection without ciphertext or keys."""
        return {
            "schema": _EXPORT_SCHEMA,
            "owner_id": self.owner_id,
            "tenant_id": self.tenant_id,
            "sha256": self.sha256,
            "truncated": self.truncated,
            "frames": [
                {
                    "received_at": item.received_at.isoformat(),
                    "payload_sha256": item.payload_sha256,
                    "frame": item.frame.model_dump(mode="json", by_alias=True),
                }
                for item in self.frames
            ],
        }


class EvidenceFrameStore:
    """Persist canonical frames through an explicit SQLAlchemy session.

    The caller supplies a request- or job-scoped session. Every read, deletion,
    retention operation and export requires an owner. An optional tenant is
    normalised to a non-null storage scope so SQLite and PostgreSQL enforce the
    same uniqueness semantics.
    """

    def __init__(self, session: Session) -> None:
        """Use the supplied session for canonical frame persistence."""
        self._session = session

    def ingest(
        self,
        owner_id: str,
        frame: FrameEnvelope,
        *,
        tenant_id: str | None = None,
        received_at: datetime | None = None,
        migration_id: str | None = None,
    ) -> StoredEvidenceFrame:
        """Persist one frame idempotently within its owner/tenant boundary.

        Repeating the same canonical frame returns the original row. Reusing
        its identity with different content raises :class:`EvidenceFrameConflict`.
        Sensitive payloads fail closed in production without the configured
        field-sealing key and are AES-GCM sealed when that key is present.
        """
        owner = _validate_identifier(owner_id, "owner_id")
        tenant_scope = _tenant_scope(tenant_id)
        received = _as_utc(received_at or datetime.now(UTC))
        canonical = _canonical_frame(frame)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        existing = self._key(owner, tenant_scope, frame.frame_id)
        if existing is not None:
            return self._resolve_existing(existing, digest)

        key = EvidenceFrameKeyRecord(
            key_id=uuid.uuid4().hex,
            owner_id=owner,
            tenant_scope=tenant_scope,
            frame_id=frame.frame_id,
            received_at=received,
            payload_sha256=digest,
        )
        row = EvidenceFrameRecord(
            row_id=uuid.uuid4().hex,
            received_at=received,
            owner_id=owner,
            tenant_scope=tenant_scope,
            frame_id=frame.frame_id,
            stream_id=frame.stream_id,
            frame_type=frame.frame_type,
            source_id=frame.source.source_id,
            privacy_class=frame.privacy_class.value,
            time_role=frame.time.role.value,
            time_origin=frame.time.origin.value,
            time_domain_id=frame.time.domain_id,
            time_epoch_id=frame.time.epoch_id,
            time_ticks=str(frame.time.ticks),
            payload_sha256=digest,
            payload_json=_seal_payload(frame.privacy_class, canonical),
            migration_id=migration_id,
        )
        self._session.add_all((key, row))
        try:
            self._session.commit()
        except IntegrityError:
            self._session.rollback()
            raced = self._key(owner, tenant_scope, frame.frame_id)
            if raced is None:
                raise
            return self._resolve_existing(raced, digest)
        return self._from_row(row)

    def get(
        self,
        owner_id: str,
        frame_id: str,
        *,
        tenant_id: str | None = None,
    ) -> StoredEvidenceFrame | None:
        """Return one owned frame; foreign and absent identities both yield ``None``."""
        owner = _validate_identifier(owner_id, "owner_id")
        frame_identity = _validate_identifier(frame_id, "frame_id")
        tenant_scope = _tenant_scope(tenant_id)
        key = self._key(owner, tenant_scope, frame_identity)
        if key is None:
            return None
        row = self._row(owner, tenant_scope, frame_identity, key.received_at)
        if row is None:
            raise EvidenceIntegrityError("frame idempotency key has no matching payload row")
        return self._from_row(row)

    def list_frames(
        self,
        owner_id: str,
        *,
        tenant_id: str | None = None,
        stream_id: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 100,
    ) -> list[StoredEvidenceFrame]:
        """List owned frames by operational receipt time, newest first.

        Scientific ordering remains inside each frame's clock-domain metadata;
        this query never compares ticks from unrelated clocks or epochs.
        """
        if not 1 <= limit <= _MAX_QUERY:
            raise ValueError(f"evidence frame limit must be between 1 and {_MAX_QUERY}")
        owner = _validate_identifier(owner_id, "owner_id")
        tenant_scope = _tenant_scope(tenant_id)
        statement = select(EvidenceFrameRecord).where(
            EvidenceFrameRecord.owner_id == owner,
            EvidenceFrameRecord.tenant_scope == tenant_scope,
        )
        if stream_id is not None:
            statement = statement.where(
                EvidenceFrameRecord.stream_id == _validate_identifier(stream_id, "stream_id")
            )
        if start is not None:
            statement = statement.where(EvidenceFrameRecord.received_at >= _as_utc(start))
        if end is not None:
            statement = statement.where(EvidenceFrameRecord.received_at < _as_utc(end))
        rows = self._session.scalars(
            statement.order_by(EvidenceFrameRecord.received_at.desc()).limit(limit)
        ).all()
        return [self._from_row(row) for row in rows]

    def count(self, owner_id: str, *, tenant_id: str | None = None) -> int:
        """Count frames inside one exact owner/tenant boundary."""
        owner = _validate_identifier(owner_id, "owner_id")
        tenant_scope = _tenant_scope(tenant_id)
        value = self._session.scalar(
            select(func.count())
            .select_from(EvidenceFrameRecord)
            .where(
                EvidenceFrameRecord.owner_id == owner,
                EvidenceFrameRecord.tenant_scope == tenant_scope,
            )
        )
        return int(value or 0)

    def delete(
        self,
        owner_id: str,
        frame_id: str,
        *,
        tenant_id: str | None = None,
    ) -> bool:
        """Delete one payload and its idempotency key within the owner boundary."""
        owner = _validate_identifier(owner_id, "owner_id")
        frame_identity = _validate_identifier(frame_id, "frame_id")
        tenant_scope = _tenant_scope(tenant_id)
        key = self._key(owner, tenant_scope, frame_identity)
        if key is None:
            return False
        self._session.execute(
            delete(EvidenceFrameRecord).where(
                EvidenceFrameRecord.owner_id == owner,
                EvidenceFrameRecord.tenant_scope == tenant_scope,
                EvidenceFrameRecord.frame_id == frame_identity,
                EvidenceFrameRecord.received_at == key.received_at,
            )
        )
        self._session.delete(key)
        self._commit()
        return True

    def purge_before(
        self,
        owner_id: str,
        cutoff: datetime,
        *,
        tenant_id: str | None = None,
        limit: int = 1_000,
    ) -> int:
        """Delete one bounded retention batch older than ``cutoff``.

        Operators repeat until zero is returned. Batching bounds locks and WAL;
        both payloads and idempotency keys are removed so deletion leaves no
        frame-identity digest ledger behind.
        """
        if not 1 <= limit <= _MAX_RETENTION_BATCH:
            raise ValueError(f"retention batch limit must be between 1 and {_MAX_RETENTION_BATCH}")
        owner = _validate_identifier(owner_id, "owner_id")
        tenant_scope = _tenant_scope(tenant_id)
        keys = self._session.scalars(
            select(EvidenceFrameKeyRecord)
            .where(
                EvidenceFrameKeyRecord.owner_id == owner,
                EvidenceFrameKeyRecord.tenant_scope == tenant_scope,
                EvidenceFrameKeyRecord.received_at < _as_utc(cutoff),
            )
            .order_by(EvidenceFrameKeyRecord.received_at)
            .limit(limit)
        ).all()
        if not keys:
            return 0
        frame_ids = [key.frame_id for key in keys]
        self._session.execute(
            delete(EvidenceFrameRecord).where(
                EvidenceFrameRecord.owner_id == owner,
                EvidenceFrameRecord.tenant_scope == tenant_scope,
                EvidenceFrameRecord.frame_id.in_(frame_ids),
            )
        )
        for key in keys:
            self._session.delete(key)
        self._commit()
        return len(keys)

    def export(
        self,
        owner_id: str,
        *,
        tenant_id: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = _MAX_QUERY,
    ) -> EvidenceExport:
        """Build a portable bounded owner export with a canonical SHA-256."""
        if not 1 <= limit <= _MAX_QUERY:
            raise ValueError(f"evidence export limit must be between 1 and {_MAX_QUERY}")
        rows = self.list_frames(
            owner_id,
            tenant_id=tenant_id,
            start=start,
            end=end,
            limit=limit,
        )
        owner = _validate_identifier(owner_id, "owner_id")
        tenant_scope = _tenant_scope(tenant_id)
        count_statement = (
            select(func.count())
            .select_from(EvidenceFrameRecord)
            .where(
                EvidenceFrameRecord.owner_id == owner,
                EvidenceFrameRecord.tenant_scope == tenant_scope,
            )
        )
        if start is not None:
            count_statement = count_statement.where(
                EvidenceFrameRecord.received_at >= _as_utc(start)
            )
        if end is not None:
            count_statement = count_statement.where(EvidenceFrameRecord.received_at < _as_utc(end))
        total = int(self._session.scalar(count_statement) or 0)
        canonical = [
            {
                "received_at": item.received_at.isoformat(),
                "payload_sha256": item.payload_sha256,
                "frame": item.frame.model_dump(mode="json", by_alias=True),
            }
            for item in reversed(rows)
        ]
        digest = hashlib.sha256(
            json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        return EvidenceExport(
            owner_id=owner_id,
            tenant_id=tenant_id,
            frames=tuple(reversed(rows)),
            sha256=digest,
            truncated=total > len(rows),
        )

    def _key(
        self,
        owner_id: str,
        tenant_scope: str,
        frame_id: str,
    ) -> EvidenceFrameKeyRecord | None:
        return self._session.scalar(
            select(EvidenceFrameKeyRecord).where(
                EvidenceFrameKeyRecord.owner_id == owner_id,
                EvidenceFrameKeyRecord.tenant_scope == tenant_scope,
                EvidenceFrameKeyRecord.frame_id == frame_id,
            )
        )

    def _row(
        self,
        owner_id: str,
        tenant_scope: str,
        frame_id: str,
        received_at: datetime,
    ) -> EvidenceFrameRecord | None:
        return self._session.scalar(
            select(EvidenceFrameRecord).where(
                EvidenceFrameRecord.owner_id == owner_id,
                EvidenceFrameRecord.tenant_scope == tenant_scope,
                EvidenceFrameRecord.frame_id == frame_id,
                EvidenceFrameRecord.received_at == received_at,
            )
        )

    def _resolve_existing(
        self,
        key: EvidenceFrameKeyRecord,
        payload_sha256: str,
    ) -> StoredEvidenceFrame:
        if key.payload_sha256 != payload_sha256:
            raise EvidenceFrameConflict(
                "frame identity is already bound to different canonical content"
            )
        row = self._row(key.owner_id, key.tenant_scope, key.frame_id, key.received_at)
        if row is None:
            raise EvidenceIntegrityError("frame idempotency key has no matching payload row")
        return self._from_row(row)

    def _from_row(self, row: EvidenceFrameRecord) -> StoredEvidenceFrame:
        plaintext = field_seal.unseal(row.payload_json)
        digest = hashlib.sha256(plaintext.encode("utf-8")).hexdigest()
        if digest != row.payload_sha256:
            raise EvidenceIntegrityError("frame payload digest mismatch")
        frame = parse_frame(plaintext)
        if (
            frame.frame_id != row.frame_id
            or frame.stream_id != row.stream_id
            or frame.frame_type != row.frame_type
            or frame.source.source_id != row.source_id
            or frame.privacy_class.value != row.privacy_class
            or frame.time.role.value != row.time_role
            or frame.time.origin.value != row.time_origin
            or frame.time.domain_id != row.time_domain_id
            or frame.time.epoch_id != row.time_epoch_id
            or str(frame.time.ticks) != row.time_ticks
        ):
            raise EvidenceIntegrityError("frame indexed provenance disagrees with payload")
        return StoredEvidenceFrame(
            owner_id=row.owner_id,
            tenant_id=row.tenant_scope or None,
            received_at=_as_utc(row.received_at),
            frame=frame,
            payload_sha256=digest,
            migration_id=row.migration_id,
        )

    def _commit(self) -> None:
        try:
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise


def _canonical_frame(frame: FrameEnvelope) -> str:
    return json.dumps(
        frame.model_dump(mode="json", by_alias=True),
        sort_keys=True,
        separators=(",", ":"),
    )


def _seal_payload(privacy_class: PrivacyClass, canonical: str) -> str:
    if privacy_class is PrivacyClass.PUBLIC:
        return canonical
    field_seal.ensure_writable()
    return field_seal.seal(canonical) if field_seal.phi_seal_enabled() else canonical


def _validate_identifier(value: str, field: str) -> str:
    if _IDENTIFIER.fullmatch(value) is None:
        raise ValueError(f"{field} must contain 1-128 printable characters")
    return value


def _tenant_scope(tenant_id: str | None) -> str:
    return "" if tenant_id is None else _validate_identifier(tenant_id, "tenant_id")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


__all__ = [
    "EvidenceExport",
    "EvidenceFrameConflict",
    "EvidenceFrameStore",
    "EvidenceIntegrityError",
    "EvidenceStoreError",
    "StoredEvidenceFrame",
]
