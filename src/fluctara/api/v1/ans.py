# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ANS
"""Standalone-compatible ANS targeting routes.

The standalone contract exposes an ANS catalogue, goal-based
recommendation, session lifecycle, breath-pattern lookup, and
state classification. This router keeps those surfaces available
while delegating the physiological protocol data to
``fluctara.protocols.ans``.

Authorisation
-------------
A session records a person's autonomic state — their live HRV metrics
(LF/HF power, RMSSD, coherence, heart rate) captured during a protocol
run — so it is private to the authenticated user who started it.
``start_session`` binds the owner from the verified token; every by-id
read or mutation (``update``/``advance``/``status``/``end``) resolves
through :func:`_load_owned`, and a session owned by another user is
refused byte-identically to a missing one (constant 404, no existence
oracle). The protocol catalogue, goal recommendation, breath-pattern
lookup and state classifier hold no per-user data and stay shared.

Breath patterns
---------------
``GET /breath-patterns`` lists the cited catalogue of
:mod:`fluctara.protocols.breath_patterns`, the one both breath pacers serve: each
pattern's ordered phases, its source and whether that source gives the seconds.

Biometric choice
----------------
LF/HF power, RMSSD, coherence, heart rate and breathing rate are biometric.
Starting a session with initial metrics, updating a session, a recommendation
from current metrics and the state classifier need the explicit
``PUR-BIOMETRIC`` choice and otherwise answer 403 ``privacy_choice_required``;
a session without metrics and a goal-only recommendation do not. Withdrawing
the choice drops the caller's sessions with their metrics
(:func:`forget_ans_sessions`).
"""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from threading import RLock
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.ans_cardiorespiratory import router as cardiorespiratory_router
from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.protocols.breath_patterns import PATTERNS as CITED_PATTERNS
from fluctara.protocols.breath_patterns import CitedBreathPattern, PhaseKind

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from fluctara.protocols.ans import ANSMode, ANSProtocol

router = APIRouter(prefix="/api/v1/ans", tags=["ans"])

_SESSION_NOT_FOUND = "Session not found"

_LOCK = RLock()
_SESSIONS: dict[str, dict[str, Any]] = {}

_PHASE_PROFILES: dict[str, tuple[tuple[str, float], ...]] = {
    "parasympathetic": (
        ("settle", 0.2),
        ("vagal_activation", 0.6),
        ("integration", 0.2),
    ),
    "sympathetic": (
        ("prime", 0.2),
        ("engage", 0.6),
        ("cool_down", 0.2),
    ),
    "balanced": (
        ("centre", 0.2),
        ("stabilise", 0.6),
        ("integrate", 0.2),
    ),
    "vagal_tone": (
        ("slow_breath", 0.2),
        ("resonance", 0.6),
        ("rest", 0.2),
    ),
    "stress_recovery": (
        ("downshift", 0.2),
        ("cohere", 0.6),
        ("recover", 0.2),
    ),
}


def _listed(pattern: CitedBreathPattern) -> dict[str, Any]:
    """Project a catalogue pattern into this router's listing.

    ``inhalation_seconds`` counts every inhale (cyclic sighing's topping-up inhale
    included) and ``exhalation_seconds`` the exhale; ``phases`` gives the whole cycle in
    order, holds included.
    """
    return {
        "pattern": pattern.pattern_id,
        "breathing_rate_bpm": round(pattern.breaths_per_minute, 2),
        "inhalation_seconds": (
            pattern.seconds(PhaseKind.INHALE) + pattern.seconds(PhaseKind.INHALE_TOP_UP)
        ),
        "exhalation_seconds": pattern.seconds(PhaseKind.EXHALE),
        "description": pattern.name,
        "phases": [[phase.kind.value, phase.seconds] for phase in pattern.phases],
        "citation": pattern.citation,
        "timing_source": pattern.timing_source.value,
        "source_protocol": pattern.source_protocol,
    }


#: The cited catalogue in this router's listing shape. A pattern without a source
#: supporting its timing is not listed.
_BREATH_PATTERNS: list[dict[str, Any]] = [_listed(p) for p in CITED_PATTERNS.values()]


class ANSMetricsInput(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    """Input ANS metrics for recommendation and session updates."""

    lf_power: float = Field(0.5, ge=0.0, le=1.0)
    hf_power: float = Field(0.5, ge=0.0, le=1.0)
    lf_hf_ratio: float = Field(1.0, ge=0.0, le=10.0)
    rmssd: float = Field(40.0, ge=0.0)
    coherence: float = Field(0.5, ge=0.0, le=1.0)
    heart_rate: float = Field(70.0, ge=30.0, le=220.0)
    respiratory_rate: float = Field(12.0, ge=3.0, le=30.0)


class ANSClassifyRequest(BaseModel):
    """Readings to classify, sent in the request body so they never appear in a URL or its logs."""

    model_config = ConfigDict(allow_inf_nan=False)

    lf_hf_ratio: float = Field(..., ge=0.0, le=10.0)
    rmssd: float = Field(..., ge=0.0)
    heart_rate: float = Field(..., ge=30.0, le=220.0)


class ANSProtocolRequest(BaseModel):
    """Request to start an ANS session."""

    protocol_type: str = Field(..., description="ANS protocol type")
    initial_metrics: ANSMetricsInput | None = None


class ANSRecommendationRequest(BaseModel):
    """Request for a goal-guided ANS recommendation."""

    goal: str = Field(..., description="User goal such as relaxation or focus")
    current_metrics: ANSMetricsInput | None = None


class ANSSessionUpdateRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    """Request to update an active ANS session."""

    session_id: str = Field(...)
    metrics: ANSMetricsInput = Field(...)
    elapsed_seconds: float = Field(..., ge=0.0)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _protocol_payload(protocol: Any) -> dict[str, Any]:
    payload = asdict(protocol)
    payload["mode"] = protocol.mode.value
    return payload


def _metrics_payload(metrics: ANSMetricsInput | None) -> dict[str, Any] | None:
    if metrics is None:
        return None
    return metrics.model_dump()


def _phase_plan(mode: str, duration_min: int) -> list[dict[str, Any]]:
    profile = _PHASE_PROFILES[mode]
    durations = [max(1, int(round(duration_min * share))) for _, share in profile]
    durations[-1] = max(1, duration_min - sum(durations[:-1]))
    return [
        {"name": name, "duration_min": duration, "mode": mode}
        for (name, _), duration in zip(profile, durations, strict=True)
    ]


def _classify_ans_state(metrics: ANSMetricsInput) -> str:
    if metrics.lf_hf_ratio >= 2.0 or metrics.heart_rate >= 95.0:
        return "stress_recovery"
    if metrics.lf_hf_ratio >= 1.5:
        return "parasympathetic"
    if metrics.rmssd < 20.0:
        return "vagal_tone"
    if metrics.lf_hf_ratio <= 0.8:
        return "sympathetic"
    return "balanced"


def _require_biometric_choice(user_id: str) -> None:
    """Refuse autonomic metrics without the explicit biometric choice.

    HRV power bands, RMSSD, coherence, heart rate and breathing rate are biometric (see
    :func:`require_biometric_choice`).
    """
    require_biometric_choice(user_id)


def forget_ans_sessions(user_id: str, db: Session) -> int:
    """Drop ``user_id``'s ANS sessions with the metrics they hold; returns how many went.

    The sessions live in process memory, so ``db`` is not needed.
    """
    del db
    with _LOCK:
        owned = [sid for sid, item in _SESSIONS.items() if item.get("user_id") == user_id]
        for sid in owned:
            del _SESSIONS[sid]
    return len(owned)


def _store_session(session: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        _SESSIONS[session["session_id"]] = session
    return session


def _load_session(session_id: str) -> dict[str, Any] | None:
    with _LOCK:
        return _SESSIONS.get(session_id)


def _load_owned(session_id: str, user_id: str) -> dict[str, Any] | None:
    """Return the session only if it exists and belongs to ``user_id``.

    A session owned by another user is indistinguishable from a missing
    one (both yield ``None`` → a constant 404), so foreign ownership
    leaks no existence signal.
    """
    session = _load_session(session_id)
    if session is None or session.get("user_id") != user_id:
        return None
    return session


def _session_snapshot(session: dict[str, Any]) -> dict[str, Any]:
    snapshot = dict(session)
    snapshot["protocol"] = _protocol_payload(session["protocol"])
    snapshot["initial_metrics"] = _metrics_payload(session.get("initial_metrics"))
    snapshot["latest_metrics"] = _metrics_payload(session.get("latest_metrics"))
    return snapshot


def _recommend_protocol(
    goal: str, current_metrics: ANSMetricsInput | None
) -> tuple[ANSProtocol, str]:
    from fluctara.protocols.ans import HRVMetrics, select_protocol

    if current_metrics is not None:
        hrv = HRVMetrics(
            rmssd_ms=current_metrics.rmssd,
            sdnn_ms=current_metrics.rmssd,
            lf_power=current_metrics.lf_power,
            hf_power=current_metrics.hf_power,
        )
        return select_protocol(hrv=hrv, goal=goal), "hrv-guided"
    return select_protocol(goal=goal), "goal-guided"


def _parse_mode(protocol_type: str) -> ANSMode:
    from fluctara.protocols.ans import ANSMode

    try:
        return ANSMode(protocol_type.lower())
    except ValueError as exc:
        valid = [mode.value for mode in ANSMode]
        raise HTTPException(
            status_code=400,
            detail=(f"Invalid protocol type: {protocol_type}. Valid types: {valid}"),
        ) from exc


def _new_session(
    protocol: ANSProtocol,
    initial_metrics: ANSMetricsInput | None,
    user_id: str,
) -> dict[str, Any]:
    session_id = f"ans_{uuid.uuid4().hex[:12]}"
    phases = _phase_plan(protocol.mode, protocol.duration_min)
    session = {
        "session_id": session_id,
        "user_id": user_id,
        "protocol": protocol,
        "protocol_type": protocol.mode.value,
        "status": "active",
        "current_phase_index": 0,
        "current_phase": phases[0],
        "phases": phases,
        "total_phases": len(phases),
        "started_at": _now_iso(),
        "ended_at": None,
        "elapsed_seconds": 0.0,
        "state": "balanced",
        "initial_metrics": initial_metrics,
        "latest_metrics": initial_metrics,
    }
    return _store_session(session)


@router.get("/protocols")
def list_protocols() -> dict[str, Any]:
    from fluctara.protocols.ans import ANSMode, get_protocol

    protocols = [_protocol_payload(get_protocol(mode)) for mode in ANSMode]
    return {"protocols": protocols, "total_count": len(protocols)}


@router.get("/protocols/{protocol_type}")
def protocol_details(protocol_type: str) -> dict[str, Any]:
    from fluctara.protocols.ans import get_protocol

    mode = _parse_mode(protocol_type)
    protocol = get_protocol(mode)
    return _protocol_payload(protocol)


@router.post("/recommend")
def recommend(
    request: ANSRecommendationRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Recommend a protocol for a goal, guided by the caller's metrics when given."""
    if request.current_metrics is not None:
        _require_biometric_choice(user_id)
    protocol, selection_mode = _recommend_protocol(request.goal, request.current_metrics)
    return {
        "goal": request.goal,
        "selection_mode": selection_mode,
        "protocol": _protocol_payload(protocol),
        "current_metrics": _metrics_payload(request.current_metrics),
    }


@router.post("/session/start")
def start_session(
    request: ANSProtocolRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start a session for the caller; initial metrics need the biometric choice."""
    from fluctara.protocols.ans import get_protocol

    if request.initial_metrics is not None:
        _require_biometric_choice(user_id)
    mode = _parse_mode(request.protocol_type)
    protocol = get_protocol(mode)
    return _session_snapshot(_new_session(protocol, request.initial_metrics, user_id))


@router.post("/session/update")
def update_session(
    request: ANSSessionUpdateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record the caller's latest metrics in their session and classify the state."""
    _require_biometric_choice(user_id)
    session = _load_owned(request.session_id, user_id)
    if session is None:
        raise HTTPException(status_code=404, detail=_SESSION_NOT_FOUND)

    state = _classify_ans_state(request.metrics)
    session["elapsed_seconds"] = request.elapsed_seconds
    session["latest_metrics"] = request.metrics
    session["state"] = state
    session["current_phase"] = dict(session["current_phase"], state=state)
    return _session_snapshot(session)


@router.post("/session/{session_id}/advance")
def advance_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    session = _load_owned(session_id, user_id)
    if session is None:
        raise HTTPException(status_code=404, detail=_SESSION_NOT_FOUND)

    next_index = int(session["current_phase_index"]) + 1
    if next_index >= len(session["phases"]):
        session["status"] = "completed"
        session["current_phase_index"] = len(session["phases"]) - 1
        session["current_phase"] = None
        session["ended_at"] = _now_iso()
    else:
        session["current_phase_index"] = next_index
        session["current_phase"] = session["phases"][next_index]
    return _session_snapshot(session)


@router.get("/session/{session_id}/status")
def session_status(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    session = _load_owned(session_id, user_id)
    if session is None:
        raise HTTPException(status_code=404, detail=_SESSION_NOT_FOUND)
    return _session_snapshot(session)


@router.post("/session/{session_id}/end")
def end_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    session = _load_owned(session_id, user_id)
    if session is None:
        raise HTTPException(status_code=404, detail=_SESSION_NOT_FOUND)

    session["status"] = "completed"
    session["ended_at"] = _now_iso()
    session["current_phase"] = None
    return {
        "session_id": session_id,
        "protocol_type": session["protocol_type"],
        "status": session["status"],
        "total_phases": session["total_phases"],
        "started_at": session["started_at"],
        "ended_at": session["ended_at"],
        "elapsed_seconds": session["elapsed_seconds"],
        "final_state": session["state"],
    }


@router.get("/breath-patterns")
def breath_patterns() -> dict[str, Any]:
    """List the cited breathing patterns with their phases and sources."""
    return {"patterns": list(_BREATH_PATTERNS)}


@router.post("/classify")
def classify(
    req: ANSClassifyRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Classify the caller's autonomic state from LF/HF ratio, RMSSD and heart rate.

    The readings travel in the body: in a query string they would be written to every proxy
    and access log on the way.
    """
    _require_biometric_choice(user_id)
    state = _classify_ans_state(
        ANSMetricsInput(
            lf_power=0.5,
            hf_power=0.5,
            lf_hf_ratio=req.lf_hf_ratio,
            rmssd=req.rmssd,
            coherence=0.5,
            heart_rate=req.heart_rate,
            respiratory_rate=12.0,
        )
    )
    return {
        "lf_hf_ratio": req.lf_hf_ratio,
        "rmssd": req.rmssd,
        "heart_rate": req.heart_rate,
        "ans_state": state,
    }


router.include_router(cardiorespiratory_router)
