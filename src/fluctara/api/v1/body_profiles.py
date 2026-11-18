# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body and sensory profile API
"""Authenticated Body and Sensory Profile revision and disclosure API."""

from __future__ import annotations

import logging
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import get_rights_store, require_processing_allowed
from fluctara.db.deps import Session, get_db
from fluctara.db.field_seal import EncryptionKeyUnavailable
from fluctara.privacy.registry import ProcessingAction
from fluctara.privacy.rights import RightsJobStore
from fluctara.profiles.contracts import (
    ProfileAuditEvent,
    ProfileRevision,
    ProfileRevisionCreate,
    SelectiveProfileResponse,
)
from fluctara.profiles.policy import PROFILE_SCHEMA_VERSION, field_available, field_policies
from fluctara.profiles.store import (
    BodyProfileStore,
    ProfileConflictError,
    ProfileNotFoundError,
    ProfilePolicyError,
)

router = APIRouter(prefix="/api/v1/body-profile", tags=["body-profile"])
logger = logging.getLogger(__name__)

UserId = Annotated[str, Depends(get_current_user_id)]
Database = Annotated[Session, Depends(get_db)]
RightsStore = Annotated[RightsJobStore, Depends(get_rights_store)]


def _store(db: Database) -> BodyProfileStore:
    return BodyProfileStore(db)


ProfileStore = Annotated[BodyProfileStore, Depends(_store)]


ProfileStoreError = ProfileNotFoundError | ProfileConflictError | ProfilePolicyError


BODY_PROFILES_UNAVAILABLE = "Body profiles are temporarily unavailable. Please try again later."
"""Caller text when the store cannot run because the server lacks its encryption key."""


def _raise_store_error(exc: ProfileStoreError) -> NoReturn:
    if isinstance(exc, EncryptionKeyUnavailable):
        # Server setup, not caller input: log it and answer a fixed sentence.
        logger.warning("body profiles unavailable: %s", exc)
        raise HTTPException(503, BODY_PROFILES_UNAVAILABLE) from None
    if isinstance(exc, ProfileNotFoundError):
        status_code = 404
    elif isinstance(exc, ProfileConflictError):
        status_code = 409
    else:
        status_code = 422
    raise HTTPException(status_code, str(exc)) from None


@router.get("/schema")
def profile_schema() -> dict[str, object]:
    """Return the value-free executable field and schema projection."""

    fields = [
        {
            "field_id": policy.id,
            "path": policy.path,
            "purpose_id": policy.purpose_id,
            "provenance": sorted(policy.provenances),
            "confidence": sorted(policy.confidences),
            "max_freshness_hours": policy.max_freshness_hours,
            "available": field_available(policy),
            "category": policy.category,
            "explanation": policy.explanation,
            "minimisation": policy.minimisation,
            "allowed_values": list(policy.allowed_values),
        }
        for policy in field_policies().values()
    ]
    return {"schema_version": PROFILE_SCHEMA_VERSION, "fields": fields}


@router.post("/revisions", response_model=ProfileRevision, status_code=201)
def append_revision(
    request: ProfileRevisionCreate,
    user_id: UserId,
    store: ProfileStore,
    rights: RightsStore,
) -> ProfileRevision:
    """Append an encrypted snapshot after exact purpose authorisation."""

    require_processing_allowed(user_id, request.purpose_id, ProcessingAction.COLLECT, rights)
    try:
        return store.append(user_id, request)
    except (ProfileConflictError, ProfilePolicyError) as exc:
        _raise_store_error(exc)


@router.get("/disclosure", response_model=SelectiveProfileResponse)
def disclose_profile(
    user_id: UserId,
    store: ProfileStore,
    rights: RightsStore,
    purpose_id: str = Query(min_length=1, max_length=64),
) -> SelectiveProfileResponse:
    """Return only unexpired fields authorised for the requested purpose."""

    require_processing_allowed(user_id, purpose_id, ProcessingAction.USE, rights)
    try:
        return store.disclose(user_id, purpose_id)
    except ProfileNotFoundError as exc:
        _raise_store_error(exc)


@router.get("/audit", response_model=list[ProfileAuditEvent])
def profile_audit(user_id: UserId, store: ProfileStore) -> tuple[ProfileAuditEvent, ...]:
    """Return the caller's value-free append-only revision trail."""

    return store.audit(user_id)
