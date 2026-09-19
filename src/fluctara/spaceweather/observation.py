# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Space-weather observations
"""Measured space weather: the estimated planetary Kp index and the solar wind.

Both come from NOAA SWPC real-time products. Nothing here is simulated or modelled: when
no fresh measurement is available the observation says so and carries no values.

The Schumann resonance and the cosmic-ray flux are not measured by any feed the server
reads, so they are reported as not measured. No effect of space weather on entrainment,
heart-rate variability or wellbeing is established, so the server derives no score,
recommendation or protocol choice from these values.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

NOAA_SWPC = "noaa_swpc"
"""Data source label of an observation read from NOAA SWPC."""

UNAVAILABLE = "unavailable"
"""Data source label when no fresh measurement is available."""

NOT_MEASURED: dict[str, str] = {
    "schumann_resonance": "No Schumann resonance measurement feed is connected.",
    "cosmic_ray_flux": "No neutron-monitor or cosmic-ray feed is connected.",
}
"""Quantities the server does not measure, with the reason."""

BASIS = (
    "Estimated planetary Kp and real-time solar wind from NOAA SWPC. No effect of space "
    "weather on entrainment, heart-rate variability or wellbeing is established."
)
"""What an observation is, and what it is not evidence of."""


@dataclass(frozen=True)
class KpIndex:
    """One estimated planetary K-index value and the UTC epoch it was observed at."""

    value: float
    timestamp: float

    @property
    def storm_level(self) -> str | None:
        """Return the NOAA geomagnetic storm scale level for this Kp, or ``None`` below G1.

        NOAA assigns G1 at Kp 5, G2 at 6, G3 at 7, G4 at 8 and G5 at 9.
        """
        for threshold, level in ((9.0, "G5"), (8.0, "G4"), (7.0, "G3"), (6.0, "G2"), (5.0, "G1")):
            if self.value >= threshold:
                return level
        return None


@dataclass(frozen=True)
class SolarWind:
    """Solar-wind plasma from the spacecraft NOAA marks as operational."""

    speed_km_s: float
    density_cm3: float
    temperature_k: float
    timestamp: float
    spacecraft: str


def geomagnetic_activity(kp: float) -> str:
    """Classify Kp as ``quiet`` (below 3), ``unsettled``, ``active`` or ``storm`` (5 and above)."""
    if kp >= 5.0:
        return "storm"
    if kp >= 4.0:
        return "active"
    if kp >= 3.0:
        return "unsettled"
    return "quiet"


@dataclass(frozen=True)
class SpaceWeatherObservation:
    """The latest measurement, or the reason there is none."""

    data_source: str
    kp: KpIndex | None
    solar_wind: SolarWind | None
    unavailable_reason: str | None = None

    @classmethod
    def unavailable(cls, reason: str) -> SpaceWeatherObservation:
        """Return an observation that carries no values and states why."""
        return cls(UNAVAILABLE, None, None, reason)

    @property
    def geomagnetic_activity(self) -> str | None:
        """Return the Kp activity class, or ``None`` without a measurement."""
        return geomagnetic_activity(self.kp.value) if self.kp is not None else None

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form every space-weather route shares."""
        kp = self.kp
        wind = self.solar_wind
        return {
            "data_source": self.data_source,
            "kp": None
            if kp is None
            else {
                "value": kp.value,
                "timestamp": kp.timestamp,
                "storm_level": kp.storm_level,
                "product": "planetary_k_index_1m estimated_kp",
            },
            "solar_wind": None
            if wind is None
            else {
                "speed_km_s": wind.speed_km_s,
                "density_cm3": wind.density_cm3,
                "temperature_k": wind.temperature_k,
                "timestamp": wind.timestamp,
                "spacecraft": wind.spacecraft,
            },
            "geomagnetic_activity": self.geomagnetic_activity,
            "unavailable_reason": self.unavailable_reason,
            "not_measured": dict(NOT_MEASURED),
            "basis": BASIS,
        }
