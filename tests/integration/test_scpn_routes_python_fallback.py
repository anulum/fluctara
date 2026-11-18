# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCPN Python Fallback Routes Tests
"""Integration tests for /api/v1/scpn routes backed by the Python live engine."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.scpn as scpn_module
from fluctara.platform.auth import create_token
from fluctara.scpn.solver_adapter import SCPN_ENGINE_UNAVAILABLE
from fluctara.server import _AUTH_SECRET, create_app


class FakePythonLiveEngine:
    def __init__(self) -> None:
        self.dt = 0.01
        self.field_pressure = 0.1
        self.noise_amplitude = 0.05
        self.step_count = 0
        self.state = self._state(time=0.0, phase=0.0, r_global=1.0)

    def initialise(
        self,
        *,
        dt: float,
        field_pressure: float,
        noise_amplitude: float,
        initial_phases: list[float] | None,
    ) -> dict[str, Any]:
        self.dt = dt
        self.field_pressure = field_pressure
        self.noise_amplitude = noise_amplitude
        self.step_count = 0
        phase = initial_phases[0] if initial_phases else 0.0
        self.state = self._state(time=0.0, phase=phase, r_global=1.0)
        return self.state

    def evolve(self, *, n_steps: int, method: str) -> dict[str, Any]:
        self.step_count += n_steps
        self.state = self._state(
            time=round(self.step_count * self.dt, 4),
            phase=0.25,
            r_global=0.42,
        )
        self.state["audio_params"]["method"] = method
        return self.state

    def get_state(self) -> dict[str, Any]:
        return self.state

    def _state(self, *, time: float, phase: float, r_global: float) -> dict[str, Any]:
        return {
            "time": time,
            "phases": [phase] * 16,
            "R_global": r_global,
            "is_theurgic": r_global >= 0.95,
            "audio_params": {
                "entrainment_intensity": r_global,
                "beat_hz": 12.5,
                "pulse_hz": 10.5,
                "brainwave_band": "beta",
            },
            "layer_coherences": [0.5] * 16,
        }


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    scpn_module._bridge = None
    scpn_module._bridge_source = None
    fake_engine = FakePythonLiveEngine()
    monkeypatch.setattr(scpn_module, "_HAS_RUST", False)
    monkeypatch.setenv("SCPN_CODEBASE_PATH", "/tmp/scpn-codebase")
    monkeypatch.setattr(
        scpn_module,
        "load_scpn_solver_adapter",
        lambda path: fake_engine,
    )
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('scpn-python-test', _AUTH_SECRET)}"
    return c


def test_v1_scpn_init_uses_python_live_engine_when_rust_is_unavailable(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/scpn/init",
        params={"dt": 0.02, "field_pressure": 0.3, "noise_amplitude": 0.0},
    )

    assert response.status_code == 200
    assert response.json() == {
        "status": "initialized",
        "has_rust": False,
        "backend": "python-scpn-codebase",
    }


def test_v1_scpn_step_state_audio_use_python_live_engine(client: TestClient) -> None:
    client.post("/api/v1/scpn/init", params={"dt": 0.02})

    step = client.post("/api/v1/scpn/step", params={"n_steps": 5}).json()
    state = client.get("/api/v1/scpn/state").json()
    audio = client.get("/api/v1/scpn/audio").json()

    assert step["snapshot"] == {
        "theta": [0.25] * 16,
        "t": 0.1,
        "r_global": 0.42,
        "step_count": 5,
    }
    assert step["audio_mapping"]["method"] == "rk4"
    assert state["theta"] == [0.25] * 16
    assert state["r_global"] == 0.42
    assert state["step_count"] == 5
    assert audio["beat_hz"] == 12.5


def test_v1_scpn_sec_reports_unavailable_for_python_live_engine(client: TestClient) -> None:
    client.post("/api/v1/scpn/init")

    response = client.get("/api/v1/scpn/sec")

    assert response.status_code == 501
    assert response.json()["detail"] == "SEC not available for Python SCPN live engine"


def _capture(logger_name: str, monkeypatch: pytest.MonkeyPatch, caplog: Any) -> None:
    # create_app() reconfigures the root handlers, so capture on the route's own logger.
    route_logger = logging.getLogger(logger_name)
    monkeypatch.setattr(route_logger, "handlers", [*route_logger.handlers, caplog.handler])
    caplog.set_level(logging.WARNING, logger=logger_name)


def test_v1_scpn_without_rust_or_python_codebase_returns_503(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    scpn_module._bridge = None
    scpn_module._bridge_source = None
    monkeypatch.setattr(scpn_module, "_HAS_RUST", False)
    monkeypatch.delenv("SCPN_CODEBASE_PATH", raising=False)
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('scpn-python-test', _AUTH_SECRET)}"

    _capture("fluctara.api.v1.scpn", monkeypatch, caplog)
    response = c.get("/api/v1/scpn/state")

    # The build step and the setting name are operator facts: logged, never shown.
    assert (response.status_code, response.json()) == (
        503,
        {"detail": "The SCPN engine is unavailable right now. Please try again later."},
    )
    assert "set SCPN_CODEBASE_PATH" in caplog.text
    assert "SCPN_CODEBASE_PATH" not in response.text


def test_v1_scpn_reset_reinitialises_python_live_engine(client: TestClient) -> None:
    client.post("/api/v1/scpn/init", params={"dt": 0.02})
    client.post("/api/v1/scpn/step", params={"n_steps": 5})
    assert client.get("/api/v1/scpn/state").json()["step_count"] == 5

    response = client.post("/api/v1/scpn/reset")

    assert response.status_code == 200
    assert response.json()["status"] == "reset"
    # Re-initialisation resets the live engine's step counter to zero.
    assert client.get("/api/v1/scpn/state").json()["step_count"] == 0


def test_v1_scpn_python_engine_load_failure_returns_503(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    scpn_module._bridge = None
    scpn_module._bridge_source = None
    monkeypatch.setattr(scpn_module, "_HAS_RUST", False)
    monkeypatch.setenv("SCPN_CODEBASE_PATH", "/tmp/scpn-codebase")

    def _raise(_path: str) -> Any:
        raise RuntimeError("codebase load failed")

    monkeypatch.setattr(scpn_module, "load_scpn_solver_adapter", _raise)
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('scpn-python-test', _AUTH_SECRET)}"

    _capture("fluctara.api.v1.scpn", monkeypatch, caplog)
    response = c.get("/api/v1/scpn/state")

    assert (response.status_code, response.json()) == (503, {"detail": SCPN_ENGINE_UNAVAILABLE})
    assert "codebase load failed" in caplog.text


def test_v1_scpn_init_with_non_engine_backend_returns_500(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scpn_module._bridge = None
    scpn_module._bridge_source = None
    monkeypatch.setattr(scpn_module, "_HAS_RUST", False)
    monkeypatch.setenv("SCPN_CODEBASE_PATH", "/tmp/scpn-codebase")
    monkeypatch.setattr(scpn_module, "load_scpn_solver_adapter", lambda _path: object())
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('scpn-python-test', _AUTH_SECRET)}"

    try:
        response = c.post("/api/v1/scpn/init")
        assert response.status_code == 500
        assert response.json()["detail"] == "Unexpected SCPN bridge backend"
    finally:
        scpn_module._bridge = None
        scpn_module._bridge_source = None
