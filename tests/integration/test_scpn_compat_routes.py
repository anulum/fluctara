# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCPN Bridge Compat Routes Tests
"""Integration tests for the 4 /api/v3/scpn/* compat routes."""

from __future__ import annotations

import math

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.scpncompat as scpn_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    scpn_module._live_engines.clear()
    scpn_module._live_engine_source = None
    scpn_module._states.clear()


def _expected_state_keys() -> set[str]:
    return {
        "time",
        "phases",
        "R_global",
        "is_theurgic",
        "audio_params",
        "layer_coherences",
    }


class TestInit:
    def test_init_default_returns_envelope(self, client: TestClient) -> None:
        r = client.post("/api/v3/scpn/init", json={})
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is True
        state = body["state"]
        assert set(state.keys()) == _expected_state_keys()
        assert state["time"] == 0.0
        assert len(state["phases"]) == 16
        assert len(state["layer_coherences"]) == 16
        assert 0.0 <= state["R_global"] <= 1.0

    def test_init_custom_params(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/scpn/init",
            json={"dt": 0.02, "field_pressure": 0.5, "noise_amplitude": 0.1},
        )
        assert r.status_code == 200
        assert scpn_module._states["test_user"]["dt"] == 0.02
        assert scpn_module._states["test_user"]["field_pressure"] == 0.5
        assert scpn_module._states["test_user"]["noise_amplitude"] == 0.1

    def test_init_with_initial_phases(self, client: TestClient) -> None:
        phases = [round(i * 0.1, 6) for i in range(16)]
        r = client.post("/api/v3/scpn/init", json={"initial_phases": phases})
        assert r.status_code == 200
        assert r.json()["state"]["phases"] == phases

    def test_init_wrong_phase_count(self, client: TestClient) -> None:
        r = client.post("/api/v3/scpn/init", json={"initial_phases": [0.1, 0.2]})
        assert r.status_code == 400
        assert "16 values" in r.json()["detail"]

    def test_init_invalid_dt(self, client: TestClient) -> None:
        r = client.post("/api/v3/scpn/init", json={"dt": 0.0})
        assert r.status_code == 422

    def test_init_dt_too_large(self, client: TestClient) -> None:
        r = client.post("/api/v3/scpn/init", json={"dt": 1.0})
        assert r.status_code == 422


class TestEvolve:
    def test_evolve_advances_step_count(self, client: TestClient) -> None:
        client.post("/api/v3/scpn/init", json={})
        r = client.post("/api/v3/scpn/evolve", json={"n_steps": 50})
        assert r.status_code == 200
        body = r.json()
        assert set(body.keys()) == _expected_state_keys()
        assert body["time"] > 0.0
        assert scpn_module._states["test_user"]["step_count"] == 50

    def test_evolve_method_rk4(self, client: TestClient) -> None:
        r = client.post("/api/v3/scpn/evolve", json={"n_steps": 10, "method": "rk4"})
        assert r.status_code == 200

    def test_evolve_method_euler(self, client: TestClient) -> None:
        r = client.post("/api/v3/scpn/evolve", json={"n_steps": 10, "method": "euler"})
        assert r.status_code == 200

    def test_evolve_method_invalid(self, client: TestClient) -> None:
        r = client.post("/api/v3/scpn/evolve", json={"n_steps": 10, "method": "midpoint"})
        assert r.status_code == 422

    def test_evolve_too_many_steps(self, client: TestClient) -> None:
        r = client.post("/api/v3/scpn/evolve", json={"n_steps": 100000})
        assert r.status_code == 422

    def test_evolve_zero_steps(self, client: TestClient) -> None:
        r = client.post("/api/v3/scpn/evolve", json={"n_steps": 0})
        assert r.status_code == 422

    def test_evolve_progresses_phases(self, client: TestClient) -> None:
        client.post("/api/v3/scpn/init", json={})
        before = client.get("/api/v3/scpn/state").json()["phases"]
        client.post("/api/v3/scpn/evolve", json={"n_steps": 100})
        after = client.get("/api/v3/scpn/state").json()["phases"]
        assert before != after

    def test_evolve_audio_params_shape(self, client: TestClient) -> None:
        body = client.post("/api/v3/scpn/evolve", json={"n_steps": 10}).json()
        audio = body["audio_params"]
        assert {
            "entrainment_intensity",
            "beat_hz",
            "pulse_hz",
            "brainwave_band",
            "binaural_beat_hz",
            "isochronic_pulse_hz",
            "master_intensity",
            "spatial_angle_deg",
            "preset",
            "theurgic_mode",
        } <= set(audio.keys())
        assert audio["beat_hz"] == audio["binaural_beat_hz"]
        assert audio["pulse_hz"] == audio["isochronic_pulse_hz"]
        assert audio["entrainment_intensity"] == audio["master_intensity"]
        assert audio["preset"] in {"deep_focus", "relaxed"}

    def test_audio_pulse_uses_layer_four_coherence_contract(self, client: TestClient) -> None:
        client.post("/api/v3/scpn/init", json={"initial_phases": [0.0] * 16})
        audio = client.get("/api/v3/scpn/state").json()["audio_params"]

        assert audio["R_global"] == 1.0
        assert audio["entrainment_intensity"] == 1.0
        assert audio["beat_hz"] == 40.0
        assert audio["pulse_hz"] == 20.0
        assert audio["brainwave_band"] == "gamma"

    def test_evolve_uses_live_engine_when_scpn_codebase_is_configured(
        self,
        client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        class FakeLiveEngine:
            def __init__(self) -> None:
                self.initialise_calls: list[dict[str, object]] = []
                self.evolve_calls: list[dict[str, object]] = []

            def initialise(
                self,
                *,
                dt: float,
                field_pressure: float,
                noise_amplitude: float,
                initial_phases: list[float] | None,
            ) -> dict[str, object]:
                self.initialise_calls.append(
                    {
                        "dt": dt,
                        "field_pressure": field_pressure,
                        "noise_amplitude": noise_amplitude,
                        "initial_phases": initial_phases,
                    }
                )
                return self.get_state()

            def evolve(self, *, n_steps: int, method: str) -> dict[str, object]:
                self.evolve_calls.append({"n_steps": n_steps, "method": method})
                return {
                    "time": 1.0,
                    "phases": [0.25] * 16,
                    "R_global": 0.42,
                    "is_theurgic": False,
                    "audio_params": {
                        "R_global": 0.42,
                        "entrainment_intensity": 0.42,
                        "beat_hz": 12.5,
                        "pulse_hz": 10.5,
                        "brainwave_band": "beta",
                    },
                    "layer_coherences": [0.5] * 16,
                }

            def get_state(self) -> dict[str, object]:
                return {
                    "time": 0.0,
                    "phases": [0.0] * 16,
                    "R_global": 1.0,
                    "is_theurgic": True,
                    "audio_params": {
                        "R_global": 1.0,
                        "entrainment_intensity": 1.0,
                        "beat_hz": 40.0,
                        "pulse_hz": 20.0,
                        "brainwave_band": "gamma",
                    },
                    "layer_coherences": [1.0] * 16,
                }

        alice_headers = {"Authorization": f"Bearer {create_token('erase_alice', _AUTH_SECRET)}"}
        bob_headers = {"Authorization": f"Bearer {create_token('erase_bob', _AUTH_SECRET)}"}
        assert client.post("/api/v3/scpn/init", json={}, headers=alice_headers).status_code == 200
        assert client.post("/api/v3/scpn/init", json={}, headers=bob_headers).status_code == 200

        fake_engine = FakeLiveEngine()
        engines: dict[int, FakeLiveEngine] = {}

        def _load_engine(path: str) -> FakeLiveEngine:
            del path
            if not engines:
                engines[0] = fake_engine
                return fake_engine
            extra = FakeLiveEngine()
            engines[len(engines)] = extra
            return extra

        monkeypatch.setenv("SCPN_CODEBASE_PATH", "/tmp/scpn-codebase")
        monkeypatch.setattr(
            scpn_module,
            "load_scpn_solver_adapter",
            _load_engine,
            raising=False,
        )

        init_response = client.post(
            "/api/v3/scpn/init",
            json={"dt": 0.02, "field_pressure": 0.3, "noise_amplitude": 0.0},
        )
        evolve_response = client.post(
            "/api/v3/scpn/evolve",
            json={"n_steps": 7, "method": "euler"},
        )

        assert init_response.status_code == 200
        assert evolve_response.status_code == 200
        assert fake_engine.initialise_calls == [
            {
                "dt": 0.02,
                "field_pressure": 0.3,
                "noise_amplitude": 0.0,
                "initial_phases": None,
            }
        ]
        assert fake_engine.evolve_calls == [{"n_steps": 7, "method": "euler"}]
        assert evolve_response.json()["R_global"] == 0.42
        assert evolve_response.json()["audio_params"]["beat_hz"] == 12.5

        assert client.post("/api/v3/scpn/init", json={}, headers=alice_headers).status_code == 200
        assert client.post("/api/v3/scpn/init", json={}, headers=bob_headers).status_code == 200
        assert scpn_module.erase_user_data("erase_alice") == 2
        assert "erase_alice" not in scpn_module._states
        assert "erase_alice" not in scpn_module._live_engines
        assert "erase_bob" in scpn_module._states
        assert "erase_bob" in scpn_module._live_engines
        assert scpn_module.erase_user_data("erase_alice") == 0


class TestStep:
    def test_step_alias_for_evolve(self, client: TestClient) -> None:
        client.post("/api/v3/scpn/init", json={})
        r = client.post("/api/v3/scpn/step", json={"n_steps": 25})
        assert r.status_code == 200
        assert scpn_module._states["test_user"]["step_count"] == 25


class TestState:
    def test_state_after_init(self, client: TestClient) -> None:
        client.post("/api/v3/scpn/init", json={})
        r = client.get("/api/v3/scpn/state")
        assert r.status_code == 200
        body = r.json()
        assert body["time"] == 0.0
        assert len(body["phases"]) == 16

    def test_state_idempotent(self, client: TestClient) -> None:
        client.post("/api/v3/scpn/init", json={})
        client.post("/api/v3/scpn/evolve", json={"n_steps": 5})
        a = client.get("/api/v3/scpn/state").json()
        b = client.get("/api/v3/scpn/state").json()
        assert a == b

    def test_state_theurgic_mode_threshold(self, client: TestClient) -> None:
        # Force phases to perfect alignment → R_global = 1.0
        client.post(
            "/api/v3/scpn/init",
            json={"initial_phases": [0.0] * 16},
        )
        body = client.get("/api/v3/scpn/state").json()
        assert body["R_global"] == 1.0
        assert body["is_theurgic"] is True

    def test_state_low_coherence(self, client: TestClient) -> None:
        # Phases evenly spaced around the circle → R_global ≈ 0
        spaced = [round(2.0 * math.pi * i / 16, 6) for i in range(16)]
        client.post("/api/v3/scpn/init", json={"initial_phases": spaced})
        body = client.get("/api/v3/scpn/state").json()
        assert body["R_global"] < 0.1
        assert body["is_theurgic"] is False


class TestBrainwaveBands:
    """Cover the alpha/beta branches of the audio brainwave-band mapping.

    beat_hz = 0.5 + R_global * 39.5; the band is derived from beat_hz. Splitting
    the 16 phases between 0 and π sets R_global = |2k - 16| / 16 for k aligned
    phases, so a chosen k lands beat_hz in a target band.
    """

    def test_alpha_band(self, client: TestClient) -> None:
        # 10 phases at 0, 6 at π → R_global = 0.25 → beat_hz = 10.375 (alpha)
        phases = [0.0] * 10 + [math.pi] * 6
        client.post("/api/v3/scpn/init", json={"initial_phases": phases})
        audio = client.get("/api/v3/scpn/state").json()["audio_params"]
        assert audio["R_global"] == 0.25
        assert audio["brainwave_band"] == "alpha"

    def test_beta_band(self, client: TestClient) -> None:
        # 12 phases at 0, 4 at π → R_global = 0.5 → beat_hz = 20.25 (beta)
        phases = [0.0] * 12 + [math.pi] * 4
        client.post("/api/v3/scpn/init", json={"initial_phases": phases})
        audio = client.get("/api/v3/scpn/state").json()["audio_params"]
        assert audio["R_global"] == 0.5
        assert audio["brainwave_band"] == "beta"
