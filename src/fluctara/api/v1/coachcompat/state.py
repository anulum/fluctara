# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Coach Compat: In-Memory State & Computation Helpers
"""Coach state and recommendation scoring.

In-memory state stores, recommendation scoring, insight generation, and closed-form
statistics helpers.

Every store is keyed by the signed-in account. The v2 and v3 session records have
different shapes (v3 carries the EVS score the fingerprint is computed from), so they
are kept apart.
"""

from __future__ import annotations

from datetime import UTC, datetime
from threading import RLock
from typing import Any

from .catalogues import _GOALS, _PROTOCOLS

# ── In-memory stores ────────────────────────────────────────────────

_LOCK = RLock()
_profiles: dict[str, dict[str, Any]] = {}
_sessions_by_user: dict[str, list[dict[str, Any]]] = {}
_ratings_by_user: dict[str, list[dict[str, Any]]] = {}
_v3_sessions_by_user: dict[str, list[dict[str, Any]]] = {}
_MIN_SESSIONS_FOR_FINGERPRINT = 5

#: Most records kept per account in each store; the oldest are dropped first.
MAX_RECORDS_PER_ACCOUNT = 10_000


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _append_bounded(
    store: dict[str, list[dict[str, Any]]], user_id: str, entry: dict[str, Any]
) -> int:
    """Append ``entry`` to the account's records, keep the most recent, return the count.

    The caller holds ``_LOCK``.
    """
    records = store.setdefault(user_id, [])
    records.append(entry)
    del records[:-MAX_RECORDS_PER_ACCOUNT]
    return len(records)


def _get_profile(user_id: str) -> dict[str, Any]:
    with _LOCK:
        if user_id not in _profiles:
            _profiles[user_id] = {
                "user_id": user_id,
                "preferred_goals": [],
                "preferred_duration": 25,
                "circadian_preferences": {},
                "sensitivity_profile": {},
            }
        return _profiles[user_id]


# ── Recommendation scoring ──────────────────────────────────────────


def _score_for_goal(
    goal: str,
    requested: str | None,
    biometrics: dict[str, Any] | None,
) -> float:
    """Return a deterministic 0.0–1.0 recommendation score."""
    score = 0.5
    if requested and goal == requested:
        score += 0.3
    if biometrics:
        stress = biometrics.get("stress_level")
        energy = biometrics.get("body_battery")
        if (
            isinstance(stress, int | float)
            and stress >= 70
            and goal in ("relaxation", "stress_relief", "sleep")
        ):
            score += 0.15
        if isinstance(energy, int | float) and energy <= 30 and goal in ("sleep", "relaxation"):
            score += 0.1
        if (
            isinstance(energy, int | float)
            and energy >= 70
            and goal in ("focus", "energy", "cognitive_enhancement")
        ):
            score += 0.1
    return max(0.0, min(1.0, score))


def _recommend_sessions(
    user_id: str,
    biometrics: dict[str, Any] | None,
    requested_goal: str | None,
    num_recommendations: int,
) -> dict[str, Any]:
    scored = []
    for goal, meta in _GOALS.items():
        confidence = _score_for_goal(goal, requested_goal, biometrics)
        scored.append(
            {
                "goal": goal,
                "band": meta["band"],
                "frequency_range_hz": meta["frequency_range_hz"],
                "confidence": round(confidence, 3),
                "protocol": next(
                    (p["protocol_id"] for p in _PROTOCOLS if p["goal"] == goal),
                    "alpha_relax",
                ),
            }
        )
    scored.sort(key=lambda r: (-r["confidence"], r["goal"]))
    return {
        "user_id": user_id,
        "recommendations": scored[:num_recommendations],
        "generated_at": _now_iso(),
    }


# ── Statistics helpers ──────────────────────────────────────────────


def _insights_from_stats(stats: dict[str, Any]) -> list[str]:
    insights: list[str] = []
    total = stats.get("total_sessions", 0)
    if total == 0:
        insights.append("No sessions recorded yet — start with a short relaxation session.")
    elif total < 5:
        insights.append("Early days — consistency will sharpen recommendations.")
    else:
        insights.append(f"{total} sessions recorded — your profile is well established.")
    per_week = stats.get("sessions_per_week", 0)
    if per_week >= 5:
        insights.append("Excellent cadence — keep the momentum going.")
    elif per_week >= 2:
        insights.append("Solid cadence — aim for one more session per week.")
    elif per_week > 0:
        insights.append("Building — try to add a second weekly session.")
    return insights


def _most_used_goal(goal_distribution: dict[str, int]) -> str | None:
    if not goal_distribution:
        return None
    return max(goal_distribution.items(), key=lambda kv: (kv[1], kv[0]))[0]


def _most_effective_goal(effectiveness: dict[str, float]) -> str | None:
    if not effectiveness:
        return None
    return max(effectiveness.items(), key=lambda kv: (kv[1], kv[0]))[0]


def _calculate_milestones(total: int) -> list[dict[str, Any]]:
    return [
        {"milestone": "first_session", "reached": total >= 1, "threshold": 1},
        {"milestone": "warming_up", "reached": total >= 5, "threshold": 5},
        {"milestone": "consistent", "reached": total >= 10, "threshold": 10},
        {"milestone": "dedicated", "reached": total >= 25, "threshold": 25},
        {"milestone": "master", "reached": total >= 100, "threshold": 100},
    ]


def _goal_distribution(sessions: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for s in sessions:
        counts[s["goal"]] = counts.get(s["goal"], 0) + 1
    return counts


def _avg_effectiveness(ratings: list[dict[str, Any]]) -> dict[str, float]:
    grouped: dict[str, list[float]] = {}
    for r in ratings:
        grouped.setdefault(r["goal_or_protocol"], []).append(r["composite_score"])
    return {k: sum(v) / len(v) for k, v in grouped.items() if v}


def _days_since_last(sessions: list[dict[str, Any]]) -> float | None:
    if not sessions:
        return None
    try:
        delta = datetime.now(UTC) - datetime.fromisoformat(sessions[-1]["recorded_at"])
    except KeyError, ValueError:
        return None
    return delta.total_seconds() / 86400.0


def _sessions_per_week(sessions: list[dict[str, Any]]) -> float:
    if len(sessions) < 2:
        return 0.0
    try:
        first = datetime.fromisoformat(sessions[0]["recorded_at"])
        age_days = max((datetime.now(UTC) - first).total_seconds() / 86400.0, 7.0)
        return len(sessions) / (age_days / 7.0)
    except KeyError, ValueError:
        return 0.0


def _compute_stats(user_id: str) -> dict[str, Any]:
    with _LOCK:
        sessions = list(_sessions_by_user.get(user_id, ()))
        ratings = list(_ratings_by_user.get(user_id, ()))
    avg_effect = _avg_effectiveness(ratings)
    days_last = _days_since_last(sessions)
    return {
        "user_id": user_id,
        "total_sessions": len(sessions),
        "goal_distribution": _goal_distribution(sessions),
        "avg_effectiveness": {k: round(v, 3) for k, v in avg_effect.items()},
        "sessions_per_week": round(_sessions_per_week(sessions), 2),
        "days_since_last_session": (round(days_last, 2) if days_last is not None else None),
    }


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s coach profile, sessions, ratings, and v3 sessions."""
    removed = 0
    with _LOCK:
        if _profiles.pop(user_id, None) is not None:
            removed += 1
        for store in (_sessions_by_user, _ratings_by_user, _v3_sessions_by_user):
            entries = store.pop(user_id, None)
            if entries is not None:
                removed += len(entries) or 1
    return removed


def forget_scores(user_id: str) -> int:
    """Strip EVS fields without losing the caller's session settings."""
    removed = 0
    with _LOCK:
        for entry in _v3_sessions_by_user.get(user_id, ()):
            removed += int("evs_score" in entry or "evs_grade" in entry)
            entry.pop("evs_score", None)
            entry.pop("evs_grade", None)
    return removed
