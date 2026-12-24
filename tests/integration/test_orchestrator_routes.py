# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Orchestrator Routes
"""HTTP contract of the session orchestrator routes and their lazy subsystem wiring."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Iterator
from typing import NoReturn

import pytest
from fastapi.testclient import TestClient

import fluctara.sessions.registry as registry
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.errors import DeviceNotIntegratedError
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sessions.orchestrator import SESSION_START_UNAVAILABLE, SessionOrchestrator


@pytest.fixture(autouse=True)
def _drop_every_orchestrator() -> Iterator[None]:
    """End every session a test leaves in the registry, so no device thread outlives it."""
    yield
    registry.reset()


def _client(account: str = "test") -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(account, _AUTH_SECRET)}"
    return c


def _fresh_client(account: str = "test") -> TestClient:
    """Hold a bare orchestrator for the account, so no subsystem is wired."""
    registry.reset()
    registry._orchestrators.set(account, SessionOrchestrator(account_id=account))
    return _client(account)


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
    assert (r.status_code, r.json()) == (409, {"detail": "Cannot start from state baseline"})


def test_start_fault_hides_server_setup_behind_a_fixed_503(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A start fault other than a conflict or an unconnectable device is logged, not shown."""
    client = _fresh_client()

    def missing_driver(self: SessionOrchestrator, device_type: str) -> NoReturn:
        raise RuntimeError("brainflow not installed. Install with: pip install 'fluctara[devices]'")

    monkeypatch.setattr(SessionOrchestrator, "_connect_device", missing_driver)
    # create_app() reconfigures the root handlers, so capture on the route's own logger.
    route_logger = logging.getLogger("fluctara.api.v1.orchestrator")
    monkeypatch.setattr(route_logger, "handlers", [*route_logger.handlers, caplog.handler])
    with caplog.at_level(logging.WARNING, logger="fluctara.api.v1.orchestrator"):
        r = client.post("/api/v1/orchestrator/start", json={"goal": "relax"})
    assert (r.status_code, r.json()) == (
        503,
        {"detail": "The session could not start right now. Please try again later."},
    )
    assert "brainflow not installed" in caplog.text
    assert client.get("/api/v1/orchestrator/status").json()["state"] == "idle"


def test_start_refuses_a_device_type_the_catalogue_does_not_list() -> None:
    """A device name outside the catalogue answers 422 and starts nothing."""
    client = _fresh_client()
    r = client.post("/api/v1/orchestrator/start", json={"goal": "relax", "device_type": "muse"})
    assert r.status_code == 422
    assert "Unknown device type: muse" in r.text
    assert client.get("/api/v1/orchestrator/status").json()["session_id"] is None


def test_start_without_a_device_manager_names_the_client_as_signal_source() -> None:
    """A bare orchestrator reports the caller-supplied signal and no connected device."""
    client = _fresh_client()
    started = client.post("/api/v1/orchestrator/start", json={"goal": "relax"}).json()
    assert started["signal_source"] == "client_supplied"
    assert started["device_integration"] is None
    status = client.get("/api/v1/orchestrator/status").json()
    assert status["signal_source"] == "client_supplied"
    assert status["device_integration"] is None


def _lazy_client(account: str = "test") -> TestClient:
    # Unlike _fresh_client (which pre-sets a bare orchestrator), hold nothing, so the first
    # route call drives the real construction and subsystem wiring in the registry.
    registry.reset()
    return _client(account)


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
    ("fluctara.voiceai.suite", "VoiceAI"),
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
    assert len(registry._orchestrators) == 1
    assert r.json()["state"] == "idle"


def test_wired_orchestrator_names_the_synthetic_device_and_refuses_an_unconnectable_one() -> None:
    """The wired orchestrator reports a synthetic signal and refuses an unreachable device (409)."""
    client = _lazy_client()
    refused = client.post(
        "/api/v1/orchestrator/start", json={"goal": "relax", "device_type": "oura_ring"}
    )
    expected = str(DeviceNotIntegratedError(DEVICE_CATALOG[DeviceType("oura_ring")]))
    assert (refused.status_code, refused.json()) == (409, {"detail": expected})
    assert expected.startswith("Oura Ring cannot be connected by this server")
    status = client.get("/api/v1/orchestrator/status").json()
    assert status["state"] == "idle"
    assert status["session_id"] is None
    started = client.post("/api/v1/orchestrator/start", json={"goal": "relax"})
    assert started.status_code == 200
    # The samples still come from the caller's ticks; the connected device is named apart.
    assert started.json()["signal_source"] == "client_supplied"
    assert started.json()["device_integration"] == "simulated_unqualified"
    aborted = client.post("/api/v1/orchestrator/abort").json()
    assert aborted["signal_source"] == "client_supplied"
    assert aborted["device_integration"] == "simulated_unqualified"


def test_lazy_orchestrator_records_every_subsystem_failing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every caught constructor failure leaves an idle orchestrator; safety refuses start."""

    def _runtime(*_args: object, **_kwargs: object) -> NoReturn:
        raise RuntimeError("subsystem unavailable")

    def _missing(*_args: object, **_kwargs: object) -> NoReturn:
        raise ImportError("subsystem unavailable")

    def _sqlite(*_args: object, **_kwargs: object) -> NoReturn:
        raise sqlite3.OperationalError("unable to open database file")

    raisers = {
        "EVSScorer": _runtime,
        "BiometricsAnalyzer": _runtime,
        "get_coordinator": _sqlite,
    }
    for module_path, attr in _WIRED_SUBSYSTEMS:
        monkeypatch.setattr(f"{module_path}.{attr}", raisers.get(attr, _missing))

    registry.reset()
    client = _client()

    status = client.get("/api/v1/orchestrator/status")
    assert status.status_code == 200
    body = status.json()
    assert body["state"] == "idle"
    assert "evs" not in body["unavailable_subsystems"]
    assert "voiceai" in body["unavailable_subsystems"]
    refused = client.post("/api/v1/orchestrator/start", json={"goal": "relax"})
    assert refused.status_code == 503
    assert refused.json()["detail"] == SESSION_START_UNAVAILABLE


def test_each_account_runs_its_own_session() -> None:
    """One account's session is invisible to another, and only its owner can abort it."""
    registry.reset()
    alice, mallory = _client("alice"), _client("mallory")

    started = alice.post("/api/v1/orchestrator/start", json={"goal": "relax"}).json()
    assert started["state"] == "baseline"

    # Mallory sees an idle orchestrator of her own, and may start her own session.
    assert mallory.get("/api/v1/orchestrator/status").json()["state"] == "idle"
    assert mallory.get("/api/v1/orchestrator/telemetry").json()["events"] == []
    mine = mallory.post("/api/v1/orchestrator/start", json={"goal": "focus"})
    assert mine.status_code == 200
    assert mine.json()["session_id"] != started["session_id"]

    # Aborting hers leaves Alice's session running.
    mallory.post("/api/v1/orchestrator/abort")
    alice_status = alice.get("/api/v1/orchestrator/status").json()
    assert alice_status["session_id"] == started["session_id"]
    assert alice_status["state"] == "baseline"


def test_tick_advances_only_the_callers_session(
    grant_biometrics: Callable[[str], None],
) -> None:
    """A REST tick feeds the caller's own session and answers what it produced."""
    registry.reset()
    alice, mallory = _client("alice"), _client("mallory")
    alice.post("/api/v1/orchestrator/start", json={"goal": "relax"})

    idle = mallory.post("/api/v1/orchestrator/tick", json={"data": {}})
    assert idle.status_code == 200
    assert idle.json() == {"state": "idle"}

    grant_biometrics("alice")
    refused = mallory.post("/api/v1/orchestrator/tick", json={"data": {"coherence": 0.5}})
    assert refused.status_code == 403
    detail = refused.json()["detail"]
    assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")

    ticked = alice.post("/api/v1/orchestrator/tick", json={"data": {"coherence": 0.5}})
    assert ticked.status_code == 200
    assert ticked.json()["state"] in {"baseline", "adapting", "entraining"}
    assert alice.get("/api/v1/orchestrator/telemetry").json()["events"]
    assert mallory.get("/api/v1/orchestrator/telemetry").json()["events"] == []


def test_orchestrator_routes_require_authentication() -> None:
    """No route answers without a token."""
    anon = TestClient(create_app())
    assert anon.get("/api/v1/orchestrator/status").status_code == 401
    assert anon.post("/api/v1/orchestrator/start", json={"goal": "relax"}).status_code == 401
    assert anon.post("/api/v1/orchestrator/tick", json={"data": {}}).status_code == 401
