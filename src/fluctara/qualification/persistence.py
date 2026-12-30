# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Qualification Persistence
"""Canonical decoding, audit hashing and atomic qualification persistence."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.contracts.qualification import (
    QualificationAuditEvent,
    QualificationClaim,
    QualificationStatus,
)
from fluctara.db.models import QualificationAuditRecord, QualificationClaimRecord
from fluctara.qualification.policy import QualificationConflictError


def _canonical_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()


def event_digest(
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
    """Hash every immutable qualification audit-event field."""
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


def decode_claim(row: QualificationClaimRecord) -> QualificationClaim:
    """Decode one persisted claim and verify its canonical digest."""
    claim = QualificationClaim.model_validate_json(row.claim_json)
    if not claim.verify_hash() or claim.claim_sha256 != row.claim_sha256:
        raise QualificationConflictError("persisted qualification digest mismatch")
    return claim


def read_audit_events(
    db: Session, owner_id: str, qualification_id: str
) -> tuple[QualificationAuditEvent, ...]:
    """Decode the ordered operator history for one owner's claim."""
    rows = (
        db.query(QualificationAuditRecord)
        .filter(
            QualificationAuditRecord.owner_id == owner_id,
            QualificationAuditRecord.qualification_id == qualification_id,
        )
        .order_by(QualificationAuditRecord.sequence)
        .all()
    )
    try:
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
                evidence_ids=json.loads(row.evidence_ids_json),
                occurred_at=row.occurred_at.replace(tzinfo=UTC)
                if row.occurred_at.tzinfo is None
                else row.occurred_at,
                previous_event_sha256=row.previous_event_sha256,
                event_sha256=row.event_sha256,
            )
            for row in rows
        )
    except (ValueError, TypeError) as exc:
        raise QualificationConflictError("invalid qualification audit") from exc


def valid_audit_chain(events: tuple[QualificationAuditEvent, ...]) -> bool:
    """Check each version, event digest and predecessor before using decision citations."""
    previous: str | None = None
    for version, event in enumerate(events, 1):
        if event.claim_version != version or event.previous_event_sha256 != previous:
            return False
        expected = event_digest(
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


def approved_evidence_ids(db: Session, owner_id: str, claim: QualificationClaim) -> frozenset[str]:
    """Recover the last approval's citations from the verified owner-scoped audit trail."""
    events = read_audit_events(db, owner_id, claim.qualification_id)
    # Appending observations does not select them as the basis of a new decision.
    approval = next(
        (event for event in reversed(events) if event.action == "status_transition"), None
    )
    if (
        len(events) != claim.version
        or approval is None
        or approval.to_status is not claim.status
        or not valid_audit_chain(events)
    ):
        raise QualificationConflictError("cannot verify the active qualification decision")
    return frozenset(approval.evidence_ids)


def persist_claim(
    db: Session,
    *,
    owner_id: str,
    claim: QualificationClaim,
    action: str,
    from_status: QualificationStatus | None,
    reason_code: str,
    evidence_ids: tuple[str, ...],
    target_sha256: str,
) -> None:
    """Commit one claim version and its predecessor-linked audit event atomically."""
    previous = (
        db.query(QualificationAuditRecord)
        .filter(
            QualificationAuditRecord.owner_id == owner_id,
            QualificationAuditRecord.qualification_id == claim.qualification_id,
        )
        .order_by(QualificationAuditRecord.sequence.desc())
        .first()
    )
    event_id = f"qualification-event-{uuid.uuid4().hex}"
    previous_digest = previous.event_sha256 if previous is not None else None
    event_sha256 = event_digest(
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
        previous_event_sha256=previous_digest,
    )
    db.add(
        QualificationClaimRecord(
            owner_id=owner_id,
            qualification_id=claim.qualification_id,
            version=claim.version,
            status=claim.status.value,
            target_sha256=target_sha256,
            claim_sha256=claim.claim_sha256,
            claim_json=claim.model_dump_json(by_alias=True),
            created_at=claim.created_at,
        )
    )
    db.add(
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
            previous_event_sha256=previous_digest,
            event_sha256=event_sha256,
        )
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise QualificationConflictError("concurrent qualification version conflict") from exc
