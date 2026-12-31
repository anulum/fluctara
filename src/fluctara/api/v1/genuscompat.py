# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — GENUS Protocol Standalone Compatibility (Batch D)
"""Standalone-compatible /api/v5/genus/* routes.

Ports the 6 core GENUS protocol routes from `genus_protocol.py` in the
CCW standalone application — enrolment, session start/complete,
compliance, progress, and research summary.

**Caveats (lead first):**
- GENUS is based on MIT Picower Institute research (Li-Huei Tsai et al.)
  on gamma entrainment for Alzheimer's. This compat layer does NOT
  implement the actual 40 Hz audio/visual stimulus generator or the
  MIT trial protocol — it only exposes the contract for clients that
  need to call the enrolment / session / compliance endpoints.
- Safety contraindication checks (epilepsy, pacemaker) are respected
  via rejection at enrolment time.
- Cognitive battery routes (9 additional routes under
  /api/v5/genus/cognitive) are deferred to a follow-up sweep.
- In-memory state resets on restart.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.retention import checked, keep_latest
from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v5/genus", tags=["genus"])


class GENUSProtocolType(StrEnum):
    """Protocol identifiers supported by the compatibility client."""

    AUDIO_ONLY = "audio_only"
    VISUAL_ONLY = "visual_only"
    COMBINED_AV = "combined_av"
    STANDARD = "standard"
    ENHANCED = "enhanced"


class ProtocolPhase(StrEnum):
    """Progress categories derived from elapsed days and qualifying sessions."""

    SCREENING = "screening"
    BASELINE = "baseline"
    ACTIVE = "active"
    MAINTENANCE = "maintenance"
    COMPLETED = "completed"


_GENUS_PARAMS: dict[str, Any] = {
    "frequency_hz": 40.0,
    "session_duration_min": 60,
    "min_days_per_week": 5,
    "min_session_minutes": 45,
    "research_source": "MIT Picower Institute GENUS Protocol (NCT04055376)",
}


class GENUSEnrollmentRequest(BaseModel):
    """Enrollment details for the caller and the two screening flags."""

    protocol_type: str = "combined_av"
    target_duration_months: int = Field(6, ge=1, le=24)
    cognitive_concerns: list[str] = Field(default_factory=list)
    onset_type: str = "mild_cognitive_impairment"
    age: int = Field(..., ge=18, le=120)
    has_epilepsy_history: bool = False
    has_pacemaker: bool = False


_LOCK = RLock()
_enrollments: dict[str, dict[str, Any]] = {}
_sessions: dict[str, dict[str, dict[str, Any]]] = {}
_compliance: dict[str, dict[str, Any]] = {}


def _now() -> datetime:
    """Read the current UTC instant for enrollment or session accounting."""
    return datetime.now(UTC)


def _parse_protocol(value: str) -> GENUSProtocolType:
    """Resolve a supported protocol or reject the request with HTTP 400."""
    try:
        return GENUSProtocolType(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid protocol type: {value}") from exc


def _generate_audio_params() -> dict[str, Any]:
    """Describe the audio settings returned to compatible clients."""
    return {
        "carrier_frequency_hz": 440.0,
        "beat_frequency_hz": 40.0,
        "amplitude_db": -12.0,
        "waveform": "sine",
        "binaural": True,
    }


def _generate_visual_params() -> dict[str, Any]:
    """Describe the visual settings returned to compatible clients."""
    return {
        "flicker_frequency_hz": 40.0,
        "luminance_range": [0.1, 0.9],
        "brightness_ramping": True,
        "colour": "white",
        "field_of_view_deg": 40,
    }


def _check_safety_contraindications(request: GENUSEnrollmentRequest) -> None:
    """Reject either flagged condition before changing enrollment."""
    if request.has_epilepsy_history:
        raise HTTPException(
            400,
            "GENUS protocol is contraindicated for users with epilepsy history. "
            "Please consult a neurologist before proceeding.",
        )
    if request.has_pacemaker:
        raise HTTPException(
            400,
            "Visual flicker may interfere with pacemaker function. "
            "Audio-only protocol may be available with medical approval.",
        )


def _build_enrollment_record(
    request: GENUSEnrollmentRequest,
    user_id: str,
    protocol: GENUSProtocolType,
    enrollment_id: str,
    enrollment_date: datetime,
) -> dict[str, Any]:
    """Capture a fresh account enrollment and its original UTC timestamp."""
    return {
        "enrollment_id": enrollment_id,
        "user_id": user_id,
        "protocol_type": protocol.value,
        "target_duration_months": request.target_duration_months,
        "enrollment_date": enrollment_date.isoformat(),
        "phase": ProtocolPhase.SCREENING.value,
        "cognitive_concerns": list(request.cognitive_concerns),
        "onset_type": request.onset_type,
        "age": request.age,
        "active": True,
        "session_count": 0,
    }


def _build_compliance_record(user_id: str, enrollment_date: datetime) -> dict[str, Any]:
    """Initialize counters for a new enrollment."""
    return {
        "user_id": user_id,
        "enrollment_date": enrollment_date.isoformat(),
        "total_sessions": 0,
        "completed_sessions": 0,
        "total_minutes": 0.0,
        "current_streak_days": 0,
        "longest_streak_days": 0,
        "avg_session_quality": 0.0,
        "weekly_adherence_percent": 0.0,
        "last_session_date": None,
    }


def _enrollment_response(
    enrollment_id: str,
    protocol: GENUSProtocolType,
    target_duration_months: int,
) -> dict[str, Any]:
    """Describe the accepted enrollment without exposing screening answers."""
    return {
        "status": "enrolled",
        "enrollment_id": enrollment_id,
        "protocol_type": protocol.value,
        "target_duration_months": target_duration_months,
        "next_steps": [
            "Complete baseline cognitive assessment",
            "Configure audio/visual equipment",
            "Schedule daily 1-hour sessions",
            "First session recommended in morning hours",
        ],
        "safety_notes": [
            "Stop immediately if you experience any discomfort",
            "Ensure adequate hydration before sessions",
            "Use in a comfortable, distraction-free environment",
            "Keep eyes open during visual stimulation for best results",
        ],
        "research_basis": _GENUS_PARAMS["research_source"],
    }


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.post("/enroll")
def enroll_in_genus_protocol(
    request: GENUSEnrollmentRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Enroll the caller, replacing any prior sessions and counters on success."""
    _check_safety_contraindications(request)
    protocol = _parse_protocol(request.protocol_type)
    enrollment_id = str(uuid.uuid4())
    enrollment_date = _now()
    with _LOCK:
        enrollment = _build_enrollment_record(
            request, user_id, protocol, enrollment_id, enrollment_date
        )
        _enrollments[user_id] = checked(enrollment)
        _compliance[user_id] = _build_compliance_record(user_id, enrollment_date)
        _sessions[user_id] = {}
    return _enrollment_response(enrollment_id, protocol, request.target_duration_months)


def _resolve_session_modes(protocol: GENUSProtocolType) -> tuple[bool, bool]:
    """Determine which visual and audio settings to include."""
    visual_enabled = protocol in (
        GENUSProtocolType.VISUAL_ONLY,
        GENUSProtocolType.COMBINED_AV,
        GENUSProtocolType.ENHANCED,
        GENUSProtocolType.STANDARD,
    )
    audio_enabled = protocol in (
        GENUSProtocolType.AUDIO_ONLY,
        GENUSProtocolType.COMBINED_AV,
        GENUSProtocolType.ENHANCED,
        GENUSProtocolType.STANDARD,
    )
    return visual_enabled, audio_enabled


def _build_session_record(
    session_id: str,
    user_id: str,
    protocol: GENUSProtocolType,
    visual_enabled: bool,
    audio_enabled: bool,
) -> dict[str, Any]:
    """Create a pending session owned by the enrolled caller."""
    return {
        "session_id": session_id,
        "user_id": user_id,
        "protocol_type": protocol.value,
        "started_at": _now().isoformat(),
        "completed_at": None,
        "duration_minutes": 0.0,
        "frequency_lock_percent": 0.0,
        "entrainment_quality": 0.0,
        "interruptions": 0,
        "notes": None,
        "visual_enabled": visual_enabled,
        "audio_enabled": audio_enabled,
    }


def _session_start_response(
    session_id: str,
    protocol: GENUSProtocolType,
    visual_enabled: bool,
    audio_enabled: bool,
) -> dict[str, Any]:
    """Return settings and the completion link for a new session."""
    return {
        "session_id": session_id,
        "status": "started",
        "protocol_type": protocol.value,
        "target_duration_minutes": _GENUS_PARAMS["session_duration_min"],
        "frequency_hz": _GENUS_PARAMS["frequency_hz"],
        "audio_parameters": _generate_audio_params() if audio_enabled else None,
        "visual_parameters": _generate_visual_params() if visual_enabled else None,
        "guidance": {
            "positioning": "Sit comfortably with visual display at eye level",
            "eyes": "Keep eyes open for visual component",
            "audio": "Use headphones for binaural component",
            "relaxation": "Relax but stay awake - this is not sleep entrainment",
            "timing": "Morning sessions may have better cognitive effects",
        },
        "real_time_endpoints": {
            "complete": f"/api/v5/genus/session/{session_id}/complete",
        },
    }


@router.post("/session/start")
def start_genus_session(
    protocol_type: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start a session for the current enrollment with an optional protocol override."""
    with _LOCK:
        enrollment = _enrollments.get(user_id)
        if enrollment is None:
            raise HTTPException(404, "User not enrolled in GENUS protocol. Please enroll first.")
        if protocol_type is not None:
            protocol = _parse_protocol(protocol_type)
        else:
            protocol = GENUSProtocolType(enrollment["protocol_type"])
        session_id = str(uuid.uuid4())
        visual_enabled, audio_enabled = _resolve_session_modes(protocol)
        session = _build_session_record(
            session_id, user_id, protocol, visual_enabled, audio_enabled
        )
        keep_latest(_sessions[user_id], session_id, session)
        enrollment["session_count"] += 1
    return _session_start_response(session_id, protocol, visual_enabled, audio_enabled)


def advance_streak(previous: date | None, days: int, today: date) -> int:
    """Count consecutive qualifying UTC dates, ignoring repeats and older dates."""
    if previous is None or today - previous > timedelta(days=1):
        return 1
    return days + int(today > previous)


def _apply_completion_data(
    session: dict[str, Any],
    duration_minutes: float,
    frequency_lock_percent: float,
    entrainment_quality: float | None,
    interruptions: int,
    notes: str | None,
) -> None:
    """Record the first submitted result and derive quality when omitted."""
    session["completed_at"] = _now().isoformat()
    session["duration_minutes"] = duration_minutes
    session["frequency_lock_percent"] = frequency_lock_percent
    session["entrainment_quality"] = (
        entrainment_quality if entrainment_quality is not None else frequency_lock_percent / 100.0
    )
    session["interruptions"] = interruptions
    session["notes"] = notes


def _update_compliance_after_session(
    owner_id: str,
    session: dict[str, Any],
    duration_minutes: float,
) -> dict[str, Any]:
    """Count one report and update the running mean and qualifying UTC dates under lock."""
    compliance = _compliance[owner_id]
    compliance["total_sessions"] += 1
    compliance["total_minutes"] += duration_minutes
    compliance["last_session_date"] = session["completed_at"]
    enrollment = _enrollments[owner_id]
    completed = datetime.fromisoformat(session["completed_at"])
    if duration_minutes >= _GENUS_PARAMS["min_session_minutes"]:
        compliance["completed_sessions"] += 1
        today = completed.date()
        previous = enrollment.get("last_qualifying_day")
        streak = advance_streak(previous, compliance["current_streak_days"], today)
        enrollment["last_qualifying_day"] = max(today, previous or today)
        compliance["current_streak_days"] = streak
        compliance["longest_streak_days"] = max(streak, compliance["longest_streak_days"])
    mean = compliance["avg_session_quality"]
    compliance["avg_session_quality"] = (
        mean + (session["entrainment_quality"] - mean) / compliance["total_sessions"]
    )
    days_enrolled = max(
        (completed - datetime.fromisoformat(enrollment["enrollment_date"])).days + 1,
        1,
    )
    expected = days_enrolled * _GENUS_PARAMS["min_days_per_week"] / 7
    compliance["weekly_adherence_percent"] = min(
        100.0, (compliance["completed_sessions"] / max(1.0, expected)) * 100.0
    )
    return compliance


@router.post(
    "/session/{session_id}/complete",
    responses={
        404: {"description": "Unknown or unowned session"},
        409: {"description": "Session already completed"},
    },
)
def complete_genus_session(
    session_id: str,
    duration_minutes: float = Query(..., ge=0.0, le=180.0),
    frequency_lock_percent: float = Query(100.0, ge=0.0, le=100.0),
    entrainment_quality: float | None = Query(None, ge=0.0, le=1.0),
    interruptions: int = Query(0, ge=0),
    notes: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Finish an owned session once. Repeat submissions return 409 without changing totals."""
    with _LOCK:
        target_session = _sessions.get(user_id, {}).get(session_id)
        if target_session is None:
            raise HTTPException(404, "Session not found")
        if target_session["completed_at"] is not None:
            raise HTTPException(409, "Session already completed")
        completed = target_session.copy()
        _apply_completion_data(
            completed,
            duration_minutes,
            frequency_lock_percent,
            entrainment_quality,
            interruptions,
            notes,
        )
        keep_latest(_sessions[user_id], session_id, checked(completed))
        compliance = _update_compliance_after_session(user_id, completed, duration_minutes).copy()
    return {
        "status": "completed",
        "session_id": session_id,
        "duration_minutes": duration_minutes,
        "frequency_lock_percent": frequency_lock_percent,
        "session_quality": completed["entrainment_quality"],
        "compliance": {
            "total_sessions": compliance["total_sessions"],
            "completed_sessions": compliance["completed_sessions"],
            "current_streak": compliance["current_streak_days"],
            "weekly_adherence": f"{compliance['weekly_adherence_percent']:.1f}%",
        },
    }


@router.get("/compliance/{path_user_id}")
def get_genus_compliance(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # GENUS compliance is private clinical data; serve the token user's own.
    """Read the signed-in account’s compliance snapshot regardless of the path ID."""
    del path_user_id
    with _LOCK:
        compliance = _compliance.get(user_id, {}).copy()
    if not compliance:
        raise HTTPException(404, "User not found in GENUS protocol")
    return compliance


@router.get("/progress/{path_user_id}")
def get_genus_progress(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller’s phase, compliance and count of all starts since enrolment."""
    del path_user_id
    with _LOCK:
        enrollment = _enrollments.get(user_id)
        compliance = _compliance.get(user_id, {}).copy()
        if enrollment is None or not compliance:
            raise HTTPException(404, "User not enrolled in GENUS protocol")
        session_count = enrollment["session_count"]
    days_enrolled = (_now() - datetime.fromisoformat(enrollment["enrollment_date"])).days
    next_assessment = (
        datetime.fromisoformat(enrollment["enrollment_date"]) + timedelta(days=30)
    ).isoformat()
    # Determine phase from days + compliance
    if days_enrolled < 7:
        phase = ProtocolPhase.SCREENING
    elif days_enrolled < 28:
        phase = ProtocolPhase.BASELINE
    elif compliance["completed_sessions"] < 60:
        phase = ProtocolPhase.ACTIVE
    elif days_enrolled < 180:
        phase = ProtocolPhase.MAINTENANCE
    else:
        phase = ProtocolPhase.COMPLETED
    return {
        "user_id": user_id,
        "protocol_phase": phase.value,
        "enrollment_date": enrollment["enrollment_date"],
        "days_enrolled": days_enrolled,
        "compliance": compliance,
        "session_count": session_count,
        "recommendations": [
            "Aim for 5+ sessions per week for best cognitive outcomes",
            "Schedule sessions at a consistent time of day",
            "Track cognitive symptoms weekly",
        ],
        "next_assessment_due": next_assessment,
    }


@router.get("/research-summary")
def get_genus_research_summary() -> dict[str, Any]:
    """Return static research information without running a stimulus or assessment."""
    return {
        "title": "GENUS: Gamma ENtrainment Using Sensory Stimulation",
        "institution": "MIT Picower Institute for Learning and Memory",
        "lead_researcher": "Li-Huei Tsai, PhD",
        "trial_registration": "NCT04055376",
        "mechanism": (
            "40 Hz audio-visual stimulation drives cortical gamma oscillations, "
            "which in animal models reduce amyloid plaques and tau tangles and "
            "improve cognition."
        ),
        "protocol_duration": "1 hour per day, 5+ days per week, ≥6 months",
        "primary_outcomes": [
            "Cognitive function (ADAS-Cog, MMSE)",
            "Biomarker changes (amyloid PET, tau)",
            "Daily living activities (ADCS-ADL)",
        ],
        "safety_notes": [
            "Not suitable for users with photosensitive epilepsy",
            "Not suitable for users with active pacemakers",
            "Stop sessions if headache or discomfort occurs",
        ],
        "references": [
            "Martorell et al. Cell 2019",
            "Iaccarino et al. Nature 2016",
            "Adaikkan et al. Neuron 2019",
        ],
    }


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s GENUS enrollment, sessions, and compliance records."""
    removed = 0
    with _LOCK:
        if _enrollments.pop(user_id, None) is not None:
            removed += 1
        sessions = _sessions.pop(user_id, None)
        if sessions is not None:
            removed += len(sessions) or 1
        if _compliance.pop(user_id, None) is not None:
            removed += 1
    return removed
