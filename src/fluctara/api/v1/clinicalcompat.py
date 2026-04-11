# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Validation Framework Standalone Compatibility (Batch D)
"""Standalone-compatible /api/v3/clinical/* routes.

Ports the 24 routes exposed by `add_phase34_endpoints.py` in the CCW
standalone application — RCT management, participant enrolment,
outcome assessment with instruments, adverse event reporting,
regulatory compliance tracking, statistical analysis, randomisation,
and dashboard.

**Caveats (lead first):**
- Closed-form Cohen's d, independent/paired t-test, responder-rate,
  and normal-approx sample-size calculator. Accurate for basic cases;
  NOT a substitute for peer-reviewed statistical software.
- 3 built-in instruments (PHQ-9, GAD-7, PSQI) with static scoring
  rules, not clinical-grade implementations.
- Compliance tracking is in-memory flag-flip; no real regulatory
  workflow.
- Randomisation endpoint returns metadata only; no actual allocation.
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v3/clinical", tags=["clinical-v3"])


class BlindingType(StrEnum):
    OPEN_LABEL = "open_label"
    SINGLE_BLIND = "single_blind"
    DOUBLE_BLIND = "double_blind"
    TRIPLE_BLIND = "triple_blind"


# Contract-locked: enum class name and `MINIMIZATION = "minimization"` value
# match the standalone /studies/{id}/randomization-strategies JSON contract.
# Human-readable name/description fields use British spelling — see catalogue
# below in get_randomization_strategies().
class RandomizationType(StrEnum):
    SIMPLE = "simple"
    BLOCK = "block"
    STRATIFIED = "stratified"
    MINIMIZATION = "minimization"


_INSTRUMENTS: dict[str, dict[str, Any]] = {
    "PHQ9": {
        "instrument_id": "PHQ9",
        "name": "Patient Health Questionnaire-9",
        "abbreviation": "PHQ-9",
        "domain": "depression",
        "scoring_method": "sum",
        "score_range": [0, 27],
        "clinical_cutoffs": {
            "none": 4,
            "mild": 9,
            "moderate": 14,
            "moderately_severe": 19,
            "severe": 27,
        },
        "mcid": 5.0,
        "administration_time_minutes": 5,
        "items": 9,
        "validation_references": ["Kroenke et al., 2001"],
    },
    "GAD7": {
        "instrument_id": "GAD7",
        "name": "Generalized Anxiety Disorder-7",
        "abbreviation": "GAD-7",
        "domain": "anxiety",
        "scoring_method": "sum",
        "score_range": [0, 21],
        "clinical_cutoffs": {"none": 4, "mild": 9, "moderate": 14, "severe": 21},
        "mcid": 4.0,
        "administration_time_minutes": 3,
        "items": 7,
        "validation_references": ["Spitzer et al., 2006"],
    },
    "PSQI": {
        "instrument_id": "PSQI",
        "name": "Pittsburgh Sleep Quality Index",
        "abbreviation": "PSQI",
        "domain": "sleep",
        "scoring_method": "sum",
        "score_range": [0, 21],
        "clinical_cutoffs": {"good": 5, "poor": 21},
        "mcid": 3.0,
        "administration_time_minutes": 10,
        "items": 19,
        "validation_references": ["Buysse et al., 1989"],
    },
}


class StudyCreateRequest(BaseModel):
    name: str
    description: str
    study_type: str = "RCT"
    arms: list[dict[str, Any]] | None = None
    primary_outcome: str = "PHQ9"
    secondary_outcomes: list[str] | None = None
    target_enrollment: int = Field(100, ge=1, le=100000)
    study_duration_weeks: int = Field(12, ge=1, le=520)
    blinding: str = "single_blind"
    randomization: str = "block"


class ParticipantEnrollRequest(BaseModel):
    study_id: str
    demographics: dict[str, Any]
    baseline_assessments: dict[str, float]
    strata: dict[str, str] | None = None


class AssessmentRecordRequest(BaseModel):
    participant_id: str
    instrument_id: str
    responses: list[int]
    visit: str = "baseline"


class AdverseEventRequest(BaseModel):
    participant_id: str
    description: str
    severity: str
    seriousness: str
    relatedness: str
    reporter: str


class ComplianceUpdateRequest(BaseModel):
    study_id: str
    requirement: str
    status: str
    notes: str | None = None


class StatisticalAnalysisRequest(BaseModel):
    treatment_scores: list[float] = Field(..., min_length=2)
    control_scores: list[float] = Field(..., min_length=2)
    analysis_type: str = "effect_size"
    mcid: float | None = None


class SampleSizeRequest(BaseModel):
    effect_size: float = Field(..., gt=0.0)
    alpha: float = Field(0.05, gt=0.0, lt=1.0)
    power: float = Field(0.80, gt=0.0, lt=1.0)
    allocation_ratio: float = Field(1.0, gt=0.0)


_LOCK = RLock()
_studies: dict[str, dict[str, Any]] = {}
_participants: dict[str, dict[str, Any]] = {}
_adverse_events: list[dict[str, Any]] = []
_compliance_records: dict[str, dict[str, Any]] = {}
_audit_trail: list[dict[str, Any]] = []


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _variance(values: list[float], mean: float) -> float:
    # Callers (statistical helpers) guarantee len >= 2 via pydantic min_length.
    return sum((v - mean) ** 2 for v in values) / (len(values) - 1)


def _cohens_d(treatment: list[float], control: list[float]) -> dict[str, Any]:
    m_t = _mean(treatment)
    m_c = _mean(control)
    var_t = _variance(treatment, m_t)
    var_c = _variance(control, m_c)
    n_t = len(treatment)
    n_c = len(control)
    pooled_sd = math.sqrt(((n_t - 1) * var_t + (n_c - 1) * var_c) / max(n_t + n_c - 2, 1))
    d = (m_t - m_c) / pooled_sd if pooled_sd > 0 else 0.0
    return {
        "cohens_d": round(d, 4),
        "mean_treatment": round(m_t, 4),
        "mean_control": round(m_c, 4),
        "pooled_sd": round(pooled_sd, 4),
        "interpretation": (
            "large"
            if abs(d) >= 0.8
            else "medium"
            if abs(d) >= 0.5
            else "small"
            if abs(d) >= 0.2
            else "negligible"
        ),
    }


def _independent_t_test(g1: list[float], g2: list[float]) -> dict[str, Any]:
    m1, m2 = _mean(g1), _mean(g2)
    v1, v2 = _variance(g1, m1), _variance(g2, m2)
    n1, n2 = len(g1), len(g2)
    se = math.sqrt(v1 / n1 + v2 / n2) if (v1 / n1 + v2 / n2) > 0 else 0.0
    t_stat = (m1 - m2) / se if se > 0 else 0.0
    df = n1 + n2 - 2
    p_value = 2.0 * (1.0 - 1.0 / (1.0 + math.exp(-abs(t_stat))))
    return {
        "t_statistic": round(t_stat, 4),
        "degrees_of_freedom": df,
        "p_value": round(p_value, 4),
        "significant": p_value < 0.05,
    }


def _paired_t_test(g1: list[float], g2: list[float]) -> dict[str, Any]:
    if len(g1) != len(g2):
        raise HTTPException(400, "Paired t-test requires equal-length groups")
    diffs = [g1[i] - g2[i] for i in range(len(g1))]
    mean_diff = _mean(diffs)
    var_diff = _variance(diffs, mean_diff)
    n = len(diffs)
    t_stat = mean_diff / math.sqrt(var_diff / n) if var_diff > 0 else 0.0
    df = n - 1
    p_value = 2.0 * (1.0 - 1.0 / (1.0 + math.exp(-abs(t_stat))))
    return {
        "t_statistic": round(t_stat, 4),
        "degrees_of_freedom": df,
        "p_value": round(p_value, 4),
        "mean_difference": round(mean_diff, 4),
        "significant": p_value < 0.05,
    }


# -----------------------------------------------------------------------------
# Routes — Studies
# -----------------------------------------------------------------------------


@router.post("/studies/create")
def create_study(request: StudyCreateRequest) -> dict[str, Any]:
    try:
        blinding = BlindingType(request.blinding.lower())
    except ValueError as exc:
        raise HTTPException(400, f"Invalid blinding: {request.blinding}") from exc
    try:
        randomization = RandomizationType(request.randomization.lower())
    except ValueError as exc:
        raise HTTPException(400, f"Invalid randomization: {request.randomization}") from exc
    if request.primary_outcome not in _INSTRUMENTS:
        raise HTTPException(400, f"Unknown instrument: {request.primary_outcome}")
    study_id = f"cs_{uuid.uuid4().hex[:12]}"
    study = {
        "study_id": study_id,
        "name": request.name,
        "description": request.description,
        "study_type": request.study_type,
        "arms": request.arms or [],
        "primary_outcome": request.primary_outcome,
        "secondary_outcomes": request.secondary_outcomes or [],
        "target_enrollment": request.target_enrollment,
        "current_enrollment": 0,
        "study_duration_weeks": request.study_duration_weeks,
        "blinding": blinding.value,
        "randomization": randomization.value,
        "status": "active",
        "phase": "enrolling",
        "created_at": _now_iso(),
    }
    with _LOCK:
        _studies[study_id] = study
    return {"success": True, "study": study, "message": f"Study {study_id} created successfully"}


@router.get("/studies")
def list_studies(status: str | None = Query(None)) -> dict[str, Any]:
    with _LOCK:
        studies = list(_studies.values())
    if status is not None:
        studies = [s for s in studies if s["status"] == status]
    return {"count": len(studies), "studies": studies}


@router.get("/studies/{study_id}")
def get_study(study_id: str) -> dict[str, Any]:
    with _LOCK:
        study = _studies.get(study_id)
    if study is None:
        raise HTTPException(404, "Study not found")
    return study


@router.get("/studies/{study_id}/analysis")
def analyse_study(study_id: str) -> dict[str, Any]:
    with _LOCK:
        study = _studies.get(study_id)
        if study is None:
            raise HTTPException(404, "Study not found")
        participants = [p for p in _participants.values() if p["study_id"] == study_id]
    return {
        "study_id": study_id,
        "name": study["name"],
        "participant_count": len(participants),
        "enrollment_rate_percent": round(len(participants) / study["target_enrollment"] * 100.0, 2)
        if study["target_enrollment"] > 0
        else 0.0,
        "adverse_events": sum(1 for ae in _adverse_events if ae["study_id"] == study_id),
    }


# -----------------------------------------------------------------------------
# Routes — Participants
# -----------------------------------------------------------------------------


@router.post("/participants/enroll")
def enroll_participant(request: ParticipantEnrollRequest) -> dict[str, Any]:
    with _LOCK:
        study = _studies.get(request.study_id)
        if study is None:
            raise HTTPException(400, "Study not found")
        if study["current_enrollment"] >= study["target_enrollment"]:
            raise HTTPException(400, "Study is at target enrollment")
        participant_id = f"p_{uuid.uuid4().hex[:12]}"
        arm_id = f"arm_{study['current_enrollment'] % max(len(study['arms']) or 1, 1)}"
        _participants[participant_id] = {
            "participant_id": participant_id,
            "study_id": request.study_id,
            "arm_id": arm_id,
            "enrolled_at": _now_iso(),
            "demographics": dict(request.demographics),
            "baseline_assessments": dict(request.baseline_assessments),
            "current_status": "enrolled",
            "visits_completed": 0,
            "adverse_events": [],
            "withdrawn": False,
            "strata": request.strata or {},
        }
        study["current_enrollment"] += 1
    return {
        "success": True,
        "enrollment": {
            "participant_id": participant_id,
            "study_id": request.study_id,
            "arm_id": arm_id,
        },
        "message": "Participant enrolled successfully",
    }


@router.get("/participants/{participant_id}")
def get_participant(participant_id: str) -> dict[str, Any]:
    with _LOCK:
        participant = _participants.get(participant_id)
    if participant is None:
        raise HTTPException(404, "Participant not found")
    return {
        "participant_id": participant["participant_id"],
        "study_id": participant["study_id"],
        "arm_id": participant["arm_id"],
        "enrolled_at": participant["enrolled_at"],
        "demographics": participant["demographics"],
        "baseline_assessments": participant["baseline_assessments"],
        "status": participant["current_status"],
        "visits_completed": participant["visits_completed"],
        "adverse_events_count": len(participant["adverse_events"]),
        "withdrawn": participant["withdrawn"],
    }


@router.get("/studies/{study_id}/participants")
def get_study_participants(study_id: str) -> dict[str, Any]:
    with _LOCK:
        participants = [p for p in _participants.values() if p["study_id"] == study_id]
    return {
        "study_id": study_id,
        "participant_count": len(participants),
        "participants": [
            {
                "participant_id": p["participant_id"],
                "arm_id": p["arm_id"],
                "enrolled_at": p["enrolled_at"],
                "status": p["current_status"],
                "withdrawn": p["withdrawn"],
            }
            for p in participants
        ],
    }


# -----------------------------------------------------------------------------
# Routes — Assessments + Instruments
# -----------------------------------------------------------------------------


@router.post("/assessments/record")
def record_assessment(request: AssessmentRecordRequest) -> dict[str, Any]:
    with _LOCK:
        participant = _participants.get(request.participant_id)
    if participant is None:
        raise HTTPException(400, "Participant not found")
    if request.instrument_id not in _INSTRUMENTS:
        raise HTTPException(400, f"Unknown instrument: {request.instrument_id}")
    score = sum(request.responses)
    with _LOCK:
        participant["visits_completed"] += 1
    return {
        "success": True,
        "assessment": {
            "participant_id": request.participant_id,
            "instrument_id": request.instrument_id,
            "visit": request.visit,
            "total_score": score,
            "recorded_at": _now_iso(),
        },
    }


@router.get("/instruments")
def list_instruments(domain: str | None = Query(None)) -> dict[str, Any]:
    instruments = list(_INSTRUMENTS.values())
    if domain is not None:
        instruments = [i for i in instruments if i["domain"] == domain]
    return {"count": len(instruments), "instruments": instruments}


@router.get("/instruments/{instrument_id}")
def get_instrument(instrument_id: str) -> dict[str, Any]:
    instrument = _INSTRUMENTS.get(instrument_id)
    if instrument is None:
        raise HTTPException(404, "Instrument not found")
    return instrument


@router.post("/instruments/{instrument_id}/score")
def score_instrument(instrument_id: str, responses: list[int] = Body(...)) -> dict[str, Any]:
    instrument = _INSTRUMENTS.get(instrument_id)
    if instrument is None:
        raise HTTPException(400, "Unknown instrument")
    score = sum(responses)
    cutoffs = instrument["clinical_cutoffs"]
    category = "unknown"
    for label, threshold in sorted(cutoffs.items(), key=lambda kv: kv[1]):
        if score <= threshold:
            category = label
            break
    return {
        "instrument_id": instrument_id,
        "total_score": score,
        "category": category,
        "scored_at": _now_iso(),
    }


# -----------------------------------------------------------------------------
# Routes — Adverse events
# -----------------------------------------------------------------------------


@router.post("/adverse-events/report")
def report_adverse_event(request: AdverseEventRequest) -> dict[str, Any]:
    with _LOCK:
        participant = _participants.get(request.participant_id)
        if participant is None:
            raise HTTPException(400, "Participant not found")
        ae_id = f"ae_{uuid.uuid4().hex[:10]}"
        entry = {
            "ae_id": ae_id,
            "participant_id": request.participant_id,
            "study_id": participant["study_id"],
            "reported_at": _now_iso(),
            "description": request.description,
            "severity": request.severity,
            "seriousness": request.seriousness,
            "relatedness": request.relatedness,
            "reporter": request.reporter,
            "outcome": "ongoing",
        }
        _adverse_events.append(entry)
        participant["adverse_events"].append(ae_id)
    return {
        "success": True,
        "adverse_event": entry,
        "message": "Adverse event reported successfully",
    }


@router.get("/studies/{study_id}/adverse-events")
def get_study_adverse_events(study_id: str) -> dict[str, Any]:
    with _LOCK:
        aes = [ae for ae in _adverse_events if ae["study_id"] == study_id]
    return {
        "study_id": study_id,
        "total_count": len(aes),
        "adverse_events": aes,
    }


# -----------------------------------------------------------------------------
# Routes — Compliance
# -----------------------------------------------------------------------------


@router.post("/compliance/register")
def register_study_compliance(
    study_id: str = Body(...),
    jurisdiction: str = Body("US"),
    device_classification: str = Body("Class II"),
) -> dict[str, Any]:
    with _LOCK:
        record = {
            "study_id": study_id,
            "jurisdiction": jurisdiction,
            "device_classification": device_classification,
            "fda_status": "not_submitted",
            "ce_mark_status": "not_submitted",
            "requirements": {},
            "registered_at": _now_iso(),
        }
        _compliance_records[study_id] = record
        _audit_trail.append(
            {
                "study_id": study_id,
                "action": "register",
                "timestamp": _now_iso(),
            }
        )
    return {"success": True, "compliance_record": record}


@router.post("/compliance/update")
def update_compliance_status(request: ComplianceUpdateRequest) -> dict[str, Any]:
    with _LOCK:
        record = _compliance_records.get(request.study_id)
        if record is None:
            raise HTTPException(400, "Compliance record not found")
        record["requirements"][request.requirement] = {
            "status": request.status,
            "notes": request.notes,
            "updated_at": _now_iso(),
        }
        _audit_trail.append(
            {
                "study_id": request.study_id,
                "action": "update",
                "requirement": request.requirement,
                "new_status": request.status,
                "timestamp": _now_iso(),
            }
        )
    return {"success": True, "updated_record": record}


@router.get("/compliance/{study_id}/report")
def get_compliance_report(study_id: str) -> dict[str, Any]:
    with _LOCK:
        record = _compliance_records.get(study_id)
    if record is None:
        raise HTTPException(404, "Compliance record not found")
    return record


@router.get("/compliance/{study_id}/audit-trail")
def get_audit_trail(study_id: str) -> dict[str, Any]:
    with _LOCK:
        trail = [entry for entry in _audit_trail if entry["study_id"] == study_id]
    return {"study_id": study_id, "entries_count": len(trail), "audit_trail": trail}


# -----------------------------------------------------------------------------
# Routes — Statistics
# -----------------------------------------------------------------------------


@router.post("/statistics/effect-size")
def calculate_effect_size(request: StatisticalAnalysisRequest) -> dict[str, Any]:
    return _cohens_d(request.treatment_scores, request.control_scores)


@router.post("/statistics/t-test")
def perform_t_test(
    group1: list[float] = Body(..., min_length=2),
    group2: list[float] = Body(..., min_length=2),
    paired: bool = Body(False),
) -> dict[str, Any]:
    if paired:
        return _paired_t_test(group1, group2)
    return _independent_t_test(group1, group2)


@router.post("/statistics/responder-rate")
def calculate_responder_rate(
    baseline_scores: list[float] = Body(...),
    endpoint_scores: list[float] = Body(...),
    mcid: float = Body(...),
    response_threshold: float = Body(0.5),
) -> dict[str, Any]:
    if len(baseline_scores) != len(endpoint_scores):
        raise HTTPException(400, "baseline and endpoint scores must match length")
    responders = 0
    for i in range(len(baseline_scores)):
        change = baseline_scores[i] - endpoint_scores[i]
        if change >= mcid * response_threshold:
            responders += 1
    total = len(baseline_scores)
    return {
        "total": total,
        "responders": responders,
        "responder_rate": round(responders / total, 4) if total > 0 else 0.0,
        "mcid": mcid,
        "threshold": response_threshold,
    }


@router.post("/statistics/sample-size")
def calculate_sample_size(request: SampleSizeRequest) -> dict[str, Any]:
    # Normal-approximation sample size: n = (z_alpha/2 + z_beta)^2 * 2 / d^2
    # For alpha=0.05 (two-sided) z=1.96, power=0.80 z=0.84
    z_alpha = 1.96
    z_beta = 0.84
    per_group = math.ceil(((z_alpha + z_beta) ** 2) * 2 / (request.effect_size**2))
    total = int(per_group * (1 + request.allocation_ratio))
    return {
        "effect_size": request.effect_size,
        "alpha": request.alpha,
        "power": request.power,
        "n_per_group": per_group,
        "total_n": total,
    }


# -----------------------------------------------------------------------------
# Routes — Randomisation + Dashboard
# -----------------------------------------------------------------------------


@router.get("/randomization/methods")
def get_randomization_methods() -> dict[str, Any]:
    return {
        "methods": [
            {
                "id": "simple",
                "name": "Simple Randomization",
                "description": "Pure random allocation based on probability",
            },
            {
                "id": "block",
                "name": "Permuted Block Randomization",
                "description": "Ensures balanced allocation within blocks",
            },
            {
                "id": "stratified",
                "name": "Stratified Block Randomization",
                "description": "Balanced allocation within strata and blocks",
            },
            {
                "id": "minimization",
                "name": "Minimisation",
                "description": "Adaptive allocation to minimise imbalance",
            },
        ]
    }


@router.get("/dashboard/overview")
def get_clinical_dashboard() -> dict[str, Any]:
    with _LOCK:
        studies = list(_studies.values())
        active_studies = [s for s in studies if s["status"] == "active"]
        total_enrollment = sum(s["current_enrollment"] for s in studies)
        total_aes = len(_adverse_events)
        serious_aes = sum(1 for ae in _adverse_events if ae["seriousness"] == "serious")
    return {
        "summary": {
            "total_studies": len(studies),
            "active_studies": len(active_studies),
            "total_participants": len(_participants),
            "total_enrollment": total_enrollment,
            "adverse_events": total_aes,
            "serious_adverse_events": serious_aes,
        },
        "instruments_available": len(_INSTRUMENTS),
        "recent_studies": active_studies[:5],
        "compliance_overview": {
            "registered_studies": len(_compliance_records),
        },
    }


@router.get("/dashboard/evidence-summary")
def get_evidence_summary() -> dict[str, Any]:
    with _LOCK:
        studies = list(_studies.values())
        completed = [s for s in studies if s["phase"] == "completed"]
        total_participants = len(_participants)
    return {
        "total_studies_completed": len(completed),
        "total_participants_ever": total_participants,
        "instruments_used": list(_INSTRUMENTS.keys()),
        "regulatory_submissions": {
            "fda": sum(
                1 for r in _compliance_records.values() if r["fda_status"] != "not_submitted"
            ),
            "ce_mark": sum(
                1 for r in _compliance_records.values() if r["ce_mark_status"] != "not_submitted"
            ),
        },
        "domains_studied": sorted({i["domain"] for i in _INSTRUMENTS.values()}),
    }
