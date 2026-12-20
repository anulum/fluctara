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
from itertools import batched

from sqlalchemy.orm import Session

from fluctara.contracts.evidence_findings import EvidenceFindingRevision
from fluctara.db.models import EvidenceFindingHeadRecord, EvidenceFindingRevisionRecord

_BatchLoader = Callable[
    [tuple[EvidenceFindingHeadRecord, ...]], tuple[EvidenceFindingRevision, ...] | None
]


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
    finding_id: str | tuple[str, ...],
    maximum: int,
) -> tuple[EvidenceFindingRevisionRecord, ...]:
    """Return at most the shared row budget plus one overflow witness.

    Parameters
    ----------
    db : Session
        Session used for the read.
    owner_id : str
        Account owning the requested histories.
    finding_id : str | tuple[str, ...]
        One finding identifier or a group sharing the same row budget.
    maximum : int
        Total revision row budget for this query.

    Returns
    -------
    tuple[EvidenceFindingRevisionRecord, ...]
        Immutable rows ordered by identifier and then revision.
    """
    record = EvidenceFindingRevisionRecord
    matches = (
        record.finding_id == finding_id
        if isinstance(finding_id, str)
        else record.finding_id.in_(finding_id)
    )
    return tuple(
        db.query(record)
        .filter(record.owner_id == owner_id, matches)
        .order_by(record.finding_id, record.revision)
        .limit(maximum + 1)
        .all()
    )


def current_findings(
    db: Session,
    owner_id: str,
    maximum: int,
    loader: Callable[[str, str], EvidenceFindingRevision],
    *,
    batch_loader: _BatchLoader | None = None,
) -> tuple[EvidenceFindingRevision, ...]:
    """Load current owner findings after enforcing an explicit head bound.

    Parameters
    ----------
    db : Session
        Session used to select the owner heads.
    owner_id : str
        Account whose findings are requested.
    maximum : int
        Largest complete set the caller can process.
    loader : Callable[[str, str], EvidenceFindingRevision]
        Load one verified finding when batching is unavailable.
    batch_loader : _BatchLoader | None
        Load a complete group in head order or return None for individual reads.

    Returns
    -------
    tuple[EvidenceFindingRevision, ...]
        Current findings in descending update order with identifier tie-breaking.

    Raises
    ------
    FindingRepositoryLimit
        If the owner's complete set exceeds the requested bound.
    """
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
    results: list[EvidenceFindingRevision] = []
    for batch in batched(heads, 128, strict=False):
        loaded = batch_loader(batch) if batch_loader is not None else None
        if loaded is None:
            results.extend(loader(owner_id, head.finding_id) for head in batch)
        else:
            results.extend(loaded)
    return tuple(results)


__all__ = [
    "FindingRepositoryLimit",
    "current_findings",
    "find_head",
    "find_idempotency_head",
    "revision_rows",
]
