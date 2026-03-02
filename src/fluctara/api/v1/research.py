# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for research platform (studies, researchers, participants, publications)."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from fluctara.research.engine import ResearchEngine

router = APIRouter(prefix="/api/v1/research", tags=["research"])

_engine: ResearchEngine | None = None


def _lazy() -> ResearchEngine:
    global _engine
    if _engine is None:
        _engine = ResearchEngine()
    return _engine


class InstitutionRequest(BaseModel):
    name: str
    country: str
    irb_name: str = ""
    irb_contact: str = ""


class ResearcherRequest(BaseModel):
    name: str
    email: str
    institution_id: str
    orcid: str = ""
    role: str = "investigator"


class StudyRequest(BaseModel):
    title: str
    pi_id: str
    institution_id: str
    template_id: str | None = None
    target_enrollment: int = 0


class StatusAdvanceRequest(BaseModel):
    new_status: str


class IRBRequest(BaseModel):
    protocol_number: str
    approved_date: str
    expiry_date: str


class EnrollRequest(BaseModel):
    demographic_group: str = ""


class AdverseEventRequest(BaseModel):
    description: str
    severity: str = "mild"


class DataPointRequest(BaseModel):
    participant_id: str
    metric: str
    value: float
    quality_score: float = 1.0


class PublicationRequest(BaseModel):
    title: str
    journal: str = ""
    doi: str = ""
    pmid: str = ""


@router.post("/institutions")
def register_institution(req: InstitutionRequest):
    return asdict(
        _lazy().register_institution(req.name, req.country, req.irb_name, req.irb_contact)
    )


@router.get("/institutions")
def list_institutions():
    return {"institutions": _lazy().list_institutions()}


@router.post("/researchers")
def register_researcher(req: ResearcherRequest):
    r = _lazy().register_researcher(req.name, req.email, req.institution_id, req.orcid, req.role)
    if not r:
        raise HTTPException(404, "Institution not found")
    return asdict(r)


@router.get("/researchers")
def list_researchers(institution_id: str | None = None):
    return {"researchers": _lazy().list_researchers(institution_id)}


@router.post("/studies")
def create_study(req: StudyRequest):
    s = _lazy().create_study(
        req.title, req.pi_id, req.institution_id, req.template_id, req.target_enrollment
    )
    if not s:
        raise HTTPException(400, "Invalid PI or institution")
    return asdict(s)


@router.get("/studies")
def list_studies(status: str | None = None):
    return {"studies": _lazy().list_studies(status)}


@router.get("/studies/{study_id}")
def get_study(study_id: str):
    s = _lazy().get_study(study_id)
    if not s:
        raise HTTPException(404, "Study not found")
    return s


@router.post("/studies/{study_id}/status")
def advance_status(study_id: str, req: StatusAdvanceRequest):
    s = _lazy().advance_study_status(study_id, req.new_status)
    if not s:
        raise HTTPException(400, "Invalid transition or study not found")
    return asdict(s)


@router.post("/studies/{study_id}/irb")
def set_irb(study_id: str, req: IRBRequest):
    r = _lazy().set_irb_approval(study_id, req.protocol_number, req.approved_date, req.expiry_date)
    if not r:
        raise HTTPException(404, "Study not found")
    return r


@router.post("/studies/{study_id}/participants")
def enroll_participant(study_id: str, req: EnrollRequest):
    p = _lazy().enroll_participant(study_id, req.demographic_group)
    if not p:
        raise HTTPException(404, "Study not found")
    return asdict(p)


@router.get("/studies/{study_id}/participants")
def list_participants(study_id: str):
    return {"participants": _lazy().list_participants(study_id)}


@router.post("/participants/{participant_id}/withdraw")
def withdraw(participant_id: str):
    p = _lazy().withdraw_participant(participant_id)
    if not p:
        raise HTTPException(404, "Participant not found")
    return asdict(p)


@router.post("/participants/{participant_id}/adverse-event")
def adverse_event(participant_id: str, req: AdverseEventRequest):
    e = _lazy().record_adverse_event(participant_id, req.description, req.severity)
    if not e:
        raise HTTPException(404, "Participant not found")
    return e


@router.post("/studies/{study_id}/data")
def record_data(study_id: str, req: DataPointRequest):
    dp = _lazy().record_datapoint(
        study_id, req.participant_id, req.metric, req.value, req.quality_score
    )
    if not dp:
        raise HTTPException(400, "Invalid study or participant")
    return asdict(dp)


@router.get("/studies/{study_id}/data")
def get_data(study_id: str, metric: str | None = None):
    return {"data": _lazy().get_study_data(study_id, metric)}


@router.get("/studies/{study_id}/statistics")
def study_stats(study_id: str):
    s = _lazy().get_study_statistics(study_id)
    if not s:
        raise HTTPException(404, "Study not found")
    return s


@router.get("/studies/{study_id}/export")
def export_data(study_id: str, format: str = "json"):
    return _lazy().export_study_data(study_id, format)


@router.post("/studies/{study_id}/publications")
def create_publication(study_id: str, req: PublicationRequest):
    p = _lazy().create_publication(study_id, req.title, req.journal, req.doi, req.pmid)
    if not p:
        raise HTTPException(404, "Study not found")
    return asdict(p)


@router.get("/publications")
def list_publications(study_id: str | None = None):
    return {"publications": _lazy().list_publications(study_id)}


@router.get("/templates")
def list_templates():
    return {"templates": _lazy().list_templates()}


@router.get("/templates/{template_id}")
def get_template(template_id: str):
    t = _lazy().get_template(template_id)
    if not t:
        raise HTTPException(404, "Template not found")
    return t


@router.get("/dashboard")
def dashboard():
    return _lazy().get_dashboard()
