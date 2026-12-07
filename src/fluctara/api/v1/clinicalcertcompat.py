# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Certification Standalone Compatibility (Batch D)
"""Standalone-compatible /api/v3/clinical-cert/* routes.

Ports the 13 routes exposed by `add_phase23_25_endpoints.py` in the CCW
standalone application — regulatory roadmap, FDA 510(k) checklist, CE
marking, gap analysis, submissions, clinical trial templates and
lifecycle, insurance code lookup, reimbursement calculation, and
status.

**Regulatory content is reference material, not a claim about Fluctara.** The roadmap,
the 510(k) contents and the EU requirements come from
:mod:`fluctara.clinicalcert.reference`, which cites the standard or article behind each
item, and every regulatory answer carries ``regulatory_status``: no submission has been
made, there is no clearance and no CE marking. Earlier versions published phases with
statuses ("preclinical complete", "FDA 510(k) in progress"), a checklist with items
ticked, and a gap analysis with severities, effort weeks and a readiness score of 0.62 —
none of which anything had assessed. The gap analysis now answers 501.

**Caveats (lead first):**
- Reference content is not legal or regulatory advice.
- No reimbursement amount is calculated: no fee schedule is loaded, so the route answers
  501 and the codes are published without rates.
- Trial lifecycle is in-memory; no real IRB or CRF tracking.
- No real FDA / EU MDR / PMDA submissions are generated.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel

from fluctara.api.v1.deps import get_current_user_id
from fluctara.clinicalcert.reference import (
    FDA_510K_CONTENTS,
    NO_FEE_SCHEDULE,
    REGULATORY_STATUS,
    certification_route,
    mdr_requirements,
    procedure_codes,
    procedure_codes_naming,
)
from fluctara.contracts.self_tracking_study import AdverseSeverity

router = APIRouter(prefix="/api/v3/clinical-cert", tags=["clinical-cert"])


class RegulatoryRegion(StrEnum):
    """Regulatory jurisdictions recognised by the reference certification routes."""

    FDA = "fda"
    EU = "eu"
    PMDA = "pmda"
    NMPA = "nmpa"
    HC = "hc"
    TGA = "tga"


class DeviceClass(StrEnum):
    """Medical-device risk classifications used in draft submission records."""

    CLASS_I = "class_i"
    CLASS_II = "class_ii"
    CLASS_III = "class_iii"


class ClinicalTrialPhase(StrEnum):
    """Clinical trial phases used by the built-in study templates."""

    PHASE_0 = "phase_0"
    PHASE_I = "phase_i"
    PHASE_II = "phase_ii"
    PHASE_III = "phase_iii"
    PHASE_IV = "phase_iv"


class TrialStatus(StrEnum):
    """Lifecycle states for in-memory clinical certification trials."""

    PLANNING = "planning"
    RECRUITING = "recruiting"
    ACTIVE = "active"
    COMPLETED = "completed"
    TERMINATED = "terminated"


_TRIAL_TEMPLATES: dict[str, dict[str, Any]] = {
    "efficacy_study": {
        "title": "Efficacy Study",
        "phase": ClinicalTrialPhase.PHASE_II.value,
        "target_enrollment": 60,
        "primary_endpoint": "mean_effectiveness_score",
        "duration_weeks": 12,
    },
    "safety_study": {
        "title": "Safety Study",
        "phase": ClinicalTrialPhase.PHASE_I.value,
        "target_enrollment": 30,
        "primary_endpoint": "adverse_event_rate",
        "duration_weeks": 8,
    },
    "pivotal_trial": {
        "title": "Pivotal Trial",
        "phase": ClinicalTrialPhase.PHASE_III.value,
        "target_enrollment": 250,
        "primary_endpoint": "composite_outcome",
        "duration_weeks": 52,
    },
    "post_market": {
        "title": "Post-Market Surveillance",
        "phase": ClinicalTrialPhase.PHASE_IV.value,
        "target_enrollment": 500,
        "primary_endpoint": "long_term_safety",
        "duration_weeks": 104,
    },
}


class SubmissionRequest(BaseModel):
    """Parameters for recording a caller-owned draft regulatory submission."""

    region: str
    device_class: str = "class_ii"
    submission_type: str = "510k"
    product_code: str = "HCC"


class TrialCreateRequest(BaseModel):
    """Parameters for instantiating a caller-owned trial from a named template."""

    template: str = "efficacy_study"
    sponsor: str
    principal_investigator: str
    sites: list[dict[str, Any]]


class EnrollmentRequest(BaseModel):
    """Participant consent and demographic payload for trial enrolment."""

    participant_id: str
    consent_date: str
    demographics: dict[str, Any]


class AdverseEventRequest(BaseModel):
    """Validated adverse-event payload recorded against an owned trial."""

    participant_id: str
    event_type: str
    severity: AdverseSeverity
    description: str
    onset_date: str


_LOCK = RLock()
_submissions: dict[str, dict[str, Any]] = {}
_trials: dict[str, dict[str, Any]] = {}
# A trial / submission belongs to whoever created it. Ported from the single-user
# standalone, this surface had no owner concept, so any authenticated caller who
# learned a trial id could read its metrics and tamper with its enrolment and
# adverse-event counters. The side tables below confine each record to its creator
# without altering the wire response.
_trial_owners: dict[str, str] = {}
_submission_owners: dict[str, str] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _owned_trial(trial_id: str, user_id: str) -> dict[str, Any] | None:
    # Caller must hold _LOCK. A trial owned by another investigator is reported as
    # absent (identical to a missing id) so trial ids cannot be probed.
    trial = _trials.get(trial_id)
    if trial is None or _trial_owners.get(trial_id) != user_id:
        return None
    return trial


def _parse_region(value: str) -> RegulatoryRegion:
    try:
        return RegulatoryRegion(value.lower())
    except ValueError as exc:
        raise HTTPException(400, f"Invalid region: {value}") from exc


# -----------------------------------------------------------------------------
# Routes — Roadmap + Regulatory
# -----------------------------------------------------------------------------


@router.get("/roadmap")
def get_certification_roadmap() -> dict[str, Any]:
    """Return the steps a certification route takes, with the rules that set them."""
    return {
        "roadmap": certification_route(),
        "regulatory_status": REGULATORY_STATUS,
        "generated_at": _now_iso(),
    }


@router.get("/regulatory/fda/510k-checklist")
def get_510k_contents() -> dict[str, Any]:
    """List what a 510(k) submission contains; nothing here is claimed to be prepared."""
    return {
        "checklist": [{"item": item} for item in FDA_510K_CONTENTS],
        "regulatory_status": REGULATORY_STATUS,
    }


@router.get("/regulatory/eu/ce-requirements")
def get_ce_requirements() -> dict[str, Any]:
    """List what Regulation (EU) 2017/745 requires, each with the article that says so.

    Whether the Regulation applies to a given product depends on its intended purpose and
    classification; the earlier answer marked every requirement ``applicable: true``, which
    decided that question for Fluctara without anyone having assessed it.
    """
    return {
        "requirements": mdr_requirements(),
        "regulatory_status": REGULATORY_STATUS,
    }


@router.get("/regulatory/gap-analysis/{region}")
def get_compliance_gap_analysis(region: str) -> dict[str, Any]:
    """Refuse a gap analysis; nothing here inspects the product or its documentation.

    The earlier answer named three gaps with severities, effort in weeks and a readiness
    score of 0.62, all fixed values. A real analysis compares the technical documentation
    against the requirements of the chosen route, which is work for the people who hold it.
    """
    _parse_region(region)
    raise HTTPException(
        501,
        "No gap analysis is performed: nothing here inspects the product, its technical "
        "documentation or its quality system. " + REGULATORY_STATUS,
    )


@router.post("/regulatory/submission")
def create_submission(
    request: SubmissionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Validate region and device class, then store a caller-owned draft submission."""
    reg = _parse_region(request.region)
    try:
        device_class = DeviceClass(request.device_class)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid device class: {request.device_class}") from exc
    submission_id = f"sub_{uuid.uuid4().hex[:12]}"
    submission = {
        "submission_id": submission_id,
        "region": reg.value,
        "device_class": device_class.value,
        "submission_type": request.submission_type,
        "product_code": request.product_code,
        "status": "draft",
        "submission_date": _now_iso(),
    }
    with _LOCK:
        _submissions[submission_id] = submission
        _submission_owners[submission_id] = user_id
    return submission


# -----------------------------------------------------------------------------
# Routes — Clinical Trials
# -----------------------------------------------------------------------------


@router.get("/trials/templates")
def get_trial_templates() -> dict[str, Any]:
    """Return the static catalogue of clinical trial design templates."""
    return {"templates": dict(_TRIAL_TEMPLATES)}


@router.post("/trials")
def create_trial(
    request: TrialCreateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Instantiate a caller-owned clinical trial record from ``request.template``."""
    if request.template not in _TRIAL_TEMPLATES:
        raise HTTPException(400, f"Unknown template: {request.template}")
    template = _TRIAL_TEMPLATES[request.template]
    trial_id = f"trial_{uuid.uuid4().hex[:12]}"
    trial = {
        "trial_id": trial_id,
        "title": template["title"],
        "phase": template["phase"],
        "target_enrollment": template["target_enrollment"],
        "sponsor": request.sponsor,
        "principal_investigator": request.principal_investigator,
        "sites": list(request.sites),
        "status": TrialStatus.PLANNING.value,
        "enrollment": 0,
        "adverse_events": 0,
        "created_at": _now_iso(),
    }
    with _LOCK:
        _trials[trial_id] = trial
        _trial_owners[trial_id] = user_id
    return trial


@router.get("/trials/{trial_id}/metrics")
def get_trial_metrics(
    trial_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return enrolment and adverse-event counters for a caller-owned trial."""
    with _LOCK:
        trial = _owned_trial(trial_id, user_id)
    if trial is None:
        raise HTTPException(404, "Trial not found")
    enrollment_rate = (
        trial["enrollment"] / trial["target_enrollment"] * 100.0
        if trial["target_enrollment"] > 0
        else 0.0
    )
    return {
        "trial_id": trial_id,
        "enrollment": trial["enrollment"],
        "target_enrollment": trial["target_enrollment"],
        "enrollment_rate_percent": round(enrollment_rate, 2),
        "adverse_events": trial["adverse_events"],
        "status": trial["status"],
    }


@router.post("/trials/{trial_id}/enroll")
def enroll_trial_participant(
    trial_id: str,
    request: EnrollmentRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Increment enrolment on a caller-owned trial until target capacity is met."""
    with _LOCK:
        trial = _owned_trial(trial_id, user_id)
        if trial is None:
            raise HTTPException(400, "Trial not found")
        if trial["enrollment"] >= trial["target_enrollment"]:
            raise HTTPException(400, "Trial is at target enrollment")
        trial["enrollment"] += 1
        if trial["status"] == TrialStatus.PLANNING.value:
            trial["status"] = TrialStatus.RECRUITING.value
    return {
        "success": True,
        "trial_id": trial_id,
        "participant_id": request.participant_id,
        "enrollment": trial["enrollment"],
    }


@router.post("/trials/{trial_id}/adverse-event")
def report_adverse_event(
    trial_id: str,
    request: AdverseEventRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Increment the adverse-event counter on a caller-owned clinical trial."""
    with _LOCK:
        trial = _owned_trial(trial_id, user_id)
        if trial is None:
            raise HTTPException(404, "Trial not found")
        trial["adverse_events"] += 1
    return {
        "status": "reported",
        "trial_id": trial_id,
        "event_type": request.event_type,
        "severity": request.severity.value,
    }


# -----------------------------------------------------------------------------
# Routes — Insurance
# -----------------------------------------------------------------------------


@router.get("/insurance/codes")
def get_insurance_codes(service_type: str = Query("biofeedback")) -> dict[str, Any]:
    """Return the reference codes whose descriptor names ``service_type``, without rates.

    Each code carries ``also_requires``. This surface used to keep its own table that
    gave ``biofeedback`` 90901 and 90875 and ``neurofeedback`` 90876, with no source for
    either choice. It now applies the descriptor rule shared with ``/api/v1``: biofeedback
    names all three codes and no descriptor names neurofeedback.
    """
    return {"codes": procedure_codes_naming(service_type), "service_type": service_type}


@router.post("/insurance/calculate")
def calculate_reimbursement(
    code: str = Body(...),
    units: int = Body(..., ge=1),
    payer: str = Body(...),
) -> dict[str, Any]:
    """Refuse to state a reimbursement amount; no fee schedule is loaded.

    The earlier answer multiplied an invented rate by an invented payer multiplier and
    published the result as money.
    """
    known = {entry["code"] for entry in procedure_codes()}
    if code not in known:
        raise HTTPException(404, f"Code not found: {code}")
    del units, payer
    raise HTTPException(501, NO_FEE_SCHEDULE)


# -----------------------------------------------------------------------------
# Routes — Status
# -----------------------------------------------------------------------------


@router.get("/status")
def get_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return caller-scoped submission and trial counts for clinical certification."""
    with _LOCK:
        submission_count = sum(1 for owner in _submission_owners.values() if owner == user_id)
        trial_count = sum(1 for owner in _trial_owners.values() if owner == user_id)
    return {
        "phase": 23,
        "name": "Clinical Certification",
        "status": "active",
        "features": [
            "fda_pathway",
            "ce_marking",
            "clinical_trials",
            "insurance_codes",
        ],
        "total_submissions": submission_count,
        "total_trials": trial_count,
    }


def erase_user_data(user_id: str) -> int:
    """Erase process-memory clinical certification trials and submissions owned by ``user_id``."""
    removed = 0
    with _LOCK:
        owned_trials = [tid for tid, owner in _trial_owners.items() if owner == user_id]
        for tid in owned_trials:
            del _trial_owners[tid]
            del _trials[tid]
            removed += 1
        owned_subs = [sid for sid, owner in _submission_owners.items() if owner == user_id]
        for sid in owned_subs:
            del _submission_owners[sid]
            del _submissions[sid]
            removed += 1
    return removed
