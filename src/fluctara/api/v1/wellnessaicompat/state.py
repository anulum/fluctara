# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness AI Compat: In-Memory State & Computation Helpers
"""In-memory state stores and closed-form computation helpers.

Predictions and burnout/relapse risk scores are fixed-weight rules over the values a client
supplies (:mod:`fluctara.wellness.fixed_weight_rules`); every result carries ``method`` and
``basis``. Crisis risk is refused with crisis contacts.
"""

from __future__ import annotations

from datetime import UTC, datetime
from threading import RLock
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException

from fluctara.wellness.fixed_weight_rules import (
    BASIS,
    CRISIS_RISK_TYPE,
    METHOD,
    UnknownScoreTypeError,
    crisis_risk_refusal,
)

from .catalogues import (
    _INTERVENTION_LIBRARY,
    _PREDICTION_WEIGHTS,
    _RISK_WEIGHTS,
)

if TYPE_CHECKING:
    from fluctara_engine import py_predict_linear as _rust_predict_linear
else:
    try:
        from fluctara_engine import py_predict_linear as _rust_predict_linear
    except ImportError:
        _rust_predict_linear = None

_HAS_RUST = _rust_predict_linear is not None

_LOCK = RLock()
_user_data: dict[str, list[dict[str, Any]]] = {}


def _now_iso() -> str:
    """Return the current UTC time in ISO-8601."""
    return datetime.now(UTC).isoformat()


def _predict(prediction_type: str, features: dict[str, float]) -> dict[str, Any]:
    """Score one fixed-weight prediction rule, with optional Rust acceleration.

    Uses ``py_predict_linear`` from the Rust engine when available; falls back to the
    pure-Python weighted sum.

    Parameters
    ----------
    prediction_type : str
        Target to estimate from the supplied features.
    features : dict[str, float]
        Named measurements used as predictors.

    Returns
    -------
    dict[str, Any]
        Predicted outcome and associated model information.

    Raises
    ------
    UnknownScoreTypeError
        If ``prediction_type`` has no weights (a ``KeyError`` with a plain sentence).
    """
    weights_map = _PREDICTION_WEIGHTS.get(prediction_type)
    if weights_map is None:
        raise UnknownScoreTypeError(f"Unknown prediction type: {prediction_type}")
    if _HAS_RUST:
        w_vec = list(weights_map.values())
        f_vec = [features.get(k, 5.0) for k in weights_map]
        # py_predict_linear(features, weights, intercept) clamps its result to
        # [0, 100]. The 5.0 baseline is its intercept: a negative weighted sum then
        # stays negative inside the baseline, exactly as the Python sum below does,
        # instead of being clamped to 0 before the baseline is added.
        score = float(_rust_predict_linear(f_vec, w_vec, 5.0))
    else:
        score = 5.0  # neutral baseline
        for feature_name, weight in weights_map.items():
            score += weight * features.get(feature_name, 5.0)
    clamped = max(0.0, min(10.0, score / 2.0))  # normalise
    return {
        "prediction_type": prediction_type,
        "value": round(clamped, 2),
        "method": METHOD,
        "basis": BASIS,
    }


def _assess_risk(risk_type: str, indicators: dict[str, float]) -> dict[str, Any]:
    """Score one fixed-weight risk rule, with optional Rust acceleration.

    Parameters
    ----------
    risk_type : str
        Risk category to evaluate.
    indicators : dict[str, float]
        Named measurements used to estimate risk.

    Returns
    -------
    dict[str, Any]
        Risk estimate for the selected indicators.

    Raises
    ------
    HTTPException
        400 with crisis contacts for crisis risk, which is never scored; 400 for an unknown type.
    """
    if risk_type == CRISIS_RISK_TYPE:
        raise HTTPException(400, crisis_risk_refusal())
    weights_map = _RISK_WEIGHTS.get(risk_type)
    if weights_map is None:
        raise HTTPException(400, f"Unknown risk type: {risk_type}")
    if _HAS_RUST:
        w_vec = list(weights_map.values())
        f_vec = [indicators.get(k, 5.0) for k in weights_map]
        raw = float(_rust_predict_linear(f_vec, w_vec, 0.0))
    else:
        raw = 0.0
        for name, weight in weights_map.items():
            raw += weight * indicators.get(name, 5.0)
    normalised = max(0.0, min(100.0, raw * 10.0))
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
            {"indicator": k, "value": v, "weight": weights_map[k]}
            for k, v in sorted(
                ((name, value) for name, value in indicators.items() if name in weights_map),
                key=lambda item: -abs(weights_map[item[0]]),
            )
        ][:3],
        "method": METHOD,
        "basis": BASIS,
        "assessed_at": _now_iso(),
    }


def _collect_recommendations(
    current_state: dict[str, float], goals: list[str], available_time: int
) -> list[dict[str, Any]]:
    """Return interventions for the goals that fit the time, ranked by a fixed rule."""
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


def erase_user_data(user_id: str) -> int:
    """Erase all process-memory wellness records stored for ``user_id``."""
    with _LOCK:
        entries = _user_data.pop(user_id, None)
    return (len(entries) or 1) if entries is not None else 0
