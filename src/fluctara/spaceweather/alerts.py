# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Space-weather alerts
"""Factual space-weather conditions and the Kp–RMSSD correlation of supplied readings.

An alert states a condition — a NOAA geomagnetic storm level, or solar wind faster than
600 km/s — and nothing about sessions: no effect of either on entrainment or physiology is
established. Earlier versions advised postponing sessions because of "electromagnetic
interference", reducing intensity, or called quiet conditions optimal for entrainment.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from fluctara.spaceweather.hrv_correlation import pearson_with_p
from fluctara.spaceweather.observation import KpIndex

HIGH_SPEED_SOLAR_WIND_KM_S = 600.0
"""Solar-wind speed above which an alert is raised."""

_STORM_SEVERITY = {"G1": "watch", "G2": "warning", "G3": "warning", "G4": "alert", "G5": "alert"}
# Severity grows with the storm level. This is the module's own convention; NOAA's watch,
# warning and alert are product types, not levels.


class AlertSeverity(StrEnum):
    """How strong the reported condition is."""

    INFO = "info"
    WATCH = "watch"
    WARNING = "warning"
    ALERT = "alert"


@dataclass(frozen=True)
class SpaceWeatherAlert:
    """One reported condition."""

    severity: AlertSeverity
    event_type: str
    message: str
    kp_index: float
    timestamp: str


@dataclass(frozen=True)
class HRVCorrelation:
    """Pearson's r between supplied Kp and RMSSD values, with its two-sided p-value."""

    kp_index: float
    hrv_rmssd: float
    correlation_coefficient: float | None
    p_value: float | None
    sample_count: int
    timestamp: str


def evaluate_alerts(kp_index: float, solar_wind_speed: float = 400.0) -> list[SpaceWeatherAlert]:
    """Report the storm level of ``kp_index`` and high-speed solar wind, or quiet conditions."""
    now = datetime.now(UTC).isoformat()
    alerts: list[SpaceWeatherAlert] = []
    level = KpIndex(kp_index, 0.0).storm_level
    if level is not None:
        alerts.append(
            SpaceWeatherAlert(
                AlertSeverity(_STORM_SEVERITY[level]),
                "geomagnetic_storm",
                f"NOAA geomagnetic storm level {level} (Kp {kp_index:g})",
                kp_index,
                now,
            )
        )
    if solar_wind_speed > HIGH_SPEED_SOLAR_WIND_KM_S:
        alerts.append(
            SpaceWeatherAlert(
                AlertSeverity.WATCH,
                "high_speed_solar_wind",
                f"Solar wind at {solar_wind_speed:.0f} km/s",
                kp_index,
                now,
            )
        )
    if not alerts:
        alerts.append(
            SpaceWeatherAlert(
                AlertSeverity.INFO,
                "no_storm",
                f"No geomagnetic storm (Kp {kp_index:g})",
                kp_index,
                now,
            )
        )
    return alerts


def correlate_hrv_kp(hrv_readings: list[tuple[float, float]]) -> HRVCorrelation | None:
    """Correlate supplied ``(kp, rmssd)`` pairs, or return ``None`` below three pairs."""
    if len(hrv_readings) < 3:
        return None
    kps = [kp for kp, _ in hrv_readings]
    rmssds = [rmssd for _, rmssd in hrv_readings]
    r, p = pearson_with_p(kps, rmssds)
    return HRVCorrelation(
        kp_index=round(sum(kps) / len(kps), 2),
        hrv_rmssd=round(sum(rmssds) / len(rmssds), 2),
        correlation_coefficient=None if r is None else round(r, 3),
        p_value=None if p is None else round(p, 6),
        sample_count=len(hrv_readings),
        timestamp=datetime.now(UTC).isoformat(),
    )
