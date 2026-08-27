# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Persistence Boundary
"""Strict conversion between relational rows and finding contracts."""

from __future__ import annotations

import hmac
from collections.abc import Callable, Sequence
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.contracts.evidence_findings import (
    PSEUDONYMISED_SUBJECT_REF,
    EvidenceFindingCreate,
    EvidenceFindingRevision,
    EvidenceFindingRevisionCreate,
    FindingContent,
    FindingLifecycle,
)
from fluctara.db.models import EvidenceFindingHeadRecord, EvidenceFindingRevisionRecord
from fluctara.evidence_findings.integrity import (
    build_revision,
    canonical_revision_json,
    genesis_mac,
    head_mac,
    verify_revision,
)

_CONTENT_FIELDS = set(FindingContent.model_fields)


class FindingPersistenceError(RuntimeError):
    """Persisted finding row cannot be decoded without integrity ambiguity."""


class FindingPersistenceConflict(RuntimeError):
    """A persisted lifecycle, revision or unique constraint conflicts."""


class FindingPersistenceLimit(RuntimeError):
    """An immutable finding history reached its configured bound."""


def finding_content(
    value: EvidenceFindingCreate | EvidenceFindingRevisionCreate | EvidenceFindingRevision,
) -> FindingContent:
    """Extract canonical content fields from any complete finding contract."""
    return FindingContent.model_validate(value.model_dump(mode="python", include=_CONTENT_FIELDS))


def calculate_head_mac(key: bytes, head: EvidenceFindingHeadRecord) -> str:
    """Authenticate all stable mutable-head fields."""
    return head_mac(
        key,
        owner_id=head.owner_id,
        finding_id=head.finding_id,
        idempotency_key=head.idempotency_key,
        request_digest=head.request_digest,
        subject_ref=head.subject_ref,
        current_revision=head.current_revision,
        current_digest=head.current_digest,
        current_revision_mac=head.current_revision_mac,
    )


def persist_change(
    db: Session,
    *,
    key: bytes,
    key_id: str,
    now: Callable[[], datetime],
    head: EvidenceFindingHeadRecord,
    current: EvidenceFindingRevision,
    operator_id: str,
    expected_revision: int,
    expected_digest: str,
    reason: str,
    lifecycle: FindingLifecycle,
    content: FindingContent,
    maximum_history: int,
) -> EvidenceFindingRevision:
    """Validate, append and atomically advance one finding head."""
    if current.lifecycle in {
        FindingLifecycle.WITHDRAWN,
        FindingLifecycle.PSEUDONYMISED_BY_RIGHTS_REQUEST,
    }:
        raise FindingPersistenceConflict("terminal finding lifecycle cannot be revised")
    if current.revision != expected_revision or current.finding_sha256 != expected_digest:
        raise FindingPersistenceConflict("evidence finding revision compare-and-set failed")
    subject_changed = content.subject_ref != current.subject_ref
    permitted_pseudonymisation = (
        lifecycle is FindingLifecycle.PSEUDONYMISED_BY_RIGHTS_REQUEST
        and content.subject_ref == PSEUDONYMISED_SUBJECT_REF
    )
    if (
        (subject_changed and not permitted_pseudonymisation)
        or content.source != current.source
        or content.evidence_graph != current.evidence_graph
    ):
        raise FindingPersistenceConflict("original source and graph identity are immutable")
    if content == finding_content(current) and lifecycle is current.lifecycle:
        raise FindingPersistenceConflict("evidence finding revision must change content or state")
    if current.revision >= maximum_history:
        raise FindingPersistenceLimit("evidence finding history limit reached")
    revision = build_revision(
        key=key,
        finding_id=current.finding_id,
        revision=current.revision + 1,
        operator_id=operator_id,
        recorded_at=now(),
        previous_revision_sha256=current.finding_sha256,
        previous_revision_mac=current.revision_mac,
        correction_reason=reason,
        lifecycle=lifecycle,
        content=content,
    )
    db.add(revision_record(head.owner_id, key_id, revision))
    head.subject_ref = revision.subject_ref
    head.current_revision = revision.revision
    head.current_digest = revision.finding_sha256
    head.current_revision_mac = revision.revision_mac
    head.updated_at = revision.recorded_at
    head.head_mac = calculate_head_mac(key, head)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise FindingPersistenceConflict("concurrent evidence finding revision conflict") from exc
    return revision


def decode_revision(row: EvidenceFindingRevisionRecord) -> EvidenceFindingRevision:
    """Decode one row and require every duplicated index field to agree."""
    try:
        revision = EvidenceFindingRevision.model_validate_json(row.revision_json)
    except ValueError as exc:
        raise FindingPersistenceError("persisted finding revision is invalid") from exc
    if (
        revision.finding_id != row.finding_id
        or revision.revision != row.revision
        or revision.finding_sha256 != row.revision_digest
        or revision.previous_revision_sha256 != row.previous_digest
        or revision.previous_revision_mac != row.previous_mac
        or revision.revision_mac != row.revision_mac
        or canonical_revision_json(revision) != row.revision_json
    ):
        raise FindingPersistenceError("persisted finding row differs from canonical revision")
    return revision


def revision_record(
    owner_id: str,
    key_id: str,
    revision: EvidenceFindingRevision,
) -> EvidenceFindingRevisionRecord:
    """Build one append-only ORM row from a validated revision."""
    return EvidenceFindingRevisionRecord(
        owner_id=owner_id,
        finding_id=revision.finding_id,
        revision=revision.revision,
        revision_json=canonical_revision_json(revision),
        revision_digest=revision.finding_sha256,
        previous_digest=revision.previous_revision_sha256,
        previous_mac=revision.previous_revision_mac,
        revision_mac=revision.revision_mac,
        integrity_key_id=key_id,
        recorded_at=revision.recorded_at,
    )


def verify_history(
    head: EvidenceFindingHeadRecord,
    rows: Sequence[EvidenceFindingRevisionRecord],
    key: bytes,
    key_id: str,
) -> tuple[EvidenceFindingRevision, ...]:
    """Decode and authenticate a complete revision sequence and mutable head."""
    if not rows:
        raise FindingPersistenceError("finding head has no immutable revisions")
    previous_digest: str | None = None
    revisions: list[EvidenceFindingRevision] = []
    for expected_revision, row in enumerate(rows, start=1):
        revision = decode_revision(row)
        if (
            row.integrity_key_id != key_id
            or revision.revision != expected_revision
            or revision.previous_revision_sha256 != previous_digest
            or not verify_revision(key, revision)
        ):
            raise FindingPersistenceError("finding revision chain integrity failed")
        if expected_revision == 1 and not hmac.compare_digest(
            revision.previous_revision_mac,
            genesis_mac(key, revision.finding_id),
        ):
            raise FindingPersistenceError("finding genesis MAC is invalid")
        if expected_revision > 1 and revision.previous_revision_mac != revisions[-1].revision_mac:
            raise FindingPersistenceError("finding predecessor MAC is invalid")
        revisions.append(revision)
        previous_digest = revision.finding_sha256
    latest = revisions[-1]
    expected_head_mac = head_mac(
        key,
        owner_id=head.owner_id,
        finding_id=head.finding_id,
        idempotency_key=head.idempotency_key,
        request_digest=head.request_digest,
        subject_ref=head.subject_ref,
        current_revision=head.current_revision,
        current_digest=head.current_digest,
        current_revision_mac=head.current_revision_mac,
    )
    if (
        head.integrity_key_id != key_id
        or latest.finding_id != head.finding_id
        or latest.subject_ref != head.subject_ref
        or latest.revision != head.current_revision
        or latest.finding_sha256 != head.current_digest
        or latest.revision_mac != head.current_revision_mac
        or not hmac.compare_digest(head.head_mac, expected_head_mac)
    ):
        raise FindingPersistenceError("finding head integrity failed")
    return tuple(revisions)


__all__ = [
    "calculate_head_mac",
    "finding_content",
    "FindingPersistenceError",
    "FindingPersistenceConflict",
    "FindingPersistenceLimit",
    "persist_change",
    "decode_revision",
    "revision_record",
    "verify_history",
]
