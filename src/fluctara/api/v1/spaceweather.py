# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Spaceweather
"""Space-weather routes: measured Kp and solar wind, or an explicit absence.

``/api/v1/spaceweather`` and the standalone-compatible ``/api/v2/space-weather`` read one
:class:`~fluctara.spaceweather.provider.SpaceWeatherProvider`. Values exist only when the
live NOAA SWPC feed returned a fresh measurement. The Schumann resonance and cosmic-ray
flux are not measured, and no effect of space weather on sessions or physiology is
established, so correlations with an account's data, recommendations and Schumann readings
answer 501. Earlier versions served random values as current conditions, derived the
Schumann resonance and cosmic-ray flux from formulas, and computed per-user correlations
from Kp alone.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, NoReturn

from fastapi import APIRouter, HTTPException, Query

from fluctara.spaceweather.observation import SpaceWeatherObservation
from fluctara.spaceweather.provider import SpaceWeatherProvider

router = APIRouter(prefix="/api/v1/spaceweather", tags=["spaceweather"])
compat_router = APIRouter(prefix="/api/v2/space-weather", tags=["space-weather"])

_provider: SpaceWeatherProvider | None = None

NO_ACCOUNT_CORRELATION = (
    "No correlation between space weather and an account's data is computed. POST "
    "/api/v1/spaceweather/alerts/hrv-correlation correlates Kp and RMSSD values you supply."
)
NO_RECOMMENDATION = (
    "No effect of space weather on sessions is established, so no recommendation is made."
)
NO_SCHUMANN = "No Schumann resonance measurement feed is connected."
NO_HISTORY = (
    "The server keeps no space-weather history; NOAA SWPC publishes the archive of its products."
)


def _observation() -> SpaceWeatherObservation:
    """Return the shared provider's current observation."""
    global _provider
    if _provider is None:
        _provider = SpaceWeatherProvider()
    return _provider.get_observation()


def _not_implemented(detail: str) -> NoReturn:
    """Answer 501 with ``detail``."""
    raise HTTPException(status_code=501, detail=detail)


@router.get("/current")
def get_current() -> dict[str, Any]:
    """Return the latest measured Kp and solar wind, or why there is none."""
    return _observation().to_dict()


@router.get("/history")
def get_history(days: int = Query(default=7, ge=1, le=90)) -> dict[str, Any]:
    """Return no entries: the server records no space-weather history."""
    return {"days": days, "count": 0, "history": [], "note": NO_HISTORY}


@router.get("/correlations")
def get_correlations() -> None:
    """Answer 501: no correlation with account data is computed."""
    _not_implemented(NO_ACCOUNT_CORRELATION)


@router.get("/correlations/{user_id}")
def get_correlations_for_user(user_id: str) -> None:
    """Answer 501: no correlation with account data is computed."""
    _not_implemented(NO_ACCOUNT_CORRELATION)


@router.get("/recommendations")
def recommendations_generic() -> None:
    """Answer 501: no space-weather recommendation is made."""
    _not_implemented(NO_RECOMMENDATION)


@router.get("/recommendations/{user_id}")
def get_recommendations_for_user(user_id: str) -> None:
    """Answer 501: no space-weather recommendation is made."""
    _not_implemented(NO_RECOMMENDATION)


@router.post("/alerts/evaluate")
def evaluate_alerts() -> dict[str, Any]:
    """Report measured storm level and high-speed solar wind; none without a measurement."""
    from fluctara.spaceweather.alerts import HIGH_SPEED_SOLAR_WIND_KM_S
    from fluctara.spaceweather.alerts import evaluate_alerts as conditions

    observation = _observation()
    kp, wind = observation.kp, observation.solar_wind
    alerts: list[dict[str, Any]] = []
    if kp is not None and wind is not None:
        alerts = [
            {
                "level": alert.severity.value,
                "type": alert.event_type,
                "message": alert.message,
            }
            for alert in conditions(kp.value, wind.speed_km_s)
            if alert.event_type != "no_storm"
        ]
    return {
        "alert_count": len(alerts),
        "alerts": alerts,
        "kp": None if kp is None else kp.value,
        "geomagnetic_activity": observation.geomagnetic_activity,
        "data_source": observation.data_source,
        "unavailable_reason": observation.unavailable_reason,
        "high_speed_solar_wind_km_s": HIGH_SPEED_SOLAR_WIND_KM_S,
    }


@router.get("/alerts/hrv-correlation")
def hrv_correlation() -> None:
    """Answer 501: no HRV estimate is derived from space weather."""
    _not_implemented(NO_ACCOUNT_CORRELATION)


def _iso(timestamp: float) -> str:
    """Format a UTC epoch as ISO 8601."""
    return datetime.fromtimestamp(timestamp, tz=UTC).isoformat()


@compat_router.get("/current")
def compat_get_current() -> dict[str, Any]:
    """Return the measured conditions in the standalone field names."""
    observation = _observation()
    kp, wind = observation.kp, observation.solar_wind
    return {
        "timestamp": None if kp is None else _iso(kp.timestamp),
        "source": observation.data_source,
        "kp_index": None
        if kp is None
        else {
            "value": kp.value,
            "string": f"Kp {kp.value:.2f}",
            "storm_level": kp.storm_level,
            "timestamp": _iso(kp.timestamp),
        },
        "solar_wind": None
        if wind is None
        else {
            "speed_km_s": wind.speed_km_s,
            "density_cm3": wind.density_cm3,
            "spacecraft": wind.spacecraft,
            "timestamp": _iso(wind.timestamp),
        },
        "geomagnetic_activity": observation.geomagnetic_activity,
        "unavailable_reason": observation.unavailable_reason,
        "not_measured": observation.to_dict()["not_measured"],
    }


@compat_router.get("/kp")
def compat_get_kp_index() -> dict[str, Any]:
    """Return the measured Kp in the standalone field names, or nulls without one."""
    observation = _observation()
    kp = observation.kp
    return {
        "kp_value": None if kp is None else kp.value,
        "kp_string": None if kp is None else f"Kp {kp.value:.2f}",
        "storm_level": None if kp is None else kp.storm_level,
        "timestamp": None if kp is None else _iso(kp.timestamp),
        "source": observation.data_source,
        "unavailable_reason": observation.unavailable_reason,
    }


@compat_router.get("/schumann")
def compat_get_schumann_resonance() -> None:
    """Answer 501: the Schumann resonance is not measured."""
    _not_implemented(NO_SCHUMANN)


@compat_router.get("/recommendations")
def compat_get_recommendations() -> None:
    """Answer 501: no space-weather recommendation is made."""
    _not_implemented(NO_RECOMMENDATION)
