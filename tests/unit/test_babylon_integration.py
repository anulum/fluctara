# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Babylon Integration
"""Exercise Babylon with real HTTP files, typed snapshots and the offline sky provider."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Callable, Iterator
from functools import partial
from http.server import HTTPServer, SimpleHTTPRequestHandler
from threading import Thread
from typing import Any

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
    get_cgp_babylon_integration,
)
from fluctara.cosmic.realtime import (
    CGPRealtimeData,
    CGPRealtimeProvider,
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
    aspects: list[dict[str, Any]] | None = None,
) -> CGPRealtimeData:
    """Build a typed sky observation with adjustable lunar and weather inputs."""
    return CGPRealtimeData(
        lunar=LunarData(phase_name=phase_name, illumination=illumination),
        space_weather=SpaceWeatherData(
            kp_index=kp_index,
            geomagnetic_level=level,
            solar_flux_f10_7=solar_flux,
        ),
        current_aspects=aspects if aspects is not None else [{"aspect": "trine"}],
    )


_Publish = Callable[[str, object], str]


@pytest.fixture(scope="module")
def publish(tmp_path_factory: pytest.TempPathFactory) -> Iterator[_Publish]:
    """Serve input files with the standard library HTTP server on an ephemeral port."""
    root = tmp_path_factory.mktemp("cosmic")
    handler = partial(SimpleHTTPRequestHandler, directory=str(root))
    with HTTPServer(("127.0.0.1", 0), handler) as server:

        def save(name: str, payload: object) -> str:
            """Publish one input file and return its loopback URL."""
            (root / name).write_text(json.dumps(payload), encoding="utf-8")
            return f"http://127.0.0.1:{server.server_port}/{name}"

        worker = Thread(target=server.serve_forever, args=(0.02,))
        worker.start()
        try:
            yield save
        finally:
            server.shutdown()
            worker.join()


@pytest.fixture
def collector(publish: _Publish) -> BabylonWorldStateCollector:
    """Use an empty local catalogue unless the case supplies other measurements."""
    source = BabylonWorldStateCollector()
    source.world_state_url = None
    source.USGS_DAY_URL = publish("events.json", {"features": []})
    return source


@pytest.fixture
def offline(collector: BabylonWorldStateCollector) -> Iterator[CGPBabylonIntegration]:
    """Run the shared integration with offline astronomy and restore its configuration."""
    from fluctara.cosmic.realtime import SpaceWeatherCollector
    from fluctara.spaceweather.provider import SpaceWeatherProvider

    settings = {"FLUCTARA_SPACEWEATHER_LIVE", "FLUCTARA_ENABLE_SKYFIELD_DOWNLOAD"}
    integration = get_cgp_babylon_integration()
    provider, source = integration.cgp_provider, integration.babylon
    saved = {key: os.environ.pop(key) for key in settings.intersection(os.environ)}
    try:
        integration.cgp_provider = CGPRealtimeProvider()
        integration.cgp_provider.space_weather = SpaceWeatherCollector(
            provider=SpaceWeatherProvider()
        )
        integration.babylon = collector
        yield integration
    finally:
        integration.cgp_provider, integration.babylon = provider, source
        os.environ.update(saved)


class TestClampAndDataclasses:
    """Check normalisation and the exported record formats."""

    def test_clamp(self) -> None:
        """Bound lunar alignment at both ends and preserve interior values."""
        session = CGPBabylonIntegration()
        for value, expected in [(1.5, 1.0), (-0.5, 0.0), (0.5, 0.5)]:
            ctx = session.context_from_snapshot(
                _cgp_data(illumination=value * 100), BabylonWorldState()
            )
            assert ctx.lunar_alignment == expected

    def test_cosmic_influence_to_dict(self) -> None:
        """Use the category label and supplied intensity in the exported contribution."""
        d = CosmicInfluence(influence_type=CosmicInfluenceType.LUNAR, intensity=0.8).to_dict()
        assert d["type"] == "lunar"
        assert d["intensity"] == 0.8

    def test_world_state_to_dict(self) -> None:
        """Retain reported seismic activity."""
        d = BabylonWorldState(seismic_activity=0.3).to_dict()
        assert d["seismic_activity"] == 0.3

    def test_cosmic_context_to_dict(self) -> None:
        """Include alignment fields and the supplied solar contribution."""
        ctx = CosmicContext()
        ctx.influences.append(CosmicInfluence(influence_type=CosmicInfluenceType.SOLAR))
        d = ctx.to_dict()
        assert "alignments" in d
        assert len(d["influences"]) == 1

    def test_modulation_to_dict(self) -> None:
        """Group the intensity flag with the session flags."""
        d = CCWCosmicModulation(reduce_intensity=True).to_dict()
        assert d["safety_flags"]["reduce_intensity"] is True


class TestInfluenceExtractors:
    """Check each contribution through the combined snapshot."""

    def test_cgp_influences_storm_full_moon(self) -> None:
        """Resolve a storm, a full moon and a majority of trines independently."""
        integration = CGPBabylonIntegration()
        influences = integration.context_from_snapshot(
            _cgp_data(aspects=[{"aspect": "trine"}, {"aspect": "trine"}, {"aspect": "square"}]),
            BabylonWorldState(),
        ).influences
        by_type = {inf.influence_type: inf for inf in influences}
        assert by_type[CosmicInfluenceType.LUNAR].direction == "positive"  # full moon
        assert by_type[CosmicInfluenceType.GEOMAGNETIC].direction == "negative"  # storm
        assert by_type[CosmicInfluenceType.PLANETARY].direction == "positive"  # trines > squares

    def test_cgp_influences_quiet_new_moon_square_dominant(self) -> None:
        """Distinguish square dominance from quiet weather and a new moon."""
        integration = CGPBabylonIntegration()
        influences = integration.context_from_snapshot(
            _cgp_data(
                phase_name="new",
                illumination=0.0,
                kp_index=1.0,
                level=SpaceWeatherLevel.QUIET,
                solar_flux=80.0,
                aspects=[{"aspect": "square"}, {"aspect": "square"}, {"aspect": "trine"}],
            ),
            BabylonWorldState(),
        ).influences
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
        types = {
            inf.influence_type
            for inf in integration.context_from_snapshot(data, BabylonWorldState()).influences
        }
        assert types == {CosmicInfluenceType.LUNAR, CosmicInfluenceType.PLANETARY}

    def test_cgp_influence_of_a_kp_without_a_level(self) -> None:
        """A Kp without a level is described as unknown and is not a storm."""
        integration = CGPBabylonIntegration()
        data = _cgp_data()
        data.space_weather = SpaceWeatherData(kp_index=2.0)
        geo = next(
            i
            for i in integration.context_from_snapshot(data, BabylonWorldState()).influences
            if i.influence_type == CosmicInfluenceType.GEOMAGNETIC
        )
        assert geo.description == "Geomagnetic: Kp=2.0 (unknown)" and geo.direction == "neutral"

    def test_cgp_influences_high_solar_shift(self) -> None:
        """Increase the frequency shift for high solar flux."""
        integration = CGPBabylonIntegration()
        influences = integration.context_from_snapshot(
            _cgp_data(solar_flux=200.0), BabylonWorldState()
        ).influences
        solar = next(i for i in influences if i.influence_type == CosmicInfluenceType.SOLAR)
        assert solar.frequency_shift == 0.1

    def test_babylon_influences(self) -> None:
        """Combine seismic, resonance and solar inputs without assuming an amplitude."""
        integration = CGPBabylonIntegration()
        influences = integration.context_from_snapshot(
            CGPRealtimeData(),
            BabylonWorldState(seismic_activity=0.8, schumann_frequency=7.83, solar_activity=0.6),
        ).influences
        by_type = {inf.influence_type: inf for inf in influences}
        assert by_type[CosmicInfluenceType.SEISMIC].direction == "negative"  # > 0.5
        assert by_type[CosmicInfluenceType.SCHUMANN].direction == "positive"
        assert by_type[CosmicInfluenceType.SCHUMANN].amplitude_scale == 1.0  # no amplitude given
        assert CosmicInfluenceType.GALACTIC in by_type

    def test_babylon_influences_only_for_measured_quantities(self) -> None:
        """Babylon influences exist only for the quantities some source measured."""
        integration = CGPBabylonIntegration()
        assert {
            i.influence_type
            for i in integration.context_from_snapshot(
                CGPRealtimeData(), BabylonWorldState()
            ).influences
        } == {CosmicInfluenceType.LUNAR, CosmicInfluenceType.PLANETARY}
        amplitude = integration.context_from_snapshot(
            CGPRealtimeData(), BabylonWorldState(schumann_frequency=8.0, schumann_amplitude=0.05)
        ).influences
        (reading,) = [i for i in amplitude if i.influence_type == CosmicInfluenceType.SCHUMANN]
        assert reading.amplitude_scale == 0.1 and reading.direction == "neutral"


class TestCompositeAndWarnings:
    """Verify the weighted context and its threshold warnings."""

    def test_empty_influences_returns_unchanged(self) -> None:
        """Leave an empty selection neutral with no measured alignments."""
        integration = CGPBabylonIntegration()
        ctx = CosmicContext()
        result = integration.context_from_influences(ctx.influences, ctx.timestamp)
        assert result.overall_intensity == 0.5
        assert (result.schumann_alignment, result.geomagnetic_alignment) == (None, None)

    def test_composite_metrics_and_alignments(self) -> None:
        """Derive four alignments from the selected contributions."""
        integration = CGPBabylonIntegration()
        ctx = CosmicContext()
        ctx.influences = [
            CosmicInfluence(CosmicInfluenceType.SCHUMANN, intensity=0.9, frequency_shift=0.05),
            CosmicInfluence(CosmicInfluenceType.LUNAR, intensity=0.8),
            CosmicInfluence(CosmicInfluenceType.PLANETARY, coherence_modifier=0.1),
            CosmicInfluence(CosmicInfluenceType.GEOMAGNETIC, intensity=0.6),
        ]
        result = integration.context_from_influences(ctx.influences, ctx.timestamp)
        assert 0.0 <= result.overall_intensity <= 1.0
        assert result.schumann_alignment is not None and result.schumann_alignment > 0.0
        assert result.lunar_alignment == 0.8
        assert result.planetary_alignment > 0.5
        assert result.geomagnetic_alignment is not None and result.geomagnetic_alignment < 1.0

    def test_warnings_generated(self) -> None:
        """Report all three elevated inputs in a single context."""
        integration = CGPBabylonIntegration()
        ctx = CosmicContext()
        ctx.influences = [
            CosmicInfluence(CosmicInfluenceType.GEOMAGNETIC, intensity=0.7),
            CosmicInfluence(CosmicInfluenceType.SOLAR, intensity=0.9),
            CosmicInfluence(CosmicInfluenceType.SEISMIC, intensity=0.8),
        ]
        warnings = integration.context_from_influences(ctx.influences, ctx.timestamp).warnings
        assert any("geomagnetic" in w.lower() for w in warnings)
        assert any("solar" in w.lower() for w in warnings)
        assert any("seismic" in w.lower() for w in warnings)

    def test_no_warnings_when_calm(self) -> None:
        """Produce no warnings for low geomagnetic activity."""
        integration = CGPBabylonIntegration()
        ctx = CosmicContext()
        ctx.influences = [CosmicInfluence(CosmicInfluenceType.GEOMAGNETIC, intensity=0.1)]
        assert integration.context_from_influences(ctx.influences, ctx.timestamp).warnings == []


class TestWorldStateCollector:
    """Read primary and fallback feeds over real HTTP."""

    def test_world_state_from_measured_inputs(self, collector: BabylonWorldStateCollector) -> None:
        """Normalise Kp and flux without inventing a seismic or resonance reading."""
        state = asyncio.run(collector.get_world_state(_cgp_data(kp_index=4.5)))
        assert state.geomagnetic_activity == 0.5 and state.solar_activity == 0.9
        assert state.seismic_activity is None and state.schumann_frequency is None
        assert state.source_flags == {"cgp_space_weather": True, "usgs_seismic": False}

    def test_world_state_without_space_weather(
        self, collector: BabylonWorldStateCollector, publish: _Publish
    ) -> None:
        """Allow seismic data independently of space weather."""
        collector.USGS_DAY_URL = publish("one.json", {"features": [{"properties": {"mag": 4}}]})
        state = asyncio.run(collector.get_world_state(CGPRealtimeData()))
        assert state.geomagnetic_activity is state.solar_activity is None
        assert state.seismic_activity == 0.364
        assert state.source_flags == {"cgp_space_weather": False, "usgs_seismic": True}

    def test_world_state_remote_override(
        self, collector: BabylonWorldStateCollector, publish: _Publish
    ) -> None:
        """Use the configured readings in preference to the fallback."""
        collector.world_state_url = publish(
            "override.json",
            {"geomagnetic_activity": 0.9, "seismic_activity": 0.4, "solar_activity": 0.7},
        )
        state = asyncio.run(collector.get_world_state(_cgp_data()))
        assert (state.geomagnetic_activity, state.seismic_activity, state.solar_activity) == (
            0.9,
            0.4,
            0.7,
        )
        assert state.source_flags == {"cgp_space_weather": True, "babylon_world_state": True}

    def test_world_state_remote_empty_falls_through(
        self, collector: BabylonWorldStateCollector, publish: _Publish
    ) -> None:
        """Read the seismic catalogue after an empty world-state response."""
        collector.world_state_url = publish("empty.json", {})
        state = asyncio.run(collector.get_world_state(_cgp_data()))
        assert state.source_flags["babylon_world_state"] is False
        assert state.source_flags["usgs_seismic"] is False
        assert state.seismic_activity is None

    def test_usgs_seismic_index_valid(
        self, collector: BabylonWorldStateCollector, publish: _Publish
    ) -> None:
        """Count only finite magnitudes when a feed mixes usable and malformed entries."""
        features: list[object] = [
            {"properties": {"mag": m}} for m in (5, 6.5, 4, True, None, 10**400)
        ]
        features.extend(["not a feature", {"properties": "invalid"}])
        collector.USGS_DAY_URL = publish("mixed.json", {"features": features})
        state = asyncio.run(collector.get_world_state(CGPRealtimeData()))
        assert state.seismic_activity == 0.606

    def test_usgs_seismic_index_no_features(
        self, collector: BabylonWorldStateCollector, publish: _Publish
    ) -> None:
        """Reject a catalogue with a non-list feature field."""
        collector.USGS_DAY_URL = publish("bad.json", {"features": "invalid"})
        assert asyncio.run(collector.get_world_state(CGPRealtimeData())).seismic_activity is None

    @pytest.mark.parametrize(
        "value", [None, True, False, "4.1", float("inf"), float("nan"), 10**400]
    )
    def test_usgs_seismic_index_empty_magnitudes(
        self, collector: BabylonWorldStateCollector, publish: _Publish, value: object
    ) -> None:
        """Do not count invalid magnitudes as measurements."""
        collector.USGS_DAY_URL = publish(
            "invalid.json", {"features": [{"properties": {"mag": value}}]}
        )
        state = asyncio.run(collector.get_world_state(CGPRealtimeData()))
        assert state.seismic_activity is None and not state.source_flags["usgs_seismic"]

    def test_apply_remote_world_state(
        self, collector: BabylonWorldStateCollector, publish: _Publish
    ) -> None:
        """Preserve a source's measured frequency and amplitude."""
        collector.world_state_url = publish(
            "resonance.json", {"schumann_amplitude": 2.0, "schumann_frequency": 8.0}
        )
        state = asyncio.run(collector.get_world_state(CGPRealtimeData()))
        assert state.schumann_amplitude == 2 and state.schumann_frequency == 8

    def test_apply_remote_world_state_takes_only_finite_numbers(
        self, collector: BabylonWorldStateCollector, publish: _Publish
    ) -> None:
        """Ignore invalid overrides and bound negative amplitude at zero."""
        collector.world_state_url = publish(
            "partial.json",
            {
                "geomagnetic_activity": "high",
                "seismic_activity": True,
                "solar_activity": float("nan"),
                "schumann_frequency": None,
                "schumann_amplitude": -1,
            },
        )
        state = asyncio.run(collector.get_world_state(_cgp_data(kp_index=2.7, solar_flux=None)))
        assert state.geomagnetic_activity == pytest.approx(0.3)
        assert state.seismic_activity is state.solar_activity is state.schumann_frequency is None
        assert state.schumann_amplitude == 0


class TestAsyncContextAndModulation:
    """Compare captured inputs and real provider observations."""

    def test_get_cosmic_context(self) -> None:
        """Preserve the observation time and combine contributions from both sources."""
        data = _cgp_data()
        ctx = CGPBabylonIntegration().context_from_snapshot(
            data, BabylonWorldState(seismic_activity=0.7)
        )
        assert ctx.timestamp == data.timestamp
        assert ctx.data_sources["cgp_realtime"] and ctx.data_sources["noaa_space_weather"]
        assert ctx.geomagnetic_alignment is not None and ctx.schumann_alignment is None
        assert CosmicInfluenceType.SEISMIC in {i.influence_type for i in ctx.influences}

    def test_cosmic_context_without_space_weather(self) -> None:
        """Preserve the outage reason and neutral settings without measurements."""
        integration = CGPBabylonIntegration()
        data = CGPRealtimeData(
            space_weather=SpaceWeatherData(unavailable={"kp": "NOAA did not answer."})
        )
        ctx = integration.context_from_snapshot(data, BabylonWorldState())
        assert {i.influence_type for i in ctx.influences} == {
            CosmicInfluenceType.LUNAR,
            CosmicInfluenceType.PLANETARY,
        }
        assert not ctx.data_sources["noaa_space_weather"]
        assert ctx.geomagnetic_alignment is ctx.schumann_alignment is None
        assert ctx.to_dict()["alignments"]["geomagnetic"] is None
        assert (
            ctx.warnings[-1]
            == "Space weather unavailable (NOAA did not answer.): no geomagnetic modulation applied"
        )
        bare = integration.context_from_snapshot(CGPRealtimeData(), BabylonWorldState())
        assert bare.warnings[-1].startswith("Space weather unavailable (No fresh measurement.)")
        modulation = integration.modulation_from_context(ctx)
        assert modulation.schumann_depth == 0.5
        assert not modulation.reduce_intensity and not modulation.enhance_grounding

    def test_ccw_modulation_storm_reduces_intensity(self) -> None:
        """Apply the severe storm flag and highest intensity band."""
        integration = CGPBabylonIntegration()
        data = _cgp_data(kp_index=8, level=SpaceWeatherLevel.SEVERE_STORM)
        result = integration.modulation_from_context(
            integration.context_from_snapshot(data, BabylonWorldState())
        )
        assert result.reduce_intensity and result.cosmic_storm_warning
        assert result.optimal_session_duration_min == 15

    def test_ccw_modulation_high_solar_enhances_grounding(self) -> None:
        """Set the high-flux flag for the captured observation."""
        integration = CGPBabylonIntegration()
        ctx = integration.context_from_snapshot(_cgp_data(solar_flux=200), BabylonWorldState())
        assert integration.modulation_from_context(ctx).enhance_grounding

    def test_ccw_modulation_quiet_long_session(self) -> None:
        """Select the low band for a quiet new moon with no aspects."""
        integration = CGPBabylonIntegration()
        data = _cgp_data(
            phase_name="new",
            illumination=0,
            kp_index=0.5,
            level=SpaceWeatherLevel.QUIET,
            solar_flux=70,
            aspects=[],
        )
        ctx = integration.context_from_snapshot(data, BabylonWorldState())
        assert integration.modulation_from_context(ctx).optimal_session_duration_min == 30

    def test_get_cgp_modulation_params_delegates(self, offline: CGPBabylonIntegration) -> None:
        """Compare the real provider and integration at the same sky time."""
        dt = CGPRealtimeData().timestamp
        result = asyncio.run(offline.get_cgp_modulation_params(dt))
        assert result == asyncio.run(offline.cgp_provider.get_cgp_modulation_params(dt))
        assert result["space_weather_modulation"] == 1.0


class TestRemoteSchumann:
    """Connect a supplied resonance reading to the derived session settings."""

    def test_a_reported_schumann_sets_the_depth(
        self, offline: CGPBabylonIntegration, publish: _Publish
    ) -> None:
        """Derive the depth from the reported frequency offset."""
        offline.babylon.world_state_url = publish(
            "world.json", {"schumann_frequency": 7.93, "schumann_amplitude": 0.8}
        )
        context = asyncio.run(offline.get_cosmic_context())
        assert context.schumann_alignment == pytest.approx(0.8)
        modulation = asyncio.run(offline.get_ccw_modulation())
        assert modulation.schumann_depth == pytest.approx(0.3 + 0.8 * 0.4)
        assert modulation == offline.modulation_from_context(context)


class TestModuleLevel:
    """Verify the shared entry points against real observations."""

    def test_singleton(self) -> None:
        """Reuse the same integration for consecutive calls."""
        first = get_cgp_babylon_integration()
        assert first is get_cgp_babylon_integration()

    def test_get_cosmic_context_wrapper(self, offline: CGPBabylonIntegration) -> None:
        """Expose the offline sky without claiming NOAA coverage."""
        result = asyncio.run(bab.get_cosmic_context())
        assert result["influences"]
        assert result["data_sources"]["noaa_space_weather"] is False
        assert (
            result["timestamp"]
            == asyncio.run(offline.cgp_provider.get_realtime_data()).timestamp.isoformat()
        )

    def test_get_ccw_cosmic_modulation_wrapper(self, offline: CGPBabylonIntegration) -> None:
        """Keep custom base frequencies through the public dictionary interface."""
        result = asyncio.run(bab.get_ccw_cosmic_modulation(440, 8))
        assert result["carrier_frequency_hz"] == result["carrier_hz"] == 440
        assert result["base_binaural"] == 8
        assert (
            result
            == asyncio.run(offline.get_ccw_modulation(base_carrier=440, base_binaural=8)).to_dict()
        )


class TestFetchJsonAndBands:
    """Exercise HTTP failure handling and duration boundaries."""

    def test_fetch_json_success(
        self, collector: BabylonWorldStateCollector, publish: _Publish
    ) -> None:
        """Read an object through the configured endpoint."""
        collector.world_state_url = publish("read.json", {"seismic_activity": 0.7})
        assert asyncio.run(collector.get_world_state(CGPRealtimeData())).seismic_activity == 0.7

    def test_fetch_json_non_dict_returns_empty(
        self, collector: BabylonWorldStateCollector, publish: _Publish
    ) -> None:
        """Use the fallback catalogue when the primary response is a list."""
        collector.world_state_url = publish("array.json", [1, 2, 3])
        state = asyncio.run(collector.get_world_state(CGPRealtimeData()))
        assert not state.source_flags["babylon_world_state"] and state.seismic_activity is None

    def test_fetch_json_error_returns_empty(self, collector: BabylonWorldStateCollector) -> None:
        """A real HTTP 404 on the primary source allows the fallback to run."""
        collector.world_state_url = collector.USGS_DAY_URL + "/missing"
        state = asyncio.run(collector.get_world_state(CGPRealtimeData()))
        assert not state.source_flags["babylon_world_state"]
        assert "usgs_seismic" in state.source_flags

    @pytest.mark.parametrize(
        ("intensity", "duration"), [(0.2, 30), (0.3, 20), (0.7, 20), (0.71, 15)]
    )
    def test_ccw_modulation_low_intensity_long_session(
        self, intensity: float, duration: int
    ) -> None:
        """Keep both threshold values in the middle band."""
        result = CGPBabylonIntegration.modulation_from_context(
            CosmicContext(overall_intensity=intensity)
        )
        assert result.optimal_session_duration_min == duration
