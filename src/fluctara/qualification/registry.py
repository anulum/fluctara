# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Qualification Registry
"""Immutable owner-scoped qualification history and transition enforcement."""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.contracts.qualification import (
    EvidenceKind,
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
from fluctara.db.models import QualificationAuditRecord, QualificationClaimRecord


class QualificationNotFoundError(LookupError):
    """Qualification is absent or belongs to another owner."""


class QualificationConflictError(RuntimeError):
    """Optimistic version, identifier or immutable-content conflict."""


class QualificationTransitionError(RuntimeError):
    """Requested status change violates qualification safety rules."""


_TRANSITIONS: dict[QualificationStatus, frozenset[QualificationStatus]] = {
    QualificationStatus.DRAFT: frozenset(
        {
            QualificationStatus.UNDER_REVIEW,
            QualificationStatus.REJECTED,
            QualificationStatus.REVOKED,
        }
    ),
    QualificationStatus.UNDER_REVIEW: frozenset(
        {
            QualificationStatus.QUALIFIED,
            QualificationStatus.LIMITED,
            QualificationStatus.REJECTED,
            QualificationStatus.SUSPENDED,
            QualificationStatus.REVOKED,
            QualificationStatus.EXPIRED,
        }
    ),
    QualificationStatus.QUALIFIED: frozenset(
        {
            QualificationStatus.LIMITED,
            QualificationStatus.SUSPENDED,
            QualificationStatus.REVOKED,
            QualificationStatus.EXPIRED,
        }
    ),
    QualificationStatus.LIMITED: frozenset(
        {
            QualificationStatus.QUALIFIED,
            QualificationStatus.SUSPENDED,
            QualificationStatus.REVOKED,
            QualificationStatus.EXPIRED,
        }
    ),
    QualificationStatus.SUSPENDED: frozenset(
        {
            QualificationStatus.UNDER_REVIEW,
            QualificationStatus.REVOKED,
            QualificationStatus.EXPIRED,
        }
    ),
    QualificationStatus.REJECTED: frozenset(
        {QualificationStatus.UNDER_REVIEW, QualificationStatus.REVOKED}
    ),
    QualificationStatus.EXPIRED: frozenset(
        {QualificationStatus.UNDER_REVIEW, QualificationStatus.REVOKED}
    ),
    QualificationStatus.REVOKED: frozenset(),
}

_ACTIVE = frozenset({QualificationStatus.QUALIFIED, QualificationStatus.LIMITED})
_REVIEW_OR_ACTIVE = frozenset(
    {
        QualificationStatus.UNDER_REVIEW,
        QualificationStatus.QUALIFIED,
        QualificationStatus.LIMITED,
    }
)


def _canonical_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()


def _event_digest(
    *,
    event_id: str,
    qualification_id: str,
    claim_version: int,
    operator_id: str,
    action: str,
    from_status: QualificationStatus | None,
    to_status: QualificationStatus,
    reason_code: str,
    evidence_ids: tuple[str, ...],
    occurred_at: datetime,
    previous_event_sha256: str | None,
) -> str:
    payload = {
        "schema": "fluctara.qualification-audit.v1",
        "event_id": event_id,
        "qualification_id": qualification_id,
        "claim_version": claim_version,
        "operator_id": operator_id,
        "action": action,
        "from_status": from_status.value if from_status is not None else None,
        "to_status": to_status.value,
        "reason_code": reason_code,
        "evidence_ids": list(evidence_ids),
        "occurred_at": occurred_at,
        "previous_event_sha256": previous_event_sha256,
    }
    return hashlib.sha256(_canonical_bytes(payload)).hexdigest()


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
        self._validate_resolutions(request.evidence)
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
        """Return the latest owner-scoped claim, materialising reached expiry."""

        with self._lock(owner_id, qualification_id):
            claim = self._latest(owner_id, qualification_id)
            return self._expire_if_due(owner_id, claim)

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
                claims.append(self._expire_if_due(owner_id, current))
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
        rows = (
            self._db.query(QualificationAuditRecord)
            .filter(
                QualificationAuditRecord.owner_id == owner_id,
                QualificationAuditRecord.qualification_id == qualification_id,
            )
            .order_by(QualificationAuditRecord.sequence)
            .all()
        )
        return tuple(
            QualificationAuditEvent(
                event_id=row.event_id,
                qualification_id=row.qualification_id,
                claim_version=row.claim_version,
                operator_id=row.operator_id,
                action=row.action,
                from_status=(
                    QualificationStatus(row.from_status) if row.from_status is not None else None
                ),
                to_status=QualificationStatus(row.to_status),
                reason_code=row.reason_code,
                evidence_ids=tuple(json.loads(row.evidence_ids_json)),
                occurred_at=row.occurred_at.replace(tzinfo=UTC)
                if row.occurred_at.tzinfo is None
                else row.occurred_at,
                previous_event_sha256=row.previous_event_sha256,
                event_sha256=row.event_sha256,
            )
            for row in rows
        )

    def append_evidence(
        self,
        owner_id: str,
        operator_id: str,
        qualification_id: str,
        request: QualificationEvidenceAppend,
    ) -> QualificationClaim:
        """Retain evidence in a new version and quarantine active harmful results."""

        with self._lock(owner_id, qualification_id):
            current = self._expire_if_due(owner_id, self._latest(owner_id, qualification_id))
            self._expect_version(current, request.expected_version)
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
            self._validate_resolutions(all_evidence)
            limitations = (
                current.limitations
                if request.limitations is None
                else tuple(sorted(set(value.strip() for value in request.limitations)))
            )
            expires_at = request.expires_at or current.expires_at
            if expires_at is not None and expires_at <= self._now():
                raise QualificationTransitionError("updated expiry must be in the future")
            target_status = current.status
            action = "evidence_appended"
            reason_code = "evidence_retained"
            if current.status in _ACTIVE and self._unresolved_harm(all_evidence):
                target_status = QualificationStatus.SUSPENDED
                action = "evidence_quarantine"
                reason_code = "adverse_or_negative_evidence"
            claim = self._next_claim(
                current=current,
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
            current = self._expire_if_due(owner_id, self._latest(owner_id, qualification_id))
            self._expect_version(current, request.expected_version)
            target = request.target_status
            if target not in _TRANSITIONS[current.status]:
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
            if target in _REVIEW_OR_ACTIVE and not selected:
                raise QualificationTransitionError("review or active status requires evidence")
            if target in _ACTIVE:
                if not self._has_current_positive(selected):
                    raise QualificationTransitionError(
                        "active qualification requires current positive evidence"
                    )
                if self._unresolved_harm(current.evidence):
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
                current.expires_at is None or current.expires_at > self._now()
            ):
                raise QualificationTransitionError("expiry transition requires reached expires_at")
            claim = self._next_claim(
                current=current,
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

        previous: str | None = None
        for event in self.list_audit(owner_id, qualification_id):
            if event.previous_event_sha256 != previous:
                return False
            expected = _event_digest(
                event_id=event.event_id,
                qualification_id=event.qualification_id,
                claim_version=event.claim_version,
                operator_id=event.operator_id,
                action=event.action,
                from_status=event.from_status,
                to_status=event.to_status,
                reason_code=event.reason_code,
                evidence_ids=event.evidence_ids,
                occurred_at=event.occurred_at,
                previous_event_sha256=event.previous_event_sha256,
            )
            if event.event_sha256 != expected:
                return False
            previous = event.event_sha256
        return True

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
        claim = QualificationClaim.model_validate_json(row.claim_json)
        if not claim.verify_hash() or claim.claim_sha256 != row.claim_sha256:
            raise QualificationConflictError("persisted qualification digest mismatch")
        return claim

    def _expire_if_due(self, owner_id: str, claim: QualificationClaim) -> QualificationClaim:
        if (
            claim.status not in {QualificationStatus.REVOKED, QualificationStatus.EXPIRED}
            and claim.expires_at is not None
            and claim.expires_at <= self._now()
        ):
            expired = self._next_claim(
                current=claim,
                operator_id="system.expiry",
                status=QualificationStatus.EXPIRED,
                evidence=claim.evidence,
                limitations=claim.limitations,
                expires_at=claim.expires_at,
            )
            self._persist(
                owner_id=owner_id,
                claim=expired,
                action="automatic_expiry",
                from_status=claim.status,
                reason_code="expires_at_reached",
                evidence_ids=(),
            )
            return expired
        return claim

    def _next_claim(
        self,
        *,
        current: QualificationClaim,
        operator_id: str,
        status: QualificationStatus,
        evidence: tuple[QualificationEvidence, ...],
        limitations: tuple[str, ...],
        expires_at: datetime | None,
    ) -> QualificationClaim:
        return self._build_claim(
            qualification_id=current.qualification_id,
            version=current.version + 1,
            target=current.target,
            status=status,
            evidence=evidence,
            limitations=limitations,
            expires_at=expires_at,
            created_at=self._now(),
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
        previous = (
            self._db.query(QualificationAuditRecord)
            .filter(
                QualificationAuditRecord.owner_id == owner_id,
                QualificationAuditRecord.qualification_id == claim.qualification_id,
            )
            .order_by(QualificationAuditRecord.sequence.desc())
            .first()
        )
        event_id = f"qualification-event-{uuid.uuid4().hex}"
        event_sha256 = _event_digest(
            event_id=event_id,
            qualification_id=claim.qualification_id,
            claim_version=claim.version,
            operator_id=claim.operator_id,
            action=action,
            from_status=from_status,
            to_status=claim.status,
            reason_code=reason_code,
            evidence_ids=evidence_ids,
            occurred_at=claim.created_at,
            previous_event_sha256=previous.event_sha256 if previous is not None else None,
        )
        self._db.add(
            QualificationClaimRecord(
                owner_id=owner_id,
                qualification_id=claim.qualification_id,
                version=claim.version,
                status=claim.status.value,
                target_sha256=qualification_target_digest(claim.target),
                claim_sha256=claim.claim_sha256,
                claim_json=claim.model_dump_json(by_alias=True),
                created_at=claim.created_at,
            )
        )
        self._db.add(
            QualificationAuditRecord(
                event_id=event_id,
                owner_id=owner_id,
                qualification_id=claim.qualification_id,
                claim_version=claim.version,
                operator_id=claim.operator_id,
                action=action,
                from_status=from_status.value if from_status is not None else None,
                to_status=claim.status.value,
                reason_code=reason_code,
                evidence_ids_json=json.dumps(evidence_ids),
                occurred_at=claim.created_at,
                previous_event_sha256=previous.event_sha256 if previous is not None else None,
                event_sha256=event_sha256,
            )
        )
        try:
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise QualificationConflictError("concurrent qualification version conflict") from exc

    @staticmethod
    def _expect_version(claim: QualificationClaim, expected: int) -> None:
        if claim.version != expected:
            raise QualificationConflictError(
                f"expected version {expected}, current version is {claim.version}"
            )

    def _has_current_positive(self, evidence: Iterable[QualificationEvidence]) -> bool:
        now = self._now()
        return any(
            item.result is EvidenceResult.POSITIVE
            and (item.expires_at is None or item.expires_at > now)
            for item in evidence
        )

    def _unresolved_harm(self, evidence: Iterable[QualificationEvidence]) -> set[str]:
        items = tuple(evidence)
        harmful = {
            item.evidence_id
            for item in items
            if item.result is EvidenceResult.NEGATIVE
            or item.kind in {EvidenceKind.NEGATIVE_RESULT, EvidenceKind.ADVERSE_EVENT}
        }
        resolved = {
            evidence_id
            for item in items
            if item.kind is EvidenceKind.CORRECTIVE_ACTION
            and item.result is EvidenceResult.POSITIVE
            and (item.expires_at is None or item.expires_at > self._now())
            for evidence_id in item.resolves_evidence_ids
        }
        return harmful - resolved

    @staticmethod
    def _validate_resolutions(evidence: Iterable[QualificationEvidence]) -> None:
        items = tuple(evidence)
        by_id = {item.evidence_id: item for item in items}
        for item in items:
            unknown = set(item.resolves_evidence_ids) - by_id.keys()
            if unknown:
                raise QualificationTransitionError(
                    f"corrective evidence references unknown evidence: {sorted(unknown)[0]}"
                )
            for resolved_id in item.resolves_evidence_ids:
                resolved = by_id[resolved_id]
                if resolved.result is not EvidenceResult.NEGATIVE and resolved.kind not in {
                    EvidenceKind.NEGATIVE_RESULT,
                    EvidenceKind.ADVERSE_EVENT,
                }:
                    raise QualificationTransitionError(
                        f"corrective evidence cannot resolve non-harmful evidence: {resolved_id}"
                    )
                if item.observed_at < resolved.observed_at:
                    raise QualificationTransitionError(
                        f"corrective evidence predates resolved evidence: {resolved_id}"
                    )
