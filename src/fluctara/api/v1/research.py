# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research
"""REST endpoints for the research platform — ORM-backed.

Authorisation
-------------
A **study** is private work product owned by the investigator who creates it.
The owner is bound from the authenticated bearer token, never from the request
body: the ``pi_id`` a client sends is retained as attribution metadata only, so
it cannot be used to plant a study under, or read a study attributed to, another
account. Every study and its sub-resources — status, IRB record, participant
roster, datapoints, statistics, export, publications and adverse events — are
reached only through the owning study; a non-owner is refused identically to a
genuinely missing study (``404``, constant message, no existence oracle). The
studies listing, the publications listing and the dashboard are scoped to the
caller's own studies. Originally the module imported no ``get_current_user_id``
and no route was scoped to the caller, so any authenticated account could list,
read and mutate every study, roster, datapoint and publication on the platform —
reproduced with two real tokens in ``repro_r69.py``.

The **institution**, **researcher** and **protocol-template** surfaces are a
shared reference directory, not per-caller private data: a study created by one
investigator references an ``institution_id`` and ``pi_id`` that collaborators at
the same institution must also be able to look up, so these are intentionally
readable across accounts (the researcher contact e-mail is directory information
the researcher registers to be discoverable). The private per-owner sharing of a
study's data with a second party is the concern of the ``researchcollab`` surface.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.research_bids import router as bids_router
from fluctara.contracts.self_tracking_study import AdverseSeverity
from fluctara.db.deps import Session, get_db
from fluctara.research.orm_store import ORMResearchStore

router = APIRouter(prefix="/api/v1/research", tags=["research"])
router.include_router(bids_router)


def _engine(db: Session = Depends(get_db)) -> ORMResearchStore:
    """Bind the research store to the database session for this request."""
    return ORMResearchStore(db=db)


def _require_study(eng: ORMResearchStore, study_id: str, user_id: str) -> dict[str, Any]:
    """Return the caller's own study or raise 404 (foreign == missing, no oracle)."""
    study = eng.get_study(study_id, user_id=user_id)
    if not study:
        raise HTTPException(404, "Study not found")
    return study


def _require_participant(
    eng: ORMResearchStore, participant_id: str, user_id: str
) -> dict[str, Any]:
    """Return the caller's own participant or raise 404 (foreign == missing, no oracle)."""
    participant = eng.get_participant(participant_id, user_id=user_id)
    if not participant:
        raise HTTPException(404, "Participant not found")
    return participant


class InstitutionRequest(BaseModel):
    """Register a shared directory entry with optional IRB name and contact details."""

    name: str
    country: str
    irb_name: str = ""
    irb_contact: str = ""


class ResearcherRequest(BaseModel):
    """Register a researcher whose role and ORCID describe attribution only."""

    name: str
    email: str
    institution_id: str
    orcid: str = ""
    role: str = "investigator"


class StudyRequest(BaseModel):
    """Describe a draft study, its investigator, optional template and enrollment target."""

    title: str
    pi_id: str
    institution_id: str
    template_id: str | None = None
    target_enrollment: int = 0


class StatusAdvanceRequest(BaseModel):
    """Supply the status label to store on a study owned by the caller."""

    new_status: str


class IRBRequest(BaseModel):
    """Report the protocol number and retain approved_date and expiry_date as supplied."""

    protocol_number: str
    approved_date: str
    expiry_date: str


class EnrollRequest(BaseModel):
    """Supply a demographic group for a new subject or leave it empty for the default group."""

    demographic_group: str = ""


class AdverseEventRequest(BaseModel):
    """Describe an event with a required severity label selected by the reporter."""

    description: str
    severity: AdverseSeverity


class DataPointRequest(BaseModel):
    """Record a finite measurement and retain quality_score from 0 to 1 inclusive."""

    model_config = ConfigDict(allow_inf_nan=False)
    participant_id: str
    metric: str
    value: float
    quality_score: float = Field(1.0, ge=0.0, le=1.0)


class PublicationRequest(BaseModel):
    """Link a title and optional journal, DOI and PubMed ID to a study."""

    title: str
    journal: str = ""
    doi: str = ""
    pmid: str = ""


# --- Shared reference directory (institutions / researchers) -------------------


@router.post("/institutions")
def register_institution(req: InstitutionRequest, eng: ORMResearchStore = Depends(_engine)) -> Any:
    """Save institution and IRB contact details in the shared directory."""
    return eng.register_institution(
        req.name, req.country, irb_name=req.irb_name, irb_contact=req.irb_contact
    )


@router.get("/institutions")
def list_institutions(eng: ORMResearchStore = Depends(_engine)) -> Any:
    """List the latest 100 institutions in the shared directory."""
    return {"institutions": eng.list_institutions()}


@router.post("/researchers")
def register_researcher(req: ResearcherRequest, eng: ORMResearchStore = Depends(_engine)) -> Any:
    """Record the researcher’s directory role and ORCID as attribution metadata."""
    return eng.register_researcher(
        req.name, req.email, req.institution_id, orcid=req.orcid, role=req.role
    )


@router.get("/researchers")
def list_researchers(
    institution_id: str | None = None,
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """List the latest 200 researchers matching the optional institution."""
    return {"researchers": eng.list_researchers(institution_id)}


# --- Studies (owned by the authenticated investigator) -------------------------


@router.post("/studies")
def create_study(
    req: StudyRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """Save a draft with its optional template reference and enrollment target."""
    return eng.create_study(
        req.title,
        "",
        owner_id=user_id,
        pi_id=req.pi_id,
        institution_id=req.institution_id,
        template_id=req.template_id,
        target_enrollment=req.target_enrollment,
    )


@router.get("/studies")
def list_studies(
    status: str | None = None,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """List the 50 newest owned studies matching the optional status."""
    return {"studies": eng.list_studies(user_id=user_id, status=status)}


@router.get("/studies/{study_id}")
def get_study(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """Read an owned study or return 404 for a missing or foreign study."""
    return _require_study(eng, study_id, user_id)


@router.post("/studies/{study_id}/status")
def advance_status(
    study_id: str,
    req: StatusAdvanceRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """Set a status label without enforcing order. Missing or foreign studies return 404."""
    s = eng.advance_status(study_id, req.new_status, user_id=user_id)
    if not s:
        raise HTTPException(404, "Study not found")
    return s


@router.post("/studies/{study_id}/irb")
def set_irb(
    study_id: str,
    req: IRBRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """Replace the study's reported IRB dates and protocol number without verifying approval."""
    _require_study(eng, study_id, user_id)
    return eng.set_irb(
        study_id,
        req.protocol_number,
        req.approved_date,
        user_id=user_id,
        expiry_date=req.expiry_date,
    )


@router.get("/studies/{study_id}/irb")
def get_irb(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> dict[str, Any]:
    """Read the owner's latest IRB record. Older records may lack an expiry date."""
    _require_study(eng, study_id, user_id)
    approval = eng.get_irb(study_id, user_id=user_id)
    if approval is None:
        raise HTTPException(404, "IRB record not found")
    return approval


@router.post("/studies/{study_id}/participants")
def enroll_participant(
    study_id: str,
    req: EnrollRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """Enroll a subject in an owned study using the supplied group or the default group."""
    _require_study(eng, study_id, user_id)
    return eng.add_participant(
        study_id,
        user_id,
        role="subject",
        owner_id=user_id,
        demographic_group=req.demographic_group or "default",
    )


@router.get("/studies/{study_id}/participants")
def list_participants(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """List the latest 100 participant registrations for the requested study."""
    _require_study(eng, study_id, user_id)
    return {"participants": eng.list_participants(user_id=user_id, study_id=study_id)}


@router.post("/participants/{participant_id}/withdraw")
def withdraw(
    participant_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """Mark an owned participant as withdrawn while retaining their recorded observations."""
    result = eng.withdraw_participant(participant_id, user_id=user_id)
    if not result:
        raise HTTPException(404, "Participant not found")
    return result


@router.post("/participants/{participant_id}/adverse-event")
def adverse_event(
    participant_id: str,
    req: AdverseEventRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """Record a reported event under the study of a participant owned by the caller."""
    participant = _require_participant(eng, participant_id, user_id)
    return eng.record_adverse_event(
        participant_id,
        req.description,
        req.severity.value,
        study_id=str(participant.get("study_id", "")),
        user_id=user_id,
    )


@router.post("/studies/{study_id}/data")
def record_data(
    study_id: str,
    req: DataPointRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """Save a measurement and its reported quality in the inclusive range zero to one."""
    _require_study(eng, study_id, user_id)
    return eng.record_datapoint(
        study_id,
        req.participant_id,
        req.metric,
        req.value,
        user_id=user_id,
        quality_score=req.quality_score,
    )


@router.get("/studies/{study_id}/data")
def get_data(
    study_id: str,
    metric: str | None = None,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """List the latest 500 matching points from this study, optionally by metric."""
    _require_study(eng, study_id, user_id)
    return {"data": eng.get_study_data(study_id, metric, user_id=user_id)}


@router.get("/studies/{study_id}/statistics")
def study_stats(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """Return the study's participant counts and each metric's descriptive statistics."""
    _require_study(eng, study_id, user_id)
    return eng.get_study_statistics(study_id, user_id=user_id)


#: The media type of each export format the route offers.
_EXPORT_MEDIA_TYPES = {"json": "application/json", "csv": "text/csv; charset=utf-8"}


@router.get("/studies/{study_id}/export")
def export_data(
    study_id: str,
    format: Literal["json", "csv"] = Query("json"),
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Response:
    """Download every data point of the study as a JSON or CSV file (another format is a 422)."""
    _require_study(eng, study_id, user_id)
    result = eng.export_study_data(study_id, format, user_id=user_id)
    return Response(
        content=result.content,
        media_type=_EXPORT_MEDIA_TYPES[format],
        headers={"Content-Disposition": f'attachment; filename="{result.filename}"'},
    )


@router.post("/studies/{study_id}/publications")
def create_publication(
    study_id: str,
    req: PublicationRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """Link a publication with its supplied DOI and PubMed ID to the study."""
    _require_study(eng, study_id, user_id)
    return eng.create_publication(
        study_id, req.title, req.journal, doi=req.doi, pmid=req.pmid, user_id=user_id
    )


@router.get("/publications")
def list_publications(
    study_id: str | None = None,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """List the latest 200 owned publications matching the optional study."""
    return {"publications": eng.list_publications(study_id, user_id=user_id)}


# --- Shared reference directory (protocol templates) ---------------------------


@router.get("/templates")
def list_templates(eng: ORMResearchStore = Depends(_engine)) -> Any:
    """List up to 50 stored study templates shared by signed-in accounts."""
    return {"templates": eng.list_templates()}


@router.get("/templates/{template_id}")
def get_template(template_id: str, eng: ORMResearchStore = Depends(_engine)) -> Any:
    """Read a shared study template by ID or return 404 when it is absent."""
    t = eng.get_template(template_id)
    if not t:
        raise HTTPException(404, "Template not found")
    return t


@router.get("/dashboard")
def dashboard(
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchStore = Depends(_engine),
) -> Any:
    """Count all owned studies and show the latest 50."""
    return eng.get_dashboard(user_id=user_id)
