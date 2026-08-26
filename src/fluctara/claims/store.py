# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Claim Lifecycle Store
"""Append-only authenticated persistence for evidence-bound claims."""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from fluctara.claims.contracts import (
    CLAIM_LIFECYCLE_SCHEMA_V1,
    ClaimAction,
    ClaimCorrection,
    ClaimDisposition,
    ClaimLifecycleRevision,
    ClaimPromotion,
    ClaimRevocation,
    ClaimSubmission,
    claim_record_digest,
)
from fluctara.claims.policy import (
    ClaimPolicyViolation,
    corrected_stage,
    validate_build_eligibility,
    validate_initial_claim,
    validate_promotion,
)
from fluctara.config import is_production, privacy_hmac_key
from fluctara.platform.sqlite_paths import ensure_sqlite_parent

_DEV_KEY = b"fluctara-claim-lifecycle-development-only-key-v1"

_CREATE_HEADS = """
CREATE TABLE IF NOT EXISTS claim_lifecycle_heads (
    claim_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    latest_revision INTEGER NOT NULL,
    head_digest TEXT NOT NULL,
    head_record_mac TEXT NOT NULL,
    head_mac TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(owner_id, idempotency_key)
)
"""

_CREATE_REVISIONS = """
CREATE TABLE IF NOT EXISTS claim_lifecycle_revisions (
    claim_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    record_json TEXT NOT NULL,
    record_digest TEXT NOT NULL,
    previous_record_mac TEXT NOT NULL,
    record_mac TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    PRIMARY KEY(claim_id, revision),
    FOREIGN KEY(claim_id) REFERENCES claim_lifecycle_heads(claim_id)
)
"""


class ClaimIdempotencyConflict(ValueError):
    """A create idempotency key was reused with different claim content."""


class ClaimRevisionConflict(ValueError):
    """A lifecycle write did not target the current exact revision."""


class ClaimIntegrityError(RuntimeError):
    """Stored claim history failed authenticated replay."""


def derive_claim_integrity_key(material: str | None = None) -> bytes:
    """Derive a domain-separated claim key from privacy HMAC material."""

    configured = material if material is not None else privacy_hmac_key()
    if configured:
        source = configured.encode("utf-8")
    elif is_production():
        raise RuntimeError(
            "FLUCTARA_PRIVACY_HMAC_KEY must be explicit for claim lifecycle state in production"
        )
    else:
        source = _DEV_KEY
    if is_production() and len(source) < 32:
        raise RuntimeError("FLUCTARA_PRIVACY_HMAC_KEY must contain at least 32 bytes")
    return hmac.new(source, b"fluctara-claim-lifecycle-integrity-v1", hashlib.sha256).digest()


class ClaimLifecycleStore:
    """SQLite authority for immutable claim revisions and current heads."""

    def __init__(
        self,
        path: str | Path,
        *,
        integrity_key: bytes | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.path = str(path)
        self._in_memory = self.path == ":memory:"
        self._key = bytes(integrity_key or derive_claim_integrity_key())
        if len(self._key) < 32:
            raise RuntimeError("claim lifecycle integrity key must be at least 32 bytes")
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.RLock()
        self._shared: sqlite3.Connection | None = None
        ensure_sqlite_parent(self.path)
        if self._in_memory:
            self._shared = sqlite3.connect(":memory:", check_same_thread=False)
            self._configure(self._shared)
        with self._connection() as connection:
            connection.execute(_CREATE_HEADS)
            connection.execute(_CREATE_REVISIONS)
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_claim_owner_updated "
                "ON claim_lifecycle_heads(owner_id, updated_at DESC)"
            )
            connection.commit()

    @staticmethod
    def _configure(connection: sqlite3.Connection) -> None:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute("PRAGMA foreign_keys=ON")

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        if self._shared is not None:
            yield self._shared
            return
        connection = sqlite3.connect(self.path, timeout=5.0)
        self._configure(connection)
        try:
            yield connection
        finally:
            connection.close()

    @staticmethod
    @contextmanager
    def _transaction(connection: sqlite3.Connection) -> Iterator[None]:
        connection.execute("BEGIN IMMEDIATE")
        try:
            yield
        except Exception:
            connection.rollback()
            raise

    def close(self) -> None:
        """Close the shared in-memory connection when present."""

        with self._lock:
            if self._shared is not None:
                self._shared.close()
                self._shared = None

    def submit_claim(self, owner_id: str, submission: ClaimSubmission) -> ClaimLifecycleRevision:
        """Create or idempotently replay an owner claim."""

        validate_initial_claim(submission.origin, submission.intended_use, submission.stage)
        now = self._now()
        if submission.expires_at <= now:
            raise ClaimPolicyViolation("claim expiry must be in the future")
        request_digest = self._request_digest(submission)
        with self._lock, self._connection() as connection, self._transaction(connection):
            replay = connection.execute(
                "SELECT * FROM claim_lifecycle_heads WHERE owner_id=? AND idempotency_key=?",
                (owner_id, submission.idempotency_key),
            ).fetchone()
            if replay is not None:
                connection.rollback()
                if str(replay["request_digest"]) != request_digest:
                    raise ClaimIdempotencyConflict(
                        "claim idempotency key conflicts with canonical submission"
                    )
                return self._load_revision(connection, replay, 1)
            claim_id = f"claim-{uuid.uuid4().hex}"
            body = self._body(
                claim_id=claim_id,
                revision=1,
                owner_id=owner_id,
                statement=submission.statement,
                origin=submission.origin,
                intended_use=submission.intended_use,
                stage=submission.stage,
                disposition=ClaimDisposition.ACTIVE,
                source=submission.source,
                evidence=submission.evidence,
                expires_at=submission.expires_at,
                recorded_at=now,
                action=ClaimAction.SUBMIT,
                reason=None,
                reviewer_id=None,
                reviewer_kind=None,
                previous_record_sha256=None,
            )
            record = self._seal(body, self._initial_mac(claim_id))
            head_mac = self._head_mac(
                claim_id,
                owner_id,
                submission.idempotency_key,
                request_digest,
                record,
                now,
                now,
            )
            connection.execute(
                """
                INSERT INTO claim_lifecycle_heads(
                    claim_id, owner_id, idempotency_key, request_digest,
                    latest_revision, head_digest, head_record_mac, head_mac,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
                """,
                (
                    claim_id,
                    owner_id,
                    submission.idempotency_key,
                    request_digest,
                    record.record_sha256,
                    record.integrity_mac,
                    head_mac,
                    self._time(now),
                    self._time(now),
                ),
            )
            self._insert_revision(connection, record, self._initial_mac(claim_id))
            connection.commit()
            return record

    def promote_claim(
        self,
        reviewer_id: str,
        claim_id: str,
        promotion: ClaimPromotion,
        *,
        evidence_clear: bool,
    ) -> ClaimLifecycleRevision:
        """Append one adjacent accountable-human promotion."""

        with self._lock, self._connection() as connection, self._transaction(connection):
            head, current = self._current_for_update(connection, claim_id)
            if current.revision != promotion.expected_revision:
                raise ClaimRevisionConflict("claim revision is not current")
            if promotion.evidence == current.evidence:
                raise ClaimPolicyViolation("promotion requires a fresh evidence version")
            now = self._now()
            validate_promotion(
                current,
                promotion.target_stage,
                promotion.reviewer_kind,
                evidence_clear=evidence_clear,
                expires_at=promotion.expires_at,
                now=now,
            )
            return self._append(
                connection,
                head,
                current,
                statement=current.statement,
                intended_use=current.intended_use,
                stage=promotion.target_stage,
                disposition=ClaimDisposition.ACTIVE,
                evidence=promotion.evidence,
                expires_at=promotion.expires_at,
                action=ClaimAction.PROMOTE,
                reason=promotion.reason,
                reviewer_id=reviewer_id,
                reviewer_kind=promotion.reviewer_kind,
                recorded_at=now,
            )

    def correct_claim(
        self,
        owner_id: str,
        claim_id: str,
        correction: ClaimCorrection,
    ) -> ClaimLifecycleRevision | None:
        """Append an owner correction and conservatively reset evidence maturity."""

        with self._lock, self._connection() as connection, self._transaction(connection):
            head = self._owned_head(connection, owner_id, claim_id)
            if head is None:
                connection.rollback()
                return None
            current = self._verify_history(connection, head)[-1]
            if current.revision != correction.expected_revision:
                raise ClaimRevisionConflict("claim revision is not current")
            if current.disposition is ClaimDisposition.REVOKED:
                raise ClaimPolicyViolation("revoked claims cannot be corrected")
            if correction.evidence == current.evidence:
                raise ClaimPolicyViolation("correction requires replacement evidence")
            now = self._now()
            if correction.expires_at <= now:
                raise ClaimPolicyViolation("correction expiry must be in the future")
            stage = corrected_stage(current.origin, correction.intended_use)
            return self._append(
                connection,
                head,
                current,
                statement=correction.statement,
                intended_use=correction.intended_use,
                stage=stage,
                disposition=ClaimDisposition.ACTIVE,
                evidence=correction.evidence,
                expires_at=correction.expires_at,
                action=ClaimAction.CORRECT,
                reason=correction.reason,
                reviewer_id=None,
                reviewer_kind=None,
                recorded_at=now,
            )

    def revoke_claim(
        self,
        owner_id: str,
        claim_id: str,
        revocation: ClaimRevocation,
    ) -> ClaimLifecycleRevision | None:
        """Append a terminal owner revocation without deleting history."""

        with self._lock, self._connection() as connection, self._transaction(connection):
            head = self._owned_head(connection, owner_id, claim_id)
            if head is None:
                connection.rollback()
                return None
            current = self._verify_history(connection, head)[-1]
            if current.revision != revocation.expected_revision:
                raise ClaimRevisionConflict("claim revision is not current")
            if current.disposition is ClaimDisposition.REVOKED:
                raise ClaimPolicyViolation("claim is already revoked")
            return self._append(
                connection,
                head,
                current,
                statement=current.statement,
                intended_use=current.intended_use,
                stage=current.stage,
                disposition=ClaimDisposition.REVOKED,
                evidence=current.evidence,
                expires_at=current.expires_at,
                action=ClaimAction.REVOKE,
                reason=revocation.reason,
                reviewer_id=None,
                reviewer_kind=None,
                recorded_at=self._now(),
            )

    def get_claim(self, owner_id: str, claim_id: str) -> ClaimLifecycleRevision | None:
        """Return an owner's authenticated current claim."""

        with self._lock, self._connection() as connection:
            head = self._owned_head(connection, owner_id, claim_id)
            return None if head is None else self._verify_history(connection, head)[-1]

    def get_for_review(self, claim_id: str) -> ClaimLifecycleRevision | None:
        """Return an authenticated current claim to an authorised reviewer."""

        with self._lock, self._connection() as connection:
            head = connection.execute(
                "SELECT * FROM claim_lifecycle_heads WHERE claim_id=?",
                (claim_id,),
            ).fetchone()
            return None if head is None else self._verify_history(connection, head)[-1]

    def list_claims(self, owner_id: str, *, limit: int = 100) -> tuple[ClaimLifecycleRevision, ...]:
        """List authenticated latest claims for one owner."""

        with self._lock, self._connection() as connection:
            heads = connection.execute(
                "SELECT * FROM claim_lifecycle_heads WHERE owner_id=? "
                "ORDER BY updated_at DESC, claim_id ASC LIMIT ?",
                (owner_id, limit),
            ).fetchall()
            return tuple(self._verify_history(connection, head)[-1] for head in heads)

    def list_for_review(self, *, limit: int = 100) -> tuple[ClaimLifecycleRevision, ...]:
        """List authenticated latest claims for an authorised reviewer."""

        with self._lock, self._connection() as connection:
            heads = connection.execute(
                "SELECT * FROM claim_lifecycle_heads "
                "ORDER BY updated_at DESC, claim_id ASC LIMIT ?",
                (limit,),
            ).fetchall()
            return tuple(self._verify_history(connection, head)[-1] for head in heads)

    def list_history(
        self,
        owner_id: str,
        claim_id: str,
    ) -> tuple[ClaimLifecycleRevision, ...] | None:
        """Return every authenticated revision for one owner claim."""

        with self._lock, self._connection() as connection:
            head = self._owned_head(connection, owner_id, claim_id)
            return None if head is None else self._verify_history(connection, head)

    def authorise_build(
        self,
        claim_id: str,
        revision: int,
        record_sha256: str,
        integrity_mac: str,
        *,
        now: datetime | None = None,
    ) -> ClaimLifecycleRevision:
        """Verify an exact current lifecycle receipt and product-build eligibility."""

        current = self.get_for_review(claim_id)
        if current is None:
            raise ClaimPolicyViolation("claim lifecycle record is unavailable")
        if (
            current.revision != revision
            or current.record_sha256 != record_sha256
            or not hmac.compare_digest(current.integrity_mac, integrity_mac)
        ):
            raise ClaimPolicyViolation("claim lifecycle receipt is stale or invalid")
        validate_build_eligibility(current, now=now or self._now())
        return current

    def _append(
        self,
        connection: sqlite3.Connection,
        head: sqlite3.Row,
        current: ClaimLifecycleRevision,
        **changes: Any,
    ) -> ClaimLifecycleRevision:
        revision = current.revision + 1
        body = self._body(
            claim_id=current.claim_id,
            revision=revision,
            owner_id=current.owner_id,
            origin=current.origin,
            source=current.source,
            previous_record_sha256=current.record_sha256,
            **changes,
        )
        record = self._seal(body, current.integrity_mac)
        created_at = datetime.fromisoformat(str(head["created_at"]))
        head_mac = self._head_mac(
            current.claim_id,
            current.owner_id,
            str(head["idempotency_key"]),
            str(head["request_digest"]),
            record,
            created_at,
            changes["recorded_at"],
        )
        self._insert_revision(connection, record, current.integrity_mac)
        connection.execute(
            """
            UPDATE claim_lifecycle_heads
            SET latest_revision=?, head_digest=?, head_record_mac=?, head_mac=?, updated_at=?
            WHERE claim_id=?
            """,
            (
                revision,
                record.record_sha256,
                record.integrity_mac,
                head_mac,
                self._time(changes["recorded_at"]),
                current.claim_id,
            ),
        )
        connection.commit()
        return record

    def _current_for_update(
        self,
        connection: sqlite3.Connection,
        claim_id: str,
    ) -> tuple[sqlite3.Row, ClaimLifecycleRevision]:
        head = connection.execute(
            "SELECT * FROM claim_lifecycle_heads WHERE claim_id=?",
            (claim_id,),
        ).fetchone()
        if head is None:
            raise ClaimRevisionConflict("claim is unavailable")
        return head, self._verify_history(connection, head)[-1]

    @staticmethod
    def _owned_head(
        connection: sqlite3.Connection,
        owner_id: str,
        claim_id: str,
    ) -> sqlite3.Row | None:
        return cast(
            sqlite3.Row | None,
            connection.execute(
                "SELECT * FROM claim_lifecycle_heads WHERE owner_id=? AND claim_id=?",
                (owner_id, claim_id),
            ).fetchone(),
        )

    def _verify_history(
        self,
        connection: sqlite3.Connection,
        head: sqlite3.Row,
    ) -> tuple[ClaimLifecycleRevision, ...]:
        claim_id = str(head["claim_id"])
        rows = connection.execute(
            "SELECT * FROM claim_lifecycle_revisions WHERE claim_id=? ORDER BY revision",
            (claim_id,),
        ).fetchall()
        previous_mac = self._initial_mac(claim_id)
        previous_digest: str | None = None
        records: list[ClaimLifecycleRevision] = []
        for expected_revision, row in enumerate(rows, start=1):
            record = ClaimLifecycleRevision.model_validate_json(str(row["record_json"]))
            body = record.model_dump(mode="python", by_alias=True)
            body.pop("record_sha256")
            body.pop("integrity_mac")
            digest = claim_record_digest(body)
            expected_mac = self._record_mac(previous_mac, digest)
            if (
                record.claim_id != claim_id
                or record.revision != expected_revision
                or record.previous_record_sha256 != previous_digest
                or record.record_sha256 != digest
                or str(row["record_digest"]) != digest
                or str(row["previous_record_mac"]) != previous_mac
                or str(row["record_mac"]) != expected_mac
                or not hmac.compare_digest(record.integrity_mac, expected_mac)
            ):
                raise ClaimIntegrityError("claim revision chain failed authenticated replay")
            records.append(record)
            previous_digest = digest
            previous_mac = expected_mac
        if not records:
            raise ClaimIntegrityError("claim head has no revisions")
        latest = records[-1]
        created_at = datetime.fromisoformat(str(head["created_at"]))
        updated_at = datetime.fromisoformat(str(head["updated_at"]))
        expected_head_mac = self._head_mac(
            claim_id,
            str(head["owner_id"]),
            str(head["idempotency_key"]),
            str(head["request_digest"]),
            latest,
            created_at,
            updated_at,
        )
        if (
            int(head["latest_revision"]) != latest.revision
            or str(head["head_digest"]) != latest.record_sha256
            or str(head["head_record_mac"]) != latest.integrity_mac
            or not hmac.compare_digest(str(head["head_mac"]), expected_head_mac)
        ):
            raise ClaimIntegrityError("claim head failed authenticated replay")
        return tuple(records)

    def _load_revision(
        self,
        connection: sqlite3.Connection,
        head: sqlite3.Row,
        revision: int,
    ) -> ClaimLifecycleRevision:
        records = self._verify_history(connection, head)
        return records[revision - 1]

    def _seal(self, body: dict[str, Any], previous_mac: str) -> ClaimLifecycleRevision:
        digest = claim_record_digest(body)
        record_mac = self._record_mac(previous_mac, digest)
        return ClaimLifecycleRevision.model_validate(
            {**body, "record_sha256": digest, "integrity_mac": record_mac}
        )

    @staticmethod
    def _body(**values: Any) -> dict[str, Any]:
        return {"schema": CLAIM_LIFECYCLE_SCHEMA_V1, **values}

    def _record_mac(self, previous_mac: str, digest: str) -> str:
        return hmac.new(
            self._key,
            f"claim-record-v1\0{previous_mac}\0{digest}".encode(),
            hashlib.sha256,
        ).hexdigest()

    def _initial_mac(self, claim_id: str) -> str:
        return hmac.new(
            self._key,
            f"claim-root-v1\0{claim_id}".encode(),
            hashlib.sha256,
        ).hexdigest()

    def _head_mac(
        self,
        claim_id: str,
        owner_id: str,
        idempotency_key: str,
        request_digest: str,
        record: ClaimLifecycleRevision,
        created_at: datetime,
        updated_at: datetime,
    ) -> str:
        payload = {
            "claim_id": claim_id,
            "owner_id": owner_id,
            "idempotency_key": idempotency_key,
            "request_digest": request_digest,
            "latest_revision": record.revision,
            "head_digest": record.record_sha256,
            "head_record_mac": record.integrity_mac,
            "created_at": self._time(created_at),
            "updated_at": self._time(updated_at),
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return hmac.new(self._key, b"claim-head-v1\0" + encoded, hashlib.sha256).hexdigest()

    @staticmethod
    def _insert_revision(
        connection: sqlite3.Connection,
        record: ClaimLifecycleRevision,
        previous_mac: str,
    ) -> None:
        connection.execute(
            """
            INSERT INTO claim_lifecycle_revisions(
                claim_id, revision, record_json, record_digest,
                previous_record_mac, record_mac, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.claim_id,
                record.revision,
                record.model_dump_json(by_alias=True),
                record.record_sha256,
                previous_mac,
                record.integrity_mac,
                ClaimLifecycleStore._time(record.recorded_at),
            ),
        )

    @staticmethod
    def _request_digest(submission: ClaimSubmission) -> str:
        payload = json.dumps(
            submission.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        return hashlib.sha256(payload).hexdigest()

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise RuntimeError("claim lifecycle clock must return an aware timestamp")
        return value.astimezone(UTC)

    @staticmethod
    def _time(value: datetime) -> str:
        return value.astimezone(UTC).isoformat()


__all__ = [
    "ClaimIdempotencyConflict",
    "ClaimIntegrityError",
    "ClaimLifecycleStore",
    "ClaimRevisionConflict",
    "derive_claim_integrity_key",
]
