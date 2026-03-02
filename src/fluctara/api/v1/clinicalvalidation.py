# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for clinical validation: studies, participants, instruments, statistics."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.clinicalvalidation.engine import ClinicalValidationEngine

router = APIRouter(prefix="/api/v1/clinicalvalidation", tags=["clinicalvalidation"])

_engine: ClinicalValidationEngine | None = None


def _lazy() -> ClinicalValidationEngine:
    global _engine
    if _engine is None:
        _engine = ClinicalValidationEngine()
    return _engine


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


class RandomizeRequest(BaseModel):
    method: str
    study_id: str
    strata: dict[str, str] | None = None


@router.post("/studies/create")
def create_study(req: CreateStudyRequest):
    arms = [a.model_dump() for a in req.arms]
    return _lazy().create_study(
        req.title, arms, req.primary_endpoints, req.blinding, req.randomization, req.target_n
    )


@router.get("/studies")
def list_studies(status: str | None = None):
    return {"studies": _lazy().list_studies(status)}


@router.get("/studies/{study_id}")
def get_study(study_id: str):
    try:
        return _lazy().get_study(study_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None


@router.get("/studies/{study_id}/analysis")
def analyze_study(study_id: str):
    try:
        return _lazy().analyze_study(study_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None


@router.post("/participants/enroll")
def enroll_participant(req: EnrollRequest):
    try:
        return _lazy().enroll_participant(
            req.study_id, req.demographics, req.consent_version, req.strata
        )
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None


@router.get("/participants/{participant_id}")
def get_participant(participant_id: str):
    engine = _lazy()
    p = engine._participants.get(participant_id)
    if p is None:
        raise HTTPException(404, f"Participant not found: {participant_id}")
    from dataclasses import asdict

    return asdict(p)


@router.get("/studies/{study_id}/participants")
def list_study_participants(study_id: str):
    try:
        study = _lazy().get_study(study_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None
    engine = _lazy()
    participants = [
        p for pid in study["participants"] if (p := engine._participants.get(pid)) is not None
    ]
    from dataclasses import asdict

    return {"participants": [asdict(p) for p in participants]}


@router.post("/assessments/record")
def record_assessment(req: AssessmentRequest):
    try:
        return _lazy().record_assessment(req.participant_id, req.instrument_id, req.responses)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None


@router.get("/instruments")
def list_instruments(domain: str | None = None):
    return {"instruments": _lazy().instruments.list(domain)}


@router.get("/instruments/{instrument_id}")
def get_instrument(instrument_id: str):
    inst = _lazy().instruments.get(instrument_id)
    if inst is None:
        raise HTTPException(404, f"Instrument not found: {instrument_id}")
    from dataclasses import asdict

    return asdict(inst)


@router.post("/instruments/score")
def score_instrument(req: ScoreRequest):
    try:
        return _lazy().instruments.score(req.instrument_id, req.responses)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None


@router.post("/adverse-events/report")
def report_ae(req: AERequest):
    try:
        return _lazy().report_ae(
            req.participant_id, req.description, req.severity, req.seriousness, req.relatedness
        )
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None


@router.get("/studies/{study_id}/adverse-events")
def list_aes(study_id: str):
    try:
        study = _lazy().get_study(study_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None
    engine = _lazy()
    from dataclasses import asdict

    aes = [asdict(engine._aes[ae_id]) for ae_id in study["adverse_events"] if ae_id in engine._aes]
    return {"adverse_events": aes}


@router.post("/compliance/register")
def register_study(req: RegisterStudyRequest):
    return _lazy().regulatory.register_study(req.study_id, req.region)


@router.post("/compliance/update")
def update_compliance(req: UpdateStatusRequest):
    try:
        return _lazy().regulatory.update_status(req.study_id, req.requirement, req.status)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None


@router.get("/compliance/{study_id}/report")
def compliance_report(study_id: str):
    try:
        return _lazy().regulatory.get_compliance_report(study_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None


@router.get("/compliance/{study_id}/audit-trail")
def audit_trail(study_id: str):
    return {"audit_trail": _lazy().regulatory.audit_log(study_id)}


@router.post("/statistics/effect-size")
def effect_size(req: EffectSizeRequest):
    return _lazy().stats.effect_size(req.group1, req.group2)


@router.post("/statistics/t-test")
def t_test(req: TTestRequest):
    if req.paired:
        return _lazy().stats.paired_t_test(req.group1, req.group2)
    return _lazy().stats.independent_t_test(req.group1, req.group2)


@router.post("/statistics/responder-rate")
def responder_rate(req: ResponderRateRequest):
    return _lazy().stats.responder_rate(req.pre_scores, req.post_scores, req.mcid)


@router.post("/statistics/sample-size")
def sample_size(req: SampleSizeRequest):
    return _lazy().stats.sample_size(req.effect_size, req.alpha, req.power)


@router.get("/randomization/methods")
def randomization_methods():
    return {
        "methods": [
            m.value
            for m in __import__(
                "fluctara.clinicalvalidation.engine", fromlist=["RandomizationType"]
            ).RandomizationType
        ]
    }


@router.get("/dashboard/overview")
def dashboard_overview():
    engine = _lazy()
    studies = engine.list_studies()
    total_participants = sum(len(s["participants"]) for s in studies)
    return {
        "total_studies": len(studies),
        "total_participants": total_participants,
        "total_aes": len(engine._aes),
        "studies_by_phase": {
            phase: sum(1 for s in studies if s["phase"] == phase)
            for phase in set(s["phase"] for s in studies)
        },
    }
