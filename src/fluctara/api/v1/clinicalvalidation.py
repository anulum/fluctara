# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinicalvalidation
"""REST endpoints for clinical validation � ORM-backed."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.clinicalvalidation.orm_engine import ORMClinicalValidationEngine
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v1/clinicalvalidation", tags=["clinicalvalidation"])


def _engine(
    db: Session = Depends(get_db),
) -> ORMClinicalValidationEngine:
    return ORMClinicalValidationEngine(db=db)


class ArmRequest(BaseModel):
    name: str
    description: str = ""
    intervention_type: str = "active"
    target_n: int = 50
    allocation_ratio: float = 1.0


class CreateStudyRequest(BaseModel):
    title: str
    arms: list[ArmRequest]
    primary_endpoints: list[str]
    blinding: str = "double_blind"
    randomization: str = "block"
    target_n: int = 100


class EnrollRequest(BaseModel):
    study_id: str
    demographics: dict[str, Any] = Field(default_factory=dict)
    consent_version: str = "1.0"
    strata: dict[str, str] | None = None


class AssessmentRequest(BaseModel):
    participant_id: str
    instrument_id: str
    responses: list[int]


class ScoreRequest(BaseModel):
    instrument_id: str
    responses: list[int]


class AERequest(BaseModel):
    participant_id: str
    description: str
    severity: str = "mild"
    seriousness: str = "non_serious"
    relatedness: str = "unrelated"


class RegisterStudyRequest(BaseModel):
    study_id: str
    region: str = "US"


class UpdateStatusRequest(BaseModel):
    study_id: str
    requirement: str
    status: str


class EffectSizeRequest(BaseModel):
    group1: list[float]
    group2: list[float]


class TTestRequest(BaseModel):
    group1: list[float]
    group2: list[float]
    paired: bool = False


class ResponderRateRequest(BaseModel):
    pre_scores: list[float]
    post_scores: list[float]
    mcid: int


class SampleSizeRequest(BaseModel):
    effect_size: float
    alpha: float = 0.05
    power: float = 0.80


@router.post("/studies/create")
def create_study(
    req: CreateStudyRequest,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    return eng.create_study(req.title, req.title, len(req.arms))


@router.get("/studies")
def list_studies(
    status: str | None = None,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    studies = eng.list_studies()
    if status:
        studies = [s for s in studies if s.get("status") == status]
    return {"studies": studies}


@router.get("/studies/{study_id}")
def get_study(
    study_id: str,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    s = eng.get_study(study_id)
    if not s:
        raise HTTPException(404, f"Study not found: {study_id}")
    return s


@router.get("/studies/{study_id}/analysis")
def analyze_study(
    study_id: str,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    s = eng.get_study(study_id)
    if not s:
        raise HTTPException(404, f"Study not found: {study_id}")
    return {"study_id": study_id, "analysis": "pending"}


@router.post("/participants/enroll")
def enroll_participant(
    req: EnrollRequest,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    s = eng.get_study(req.study_id)
    if not s:
        raise HTTPException(404, f"Study not found: {req.study_id}")
    return eng.enroll_participant(req.study_id, "participant", "active")


@router.get("/participants/{participant_id}")
def get_participant(
    participant_id: str,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    participants = eng.list_participants()
    p = next(
        (x for x in participants if x.get("participant_id") == participant_id),
        None,
    )
    if p is None:
        raise HTTPException(404, f"Participant not found: {participant_id}")
    return p


@router.get("/studies/{study_id}/participants")
def list_study_participants(
    study_id: str,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    s = eng.get_study(study_id)
    if not s:
        raise HTTPException(404, f"Study not found: {study_id}")
    all_p = eng.list_participants()
    return {"participants": [p for p in all_p if p.get("study_id") == study_id]}


@router.post("/assessments/record")
def record_assessment(
    req: AssessmentRequest,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    return eng.record_assessment(req.participant_id, req.instrument_id, req.responses)


@router.get("/instruments")
def list_instruments(
    domain: str | None = None,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    return {"instruments": eng.list_instruments(domain)}


@router.get("/instruments/{instrument_id}")
def get_instrument(
    instrument_id: str,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    inst = eng.get_instrument(instrument_id)
    if inst is None:
        raise HTTPException(404, f"Instrument not found: {instrument_id}")
    return inst


@router.post("/instruments/score")
def score_instrument(
    req: ScoreRequest,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    return eng.score_instrument(req.instrument_id, req.responses)


@router.post("/adverse-events/report")
def report_ae(
    req: AERequest,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    return eng.report_adverse_event("unknown", req.participant_id, req.severity, req.description)


@router.get("/studies/{study_id}/adverse-events")
def list_aes(
    study_id: str,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    s = eng.get_study(study_id)
    if not s:
        raise HTTPException(404, f"Study not found: {study_id}")
    aes = eng.list_adverse_events()
    return {"adverse_events": [a for a in aes if a.get("study_id") == study_id]}


@router.post("/compliance/register")
def register_study(
    req: RegisterStudyRequest,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    return eng.register_compliance(req.study_id, req.region)


@router.post("/compliance/update")
def update_compliance(
    req: UpdateStatusRequest,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    return eng.update_compliance_status(req.study_id, req.requirement, req.status)


@router.get("/compliance/{study_id}/report")
def compliance_report(
    study_id: str,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    return eng.get_compliance_report(study_id)


@router.get("/compliance/{study_id}/audit-trail")
def audit_trail(
    study_id: str,
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    return {"audit_trail": eng.get_audit_trail(study_id)}


@router.post("/statistics/effect-size")
def effect_size(req: EffectSizeRequest) -> Any:
    from fluctara.clinicalvalidation.engine import ClinicalValidationEngine

    e = ClinicalValidationEngine()
    return e.stats.effect_size(req.group1, req.group2)


@router.post("/statistics/t-test")
def t_test(req: TTestRequest) -> Any:
    from fluctara.clinicalvalidation.engine import ClinicalValidationEngine

    e = ClinicalValidationEngine()
    if req.paired:
        return e.stats.paired_t_test(req.group1, req.group2)
    return e.stats.independent_t_test(req.group1, req.group2)


@router.post("/statistics/responder-rate")
def responder_rate(req: ResponderRateRequest) -> Any:
    from fluctara.clinicalvalidation.engine import ClinicalValidationEngine

    e = ClinicalValidationEngine()
    return e.stats.responder_rate(req.pre_scores, req.post_scores, req.mcid)


@router.post("/statistics/sample-size")
def sample_size(req: SampleSizeRequest) -> Any:
    from fluctara.clinicalvalidation.engine import ClinicalValidationEngine

    e = ClinicalValidationEngine()
    return e.stats.sample_size(req.effect_size, req.alpha, req.power)


@router.get("/randomization/methods")
def randomization_methods() -> Any:
    return {
        "methods": [
            m.value
            for m in __import__(
                "fluctara.clinicalvalidation.engine",
                fromlist=["RandomizationType"],
            ).RandomizationType
        ]
    }


@router.get("/dashboard/overview")
def dashboard_overview(
    eng: ORMClinicalValidationEngine = Depends(_engine),
) -> Any:
    studies = eng.list_studies()
    return {
        "total_studies": len(studies),
        "total_participants": 0,
        "total_aes": len(eng.list_adverse_events()),
        "studies_by_phase": {},
    }
