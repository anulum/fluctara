# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGP Babylon integration
"""CGP/Babylon CosmicInfluence integration for CCW modulation.

The modulation is exploratory and only measured inputs enter it: the computed sky (lunar
phase, aspects), Kp and F10.7 when NOAA returned them, the USGS seismic index when USGS
answered, and a configured Babylon world-state source. An input without a measurement is
absent from the influences, its alignment is ``None``, and a warning says the space weather
is unavailable; nothing is defaulted or modelled in its place.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import httpx

from fluctara.cosmic.realtime import (
    CGPRealtimeData,
    SpaceWeatherLevel,
    get_cgp_provider,
)
from fluctara.first_use import made_once


class CosmicInfluenceType(StrEnum):
    """Categories used to weight individual contributions to the context."""

    GEOMAGNETIC = "geomagnetic"
    SOLAR = "solar"
    LUNAR = "lunar"
    PLANETARY = "planetary"
    SCHUMANN = "schumann"
    SEISMIC = "seismic"
    GALACTIC = "galactic"


@dataclass
class CosmicInfluence:
    """One exploratory contribution to frequency, amplitude and coherence."""

    influence_type: CosmicInfluenceType
    intensity: float = 0.5
    direction: str = "neutral"
    frequency_shift: float = 0.0
    amplitude_scale: float = 1.0
    coherence_modifier: float = 0.0
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize the category by value alongside its modulation parameters."""
        return {
            "type": self.influence_type.value,
            "intensity": self.intensity,
            "direction": self.direction,
            "frequency_shift": self.frequency_shift,
            "amplitude_scale": self.amplitude_scale,
            "coherence_modifier": self.coherence_modifier,
            "description": self.description,
        }


@dataclass
class BabylonWorldState:
    """World-state inputs; a quantity no source measured is ``None``."""

    geomagnetic_activity: float | None = None
    seismic_activity: float | None = None
    solar_activity: float | None = None
    schumann_frequency: float | None = None
    schumann_amplitude: float | None = None
    source_flags: dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Report measured values and source availability, retaining missing values."""
        return {
            "geomagnetic_activity": self.geomagnetic_activity,
            "seismic_activity": self.seismic_activity,
            "solar_activity": self.solar_activity,
            "schumann_frequency": self.schumann_frequency,
            "schumann_amplitude": self.schumann_amplitude,
            "source_flags": self.source_flags,
        }


@dataclass
class CosmicContext:
    """Combined contributions, available alignments and the inputs behind them."""

    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    influences: list[CosmicInfluence] = field(default_factory=list)
    overall_intensity: float = 0.5
    net_frequency_shift: float = 0.0
    net_amplitude_scale: float = 1.0
    net_coherence_modifier: float = 0.0
    schumann_alignment: float | None = None
    lunar_alignment: float = 0.5
    planetary_alignment: float = 0.5
    geomagnetic_alignment: float | None = None
    warnings: list[str] = field(default_factory=list)
    data_sources: dict[str, bool] = field(default_factory=dict)
    lunar: dict[str, Any] = field(default_factory=dict)
    space_weather: dict[str, Any] = field(default_factory=dict)
    babylon_world_state: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Export the snapshot with an ISO timestamp and grouped alignments."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "influences": [influence.to_dict() for influence in self.influences],
            "overall_intensity": self.overall_intensity,
            "net_frequency_shift": self.net_frequency_shift,
            "net_amplitude_scale": self.net_amplitude_scale,
            "net_coherence_modifier": self.net_coherence_modifier,
            "alignments": {
                "schumann": self.schumann_alignment,
                "lunar": self.lunar_alignment,
                "planetary": self.planetary_alignment,
                "geomagnetic": self.geomagnetic_alignment,
            },
            "warnings": self.warnings,
            "data_sources": self.data_sources,
            "lunar": self.lunar,
            "space_weather": self.space_weather,
            "babylon_world_state": self.babylon_world_state,
        }


@dataclass
class CCWCosmicModulation:
    """Exploratory session settings derived from one context and two base frequencies."""

    carrier_frequency_hz: float = 432.0
    binaural_frequency_hz: float = 10.0
    schumann_depth: float = 0.5
    intensity_scale: float = 1.0
    coherence_target: float = 0.8
    phase_offset_deg: float = 0.0
    optimal_session_duration_min: float = 20.0
    recommended_start_delay_min: float = 0.0
    reduce_intensity: bool = False
    enhance_grounding: bool = False
    cosmic_storm_warning: bool = False
    base_carrier: float = 432.0
    base_binaural: float = 10.0

    def to_dict(self) -> dict[str, Any]:
        """Return frequency aliases and the grouped flags expected by CCW clients."""
        return {
            "carrier_frequency_hz": self.carrier_frequency_hz,
            "binaural_frequency_hz": self.binaural_frequency_hz,
            "carrier_hz": self.carrier_frequency_hz,
            "binaural_hz": self.binaural_frequency_hz,
            "base_carrier": self.base_carrier,
            "base_binaural": self.base_binaural,
            "schumann_depth": self.schumann_depth,
            "intensity_scale": self.intensity_scale,
            "coherence_target": self.coherence_target,
            "phase_offset_deg": self.phase_offset_deg,
            "optimal_session_duration_min": self.optimal_session_duration_min,
            "recommended_start_delay_min": self.recommended_start_delay_min,
            "safety_flags": {
                "reduce_intensity": self.reduce_intensity,
                "enhance_grounding": self.enhance_grounding,
                "cosmic_storm_warning": self.cosmic_storm_warning,
            },
        }


def _clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
    """Bound a scalar to the supplied inclusive interval."""
    return max(lower, min(upper, value))


class BabylonWorldStateCollector:
    """Collects the Babylon cosmic world-state inputs used by CosmicInfluence."""

    USGS_DAY_URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.geojson"

    def __init__(self, timeout_s: float = 4.0) -> None:
        """Read the optional world-state URL and configure the HTTP timeout in seconds."""
        self.timeout_s = timeout_s
        self.world_state_url = os.getenv("FLUCTARA_BABYLON_COSMIC_URL")

    async def get_world_state(self, cgp_data: CGPRealtimeData) -> BabylonWorldState:
        """World state from measured inputs only; unmeasured quantities stay ``None``."""
        space_weather = cgp_data.space_weather
        kp = space_weather.kp_index
        f10_7 = space_weather.solar_flux_f10_7
        state = BabylonWorldState(
            geomagnetic_activity=None if kp is None else _clamp(kp / 9.0),
            solar_activity=None if f10_7 is None else _clamp(f10_7 / 200.0),
            source_flags={"cgp_space_weather": kp is not None},
        )
        if self.world_state_url:
            payload = await self._fetch_json(self.world_state_url)
            if payload:
                self._apply_remote_world_state(state, payload)
                state.source_flags["babylon_world_state"] = True
                return state
            state.source_flags["babylon_world_state"] = False

        seismic = await self._fetch_usgs_seismic_index()
        state.seismic_activity = seismic
        state.source_flags["usgs_seismic"] = seismic is not None
        return state

    async def _fetch_json(self, url: str) -> dict[str, Any]:
        """Read a JSON object, treating unavailable or malformed responses as empty."""
        try:
            async with httpx.AsyncClient(timeout=self.timeout_s) as client:
                response = await client.get(url)
                response.raise_for_status()
                payload = response.json()
                return payload if isinstance(payload, dict) else {}
        except Exception:
            return {}

    async def _fetch_usgs_seismic_index(self) -> float | None:
        """Seismic index from the USGS day feed, or ``None`` without usable magnitudes."""
        payload = await self._fetch_json(self.USGS_DAY_URL)
        features = payload.get("features")
        if not isinstance(features, list):
            return None
        count = 0
        max_magnitude = -math.inf
        for feature in features:
            if not isinstance(feature, dict):
                continue
            properties = feature.get("properties")
            if not isinstance(properties, dict):
                continue
            magnitude = self._remote_number(properties, "mag")
            if magnitude is not None:
                count += 1
                if magnitude > max_magnitude:
                    max_magnitude = magnitude
        if not count:
            return None
        count_factor = min(1.0, math.log1p(count) / math.log1p(500.0))
        magnitude_factor = _clamp(max_magnitude / 8.0)
        return round(_clamp(0.65 * magnitude_factor + 0.35 * count_factor), 3)

    @staticmethod
    def _remote_number(payload: dict[str, Any], key: str) -> float | None:
        """Return a finite number the remote world state reported for ``key``, else ``None``."""
        value = payload.get(key)
        if not isinstance(value, int | float) or isinstance(value, bool):
            return None
        try:
            number = float(value)
        except OverflowError:
            return None
        return number if math.isfinite(number) else None

    @classmethod
    def _apply_remote_world_state(cls, state: BabylonWorldState, payload: dict[str, Any]) -> None:
        """Take every quantity the configured world-state source reported; keep the rest."""
        for key in ("geomagnetic_activity", "seismic_activity", "solar_activity"):
            value = cls._remote_number(payload, key)
            if value is not None:
                setattr(state, key, _clamp(value))
        frequency = cls._remote_number(payload, "schumann_frequency")
        if frequency is not None:
            state.schumann_frequency = frequency
        amplitude = cls._remote_number(payload, "schumann_amplitude")
        if amplitude is not None:
            state.schumann_amplitude = max(0.0, amplitude)


class CGPBabylonIntegration:
    """Combines realtime CGP data, NOAA space weather, and Babylon world-state."""

    INFLUENCE_WEIGHTS: dict[CosmicInfluenceType, float] = {
        CosmicInfluenceType.SCHUMANN: 0.25,
        CosmicInfluenceType.GEOMAGNETIC: 0.20,
        CosmicInfluenceType.LUNAR: 0.20,
        CosmicInfluenceType.SOLAR: 0.15,
        CosmicInfluenceType.PLANETARY: 0.10,
        CosmicInfluenceType.SEISMIC: 0.05,
        CosmicInfluenceType.GALACTIC: 0.05,
    }

    def __init__(self) -> None:
        """Connect the shared sky provider to the configured world-state collector."""
        self.cgp_provider = get_cgp_provider()
        self.babylon = BabylonWorldStateCollector()

    async def get_cgp_modulation_params(self, dt: datetime | None = None) -> dict[str, Any]:
        """Return the sky provider's modulation parameters without Babylon adjustments."""
        return await self.cgp_provider.get_cgp_modulation_params(dt)

    async def get_cosmic_context(self, dt: datetime | None = None) -> CosmicContext:
        """Combine the requested sky snapshot with the available world-state measurements."""
        cgp_data = await self.cgp_provider.get_realtime_data(dt)
        world_state = await self.babylon.get_world_state(cgp_data)
        return self.context_from_snapshot(cgp_data, world_state)

    def context_from_snapshot(
        self, cgp_data: CGPRealtimeData, world_state: BabylonWorldState
    ) -> CosmicContext:
        """Combine captured inputs without fetching new data. Keep the sky snapshot time."""
        influences = self._extract_cgp_influences(cgp_data)
        influences.extend(self._extract_babylon_influences(world_state))
        context = self.context_from_influences(influences, cgp_data.timestamp)
        context.data_sources = {
            "cgp_realtime": True,
            "noaa_space_weather": cgp_data.space_weather.kp_index is not None,
            **world_state.source_flags,
        }
        context.lunar = cgp_data.lunar.to_dict()
        context.space_weather = cgp_data.space_weather.to_dict()
        context.babylon_world_state = world_state.to_dict()
        if cgp_data.space_weather.kp_index is None:
            reason = cgp_data.space_weather.unavailable.get("kp", "No fresh measurement.")
            context.warnings.append(
                f"Space weather unavailable ({reason}): no geomagnetic modulation applied"
            )
        return context

    def _extract_cgp_influences(self, cgp_data: CGPRealtimeData) -> list[CosmicInfluence]:
        """Derive lunar and aspect contributions and include available space weather."""
        influences: list[CosmicInfluence] = []
        lunar = cgp_data.lunar
        lunar_intensity = _clamp(lunar.illumination / 100.0)
        lunar_direction = (
            "positive"
            if lunar.phase_name in {"waxing_gibbous", "full", "waxing_crescent"}
            else "neutral"
        )
        influences.append(
            CosmicInfluence(
                influence_type=CosmicInfluenceType.LUNAR,
                intensity=lunar_intensity,
                direction=lunar_direction,
                amplitude_scale=0.9 + lunar_intensity * 0.2,
                coherence_modifier=0.1 if lunar.phase_name == "full" else 0.0,
                description=(
                    f"Lunar phase: {lunar.phase_name} ({lunar.illumination:.0f}% illumination)"
                ),
            )
        )

        space_weather = cgp_data.space_weather
        kp = space_weather.kp_index
        if kp is not None:
            kp_normalized = _clamp(kp / 9.0)
            level = space_weather.geomagnetic_level
            geo_direction = (
                "negative"
                if level in {SpaceWeatherLevel.STORM, SpaceWeatherLevel.SEVERE_STORM}
                else "neutral"
            )
            level_name = "unknown" if level is None else level.value
            influences.append(
                CosmicInfluence(
                    influence_type=CosmicInfluenceType.GEOMAGNETIC,
                    intensity=kp_normalized,
                    direction=geo_direction,
                    frequency_shift=-0.5 if kp_normalized > 0.5 else 0.0,
                    amplitude_scale=1.0 - kp_normalized * 0.2,
                    description=f"Geomagnetic: Kp={kp:.1f} ({level_name})",
                )
            )

        f10_7 = space_weather.solar_flux_f10_7
        if f10_7 is not None:
            solar_intensity = _clamp(f10_7 / 200.0)
            influences.append(
                CosmicInfluence(
                    influence_type=CosmicInfluenceType.SOLAR,
                    intensity=solar_intensity,
                    direction="neutral",
                    frequency_shift=0.1 if solar_intensity > 0.7 else 0.0,
                    description=f"Solar flux: F10.7={f10_7:.1f}",
                )
            )

        aspect_count = len(cgp_data.current_aspects)
        trine_count = sum(1 for aspect in cgp_data.current_aspects if aspect["aspect"] == "trine")
        square_count = sum(1 for aspect in cgp_data.current_aspects if aspect["aspect"] == "square")
        direction = "neutral"
        if trine_count > square_count:
            direction = "positive"
        elif square_count > trine_count:
            direction = "negative"
        influences.append(
            CosmicInfluence(
                influence_type=CosmicInfluenceType.PLANETARY,
                intensity=min(1.0, aspect_count / 10.0),
                direction=direction,
                coherence_modifier=0.05 * trine_count - 0.03 * square_count,
                description=(
                    f"Aspects: {aspect_count} active ({trine_count} trines, {square_count} squares)"
                ),
            )
        )
        return influences

    def _extract_babylon_influences(
        self,
        world_state: BabylonWorldState,
    ) -> list[CosmicInfluence]:
        """Influences from the world-state quantities some source measured."""
        influences: list[CosmicInfluence] = []
        seismic = world_state.seismic_activity
        if seismic is not None:
            influences.append(
                CosmicInfluence(
                    influence_type=CosmicInfluenceType.SEISMIC,
                    intensity=seismic,
                    direction="negative" if seismic > 0.5 else "neutral",
                    amplitude_scale=1.0 - seismic * 0.1,
                    description=f"Seismic activity: {seismic:.2f}",
                )
            )
        frequency = world_state.schumann_frequency
        if frequency is not None:
            deviation = abs(frequency - 7.83)
            amplitude = world_state.schumann_amplitude
            influences.append(
                CosmicInfluence(
                    influence_type=CosmicInfluenceType.SCHUMANN,
                    intensity=1.0 - min(1.0, deviation / 0.5),
                    direction="positive" if deviation < 0.1 else "neutral",
                    frequency_shift=frequency - 7.83,
                    amplitude_scale=1.0 if amplitude is None else max(0.1, amplitude),
                    coherence_modifier=0.1 if deviation < 0.1 else 0.0,
                    description=f"Babylon Schumann: {frequency:.2f} Hz",
                )
            )
        solar = world_state.solar_activity
        if solar is not None:
            influences.append(
                CosmicInfluence(
                    influence_type=CosmicInfluenceType.GALACTIC,
                    intensity=_clamp(solar * 0.5),
                    direction="neutral",
                    description=f"Galactic context: intensity={solar * 0.5:.2f}",
                )
            )
        return influences

    def context_from_influences(
        self, influences: list[CosmicInfluence], timestamp: datetime
    ) -> CosmicContext:
        """Aggregate a selection of influences and their warnings at a given time."""
        context = CosmicContext(timestamp=timestamp, influences=list(influences))
        if not context.influences:
            return context
        total_weight = 0.0
        weighted_intensity = 0.0
        net_frequency_shift = 0.0
        net_amplitude_scale = 0.0
        net_coherence = 0.0
        for influence in context.influences:
            weight = self.INFLUENCE_WEIGHTS.get(influence.influence_type, 0.1)
            total_weight += weight
            weighted_intensity += weight * influence.intensity
            net_frequency_shift += weight * influence.frequency_shift
            net_amplitude_scale += weight * influence.amplitude_scale
            net_coherence += weight * influence.coherence_modifier
        context.overall_intensity = _clamp(weighted_intensity / total_weight)
        context.net_frequency_shift = net_frequency_shift / total_weight
        context.net_amplitude_scale = max(0.1, net_amplitude_scale / total_weight)
        context.net_coherence_modifier = net_coherence / total_weight

        for influence in context.influences:
            if influence.influence_type == CosmicInfluenceType.SCHUMANN:
                context.schumann_alignment = _clamp(1.0 - abs(influence.frequency_shift) / 0.5)
            elif influence.influence_type == CosmicInfluenceType.LUNAR:
                context.lunar_alignment = _clamp(influence.intensity)
            elif influence.influence_type == CosmicInfluenceType.PLANETARY:
                context.planetary_alignment = _clamp(0.5 + influence.coherence_modifier)
            elif influence.influence_type == CosmicInfluenceType.GEOMAGNETIC:
                context.geomagnetic_alignment = _clamp(1.0 - influence.intensity * 0.5)
        context.warnings = self._generate_warnings(context)
        return context

    def _generate_warnings(self, context: CosmicContext) -> list[str]:
        """Collect threshold warnings for reported geomagnetic, solar and seismic values."""
        warnings: list[str] = []
        for influence in context.influences:
            if (
                influence.influence_type == CosmicInfluenceType.GEOMAGNETIC
                and influence.intensity > 0.6
            ):
                warnings.append(
                    "Elevated geomagnetic activity (Kp > 5): consider reducing session intensity"
                )
            if influence.influence_type == CosmicInfluenceType.SOLAR and influence.intensity > 0.8:
                warnings.append("High solar activity: enhanced grounding recommended")
            if (
                influence.influence_type == CosmicInfluenceType.SEISMIC
                and influence.intensity > 0.7
            ):
                warnings.append("Elevated seismic activity in region")
        return warnings

    async def get_ccw_modulation(
        self,
        dt: datetime | None = None,
        base_carrier: float = 432.0,
        base_binaural: float = 10.0,
    ) -> CCWCosmicModulation:
        """Fetch one context and apply it to the supplied base frequencies in hertz."""
        context = await self.get_cosmic_context(dt)
        return self.modulation_from_context(context, base_carrier, base_binaural)

    @staticmethod
    def modulation_from_context(
        context: CosmicContext, base_carrier: float = 432.0, base_binaural: float = 10.0
    ) -> CCWCosmicModulation:
        """Map an existing context to exploratory settings without rereading any feed."""
        modulation = CCWCosmicModulation(base_carrier=base_carrier, base_binaural=base_binaural)
        modulation.carrier_frequency_hz = base_carrier + context.net_frequency_shift
        modulation.binaural_frequency_hz = base_binaural * context.net_amplitude_scale
        if context.schumann_alignment is not None:
            modulation.schumann_depth = 0.3 + context.schumann_alignment * 0.4
        modulation.intensity_scale = context.net_amplitude_scale
        modulation.coherence_target = _clamp(0.7 + context.net_coherence_modifier)
        modulation.phase_offset_deg = context.lunar_alignment * 30.0

        if context.overall_intensity > 0.7:
            modulation.optimal_session_duration_min = 15.0
        elif context.overall_intensity < 0.3:
            modulation.optimal_session_duration_min = 30.0
        else:
            modulation.optimal_session_duration_min = 20.0

        geomagnetic = next(
            (
                influence
                for influence in context.influences
                if influence.influence_type == CosmicInfluenceType.GEOMAGNETIC
            ),
            None,
        )
        if geomagnetic is not None and geomagnetic.intensity > 0.6:
            modulation.reduce_intensity = True
            modulation.cosmic_storm_warning = geomagnetic.intensity > 0.8

        solar = next(
            (
                influence
                for influence in context.influences
                if influence.influence_type == CosmicInfluenceType.SOLAR
            ),
            None,
        )
        if solar is not None and solar.intensity > 0.7:
            modulation.enhance_grounding = True
        return modulation


_integration_instance: CGPBabylonIntegration | None = None


@made_once
def get_cgp_babylon_integration() -> CGPBabylonIntegration:
    """Reuse one integration and its provider across calls in this process."""
    global _integration_instance
    if _integration_instance is None:
        _integration_instance = CGPBabylonIntegration()
    return _integration_instance


async def get_cosmic_context() -> dict[str, Any]:
    """Return the current combined context as a dictionary."""
    return (await get_cgp_babylon_integration().get_cosmic_context()).to_dict()


async def get_ccw_cosmic_modulation(
    base_carrier: float = 432.0,
    base_binaural: float = 10.0,
) -> dict[str, Any]:
    """Return current exploratory settings for the supplied base frequencies."""
    modulation = await get_cgp_babylon_integration().get_ccw_modulation(
        base_carrier=base_carrier,
        base_binaural=base_binaural,
    )
    return modulation.to_dict()
