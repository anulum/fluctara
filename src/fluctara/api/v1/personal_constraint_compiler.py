# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal Constraint Compiler API
"""Authenticated orchestration over owner-scoped profile and runtime evidence."""

from __future__ import annotations

from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import get_rights_store, require_processing_allowed
from fluctara.context.contracts import ReadinessInputRequest
from fluctara.context.store import (
    ContextConflictError,
    ContextNotFoundError,
    ContextProfileStore,
)
from fluctara.db.deps import Session, get_db
from fluctara.devices.capability import CapabilityDiscoveryService, CapabilityNotFoundError
from fluctara.personalization.constraint_compiler import (
    PersonalConstraintCompilationError,
    compile_personal_constraints,
)
from fluctara.personalization.constraint_contracts import (
    PersonalConstraintCommand,
    PersonalConstraintInput,
    PersonalConstraintResult,
)
from fluctara.privacy.registry import ProcessingAction
from fluctara.privacy.rights import RightsJobStore
from fluctara.profiles.store import BodyProfileStore, ProfileNotFoundError
from fluctara.programmes.store import ProgrammeNotFoundError, ProgrammeStore
from fluctara.qualification.registry import QualificationNotFoundError, QualificationRegistry

router = APIRouter(prefix="/api/v1/personalization", tags=["personalization"])

UserId = Annotated[str, Depends(get_current_user_id)]
Database = Annotated[Session, Depends(get_db)]
RightsStore = Annotated[RightsJobStore, Depends(get_rights_store)]


def _not_found(exc: Exception) -> NoReturn:
    raise HTTPException(status_code=404, detail=str(exc)) from None


@router.post("/constraint-compile", response_model=PersonalConstraintResult)
def compile_constraints(
    command: PersonalConstraintCommand,
    user_id: UserId,
    db: Database,
    rights: RightsStore,
) -> PersonalConstraintResult:
    """Load exact owner data and emit constraints without performing physical output."""

    profile_store = BodyProfileStore(db)
    context_store = ContextProfileStore(db)
    programme_store = ProgrammeStore(db)
    capability_service = CapabilityDiscoveryService(db)
    qualification_registry = QualificationRegistry(db)
    require_processing_allowed(
        user_id,
        "PUR-PERSONALISE",
        ProcessingAction.USE,
        rights,
    )
    try:
        profile = profile_store.disclose(user_id, "PUR-PERSONALISE")
        if profile.revision != command.expected_profile_revision:
            raise HTTPException(
                status_code=409,
                detail=(
                    "requested profile revision "
                    f"{command.expected_profile_revision}, current revision is {profile.revision}"
                ),
            )
        purposes = context_store.active_purposes(user_id)
        for purpose in purposes:
            require_processing_allowed(user_id, purpose, ProcessingAction.USE, rights)
        readiness = context_store.readiness(
            user_id,
            ReadinessInputRequest(
                context_revision=command.context_revision,
                user_stop_active=command.user_stop_active,
                contraindication_refs=command.contraindication_refs,
            ),
        )
        programme = programme_store.get_version(
            user_id,
            command.programme_id,
            command.programme_version,
        )
        capability = capability_service.get_descriptor(user_id, command.device_id)
        qualification_ids = tuple(
            sorted({candidate.qualification_id for candidate in command.candidates})
        )
        qualifications = tuple(
            qualification_registry.get_claim(user_id, qualification_id)
            for qualification_id in qualification_ids
        )
    except (
        ProfileNotFoundError,
        ContextNotFoundError,
        ProgrammeNotFoundError,
        CapabilityNotFoundError,
        QualificationNotFoundError,
    ) as exc:
        _not_found(exc)
    except ContextConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None

    try:
        return compile_personal_constraints(
            PersonalConstraintInput(
                programme=programme,
                profile=profile,
                readiness=readiness,
                capability=capability,
                qualifications=qualifications,
                compile_at=command.compile_at,
                candidates=command.candidates,
                requested_environment_bed=command.requested_environment_bed,
            )
        )
    except PersonalConstraintCompilationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": str(exc)},
        ) from None
