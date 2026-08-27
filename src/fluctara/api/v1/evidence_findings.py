# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings API
"""Authenticated creation, correction, query and reporting of evidence findings."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, NoReturn, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Query, status

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.evidence_graph import get_evidence_graph_store
from fluctara.config import evidence_findings_min_aggregate_subjects
from fluctara.contracts.evidence_findings import (
    AggregateReport,
    ConcernLevel,
    EvidenceFindingCreate,
    EvidenceFindingKind,
    EvidenceFindingRevision,
    EvidenceFindingRevisionCreate,
    FindingExport,
    FindingImpactSummary,
    FindingIntegrityResult,
    FindingLifecycleChange,
)
from fluctara.db.deps import Session, get_db
from fluctara.evidence.graph import EvidenceGraphStore
from fluctara.evidence_findings.service import (
    EvidenceFindingService,
    FindingSourceIntegrityError,
    FindingSourceNotFoundError,
)
from fluctara.evidence_findings.store import (
    EvidenceFindingStore,
    FindingConflictError,
    FindingIntegrityError,
    FindingLimitError,
    FindingNotFoundError,
)

router = APIRouter(prefix="/api/v1/evidence-findings", tags=["evidence-findings"])
Result = TypeVar("Result")
HandledError = (
    FindingNotFoundError
    | FindingSourceNotFoundError
    | FindingConflictError
    | FindingLimitError
    | FindingIntegrityError
    | FindingSourceIntegrityError
)
_HANDLED_EXCEPTIONS = (
    FindingNotFoundError,
    FindingSourceNotFoundError,
    FindingConflictError,
    FindingLimitError,
    FindingIntegrityError,
    FindingSourceIntegrityError,
)


def get_evidence_finding_service(
    db: Session = Depends(get_db),
    graphs: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> EvidenceFindingService:
    """Build the request-scoped relational service and shared graph verifier."""
    return EvidenceFindingService(
        EvidenceFindingStore(db),
        graphs,
        minimum_distinct_subjects=evidence_findings_min_aggregate_subjects(),
    )


UserId = Annotated[str, Depends(get_current_user_id)]
Service = Annotated[EvidenceFindingService, Depends(get_evidence_finding_service)]


def _raise_http(exc: HandledError) -> NoReturn:
    if isinstance(exc, (FindingNotFoundError, FindingSourceNotFoundError)):
        raise HTTPException(status_code=404, detail=str(exc)) from None
    if isinstance(exc, FindingConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    if isinstance(exc, FindingLimitError):
        raise HTTPException(status_code=413, detail=str(exc)) from None
    raise HTTPException(status_code=503, detail="Evidence finding integrity unavailable") from exc


def _execute(operation: Callable[[], Result]) -> Result:
    """Translate the closed service-error set at one HTTP boundary."""
    try:
        return operation()
    except _HANDLED_EXCEPTIONS as exc:
        _raise_http(exc)


@router.post("", response_model=EvidenceFindingRevision, status_code=status.HTTP_201_CREATED)
def create_evidence_finding(
    request: EvidenceFindingCreate,
    user_id: UserId,
    service: Service,
) -> EvidenceFindingRevision:
    """Create or exactly replay one source-verified owner finding."""
    return _execute(lambda: service.create(user_id, user_id, request))


@router.get("", response_model=list[EvidenceFindingRevision])
def list_evidence_findings(
    user_id: UserId,
    service: Service,
    kind: EvidenceFindingKind | None = None,
    concern_level: ConcernLevel | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[EvidenceFindingRevision]:
    """List bounded latest owner findings using exact optional filters."""
    return _execute(
        lambda: list(
            service.list_current(
                user_id,
                kind=kind,
                concern_level=concern_level,
                limit=limit,
            )
        )
    )


@router.get("/impact-summary", response_model=FindingImpactSummary)
def get_evidence_finding_impact(
    user_id: UserId,
    service: Service,
    claim_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
) -> FindingImpactSummary:
    """Return deterministic claim and safety review proposals without mutation."""
    return _execute(lambda: service.impact(user_id, claim_id=claim_id))


@router.get("/aggregate", response_model=AggregateReport)
def get_evidence_finding_aggregate(
    user_id: UserId,
    service: Service,
) -> AggregateReport:
    """Return an owner aggregate after threshold and complementary suppression."""
    return _execute(lambda: service.aggregate(user_id))


@router.get("/{finding_id}", response_model=EvidenceFindingRevision)
def get_evidence_finding(
    finding_id: str,
    user_id: UserId,
    service: Service,
) -> EvidenceFindingRevision:
    """Read one latest owner-scoped finding revision."""
    return _execute(lambda: service.get(user_id, finding_id))


@router.get("/{finding_id}/history", response_model=list[EvidenceFindingRevision])
def get_evidence_finding_history(
    finding_id: str,
    user_id: UserId,
    service: Service,
) -> list[EvidenceFindingRevision]:
    """Read one complete authenticated immutable finding history."""
    return _execute(lambda: list(service.history(user_id, finding_id)))


@router.post(
    "/{finding_id}/revisions",
    response_model=EvidenceFindingRevision,
    status_code=status.HTTP_201_CREATED,
)
def revise_evidence_finding(
    finding_id: str,
    request: EvidenceFindingRevisionCreate,
    user_id: UserId,
    service: Service,
) -> EvidenceFindingRevision:
    """Append one exact source-verified finding correction."""
    return _execute(lambda: service.revise(user_id, user_id, finding_id, request))


@router.post(
    "/{finding_id}/withdrawals",
    response_model=EvidenceFindingRevision,
    status_code=status.HTTP_201_CREATED,
)
def withdraw_evidence_finding(
    finding_id: str,
    request: FindingLifecycleChange,
    user_id: UserId,
    service: Service,
) -> EvidenceFindingRevision:
    """Append a withdrawal tombstone while retaining all earlier revisions."""
    return _execute(lambda: service.withdraw(user_id, user_id, finding_id, request))


@router.post(
    "/{finding_id}/pseudonymisations",
    response_model=EvidenceFindingRevision,
    status_code=status.HTTP_201_CREATED,
)
def pseudonymise_evidence_finding(
    finding_id: str,
    request: FindingLifecycleChange,
    user_id: UserId,
    service: Service,
) -> EvidenceFindingRevision:
    """Append a rights tombstone that removes the current subject reference."""
    return _execute(lambda: service.pseudonymise(user_id, user_id, finding_id, request))


@router.get("/{finding_id}/integrity", response_model=FindingIntegrityResult)
def verify_evidence_finding(
    finding_id: str,
    user_id: UserId,
    service: Service,
) -> FindingIntegrityResult:
    """Authenticate every revision and the current finding head."""
    return _execute(lambda: service.verify(user_id, finding_id))


@router.get("/{finding_id}/export", response_model=FindingExport)
def export_evidence_finding(
    finding_id: str,
    user_id: UserId,
    service: Service,
) -> FindingExport:
    """Export a bounded pseudonymous immutable finding history."""
    return _execute(lambda: service.export(user_id, finding_id))


__all__ = ["get_evidence_finding_service", "router"]
