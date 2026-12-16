# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — N-of-1 Experiment Studio API
"""Authenticated owner-scoped general self-tracking study routes.

Observations, deviations and what the account holder writes about an adverse event or a stop
are typed health self-reports, kept only while ``PUR-BIOMETRIC`` allows collection: a write
reserves the account, then checks the choice, then stores. Without the choice a manual stop or
an adverse event at the stop threshold still stops the study and keeps only a fixed sentence,
and reads leave the health records out (:mod:`fluctara.experiments.health_records`).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.experiment_studio_blinded import router as blinded_router
from fluctara.api.v1.experiment_studio_lsl_profiles import router as lsl_profiles_router
from fluctara.api.v1.privacy import biometric_choice_given, require_biometric_choice
from fluctara.contracts.self_tracking_results import (
    AssignmentEligibility,
    PeriodObservationCreate,
    StudyAnalysisV2,
    StudyEventCreate,
    StudyExport,
    StudySnapshot,
)
from fluctara.contracts.self_tracking_study import StudyCreate, StudyStatus
from fluctara.db.deps import Session, get_db
from fluctara.experiments.assignment import build_blinded_protocol, build_protocol
from fluctara.experiments.eligibility import (
    StudyEligibilityError,
    current_veto_reasons,
    resolve_outcome,
    resolve_programme,
)
from fluctara.experiments.persistence import StudyConflictError, StudyNotFoundError
from fluctara.experiments.store import SelfTrackingStudyStore
from fluctara.outcomes.registry import (
    OutcomeRegistry,
    OutcomeRegistryIntegrityError,
    OutcomeRegistryNotFoundError,
)
from fluctara.programmes.store import ProgrammeConflictError, ProgrammeNotFoundError, ProgrammeStore
from fluctara.qualification.registry import (
    QualificationConflictError,
    QualificationNotFoundError,
    QualificationRegistry,
)

router = APIRouter(prefix="/api/v1/self-tracking-studies", tags=["experiment-studio"])
router.include_router(lsl_profiles_router)
router.include_router(blinded_router)

UserId = Annotated[str, Depends(get_current_user_id)]
Db = Annotated[Session, Depends(get_db)]


def _raise_error(exc: Exception) -> NoReturn:
    if isinstance(exc, StudyNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from None
    if isinstance(exc, StudyConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    if isinstance(
        exc,
        (
            StudyEligibilityError,
            ProgrammeNotFoundError,
            QualificationNotFoundError,
            OutcomeRegistryNotFoundError,
        ),
    ):
        raise HTTPException(status_code=422, detail="Selected study input is not eligible") from exc
    if isinstance(exc, OutcomeRegistryIntegrityError):
        detail = "Outcome registry integrity unavailable"
    elif isinstance(exc, ProgrammeConflictError):
        detail = "Programme integrity unavailable"
    else:
        detail = "Qualification integrity unavailable"
    raise HTTPException(status_code=503, detail=detail) from exc


def _services(
    db: Session,
) -> tuple[SelfTrackingStudyStore, ProgrammeStore, QualificationRegistry, OutcomeRegistry]:
    return (
        SelfTrackingStudyStore(db),
        ProgrammeStore(db),
        QualificationRegistry(db),
        OutcomeRegistry(db),
    )


@router.post("", response_model=StudySnapshot, status_code=201)
def create_study(request: StudyCreate, user_id: UserId, db: Db) -> StudySnapshot:
    """Validate inputs and freeze a personal study immediately.

    An open-label study compares two programmes on a reproducible schedule. A double-blind
    study plays its audio preset as an active arm and a matched sham, its allocation drawn
    now, sealed, and committed to in the protocol.
    """

    studies, programmes, qualifications, outcomes = _services(db)
    study_id = f"study-{uuid.uuid4().hex}"
    try:
        if request.programme_a is None or request.programme_b is None:
            outcome = resolve_outcome(
                user_id, request.outcome_registry_id, request.primary_outcome_id, outcomes
            )
            blinded, allocation = build_blinded_protocol(
                study_id=study_id,
                request=request,
                outcome_registry=outcome,
                created_at=datetime.now(UTC),
            )
            return studies.create(user_id, blinded, allocation)
        programme_a = resolve_programme(user_id, request.programme_a, programmes, qualifications)
        programme_b = resolve_programme(user_id, request.programme_b, programmes, qualifications)
        outcome = resolve_outcome(
            user_id,
            request.outcome_registry_id,
            request.primary_outcome_id,
            outcomes,
        )
        protocol = build_protocol(
            study_id=study_id,
            request=request,
            programme_a=programme_a,
            programme_b=programme_b,
            outcome_registry=outcome,
            created_at=datetime.now(UTC),
        )
        return studies.create(user_id, protocol)
    except (
        StudyConflictError,
        StudyEligibilityError,
        ProgrammeConflictError,
        ProgrammeNotFoundError,
        QualificationConflictError,
        QualificationNotFoundError,
        OutcomeRegistryIntegrityError,
        OutcomeRegistryNotFoundError,
    ) as exc:
        _raise_error(exc)


@router.get("", response_model=list[StudySnapshot])
def list_studies(user_id: UserId, db: Db) -> list[StudySnapshot]:
    """List only the authenticated owner's studies, health records only with the choice."""

    allowed = biometric_choice_given(user_id)
    return list(SelfTrackingStudyStore(db).list(user_id, include_health=allowed))


@router.get("/{study_id}", response_model=StudySnapshot)
def get_study(study_id: str, user_id: UserId, db: Db) -> StudySnapshot:
    """Read one owner-scoped study snapshot, health records only with the choice."""

    try:
        allowed = biometric_choice_given(user_id)
        return SelfTrackingStudyStore(db).get(user_id, study_id, include_health=allowed)
    except StudyNotFoundError as exc:
        _raise_error(exc)


@router.get("/{study_id}/next-assignment", response_model=AssignmentEligibility)
def next_assignment(study_id: str, user_id: UserId, db: Db) -> AssignmentEligibility:
    """Re-check current safety state before revealing the next assignment."""

    studies, programmes, qualifications, _ = _services(db)
    try:
        snapshot = studies.get(user_id, study_id)
        reasons = current_veto_reasons(
            user_id,
            snapshot.protocol,
            programmes,
            qualifications,
        )
        if reasons:
            studies.stop_for_safety(user_id, study_id, reasons)
            return AssignmentEligibility(
                eligible=False,
                period=None,
                veto_reasons=reasons,
                safety_checked_at=datetime.now(UTC),
            )
        period = studies.next_period(user_id, study_id)
        inactive = snapshot.status is not StudyStatus.ACTIVE or period is None
        return AssignmentEligibility(
            eligible=not inactive,
            period=None if inactive else period,
            veto_reasons=(f"Study is {snapshot.status.value}.",) if inactive else (),
            safety_checked_at=datetime.now(UTC),
        )
    except StudyNotFoundError as exc:
        _raise_error(exc)


@router.post("/{study_id}/periods/{period_index}/observation", response_model=StudySnapshot)
def record_observation(
    study_id: str,
    period_index: int,
    request: PeriodObservationCreate,
    user_id: UserId,
    db: Db,
) -> StudySnapshot:
    """Freeze one observed value or explicit missingness state under the biometric choice."""

    studies, programmes, qualifications, _ = _services(db)
    studies.reserve_subject(user_id)
    require_biometric_choice(user_id)
    try:
        snapshot = studies.get(user_id, study_id)
        reasons = current_veto_reasons(user_id, snapshot.protocol, programmes, qualifications)
        if reasons:
            studies.stop_for_safety(user_id, study_id, reasons)
            raise StudyConflictError("current safety state vetoes further assignments")
        return studies.record_observation(user_id, study_id, period_index, request)
    except (StudyConflictError, StudyNotFoundError) as exc:
        _raise_error(exc)


@router.post("/{study_id}/events", response_model=StudySnapshot, status_code=201)
def add_event(
    study_id: str,
    request: StudyEventCreate,
    user_id: UserId,
    db: Db,
) -> StudySnapshot:
    """Append a deviation, adverse event, or explicit participant stop.

    Without the biometric choice only a stop is accepted, kept as its fixed sentence.
    """

    studies = SelfTrackingStudyStore(db)
    studies.reserve_subject(user_id)
    try:
        allowed = biometric_choice_given(user_id)
        if not allowed and not studies.stops_study(user_id, study_id, request):
            require_biometric_choice(user_id)
        return studies.add_event(user_id, study_id, request, keep_text=allowed)
    except (StudyConflictError, StudyNotFoundError) as exc:
        _raise_error(exc)


@router.get("/{study_id}/analysis", response_model=StudyAnalysisV2)
def get_analysis(study_id: str, user_id: UserId, db: Db) -> StudyAnalysisV2:
    """Return the frozen within-person descriptive analysis of the observations it may read."""

    try:
        allowed = biometric_choice_given(user_id)
        return SelfTrackingStudyStore(db).analysis(user_id, study_id, include_health=allowed)
    except StudyNotFoundError as exc:
        _raise_error(exc)


@router.get("/{study_id}/export", response_model=StudyExport)
def export_study(study_id: str, user_id: UserId, db: Db) -> StudyExport:
    """Export the content-addressed personal study record the caller may read."""

    try:
        allowed = biometric_choice_given(user_id)
        return SelfTrackingStudyStore(db).export(user_id, study_id, include_health=allowed)
    except StudyNotFoundError as exc:
        _raise_error(exc)
