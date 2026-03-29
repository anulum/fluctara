# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Alerts
"""Space weather alerts and HRV correlation analysis."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum


class AlertSeverity(StrEnum):
    INFO = "info"
    WATCH = "watch"
    WARNING = "warning"
    ALERT = "alert"


@dataclass
class SpaceWeatherAlert:
    severity: AlertSeverity
    event_type: str
    message: str
    kp_index: float
    recommendation: str
    timestamp: str = ""


@dataclass
class HRVCorrelation:
    kp_index: float
    hrv_rmssd: float
    correlation_coefficient: float
    sensitivity_score: float
    timestamp: str = ""


def evaluate_alerts(kp_index: float, solar_wind_speed: float = 400.0) -> list[SpaceWeatherAlert]:
    alerts = []
    now = datetime.now(UTC).isoformat()

    if kp_index >= 7:
        alerts.append(
            SpaceWeatherAlert(
                AlertSeverity.ALERT,
                "geomagnetic_storm",
                f"Major geomagnetic storm (Kp={kp_index})",
                kp_index,
                "Postpone entrainment sessions. High electromagnetic interference.",
                now,
            )
        )
    elif kp_index >= 5:
        alerts.append(
            SpaceWeatherAlert(
                AlertSeverity.WARNING,
                "geomagnetic_storm",
                f"Moderate geomagnetic storm (Kp={kp_index})",
                kp_index,
                "Reduce session intensity. Monitor HRV closely.",
                now,
            )
        )
    elif kp_index >= 4:
        alerts.append(
            SpaceWeatherAlert(
                AlertSeverity.WATCH,
                "elevated_activity",
                f"Elevated geomagnetic activity (Kp={kp_index})",
                kp_index,
                "Sessions safe but may see reduced entrainment scores.",
                now,
            )
        )

    if solar_wind_speed > 600:
        alerts.append(
            SpaceWeatherAlert(
                AlertSeverity.WARNING,
                "solar_wind",
                f"High solar wind speed ({solar_wind_speed:.0f} km/s)",
                kp_index,
                "Expect HRV variability. Consider calming protocols.",
                now,
            )
        )

    if not alerts:
        alerts.append(
            SpaceWeatherAlert(
                AlertSeverity.INFO,
                "quiet",
                "Geomagnetic conditions quiet",
                kp_index,
                "Optimal conditions for entrainment sessions.",
                now,
            )
        )

    return alerts


def correlate_hrv_kp(
    hrv_readings: list[tuple[float, float]],
) -> HRVCorrelation | None:
    """Correlate HRV RMSSD with Kp index. Input: list of (kp, rmssd) pairs."""
    if len(hrv_readings) < 3:
        return None

    kps = [r[0] for r in hrv_readings]
    hrvs = [r[1] for r in hrv_readings]

    n = len(kps)
    mean_kp = sum(kps) / n
    mean_hrv = sum(hrvs) / n

    cov = sum((k - mean_kp) * (h - mean_hrv) for k, h in zip(kps, hrvs, strict=True)) / n
    std_kp = math.sqrt(sum((k - mean_kp) ** 2 for k in kps) / n)
    std_hrv = math.sqrt(sum((h - mean_hrv) ** 2 for h in hrvs) / n)

    r = 0.0 if std_kp == 0 or std_hrv == 0 else cov / (std_kp * std_hrv)

    sensitivity = min(1.0, abs(r) * 2)

    return HRVCorrelation(
        kp_index=round(mean_kp, 2),
        hrv_rmssd=round(mean_hrv, 2),
        correlation_coefficient=round(r, 3),
        sensitivity_score=round(sensitivity, 2),
        timestamp=datetime.now(UTC).isoformat(),
    )
