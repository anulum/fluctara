# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — User sovereignty API
"""Authenticated inspection, selective deletion, and portable export API."""

from __future__ import annotations

import logging
import re
import uuid
from typing import Annotated, Any, Literal, NoReturn, Self

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import (
    get_rights_coordinator,
    get_rights_store,
    run_owned_job,
)
from fluctara.context.contracts import ContextFieldDeletionRequest
from fluctara.context.store import (
    ContextConflictError,
    ContextNotFoundError,
    ContextPolicyError,
    ContextProfileStore,
)
from fluctara.db.deps import Session, get_db
from fluctara.db.field_seal import EncryptionKeyUnavailable, PHISealKeyUnset
from fluctara.privacy.rights import RightsCoordinator, RightsJobStore, RightsOperation
from fluctara.privacy.sovereignty import personal_profile_export, render_human_export
from fluctara.profiles.contracts import ProfileFieldDeletionRequest
from fluctara.profiles.store import (
    BodyProfileStore,
    ProfileConflictError,
    ProfileNotFoundError,
    ProfilePolicyError,
)

router = APIRouter(prefix="/api/v1/privacy/sovereignty", tags=["privacy-sovereignty"])
logger = logging.getLogger(__name__)

UserId = Annotated[str, Depends(get_current_user_id)]
Database = Annotated[Session, Depends(get_db)]
RightsStore = Annotated[RightsJobStore, Depends(get_rights_store)]
Coordinator = Annotated[RightsCoordinator, Depends(get_rights_coordinator)]
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class FieldDeletionRequest(BaseModel):
    """One-domain selective deletion request with optimistic revision binding."""

    model_config = ConfigDict(extra="forbid")

    domain: Literal["body_profile", "context_profile"]
    idempotency_key: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    )
    expected_revision: int = Field(ge=1)
    field_ids: tuple[str, ...] = Field(min_length=1, max_length=59)

    @field_validator("field_ids")
    @classmethod
    def unique_fields(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Reject duplicated or malformed field identifiers."""
        if len(values) != len(set(values)):
            raise ValueError("field_ids must be unique")
        if any(_IDENTIFIER.fullmatch(value) is None for value in values):
            raise ValueError("field_ids must be controlled identifiers")
        return tuple(sorted(values))

    @model_validator(mode="after")
    def domain_field_limit(self) -> Self:
        """Apply the tighter transient-context cardinality at the HTTP boundary."""
        if self.domain == "context_profile" and len(self.field_ids) > 16:
            raise ValueError("context_profile accepts at most 16 field_ids")
        return self


PRIVATE_PROFILES_UNAVAILABLE = (
    "Private profiles are temporarily unavailable. Please try again later."
)
"""Caller text when a store cannot run because the server lacks its encryption key."""

_DomainError = (
    EncryptionKeyUnavailable
    | PHISealKeyUnset
    | ProfileNotFoundError
    | ContextNotFoundError
    | ProfileConflictError
    | ContextConflictError
    | ProfilePolicyError
    | ContextPolicyError
)


def _raise_domain_error(exc: _DomainError) -> NoReturn:
    """Translate a profile or context store error into an HTTP refusal."""
    if isinstance(exc, (EncryptionKeyUnavailable, PHISealKeyUnset)):
        # Server setup, not caller input: log it and answer a fixed sentence.
        logger.warning("private profiles unavailable: %s", exc)
        raise HTTPException(503, PRIVATE_PROFILES_UNAVAILABLE) from None
    if isinstance(exc, (ProfileNotFoundError, ContextNotFoundError)):
        raise HTTPException(404, str(exc)) from None
    if isinstance(exc, (ProfileConflictError, ContextConflictError)):
        raise HTTPException(409, str(exc)) from None
    raise HTTPException(422, str(exc)) from None


@router.get("")
def inspect_sovereignty(
    user_id: UserId,
    db: Database,
    rights: RightsStore,
) -> dict[str, Any]:
    """Inspect the owner's values, sources, explanations, lineage, and limits."""
    try:
        exported = personal_profile_export(db, user_id)
    except (EncryptionKeyUnavailable, PHISealKeyUnset) as exc:
        _raise_domain_error(exc)
    return {
        **exported,
        "consent_decisions": rights.latest_grants(user_id),
        "operations": {
            "correct_profile": "/api/v1/body-profile/revisions",
            "delete_fields": "/api/v1/privacy/sovereignty/field-deletions",
            "machine_export": "/api/v1/privacy/sovereignty/export?format=machine",
            "human_export": "/api/v1/privacy/sovereignty/export?format=human",
            "withdraw_consent": "/api/v1/privacy/consent/withdraw/{purpose}",
            "delete_account": "/api/v1/privacy/data",
        },
    }


@router.post("/field-deletions")
def delete_fields(
    request: FieldDeletionRequest,
    user_id: UserId,
    db: Database,
) -> dict[str, Any]:
    """Redact selected owner values and return the compiler-reset consequence."""
    try:
        if request.domain == "body_profile":
            result: Any = BodyProfileStore(db).delete_fields(
                user_id,
                ProfileFieldDeletionRequest(
                    idempotency_key=request.idempotency_key,
                    expected_revision=request.expected_revision,
                    field_ids=request.field_ids,
                ),
            )
        else:
            result = ContextProfileStore(db).delete_fields(
                user_id,
                ContextFieldDeletionRequest(
                    idempotency_key=request.idempotency_key,
                    expected_revision=request.expected_revision,
                    field_ids=request.field_ids,
                ),
            )
    except (
        PHISealKeyUnset,
        ProfileNotFoundError,
        ProfileConflictError,
        ProfilePolicyError,
        ContextNotFoundError,
        ContextConflictError,
        ContextPolicyError,
    ) as exc:
        _raise_domain_error(exc)
    return {
        "deletion": result,
        "compiler_reset": {
            "required": True,
            "reason": "source_revision_changed",
            "consequence": (
                "Earlier compiler requests are stale and must be rebuilt from the new revision."
            ),
            "external_copy_boundary": (
                "Previously downloaded or delivered packages are not remotely retracted."
            ),
        },
    }


@router.get("/export", response_model=None)
def export_sovereignty(
    user_id: UserId,
    coordinator: Coordinator,
    format: Literal["machine", "human"] = Query("machine"),
    idempotency_key: str | None = Query(
        None,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    ),
) -> Any:
    """Return a receipt-bound machine JSON or human-readable plain-text export."""
    job = coordinator.create_job(
        user_id,
        RightsOperation.PORTABILITY,
        idempotency_key or f"sovereignty-{uuid.uuid4().hex}",
    )
    outcome = run_owned_job(user_id, job["job_id"], coordinator)
    if format == "machine":
        return {"job": job, **outcome}
    text = render_human_export(outcome["artifacts"], outcome["receipt"])
    return PlainTextResponse(
        text,
        headers={"Content-Disposition": 'attachment; filename="fluctara-personal-data.txt"'},
    )


__all__ = ["FieldDeletionRequest", "router"]
