# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Context profile API
"""Authenticated transient context events, snapshots, and readiness inputs."""

from __future__ import annotations

import logging
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import get_rights_store, require_processing_allowed
from fluctara.context.contracts import (
    ContextClearResult,
    ContextEvent,
    ContextEventCreate,
    ContextSnapshot,
    ReadinessInputRequest,
    ReadinessInputs,
)
from fluctara.context.policy import (
    CONTEXT_SCHEMA_VERSION,
    context_policies,
    required_purposes,
)
from fluctara.context.store import (
    ContextConflictError,
    ContextNotFoundError,
    ContextPolicyError,
    ContextProfileStore,
)
from fluctara.db.deps import Session, get_db
from fluctara.db.field_seal import EncryptionKeyUnavailable
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION, ProcessingAction
from fluctara.privacy.rights import RightsJobStore

router = APIRouter(prefix="/api/v1/context-profile", tags=["context-profile"])
logger = logging.getLogger(__name__)

UserId = Annotated[str, Depends(get_current_user_id)]
Database = Annotated[Session, Depends(get_db)]
RightsStore = Annotated[RightsJobStore, Depends(get_rights_store)]


def _store(db: Database) -> ContextProfileStore:
    return ContextProfileStore(db)


ContextStore = Annotated[ContextProfileStore, Depends(_store)]


ContextStoreError = ContextNotFoundError | ContextConflictError | ContextPolicyError


CONTEXT_PROFILES_UNAVAILABLE = (
    "Context profiles are temporarily unavailable. Please try again later."
)
"""Caller text when the store cannot run because the server lacks its encryption key."""


def _raise_store_error(exc: ContextStoreError) -> NoReturn:
    """Translate domain failures into stable HTTP status codes."""

    if isinstance(exc, EncryptionKeyUnavailable):
        # Server setup, not caller input: log it and answer a fixed sentence.
        logger.warning("context profiles unavailable: %s", exc)
        raise HTTPException(503, CONTEXT_PROFILES_UNAVAILABLE) from None
    if isinstance(exc, ContextNotFoundError):
        status_code = 404
    elif isinstance(exc, ContextConflictError):
        status_code = 409
    else:
        status_code = 422
    raise HTTPException(status_code, str(exc)) from None


def _require_purposes(
    user_id: str,
    purposes: tuple[str, ...],
    action: ProcessingAction,
    rights: RightsJobStore,
) -> None:
    """Apply the rights authority to every purpose represented by the event."""

    for purpose in purposes:
        require_processing_allowed(user_id, purpose, action, rights)


@router.get("/schema")
def context_schema() -> dict[str, object]:
    """Return the value-free executable field, purpose, and TTL projection."""

    fields = [
        {
            "field_id": policy.id,
            "path": policy.path,
            "purpose_id": policy.purpose_id,
            "sources": sorted(policy.sources),
            "qualities": sorted(policy.qualities),
            "max_freshness_minutes": policy.max_freshness_minutes,
            "required_for_readiness": policy.required_for_readiness,
        }
        for policy in context_policies().values()
    ]
    return {
        "schema_version": CONTEXT_SCHEMA_VERSION,
        "notice_version": PURPOSE_REGISTRY_VERSION,
        "fields": fields,
        "readiness_score": None,
    }


@router.post("/events", response_model=ContextEvent, status_code=201)
def append_context_event(
    request: ContextEventCreate,
    user_id: UserId,
    store: ContextStore,
    rights: RightsStore,
) -> ContextEvent:
    """Append an encrypted event after every field-purpose gate passes."""

    try:
        purposes = required_purposes({field.field_id for field in request.fields})
    except ValueError as exc:
        _raise_store_error(ContextPolicyError(str(exc)))
    _require_purposes(user_id, purposes, ProcessingAction.COLLECT, rights)
    try:
        return store.append(user_id, request)
    except (ContextConflictError, ContextPolicyError) as exc:
        _raise_store_error(exc)


@router.get("/events", response_model=list[ContextEvent])
def list_context_events(
    user_id: UserId,
    store: ContextStore,
    rights: RightsStore,
) -> tuple[ContextEvent, ...]:
    """Return the owner's still-live encrypted-event history."""

    try:
        purposes = store.active_purposes(user_id)
        _require_purposes(user_id, purposes, ProcessingAction.USE, rights)
        return store.events(user_id)
    except ContextNotFoundError as exc:
        _raise_store_error(exc)


@router.get("/snapshot", response_model=ContextSnapshot)
def context_snapshot(
    user_id: UserId,
    store: ContextStore,
    rights: RightsStore,
) -> ContextSnapshot:
    """Return live fields while making stale and missing inputs explicit."""

    try:
        purposes = store.active_purposes(user_id)
        _require_purposes(user_id, purposes, ProcessingAction.USE, rights)
        return store.snapshot(user_id)
    except ContextNotFoundError as exc:
        _raise_store_error(exc)


@router.post("/readiness-inputs", response_model=ReadinessInputs)
def readiness_inputs(
    request: ReadinessInputRequest,
    user_id: UserId,
    store: ContextStore,
    rights: RightsStore,
) -> ReadinessInputs:
    """Explain exact live inputs without an opaque readiness or health score."""

    try:
        purposes = store.active_purposes(user_id)
        _require_purposes(user_id, purposes, ProcessingAction.USE, rights)
        return store.readiness(user_id, request)
    except (ContextConflictError, ContextNotFoundError) as exc:
        _raise_store_error(exc)


@router.delete("", response_model=ContextClearResult)
def clear_context(user_id: UserId, store: ContextStore) -> ContextClearResult:
    """Let the authenticated owner delete all transient context immediately."""

    return store.clear(user_id)
