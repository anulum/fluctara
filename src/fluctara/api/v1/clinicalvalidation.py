# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinicalvalidation
"""REST endpoints for clinical validation — ORM-backed.

Authorisation. A study is owned by the investigator who creates it. Every
study read/mutate (`GET /studies/{id}`, its analysis, participants and adverse
events, and enrolment) resolves the study through the owner column, so a caller
who does not own the study gets the same 404 a missing one gives — the study
table is neither enumerable nor readable across accounts (`GET /studies` and the
dashboard are scoped to the caller's own studies). Participants and adverse
events are owned by the enrolling/reporting investigator; `GET /participants/{id}`
and the participant-keyed writes (`record`/`adverse-events/report`) resolve
through that owner, so one account can neither read nor tamper with another's
participant records. Compliance is bound to its registrant via a per-study owner
marker: only the registrant may update, report on, or read the audit trail of a
study's compliance, and a second account cannot clobber an existing registration.
The pure calculators (effect-size/t-test/responder-rate/sample-size), the
randomisation catalogue and the instrument catalogue are stateless shared
reference surfaces and carry no per-user data.

Instruments. Listing, scoring and recorded assessments use the shared questionnaire
catalogue: an unknown instrument is 404, one Fluctara may not use is 403, answers that do
not fit it are 422 with the catalogue's own sentence, and a PHQ-9 with item 9 above zero
carries ``safety_flags`` and ``crisis_support`` whatever the total. Refusals never echo
the caller's identifiers.

Statistics. The calculators refuse with 422 and a fixed sentence the input they cannot
answer honestly (:mod:`fluctara.clinicalvalidation.statistics_inputs`): a group of fewer
than two values, groups or differences that do not vary, pairs that do not line up, a
responder threshold below one, and a sample size without a positive effect or with an
alpha or power outside (0, 1).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.clinicalvalidation.orm_studies import ORMValidationStudyStore
from fluctara.clinicalvalidation.statistics_inputs import StatisticsInputError
from fluctara.clinicalvalidation.suite import StatisticalAnalyzer
from fluctara.contracts.self_tracking_study import AdverseSeverity
from fluctara.db.deps import Session, get_db
from fluctara.wellness.questionnaires.scoring import QuestionnaireUnavailableError, ResponseError

_UNLICENSED = "Selected questionnaire requires an external publisher licence that is not active."
"""Refusal for an instrument the catalogue marks unavailable."""

router = APIRouter(prefix="/api/v1/clinicalvalidation", tags=["clinicalvalidation"])


def _engine(
    db: Session = Depends(get_db),
) -> ORMValidationStudyStore:
    return ORMValidationStudyStore(db=db)


def _require_study(eng: ORMValidationStudyStore, study_id: str, user_id: str) -> dict[str, Any]:
    """Load a study the caller owns, else 404 (missing and foreign are identical)."""
    study = eng.get_study(study_id, user_id=user_id)
    if not study:
        # Constant message: a foreign study is byte-identical to a missing one.
        raise HTTPException(404, "Study not found")
    return study


def _scoring(score: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Run ``score`` and turn the catalogue's refusals into fixed HTTP answers."""
    try:
        return score()
    except KeyError:
        raise HTTPException(404, "Instrument not found") from None
    except QuestionnaireUnavailableError:
        raise HTTPException(403, _UNLICENSED) from None
    except ResponseError as exc:
        # The catalogue's sentence names the expected answers, never the caller's values.
        raise HTTPException(422, str(exc)) from None


def _require_participant(
    eng: ORMValidationStudyStore, participant_id: str, user_id: str
) -> dict[str, Any]:
    """Load a participant the caller owns, else 404 (missing and foreign are identical)."""
    participant = eng.get_participant(participant_id, user_id=user_id)
    if participant is None:
        # Constant message: a foreign participant is byte-identical to a missing one.
        raise HTTPException(404, "Participant not found")
    return participant


class ArmRequest(BaseModel):
    """Treatment-arm specification submitted when creating a validation study."""

    model_config = ConfigDict(allow_inf_nan=False)
    name: str
    description: str = ""
    intervention_type: str = "active"
    target_n: int = 50
    allocation_ratio: float = 1.0


class CreateStudyRequest(BaseModel):
    """Request payload for creating an investigator-owned validation study."""

    title: str
    arms: list[ArmRequest]
    primary_endpoints: list[str]
    blinding: str = "double_blind"
    randomization: str = "block"
    target_n: int = 100


class EnrollRequest(BaseModel):
    """Request payload for enrolling a participant into an owned validation study."""

    study_id: str
    demographics: dict[str, Any] = Field(default_factory=dict)
    consent_version: str = "1.0"
    strata: dict[str, str] | None = None


class AssessmentRequest(BaseModel):
    """Request payload for scoring and recording a participant's instrument assessment."""

    participant_id: str
    instrument_id: str
    responses: list[int]


class ScoreRequest(BaseModel):
    """Request payload for statelessly scoring a catalogued clinical instrument."""

    instrument_id: str
    responses: list[int]


class AERequest(BaseModel):
    """Request payload for reporting an adverse event against an owned participant."""

    participant_id: str
    description: str
    #: Required and one of the reported-severity labels; an unknown or omitted one is
    #: answered 422 with the accepted values, never stored as a milder label.
    severity: AdverseSeverity
    seriousness: str = "non_serious"
    relatedness: str = "unrelated"


class RegisterStudyRequest(BaseModel):
    """Request payload for claiming and registering regulatory compliance for a study."""

    study_id: str
    region: str = "US"


class UpdateStatusRequest(BaseModel):
    """Request payload for recording a compliance requirement status update."""

    study_id: str
    requirement: str
    status: str


class EffectSizeRequest(BaseModel):
    """Two-group sample input for computing Cohen's d and its 95% confidence interval."""

    model_config = ConfigDict(allow_inf_nan=False)
    group1: list[float]
    group2: list[float]


class TTestRequest(BaseModel):
    """Two-group sample input for computing an independent or paired t-test."""

    model_config = ConfigDict(allow_inf_nan=False)
    group1: list[float]
    group2: list[float]
    paired: bool = False


class ResponderRateRequest(BaseModel):
    """Pre/post score pairs and minimum clinically important difference for responder rate."""

    model_config = ConfigDict(allow_inf_nan=False)
    pre_scores: list[float]
    post_scores: list[float]
    mcid: int


class SampleSizeRequest(BaseModel):
    """Effect size, significance level and target power for per-arm sample-size calculation."""

    model_config = ConfigDict(allow_inf_nan=False)
    effect_size: float
    alpha: float = 0.05
    power: float = 0.80


@router.post("/studies/create")
def create_study(
    req: CreateStudyRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """Create a draft validation study owned by the authenticated investigator."""
    return eng.create_study(req.title, req.title, len(req.arms), user_id=user_id)


@router.get("/studies")
def list_studies(
    status: str | None = None,
    user_id: str = Depends(get_current_user_id),
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """List every study owned by the caller, filtering by ``status`` when provided."""
    studies = eng.list_studies(user_id=user_id, limit=None, status=status or None)
    return {"studies": studies}


@router.get("/studies/{study_id}")
def get_study(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """Return an owned validation study, or 404 when missing or foreign."""
    return _require_study(eng, study_id, user_id)


@router.get("/studies/{study_id}/analysis")
def analyze_study(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """Return the pending analysis status placeholder for an owned study."""
    _require_study(eng, study_id, user_id)
    return {"study_id": study_id, "analysis": "pending"}


@router.post("/participants/enroll")
def enroll_participant(
    req: EnrollRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """Enrol a participant into an owned study under the caller's ownership."""
    _require_study(eng, req.study_id, user_id)
    return eng.enroll_participant(req.study_id, user_id, "active")


@router.get("/participants/{participant_id}")
def get_participant(
    participant_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """Return an owned participant record, or 404 when missing or foreign."""
    return _require_participant(eng, participant_id, user_id)


@router.get("/studies/{study_id}/participants")
def list_study_participants(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """List every caller-owned participant enrolled in ``study_id`` without truncation."""
    _require_study(eng, study_id, user_id)
    return {
        "participants": eng.list_participants(user_id=user_id, limit=None, study_id=study_id),
    }


@router.post("/assessments/record")
def record_assessment(
    req: AssessmentRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """Score and store a catalogued assessment for an owned participant."""
    _require_participant(eng, req.participant_id, user_id)
    return _scoring(
        lambda: eng.record_assessment(
            req.participant_id, req.instrument_id, req.responses, user_id=user_id
        )
    )


@router.get("/instruments")
def list_instruments(
    domain: str | None = None,
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """List the shared clinical instrument catalogue, optionally filtered by ``domain``."""
    return {"instruments": eng.list_instruments(domain)}


@router.get("/instruments/{instrument_id}")
def get_instrument(
    instrument_id: str,
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """Return one instrument and its catalogue terms, or 404 when unknown."""
    inst = eng.get_instrument(instrument_id)
    if inst is None:
        raise HTTPException(404, "Instrument not found")
    return inst


@router.post("/instruments/score")
def score_instrument(
    req: ScoreRequest,
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """Score ``responses`` against the shared instrument catalogue without storing them."""
    return _scoring(lambda: eng.score_instrument(req.instrument_id, req.responses))


@router.post("/adverse-events/report")
def report_ae(
    req: AERequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """Report an adverse event bound to an owned participant's study."""
    # The event is bound to the participant's own study — resolved from the
    # owned participant record, never a client-supplied study id.
    participant = _require_participant(eng, req.participant_id, user_id)
    study_id = str(participant.get("study_id", ""))
    return eng.report_adverse_event(
        study_id, req.participant_id, req.severity.value, req.description, user_id=user_id
    )


@router.get("/studies/{study_id}/adverse-events")
def list_aes(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """List every caller-owned adverse event reported for ``study_id`` without truncation."""
    _require_study(eng, study_id, user_id)
    return {
        "adverse_events": eng.list_adverse_events(user_id=user_id, limit=None, study_id=study_id),
    }


def _require_compliance_owner(eng: ORMValidationStudyStore, study_id: str, user_id: str) -> None:
    """404 unless the caller registered this study's compliance."""
    if eng.compliance_owner(study_id) != user_id:
        raise HTTPException(404, "Compliance record not found")


@router.post("/compliance/register")
def register_study(
    req: RegisterStudyRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """Atomically register study compliance for ``region`` under the caller's ownership."""
    try:
        return eng.register_compliance(req.study_id, req.region, user_id=user_id)
    except PermissionError:
        raise HTTPException(400, "Compliance already registered for this study") from None


@router.post("/compliance/update")
def update_compliance(
    req: UpdateStatusRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """Record a compliance requirement status update for a caller-registered study."""
    _require_compliance_owner(eng, req.study_id, user_id)
    return eng.update_compliance_status(req.study_id, req.requirement, req.status, user_id=user_id)


@router.get("/compliance/{study_id}/report")
def compliance_report(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """Return the compliance report for a caller-registered study."""
    _require_compliance_owner(eng, study_id, user_id)
    return eng.get_compliance_report(study_id)


@router.get("/compliance/{study_id}/audit-trail")
def audit_trail(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """Return the compliance audit trail for a caller-registered study."""
    _require_compliance_owner(eng, study_id, user_id)
    return {"audit_trail": eng.get_audit_trail(study_id)}


def _calculated(calculate: Callable[[StatisticalAnalyzer], dict[str, Any]]) -> dict[str, Any]:
    """Run one calculator, answering input it cannot answer honestly with 422."""
    try:
        return calculate(StatisticalAnalyzer())
    except StatisticsInputError as refused:
        raise HTTPException(422, str(refused)) from None


@router.post("/statistics/effect-size")
def effect_size(req: EffectSizeRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Compute Cohen's d and a 95% confidence interval for two independent groups.

    The scores may be readings, so the ``PUR-BIOMETRIC`` choice is checked first.
    """
    require_biometric_choice(user_id)
    return _calculated(lambda stats: stats.effect_size(req.group1, req.group2))


@router.post("/statistics/t-test")
def t_test(req: TTestRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Compute an independent or paired t-test for two score samples.

    The scores may be readings, so the ``PUR-BIOMETRIC`` choice is checked first.
    """
    require_biometric_choice(user_id)
    if req.paired:
        return _calculated(lambda stats: stats.paired_t_test(req.group1, req.group2))
    return _calculated(lambda stats: stats.independent_t_test(req.group1, req.group2))


@router.post("/statistics/responder-rate")
def responder_rate(req: ResponderRateRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Compute the proportion of paired scores improving by at least ``mcid``.

    The scores may be readings, so the ``PUR-BIOMETRIC`` choice is checked first.
    """
    require_biometric_choice(user_id)
    return _calculated(
        lambda stats: stats.responder_rate(req.pre_scores, req.post_scores, req.mcid)
    )


@router.post("/statistics/sample-size")
def sample_size(req: SampleSizeRequest) -> Any:
    """Estimate per-arm and total sample sizes for the requested effect size, alpha and power."""
    return _calculated(lambda stats: stats.sample_size(req.effect_size, req.alpha, req.power))


@router.get("/randomization/methods")
def randomization_methods() -> Any:
    """Return the supported clinical-trial randomisation method identifiers."""
    return {
        "methods": [
            m.value
            for m in __import__(
                "fluctara.clinicalvalidation.suite",
                fromlist=["RandomizationType"],
            ).RandomizationType
        ]
    }


@router.get("/dashboard/overview")
def dashboard_overview(
    user_id: str = Depends(get_current_user_id),
    eng: ORMValidationStudyStore = Depends(_engine),
) -> Any:
    """Return exact counts of studies, participants and adverse events owned by the caller."""
    # Aggregate only over the caller's own studies/participants/events.
    return {
        **eng.dashboard_counts(user_id=user_id),
        "studies_by_phase": {},
    }
