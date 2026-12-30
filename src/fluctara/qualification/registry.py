# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Qualification Registry
"""Immutable owner-scoped qualification history and transition enforcement."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from fluctara.contracts.qualification import (
    EvidenceResult,
    QualificationAuditEvent,
    QualificationClaim,
    QualificationClaimCreate,
    QualificationEvidence,
    QualificationEvidenceAppend,
    QualificationStatus,
    QualificationTarget,
    QualificationTransitionRequest,
    qualification_claim_digest,
    qualification_target_digest,
)
from fluctara.db.models import QualificationClaimRecord
from fluctara.qualification.persistence import (
    approved_evidence_ids,
    decode_claim,
    persist_claim,
    read_audit_events,
    valid_audit_chain,
)
from fluctara.qualification.policy import (
    ACTIVE_STATUSES,
    REVIEW_OR_ACTIVE_STATUSES,
    TRANSITIONS,
    QualificationConflictError,
    QualificationNotFoundError,
    QualificationTransitionError,
    expect_version,
    has_current_positive,
    unresolved_harm,
    validate_resolutions,
)

__all__ = [
    "QualificationConflictError",
    "QualificationNotFoundError",
    "QualificationRegistry",
    "QualificationTransitionError",
]


class QualificationRegistry:
    """Relational qualification registry with append-only claim and audit history."""

    _LOCK_COUNT = 64
    _locks = tuple(threading.RLock() for _ in range(_LOCK_COUNT))

    def __init__(
        self,
        db: Session,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """Bind the qualification ledger to the supplied session and clock."""
        self._db = db
        self._now = now or (lambda: datetime.now(UTC))

    def _lock(self, owner_id: str, qualification_id: str) -> threading.RLock:
        key = f"{owner_id}:{qualification_id}"
        return self._locks[hash(key) % self._LOCK_COUNT]

    def create_claim(
        self,
        owner_id: str,
        operator_id: str,
        request: QualificationClaimCreate,
    ) -> QualificationClaim:
        """Create version one as draft; callers cannot self-assert qualification."""
        now = self._now()
        if request.expires_at is not None and request.expires_at <= now:
            raise QualificationTransitionError("claim expiry must be in the future")
        validate_resolutions(request.evidence)
        qualification_id = request.qualification_id or f"qualification-{uuid.uuid4().hex}"
        with self._lock(owner_id, qualification_id):
            existing = self._latest_row(owner_id, qualification_id)
            if existing is not None:
                raise QualificationConflictError("qualification id already exists")
            claim = self._build_claim(
                qualification_id=qualification_id,
                version=1,
                target=request.target,
                status=QualificationStatus.DRAFT,
                evidence=request.evidence,
                limitations=request.limitations,
                expires_at=request.expires_at,
                created_at=now,
                operator_id=operator_id,
                previous_claim_sha256=None,
            )
            self._persist(
                owner_id=owner_id,
                claim=claim,
                action="claim_created",
                from_status=None,
                reason_code="initial_draft",
                evidence_ids=tuple(item.evidence_id for item in request.evidence),
            )
            return claim

    def get_claim(self, owner_id: str, qualification_id: str) -> QualificationClaim:
        """Apply claim and evidence deadlines before returning the current owner-scoped version."""
        with self._lock(owner_id, qualification_id):
            claim = self._latest(owner_id, qualification_id)
            return self._apply_deadlines(owner_id, claim, now=self._now())

    def list_claims(
        self,
        owner_id: str,
        *,
        status: QualificationStatus | None = None,
        device_id: str | None = None,
        protocol_id: str | None = None,
        measure_id: str | None = None,
        actuator_id: str | None = None,
        site_id: str | None = None,
    ) -> tuple[QualificationClaim, ...]:
        """Query latest claims without exposing another owner's identifiers."""
        latest_versions = (
            self._db.query(
                QualificationClaimRecord.qualification_id.label("qualification_id"),
                func.max(QualificationClaimRecord.version).label("version"),
            )
            .filter(QualificationClaimRecord.owner_id == owner_id)
            .group_by(QualificationClaimRecord.qualification_id)
            .subquery()
        )
        rows = (
            self._db.query(QualificationClaimRecord)
            .join(
                latest_versions,
                (QualificationClaimRecord.qualification_id == latest_versions.c.qualification_id)
                & (QualificationClaimRecord.version == latest_versions.c.version),
            )
            .filter(QualificationClaimRecord.owner_id == owner_id)
            .order_by(QualificationClaimRecord.qualification_id)
            .all()
        )
        claims: list[QualificationClaim] = []
        for row in rows:
            with self._lock(owner_id, row.qualification_id):
                current = self._latest(owner_id, row.qualification_id)
                claims.append(self._apply_deadlines(owner_id, current, now=self._now()))
        return tuple(
            claim
            for claim in claims
            if (status is None or claim.status is status)
            and (device_id is None or claim.target.device_id == device_id)
            and (protocol_id is None or claim.target.protocol_id == protocol_id)
            and (measure_id is None or measure_id in claim.target.measure_ids)
            and (actuator_id is None or actuator_id in claim.target.actuator_ids)
            and (site_id is None or site_id in claim.target.site_ids)
        )

    def list_versions(
        self,
        owner_id: str,
        qualification_id: str,
    ) -> tuple[QualificationClaim, ...]:
        """Return immutable versions in ascending order."""
        if self._latest_row(owner_id, qualification_id) is None:
            raise QualificationNotFoundError("qualification not found")
        rows = (
            self._db.query(QualificationClaimRecord)
            .filter(
                QualificationClaimRecord.owner_id == owner_id,
                QualificationClaimRecord.qualification_id == qualification_id,
            )
            .order_by(QualificationClaimRecord.version)
            .all()
        )
        return tuple(self._decode(row) for row in rows)

    def list_audit(
        self,
        owner_id: str,
        qualification_id: str,
    ) -> tuple[QualificationAuditEvent, ...]:
        """Return the append-only operator trail after owner verification."""
        if self._latest_row(owner_id, qualification_id) is None:
            raise QualificationNotFoundError("qualification not found")
        return read_audit_events(self._db, owner_id, qualification_id)

    def append_evidence(
        self,
        owner_id: str,
        operator_id: str,
        qualification_id: str,
        request: QualificationEvidenceAppend,
    ) -> QualificationClaim:
        """Retain evidence in a new version and quarantine active harmful results."""
        with self._lock(owner_id, qualification_id):
            latest = self._latest(owner_id, qualification_id)
            now = self._now()
            current = self._apply_deadlines(owner_id, latest, now=now)
            expect_version(current, request.expected_version)
            if current.status is QualificationStatus.REVOKED:
                raise QualificationTransitionError("revoked qualification is terminal")
            existing_ids = {item.evidence_id for item in current.evidence}
            appended_ids = {item.evidence_id for item in request.evidence}
            overlap = existing_ids & appended_ids
            if overlap:
                raise QualificationConflictError(
                    f"evidence id already retained: {sorted(overlap)[0]}"
                )
            all_evidence = current.evidence + request.evidence
            validate_resolutions(all_evidence)
            limitations = (
                current.limitations
                if request.limitations is None
                else tuple(sorted(set(value.strip() for value in request.limitations)))
            )
            expires_at = request.expires_at or current.expires_at
            if expires_at is not None and expires_at <= now:
                raise QualificationTransitionError("updated expiry must be in the future")
            target_status = current.status
            action = "evidence_appended"
            reason_code = "evidence_retained"
            if current.status in ACTIVE_STATUSES and unresolved_harm(all_evidence, now=now):
                target_status = QualificationStatus.SUSPENDED
                action = "evidence_quarantine"
                reason_code = "adverse_or_negative_evidence"
            claim = self._next_claim(
                current=current,
                now=now,
                operator_id=operator_id,
                status=target_status,
                evidence=all_evidence,
                limitations=limitations,
                expires_at=expires_at,
            )
            self._persist(
                owner_id=owner_id,
                claim=claim,
                action=action,
                from_status=current.status,
                reason_code=reason_code,
                evidence_ids=tuple(item.evidence_id for item in request.evidence),
            )
            return claim

    def transition(
        self,
        owner_id: str,
        operator_id: str,
        qualification_id: str,
        request: QualificationTransitionRequest,
    ) -> QualificationClaim:
        """Apply one evidence-bound, fail-closed status transition."""
        with self._lock(owner_id, qualification_id):
            latest = self._latest(owner_id, qualification_id)
            now = self._now()
            current = self._apply_deadlines(owner_id, latest, now=now)
            expect_version(current, request.expected_version)
            target = request.target_status
            if target not in TRANSITIONS[current.status]:
                raise QualificationTransitionError(
                    f"transition {current.status.value}->{target.value} is not allowed"
                )
            evidence_by_id = {item.evidence_id: item for item in current.evidence}
            missing = set(request.evidence_ids) - evidence_by_id.keys()
            if missing:
                raise QualificationTransitionError(
                    f"transition references unknown evidence: {sorted(missing)[0]}"
                )
            selected = tuple(evidence_by_id[item_id] for item_id in request.evidence_ids)
            if target in REVIEW_OR_ACTIVE_STATUSES and not selected:
                raise QualificationTransitionError("review or active status requires evidence")
            if target in ACTIVE_STATUSES:
                if not has_current_positive(selected, now=now):
                    raise QualificationTransitionError(
                        "active qualification requires current positive evidence"
                    )
                if unresolved_harm(current.evidence, now=now):
                    raise QualificationTransitionError(
                        "unresolved negative or adverse evidence blocks qualification"
                    )
            if target is QualificationStatus.QUALIFIED and current.limitations:
                raise QualificationTransitionError(
                    "qualified status cannot carry unresolved limitations"
                )
            if target is QualificationStatus.LIMITED and not current.limitations:
                raise QualificationTransitionError("limited status requires explicit limitations")
            if target is QualificationStatus.EXPIRED and (
                current.expires_at is None or current.expires_at > now
            ):
                raise QualificationTransitionError("expiry transition requires reached expires_at")
            claim = self._next_claim(
                current=current,
                now=now,
                operator_id=operator_id,
                status=target,
                evidence=current.evidence,
                limitations=current.limitations,
                expires_at=current.expires_at,
            )
            self._persist(
                owner_id=owner_id,
                claim=claim,
                action="status_transition",
                from_status=current.status,
                reason_code=request.reason_code,
                evidence_ids=request.evidence_ids,
            )
            return claim

    def verify_audit_chain(self, owner_id: str, qualification_id: str) -> bool:
        """Verify every event digest and predecessor link for one owner claim."""
        return valid_audit_chain(self.list_audit(owner_id, qualification_id))

    def _latest(self, owner_id: str, qualification_id: str) -> QualificationClaim:
        row = self._latest_row(owner_id, qualification_id)
        if row is None:
            raise QualificationNotFoundError("qualification not found")
        return self._decode(row)

    def _latest_row(
        self,
        owner_id: str,
        qualification_id: str,
    ) -> QualificationClaimRecord | None:
        return (
            self._db.query(QualificationClaimRecord)
            .filter(
                QualificationClaimRecord.owner_id == owner_id,
                QualificationClaimRecord.qualification_id == qualification_id,
            )
            .order_by(QualificationClaimRecord.version.desc())
            .first()
        )

    @staticmethod
    def _decode(row: QualificationClaimRecord) -> QualificationClaim:
        return decode_claim(row)

    def _lapsed_support(
        self, owner_id: str, claim: QualificationClaim, now: datetime
    ) -> tuple[str, tuple[str, ...]] | None:
        """Reopen adverse results and check only the positives used for the active decision."""
        elapsed = {
            item.evidence_id
            for item in claim.evidence
            if item.result is EvidenceResult.POSITIVE
            and item.expires_at is not None
            and item.expires_at <= now
        }
        if not elapsed:
            return None
        cited = approved_evidence_ids(self._db, owner_id, claim)
        harm = unresolved_harm(claim.evidence, now=now)
        if harm:
            return "correction_expired", tuple(sorted(harm))
        selected = (item for item in claim.evidence if item.evidence_id in cited)
        if not has_current_positive(selected, now=now):
            return "positive_evidence_expired", tuple(sorted(elapsed & cited))
        return None

    def _apply_deadlines(
        self, owner_id: str, claim: QualificationClaim, *, now: datetime
    ) -> QualificationClaim:
        """Commit at most one automatic status change for this decision instant."""
        if claim.status in {QualificationStatus.REVOKED, QualificationStatus.EXPIRED}:
            return claim
        evidence_ids: tuple[str, ...] = ()
        if claim.expires_at is not None and claim.expires_at <= now:
            status = QualificationStatus.EXPIRED
            action, reason = "automatic_expiry", "expires_at_reached"
        elif claim.status in ACTIVE_STATUSES and (
            lapse := self._lapsed_support(owner_id, claim, now)
        ):
            status = QualificationStatus.SUSPENDED
            action = "automatic_suspension"
            reason, evidence_ids = lapse
        else:
            return claim
        updated = self._next_claim(
            current=claim,
            now=now,
            operator_id="system.expiry",
            status=status,
            evidence=claim.evidence,
            limitations=claim.limitations,
            expires_at=claim.expires_at,
        )
        self._persist(
            owner_id=owner_id,
            claim=updated,
            action=action,
            from_status=claim.status,
            reason_code=reason,
            evidence_ids=evidence_ids,
        )
        return updated

    def _next_claim(
        self,
        *,
        current: QualificationClaim,
        now: datetime,
        operator_id: str,
        status: QualificationStatus,
        evidence: tuple[QualificationEvidence, ...],
        limitations: tuple[str, ...],
        expires_at: datetime | None,
    ) -> QualificationClaim:
        """Bind the version timestamp to the exact decision instant."""
        return self._build_claim(
            qualification_id=current.qualification_id,
            version=current.version + 1,
            target=current.target,
            status=status,
            evidence=evidence,
            limitations=limitations,
            expires_at=expires_at,
            created_at=now,
            operator_id=operator_id,
            previous_claim_sha256=current.claim_sha256,
        )

    @staticmethod
    def _build_claim(
        *,
        qualification_id: str,
        version: int,
        target: QualificationTarget,
        status: QualificationStatus,
        evidence: tuple[QualificationEvidence, ...],
        limitations: tuple[str, ...],
        expires_at: datetime | None,
        created_at: datetime,
        operator_id: str,
        previous_claim_sha256: str | None,
    ) -> QualificationClaim:
        digest = qualification_claim_digest(
            qualification_id=qualification_id,
            version=version,
            target=target,
            status=status,
            evidence=evidence,
            limitations=limitations,
            expires_at=expires_at,
            created_at=created_at,
            operator_id=operator_id,
            previous_claim_sha256=previous_claim_sha256,
        )
        return QualificationClaim(
            qualification_id=qualification_id,
            version=version,
            target=target,
            status=status,
            evidence=evidence,
            limitations=limitations,
            expires_at=expires_at,
            created_at=created_at,
            operator_id=operator_id,
            previous_claim_sha256=previous_claim_sha256,
            claim_sha256=digest,
        )

    def _persist(
        self,
        *,
        owner_id: str,
        claim: QualificationClaim,
        action: str,
        from_status: QualificationStatus | None,
        reason_code: str,
        evidence_ids: tuple[str, ...],
    ) -> None:
        persist_claim(
            self._db,
            owner_id=owner_id,
            claim=claim,
            action=action,
            from_status=from_status,
            reason_code=reason_code,
            evidence_ids=evidence_ids,
            target_sha256=qualification_target_digest(claim.target),
        )
