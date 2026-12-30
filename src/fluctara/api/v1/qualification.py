# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Qualification Registry API
"""Authenticated owner-scoped qualification registry routes."""

from __future__ import annotations

from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query

from fluctara.api.v1.deps import get_current_user_id
from fluctara.contracts.qualification import (
    QualificationAuditEvent,
    QualificationClaim,
    QualificationClaimCreate,
    QualificationEvidenceAppend,
    QualificationStatus,
    QualificationTransitionRequest,
)
from fluctara.db.deps import Session, get_db
from fluctara.qualification.registry import (
    QualificationConflictError,
    QualificationNotFoundError,
    QualificationRegistry,
    QualificationTransitionError,
)

router = APIRouter(prefix="/api/v1/qualification", tags=["qualification"])


def _registry(db: Session = Depends(get_db)) -> QualificationRegistry:
    return QualificationRegistry(db)


UserId = Annotated[str, Depends(get_current_user_id)]
Registry = Annotated[QualificationRegistry, Depends(_registry)]


def _raise_registry_error(
    exc: QualificationNotFoundError | QualificationConflictError | QualificationTransitionError,
) -> NoReturn:
    if isinstance(exc, QualificationNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from None
    if isinstance(exc, QualificationConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("/claims", response_model=QualificationClaim, status_code=201)
def create_claim(
    request: QualificationClaimCreate,
    user_id: UserId,
    registry: Registry,
) -> QualificationClaim:
    """Create a draft claim; connection never self-asserts qualification."""
    try:
        return registry.create_claim(user_id, user_id, request)
    except (QualificationConflictError, QualificationTransitionError) as exc:
        _raise_registry_error(exc)


@router.get("/claims", response_model=list[QualificationClaim])
def query_claims(
    user_id: UserId,
    registry: Registry,
    status: QualificationStatus | None = None,
    device_id: Annotated[str | None, Query(max_length=128)] = None,
    protocol_id: Annotated[str | None, Query(max_length=128)] = None,
    measure_id: Annotated[str | None, Query(max_length=128)] = None,
    actuator_id: Annotated[str | None, Query(max_length=128)] = None,
    site_id: Annotated[str | None, Query(max_length=128)] = None,
) -> list[QualificationClaim]:
    """Query latest claims by exact tuple dimensions and effective status."""
    try:
        return list(
            registry.list_claims(
                user_id,
                status=status,
                device_id=device_id,
                protocol_id=protocol_id,
                measure_id=measure_id,
                actuator_id=actuator_id,
                site_id=site_id,
            )
        )
    except QualificationConflictError as exc:
        _raise_registry_error(exc)


@router.get("/claims/{qualification_id}", response_model=QualificationClaim)
def get_claim(
    qualification_id: str,
    user_id: UserId,
    registry: Registry,
) -> QualificationClaim:
    """Read one latest owner-scoped qualification claim."""
    try:
        return registry.get_claim(user_id, qualification_id)
    except (QualificationNotFoundError, QualificationConflictError) as exc:
        _raise_registry_error(exc)


@router.get("/claims/{qualification_id}/versions", response_model=list[QualificationClaim])
def list_versions(
    qualification_id: str,
    user_id: UserId,
    registry: Registry,
) -> list[QualificationClaim]:
    """Read immutable claim versions in ascending order."""
    try:
        return list(registry.list_versions(user_id, qualification_id))
    except QualificationNotFoundError as exc:
        _raise_registry_error(exc)


@router.get(
    "/claims/{qualification_id}/audit",
    response_model=list[QualificationAuditEvent],
)
def list_audit(
    qualification_id: str,
    user_id: UserId,
    registry: Registry,
) -> list[QualificationAuditEvent]:
    """Read the hash-chained operator audit trail."""
    try:
        return list(registry.list_audit(user_id, qualification_id))
    except (QualificationNotFoundError, QualificationConflictError) as exc:
        _raise_registry_error(exc)


@router.post(
    "/claims/{qualification_id}/evidence",
    response_model=QualificationClaim,
)
def append_evidence(
    qualification_id: str,
    request: QualificationEvidenceAppend,
    user_id: UserId,
    registry: Registry,
) -> QualificationClaim:
    """Retain evidence in a new version and quarantine harmful active claims."""
    try:
        return registry.append_evidence(user_id, user_id, qualification_id, request)
    except (
        QualificationConflictError,
        QualificationNotFoundError,
        QualificationTransitionError,
    ) as exc:
        _raise_registry_error(exc)


@router.post(
    "/claims/{qualification_id}/transitions",
    response_model=QualificationClaim,
)
def transition(
    qualification_id: str,
    request: QualificationTransitionRequest,
    user_id: UserId,
    registry: Registry,
) -> QualificationClaim:
    """Apply one evidence-bound status transition."""
    try:
        return registry.transition(user_id, user_id, qualification_id, request)
    except (
        QualificationConflictError,
        QualificationNotFoundError,
        QualificationTransitionError,
    ) as exc:
        _raise_registry_error(exc)
