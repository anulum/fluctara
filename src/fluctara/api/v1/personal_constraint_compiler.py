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

from fastapi import APIRouter, Depends, HTTPException, Query

from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.api.v1.privacy import get_rights_store, require_processing_allowed
from fluctara.context.contracts import ReadinessInputRequest
from fluctara.context.store import (
    ContextConflictError,
    ContextNotFoundError,
    ContextProfileStore,
)
from fluctara.db.deps import Session, get_db
from fluctara.devices.capability import CapabilityDiscoveryService, CapabilityNotFoundError
from fluctara.personalization.constraint_candidate_store import (
    ConstraintCandidateBindingError,
    ConstraintCandidateConflictError,
    ConstraintCandidateNotFoundError,
    ConstraintCandidateStore,
)
from fluctara.personalization.constraint_compiler import (
    PersonalConstraintCompilationError,
    compile_personal_constraints,
)
from fluctara.personalization.constraint_contracts import (
    ConstraintCandidateRegistration,
    ConstraintCandidateSummary,
    PersonalConstraintCommand,
    PersonalConstraintInput,
    PersonalConstraintResult,
    RegisteredPersonalConstraintCommand,
)
from fluctara.personalization.substitution_atlas import load_accessibility_substitution_atlas_v2
from fluctara.privacy.registry import ProcessingAction
from fluctara.privacy.rights import RightsJobStore
from fluctara.profiles.store import BodyProfileStore, ProfileNotFoundError
from fluctara.programmes.store import ProgrammeNotFoundError, ProgrammeStore
from fluctara.qualification.registry import QualificationNotFoundError, QualificationRegistry

router = APIRouter(prefix="/api/v1/personalization", tags=["personalization"])

UserId = Annotated[str, Depends(get_current_user_id)]
OperatorId = Annotated[str, Depends(require_operator)]
Database = Annotated[Session, Depends(get_db)]
RightsStore = Annotated[RightsJobStore, Depends(get_rights_store)]


def _not_found(
    exc: ConstraintCandidateNotFoundError
    | ProfileNotFoundError
    | ContextNotFoundError
    | ProgrammeNotFoundError
    | CapabilityNotFoundError
    | QualificationNotFoundError,
) -> NoReturn:
    raise HTTPException(status_code=404, detail=str(exc)) from None


@router.post("/constraint-compile", response_model=PersonalConstraintResult)
def compile_constraints(
    command: PersonalConstraintCommand,
    user_id: UserId,
    db: Database,
    rights: RightsStore,
) -> PersonalConstraintResult:
    """Load exact owner data and emit constraints without performing physical output."""
    return _compile_constraints(command, user_id, db, rights)


@router.post(
    "/constraint-candidates",
    response_model=ConstraintCandidateSummary,
    status_code=201,
)
def register_constraint_candidate(
    request: ConstraintCandidateRegistration,
    operator_id: OperatorId,
    db: Database,
) -> ConstraintCandidateSummary:
    """Register one immutable candidate in the operator's owner scope."""
    try:
        return ConstraintCandidateStore(db).register(operator_id, request)
    except ConstraintCandidateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except ConstraintCandidateBindingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/constraint-candidates", response_model=list[ConstraintCandidateSummary])
def list_constraint_candidates(
    user_id: UserId,
    db: Database,
    programme_id: Annotated[str | None, Query(max_length=128)] = None,
    programme_version: Annotated[str | None, Query(max_length=128)] = None,
) -> list[ConstraintCandidateSummary]:
    """List package-free compiler candidates for the authenticated owner."""
    return list(
        ConstraintCandidateStore(db).list_summaries(
            user_id,
            programme_id=programme_id,
            programme_version=programme_version,
        )
    )


@router.post("/constraint-compile/registered", response_model=PersonalConstraintResult)
def compile_registered_constraints(
    command: RegisteredPersonalConstraintCommand,
    user_id: UserId,
    db: Database,
    rights: RightsStore,
) -> PersonalConstraintResult:
    """Compile server-held candidates named only by authenticated identities."""
    try:
        candidates = ConstraintCandidateStore(db).load_candidates(
            user_id,
            command.candidate_ids,
        )
    except ConstraintCandidateNotFoundError as exc:
        _not_found(exc)
    hydrated = PersonalConstraintCommand(
        programme_id=command.programme_id,
        programme_version=command.programme_version,
        expected_profile_revision=command.expected_profile_revision,
        context_revision=command.context_revision,
        device_id=command.device_id,
        compile_at=command.compile_at,
        user_stop_active=command.user_stop_active,
        contraindication_refs=command.contraindication_refs,
        candidates=candidates,
        requested_environment_bed=command.requested_environment_bed,
    )
    return _compile_constraints(hydrated, user_id, db, rights)


def _compile_constraints(
    command: PersonalConstraintCommand,
    user_id: str,
    db: Session,
    rights: RightsJobStore,
) -> PersonalConstraintResult:
    """Resolve owner authorities and run the deterministic pure compiler."""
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
                substitution_atlas=load_accessibility_substitution_atlas_v2(),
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
