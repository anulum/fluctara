# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measure Qualification API
"""Authenticated reads and operator-only V3 measure-qualification mutations."""

from __future__ import annotations

from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query

from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.api.v1.measure_qualification_thermal_biochem import (
    router as thermal_biochem_router,
)
from fluctara.contracts.measure_qualification import (
    MeasureQualificationCreate,
    MeasureQualificationEvidenceAppend,
    MeasureQualificationRevision,
    StageEvidenceTemplate,
    StageTransitionRequest,
    stage_evidence_templates,
)
from fluctara.db.deps import Session, get_db
from fluctara.qualification.measure_pipeline import (
    MeasureQualificationConflictError,
    MeasureQualificationIntegrityError,
    MeasureQualificationNotFoundError,
    MeasureQualificationPipeline,
    MeasureQualificationTransitionError,
)

router = APIRouter(
    prefix="/api/v1/measure-qualifications",
    tags=["measure-qualifications"],
)
router.include_router(thermal_biochem_router)


def _pipeline(db: Session = Depends(get_db)) -> MeasureQualificationPipeline:
    return MeasureQualificationPipeline(db)


UserId = Annotated[str, Depends(get_current_user_id)]
OperatorId = Annotated[str, Depends(require_operator)]
Pipeline = Annotated[MeasureQualificationPipeline, Depends(_pipeline)]

PipelineError = (
    MeasureQualificationNotFoundError
    | MeasureQualificationConflictError
    | MeasureQualificationTransitionError
    | MeasureQualificationIntegrityError
)


def _raise_pipeline_error(exc: PipelineError) -> NoReturn:
    if isinstance(exc, MeasureQualificationNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from None
    if isinstance(exc, MeasureQualificationConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    if isinstance(exc, MeasureQualificationTransitionError):
        raise HTTPException(status_code=422, detail=str(exc)) from None
    raise HTTPException(
        status_code=503,
        detail="Measure qualification integrity check failed",
    ) from exc


@router.get("/templates", response_model=list[StageEvidenceTemplate])
def list_stage_templates(_user_id: UserId) -> tuple[StageEvidenceTemplate, ...]:
    """Return the complete independent-stage evidence responsibilities."""

    return stage_evidence_templates()


@router.post("", response_model=MeasureQualificationRevision, status_code=201)
def create_measure_qualification(
    request: MeasureQualificationCreate,
    operator_id: OperatorId,
    pipeline: Pipeline,
) -> MeasureQualificationRevision:
    """Create revision one against the operator's exact base qualification."""

    try:
        return pipeline.create(operator_id, operator_id, request)
    except (
        MeasureQualificationNotFoundError,
        MeasureQualificationConflictError,
        MeasureQualificationTransitionError,
        MeasureQualificationIntegrityError,
    ) as exc:
        _raise_pipeline_error(exc)


@router.get("", response_model=list[MeasureQualificationRevision])
def list_measure_qualifications(
    user_id: UserId,
    pipeline: Pipeline,
    qualification_id: Annotated[str | None, Query(max_length=128)] = None,
    context_of_use: Annotated[str | None, Query(max_length=512)] = None,
) -> tuple[MeasureQualificationRevision, ...]:
    """List latest owner-scoped revisions with exact optional filters."""

    try:
        return pipeline.list(
            user_id,
            qualification_id=qualification_id,
            context_of_use=context_of_use,
        )
    except MeasureQualificationIntegrityError as exc:
        _raise_pipeline_error(exc)


@router.get(
    "/{measure_qualification_id}",
    response_model=MeasureQualificationRevision,
)
def get_measure_qualification(
    measure_qualification_id: str,
    user_id: UserId,
    pipeline: Pipeline,
) -> MeasureQualificationRevision:
    """Read one latest verified owner-scoped revision."""

    try:
        return pipeline.get(user_id, measure_qualification_id)
    except (MeasureQualificationNotFoundError, MeasureQualificationIntegrityError) as exc:
        _raise_pipeline_error(exc)


@router.get(
    "/{measure_qualification_id}/history",
    response_model=list[MeasureQualificationRevision],
)
def get_measure_qualification_history(
    measure_qualification_id: str,
    user_id: UserId,
    pipeline: Pipeline,
) -> tuple[MeasureQualificationRevision, ...]:
    """Return the complete immutable predecessor-linked history."""

    try:
        return pipeline.history(user_id, measure_qualification_id)
    except (MeasureQualificationNotFoundError, MeasureQualificationIntegrityError) as exc:
        _raise_pipeline_error(exc)


@router.get("/{measure_qualification_id}/integrity")
def verify_measure_qualification(
    measure_qualification_id: str,
    user_id: UserId,
    pipeline: Pipeline,
) -> dict[str, bool]:
    """Verify canonical digests and predecessor links without mutating history."""

    try:
        return {"valid": pipeline.verify(user_id, measure_qualification_id)}
    except (MeasureQualificationNotFoundError, MeasureQualificationIntegrityError) as exc:
        _raise_pipeline_error(exc)


@router.post(
    "/{measure_qualification_id}/evidence",
    response_model=MeasureQualificationRevision,
)
def append_measure_qualification_evidence(
    measure_qualification_id: str,
    request: MeasureQualificationEvidenceAppend,
    operator_id: OperatorId,
    pipeline: Pipeline,
) -> MeasureQualificationRevision:
    """Append immutable evidence and eligible reviews in a new revision."""

    try:
        return pipeline.append_evidence(
            operator_id,
            operator_id,
            measure_qualification_id,
            request,
        )
    except (
        MeasureQualificationNotFoundError,
        MeasureQualificationConflictError,
        MeasureQualificationTransitionError,
        MeasureQualificationIntegrityError,
    ) as exc:
        _raise_pipeline_error(exc)


@router.post(
    "/{measure_qualification_id}/transitions",
    response_model=MeasureQualificationRevision,
)
def transition_measure_qualification_stage(
    measure_qualification_id: str,
    request: StageTransitionRequest,
    operator_id: OperatorId,
    pipeline: Pipeline,
) -> MeasureQualificationRevision:
    """Apply one evidence-bound transition to exactly one independent stage."""

    try:
        return pipeline.transition(
            operator_id,
            operator_id,
            measure_qualification_id,
            request,
        )
    except (
        MeasureQualificationNotFoundError,
        MeasureQualificationConflictError,
        MeasureQualificationTransitionError,
        MeasureQualificationIntegrityError,
    ) as exc:
        _raise_pipeline_error(exc)
