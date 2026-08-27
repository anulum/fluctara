# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Repository Queries
"""Bounded relational queries for evidence-finding heads and revisions."""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session

from fluctara.contracts.evidence_findings import EvidenceFindingRevision
from fluctara.db.models import EvidenceFindingHeadRecord, EvidenceFindingRevisionRecord


class FindingRepositoryLimit(RuntimeError):
    """A repository query would exceed its explicit scan boundary."""


def find_head(
    db: Session,
    owner_id: str,
    finding_id: str,
    *,
    locked: bool = False,
) -> EvidenceFindingHeadRecord | None:
    """Return one owner head, optionally acquiring a database row lock."""
    query = db.query(EvidenceFindingHeadRecord).filter(
        EvidenceFindingHeadRecord.owner_id == owner_id,
        EvidenceFindingHeadRecord.finding_id == finding_id,
    )
    return query.with_for_update().first() if locked else query.first()


def find_idempotency_head(
    db: Session,
    owner_id: str,
    idempotency_key: str,
) -> EvidenceFindingHeadRecord | None:
    """Return one owner head selected by its create idempotency key."""
    return (
        db.query(EvidenceFindingHeadRecord)
        .filter(
            EvidenceFindingHeadRecord.owner_id == owner_id,
            EvidenceFindingHeadRecord.idempotency_key == idempotency_key,
        )
        .first()
    )


def revision_rows(
    db: Session,
    owner_id: str,
    finding_id: str,
    maximum: int,
) -> tuple[EvidenceFindingRevisionRecord, ...]:
    """Return at most ``maximum + 1`` ordered immutable revision rows."""
    return tuple(
        db.query(EvidenceFindingRevisionRecord)
        .filter(
            EvidenceFindingRevisionRecord.owner_id == owner_id,
            EvidenceFindingRevisionRecord.finding_id == finding_id,
        )
        .order_by(EvidenceFindingRevisionRecord.revision)
        .limit(maximum + 1)
        .all()
    )


def current_findings(
    db: Session,
    owner_id: str,
    maximum: int,
    loader: Callable[[str, str], EvidenceFindingRevision],
) -> tuple[EvidenceFindingRevision, ...]:
    """Load current owner findings after enforcing an explicit head bound."""
    heads = tuple(
        db.query(EvidenceFindingHeadRecord)
        .filter(EvidenceFindingHeadRecord.owner_id == owner_id)
        .order_by(
            EvidenceFindingHeadRecord.updated_at.desc(),
            EvidenceFindingHeadRecord.finding_id,
        )
        .limit(maximum + 1)
        .all()
    )
    if len(heads) > maximum:
        raise FindingRepositoryLimit("owner finding set exceeds bounded query limit")
    return tuple(loader(owner_id, head.finding_id) for head in heads)


__all__ = [
    "FindingRepositoryLimit",
    "current_findings",
    "find_head",
    "find_idempotency_head",
    "revision_rows",
]
