# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Claim Lifecycle Store
"""Append-only authenticated persistence for evidence-bound claims."""

from __future__ import annotations

import hmac
import uuid
from datetime import datetime

from fluctara.claims.contracts import (
    ClaimAction,
    ClaimCorrection,
    ClaimDisposition,
    ClaimLifecycleRevision,
    ClaimPromotion,
    ClaimRevocation,
    ClaimSubmission,
)
from fluctara.claims.persistence import (
    ClaimIdempotencyConflict,
    ClaimIntegrityError,
    ClaimLifecyclePersistence,
    ClaimRevisionConflict,
    derive_claim_integrity_key,
)
from fluctara.claims.policy import (
    ClaimPolicyViolation,
    corrected_stage,
    validate_build_eligibility,
    validate_initial_claim,
    validate_promotion,
)


class ClaimLifecycleStore(ClaimLifecyclePersistence):
    """SQLite authority for immutable claim revisions and current heads."""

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

    def list_claims(
        self, owner_id: str, *, limit: int | None = 100
    ) -> tuple[ClaimLifecycleRevision, ...]:
        """List authenticated latest claims for one owner (unbounded when ``limit is None``)."""

        with self._lock, self._connection() as connection:
            if limit is None:
                heads = connection.execute(
                    "SELECT * FROM claim_lifecycle_heads WHERE owner_id=? "
                    "ORDER BY updated_at DESC, claim_id ASC",
                    (owner_id,),
                ).fetchall()
            else:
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

    def export_owner(self, owner_id: str) -> tuple[tuple[ClaimLifecycleRevision, ...], ...]:
        """Every claim of ``owner_id``, oldest first, each as its whole authenticated history.

        Access and portability requests use this (since 2026-11-24); the routes list
        current claims and one claim's history at a time.
        """

        with self._lock, self._connection() as connection:
            heads = connection.execute(
                "SELECT * FROM claim_lifecycle_heads WHERE owner_id=? "
                "ORDER BY created_at, claim_id",
                (owner_id,),
            ).fetchall()
            return tuple(self._verify_history(connection, head) for head in heads)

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


__all__ = [
    "ClaimIdempotencyConflict",
    "ClaimIntegrityError",
    "ClaimLifecycleStore",
    "ClaimRevisionConflict",
    "derive_claim_integrity_key",
]
