# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Space Weather Simulator
"""Space weather simulator — Kp index, solar wind, Schumann resonance, session recommendations.

DISCLAIMER: The correlation between space weather conditions and audio entrainment
outcomes is experimental and unvalidated. Schumann resonance modulation by geomagnetic
activity is real physics (Sátori et al. 2005), but session recommendations based on
these parameters are speculative.

Schumann resonance modulated by geomagnetic activity follows
Sátori et al. 2005 (diurnal + Kp coupling).
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass
from typing import Any


@dataclass
class KpIndex:
    value: float
    timestamp: float

    @property
    def storm_level(self) -> str | None:
        if self.value >= 8:
            return "G4-Severe"
        if self.value >= 7:
            return "G3-Strong"
        if self.value >= 6:
            return "G2-Moderate"
        if self.value >= 5:
            return "G1-Minor"
        return None


@dataclass
class SolarWind:
    speed_km_s: float
    density_cm3: float
    temperature_k: float
    timestamp: float


@dataclass
class SchumannResonance:
    primary_hz: float  # ~7.83 Hz fundamental
    amplitude: float
    quality: float
    timestamp: float


@dataclass
class SpaceWeatherSnapshot:
    kp: KpIndex
    solar_wind: SolarWind
    schumann: SchumannResonance
    cosmic_ray_flux: float
    geomagnetic_activity: str
    recommendations: dict[str, Any]
    # Where kp/solar_wind came from: "simulated" or "noaa_swpc" (Schumann and
    # cosmic-ray values are model estimates in both cases).
    data_source: str = "simulated"


class SpaceWeatherSimulator:
    CACHE_TTL = 300.0  # seconds

    def __init__(self) -> None:
        self._cache: SpaceWeatherSnapshot | None = None
        self._cache_time: float = 0.0

    def get_current(self) -> SpaceWeatherSnapshot:
        now = time.monotonic()
        if self._cache and (now - self._cache_time) < self.CACHE_TTL:
            return self._cache
        self._cache = self.derive_snapshot(self._simulate_kp(), self._simulate_solar_wind())
        self._cache_time = now
        return self._cache

    def derive_snapshot(
        self, kp: KpIndex, wind: SolarWind, data_source: str = "simulated"
    ) -> SpaceWeatherSnapshot:
        """Apply the estimation models to the given Kp/solar-wind inputs.

        The model layer (Schumann per Sátori et al. 2005, Forbush cosmic-ray
        suppression, activity classification, recommendations) is the same
        whether the inputs were simulated here or measured upstream — the
        caller labels the origin via ``data_source``.
        """
        schumann = self._estimate_schumann(kp.value)
        cosmic_ray = self._estimate_cosmic_rays(kp.value, wind.speed_km_s)
        activity = self._classify_activity(kp.value)
        recs = self._build_recommendations(kp, schumann, wind)
        return SpaceWeatherSnapshot(
            kp=kp,
            solar_wind=wind,
            schumann=schumann,
            cosmic_ray_flux=cosmic_ray,
            geomagnetic_activity=activity,
            recommendations=recs,
            data_source=data_source,
        )

    def _simulate_kp(self) -> KpIndex:
        return KpIndex(
            value=round(max(0.0, min(9.0, random.gauss(2.5, 0.8))), 1),
            timestamp=time.time(),
        )

    def _simulate_solar_wind(self) -> SolarWind:
        return SolarWind(
            speed_km_s=round(random.gauss(400, 50), 1),
            density_cm3=round(max(0.1, random.gauss(5.0, 2.0)), 1),
            temperature_k=round(max(1e4, random.gauss(1.2e5, 3e4)), 0),
            timestamp=time.time(),
        )

    def _estimate_schumann(self, kp: float) -> SchumannResonance:
        hour = (time.time() % 86400) / 3600
        diurnal = 0.02 * math.sin(2 * math.pi * hour / 24)
        freq = 7.83 + 0.01 * kp + diurnal + random.gauss(0, 0.005)
        amplitude = max(0.1, 1.0 - 0.05 * kp + random.gauss(0, 0.05))
        return SchumannResonance(
            primary_hz=round(freq, 3),
            amplitude=round(amplitude, 3),
            quality=round(max(0.1, 1.0 - 0.1 * kp), 2),
            timestamp=time.time(),
        )

    def _estimate_cosmic_rays(self, kp: float, wind_speed: float) -> float:
        # Forbush effect: inversely proportional to solar activity
        return round(max(0.1, 1.0 - 0.05 * kp - max(0.0, (wind_speed - 400)) / 2000), 3)

    def _classify_activity(self, kp: float) -> str:
        if kp >= 7:
            return "severe_storm"
        if kp >= 5:
            return "storm"
        if kp >= 4:
            return "active"
        if kp >= 3:
            return "unsettled"
        return "quiet"

    def _build_recommendations(
        self, kp: KpIndex, sch: SchumannResonance, wind: SolarWind
    ) -> dict[str, Any]:
        schumann_q = max(0.0, 1.0 - abs(sch.primary_hz - 7.83) / 0.5)
        kp_factor = max(0.0, 1.0 - kp.value / 9.0)
        score = round(schumann_q * 0.5 + kp_factor * 0.3 + sch.amplitude * 0.2, 3)

        freqs = [7.83]
        if kp.value < 3:
            freqs.extend([14.1, 20.3])
        if sch.amplitude > 0.7:
            freqs.append(round(sch.primary_hz, 2))

        notes = []
        if kp.value >= 5:
            notes.append("Geomagnetic storm — consider grounding protocols")
        if sch.amplitude < 0.5:
            notes.append("Low Schumann amplitude — extend session duration")
        if score > 0.7:
            notes.append("Optimal conditions for deep entrainment")

        return {
            "optimal_score": score,
            "recommended_frequencies": freqs,
            "schumann_quality": round(schumann_q, 3),
            "notes": notes,
            "confidence": round(min(1.0, sch.quality * 0.7 + kp_factor * 0.3), 3),
        }
