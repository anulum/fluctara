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
from fluctara.contracts.consumer_output import (
    ConsumerOutputFeedback,
    ConsumerOutputFeedbackCorrection,
    ConsumerOutputFeedbackDelete,
    ConsumerOutputFeedbackDeletion,
    ConsumerOutputFeedbackInput,
    ConsumerOutputObservation,
    ConsumerOutputProfile,
)
from fluctara.db.deps import Session, get_db
from fluctara.devices.capability import (
    CapabilityConflictError,
    CapabilityDiscoveryService,
    CapabilityNotFoundError,
    CapabilityUnavailableError,
)
from fluctara.devices.compatibility_feedback import (
    ConsumerOutputCompatibilityService,
    ConsumerOutputConflictError,
    ConsumerOutputNotFoundError,
)

router = APIRouter(prefix="/api/v1/capabilities", tags=["capabilities"])


def _service(db: Session = Depends(get_db)) -> CapabilityDiscoveryService:
    return CapabilityDiscoveryService(db)


def _consumer_output_service(
    db: Session = Depends(get_db),
) -> ConsumerOutputCompatibilityService:
    return ConsumerOutputCompatibilityService(db)


UserId = Annotated[str, Depends(get_current_user_id)]
Service = Annotated[CapabilityDiscoveryService, Depends(_service)]
ConsumerOutputService = Annotated[
    ConsumerOutputCompatibilityService, Depends(_consumer_output_service)
]


def _raise_capability_error(exc: Exception) -> NoReturn:
    if isinstance(exc, CapabilityNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from None
    if isinstance(exc, (CapabilityConflictError, CapabilityUnavailableError)):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    raise exc


def _raise_consumer_output_error(exc: Exception) -> NoReturn:
    if isinstance(exc, ConsumerOutputNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from None
    if isinstance(exc, ConsumerOutputConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    raise exc


@router.post("/consumer-output/profiles", response_model=ConsumerOutputProfile)
def record_consumer_output_profile(
    observation: ConsumerOutputObservation,
    user_id: UserId,
    service: ConsumerOutputService,
) -> ConsumerOutputProfile:
    """Record runtime output facts and return a bounded adaptation profile."""

    try:
        return service.record_observation(user_id, observation)
    except ConsumerOutputConflictError as exc:
        _raise_consumer_output_error(exc)


@router.get("/consumer-output/profiles", response_model=list[ConsumerOutputProfile])
def list_consumer_output_profiles(
    user_id: UserId,
    service: ConsumerOutputService,
) -> list[ConsumerOutputProfile]:
    """List current output profiles owned by the authenticated account."""

    return list(service.list_profiles(user_id))


@router.get("/consumer-output/profiles/{profile_id}", response_model=ConsumerOutputProfile)
def get_consumer_output_profile(
    profile_id: str,
    user_id: UserId,
    service: ConsumerOutputService,
) -> ConsumerOutputProfile:
    """Read one owner-scoped output profile."""

    try:
        return service.get_profile(user_id, profile_id)
    except ConsumerOutputNotFoundError as exc:
        _raise_consumer_output_error(exc)


@router.post("/consumer-output/feedback", response_model=ConsumerOutputFeedback)
def create_consumer_output_feedback(
    request: ConsumerOutputFeedbackInput,
    user_id: UserId,
    service: ConsumerOutputService,
) -> ConsumerOutputFeedback:
    """Store one voluntary compatibility report against an exact profile."""

    try:
        return service.create_feedback(user_id, request)
    except (ConsumerOutputConflictError, ConsumerOutputNotFoundError) as exc:
        _raise_consumer_output_error(exc)


@router.get("/consumer-output/feedback", response_model=list[ConsumerOutputFeedback])
def list_consumer_output_feedback(
    user_id: UserId,
    service: ConsumerOutputService,
) -> list[ConsumerOutputFeedback]:
    """List all retained reports, including negative and adverse reports."""

    return list(service.list_feedback(user_id))


@router.get("/consumer-output/feedback/{feedback_id}", response_model=ConsumerOutputFeedback)
def get_consumer_output_feedback(
    feedback_id: str,
    user_id: UserId,
    service: ConsumerOutputService,
) -> ConsumerOutputFeedback:
    """Read one owner-scoped report and its correction history."""

    try:
        return service.get_feedback(user_id, feedback_id)
    except ConsumerOutputNotFoundError as exc:
        _raise_consumer_output_error(exc)


@router.post(
    "/consumer-output/feedback/{feedback_id}/corrections",
    response_model=ConsumerOutputFeedback,
)
def correct_consumer_output_feedback(
    feedback_id: str,
    request: ConsumerOutputFeedbackCorrection,
    user_id: UserId,
    service: ConsumerOutputService,
) -> ConsumerOutputFeedback:
    """Append an optimistic correction without hiding the prior report."""

    try:
        return service.correct_feedback(user_id, feedback_id, request)
    except (ConsumerOutputConflictError, ConsumerOutputNotFoundError) as exc:
        _raise_consumer_output_error(exc)


@router.delete(
    "/consumer-output/feedback/{feedback_id}",
    response_model=ConsumerOutputFeedbackDeletion,
)
def delete_consumer_output_feedback(
    feedback_id: str,
    request: ConsumerOutputFeedbackDelete,
    user_id: UserId,
    service: ConsumerOutputService,
) -> ConsumerOutputFeedbackDeletion:
    """Erase report content while retaining only value-free deletion evidence."""

    try:
        return service.delete_feedback(user_id, feedback_id, request)
    except (ConsumerOutputConflictError, ConsumerOutputNotFoundError) as exc:
        _raise_consumer_output_error(exc)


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
