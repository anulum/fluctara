# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGP Babylon integration
"""CGP/Babylon CosmicInfluence integration for CCW modulation."""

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


class CosmicInfluenceType(StrEnum):
    GEOMAGNETIC = "geomagnetic"
    SOLAR = "solar"
    LUNAR = "lunar"
    PLANETARY = "planetary"
    SCHUMANN = "schumann"
    SEISMIC = "seismic"
    GALACTIC = "galactic"


@dataclass
class CosmicInfluence:
    influence_type: CosmicInfluenceType
    intensity: float = 0.5
    direction: str = "neutral"
    frequency_shift: float = 0.0
    amplitude_scale: float = 1.0
    coherence_modifier: float = 0.0
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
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
    geomagnetic_activity: float = 2.0 / 9.0
    seismic_activity: float = 0.1
    solar_activity: float = 0.5
    schumann_frequency: float = 7.83
    schumann_amplitude: float = 1.0
    source_flags: dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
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
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    influences: list[CosmicInfluence] = field(default_factory=list)
    overall_intensity: float = 0.5
    net_frequency_shift: float = 0.0
    net_amplitude_scale: float = 1.0
    net_coherence_modifier: float = 0.0
    schumann_alignment: float = 1.0
    lunar_alignment: float = 0.5
    planetary_alignment: float = 0.5
    geomagnetic_alignment: float = 1.0
    warnings: list[str] = field(default_factory=list)
    data_sources: dict[str, bool] = field(default_factory=dict)
    lunar: dict[str, Any] = field(default_factory=dict)
    space_weather: dict[str, Any] = field(default_factory=dict)
    babylon_world_state: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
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
    return max(lower, min(upper, value))


class BabylonWorldStateCollector:
    """Collects the Babylon cosmic world-state inputs used by CosmicInfluence."""

    USGS_DAY_URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.geojson"

    def __init__(self, timeout_s: float = 4.0) -> None:
        self.timeout_s = timeout_s
        self.world_state_url = os.getenv("FLUCTARA_BABYLON_COSMIC_URL")

    async def get_world_state(self, cgp_data: CGPRealtimeData) -> BabylonWorldState:
        state = BabylonWorldState(
            geomagnetic_activity=_clamp(cgp_data.space_weather.kp_index / 9.0),
            solar_activity=_clamp(cgp_data.space_weather.solar_flux_f10_7 / 200.0),
            schumann_frequency=cgp_data.space_weather.schumann_frequency,
            schumann_amplitude=cgp_data.space_weather.schumann_amplitude,
            source_flags={"cgp_space_weather": True},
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
        state.source_flags["usgs_seismic"] = seismic != 0.1
        return state

    async def _fetch_json(self, url: str) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=self.timeout_s) as client:
                response = await client.get(url)
                response.raise_for_status()
                payload = response.json()
                return payload if isinstance(payload, dict) else {}
        except Exception:
            return {}

    async def _fetch_usgs_seismic_index(self) -> float:
        payload = await self._fetch_json(self.USGS_DAY_URL)
        features = payload.get("features")
        if not isinstance(features, list):
            return 0.1
        magnitudes: list[float] = []
        for feature in features:
            if not isinstance(feature, dict):
                continue
            properties = feature.get("properties")
            if not isinstance(properties, dict):
                continue
            magnitude = properties.get("mag")
            if isinstance(magnitude, int | float):
                magnitudes.append(float(magnitude))
        if not magnitudes:
            return 0.1
        max_magnitude = max(magnitudes)
        count_factor = min(1.0, math.log1p(len(magnitudes)) / math.log1p(500.0))
        magnitude_factor = _clamp(max_magnitude / 8.0)
        return round(_clamp(0.65 * magnitude_factor + 0.35 * count_factor), 3)

    @staticmethod
    def _apply_remote_world_state(state: BabylonWorldState, payload: dict[str, Any]) -> None:
        state.geomagnetic_activity = _clamp(
            float(payload.get("geomagnetic_activity", state.geomagnetic_activity))
        )
        state.seismic_activity = _clamp(
            float(payload.get("seismic_activity", state.seismic_activity))
        )
        state.solar_activity = _clamp(float(payload.get("solar_activity", state.solar_activity)))
        state.schumann_frequency = float(
            payload.get("schumann_frequency", state.schumann_frequency)
        )
        state.schumann_amplitude = max(
            0.0,
            float(payload.get("schumann_amplitude", state.schumann_amplitude)),
        )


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
        self.cgp_provider = get_cgp_provider()
        self.babylon = BabylonWorldStateCollector()

    async def get_cgp_modulation_params(self, dt: datetime | None = None) -> dict[str, Any]:
        return await self.cgp_provider.get_cgp_modulation_params(dt)

    async def get_cosmic_context(self, dt: datetime | None = None) -> CosmicContext:
        cgp_data = await self.cgp_provider.get_realtime_data(dt)
        world_state = await self.babylon.get_world_state(cgp_data)
        context = CosmicContext(timestamp=dt or datetime.now(UTC))
        context.data_sources = {
            "cgp_realtime": True,
            "noaa_space_weather": True,
            **world_state.source_flags,
        }
        context.lunar = cgp_data.lunar.to_dict()
        context.space_weather = cgp_data.space_weather.to_dict()
        context.babylon_world_state = world_state.to_dict()
        context.influences.extend(self._extract_cgp_influences(cgp_data))
        context.influences.extend(self._extract_babylon_influences(world_state))
        context = self._calculate_composite_metrics(context)
        context.warnings = self._generate_warnings(context)
        return context

    def _extract_cgp_influences(self, cgp_data: CGPRealtimeData) -> list[CosmicInfluence]:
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
        kp_normalized = _clamp(space_weather.kp_index / 9.0)
        geo_direction = (
            "negative"
            if space_weather.geomagnetic_level
            in {SpaceWeatherLevel.STORM, SpaceWeatherLevel.SEVERE_STORM}
            else "neutral"
        )
        influences.append(
            CosmicInfluence(
                influence_type=CosmicInfluenceType.GEOMAGNETIC,
                intensity=kp_normalized,
                direction=geo_direction,
                frequency_shift=-0.5 if kp_normalized > 0.5 else 0.0,
                amplitude_scale=1.0 - kp_normalized * 0.2,
                description=(
                    f"Geomagnetic: Kp={space_weather.kp_index:.1f} "
                    f"({space_weather.geomagnetic_level.value})"
                ),
            )
        )

        solar_intensity = _clamp(space_weather.solar_flux_f10_7 / 200.0)
        influences.append(
            CosmicInfluence(
                influence_type=CosmicInfluenceType.SOLAR,
                intensity=solar_intensity,
                direction="neutral",
                frequency_shift=0.1 if solar_intensity > 0.7 else 0.0,
                description=f"Solar flux: F10.7={space_weather.solar_flux_f10_7:.1f}",
            )
        )

        schumann_deviation = abs(space_weather.schumann_frequency - 7.83)
        schumann_intensity = 1.0 - min(1.0, schumann_deviation / 0.5)
        influences.append(
            CosmicInfluence(
                influence_type=CosmicInfluenceType.SCHUMANN,
                intensity=schumann_intensity,
                direction="positive" if schumann_deviation < 0.1 else "neutral",
                frequency_shift=space_weather.schumann_frequency - 7.83,
                amplitude_scale=max(0.1, space_weather.schumann_amplitude),
                coherence_modifier=0.1 if schumann_intensity > 0.9 else 0.0,
                description=f"Schumann: {space_weather.schumann_frequency:.2f} Hz",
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
        schumann_deviation = abs(world_state.schumann_frequency - 7.83)
        return [
            CosmicInfluence(
                influence_type=CosmicInfluenceType.SEISMIC,
                intensity=world_state.seismic_activity,
                direction="negative" if world_state.seismic_activity > 0.5 else "neutral",
                amplitude_scale=1.0 - world_state.seismic_activity * 0.1,
                description=f"Seismic activity: {world_state.seismic_activity:.2f}",
            ),
            CosmicInfluence(
                influence_type=CosmicInfluenceType.SCHUMANN,
                intensity=1.0 - min(1.0, schumann_deviation / 0.5),
                direction="positive" if schumann_deviation < 0.1 else "neutral",
                frequency_shift=world_state.schumann_frequency - 7.83,
                amplitude_scale=max(0.1, world_state.schumann_amplitude),
                coherence_modifier=0.1 if schumann_deviation < 0.1 else 0.0,
                description=f"Babylon Schumann: {world_state.schumann_frequency:.2f} Hz",
            ),
            CosmicInfluence(
                influence_type=CosmicInfluenceType.GALACTIC,
                intensity=_clamp(world_state.solar_activity * 0.5),
                direction="neutral",
                description=f"Galactic context: intensity={world_state.solar_activity * 0.5:.2f}",
            ),
        ]

    def _calculate_composite_metrics(self, context: CosmicContext) -> CosmicContext:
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
        return context

    def _generate_warnings(self, context: CosmicContext) -> list[str]:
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
        context = await self.get_cosmic_context(dt)
        modulation = CCWCosmicModulation(base_carrier=base_carrier, base_binaural=base_binaural)
        modulation.carrier_frequency_hz = base_carrier + context.net_frequency_shift
        modulation.binaural_frequency_hz = base_binaural * context.net_amplitude_scale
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


def get_cgp_babylon_integration() -> CGPBabylonIntegration:
    global _integration_instance
    if _integration_instance is None:
        _integration_instance = CGPBabylonIntegration()
    return _integration_instance


async def get_cosmic_context() -> dict[str, Any]:
    return (await get_cgp_babylon_integration().get_cosmic_context()).to_dict()


async def get_ccw_cosmic_modulation(
    base_carrier: float = 432.0,
    base_binaural: float = 10.0,
) -> dict[str, Any]:
    modulation = await get_cgp_babylon_integration().get_ccw_modulation(
        base_carrier=base_carrier,
        base_binaural=base_binaural,
    )
    return modulation.to_dict()
