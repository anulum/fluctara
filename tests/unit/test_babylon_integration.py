# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Babylon Integration
"""Tests for the CGP/Babylon cosmic-influence integration.

Covers the clamp helper and every dataclass to_dict, the CGP and Babylon
influence extractors across their direction and modifier branches, composite
metric aggregation with the empty-influences guard and each alignment, warning
generation, the world-state collector (measured inputs only: unmeasured Kp,
F10.7, seismic index and Schumann stay ``None``; the remote world-state URL
override takes only finite numbers; the USGS seismic index with its malformed,
empty and valid feature paths), and the async context and CCW modulation across
the intensity bands and geomagnetic/solar safety flags, including the context
without space weather, plus the module-level singleton and async wrappers. The
realtime provider and all network are mocked.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

import fluctara.cosmic.babylon_integration as bab
from fluctara.cosmic.babylon_integration import (
    BabylonWorldState,
    BabylonWorldStateCollector,
    CCWCosmicModulation,
    CGPBabylonIntegration,
    CosmicContext,
    CosmicInfluence,
    CosmicInfluenceType,
    _clamp,
    get_cgp_babylon_integration,
)
from fluctara.cosmic.realtime import (
    CGPRealtimeData,
    LunarData,
    SpaceWeatherData,
    SpaceWeatherLevel,
)


def _cgp_data(
    *,
    phase_name: str = "full",
    illumination: float = 100.0,
    kp_index: float = 6.0,
    level: SpaceWeatherLevel = SpaceWeatherLevel.STORM,
    solar_flux: float | None = 180.0,
    aspects: Any = None,
) -> CGPRealtimeData:
    return CGPRealtimeData(
        lunar=LunarData(phase_name=phase_name, illumination=illumination),
        space_weather=SpaceWeatherData(
            kp_index=kp_index,
            geomagnetic_level=level,
            solar_flux_f10_7=solar_flux,
        ),
        current_aspects=aspects if aspects is not None else [{"aspect": "trine"}],
    )


class TestClampAndDataclasses:
    def test_clamp(self) -> None:
        assert _clamp(1.5) == 1.0
        assert _clamp(-0.5) == 0.0
        assert _clamp(0.5) == 0.5

    def test_cosmic_influence_to_dict(self) -> None:
        d = CosmicInfluence(influence_type=CosmicInfluenceType.LUNAR, intensity=0.8).to_dict()
        assert d["type"] == "lunar"
        assert d["intensity"] == 0.8

    def test_world_state_to_dict(self) -> None:
        d = BabylonWorldState(seismic_activity=0.3).to_dict()
        assert d["seismic_activity"] == 0.3

    def test_cosmic_context_to_dict(self) -> None:
        ctx = CosmicContext()
        ctx.influences.append(CosmicInfluence(influence_type=CosmicInfluenceType.SOLAR))
        d = ctx.to_dict()
        assert "alignments" in d
        assert len(d["influences"]) == 1

    def test_modulation_to_dict(self) -> None:
        d = CCWCosmicModulation(reduce_intensity=True).to_dict()
        assert d["safety_flags"]["reduce_intensity"] is True


class TestInfluenceExtractors:
    def test_cgp_influences_storm_full_moon(self) -> None:
        integration = CGPBabylonIntegration()
        influences = integration._extract_cgp_influences(
            _cgp_data(aspects=[{"aspect": "trine"}, {"aspect": "trine"}, {"aspect": "square"}])
        )
        by_type = {inf.influence_type: inf for inf in influences}
        assert by_type[CosmicInfluenceType.LUNAR].direction == "positive"  # full moon
        assert by_type[CosmicInfluenceType.GEOMAGNETIC].direction == "negative"  # storm
        assert by_type[CosmicInfluenceType.PLANETARY].direction == "positive"  # trines > squares

    def test_cgp_influences_quiet_new_moon_square_dominant(self) -> None:
        integration = CGPBabylonIntegration()
        influences = integration._extract_cgp_influences(
            _cgp_data(
                phase_name="new",
                illumination=0.0,
                kp_index=1.0,
                level=SpaceWeatherLevel.QUIET,
                solar_flux=80.0,
                aspects=[{"aspect": "square"}, {"aspect": "square"}, {"aspect": "trine"}],
            )
        )
        by_type = {inf.influence_type: inf for inf in influences}
        assert by_type[CosmicInfluenceType.LUNAR].direction == "neutral"
        assert by_type[CosmicInfluenceType.GEOMAGNETIC].direction == "neutral"
        assert by_type[CosmicInfluenceType.PLANETARY].direction == "negative"
        # The CGP path measures no Schumann resonance, so it contributes no Schumann influence.
        assert CosmicInfluenceType.SCHUMANN not in by_type

    def test_cgp_influences_without_space_weather(self) -> None:
        """Without a measurement there is no geomagnetic or solar influence at all."""
        integration = CGPBabylonIntegration()
        data = _cgp_data()
        data.space_weather = SpaceWeatherData(unavailable={"kp": "down"})
        types = {inf.influence_type for inf in integration._extract_cgp_influences(data)}
        assert types == {CosmicInfluenceType.LUNAR, CosmicInfluenceType.PLANETARY}

    def test_cgp_influence_of_a_kp_without_a_level(self) -> None:
        """A Kp without a level is described as unknown and is not a storm."""
        integration = CGPBabylonIntegration()
        data = _cgp_data()
        data.space_weather = SpaceWeatherData(kp_index=2.0)
        geo = next(
            i
            for i in integration._extract_cgp_influences(data)
            if i.influence_type == CosmicInfluenceType.GEOMAGNETIC
        )
        assert geo.description == "Geomagnetic: Kp=2.0 (unknown)" and geo.direction == "neutral"

    def test_cgp_influences_high_solar_shift(self) -> None:
        integration = CGPBabylonIntegration()
        influences = integration._extract_cgp_influences(_cgp_data(solar_flux=200.0))
        solar = next(i for i in influences if i.influence_type == CosmicInfluenceType.SOLAR)
        assert solar.frequency_shift == 0.1

    def test_babylon_influences(self) -> None:
        integration = CGPBabylonIntegration()
        influences = integration._extract_babylon_influences(
            BabylonWorldState(seismic_activity=0.8, schumann_frequency=7.83, solar_activity=0.6)
        )
        by_type = {inf.influence_type: inf for inf in influences}
        assert by_type[CosmicInfluenceType.SEISMIC].direction == "negative"  # > 0.5
        assert by_type[CosmicInfluenceType.SCHUMANN].direction == "positive"
        assert by_type[CosmicInfluenceType.SCHUMANN].amplitude_scale == 1.0  # no amplitude given
        assert CosmicInfluenceType.GALACTIC in by_type

    def test_babylon_influences_only_for_measured_quantities(self) -> None:
        """Babylon influences exist only for the quantities some source measured."""
        integration = CGPBabylonIntegration()
        assert integration._extract_babylon_influences(BabylonWorldState()) == []
        amplitude = integration._extract_babylon_influences(
            BabylonWorldState(schumann_frequency=8.0, schumann_amplitude=0.05)
        )
        assert [i.influence_type for i in amplitude] == [CosmicInfluenceType.SCHUMANN]
        assert amplitude[0].amplitude_scale == 0.1 and amplitude[0].direction == "neutral"


class TestCompositeAndWarnings:
    def test_empty_influences_returns_unchanged(self) -> None:
        integration = CGPBabylonIntegration()
        ctx = CosmicContext()
        result = integration._calculate_composite_metrics(ctx)
        assert result.overall_intensity == 0.5
        assert (result.schumann_alignment, result.geomagnetic_alignment) == (None, None)

    def test_composite_metrics_and_alignments(self) -> None:
        integration = CGPBabylonIntegration()
        ctx = CosmicContext()
        ctx.influences = [
            CosmicInfluence(CosmicInfluenceType.SCHUMANN, intensity=0.9, frequency_shift=0.05),
            CosmicInfluence(CosmicInfluenceType.LUNAR, intensity=0.8),
            CosmicInfluence(CosmicInfluenceType.PLANETARY, coherence_modifier=0.1),
            CosmicInfluence(CosmicInfluenceType.GEOMAGNETIC, intensity=0.6),
        ]
        result = integration._calculate_composite_metrics(ctx)
        assert 0.0 <= result.overall_intensity <= 1.0
        assert result.schumann_alignment is not None and result.schumann_alignment > 0.0
        assert result.lunar_alignment == 0.8
        assert result.planetary_alignment > 0.5
        assert result.geomagnetic_alignment is not None and result.geomagnetic_alignment < 1.0

    def test_warnings_generated(self) -> None:
        integration = CGPBabylonIntegration()
        ctx = CosmicContext()
        ctx.influences = [
            CosmicInfluence(CosmicInfluenceType.GEOMAGNETIC, intensity=0.7),
            CosmicInfluence(CosmicInfluenceType.SOLAR, intensity=0.9),
            CosmicInfluence(CosmicInfluenceType.SEISMIC, intensity=0.8),
        ]
        warnings = integration._generate_warnings(ctx)
        assert any("geomagnetic" in w.lower() for w in warnings)
        assert any("solar" in w.lower() for w in warnings)
        assert any("seismic" in w.lower() for w in warnings)

    def test_no_warnings_when_calm(self) -> None:
        integration = CGPBabylonIntegration()
        ctx = CosmicContext()
        ctx.influences = [CosmicInfluence(CosmicInfluenceType.GEOMAGNETIC, intensity=0.1)]
        assert integration._generate_warnings(ctx) == []


class TestWorldStateCollector:
    def test_world_state_from_measured_inputs(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The world state carries measured Kp and F10.7, and no seismic or Schumann value."""
        collector = BabylonWorldStateCollector()
        collector.world_state_url = None

        async def _fetch_json(_url: Any) -> Any:
            return {"features": []}  # no seismic features → not measured

        monkeypatch.setattr(collector, "_fetch_json", _fetch_json)
        state = asyncio.run(_world_state(collector, _cgp_data(kp_index=4.5)))
        assert state.geomagnetic_activity == _clamp(4.5 / 9.0)
        assert state.solar_activity == _clamp(180.0 / 200.0)
        assert state.seismic_activity is None and state.schumann_frequency is None
        assert state.source_flags == {"cgp_space_weather": True, "usgs_seismic": False}

    def test_world_state_without_space_weather(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Without space weather the world state has no geomagnetic or solar value."""
        collector = BabylonWorldStateCollector()
        collector.world_state_url = None

        async def _fetch_json(_url: Any) -> Any:
            """Answer the USGS request with one magnitude-4 event."""
            return {"features": [{"properties": {"mag": 4.0}}]}

        monkeypatch.setattr(collector, "_fetch_json", _fetch_json)
        data = _cgp_data()
        data.space_weather = SpaceWeatherData()
        state = asyncio.run(_world_state(collector, data))
        assert (state.geomagnetic_activity, state.solar_activity) == (None, None)
        assert state.seismic_activity is not None
        assert state.source_flags == {"cgp_space_weather": False, "usgs_seismic": True}

    def test_world_state_remote_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        collector = BabylonWorldStateCollector()
        collector.world_state_url = "https://example.test/world"

        async def _fetch_json(_url: Any) -> Any:
            return {"geomagnetic_activity": 0.9, "seismic_activity": 0.4, "solar_activity": 0.7}

        monkeypatch.setattr(collector, "_fetch_json", _fetch_json)
        state = asyncio.run(_world_state(collector, _cgp_data()))
        assert state.geomagnetic_activity == 0.9
        assert state.source_flags["babylon_world_state"] is True

    def test_world_state_remote_empty_falls_through(self, monkeypatch: pytest.MonkeyPatch) -> None:
        collector = BabylonWorldStateCollector()
        collector.world_state_url = "https://example.test/world"
        calls = []

        async def _fetch_json(url: Any) -> Any:
            calls.append(url)
            return {} if "world" in url else {"features": []}

        monkeypatch.setattr(collector, "_fetch_json", _fetch_json)
        state = asyncio.run(_world_state(collector, _cgp_data()))
        assert state.source_flags["babylon_world_state"] is False
        assert state.seismic_activity is None

    def test_usgs_seismic_index_valid(self, monkeypatch: pytest.MonkeyPatch) -> None:
        collector = BabylonWorldStateCollector()

        async def _fetch_json(_url: Any) -> Any:
            return {
                "features": [
                    {"properties": {"mag": 5.0}},
                    {"properties": {"mag": 6.5}},
                    "not_a_dict",
                    {"properties": "not_a_dict"},
                    {"properties": {"mag": None}},
                ]
            }

        monkeypatch.setattr(collector, "_fetch_json", _fetch_json)
        index = asyncio.run(collector._fetch_usgs_seismic_index())
        assert index is not None and 0.0 <= index <= 1.0

    def test_usgs_seismic_index_no_features(self, monkeypatch: pytest.MonkeyPatch) -> None:
        collector = BabylonWorldStateCollector()

        async def _fetch_json(_url: Any) -> Any:
            return {"features": "not a list"}

        monkeypatch.setattr(collector, "_fetch_json", _fetch_json)
        assert asyncio.run(collector._fetch_usgs_seismic_index()) is None

    def test_usgs_seismic_index_empty_magnitudes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        collector = BabylonWorldStateCollector()

        async def _fetch_json(_url: Any) -> Any:
            return {"features": [{"properties": {"mag": None}}]}

        monkeypatch.setattr(collector, "_fetch_json", _fetch_json)
        assert asyncio.run(collector._fetch_usgs_seismic_index()) is None

    def test_apply_remote_world_state(self) -> None:
        state = BabylonWorldState()
        BabylonWorldStateCollector._apply_remote_world_state(
            state, {"schumann_amplitude": 2.0, "schumann_frequency": 8.0}
        )
        assert state.schumann_amplitude == 2.0
        assert state.schumann_frequency == 8.0

    def test_apply_remote_world_state_takes_only_finite_numbers(self) -> None:
        """The remote world state contributes only finite, non-boolean numbers."""
        state = BabylonWorldState(geomagnetic_activity=0.3)
        BabylonWorldStateCollector._apply_remote_world_state(
            state,
            {
                "geomagnetic_activity": "high",
                "seismic_activity": True,
                "solar_activity": float("nan"),
                "schumann_frequency": None,
                "schumann_amplitude": -1.0,
            },
        )
        assert state.geomagnetic_activity == 0.3
        assert (state.seismic_activity, state.solar_activity, state.schumann_frequency) == (
            None,
            None,
            None,
        )
        assert state.schumann_amplitude == 0.0


async def _world_state(collector: Any, cgp_data: Any) -> Any:
    return await collector.get_world_state(cgp_data)


def _integration_with_stub(
    monkeypatch: Any, cgp_data: Any, seismic_payload: Any = None
) -> CGPBabylonIntegration:
    integration = CGPBabylonIntegration()

    async def _get_realtime(_dt: Any = None) -> Any:
        return cgp_data

    monkeypatch.setattr(integration.cgp_provider, "get_realtime_data", _get_realtime)
    integration.babylon.world_state_url = None

    async def _fetch_json(_url: Any) -> Any:
        return seismic_payload if seismic_payload is not None else {"features": []}

    monkeypatch.setattr(integration.babylon, "_fetch_json", _fetch_json)
    return integration


class TestAsyncContextAndModulation:
    def test_get_cosmic_context(self, monkeypatch: pytest.MonkeyPatch) -> None:
        integration = _integration_with_stub(monkeypatch, _cgp_data())
        ctx = asyncio.run(integration.get_cosmic_context())
        assert isinstance(ctx, CosmicContext)
        assert ctx.influences  # both CGP and Babylon influences present
        assert ctx.data_sources["cgp_realtime"] is True
        assert ctx.data_sources["noaa_space_weather"] is True
        assert ctx.geomagnetic_alignment is not None and ctx.schumann_alignment is None

    def test_cosmic_context_without_space_weather(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """No measurement: no geomagnetic or solar influence, null alignments and a warning."""
        data = _cgp_data()
        data.space_weather = SpaceWeatherData(unavailable={"kp": "NOAA did not answer."})
        integration = _integration_with_stub(monkeypatch, data)
        ctx = asyncio.run(integration.get_cosmic_context())
        types = {i.influence_type for i in ctx.influences}
        assert types == {CosmicInfluenceType.LUNAR, CosmicInfluenceType.PLANETARY}
        assert ctx.data_sources["noaa_space_weather"] is False
        assert ctx.geomagnetic_alignment is None and ctx.schumann_alignment is None
        assert ctx.to_dict()["alignments"]["geomagnetic"] is None
        assert ctx.warnings[-1] == (
            "Space weather unavailable (NOAA did not answer.): no geomagnetic modulation applied"
        )
        bare = _cgp_data()
        bare.space_weather = SpaceWeatherData()
        warning = asyncio.run(
            _integration_with_stub(monkeypatch, bare).get_cosmic_context()
        ).warnings[-1]
        assert warning.startswith("Space weather unavailable (No fresh measurement.)")
        modulation = asyncio.run(integration.get_ccw_modulation(base_carrier=432.0))
        assert modulation.schumann_depth == 0.5  # the configured depth, not a derived one
        assert modulation.reduce_intensity is False and modulation.enhance_grounding is False

    def test_ccw_modulation_storm_reduces_intensity(self, monkeypatch: pytest.MonkeyPatch) -> None:
        integration = _integration_with_stub(
            monkeypatch, _cgp_data(kp_index=8.0, level=SpaceWeatherLevel.SEVERE_STORM)
        )
        modulation = asyncio.run(integration.get_ccw_modulation())
        assert modulation.reduce_intensity is True
        assert modulation.cosmic_storm_warning is True

    def test_ccw_modulation_high_solar_enhances_grounding(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        integration = _integration_with_stub(monkeypatch, _cgp_data(solar_flux=200.0))
        modulation = asyncio.run(integration.get_ccw_modulation())
        assert modulation.enhance_grounding is True

    def test_ccw_modulation_quiet_long_session(self, monkeypatch: pytest.MonkeyPatch) -> None:
        integration = _integration_with_stub(
            monkeypatch,
            _cgp_data(
                phase_name="new",
                illumination=0.0,
                kp_index=0.5,
                level=SpaceWeatherLevel.QUIET,
                solar_flux=70.0,
                aspects=[],
            ),
        )
        modulation = asyncio.run(integration.get_ccw_modulation())
        assert modulation.optimal_session_duration_min in (20.0, 30.0)

    def test_get_cgp_modulation_params_delegates(self, monkeypatch: pytest.MonkeyPatch) -> None:
        integration = _integration_with_stub(monkeypatch, _cgp_data())

        async def _params(_dt: Any = None) -> Any:
            return {"cgp_intensity": 1.2}

        monkeypatch.setattr(integration.cgp_provider, "get_cgp_modulation_params", _params)
        result = asyncio.run(integration.get_cgp_modulation_params())
        assert result["cgp_intensity"] == 1.2


class TestRemoteSchumann:
    """A Schumann value from the configured world-state source is the only one that counts."""

    def test_a_reported_schumann_sets_the_depth(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A world-state Schumann reading gives an alignment and a derived depth."""
        integration = _integration_with_stub(monkeypatch, _cgp_data())
        integration.babylon.world_state_url = "https://example.test/world"

        async def _fetch_json(_url: Any) -> Any:
            return {"schumann_frequency": 7.93, "schumann_amplitude": 0.8}

        monkeypatch.setattr(integration.babylon, "_fetch_json", _fetch_json)
        context = asyncio.run(integration.get_cosmic_context())
        assert context.schumann_alignment == pytest.approx(0.8)
        modulation = asyncio.run(integration.get_ccw_modulation())
        assert modulation.schumann_depth == pytest.approx(0.3 + 0.8 * 0.4)


class TestModuleLevel:
    def test_singleton(self) -> None:
        bab._integration_instance = None
        first = get_cgp_babylon_integration()
        second = get_cgp_babylon_integration()
        assert first is second

    def test_get_cosmic_context_wrapper(self, monkeypatch: pytest.MonkeyPatch) -> None:
        integration = _integration_with_stub(monkeypatch, _cgp_data())
        monkeypatch.setattr(bab, "_integration_instance", integration)
        result = asyncio.run(bab.get_cosmic_context())
        assert "influences" in result

    def test_get_ccw_cosmic_modulation_wrapper(self, monkeypatch: pytest.MonkeyPatch) -> None:
        integration = _integration_with_stub(monkeypatch, _cgp_data())
        monkeypatch.setattr(bab, "_integration_instance", integration)
        result = asyncio.run(bab.get_ccw_cosmic_modulation())
        assert "carrier_frequency_hz" in result


class _JsonResp:
    def __init__(self, data: Any) -> None:
        self._data = data

    def raise_for_status(self) -> None:
        return None

    def json(self) -> Any:
        return self._data


class TestFetchJsonAndBands:
    def test_fetch_json_success(self, monkeypatch: pytest.MonkeyPatch) -> None:
        collector = BabylonWorldStateCollector()

        async def _get(self: object, _url: Any, **_kw: object) -> Any:
            return _JsonResp({"ok": True})

        monkeypatch.setattr(httpx.AsyncClient, "get", _get)
        assert asyncio.run(collector._fetch_json("https://x.test")) == {"ok": True}

    def test_fetch_json_non_dict_returns_empty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        collector = BabylonWorldStateCollector()

        async def _get(self: object, _url: Any, **_kw: object) -> Any:
            return _JsonResp([1, 2, 3])  # list, not dict

        monkeypatch.setattr(httpx.AsyncClient, "get", _get)
        assert asyncio.run(collector._fetch_json("https://x.test")) == {}

    def test_fetch_json_error_returns_empty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        collector = BabylonWorldStateCollector()

        async def _get(self: object, _url: Any, **_kw: object) -> Any:
            raise httpx.HTTPError("boom")

        monkeypatch.setattr(httpx.AsyncClient, "get", _get)
        assert asyncio.run(collector._fetch_json("https://x.test")) == {}

    def test_ccw_modulation_low_intensity_long_session(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        integration = CGPBabylonIntegration()

        async def _ctx(_dt: Any = None) -> Any:
            ctx = CosmicContext()
            ctx.overall_intensity = 0.2
            return ctx

        monkeypatch.setattr(integration, "get_cosmic_context", _ctx)
        modulation = asyncio.run(integration.get_ccw_modulation())
        assert modulation.optimal_session_duration_min == 30.0
