# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness AI Compat: In-Memory State & Computation Helpers
"""In-memory state stores and closed-form computation helpers.

All predictions and risk scores are deterministic closed-form
heuristics — not real ML or clinical models.
"""

from __future__ import annotations

from datetime import UTC, datetime
from threading import RLock
from typing import Any

from fastapi import HTTPException

from .catalogues import (
    _INTERVENTION_LIBRARY,
    _PREDICTION_WEIGHTS,
    _RISK_WEIGHTS,
)

_LOCK = RLock()
_user_data: dict[str, list[dict[str, Any]]] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _predict(prediction_type: str, features: dict[str, float]) -> dict[str, Any]:
    weights = _PREDICTION_WEIGHTS.get(prediction_type)
    if weights is None:
        return {"prediction_type": prediction_type, "value": 5.0, "confidence": 0.3}
    score = 5.0  # neutral baseline
    for feature_name, weight in weights.items():
        score += weight * features.get(feature_name, 5.0)
    clamped = max(0.0, min(10.0, score / 2.0))  # normalise
    return {
        "prediction_type": prediction_type,
        "value": round(clamped, 2),
        "confidence": round(min(1.0, 0.5 + len(features) * 0.05), 3),
    }


def _assess_risk(risk_type: str, indicators: dict[str, float]) -> dict[str, Any]:
    weights = _RISK_WEIGHTS.get(risk_type)
    if weights is None:
        raise HTTPException(400, f"Unknown risk type: {risk_type}")
    score = 0.0
    for name, weight in weights.items():
        score += weight * indicators.get(name, 5.0)
    normalised = max(0.0, min(100.0, score * 10.0))
    if normalised < 25:
        level = "low"
    elif normalised < 50:
        level = "moderate"
    elif normalised < 75:
        level = "high"
    else:
        level = "critical"
    return {
        "risk_type": risk_type,
        "score": round(normalised, 1),
        "risk_level": level,
        "contributing_factors": [
            {"indicator": k, "value": v, "weight": weights[k]}
            for k, v in sorted(
                ((name, value) for name, value in indicators.items() if name in weights),
                key=lambda item: -abs(weights[item[0]]),
            )
        ][:3],
        "assessed_at": _now_iso(),
    }


def _collect_recommendations(
    current_state: dict[str, float], goals: list[str], available_time: int
) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    for category, items in _INTERVENTION_LIBRARY.items():
        for item in items:
            if item["duration_min"] > available_time:
                continue
            if not set(item["goals"]).intersection(goals):
                continue
            score = 0.5
            if current_state.get("stress", 5.0) > 6 and "reduce_stress" in item["goals"]:
                score += 0.25
            if current_state.get("mood", 5.0) < 4 and "improve_mood" in item["goals"]:
                score += 0.25
            matches.append(
                {
                    "category": category,
                    "name": item["name"],
                    "duration_min": item["duration_min"],
                    "goals": item["goals"],
                    "score": round(score, 3),
                }
            )
    matches.sort(key=lambda r: -float(r["score"]))
    return matches
