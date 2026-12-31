# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Platform Standalone Compatibility (Batch D)
"""Standalone-compatible /api/v3/research/* routes.

Ports the 25 routes exposed by `add_phase43_endpoints.py` in the CCW
standalone application — studies, researchers, institutions, IRB,
participants, data points, export, and publications.

**Authorisation (lead first):**
- The CCW standalone origin ran single-tenant with no auth; lifted behind
  bearer authentication every resource is confined to the account that
  created it. A study, researcher and institution each record their creator
  (side owner tables, not on the wire); participants, data points, adverse
  events, IRB submissions and publications inherit their study's owner. Every
  read, list, export and mutation resolves the caller from the bearer token
  (`get_current_user_id`) and refuses a resource it does not own exactly as if
  it were missing (404) — no cross-tenant read, enumeration, tamper or data
  injection, and no existence oracle. The `collaborators` / `data_access_level`
  / `share` fields are recorded as in the standalone origin but grant no
  cross-account access (they were never enforced there either).

**Caveats (lead first):**
- Closed-form summary statistics; no real analytical pipeline.
- In-memory state; resets on restart.
- Participant and data_point records are simple dicts, not dataclasses.
- Export returns metadata only; no file generation.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.retention import RECORDS_PER_ACCOUNT, AccountRecords, checked, owners_of
from fluctara.api.v1.deps import get_current_user_id
from fluctara.contracts.self_tracking_study import AdverseSeverity

router = APIRouter(prefix="/api/v3/research", tags=["research-v3"])


class ProtocolType(StrEnum):
    """Supported research study design classifications."""

    RCT_PARALLEL = "rct_parallel"
    RCT_CROSSOVER = "rct_crossover"
    OBSERVATIONAL = "observational"
    CASE_CONTROL = "case_control"
    FEASIBILITY = "feasibility"


class StudyStatus(StrEnum):
    """Lifecycle states for caller-owned research studies."""

    PLANNING = "planning"
    IRB_REVIEW = "irb_review"
    ENROLLING = "enrolling"
    ACTIVE = "active"
    ANALYSIS = "analysis"
    PUBLISHED = "published"
    CLOSED = "closed"


class DataAccessLevel(StrEnum):
    """Metadata access-level labels recorded on a research study."""

    PRIVATE = "private"
    COLLABORATORS = "collaborators"
    INSTITUTION = "institution"
    PUBLIC = "public"


class IRBStatus(StrEnum):
    """Review states for institutional review board submissions."""

    SUBMITTED = "submitted"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class ParticipantStatus(StrEnum):
    """Enrolment and completion states for study participants."""

    SCREENING = "screening"
    ENROLLED = "enrolled"
    ACTIVE = "active"
    COMPLETED = "completed"
    WITHDRAWN = "withdrawn"


class ExportFormat(StrEnum):
    """Supported tabular metadata export formats for research studies."""

    JSON = "json"
    CSV = "csv"
    TSV = "tsv"


class CreateStudyRequest(BaseModel):
    """Parameters for creating a caller-owned research study."""

    title: str
    short_title: str = ""
    principal_investigator: str
    lead_institution: str
    protocol_type: str
    description: str = ""
    hypothesis: str = ""
    target_enrollment: int = Field(100, ge=1, le=100000)


class UpdateStudyStatusRequest(BaseModel):
    """Payload for updating a research study's lifecycle status."""

    status: str


class ShareAccessRequest(BaseModel):
    """Payload for updating a study's recorded access level for an owned researcher."""

    researcher_id: str
    access_level: str


class RegisterResearcherRequest(BaseModel):
    """Parameters for registering a caller-owned researcher profile."""

    # Contract-locked: `specializations` field name matches standalone JSON
    # request body for /api/v3/research/researchers/register.
    name: str
    email: str
    institution: str
    orcid: str = ""
    role: str = "researcher"
    specializations: list[str] = Field(default_factory=list)


class RegisterInstitutionRequest(BaseModel):
    """Parameters for registering a caller-owned research institution record."""

    name: str
    country: str
    irb_name: str = ""
    irb_contact: str = ""


class SubmitIRBRequest(BaseModel):
    """Payload for submitting an IRB application against an owned study."""

    institution: str
    irb_number: str


class UpdateIRBRequest(BaseModel):
    """Payload for updating the review status of an existing IRB submission."""

    irb_number: str
    status: str
    expiration_date: str | None = None


class EnrollParticipantRequest(BaseModel):
    """Demographic metadata submitted when enrolling a participant in a study."""

    demographics: dict[str, Any] = Field(default_factory=dict)


class UpdateParticipantRequest(BaseModel):
    """Payload for updating an enrolled participant's status."""

    status: str


class ReportAdverseEventRequest(BaseModel):
    """Validated adverse-event record attached to a study participant."""

    event_type: str
    description: str
    severity: AdverseSeverity


class RecordDataPointRequest(BaseModel):
    """Measurement entry recorded for an enrolled study participant."""

    session_id: str
    data_type: str
    values: dict[str, float]
    quality_score: float = Field(1.0, ge=0.0, le=1.0)


class CreatePublicationRequest(BaseModel):
    """Parameters for creating a draft publication linked to an owned study."""

    title: str
    authors: list[str]
    abstract: str = ""
    keywords: list[str] = Field(default_factory=list)


class UpdatePublicationRequest(BaseModel):
    """Payload for updating the status of a caller-owned publication."""

    status: str


_LOCK = RLock()
_studies: dict[str, dict[str, Any]] = {}
_researchers: dict[str, dict[str, Any]] = {}
_institutions: dict[str, dict[str, Any]] = {}
_data_points: dict[str, list[dict[str, Any]]] = {}


def _retire_participant(participant_id: str, participant: dict[str, Any]) -> None:
    """Remove the measurements and decrement the study's retained enrolment count."""
    _data_points.pop(participant_id, None)
    _studies[participant["study_id"]]["current_enrollment"] -= 1


def _retire_study(study_id: str, user_id: str) -> None:
    """Drop all records that become unreachable with this study."""
    for pid in _participants.keys_for(user_id):
        if _participants[pid]["study_id"] == study_id:
            del _participants[pid]
            _data_points.pop(pid, None)
    for store in (_publications, _irbs):
        store.discard(user_id, lambda row: row["study_id"] == study_id)


def _retire_researcher(researcher_id: str, user_id: str) -> None:
    """Remove the expired collaborator from the investigator's retained studies."""
    for sid in _study_owner.keys_for(user_id):
        study = _studies[sid]
        if researcher_id in study["collaborators"]:
            study["collaborators"] = [r for r in study["collaborators"] if r != researcher_id]


# Side indices leave the standalone responses unchanged.
_study_owner = owners_of(_studies, _retire_study)
_researcher_owner = owners_of(_researchers, _retire_researcher)
_institution_owner = owners_of(_institutions)


def _investigator(key: str, row: dict[str, Any]) -> str:
    """Resolve child records through their parent at insertion."""
    return _study_owner[row["study_id"]]


_participants = AccountRecords[str, dict[str, Any]](_investigator, _retire_participant)
_publications = AccountRecords[str, dict[str, Any]](_investigator)
_irbs = AccountRecords[str, dict[str, Any]](_investigator)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_protocol(value: str) -> ProtocolType:
    try:
        return ProtocolType(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid protocol type: {value}") from exc


def _parse_study_status(value: str) -> StudyStatus:
    try:
        return StudyStatus(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid study status: {value}") from exc


def _parse_access(value: str) -> DataAccessLevel:
    try:
        return DataAccessLevel(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid access level: {value}") from exc


def _parse_irb_status(value: str) -> IRBStatus:
    try:
        return IRBStatus(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid IRB status: {value}") from exc


def _parse_participant_status(value: str) -> ParticipantStatus:
    try:
        return ParticipantStatus(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid participant status: {value}") from exc


def _require_owned_study(study_id: str, user_id: str) -> dict[str, Any]:
    """Return the caller's own study, or 404 — indistinguishable from missing."""
    study = _studies.get(study_id)
    if study is None or _study_owner.get(study_id) != user_id:
        raise HTTPException(404, "Study not found")
    return study


def _require_owned_participant(participant_id: str, user_id: str) -> dict[str, Any]:
    """Return a participant whose study the caller owns, or 404."""
    participant = _participants.get(participant_id)
    if participant is None or _study_owner.get(participant["study_id"]) != user_id:
        raise HTTPException(404, "Participant not found")
    return participant


def _require_owned_researcher(researcher_id: str, user_id: str) -> dict[str, Any]:
    """Return the caller's own researcher record, or 404."""
    researcher = _researchers.get(researcher_id)
    if researcher is None or _researcher_owner.get(researcher_id) != user_id:
        raise HTTPException(404, "Researcher not found")
    return researcher


def _require_owned_publication(pub_id: str, user_id: str) -> dict[str, Any]:
    """Return a publication whose study the caller owns, or 404."""
    publication = _publications.get(pub_id)
    if publication is None or _study_owner.get(publication["study_id"]) != user_id:
        raise HTTPException(404, "Publication not found")
    return publication


# -----------------------------------------------------------------------------
# Routes — Status
# -----------------------------------------------------------------------------


@router.get("/status")
def get_research_platform_status(
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return caller-scoped counts of studies, researchers, institutions, and outputs."""
    with _LOCK:
        return {
            "service": "research-platform",
            "phase": 43,
            "available": True,
            "total_studies": len(_study_owner.keys_for(user_id)),
            "total_researchers": len(_researcher_owner.keys_for(user_id)),
            "total_institutions": len(_institution_owner.keys_for(user_id)),
            "total_participants": len(_participants.keys_for(user_id)),
            "total_publications": len(_publications.keys_for(user_id)),
        }


# -----------------------------------------------------------------------------
# Routes — Studies
# -----------------------------------------------------------------------------


@router.post("/studies")
def create_study(
    request: CreateStudyRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Validate protocol type and store a new caller-owned research study."""
    protocol = _parse_protocol(request.protocol_type)
    study_id = f"std_{uuid.uuid4().hex[:12]}"
    study: dict[str, Any] = {
        "id": study_id,
        "title": request.title,
        "short_title": request.short_title,
        "principal_investigator": request.principal_investigator,
        "lead_institution": request.lead_institution,
        "protocol_type": protocol.value,
        "description": request.description,
        "hypothesis": request.hypothesis,
        "target_enrollment": request.target_enrollment,
        "current_enrollment": 0,
        "status": StudyStatus.PLANNING.value,
        "data_access_level": DataAccessLevel.PRIVATE.value,
        "collaborators": [],
        "created_at": _now_iso(),
    }
    with _LOCK:
        _studies[study_id] = checked(study)
        _study_owner[study_id] = user_id
    return {"status": "created", "study_id": study_id, "title": study["title"]}


@router.get("/studies")
def list_studies(
    status: str | None = Query(None),
    institution: str | None = Query(None),
    pi: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List studies owned by the caller with optional status, institution, and PI filters."""
    st = _parse_study_status(status) if status else None
    with _LOCK:
        studies = [_studies[sid] for sid in _study_owner.keys_for(user_id)]
    if st is not None:
        studies = [s for s in studies if s["status"] == st.value]
    if institution is not None:
        studies = [s for s in studies if s["lead_institution"] == institution]
    if pi is not None:
        studies = [s for s in studies if s["principal_investigator"] == pi]
    return {
        "count": len(studies),
        "studies": [
            {
                "id": s["id"],
                "title": s["title"],
                "short_title": s["short_title"],
                "status": s["status"],
                "protocol_type": s["protocol_type"],
                "principal_investigator": s["principal_investigator"],
                "lead_institution": s["lead_institution"],
                "current_enrollment": s["current_enrollment"],
                "target_enrollment": s["target_enrollment"],
            }
            for s in studies
        ],
    }


@router.get("/studies/{study_id}")
def get_study(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return a copy of the caller's research study, or raise 404."""
    with _LOCK:
        study = _require_owned_study(study_id, user_id)
        return dict(study)


@router.patch("/studies/{study_id}/status")
def update_study_status(
    study_id: str,
    request: UpdateStudyStatusRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Transition the lifecycle status of a caller-owned research study."""
    new_status = _parse_study_status(request.status)
    with _LOCK:
        study = _require_owned_study(study_id, user_id)
        study["status"] = new_status.value
    return {"status": "updated", "new_status": new_status.value}


@router.get("/studies/{study_id}/statistics")
def get_study_statistics(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return enrolment rate and data-point totals for a caller-owned study."""
    with _LOCK:
        study = _require_owned_study(study_id, user_id)
        participant_ids = [
            p["id"] for p in _participants.values_for(user_id) if p["study_id"] == study_id
        ]
        participant_count = len(participant_ids)
        total_data_points = sum(len(_data_points.get(pid, [])) for pid in participant_ids)
    return {
        "study_id": study_id,
        "participant_count": participant_count,
        "enrollment_rate_percent": round(participant_count / study["target_enrollment"] * 100.0, 2)
        if study["target_enrollment"] > 0
        else 0.0,
        "total_data_points": total_data_points,
    }


@router.post("/studies/{study_id}/collaborators")
def add_collaborator(
    study_id: str,
    researcher_id: str = Query(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record a collaborator identifier on a caller-owned research study."""
    with _LOCK:
        study = _require_owned_study(study_id, user_id)
        if researcher_id not in study["collaborators"]:
            ids = [*study["collaborators"], researcher_id][-RECORDS_PER_ACCOUNT:]
            _studies[study_id] = checked({**study, "collaborators": ids})
    return {"status": "added", "researcher_id": researcher_id}


@router.post("/studies/{study_id}/share")
def share_study_access(
    study_id: str,
    request: ShareAccessRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update ``study_id``'s access level for a researcher owned by the same caller."""
    access = _parse_access(request.access_level)
    with _LOCK:
        study = _require_owned_study(study_id, user_id)
        if (
            _researchers.get(request.researcher_id) is None
            or _researcher_owner.get(request.researcher_id) != user_id
        ):
            raise HTTPException(404, "Study or researcher not found")
        study["data_access_level"] = access.value
    return {
        "status": "shared",
        "study_id": study_id,
        "researcher_id": request.researcher_id,
        "access_level": access.value,
    }


# -----------------------------------------------------------------------------
# Routes — Researchers
# -----------------------------------------------------------------------------


@router.post("/researchers")
def register_researcher(
    request: RegisterResearcherRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Store a new caller-owned researcher profile."""
    researcher_id = f"res_{uuid.uuid4().hex[:12]}"
    researcher = {
        "id": researcher_id,
        "name": request.name,
        "email": request.email,
        "institution": request.institution,
        "orcid": request.orcid,
        "role": request.role,
        "specializations": list(request.specializations),
        "registered_at": _now_iso(),
    }
    with _LOCK:
        _researchers[researcher_id] = checked(researcher)
        _researcher_owner[researcher_id] = user_id
    return {"status": "registered", "researcher_id": researcher_id, "name": researcher["name"]}


@router.get("/researchers/search")
def search_researchers(
    specialization: str = Query(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return caller-owned researcher profiles matching ``specialization``."""
    with _LOCK:
        matches = [
            r
            for r in _researchers.values()
            if _researcher_owner.get(r["id"]) == user_id and specialization in r["specializations"]
        ]
    return {"count": len(matches), "researchers": matches}


@router.get("/researchers/{researcher_id}")
def get_researcher(
    researcher_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return a copy of a caller-owned researcher profile, or raise 404."""
    with _LOCK:
        researcher = _require_owned_researcher(researcher_id, user_id)
        return dict(researcher)


@router.get("/researchers/{researcher_id}/dashboard")
def get_researcher_dashboard(
    researcher_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Summarise PI and collaborator study counts for a caller-owned researcher."""
    with _LOCK:
        researcher = _require_owned_researcher(researcher_id, user_id)
        studies = [_studies[sid] for sid in _study_owner.keys_for(user_id)]
        pi_studies = [s for s in studies if s["principal_investigator"] == researcher["name"]]
        collab_studies = [s for s in studies if researcher_id in s["collaborators"]]
    return {
        "researcher_id": researcher_id,
        "name": researcher["name"],
        "pi_study_count": len(pi_studies),
        "collaboration_count": len(collab_studies),
        "pi_studies": [s["id"] for s in pi_studies],
        "collaboration_studies": [s["id"] for s in collab_studies],
    }


# -----------------------------------------------------------------------------
# Routes — Institutions
# -----------------------------------------------------------------------------


@router.post("/institutions")
def register_institution(
    request: RegisterInstitutionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Store a new caller-owned research institution record."""
    institution_id = f"inst_{uuid.uuid4().hex[:12]}"
    institution = {
        "id": institution_id,
        "name": request.name,
        "country": request.country,
        "irb_name": request.irb_name,
        "irb_contact": request.irb_contact,
        "registered_at": _now_iso(),
    }
    with _LOCK:
        _institutions[institution_id] = checked(institution)
        _institution_owner[institution_id] = user_id
    return {"status": "registered", "institution_id": institution_id, "name": institution["name"]}


# -----------------------------------------------------------------------------
# Routes — IRB
# -----------------------------------------------------------------------------


@router.post("/studies/{study_id}/irb")
def submit_irb(
    study_id: str,
    request: SubmitIRBRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record an IRB submission for a caller-owned study and advance status to IRB review."""
    with _LOCK:
        study = _require_owned_study(study_id, user_id)
        irb_key = f"{study_id}:{request.irb_number}"
        submission = {
            "study_id": study_id,
            "irb_number": request.irb_number,
            "institution": request.institution,
            "status": IRBStatus.SUBMITTED.value,
            "submission_date": _now_iso(),
            "expiration_date": None,
        }
        _irbs[irb_key] = checked(submission)
        study["status"] = StudyStatus.IRB_REVIEW.value
    return {
        "status": "submitted",
        "irb_number": request.irb_number,
        "submission_date": _irbs[irb_key]["submission_date"],
    }


@router.patch("/studies/{study_id}/irb")
def update_irb(
    study_id: str,
    request: UpdateIRBRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update the review status and expiry date on a caller-owned IRB submission."""
    new_status = _parse_irb_status(request.status)
    with _LOCK:
        if _study_owner.get(study_id) != user_id:
            raise HTTPException(404, "Study or IRB not found")
        irb_key = f"{study_id}:{request.irb_number}"
        irb = _irbs.get(irb_key)
        if irb is None:
            raise HTTPException(404, "Study or IRB not found")
        _irbs[irb_key] = checked(
            {**irb, "status": new_status.value, "expiration_date": request.expiration_date}
        )
    return {"status": "updated", "irb_status": new_status.value}


# -----------------------------------------------------------------------------
# Routes — Participants
# -----------------------------------------------------------------------------


@router.post("/studies/{study_id}/participants")
def enroll_participant(
    study_id: str,
    request: EnrollParticipantRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Enrol a new participant record in a caller-owned research study."""
    with _LOCK:
        study = _require_owned_study(study_id, user_id)
        participant_id = f"p_{uuid.uuid4().hex[:12]}"
        participant = {
            "id": participant_id,
            "study_id": study_id,
            "status": ParticipantStatus.ENROLLED.value,
            "demographics": dict(request.demographics),
            "enrollment_date": _now_iso(),
            "sessions_completed": 0,
            "sessions_required": 10,
            "adverse_events": [],
        }
        _participants[participant_id] = checked(participant)
        study["current_enrollment"] += 1
    return {"status": "enrolled", "participant_id": participant_id, "study_id": study_id}


@router.get("/studies/{study_id}/participants")
def get_study_participants(
    study_id: str,
    status: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List participants enrolled in a caller-owned study, optionally filtered by status."""
    st = _parse_participant_status(status) if status else None
    with _LOCK:
        _require_owned_study(study_id, user_id)
        participants = [p for p in _participants.values_for(user_id) if p["study_id"] == study_id]
    if st is not None:
        participants = [p for p in participants if p["status"] == st.value]
    return {
        "count": len(participants),
        "participants": [
            {
                "id": p["id"],
                "status": p["status"],
                "enrollment_date": p["enrollment_date"],
                "sessions_completed": p["sessions_completed"],
                "sessions_required": p["sessions_required"],
            }
            for p in participants
        ],
    }


@router.patch("/participants/{participant_id}/status")
def update_participant_status(
    participant_id: str,
    request: UpdateParticipantRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update the enrolment status of a participant in a caller-owned study."""
    new_status = _parse_participant_status(request.status)
    with _LOCK:
        participant = _require_owned_participant(participant_id, user_id)
        participant["status"] = new_status.value
    return {"status": "updated", "participant_status": new_status.value}


@router.post("/participants/{participant_id}/session")
def record_participant_session(
    participant_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Increment the completed-session counter for a caller-owned participant."""
    with _LOCK:
        participant = _require_owned_participant(participant_id, user_id)
        participant["sessions_completed"] += 1
    return {"status": "recorded", "sessions_completed": participant["sessions_completed"]}


@router.post("/participants/{participant_id}/adverse-event")
def report_participant_adverse_event(
    participant_id: str,
    request: ReportAdverseEventRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Append a validated adverse event to a caller-owned study participant."""
    with _LOCK:
        participant = _require_owned_participant(participant_id, user_id)
        event = {
            "event_type": request.event_type,
            "description": request.description,
            "severity": request.severity.value,
            "reported_at": _now_iso(),
        }
        events = [*participant["adverse_events"], event][-RECORDS_PER_ACCOUNT:]
        participant.update(checked({**participant, "adverse_events": events}))
    return {"status": "reported", "severity": request.severity.value}


# -----------------------------------------------------------------------------
# Routes — Data points
# -----------------------------------------------------------------------------


@router.post("/participants/{participant_id}/data")
def record_data_point(
    participant_id: str,
    request: RecordDataPointRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Store a timestamped measurement entry for a caller-owned study participant."""
    with _LOCK:
        _require_owned_participant(participant_id, user_id)
        data_point_id = f"dp_{uuid.uuid4().hex[:12]}"
        entry = {
            "id": data_point_id,
            "participant_id": participant_id,
            "session_id": request.session_id,
            "data_type": request.data_type,
            "values": dict(request.values),
            "quality_score": request.quality_score,
            "timestamp": _now_iso(),
        }
        checked(entry)
        points = _data_points.setdefault(participant_id, [])
        points.append(entry)
        del points[:-RECORDS_PER_ACCOUNT]
    return {
        "status": "recorded",
        "data_point_id": data_point_id,
        "timestamp": entry["timestamp"],
    }


@router.get("/participants/{participant_id}/data")
def get_participant_data(
    participant_id: str,
    data_type: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return measurement entries recorded for a caller-owned participant."""
    with _LOCK:
        _require_owned_participant(participant_id, user_id)
        data = list(_data_points.get(participant_id, ()))
    if data_type is not None:
        data = [dp for dp in data if dp["data_type"] == data_type]
    return {"count": len(data), "data_points": data}


@router.get("/studies/{study_id}/export")
def export_study_data(
    study_id: str,
    format: str = Query("csv"),
    include_demographics: bool = Query(False),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return export metadata counts for a caller-owned study in the requested format."""
    with _LOCK:
        _require_owned_study(study_id, user_id)
    try:
        fmt = ExportFormat(format.lower())
    except ValueError:
        fmt = ExportFormat.CSV
    with _LOCK:
        participants = [p for p in _participants.values_for(user_id) if p["study_id"] == study_id]
        total_data_points = sum(len(_data_points.get(p["id"], [])) for p in participants)
    return {
        "study_id": study_id,
        "format": fmt.value,
        "include_demographics": include_demographics,
        "participant_count": len(participants),
        "data_point_count": total_data_points,
        "exported_at": _now_iso(),
    }


# -----------------------------------------------------------------------------
# Routes — Publications
# -----------------------------------------------------------------------------


@router.post("/studies/{study_id}/publications")
def create_publication(
    study_id: str,
    request: CreatePublicationRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a draft publication record associated with a caller-owned study."""
    with _LOCK:
        _require_owned_study(study_id, user_id)
        pub_id = f"pub_{uuid.uuid4().hex[:12]}"
        publication = {
            "id": pub_id,
            "study_id": study_id,
            "title": request.title,
            "authors": list(request.authors),
            "abstract": request.abstract,
            "keywords": list(request.keywords),
            "status": "draft",
            "created_at": _now_iso(),
        }
        _publications[pub_id] = checked(publication)
    return {"status": "created", "publication_id": pub_id, "title": request.title}


@router.patch("/publications/{pub_id}")
def update_publication(
    pub_id: str,
    request: UpdatePublicationRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update the status field of a publication linked to a caller-owned study."""
    with _LOCK:
        publication = _require_owned_publication(pub_id, user_id)
        _publications[pub_id] = checked({**publication, "status": request.status})
    return {"status": "updated", "publication_id": pub_id, "new_status": request.status}


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s studies, participants, data points, publications, IRBs, and profiles."""
    removed = 0
    with _LOCK:
        for pid in _participants.keys_for(user_id):
            del _participants[pid]
            removed += 1 + len(_data_points.pop(pid, ()))
        for children in (_irbs, _publications):
            for key in children.keys_for(user_id):
                del children[key]
                removed += 1
        for owners, store in (
            (_study_owner, _studies),
            (_researcher_owner, _researchers),
            (_institution_owner, _institutions),
        ):
            owned = owners.keys_for(user_id)
            for key in owned:
                del owners[key]
                del store[key]
                removed += 1
    return removed
