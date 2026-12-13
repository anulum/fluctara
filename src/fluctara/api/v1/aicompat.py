# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Protocol Optimization Standalone Compatibility (Batch C)
"""Compatibility routes for protocol tuning under ``/api/v3/ai``.

Nothing here learns. A session nudges the caller's protocol towards the catalogue
default for the chosen goal, weighted by an achievement score computed from the
biometrics the client sends; that is the whole method, and every answer states it
(:data:`TUNING_METHOD`, :data:`TUNING_BASIS`). The routes do not predict how a future
session will go, do not know when a person is at their best, and keep no model: the
earlier "predicted achievement", "optimal hours", "adaptation rate", "plateau
threshold" and simulated Q-learning statistics were invented numbers and are gone.

Sessions and profiles are per-account process state, bounded by
:data:`MAX_ACTIVE_SESSIONS` and :data:`MAX_GOAL_HISTORY`, and lost on restart.

Optimisation sessions (`_sessions`, keyed by a server-generated session id)
and profiles (`_profiles`, keyed by the account id) are per-account.
`start_session` stamps the caller as owner, and every route that reads,
mutates, or ends a session by id (`/session/update`, `/session/end`,
`/session/{id}/status`) resolves it through `_owned_session`, so one account
can neither read, adjust, nor terminate another's session; a foreign session
id folds into the same 404 (or inactive status) a missing one returns. The
`profile/{id}` routes ignore the path id and read the caller's own profile.
`/analytics/model-stats` deliberately returns fleet-wide aggregate counts
only (no per-account rows) — an operator-surface metric, not per-user data.

EEG band powers, heart rate, HRV, coherence and stress are biometric, and the
achievement scores computed from them are derived from them. Every request that
carries them — a session started with initial biometrics, an update, an end, a
score of current biometrics and a protocol optimisation — needs the explicit
``PUR-BIOMETRIC`` choice and otherwise answers 403 ``privacy_choice_required``.
Withdrawing the choice drops the caller's sessions and the achievement scores in
their profile (:func:`forget_tuning_biometrics`); ratings and counts stay.
"""

from __future__ import annotations

import math
import time
import uuid
from enum import StrEnum
from threading import RLock
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.api.v1.privacy import require_biometric_choice

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v3/ai", tags=["ai-v3"])

MAX_ACTIVE_SESSIONS = 20
"""Most optimisation sessions one account may hold open."""

MAX_GOAL_HISTORY = 500
"""Maximum scores per goal and maximum ratings across goals for one account."""

TUNING_METHOD = "catalogue_default_blend"
"""How an adjusted protocol is produced."""

TUNING_BASIS = (
    "Each parameter moves from the client's current value towards the catalogue default "
    "for the goal by a weight of 0.3 to 0.8, larger when the achievement score computed "
    "from the supplied biometrics is lower. The catalogue defaults and the weights are "
    "product design values; nothing here is fitted to data or measures an effect."
)
"""What the tuning is, and what it is not."""

ACHIEVEMENT_BASIS = (
    "Mean of the supplied biometric values the goal names, capped at 100. It scores what "
    "the client sent, not what the person experienced."
)
"""What an achievement score is computed from."""


class OptimizationGoal(StrEnum):
    """Catalogue keys shared by scoring, suggested hours and protocol defaults."""

    FOCUS = "focus"
    RELAXATION = "relaxation"
    MEDITATION = "meditation"
    SLEEP = "sleep"
    CREATIVITY = "creativity"
    ENERGY = "energy"
    COHERENCE = "coherence"
    CUSTOM = "custom"


_GOAL_DESCRIPTIONS: dict[OptimizationGoal, str] = {
    OptimizationGoal.FOCUS: (
        "Enhance concentration and mental clarity using beta wave entrainment"
    ),
    OptimizationGoal.RELAXATION: "Reduce stress and promote calm using alpha wave protocols",
    OptimizationGoal.MEDITATION: "Deepen meditative states with theta wave entrainment",
    OptimizationGoal.SLEEP: "Facilitate sleep onset with delta wave protocols",
    OptimizationGoal.CREATIVITY: "Enhance creative thinking at the alpha-theta border",
    OptimizationGoal.ENERGY: "Boost alertness and energy with high beta/gamma protocols",
    OptimizationGoal.COHERENCE: "Optimize heart-brain coherence at 0.10 Hz",
    OptimizationGoal.CUSTOM: "Custom optimization based on user-defined targets",
}

_DEFAULT_PROTOCOLS: dict[OptimizationGoal, dict[str, float]] = {
    OptimizationGoal.FOCUS: {
        "beat_frequency": 15.0,
        "volume": 0.75,
        "visual_intensity": 0.6,
        "haptic_intensity": 0.5,
        "modulation_depth": 0.7,
    },
    OptimizationGoal.RELAXATION: {
        "beat_frequency": 10.0,
        "volume": 0.6,
        "visual_intensity": 0.4,
        "haptic_intensity": 0.3,
        "modulation_depth": 0.8,
    },
    OptimizationGoal.MEDITATION: {
        "beat_frequency": 6.0,
        "volume": 0.55,
        "visual_intensity": 0.3,
        "haptic_intensity": 0.2,
        "modulation_depth": 0.9,
    },
    OptimizationGoal.SLEEP: {
        "beat_frequency": 2.0,
        "volume": 0.45,
        "visual_intensity": 0.15,
        "haptic_intensity": 0.1,
        "modulation_depth": 0.95,
    },
    OptimizationGoal.CREATIVITY: {
        "beat_frequency": 7.5,
        "volume": 0.65,
        "visual_intensity": 0.5,
        "haptic_intensity": 0.35,
        "modulation_depth": 0.75,
    },
    OptimizationGoal.ENERGY: {
        "beat_frequency": 20.0,
        "volume": 0.85,
        "visual_intensity": 0.75,
        "haptic_intensity": 0.6,
        "modulation_depth": 0.6,
    },
    OptimizationGoal.COHERENCE: {
        "beat_frequency": 0.1,
        "volume": 0.55,
        "visual_intensity": 0.4,
        "haptic_intensity": 0.3,
        "modulation_depth": 0.85,
    },
    OptimizationGoal.CUSTOM: {
        "beat_frequency": 10.0,
        "volume": 0.65,
        "visual_intensity": 0.5,
        "haptic_intensity": 0.4,
        "modulation_depth": 0.7,
    },
}


class BiometricInput(BaseModel):
    """Client readings used for scoring. Omitted fields take the listed defaults."""

    eeg_alpha: float = Field(0.0, ge=0.0, le=100.0)
    eeg_beta: float = Field(0.0, ge=0.0, le=100.0)
    eeg_theta: float = Field(0.0, ge=0.0, le=100.0)
    eeg_gamma: float = Field(0.0, ge=0.0, le=100.0)
    eeg_delta: float = Field(0.0, ge=0.0, le=100.0)
    focus_score: float = Field(0.0, ge=0.0, le=100.0)
    relaxation_score: float = Field(0.0, ge=0.0, le=100.0)
    meditation_score: float = Field(0.0, ge=0.0, le=100.0)
    heart_rate: float = Field(70.0, ge=30.0, le=220.0)
    hrv_rmssd: float = Field(40.0, ge=0.0, le=200.0)
    hrv_coherence: float = Field(50.0, ge=0.0, le=100.0)
    stress_index: float = Field(50.0, ge=0.0, le=200.0)


class SessionStartRequest(BaseModel):
    """Choose a goal and optionally supply readings and protocol overrides."""

    goal: str = Field(...)
    initial_biometrics: BiometricInput | None = None
    initial_protocol: dict[str, Any] | None = None


class SessionUpdateRequest(BaseModel):
    """Apply current readings to the latest protocol of an open session."""

    session_id: str = Field(..., min_length=1)
    current_biometrics: BiometricInput


class SessionEndRequest(BaseModel):
    """Record final readings for scoring and an optional one-to-five rating."""

    session_id: str = Field(..., min_length=1)
    final_biometrics: BiometricInput
    user_rating: float | None = Field(None, ge=1.0, le=5.0)


class RecommendationRequest(BaseModel):
    """Select a goal for a catalogue recommendation and recent score summary."""

    goal: str = Field(...)


class PredictionRequest(BaseModel):
    """Request a current score and history for one goal without forecasting."""

    goal: str = Field(...)
    current_biometrics: BiometricInput | None = None


class ProtocolOptimizeRequest(BaseModel):
    """Blend the supplied settings once without opening a tuning session."""

    goal: str
    current_protocol: dict[str, Any]
    current_biometrics: BiometricInput


_LOCK = RLock()
_sessions: dict[str, dict[str, Any]] = {}
_profiles: dict[str, dict[str, Any]] = {}


def forget_tuning_biometrics(user_id: str, db: Session) -> int:
    """Drop ``user_id``'s sessions and achievement scores; returns how many items went.

    Session settings and scores can be derived from readings. Raw readings are discarded.
    Ratings and session counts are the caller's own statements and stay. Everything lives in
    process memory, so ``db`` is not needed, and no profile is created just to forget it.
    """
    del db
    with _LOCK:
        owned = [sid for sid, item in _sessions.items() if item["user_id"] == user_id]
        for sid in owned:
            del _sessions[sid]
        forgotten = len(owned)
        profile = _profiles.get(user_id)
        if profile is not None:
            forgotten += sum(len(scores) for scores in profile["goal_history"].values())
            profile["goal_history"] = {}
    return forgotten


def _parse_goal(goal_str: str) -> OptimizationGoal:
    """Resolve a case-insensitive catalogue key or report the supported goals."""
    try:
        return OptimizationGoal(goal_str.lower())
    except ValueError as exc:
        valid = [g.value for g in OptimizationGoal]
        raise HTTPException(400, f"Invalid goal: {goal_str}. Valid goals: {valid}") from exc


def _ensure_profile(user_id: str) -> dict[str, Any]:
    """Find or initialise the account counters and rolling histories."""
    with _LOCK:
        if user_id not in _profiles:
            _profiles[user_id] = {
                "user_id": user_id,
                "session_count": 0,
                "ratings": [],
                "goal_history": {},
                "last_session_at": None,
            }
        return _profiles[user_id]


def _owned_session(session_id: str, user_id: str) -> dict[str, Any]:
    """Resolve a session the caller owns, else 404.

    A session belonging to another account folds into the same 404 a missing
    session returns, so an id cannot be probed for existence across accounts.
    """
    with _LOCK:
        session = _sessions.get(session_id)
    if session is None or session["user_id"] != user_id:
        raise HTTPException(404, "Session not found")
    return session


def _achievement_score(bio: BiometricInput, goal: OptimizationGoal) -> float:
    """Closed-form 0..100 achievement from biometrics."""
    if goal == OptimizationGoal.FOCUS:
        return min(100.0, (bio.focus_score + bio.eeg_beta + bio.eeg_gamma) / 3.0)
    if goal == OptimizationGoal.RELAXATION:
        return min(100.0, (bio.relaxation_score + bio.eeg_alpha + bio.hrv_coherence) / 3.0)
    if goal == OptimizationGoal.MEDITATION:
        return min(100.0, (bio.meditation_score + bio.eeg_theta) / 2.0)
    if goal == OptimizationGoal.SLEEP:
        return min(100.0, (bio.eeg_delta + bio.relaxation_score) / 2.0)
    if goal == OptimizationGoal.CREATIVITY:
        return min(100.0, (bio.eeg_alpha + bio.eeg_theta) / 2.0)
    if goal == OptimizationGoal.ENERGY:
        return min(100.0, (bio.eeg_beta + bio.eeg_gamma + bio.focus_score) / 3.0)
    if goal == OptimizationGoal.COHERENCE:
        return min(100.0, bio.hrv_coherence)
    # CUSTOM: balanced weighting
    return min(100.0, (bio.focus_score + bio.relaxation_score + bio.hrv_coherence) / 3.0)


def _default_protocol(goal: OptimizationGoal) -> dict[str, float]:
    """Return an independent copy of the goal settings."""
    return dict(_DEFAULT_PROTOCOLS[goal])


def _protocol_number(
    protocol: dict[str, Any], key: str, default: float, *, label: str = "current_protocol"
) -> float:
    """Read a numeric protocol value, answering 400 on a non-numeric client value.

    ``current_protocol``/``initial_protocol`` are ``dict[str, Any]`` so their
    values are not coerced by Pydantic; a non-numeric value on a real protocol
    key used to reach ``float(...)`` unguarded and surface as a 500, and
    ``float()`` accepts JSON ``NaN``/``Infinity`` without raising, so a
    non-finite value used to sail through the except guard into the stored
    protocol. A missing key falls back to ``default``; a numeric string is
    still accepted.
    """
    if key not in protocol:
        return default
    value = protocol[key]
    if isinstance(value, bool):
        raise HTTPException(400, f"{label}[{key!r}] must be numeric")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(400, f"{label}[{key!r}] must be numeric") from exc
    if not math.isfinite(result):
        raise HTTPException(400, f"{label}[{key!r}] must be finite")
    return result


def _optimise_protocol(
    goal: OptimizationGoal, current: dict[str, Any], bio: BiometricInput
) -> dict[str, float]:
    """Adjust protocol towards default target, biased by current achievement."""
    target = _default_protocol(goal)
    achievement = _achievement_score(bio, goal) / 100.0
    # If achievement is already high, stay closer to current; else move towards target.
    alpha = 0.3 + (1.0 - achievement) * 0.5  # 0.3..0.8
    optimised: dict[str, float] = {}
    for key, default_value in target.items():
        current_value = _protocol_number(current, key, default_value)
        optimised[key] = round(current_value * (1.0 - alpha) + default_value * alpha, 4)
    return optimised


def _describe_changes(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """Describe adjustments that exceed the display threshold for each setting."""
    changes: list[str] = []
    thresholds = {
        "beat_frequency": 0.5,
        "volume": 0.05,
        "visual_intensity": 0.05,
        "haptic_intensity": 0.05,
        "modulation_depth": 0.05,
    }
    for key, thresh in thresholds.items():
        # ``old`` is the client-supplied protocol; ``new`` is the server-built
        # optimised dict (always clean floats), so only ``old`` needs guarding.
        old_v = _protocol_number(old, key, 0.0)
        new_v = float(new.get(key, 0.0))
        if abs(new_v - old_v) > thresh:
            if key == "beat_frequency":
                changes.append(f"Beat frequency: {old_v:.1f} -> {new_v:.1f} Hz")
            else:
                changes.append(f"{key.replace('_', ' ').title()}: {old_v:.0%} -> {new_v:.0%}")
    return changes if changes else ["No significant changes recommended"]


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.post("/session/start")
def start_session(
    request: SessionStartRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Open a tuning session; initial biometrics need the biometric choice."""
    if request.initial_biometrics is not None:
        require_biometric_choice(user_id)
    goal = _parse_goal(request.goal)
    session_id = uuid.uuid4().hex[:16]
    protocol = _default_protocol(goal)
    if request.initial_protocol:
        for key in request.initial_protocol:
            if key in protocol:
                protocol[key] = _protocol_number(
                    request.initial_protocol, key, protocol[key], label="initial_protocol"
                )
    bio = request.initial_biometrics or BiometricInput.model_construct()
    entry = {
        "session_id": session_id,
        "user_id": user_id,
        "goal": goal.value,
        "start_time": time.monotonic(),
        "protocol": dict(protocol),
        "adjustments": 0,
    }
    with _LOCK:
        open_sessions = sum(1 for s in _sessions.values() if s["user_id"] == user_id)
        if open_sessions >= MAX_ACTIVE_SESSIONS:
            raise HTTPException(
                409, f"At most {MAX_ACTIVE_SESSIONS} optimisation sessions may be open at once"
            )
        _ensure_profile(user_id)
        _sessions[session_id] = entry
    return {
        "session_id": session_id,
        "user_id": user_id,
        "goal": goal.value,
        "initial_protocol": protocol,
        "initial_achievement": round(_achievement_score(bio, goal), 2),
        "achievement_basis": ACHIEVEMENT_BASIS,
        "method": TUNING_METHOD,
        "basis": TUNING_BASIS,
    }


@router.post("/session/update")
def update_session(
    request: SessionUpdateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Nudge the caller's protocol from current biometrics; needs the biometric choice."""
    require_biometric_choice(user_id)
    with _LOCK:
        session = _owned_session(request.session_id, user_id)
        current_protocol = session["protocol"]
        goal = OptimizationGoal(session["goal"])
        optimised = _optimise_protocol(goal, current_protocol, request.current_biometrics)
        session["protocol"] = dict(optimised)
        session["adjustments"] += 1
        adjustments = session["adjustments"]
    achievement = _achievement_score(request.current_biometrics, goal)
    return {
        "session_id": request.session_id,
        "adjusted_protocol": optimised,
        "changes": _describe_changes(current_protocol, optimised),
        "achievement": round(achievement, 2),
        "achievement_basis": ACHIEVEMENT_BASIS,
        "method": TUNING_METHOD,
        "basis": TUNING_BASIS,
        "adjustments": adjustments,
    }


@router.post("/session/end")
def end_session(
    request: SessionEndRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Close the caller's session and record its final score; needs the biometric choice."""
    require_biometric_choice(user_id)
    with _LOCK:
        session = _owned_session(request.session_id, user_id)
        _sessions.pop(request.session_id, None)
        goal = OptimizationGoal(session["goal"])
        achievement = _achievement_score(request.final_biometrics, goal)
        duration_seconds = time.monotonic() - session["start_time"]
        profile = _ensure_profile(session["user_id"])
        profile["session_count"] += 1
        profile["last_session_at"] = time.time()
        history = profile["goal_history"].setdefault(goal.value, [])
        history.append(round(achievement, 2))
        del history[:-MAX_GOAL_HISTORY]
        if request.user_rating is not None:
            profile["ratings"].append(float(request.user_rating))
            del profile["ratings"][:-MAX_GOAL_HISTORY]
    return {
        "session_id": request.session_id,
        "goal": goal.value,
        "duration_seconds": round(duration_seconds, 2),
        "final_achievement": round(achievement, 2),
        "user_rating": request.user_rating,
        "adjustments": session["adjustments"],
    }


@router.get("/session/{session_id}/status")
def session_status(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Report elapsed seconds and adjustment count for an owned, open session."""
    with _LOCK:
        session = _sessions.get(session_id)
    # A foreign session is indistinguishable from a missing one — both inactive,
    # so status cannot be used to probe another account's session existence.
    if session is None or session["user_id"] != user_id:
        return {"session_id": session_id, "active": False}
    return {
        "session_id": session_id,
        "active": True,
        "goal": session["goal"],
        "user_id": session["user_id"],
        "elapsed_seconds": round(time.monotonic() - session["start_time"], 2),
        "protocol_adjustments": session["adjustments"],
    }


@router.post("/recommendations")
def recommendations(
    request: RecommendationRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the goal default with the mean and count of retained scores."""
    goal = _parse_goal(request.goal)
    with _LOCK:
        history = list(_ensure_profile(user_id)["goal_history"].get(goal.value, []))
    avg_achievement = sum(history) / len(history) if history else 0.0
    return {
        "user_id": user_id,
        "goal": goal.value,
        "recommended_protocol": _default_protocol(goal),
        "mean_achievement_so_far": round(avg_achievement, 2) if history else None,
        "session_count_for_goal": len(history),
        "description": _GOAL_DESCRIPTIONS[goal],
        "method": TUNING_METHOD,
        "basis": TUNING_BASIS,
    }


@router.get("/goals")
def list_goals() -> dict[str, Any]:
    """List the catalogue keys, display names and goal descriptions."""
    return {
        "goals": [
            {
                "value": goal.value,
                "name": goal.value.title(),
                "description": _GOAL_DESCRIPTIONS[goal],
            }
            for goal in OptimizationGoal
        ]
    }


@router.post("/predict/outcome")
def outcome_so_far(
    request: PredictionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Score the supplied biometrics and report the caller's own history for the goal.

    Nothing predicts a future session: the earlier answer added two points per past
    session, called the sum a predicted achievement, offered an "optimal duration" from a
    curve fitted to nothing, and carried a confidence that counted sessions. What is left
    is measured or recorded: the score of what the client sent and the caller's own past
    scores for this goal. Scoring supplied biometrics needs the biometric choice.
    """
    if request.current_biometrics is not None:
        require_biometric_choice(user_id)
    goal = _parse_goal(request.goal)
    bio = request.current_biometrics or BiometricInput.model_construct()
    achievement = _achievement_score(bio, goal)
    with _LOCK:
        history = list(_ensure_profile(user_id)["goal_history"].get(goal.value, []))
    return {
        "user_id": user_id,
        "goal": goal.value,
        "achievement_now": round(achievement, 2),
        "achievement_basis": ACHIEVEMENT_BASIS,
        "history": {
            "session_count": len(history),
            "mean_achievement": round(sum(history) / len(history), 2) if history else None,
            "best_achievement": round(max(history), 2) if history else None,
        },
        "predicted": None,
        "prediction_reason": (
            "No session outcome is predicted: nothing here is fitted to a person's sessions "
            "or validated against them."
        ),
    }


@router.get("/predict/timing/{path_user_id}/{goal}")
def suggested_hours(
    path_user_id: str,
    goal: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the catalogue's suggested hours for a goal, the same for everyone.

    These are product design values, not a reading of the caller's rhythm: nothing here
    records when a person actually practises or how it went at that hour. The earlier
    answer presented them as a personal prediction with a confidence.
    """
    del path_user_id
    parsed_goal = _parse_goal(goal)
    # Suggested hours by goal
    optimal_hours_map: dict[OptimizationGoal, list[int]] = {
        OptimizationGoal.FOCUS: [9, 10, 11, 14],
        OptimizationGoal.RELAXATION: [18, 19, 20, 21],
        OptimizationGoal.MEDITATION: [6, 7, 21, 22],
        OptimizationGoal.SLEEP: [21, 22, 23],
        OptimizationGoal.CREATIVITY: [10, 11, 15, 16],
        OptimizationGoal.ENERGY: [7, 8, 13],
        OptimizationGoal.COHERENCE: [8, 9, 17, 18],
        OptimizationGoal.CUSTOM: [9, 14, 20],
    }
    avoid_hours_map: dict[OptimizationGoal, list[int]] = {
        OptimizationGoal.FOCUS: [0, 1, 2, 3, 22, 23],
        OptimizationGoal.SLEEP: list(range(6, 18)),
        OptimizationGoal.ENERGY: [21, 22, 23, 0, 1],
        OptimizationGoal.COHERENCE: [2, 3, 4, 5],
    }
    return {
        "user_id": user_id,
        "goal": parsed_goal.value,
        "suggested_hours": optimal_hours_map[parsed_goal],
        "hours_to_avoid": avoid_hours_map.get(parsed_goal, []),
        "personalised": False,
        "method": "design_values",
        "basis": (
            "Hours chosen when the catalogue was written, identical for every account. "
            "Nothing records when this account practises or how a session went at an hour."
        ),
    }


@router.get("/profile/{path_user_id}")
def get_profile(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller’s completed count, recent scores and mean of retained ratings."""
    del path_user_id
    with _LOCK:
        profile = _ensure_profile(user_id)
        avg_rating = (
            sum(profile["ratings"]) / len(profile["ratings"]) if profile["ratings"] else None
        )
        return {
            "user_id": user_id,
            "session_count": profile["session_count"],
            "goal_history": {
                goal: list(scores) for goal, scores in profile["goal_history"].items()
            },
            "average_rating": round(avg_rating, 2) if avg_rating is not None else None,
            "last_session_at": profile["last_session_at"],
        }


@router.get("/profile/{path_user_id}/detailed")
def get_detailed_profile(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's own achievement scores per goal, and nothing else.

    The earlier answer reported EEG-band "responsiveness" (it was the mean achievement of
    four goals), hard-coded preferences and peak hours the account never set, an
    "adaptation rate" of sessions times 0.05 and a constant "plateau threshold". None of
    it was recorded or measured, so none of it is published.
    """
    del path_user_id
    with _LOCK:
        profile = _ensure_profile(user_id)
        session_count = profile["session_count"]
        history = {goal: list(scores) for goal, scores in profile["goal_history"].items()}
    all_scores = [score for scores in history.values() for score in scores]
    return {
        "user_id": user_id,
        "session_count": session_count,
        "mean_achievement_by_goal": {
            goal: round(sum(scores) / len(scores), 2) for goal, scores in history.items() if scores
        },
        "achievement_basis": ACHIEVEMENT_BASIS,
        "performance": {
            "session_count": len(all_scores),
            "mean_achievement": round(sum(all_scores) / len(all_scores), 2) if all_scores else None,
            "best_achievement": round(max(all_scores), 2) if all_scores else None,
            "worst_achievement": round(min(all_scores), 2) if all_scores else None,
        },
    }


@router.get("/protocol/default/{goal}")
def get_default_protocol(goal: str) -> dict[str, Any]:
    """Return the catalogue settings for a supported goal."""
    parsed = _parse_goal(goal)
    return {"goal": parsed.value, "protocol": _default_protocol(parsed)}


@router.post("/protocol/optimize")
def optimise_protocol_route(
    request: ProtocolOptimizeRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Blend a protocol towards the goal's default from biometrics; needs the choice."""
    require_biometric_choice(user_id)
    parsed = _parse_goal(request.goal)
    optimised = _optimise_protocol(parsed, request.current_protocol, request.current_biometrics)
    # Note: the "optimized_protocol" JSON key is intentionally American —
    # it mirrors the exact standalone contract at /protocol/optimize.
    return {
        "goal": parsed.value,
        "original_protocol": request.current_protocol,
        "optimized_protocol": optimised,
        "changes": _describe_changes(request.current_protocol, optimised),
    }


@router.get("/analytics/model-stats")
def tuning_statistics(_operator: str = Depends(require_operator)) -> dict[str, Any]:
    """Report how much tuning the whole platform has done; operators only.

    There is no model: the earlier answer published a "q_table_size", an "exploration
    rate" and a "learning rate" for a Q-learning agent that does not exist, and served
    fleet-wide account and session counts to any signed-in caller.
    """
    with _LOCK:
        total_sessions = sum(p["session_count"] for p in _profiles.values())
        total_users = len(_profiles)
        per_goal = {
            goal.value: sum(len(p["goal_history"].get(goal.value, [])) for p in _profiles.values())
            for goal in OptimizationGoal
        }
    return {
        "total_users": total_users,
        "total_sessions": total_sessions,
        "sessions_per_goal": per_goal,
        "method": TUNING_METHOD,
        "basis": TUNING_BASIS,
    }


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s tuning profile and any remaining tuning sessions.

    ``CMP-BIOMETRIC`` (``forget_tuning_biometrics``) removes sessions and
    biometric goal history first; this hook removes the remaining profile
    record (ratings and session counts) and any sessions still present.
    """
    removed = 0
    with _LOCK:
        owned = [sid for sid, item in _sessions.items() if item.get("user_id") == user_id]
        for sid in owned:
            del _sessions[sid]
            removed += 1
        if _profiles.pop(user_id, None) is not None:
            removed += 1
    return removed
