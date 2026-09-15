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
