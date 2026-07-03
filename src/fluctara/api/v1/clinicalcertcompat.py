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

**Caveats (lead first):**
- All regulatory content is static reference data, not legal advice.
- Insurance reimbursement uses nominal rate multipliers — real payer
  contracts are not consulted.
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

router = APIRouter(prefix="/api/v3/clinical-cert", tags=["clinical-cert"])


class RegulatoryRegion(StrEnum):
    FDA = "fda"
    EU = "eu"
    PMDA = "pmda"
    NMPA = "nmpa"
    HC = "hc"
    TGA = "tga"


class DeviceClass(StrEnum):
    CLASS_I = "class_i"
    CLASS_II = "class_ii"
    CLASS_III = "class_iii"


class ClinicalTrialPhase(StrEnum):
    PHASE_0 = "phase_0"
    PHASE_I = "phase_i"
    PHASE_II = "phase_ii"
    PHASE_III = "phase_iii"
    PHASE_IV = "phase_iv"


class TrialStatus(StrEnum):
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

_INSURANCE_CODES: dict[str, list[dict[str, Any]]] = {
    "biofeedback": [
        {
            "code": "90901",
            "code_system": "CPT",
            "description": "Biofeedback training, any modality",
            "unit": "session",
            "rate": 85.0,
        },
        {
            "code": "90875",
            "code_system": "CPT",
            "description": "Individual psychophysiological therapy incorporating biofeedback",
            "unit": "session",
            "rate": 110.0,
        },
    ],
    "neurofeedback": [
        {
            "code": "90876",
            "code_system": "CPT",
            "description": "Individual psychophysiological therapy, 45 min",
            "unit": "session",
            "rate": 130.0,
        }
    ],
    "telehealth": [
        {
            "code": "99441",
            "code_system": "CPT",
            "description": "Telephone evaluation, 5-10 min",
            "unit": "call",
            "rate": 30.0,
        }
    ],
}

_PAYER_MULTIPLIERS: dict[str, float] = {
    "medicare": 1.0,
    "commercial": 1.15,
    "medicaid": 0.78,
    "self_pay": 0.9,
}


class SubmissionRequest(BaseModel):
    region: str
    device_class: str = "class_ii"
    submission_type: str = "510k"
    product_code: str = "HCC"


class TrialCreateRequest(BaseModel):
    template: str = "efficacy_study"
    sponsor: str
    principal_investigator: str
    sites: list[dict[str, Any]]


class EnrollmentRequest(BaseModel):
    participant_id: str
    consent_date: str
    demographics: dict[str, Any]


class AdverseEventRequest(BaseModel):
    participant_id: str
    event_type: str
    severity: str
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
    return {
        "roadmap": [
            {"phase": "preclinical", "duration_months": 6, "status": "complete"},
            {"phase": "fda_510k", "duration_months": 9, "status": "in_progress"},
            {"phase": "ce_marking", "duration_months": 12, "status": "planned"},
            {"phase": "pmda_submission", "duration_months": 18, "status": "planned"},
            {"phase": "post_market_surveillance", "duration_months": 60, "status": "planned"},
        ],
        "current_phase": "fda_510k",
        "generated_at": _now_iso(),
    }


@router.get("/regulatory/fda/510k-checklist")
def get_510k_checklist() -> dict[str, Any]:
    return {
        "checklist": [
            {"item": "Device description", "complete": True},
            {"item": "Substantial equivalence statement", "complete": True},
            {"item": "Indications for use", "complete": False},
            {"item": "Performance testing", "complete": False},
            {"item": "Software documentation (IEC 62304)", "complete": False},
            {"item": "Cybersecurity plan", "complete": False},
            {"item": "Biocompatibility", "complete": True},
            {"item": "Usability engineering file", "complete": False},
            {"item": "Clinical data (if required)", "complete": False},
            {"item": "Labeling", "complete": True},
        ]
    }


@router.get("/regulatory/eu/ce-requirements")
def get_ce_requirements() -> dict[str, Any]:
    return {
        "requirements": [
            {"regulation": "EU MDR 2017/745", "applicable": True},
            {"notified_body": "required for Class IIa+", "applicable": True},
            {"udi": "Unique Device Identification required", "applicable": True},
            {"eudamed": "Registration required", "applicable": True},
            {"technical_file": "Complete technical documentation required", "applicable": True},
            {"clinical_evaluation": "Clinical evaluation report required", "applicable": True},
            {"post_market": "PMS and PMCF plans required", "applicable": True},
        ]
    }


@router.get("/regulatory/gap-analysis/{region}")
def get_compliance_gap_analysis(region: str) -> dict[str, Any]:
    reg = _parse_region(region)
    return {
        "region": reg.value,
        "gaps": [
            {"area": "clinical_data", "severity": "medium", "estimated_effort_weeks": 12},
            {"area": "software_documentation", "severity": "low", "estimated_effort_weeks": 4},
            {"area": "cybersecurity", "severity": "high", "estimated_effort_weeks": 8},
        ],
        "readiness_score": 0.62,
    }


@router.post("/regulatory/submission")
def create_submission(
    request: SubmissionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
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
    return {"templates": dict(_TRIAL_TEMPLATES)}


@router.post("/trials")
def create_trial(
    request: TrialCreateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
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
    with _LOCK:
        trial = _owned_trial(trial_id, user_id)
        if trial is None:
            raise HTTPException(404, "Trial not found")
        trial["adverse_events"] += 1
    return {
        "status": "reported",
        "trial_id": trial_id,
        "event_type": request.event_type,
        "severity": request.severity,
    }


# -----------------------------------------------------------------------------
# Routes — Insurance
# -----------------------------------------------------------------------------


@router.get("/insurance/codes")
def get_insurance_codes(service_type: str = Query("biofeedback")) -> dict[str, Any]:
    codes = _INSURANCE_CODES.get(service_type, [])
    return {"codes": codes, "service_type": service_type}


@router.post("/insurance/calculate")
def calculate_reimbursement(
    code: str = Body(...),
    units: int = Body(..., ge=1),
    payer: str = Body(...),
) -> dict[str, Any]:
    # Find the code across all service types
    matched: dict[str, Any] | None = None
    for service_codes in _INSURANCE_CODES.values():
        for entry in service_codes:
            if entry["code"] == code:
                matched = entry
                break
        if matched:
            break
    if matched is None:
        raise HTTPException(404, f"Code not found: {code}")
    multiplier = _PAYER_MULTIPLIERS.get(payer.lower(), 1.0)
    base_amount = float(matched["rate"]) * units
    reimbursement = round(base_amount * multiplier, 2)
    return {
        "code": code,
        "units": units,
        "payer": payer,
        "base_amount": round(base_amount, 2),
        "multiplier": multiplier,
        "reimbursement": reimbursement,
    }


# -----------------------------------------------------------------------------
# Routes — Status
# -----------------------------------------------------------------------------


@router.get("/status")
def get_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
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
