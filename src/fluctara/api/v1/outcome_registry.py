# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Outcome and Endpoint Registry API
"""Authenticated outcome-registry creation, revision and query routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from fluctara.api.v1.deps import get_current_user_id
from fluctara.contracts.outcome_registry import (
    OutcomeRegistryCreate,
    OutcomeRegistryRevision,
    OutcomeRegistryRevisionCreate,
)
from fluctara.db.deps import Session, get_db
from fluctara.outcomes.registry import (
    OutcomeRegistry,
    OutcomeRegistryConflictError,
    OutcomeRegistryIntegrityError,
    OutcomeRegistryNotFoundError,
)

router = APIRouter(prefix="/api/v1/outcome-registries", tags=["outcome-registry"])


def _registry(db: Session = Depends(get_db)) -> OutcomeRegistry:
    return OutcomeRegistry(db)


UserId = Annotated[str, Depends(get_current_user_id)]
Registry = Annotated[OutcomeRegistry, Depends(_registry)]


class RegistryIntegrityResult(BaseModel):
    """Outcome-registry integrity verification result."""

    model_config = ConfigDict(extra="forbid")

    registry_id: str
    valid: bool


@router.post("", response_model=OutcomeRegistryRevision, status_code=201)
def create_outcome_registry(
    request: OutcomeRegistryCreate,
    user_id: UserId,
    registry: Registry,
) -> OutcomeRegistryRevision:
    """Create one owner-scoped registry at immutable revision one."""
    try:
        return registry.create(user_id, user_id, request)
    except OutcomeRegistryConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.get("", response_model=list[OutcomeRegistryRevision])
def list_outcome_registries(
    user_id: UserId,
    registry: Registry,
    context_of_use: Annotated[str | None, Query(min_length=1, max_length=256)] = None,
) -> list[OutcomeRegistryRevision]:
    """List latest owner-scoped registries by optional exact context."""
    try:
        return list(registry.list(user_id, context_of_use=context_of_use))
    except OutcomeRegistryIntegrityError as exc:
        raise HTTPException(
            status_code=503, detail="Outcome registry integrity unavailable"
        ) from exc


@router.get("/{registry_id}", response_model=OutcomeRegistryRevision)
def get_outcome_registry(
    registry_id: str,
    user_id: UserId,
    registry: Registry,
) -> OutcomeRegistryRevision:
    """Read one latest owner-scoped registry revision."""
    try:
        return registry.get(user_id, registry_id)
    except OutcomeRegistryNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except OutcomeRegistryIntegrityError as exc:
        raise HTTPException(
            status_code=503, detail="Outcome registry integrity unavailable"
        ) from exc


@router.get("/{registry_id}/history", response_model=list[OutcomeRegistryRevision])
def get_outcome_registry_history(
    registry_id: str,
    user_id: UserId,
    registry: Registry,
) -> list[OutcomeRegistryRevision]:
    """Read the complete verified immutable revision history."""
    try:
        return list(registry.history(user_id, registry_id))
    except OutcomeRegistryNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except OutcomeRegistryIntegrityError as exc:
        raise HTTPException(
            status_code=503, detail="Outcome registry integrity unavailable"
        ) from exc


@router.post(
    "/{registry_id}/revisions",
    response_model=OutcomeRegistryRevision,
    status_code=201,
)
def revise_outcome_registry(
    registry_id: str,
    request: OutcomeRegistryRevisionCreate,
    user_id: UserId,
    registry: Registry,
) -> OutcomeRegistryRevision:
    """Append one exact content-changing registry revision."""
    try:
        return registry.revise(user_id, user_id, registry_id, request)
    except OutcomeRegistryNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except OutcomeRegistryConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except OutcomeRegistryIntegrityError as exc:
        raise HTTPException(
            status_code=503, detail="Outcome registry integrity unavailable"
        ) from exc


@router.get("/{registry_id}/integrity", response_model=RegistryIntegrityResult)
def verify_outcome_registry(
    registry_id: str,
    user_id: UserId,
    registry: Registry,
) -> RegistryIntegrityResult:
    """Verify canonical digests and predecessor links for one registry."""
    try:
        valid = registry.verify(user_id, registry_id)
    except OutcomeRegistryNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except OutcomeRegistryIntegrityError as exc:
        raise HTTPException(
            status_code=503, detail="Outcome registry integrity unavailable"
        ) from exc
    return RegistryIntegrityResult(registry_id=registry_id, valid=valid)
