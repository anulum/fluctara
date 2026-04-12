# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Coach Compat: v3 Routes (add_tier3_endpoints.py contract)
"""Coach v3 route handlers: record, recommend, fingerprint, insights,
plan, state — Thompson-sampling-like recommendation and brain
fingerprint with closed-form maths."""

from __future__ import annotations

import math
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from .catalogues import _GOALS, _band_for_hz
from .models import V3RecordSessionRequest
from .state import (
    _LOCK,
    _MIN_SESSIONS_FOR_FINGERPRINT,
    _now_iso,
    _recommend_sessions,
    _sessions_by_user,
)

router_v3 = APIRouter(prefix="/api/v3/coach", tags=["coach-v3"])


@router_v3.post("/record")
def coach_v3_record(req: V3RecordSessionRequest) -> dict[str, Any]:
    band = _band_for_hz(req.frequency_hz)
    user_id = "_v3_default"
    entry = {
        "user_id": user_id,
        "frequency_hz": req.frequency_hz,
        "frequency_band": band,
        "duration_min": req.duration_min,
        "attractor": req.attractor,
        "evs_score": req.evs_score,
        "evs_grade": req.evs_grade,
        "goal": req.goal,
        "closed_loop_adaptations": req.closed_loop_adaptations,
        "recorded_at": _now_iso(),
    }
    with _LOCK:
        _sessions_by_user.setdefault(user_id, []).append(entry)
        total = len(_sessions_by_user[user_id])
        has_fingerprint = total >= _MIN_SESSIONS_FOR_FINGERPRINT
    return {
        "status": "recorded",
        "total_sessions": total,
        "has_fingerprint": has_fingerprint,
    }


@router_v3.get("/recommend")
def coach_v3_recommend(goal: str = Query("general")) -> dict[str, Any]:
    if goal == "general":
        normalised_goal: str | None = None
    elif goal not in _GOALS:
        alias_map = {
            "relax": "relaxation",
            "anxiety": "stress_relief",
            "pain": "relaxation",
            "meditate": "meditation",
            "create": "creativity",
        }
        normalised_goal = alias_map.get(goal)
        if normalised_goal is None:
            raise HTTPException(400, f"Unknown goal: {goal}")
    else:
        normalised_goal = goal
    rec = _recommend_sessions("_v3_default", None, normalised_goal, 1)
    top = rec["recommendations"][0] if rec["recommendations"] else {}
    return {
        "goal": goal,
        "protocol": top.get("protocol", "alpha_relax"),
        "frequency_hz": top.get("frequency_range_hz", [10.0, 10.0])[0],
        "band": top.get("band", "alpha"),
        "confidence": top.get("confidence", 0.5),
        "generated_at": _now_iso(),
    }


@router_v3.get("/fingerprint")
def coach_v3_fingerprint() -> dict[str, Any]:
    with _LOCK:
        sessions = list(_sessions_by_user.get("_v3_default", ()))
    if len(sessions) < _MIN_SESSIONS_FOR_FINGERPRINT:
        return {
            "status": "insufficient_data",
            "sessions_needed": _MIN_SESSIONS_FOR_FINGERPRINT,
            "sessions_completed": len(sessions),
            "message": (
                f"Complete {_MIN_SESSIONS_FOR_FINGERPRINT} sessions with EVS verification "
                "to unlock your Brain Fingerprint."
            ),
        }
    band_scores: dict[str, list[float]] = {}
    for s in sessions:
        band_scores.setdefault(s.get("frequency_band", "alpha"), []).append(
            float(s.get("evs_score", 0.0))
        )
    band_means = {b: sum(v) / len(v) for b, v in band_scores.items()}
    best_band = max(band_means.items(), key=lambda kv: (kv[1], kv[0]))[0]
    responsiveness = round(band_means[best_band] / 100.0, 3)
    mean_evs = sum(float(s.get("evs_score", 0.0)) for s in sessions) / len(sessions)
    return {
        "status": "ready",
        "best_band": best_band,
        "band_scores": {k: round(v, 2) for k, v in band_means.items()},
        "responsiveness": responsiveness,
        "mean_evs": round(mean_evs, 2),
        "sessions_analysed": len(sessions),
    }


@router_v3.get("/insights")
def coach_v3_insights() -> dict[str, Any]:
    with _LOCK:
        sessions = list(_sessions_by_user.get("_v3_default", ()))
    if not sessions:
        insights = ["No sessions recorded yet."]
    else:
        recent = sessions[-min(5, len(sessions)) :]
        avg_recent = sum(float(s.get("evs_score", 0.0)) for s in recent) / len(recent)
        insights = [
            f"Recent average EVS: {avg_recent:.1f}",
            f"Most recent band: {recent[-1].get('frequency_band', 'alpha')}",
        ]
        if avg_recent >= 80:
            insights.append("Strong entrainment trend — maintain your current cadence.")
        elif avg_recent < 50:
            insights.append("EVS trending low — try a longer session or quieter environment.")
    return {
        "insights": insights,
        "state": {
            "total_sessions": len(sessions),
            "has_fingerprint": len(sessions) >= _MIN_SESSIONS_FOR_FINGERPRINT,
        },
    }


@router_v3.get("/plan")
def coach_v3_plan(goal: str = Query("general")) -> dict[str, Any]:
    primary = goal if goal in _GOALS else "relaxation"
    recovery = "relaxation" if primary != "relaxation" else "meditation"
    plan: list[dict[str, Any]] = []
    for day in range(1, 8):
        is_primary_day = day % 2 == 1
        day_goal = primary if is_primary_day else recovery
        meta = _GOALS[day_goal]
        lo, hi = meta["frequency_range_hz"]
        centre = round((lo + hi) / 2.0, 2)
        plan.append(
            {
                "day": day,
                "goal": day_goal,
                "band": meta["band"],
                "frequency_hz": centre,
                "duration_min": 25 if is_primary_day else 15,
                "rationale": (
                    "Primary training day" if is_primary_day else "Recovery / integration day"
                ),
            }
        )
    return {"plan": plan, "goal": goal}


@router_v3.get("/state")
def coach_v3_state() -> dict[str, Any]:
    with _LOCK:
        sessions = list(_sessions_by_user.get("_v3_default", ()))
    total = len(sessions)
    last = sessions[-1] if sessions else None
    mean_evs = sum(float(s.get("evs_score", 0.0)) for s in sessions) / total if total else 0.0
    responsiveness = round(1.0 / (1.0 + math.exp(-(mean_evs - 50.0) / 20.0)), 3)
    return {
        "total_sessions": total,
        "has_fingerprint": total >= _MIN_SESSIONS_FOR_FINGERPRINT,
        "last_session": last,
        "mean_evs": round(mean_evs, 2),
        "responsiveness": responsiveness,
    }
