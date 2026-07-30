# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Capability Discovery API
"""Authenticated device-capability discovery and negotiation routes."""

from __future__ import annotations

from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException

from fluctara.api.v1.deps import get_current_user_id
from fluctara.contracts.capability import (
    CapabilityDescriptor,
    CapabilityNegotiationRequest,
    CapabilityNegotiationResult,
    DiscoveryEvent,
)
from fluctara.db.deps import Session, get_db
from fluctara.devices.capability import (
    CapabilityConflictError,
    CapabilityDiscoveryService,
    CapabilityNotFoundError,
    CapabilityUnavailableError,
)

router = APIRouter(prefix="/api/v1/capabilities", tags=["capabilities"])


def _service(db: Session = Depends(get_db)) -> CapabilityDiscoveryService:
    return CapabilityDiscoveryService(db)


UserId = Annotated[str, Depends(get_current_user_id)]
Service = Annotated[CapabilityDiscoveryService, Depends(_service)]


def _raise_capability_error(exc: Exception) -> NoReturn:
    if isinstance(exc, CapabilityNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from None
    if isinstance(exc, (CapabilityConflictError, CapabilityUnavailableError)):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    raise exc


@router.post("/devices", response_model=CapabilityDescriptor)
def record_descriptor(
    descriptor: CapabilityDescriptor,
    user_id: UserId,
    service: Service,
) -> CapabilityDescriptor:
    """Record one complete runtime descriptor idempotently."""

    try:
        return service.record_descriptor(user_id, descriptor)
    except (CapabilityConflictError, CapabilityNotFoundError) as exc:
        _raise_capability_error(exc)


@router.get("/devices", response_model=list[CapabilityDescriptor])
def list_descriptors(user_id: UserId, service: Service) -> list[CapabilityDescriptor]:
    """List descriptors owned by the authenticated account."""

    return list(service.list_descriptors(user_id))


@router.get("/devices/{device_id}", response_model=CapabilityDescriptor)
def get_descriptor(
    device_id: str,
    user_id: UserId,
    service: Service,
) -> CapabilityDescriptor:
    """Read one owner-scoped descriptor."""

    try:
        return service.get_descriptor(user_id, device_id)
    except CapabilityNotFoundError as exc:
        _raise_capability_error(exc)


@router.post("/devices/{device_id}/events", response_model=CapabilityDescriptor)
def apply_event(
    device_id: str,
    event: DiscoveryEvent,
    user_id: UserId,
    service: Service,
) -> CapabilityDescriptor:
    """Apply one monotonic discovery transition."""

    if event.device_id != device_id:
        raise HTTPException(status_code=409, detail="path and event device ids must match")
    try:
        return service.apply_event(user_id, event)
    except (CapabilityConflictError, CapabilityNotFoundError) as exc:
        _raise_capability_error(exc)


@router.get("/events", response_model=list[DiscoveryEvent])
def list_events(user_id: UserId, service: Service) -> list[DiscoveryEvent]:
    """List discovery transitions owned by the authenticated account."""

    return list(service.list_events(user_id))


@router.post("/negotiate", response_model=CapabilityNegotiationResult)
def negotiate(
    request: CapabilityNegotiationRequest,
    user_id: UserId,
    service: Service,
) -> CapabilityNegotiationResult:
    """Negotiate mutually supported channels against one exact revision."""

    try:
        return service.negotiate(user_id, request)
    except (CapabilityConflictError, CapabilityNotFoundError) as exc:
        _raise_capability_error(exc)


@router.get(
    "/negotiations/{negotiation_id}",
    response_model=CapabilityNegotiationResult,
)
def get_negotiation(
    negotiation_id: str,
    user_id: UserId,
    service: Service,
) -> CapabilityNegotiationResult:
    """Read one owner-scoped persisted negotiation."""

    try:
        return service.get_negotiation(user_id, negotiation_id)
    except CapabilityNotFoundError as exc:
        _raise_capability_error(exc)
