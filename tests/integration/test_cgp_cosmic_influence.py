# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGP CosmicInfluence integration tests

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from fluctara.cosmic.babylon_integration import (
    BabylonWorldState,
    CGPBabylonIntegration,
    CosmicInfluenceType,
)
from fluctara.cosmic.realtime import (
    CGPRealtimeData,
    LunarData,
    SpaceWeatherData,
    SpaceWeatherLevel,
)
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


class _Payload:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def to_dict(self) -> dict[str, Any]:
        return self._payload


class _IntegrationStub:
    async def get_cgp_modulation_params(self) -> dict[str, Any]:
        return {
            "carrier_multiplier": 1.03,
            "binaural_multiplier": 0.98,
            "lunar_envelope": 0.62,
            "harmony_score": 0.71,
            "kp_index": 2.3,
            "schumann_frequency": 7.84,
        }

    async def get_cosmic_context(self) -> _Payload:
        return _Payload(
            {
                "timestamp": "2026-04-28T12:00:00+00:00",
                "influences": [{"type": "lunar", "intensity": 0.62}],
                "overall_intensity": 0.47,
                "net_frequency_shift": 0.02,
                "net_amplitude_scale": 0.99,
                "net_coherence_modifier": 0.03,
                "alignments": {
                    "schumann": 0.98,
                    "lunar": 0.62,
                    "planetary": 0.56,
                    "geomagnetic": 0.86,
                },
                "warnings": [],
                "data_sources": {"cgp_realtime": True, "usgs_seismic": True},
                "lunar": {"phase_name": "waxing_gibbous"},
                "space_weather": {"kp_index": 2.3},
                "babylon_world_state": {"seismic_activity": 0.12},
            }
        )

    async def get_ccw_modulation(
        self,
        base_carrier: float = 432.0,
        base_binaural: float = 10.0,
    ) -> _Payload:
        return _Payload(
            {
                "carrier_frequency_hz": base_carrier + 0.02,
                "binaural_frequency_hz": base_binaural * 0.99,
                "carrier_hz": base_carrier + 0.02,
                "binaural_hz": base_binaural * 0.99,
                "base_carrier": base_carrier,
                "base_binaural": base_binaural,
                "schumann_depth": 0.69,
                "intensity_scale": 0.99,
                "coherence_target": 0.73,
                "phase_offset_deg": 18.6,
                "optimal_session_duration_min": 20.0,
                "recommended_start_delay_min": 0.0,
                "safety_flags": {
                    "reduce_intensity": False,
                    "enhance_grounding": False,
                    "cosmic_storm_warning": False,
                },
            }
        )


def _client(monkeypatch: MonkeyPatch) -> TestClient:
    import fluctara.cosmic.babylon_integration as integration_module

    monkeypatch.setattr(integration_module, "_integration_instance", _IntegrationStub())
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token('cgp_cosmic_test', _AUTH_SECRET)}"
    return client


def test_cgp_modulation_endpoint_uses_cosmic_influence_port(monkeypatch: MonkeyPatch) -> None:
    response = _client(monkeypatch).get("/api/v1/cgp/modulation")
    assert response.status_code == 200
    modulation = response.json()["modulation"]
    assert 0.5 < modulation["carrier_multiplier"] < 2.0
    assert 0.5 < modulation["binaural_multiplier"] < 2.0
    assert 0.0 <= modulation["lunar_envelope"] <= 1.0
    assert 0.0 <= modulation["harmony_score"] <= 1.0


def test_cgp_cosmic_context_endpoint_exposes_babylon_world_state(
    monkeypatch: MonkeyPatch,
) -> None:
    response = _client(monkeypatch).get("/api/v1/cgp/cosmic-context")
    assert response.status_code == 200
    context = response.json()["context"]
    assert context["lunar"]["phase_name"] == "waxing_gibbous"
    assert context["babylon_world_state"]["seismic_activity"] == 0.12
    assert context["data_sources"]["usgs_seismic"] is True


def test_cgp_ccw_modulation_respects_base_frequencies(monkeypatch: MonkeyPatch) -> None:
    response = _client(monkeypatch).get(
        "/api/v1/cgp/ccw-modulation",
        params={"base_carrier": 432.0, "base_binaural": 10.0},
    )
    assert response.status_code == 200
    modulation = response.json()["modulation"]
    assert 420.0 < modulation["carrier_hz"] < 445.0
    assert 0.5 <= modulation["binaural_hz"] <= 40.0
    assert modulation["base_carrier"] == 432.0
    assert modulation["base_binaural"] == 10.0


def test_cgp_alignments_endpoint_is_context_subset(monkeypatch: MonkeyPatch) -> None:
    response = _client(monkeypatch).get("/api/v1/cgp/alignments")
    assert response.status_code == 200
    body = response.json()
    assert body["alignments"]["schumann"] == 0.98
    assert body["overall_intensity"] == 0.47
    assert body["warnings"] == []


def test_cosmic_influence_extraction_uses_cgp_and_babylon_inputs() -> None:
    integration = CGPBabylonIntegration()
    data = CGPRealtimeData(
        lunar=LunarData(phase_name="full", illumination=100.0),
        space_weather=SpaceWeatherData(
            kp_index=6.0,
            geomagnetic_level=SpaceWeatherLevel.STORM,
            solar_flux_f10_7=180.0,
            schumann_frequency=7.86,
            schumann_amplitude=0.7,
        ),
        current_aspects=[
            {"aspect": "trine", "strength": 0.8},
            {"aspect": "square", "strength": 0.4},
        ],
    )
    world_state = BabylonWorldState(seismic_activity=0.72, solar_activity=0.8)
    influences = [
        *integration._extract_cgp_influences(data),
        *integration._extract_babylon_influences(world_state),
    ]
    by_type = {influence.influence_type: influence for influence in influences}
    assert by_type[CosmicInfluenceType.GEOMAGNETIC].direction == "negative"
    assert by_type[CosmicInfluenceType.LUNAR].coherence_modifier == 0.1
    assert by_type[CosmicInfluenceType.SEISMIC].intensity == 0.72
