# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Orchestrator Routes
"""HTTP contract of the session orchestrator routes and their lazy subsystem wiring."""

from __future__ import annotations

from typing import NoReturn

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.orchestrator as orch_mod
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sessions.orchestrator import SessionOrchestrator


def _fresh_client() -> TestClient:
    orch_mod._orchestrator = SessionOrchestrator()
    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


def test_post_start() -> None:
    """Starting a session answers with its identifier in baseline."""
    client = _fresh_client()
    r = client.post("/api/v1/orchestrator/start", json={"goal": "relax"})
    assert r.status_code == 200
    data = r.json()
    assert "session_id" in data
    assert data["state"] == "baseline"


def test_get_status() -> None:
    """A fresh orchestrator reports idle."""
    client = _fresh_client()
    r = client.get("/api/v1/orchestrator/status")
    assert r.status_code == 200
    data = r.json()
    assert data["state"] == "idle"


def test_post_abort() -> None:
    """Aborting a started session completes it."""
    client = _fresh_client()
    client.post("/api/v1/orchestrator/start", json={"goal": "focus"})
    r = client.post("/api/v1/orchestrator/abort")
    assert r.status_code == 200
    data = r.json()
    assert data["state"] == "complete"
    assert data["aborted"] is True


def test_get_telemetry_empty() -> None:
    """A fresh orchestrator has no telemetry."""
    client = _fresh_client()
    r = client.get("/api/v1/orchestrator/telemetry")
    assert r.status_code == 200
    assert r.json()["events"] == []


def test_start_invalid_goal() -> None:
    """An unknown goal answers 400."""
    client = _fresh_client()
    r = client.post("/api/v1/orchestrator/start", json={"goal": "invalid_goal"})
    assert r.status_code == 400


def test_start_conflict_when_already_running() -> None:
    """Starting while a session runs answers 409."""
    client = _fresh_client()
    client.post("/api/v1/orchestrator/start", json={"goal": "relax"})
    r = client.post("/api/v1/orchestrator/start", json={"goal": "focus"})
    assert r.status_code == 409


def test_start_refuses_a_device_type_the_catalogue_does_not_list() -> None:
    """A device name outside the catalogue answers 422 and starts nothing."""
    client = _fresh_client()
    r = client.post("/api/v1/orchestrator/start", json={"goal": "relax", "device_type": "muse"})
    assert r.status_code == 422
    assert "Unknown device type: muse" in r.text
    assert client.get("/api/v1/orchestrator/status").json()["session_id"] is None


def test_start_without_a_device_manager_names_the_client_as_signal_source() -> None:
    """A bare orchestrator reports the caller-supplied signal in start and status."""
    client = _fresh_client()
    started = client.post("/api/v1/orchestrator/start", json={"goal": "relax"}).json()
    assert started["signal_source"] == "client_supplied"
    assert client.get("/api/v1/orchestrator/status").json()["signal_source"] == "client_supplied"


def _lazy_client() -> TestClient:
    # Unlike _fresh_client (which pre-sets a bare orchestrator), leave the
    # module singleton unset so the first route call drives the real lazy
    # construction + subsystem wiring in _lazy_orchestrator / _wire_subsystems.
    orch_mod._orchestrator = None
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test', _AUTH_SECRET)}"
    return c


# The full subsystem cascade _wire_subsystems attempts to inject, as
# (import path, attribute) pairs. closedloop wires the shared coordinator via a
# provider function rather than a class constructor.
_WIRED_SUBSYSTEMS = [
    ("fluctara.evs.scorer", "EVSScorer"),
    ("fluctara.biometrics.processing", "BiometricsAnalyzer"),
    ("fluctara.closedloop.provider", "get_coordinator"),
    ("fluctara.intelligence.recommender", "ProtocolRecommender"),
    ("fluctara.devices.orchestrator", "DeviceOrchestrator"),
    ("fluctara.coherencehealing.simulator", "CoherenceHealingSimulator"),
    ("fluctara.sacredgeometry.visualizer", "SacredGeometryVisualizer"),
    ("fluctara.atlas.body_atlas", "BodyAtlas"),
    ("fluctara.temporal.analyzer", "TemporalAnalyzer"),
    ("fluctara.sleep.suite", "SleepSuite"),
    ("fluctara.wellnessai.suite", "WellnessAI"),
    ("fluctara.predictive.health", "PredictiveHealth"),
    ("fluctara.voiceai.suite", "VoiceAI"),
    ("fluctara.gamification.suite", "GamificationSuite"),
    ("fluctara.spaceweather.provider", "SpaceWeatherProvider"),
    ("fluctara.devices.metabolic.cgm_reports", "CGMReportBuilder"),
]


def test_lazy_orchestrator_constructs_and_wires_subsystems() -> None:
    # First route call with no orchestrator constructs one and wires in every
    # importable subsystem, then answers /status.
    """The first request builds the orchestrator and wires its subsystems."""
    client = _lazy_client()
    r = client.get("/api/v1/orchestrator/status")
    assert r.status_code == 200
    assert orch_mod._orchestrator is not None
    assert r.json()["state"] == "idle"


def test_wired_orchestrator_names_the_synthetic_device_and_refuses_an_unconnectable_one() -> None:
    """The wired orchestrator reports a synthetic signal and refuses an unreachable device (409)."""
    client = _lazy_client()
    refused = client.post(
        "/api/v1/orchestrator/start", json={"goal": "relax", "device_type": "oura_ring"}
    )
    assert refused.status_code == 409
    assert "cannot be connected by this server" in refused.json()["detail"]
    status = client.get("/api/v1/orchestrator/status").json()
    assert status["state"] == "idle"
    assert status["session_id"] is None
    started = client.post("/api/v1/orchestrator/start", json={"goal": "relax"})
    assert started.status_code == 200
    assert started.json()["signal_source"] == "simulated_unqualified"
    assert (
        client.post("/api/v1/orchestrator/abort").json()["signal_source"] == "simulated_unqualified"
    )


def test_lazy_orchestrator_tolerates_every_subsystem_failing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Each subsystem is wired under its own guard: if every constructor raises,
    # the orchestrator must still come up and serve requests (each except-branch
    # is taken, none propagates).
    """The orchestrator is built even when every subsystem fails to construct."""

    def _boom(*_args: object, **_kwargs: object) -> NoReturn:
        raise RuntimeError("subsystem unavailable")

    for module_path, attr in _WIRED_SUBSYSTEMS:
        monkeypatch.setattr(f"{module_path}.{attr}", _boom)

    orch_mod._orchestrator = None
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token('test', _AUTH_SECRET)}"

    r = client.get("/api/v1/orchestrator/status")
    assert r.status_code == 200
    assert orch_mod._orchestrator is not None
    assert r.json()["state"] == "idle"
