# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research
"""REST endpoints for research platform � ORM-backed."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from fluctara.db.deps import Session, get_db
from fluctara.research.orm_engine import ORMResearchEngine

router = APIRouter(prefix="/api/v1/research", tags=["research"])


def _engine(db: Session = Depends(get_db)) -> ORMResearchEngine:
    return ORMResearchEngine(db=db)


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
def register_institution(req: InstitutionRequest, eng: ORMResearchEngine = Depends(_engine)) -> Any:
    return eng.register_institution(req.name, req.country)


@router.get("/institutions")
def list_institutions(eng: ORMResearchEngine = Depends(_engine)) -> Any:
    return {"institutions": eng.list_institutions()}


@router.post("/researchers")
def register_researcher(req: ResearcherRequest, eng: ORMResearchEngine = Depends(_engine)) -> Any:
    return eng.register_researcher(req.name, req.email, req.institution_id)


@router.get("/researchers")
def list_researchers(
    institution_id: str | None = None,
    eng: ORMResearchEngine = Depends(_engine),
) -> Any:
    return {"researchers": eng.list_researchers(institution_id)}


@router.post("/studies")
def create_study(req: StudyRequest, eng: ORMResearchEngine = Depends(_engine)) -> Any:
    return eng.create_study(req.title, "", req.pi_id)


@router.get("/studies")
def list_studies(status: str | None = None, eng: ORMResearchEngine = Depends(_engine)) -> Any:
    studies = eng.list_studies()
    if status:
        studies = [s for s in studies if s.get("status") == status]
    return {"studies": studies}


@router.get("/studies/{study_id}")
def get_study(study_id: str, eng: ORMResearchEngine = Depends(_engine)) -> Any:
    s = eng.get_study(study_id)
    if not s:
        raise HTTPException(404, "Study not found")
    return s


@router.post("/studies/{study_id}/status")
def advance_status(
    study_id: str,
    req: StatusAdvanceRequest,
    eng: ORMResearchEngine = Depends(_engine),
) -> Any:
    s = eng.advance_status(study_id, req.new_status)
    if not s:
        raise HTTPException(400, "Invalid transition or study not found")
    return s


@router.post("/studies/{study_id}/irb")
def set_irb(
    study_id: str,
    req: IRBRequest,
    eng: ORMResearchEngine = Depends(_engine),
) -> Any:
    return eng.set_irb(study_id, req.protocol_number, req.approved_date)


@router.post("/studies/{study_id}/participants")
def enroll_participant(
    study_id: str,
    req: EnrollRequest,
    eng: ORMResearchEngine = Depends(_engine),
) -> Any:
    return eng.add_participant(study_id, req.demographic_group or "default")


@router.get("/studies/{study_id}/participants")
def list_participants(study_id: str, eng: ORMResearchEngine = Depends(_engine)) -> Any:
    return {"participants": eng.list_participants()}


@router.post("/participants/{participant_id}/withdraw")
def withdraw(participant_id: str, eng: ORMResearchEngine = Depends(_engine)) -> Any:
    return eng.withdraw_participant(participant_id)


@router.post("/participants/{participant_id}/adverse-event")
def adverse_event(
    participant_id: str,
    req: AdverseEventRequest,
    eng: ORMResearchEngine = Depends(_engine),
) -> Any:
    return eng.record_adverse_event(participant_id, req.description, req.severity)


@router.post("/studies/{study_id}/data")
def record_data(
    study_id: str,
    req: DataPointRequest,
    eng: ORMResearchEngine = Depends(_engine),
) -> Any:
    return eng.record_datapoint(study_id, req.participant_id, req.metric, req.value)


@router.get("/studies/{study_id}/data")
def get_data(
    study_id: str,
    metric: str | None = None,
    eng: ORMResearchEngine = Depends(_engine),
) -> Any:
    return {"data": eng.get_study_data(study_id, metric)}


@router.get("/studies/{study_id}/statistics")
def study_stats(study_id: str, eng: ORMResearchEngine = Depends(_engine)) -> Any:
    return eng.get_study_statistics(study_id)


@router.get("/studies/{study_id}/export")
def export_data(
    study_id: str,
    format: str = "json",
    eng: ORMResearchEngine = Depends(_engine),
) -> Any:
    return eng.export_study_data(study_id, format)


@router.post("/studies/{study_id}/publications")
def create_publication(
    study_id: str,
    req: PublicationRequest,
    eng: ORMResearchEngine = Depends(_engine),
) -> Any:
    return eng.create_publication(study_id, req.title, req.journal)


@router.get("/publications")
def list_publications(
    study_id: str | None = None,
    eng: ORMResearchEngine = Depends(_engine),
) -> Any:
    return {"publications": eng.list_publications(study_id)}


@router.get("/templates")
def list_templates(eng: ORMResearchEngine = Depends(_engine)) -> Any:
    return {"templates": eng.list_templates()}


@router.get("/templates/{template_id}")
def get_template(template_id: str, eng: ORMResearchEngine = Depends(_engine)) -> Any:
    t = eng.get_template(template_id)
    if not t:
        raise HTTPException(404, "Template not found")
    return t


@router.get("/dashboard")
def dashboard(eng: ORMResearchEngine = Depends(_engine)) -> Any:
    return eng.get_dashboard()
