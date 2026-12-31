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
  NOT a substitute for peer-reviewed statistical software. Input they
  cannot answer honestly (groups or differences that do not vary, no
  pairs, a responder threshold at or below zero) is refused with 422 and
  a fixed sentence (:mod:`fluctara.clinicalvalidation.statistics_inputs`)
  instead of a d or t of 0.
- The instruments (PHQ-9, GAD-7, PSQI) are read from the shared
  questionnaire catalogue (:mod:`fluctara.wellness.questionnaires.catalogue`),
  so their bands, sources, licence and availability match the
  questionnaire surface. An instrument Fluctara holds no licence for is
  published as unavailable and refused with 409 when a study names it as
  an outcome or an assessment is recorded against it — the Pittsburgh
  Sleep Quality Index is licensed by the University of Pittsburgh for
  commercial use. Scoring goes through the catalogue's rules
  (:mod:`fluctara.clinicalvalidation.instrument_scoring`): answers that do not
  fit the instrument are refused with 422, reverse-scored items are reversed,
  and a PHQ-9 with item 9 above zero carries ``safety_flags`` and
  ``crisis_support`` whatever the total. Refusals never echo the caller's
  identifiers.
- Compliance tracking is in-memory flag-flip; no real regulatory
  workflow.
- Randomisation endpoint returns metadata only; no actual allocation.
"""

from __future__ import annotations

import math
import statistics
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from fluctara import stats
from fluctara.api.retention import AccountHistory, AccountRecords, checked, keep_latest, owners_of
from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.clinicalvalidation.instrument_scoring import score_catalogued
from fluctara.clinicalvalidation.statistics_inputs import (
    NEEDS_A_PAIR,
    NO_GROUP_SPREAD_D,
    NO_GROUP_SPREAD_T,
    StatisticsInputError,
    require_difference_spread,
    require_group_spread,
    require_positive_threshold,
)
from fluctara.contracts.self_tracking_study import AdverseSeverity
from fluctara.wellness.questionnaires.catalogue import questionnaire
from fluctara.wellness.questionnaires.scoring import ResponseError

router = APIRouter(prefix="/api/v3/clinical", tags=["clinical-v3"])


class BlindingType(StrEnum):
    """Supported clinical study blinding levels."""

    OPEN_LABEL = "open_label"
    SINGLE_BLIND = "single_blind"
    DOUBLE_BLIND = "double_blind"
    TRIPLE_BLIND = "triple_blind"


# Contract-locked: enum class name and `MINIMIZATION = "minimization"` value
# match the standalone /studies/{id}/randomization-strategies JSON contract.
# Human-readable name/description fields use British spelling — see catalogue
# below in get_randomization_methods().
class RandomizationType(StrEnum):
    """Supported clinical study randomisation allocation strategies."""

    SIMPLE = "simple"
    BLOCK = "block"
    STRATIFIED = "stratified"
    MINIMIZATION = "minimization"


_CATALOGUE_IDS: dict[str, str] = {"PHQ9": "phq9", "GAD7": "gad7", "PSQI": "psqi"}
"""Instrument identifier on this wire, and the questionnaire it names in the catalogue."""

_MCID: dict[str, float] = {"PHQ9": 5.0, "GAD7": 4.0, "PSQI": 3.0}
"""Minimal clinically important difference in points, from each instrument's literature."""

_QUESTION_COUNTS: dict[str, int] = {"PHQ9": 9, "GAD7": 7, "PSQI": 19}
"""Questions each instrument asks; the PSQI's nineteen produce seven scored components."""

_ADMINISTRATION_MINUTES: dict[str, int] = {"PHQ9": 5, "GAD7": 3, "PSQI": 10}
"""Typical time to complete, as the instruments' authors report."""

_DOMAINS: dict[str, str] = {"PHQ9": "depression", "GAD7": "anxiety", "PSQI": "sleep"}
"""Clinical domain each instrument measures."""


def _instrument_record(wire_id: str) -> dict[str, Any]:
    """Return one instrument as the routes publish it, from the shared catalogue.

    Scoring bands, sources, licence and availability come from
    :mod:`fluctara.wellness.questionnaires.catalogue`, so this surface cannot drift from
    the questionnaire surface: an instrument Fluctara may not use is listed here as
    unavailable with the same reason.
    """
    definition = questionnaire(_CATALOGUE_IDS[wire_id])
    lowest = definition.options[0].value * definition.item_count
    highest = definition.options[-1].value * definition.item_count
    return {
        "instrument_id": wire_id,
        "name": definition.full_name,
        "abbreviation": definition.name,
        "domain": _DOMAINS[wire_id],
        "scoring_method": "sum",
        "score_range": [lowest, highest],
        "clinical_cutoffs": {band.id: band.max_score for band in definition.bands},
        "bands_basis": definition.bands_basis,
        "mcid": _MCID[wire_id],
        "administration_time_minutes": _ADMINISTRATION_MINUTES[wire_id],
        "items": _QUESTION_COUNTS[wire_id],
        "scored_items": definition.item_count,
        "validation_references": list(definition.sources),
        "licence": definition.licence,
        "licence_source": definition.licence_source,
        "available": definition.available,
        "unavailable_reason": definition.unavailable_reason,
    }


_INSTRUMENTS: dict[str, dict[str, Any]] = {
    wire_id: _instrument_record(wire_id) for wire_id in _CATALOGUE_IDS
}
"""Every instrument this surface names, built from the shared questionnaire catalogue."""


def _scored(wire_id: str, responses: list[int]) -> dict[str, Any]:
    """Score ``responses`` for an available instrument by the catalogue's rules (422 if unfit)."""
    try:
        return score_catalogued(_CATALOGUE_IDS[wire_id], responses)
    except ResponseError as exc:
        # The catalogue's sentence names the expected answers, never the caller's values.
        raise HTTPException(422, str(exc)) from None


def _require_available_instrument(wire_id: str) -> dict[str, Any]:
    """Return the instrument, refusing an unknown one (400) or an unlicensed one (409)."""
    instrument = _INSTRUMENTS.get(wire_id)
    if instrument is None:
        raise HTTPException(400, "Unknown instrument")
    if not instrument["available"]:
        raise HTTPException(409, instrument["unavailable_reason"])
    return instrument


def _reject_bool_float(value: Any) -> Any:
    """Refuse JSON booleans before float parsing."""
    if isinstance(value, bool):
        raise ValueError("Boolean value is not a valid number")
    return value


def _reject_bool_int(value: Any) -> Any:
    """Refuse JSON booleans before integer parsing."""
    if isinstance(value, bool):
        raise ValueError("Boolean value is not a valid integer")
    return value


_NonBoolFloat = Annotated[float, BeforeValidator(_reject_bool_float)]
_NonBoolInt = Annotated[int, BeforeValidator(_reject_bool_int)]


class StudyCreateRequest(BaseModel):
    """Request payload for creating an investigator-owned clinical study."""

    name: str
    description: str
    study_type: str = "RCT"
    arms: list[dict[str, Any]] | None = None
    primary_outcome: str = "PHQ9"
    secondary_outcomes: list[str] | None = None
    target_enrollment: _NonBoolInt = Field(100, ge=1, le=100000)
    study_duration_weeks: _NonBoolInt = Field(12, ge=1, le=520)
    blinding: str = "single_blind"
    randomization: str = "block"


class ParticipantEnrollRequest(BaseModel):
    """Request payload for enrolling a participant into an owned study."""

    model_config = ConfigDict(allow_inf_nan=False)
    study_id: str
    demographics: dict[str, Any]
    baseline_assessments: dict[str, _NonBoolFloat]
    strata: dict[str, str] | None = None


class AssessmentRecordRequest(BaseModel):
    """Request payload for recording a scored outcome assessment visit."""

    participant_id: str
    instrument_id: str
    responses: list[_NonBoolInt]
    visit: str = "baseline"


class AdverseEventRequest(BaseModel):
    """Request payload for reporting an adverse event against an enrolled participant."""

    participant_id: str
    description: str
    severity: AdverseSeverity
    seriousness: str
    relatedness: str
    reporter: str


class ComplianceUpdateRequest(BaseModel):
    """Request payload for updating a regulatory compliance requirement status."""

    study_id: str
    requirement: str
    status: str
    notes: str | None = None


class StatisticalAnalysisRequest(BaseModel):
    """Request payload for two-group Cohen's d effect-size calculation."""

    model_config = ConfigDict(allow_inf_nan=False)
    treatment_scores: list[_NonBoolFloat] = Field(..., min_length=2)
    control_scores: list[_NonBoolFloat] = Field(..., min_length=2)
    analysis_type: str = "effect_size"
    mcid: _NonBoolFloat | None = None


class TTestRequest(BaseModel):
    """Request payload for independent or paired Student's t-test calculation."""

    model_config = ConfigDict(allow_inf_nan=False)
    group1: list[_NonBoolFloat] = Field(..., min_length=2)
    group2: list[_NonBoolFloat] = Field(..., min_length=2)
    paired: bool = False


class ResponderRateRequest(BaseModel):
    """Request payload for minimal clinically important difference responder rate."""

    model_config = ConfigDict(allow_inf_nan=False)
    baseline_scores: list[_NonBoolFloat]
    endpoint_scores: list[_NonBoolFloat]
    mcid: _NonBoolFloat
    response_threshold: _NonBoolFloat = 0.5


class SampleSizeRequest(BaseModel):
    """Request payload for two-arm normal-approximation sample-size estimation."""

    model_config = ConfigDict(allow_inf_nan=False)
    effect_size: _NonBoolFloat = Field(..., gt=0.0)
    alpha: _NonBoolFloat = Field(0.05, gt=0.0, lt=1.0)
    power: _NonBoolFloat = Field(0.80, gt=0.0, lt=1.0)
    allocation_ratio: _NonBoolFloat = Field(1.0, gt=0.0)


_LOCK = RLock()
_studies: dict[str, dict[str, Any]] = {}
_adverse_events = AccountHistory[dict[str, Any]]()
_audit_trail = AccountHistory[dict[str, Any]]()
# Compliance records live in a per-caller namespace: the key is (owner, study_id),
# so a caller-chosen study_id is scoped to whoever registers it. One caller can
# neither squat another's id (denying its use) nor probe which ids exist across the
# tenant through a collision. Audit-trail entries carry the owner alongside the id.


def _retire_compliance(key: tuple[str, str], record: dict[str, Any]) -> None:
    """Forget only the audit entries attached to this account and study ID."""
    owner, study_id = key
    _audit_trail.discard(owner, lambda entry: entry["study_id"] == study_id)


def _retire_participant(participant_id: str, participant: dict[str, Any]) -> None:
    """Keep the study count and event history consistent with the retained enrolments."""
    study_id = participant["study_id"]
    _studies[study_id]["current_enrollment"] -= 1
    _adverse_events.discard(
        _study_owners[study_id], lambda event: event["participant_id"] == participant_id
    )


def _retire_study(study_id: str, owner: str) -> None:
    """Release the study's enrolments, adverse events and any linked compliance record."""
    _participants.discard(owner, lambda row: row["study_id"] == study_id)
    _adverse_events.discard(owner, lambda event: event["study_id"] == study_id)
    key = owner, study_id
    record = _compliance_records.pop(key, None)
    if record is not None:
        _retire_compliance(key, record)


# Keep investigator IDs out of the standalone wire records.
_study_owners = owners_of(_studies, _retire_study)
_participants = AccountRecords[str, dict[str, Any]](
    lambda _, row: _study_owners[row["study_id"]], _retire_participant
)
_compliance_records = AccountRecords[tuple[str, str], dict[str, Any]](
    lambda key, _: key[0], _retire_compliance
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _owned_study(study_id: str, user_id: str) -> dict[str, Any] | None:
    # A study (and everything derived from it) belongs to its creator. A missing
    # study and a non-owned study are indistinguishable so ids cannot be probed.
    study = _studies.get(study_id)
    if study is None or _study_owners.get(study_id) != user_id:
        return None
    return study


def _owned_participant(participant_id: str, user_id: str) -> dict[str, Any] | None:
    # A participant is confined to the owner of its study.
    participant = _participants.get(participant_id)
    if participant is None or _study_owners.get(participant["study_id"]) != user_id:
        return None
    return participant


def _owned_study_ids(user_id: str) -> tuple[str, ...]:
    """Keep the order of creation in the study dashboard."""
    return _study_owners.keys_for(user_id)


def _honest(check: Callable[[], None]) -> None:
    """Run ``check``, answering input the calculators cannot answer honestly with 422."""
    try:
        check()
    except StatisticsInputError as refused:
        raise HTTPException(422, str(refused)) from None
    except OverflowError:
        raise HTTPException(422, "Statistical calculation exceeds finite numeric range") from None


def _require_finite(value: float) -> float:
    """Refuse an intermediate statistical value that overflowed finite precision."""
    if not math.isfinite(value):
        raise HTTPException(422, "Statistical calculation exceeds finite numeric range")
    return value


def _mean(values: list[float]) -> float:
    return _require_finite(sum(values) / len(values))


def _cohens_d(treatment: list[float], control: list[float]) -> dict[str, Any]:
    _honest(lambda: require_group_spread(treatment, control, NO_GROUP_SPREAD_D))
    m_t = _mean(treatment)
    m_c = _mean(control)
    var_t = statistics.variance(treatment)
    var_c = statistics.variance(control)
    n_t = len(treatment)
    n_c = len(control)
    pooled_sd = math.sqrt(
        _require_finite(((n_t - 1) * var_t + (n_c - 1) * var_c) / max(n_t + n_c - 2, 1))
    )
    d = _require_finite((m_t - m_c) / pooled_sd)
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
    _honest(lambda: require_group_spread(g1, g2, NO_GROUP_SPREAD_T))
    m1, m2 = _mean(g1), _mean(g2)
    v1, v2 = statistics.variance(g1), statistics.variance(g2)
    n1, n2 = len(g1), len(g2)
    se = math.sqrt(_require_finite(v1 / n1 + v2 / n2))
    t_stat = _require_finite((m1 - m2) / se)
    df = n1 + n2 - 2
    p_value = stats.student_t_two_tailed_p(t_stat, df)
    return {
        "t_statistic": round(t_stat, 4),
        "degrees_of_freedom": df,
        "p_value": round(p_value, 4),
        "significant": p_value < 0.05,
    }


def _paired_t_test(g1: list[float], g2: list[float]) -> dict[str, Any]:
    if len(g1) != len(g2):
        raise HTTPException(400, "Paired t-test requires equal-length groups")
    diffs = [_require_finite(g1[i] - g2[i]) for i in range(len(g1))]
    _honest(lambda: require_difference_spread(g1, g2))
    mean_diff = _mean(diffs)
    var_diff = statistics.variance(diffs)
    n = len(diffs)
    t_stat = _require_finite(mean_diff / math.sqrt(var_diff / n))
    df = n - 1
    p_value = stats.student_t_two_tailed_p(t_stat, df)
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
def create_study(
    request: StudyCreateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create an investigator-owned clinical study after validating outcomes and design."""
    try:
        blinding = BlindingType(request.blinding.lower())
    except ValueError as exc:
        raise HTTPException(400, "Invalid blinding") from exc
    try:
        randomization = RandomizationType(request.randomization.lower())
    except ValueError as exc:
        raise HTTPException(400, "Invalid randomization") from exc
    _require_available_instrument(request.primary_outcome)
    for secondary in request.secondary_outcomes or []:
        _require_available_instrument(str(secondary))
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
        _studies[study_id] = checked(study)
        _study_owners[study_id] = user_id
    return {"success": True, "study": study, "message": f"Study {study_id} created successfully"}


@router.get("/studies")
def list_studies(
    status: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List clinical studies owned by the authenticated caller, optionally filtered by status."""
    with _LOCK:
        studies = [dict(_studies[sid]) for sid in _study_owners.keys_for(user_id)]
    if status is not None:
        studies = [s for s in studies if s["status"] == status]
    return {"count": len(studies), "studies": studies}


@router.get("/studies/{study_id}")
def get_study(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return one clinical study owned by the caller, or 404 if absent or unowned."""
    with _LOCK:
        study = _owned_study(study_id, user_id)
        if study is None:
            raise HTTPException(404, "Study not found")
        return dict(study)


@router.get("/studies/{study_id}/analysis")
def analyse_study(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return a lock-consistent enrolment and adverse-event summary for an owned study."""
    with _LOCK:
        study = _owned_study(study_id, user_id)
        if study is None:
            raise HTTPException(404, "Study not found")
        name = study["name"]
        target_enrollment = study["target_enrollment"]
        participant_count = study["current_enrollment"]
        adverse_events = sum(
            ae["study_id"] == study_id for ae in _adverse_events.for_account(user_id)
        )
    return {
        "study_id": study_id,
        "name": name,
        "participant_count": participant_count,
        "enrollment_rate_percent": round(participant_count / target_enrollment * 100.0, 2)
        if target_enrollment > 0
        else 0.0,
        "adverse_events": adverse_events,
    }


# -----------------------------------------------------------------------------
# Routes — Participants
# -----------------------------------------------------------------------------


@router.post("/participants/enroll")
def enroll_participant(
    request: ParticipantEnrollRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Enrol a participant into an owned study and assign a study arm."""
    with _LOCK:
        study = _owned_study(request.study_id, user_id)
        if study is None:
            raise HTTPException(400, "Study not found")
        if study["current_enrollment"] >= study["target_enrollment"]:
            raise HTTPException(400, "Study is at target enrollment")
        participant_id = f"p_{uuid.uuid4().hex[:12]}"
        # The number still retained stops growing at the limit. Rotate from the last arm.
        previous = next(
            (
                int(p["arm_id"].removeprefix("arm_"))
                for p in reversed(_participants.values_for(user_id))
                if p["study_id"] == request.study_id
            ),
            -1,
        )
        arm_id = f"arm_{(previous + 1) % max(len(study['arms']), 1)}"
        participant = {
            "participant_id": participant_id,
            "study_id": request.study_id,
            "arm_id": arm_id,
            "enrolled_at": _now_iso(),
            "demographics": dict(request.demographics),
            "baseline_assessments": dict(request.baseline_assessments),
            "current_status": "enrolled",
            "visits_completed": 0,
            "withdrawn": False,
            "strata": request.strata or {},
        }
        _participants[participant_id] = checked(participant)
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
def get_participant(
    participant_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return one participant belonging to a caller-owned study."""
    with _LOCK:
        participant = _owned_participant(participant_id, user_id)
        if participant is None:
            raise HTTPException(404, "Participant not found")
        return {
            "participant_id": participant["participant_id"],
            "study_id": participant["study_id"],
            "arm_id": participant["arm_id"],
            "enrolled_at": participant["enrolled_at"],
            "demographics": dict(participant["demographics"]),
            "baseline_assessments": dict(participant["baseline_assessments"]),
            "status": participant["current_status"],
            "visits_completed": participant["visits_completed"],
            "adverse_events_count": sum(
                ae["participant_id"] == participant_id
                for ae in _adverse_events.for_account(user_id)
            ),
            "withdrawn": participant["withdrawn"],
        }


@router.get("/studies/{study_id}/participants")
def get_study_participants(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List enrolled participants for an owned study."""
    with _LOCK:
        if _owned_study(study_id, user_id) is None:
            raise HTTPException(404, "Study not found")
        participants = [
            {
                "participant_id": p["participant_id"],
                "arm_id": p["arm_id"],
                "enrolled_at": p["enrolled_at"],
                "status": p["current_status"],
                "withdrawn": p["withdrawn"],
            }
            for p in _participants.values_for(user_id)
            if p["study_id"] == study_id
        ]
    return {
        "study_id": study_id,
        "participant_count": len(participants),
        "participants": participants,
    }


# -----------------------------------------------------------------------------
# Routes — Assessments + Instruments
# -----------------------------------------------------------------------------


@router.post("/assessments/record")
def record_assessment(
    request: AssessmentRecordRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Score and record an outcome assessment visit for an owned participant."""
    with _LOCK:
        participant = _owned_participant(request.participant_id, user_id)
    if participant is None:
        raise HTTPException(400, "Participant not found")
    _require_available_instrument(request.instrument_id)
    scored = _scored(request.instrument_id, request.responses)
    with _LOCK:
        participant["visits_completed"] += 1
    assessment: dict[str, Any] = {
        "participant_id": request.participant_id,
        "instrument_id": request.instrument_id,
        "visit": request.visit,
        "total_score": scored["score"],
        "category": scored["band"] or "unknown",
        "safety_flags": scored["safety_flags"],
        "recorded_at": _now_iso(),
    }
    if "crisis_support" in scored:
        assessment["crisis_support"] = scored["crisis_support"]
    return {"success": True, "assessment": assessment}


@router.get("/instruments")
def list_instruments(
    domain: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List clinical instruments in the catalogue, optionally filtered by domain."""
    instruments = list(_INSTRUMENTS.values())
    if domain is not None:
        instruments = [i for i in instruments if i["domain"] == domain]
    return {"count": len(instruments), "instruments": instruments}


@router.get("/instruments/{instrument_id}")
def get_instrument(
    instrument_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return metadata, bands and licence terms for one catalogued instrument."""
    instrument = _INSTRUMENTS.get(instrument_id)
    if instrument is None:
        raise HTTPException(404, "Instrument not found")
    return instrument


@router.post("/instruments/{instrument_id}/score")
def score_instrument(
    instrument_id: str,
    responses: list[_NonBoolInt] = Body(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Score raw item responses for an available clinical instrument."""
    _require_available_instrument(instrument_id)
    scored = _scored(instrument_id, responses)
    result: dict[str, Any] = {
        "instrument_id": instrument_id,
        "total_score": scored["score"],
        "category": scored["band"] or "unknown",
        "safety_flags": scored["safety_flags"],
        "scored_at": _now_iso(),
    }
    if "crisis_support" in scored:
        result["crisis_support"] = scored["crisis_support"]
    return result


# -----------------------------------------------------------------------------
# Routes — Adverse events
# -----------------------------------------------------------------------------


@router.post("/adverse-events/report")
def report_adverse_event(
    request: AdverseEventRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record an adverse event for a participant in a caller-owned study."""
    with _LOCK:
        participant = _owned_participant(request.participant_id, user_id)
        if participant is None:
            raise HTTPException(400, "Participant not found")
        ae_id = f"ae_{uuid.uuid4().hex[:10]}"
        entry = {
            "ae_id": ae_id,
            "participant_id": request.participant_id,
            "study_id": participant["study_id"],
            "reported_at": _now_iso(),
            "description": request.description,
            "severity": request.severity.value,
            "seriousness": request.seriousness,
            "relatedness": request.relatedness,
            "reporter": request.reporter,
            "outcome": "ongoing",
        }
        _adverse_events.append(user_id, checked(entry))
    return {
        "success": True,
        "adverse_event": entry,
        "message": "Adverse event reported successfully",
    }


@router.get("/studies/{study_id}/adverse-events")
def get_study_adverse_events(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List adverse events reported against an owned study."""
    with _LOCK:
        if _owned_study(study_id, user_id) is None:
            raise HTTPException(404, "Study not found")
        aes = [ae for ae in _adverse_events.for_account(user_id) if ae["study_id"] == study_id]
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
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Register or reset a caller-scoped regulatory compliance tracking record."""
    with _LOCK:
        # The record is scoped to the caller under (user_id, study_id): a caller
        # only ever registers into their own namespace, so another caller cannot
        # squat this study_id (nor learn it is taken), and re-registering your own
        # id overwrites it.
        record = {
            "study_id": study_id,
            "jurisdiction": jurisdiction,
            "device_classification": device_classification,
            "fda_status": "not_submitted",
            "ce_mark_status": "not_submitted",
            "requirements": {},
            "registered_at": _now_iso(),
        }
        checked(record)
        entry = checked(
            {
                "user_id": user_id,
                "study_id": study_id,
                "action": "register",
                "timestamp": _now_iso(),
            }
        )
        _compliance_records[(user_id, study_id)] = record
        _audit_trail.append(user_id, entry)
    return {"success": True, "compliance_record": record}


@router.post("/compliance/update")
def update_compliance_status(
    request: ComplianceUpdateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update a requirement status in the caller's compliance record and audit trail."""
    with _LOCK:
        record = _compliance_records.get((user_id, request.study_id))
        if record is None:
            raise HTTPException(400, "Compliance record not found")
        requirements = dict(record["requirements"])
        change = {"status": request.status, "notes": request.notes, "updated_at": _now_iso()}
        keep_latest(requirements, request.requirement, change)
        updated_record = checked({**record, "requirements": requirements})
        entry = checked(
            {
                "user_id": user_id,
                "study_id": request.study_id,
                "action": "update",
                "requirement": request.requirement,
                "new_status": request.status,
                "timestamp": _now_iso(),
            }
        )
        _compliance_records[user_id, request.study_id] = updated_record
        _audit_trail.append(user_id, entry)
    return {"success": True, "updated_record": updated_record}


@router.get("/compliance/{study_id}/report")
def get_compliance_report(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's regulatory compliance record for ``study_id``."""
    with _LOCK:
        record = _compliance_records.get((user_id, study_id))
        if record is None:
            raise HTTPException(404, "Compliance record not found")
        return {**record, "requirements": dict(record["requirements"])}


@router.get("/compliance/{study_id}/audit-trail")
def get_audit_trail(
    study_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the compliance audit trail entries for the caller's ``study_id``."""
    with _LOCK:
        if (user_id, study_id) not in _compliance_records:
            raise HTTPException(404, "Compliance record not found")
        trail = [
            entry for entry in _audit_trail.for_account(user_id) if entry["study_id"] == study_id
        ]
    return {"study_id": study_id, "entries_count": len(trail), "audit_trail": trail}


# -----------------------------------------------------------------------------
# Routes — Statistics
# -----------------------------------------------------------------------------


@router.post("/statistics/effect-size")
def calculate_effect_size(
    request: StatisticalAnalysisRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Compute closed-form Cohen's d between treatment and control score groups.

    The scores may be readings, so the ``PUR-BIOMETRIC`` choice is checked first.
    """
    require_biometric_choice(user_id)
    return _cohens_d(request.treatment_scores, request.control_scores)


@router.post("/statistics/t-test")
def perform_t_test(
    request: TTestRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Compute an independent or paired two-tailed Student's t-test.

    The scores may be readings, so the ``PUR-BIOMETRIC`` choice is checked first.
    """
    require_biometric_choice(user_id)
    if request.paired:
        return _paired_t_test(request.group1, request.group2)
    return _independent_t_test(request.group1, request.group2)


@router.post("/statistics/responder-rate")
def calculate_responder_rate(
    request: ResponderRateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Compute the proportion of participants reaching the MCID improvement threshold.

    The scores may be readings, so the ``PUR-BIOMETRIC`` choice is checked first.
    """
    require_biometric_choice(user_id)
    if len(request.baseline_scores) != len(request.endpoint_scores):
        raise HTTPException(400, "baseline and endpoint scores must match length")
    if not request.baseline_scores:
        raise HTTPException(422, NEEDS_A_PAIR)
    cutoff = _require_finite(request.mcid * request.response_threshold)
    _honest(lambda: require_positive_threshold(cutoff))
    responders = 0
    for i in range(len(request.baseline_scores)):
        change = _require_finite(request.baseline_scores[i] - request.endpoint_scores[i])
        if change >= cutoff:
            responders += 1
    total = len(request.baseline_scores)
    return {
        "total": total,
        "responders": responders,
        "responder_rate": round(responders / total, 4),
        "mcid": request.mcid,
        "threshold": request.response_threshold,
    }


@router.post("/statistics/sample-size")
def calculate_sample_size(
    request: SampleSizeRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Estimate per-group and total sample size using a two-sided normal approximation."""
    # Normal-approximation sample size: n = (z_alpha/2 + z_beta)^2 * 2 / d^2.
    # The critical values come from the exact inverse normal for the requested
    # two-sided alpha and power, which the former hardcoded 1.96/0.84 ignored.
    try:
        z_alpha = stats.normal_ppf(1.0 - request.alpha / 2.0)
        z_beta = stats.normal_ppf(request.power)
        per_group = math.ceil(((z_alpha + z_beta) ** 2) * 2 / (request.effect_size**2))
        total = int(per_group * (1 + request.allocation_ratio))
    except OverflowError, ValueError, ZeroDivisionError:
        raise HTTPException(422, "Statistical calculation exceeds finite numeric range") from None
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
def get_randomization_methods(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return descriptive metadata for the supported randomisation methods."""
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
def get_clinical_dashboard(
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return a caller-scoped overview of studies, enrolment, adverse events and compliance."""
    with _LOCK:
        owned_ids = _owned_study_ids(user_id)
        studies = [dict(_studies[sid]) for sid in owned_ids]
        active_studies = [s for s in studies if s["status"] == "active"]
        total_enrollment = sum(s["current_enrollment"] for s in studies)
        participants = _participants.values_for(user_id)
        aes = _adverse_events.for_account(user_id)
        total_aes = len(aes)
        serious_aes = sum(1 for ae in aes if ae["seriousness"] == "serious")
        registered = len(_compliance_records.keys_for(user_id))
    return {
        "summary": {
            "total_studies": len(studies),
            "active_studies": len(active_studies),
            "total_participants": len(participants),
            "total_enrollment": total_enrollment,
            "adverse_events": total_aes,
            "serious_adverse_events": serious_aes,
        },
        "instruments_available": sum(1 for i in _INSTRUMENTS.values() if i["available"]),
        "recent_studies": active_studies[:5],
        "compliance_overview": {
            "registered_studies": registered,
        },
    }


@router.get("/dashboard/evidence-summary")
def get_evidence_summary(
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return a caller-scoped summary of completed studies, participants and submissions."""
    with _LOCK:
        owned_ids = _owned_study_ids(user_id)
        studies = [_studies[sid] for sid in owned_ids]
        completed = [s for s in studies if s["phase"] == "completed"]
        total_participants = len(_participants.keys_for(user_id))
        owned_compliance = _compliance_records.values_for(user_id)
    return {
        "total_studies_completed": len(completed),
        "total_participants_ever": total_participants,
        "instruments_used": list(_INSTRUMENTS.keys()),
        "regulatory_submissions": {
            "fda": sum(1 for r in owned_compliance if r["fda_status"] != "not_submitted"),
            "ce_mark": sum(1 for r in owned_compliance if r["ce_mark_status"] != "not_submitted"),
        },
        "domains_studied": sorted({i["domain"] for i in _INSTRUMENTS.values()}),
    }


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s studies, enrolled participants, adverse events, compliance, and audit."""
    removed = 0
    with _LOCK:
        for sid in _study_owners.keys_for(user_id):
            del _study_owners[sid]
            del _studies[sid]
            removed += 1
        for pid in _participants.keys_for(user_id):
            del _participants[pid]
            removed += 1
        for key in _compliance_records.keys_for(user_id):
            del _compliance_records[key]
            removed += 1
        removed += _adverse_events.forget(user_id)
        removed += _audit_trail.forget(user_id)
    return removed
