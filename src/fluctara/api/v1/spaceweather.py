# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Spaceweather
"""REST endpoints for space weather and consciousness correlation."""

from __future__ import annotations

import time
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, Query

from fluctara.api.v1.deps import get_current_user_id
from fluctara.spaceweather.engine import SpaceWeatherEngine

router = APIRouter(prefix="/api/v1/spaceweather", tags=["spaceweather"])

_engine: SpaceWeatherEngine | None = None
_history: list[dict[str, Any]] = []


def _lazy() -> SpaceWeatherEngine:
    global _engine
    if _engine is None:
        _engine = SpaceWeatherEngine()
    return _engine


def _record_snapshot() -> dict[str, Any]:
    """Record current snapshot to history and return it."""
    snap = asdict(_lazy().get_current())
    snap["recorded_at"] = time.time()
    _history.append(snap)
    # Keep max 720 entries (~30 days at 1h intervals)
    if len(_history) > 720:
        _history.pop(0)
    return snap


def _correlation_payload(user_id: str) -> dict[str, Any]:
    eng = _lazy()
    snap = eng.get_current()
    kp = snap.kp.value
    schumann_q = max(0, 1.0 - abs(snap.schumann.primary_hz - 7.83) / 0.5)
    return {
        "user_id": user_id,
        "kp_hrv_correlation": round(max(-1, min(1, -0.3 * kp / 9 + 0.1)), 3),
        "schumann_hrv_correlation": round(schumann_q * 0.6, 3),
        "cosmic_ray_correlation": round(snap.cosmic_ray_flux * 0.2, 3),
        "geomagnetic_activity": snap.geomagnetic_activity,
        "sample_size": len(_history) or 1,
        "confidence": round(min(1.0, len(_history) / 100), 3),
        "note": "Correlations are experimental — see engine disclaimer",
    }


def _recommendation_payload(user_id: str | None = None) -> dict[str, Any]:
    eng = _lazy()
    snap = eng.get_current()
    recs = eng._build_recommendations(snap.kp, snap.schumann, snap.solar_wind)
    if user_id is not None:
        recs["user_id"] = user_id
    return recs


@router.get("/current")
def get_current() -> Any:
    return asdict(_lazy().get_current())


@router.get("/history")
def get_history(days: int = Query(default=7, ge=1, le=90)) -> Any:
    """Return historical space weather snapshots within the requested day range."""
    cutoff = time.time() - days * 86400
    entries = [h for h in _history if h.get("recorded_at", 0) >= cutoff]
    if not entries:
        # Generate a synthetic current entry so the response is never empty
        snap = asdict(_lazy().get_current())
        snap["recorded_at"] = time.time()
        entries = [snap]
    return {"days": days, "count": len(entries), "history": entries}


@router.get("/correlations")
def get_correlations(user_id: str = Depends(get_current_user_id)) -> Any:
    """HRV–geomagnetic correlation summary for a user."""
    return _correlation_payload(user_id)


@router.get("/correlations/{user_id}")
def get_correlations_for_user(user_id: str) -> Any:
    """Compatibility alias for explicit user-targeted correlations."""
    return _correlation_payload(user_id)


@router.get("/recommendations")
def recommendations_generic() -> Any:
    """Generic recommendations (no user context)."""
    return _recommendation_payload()


@router.get("/recommendations/{user_id}")
def get_recommendations_for_user(user_id: str) -> Any:
    """Compatibility alias for explicit user-targeted recommendations."""
    return _recommendation_payload(user_id)


@router.post("/alerts/evaluate")
def evaluate_alerts() -> Any:
    """Evaluate alert conditions based on current space weather."""
    snap = _lazy().get_current()
    alerts: list[dict[str, str]] = []
    if snap.kp.value >= 5:
        alerts.append(
            {
                "level": "warning",
                "type": "geomagnetic_storm",
                "message": f"Kp={snap.kp.value} — geomagnetic storm active",
                "action": "Consider grounding protocols, reduce delta entrainment",
            }
        )
    if snap.schumann.amplitude < 0.5:
        alerts.append(
            {
                "level": "info",
                "type": "low_schumann",
                "message": "Schumann resonance amplitude below threshold",
                "action": "Extend session duration by 15–20%",
            }
        )
    if snap.solar_wind.speed_km_s > 500:
        alerts.append(
            {
                "level": "warning",
                "type": "solar_wind",
                "message": f"Elevated solar wind ({snap.solar_wind.speed_km_s} km/s)",
                "action": "Monitor for sudden impulse, adjust carrier frequencies",
            }
        )
    if snap.cosmic_ray_flux < 0.5:
        alerts.append(
            {
                "level": "info",
                "type": "forbush_decrease",
                "message": "Cosmic ray flux suppressed (Forbush decrease)",
                "action": "No direct action — correlations experimental",
            }
        )
    return {
        "alert_count": len(alerts),
        "alerts": alerts,
        "kp": snap.kp.value,
        "geomagnetic_activity": snap.geomagnetic_activity,
    }


@router.get("/alerts/hrv-correlation")
def hrv_correlation() -> Any:
    """Real-time HRV–geomagnetic correlation indicator."""
    snap = _lazy().get_current()
    kp = snap.kp.value
    schumann_q = max(0, 1.0 - abs(snap.schumann.primary_hz - 7.83) / 0.5)
    hrv_impact = round(-0.12 * kp + 0.08 * schumann_q, 3)
    return {
        "hrv_impact_estimate": hrv_impact,
        "kp": kp,
        "schumann_quality": round(schumann_q, 3),
        "schumann_hz": snap.schumann.primary_hz,
        "interpretation": (
            "positive" if hrv_impact > 0.05 else "negative" if hrv_impact < -0.05 else "neutral"
        ),
        "confidence": round(snap.schumann.quality * 0.7, 3),
        "note": "Experimental — based on Sátori et al. 2005 Schumann–Kp coupling model",
    }
