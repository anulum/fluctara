# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withdrawing the biometric choice clears the streaming engines' readings
"""Withdrawing ``PUR-BIOMETRIC`` drops the readings the streaming engines hold in memory.

The buffered R-R intervals and closed-loop controller of ``/api/v1/biometrics``, the EVS
scorer of ``/api/v1/evs``, the closed-loop coordinator and the session orchestrator keep one
account's readings between requests. Each test fills one through its own routes, withdraws
the choice through ``POST /api/v1/privacy/consent/withdraw/PUR-BIOMETRIC`` and reads the
same routes again. The engines that need the compiled extension are tested only where it is
installed; the orchestrator runs on the Python floor too.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from fastapi.testclient import TestClient

import fluctara.biometrics.processing as processing
from fluctara.api.v1.biometrics import forget_biometric_buffers
from fluctara.api.v1.evs import forget_evs_readings
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.closedloop.provider import forget_coordinator
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sessions.registry import forget_orchestrator

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

pytestmark = pytest.mark.usefixtures("pro_members")

_WITHDRAW = "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC"


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


def _granted(user_id: str) -> TestClient:
    """Return a client signed in as ``user_id`` after recording the biometric choice."""
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _withdraw(client: TestClient) -> None:
    """Withdraw the biometric choice through the privacy route."""
    assert client.post(_WITHDRAW).json() == {"withdrawn": True}


def _socket_url(path: str, user_id: str) -> str:
    """Return a socket path carrying ``user_id``'s token."""
    return f"{path}?token={create_token(user_id, _AUTH_SECRET)}"


def test_forgetting_an_account_without_state_creates_none() -> None:
    """Each forgetter reports nothing removed and builds nothing for an unknown account."""
    nobody = cast("Session", None)
    assert forget_biometric_buffers("stream-nobody", nobody) == 0
    assert forget_evs_readings("stream-nobody", nobody) == 0
    assert forget_coordinator("stream-nobody", nobody) == 0
    assert forget_orchestrator("stream-nobody", nobody) == 0


def test_withdrawal_ends_an_orchestrated_session_and_its_telemetry() -> None:
    """A running session and its telemetry are gone; the account starts from idle."""
    alice = _granted("stream-orchestrator")
    started = alice.post("/api/v1/orchestrator/start", json={"goal": "relax"})
    assert started.json()["state"] == "baseline"
    alice.post("/api/v1/orchestrator/tick", json={"data": {"hr_rr": 820.0}})
    assert alice.get("/api/v1/orchestrator/telemetry").json()["events"]

    _withdraw(alice)

    assert alice.get("/api/v1/orchestrator/status").json()["state"] == "idle"
    assert alice.get("/api/v1/orchestrator/telemetry").json() == {"events": []}


def test_withdrawal_during_socket_start_retires_the_old_orchestrator() -> None:
    """Withdraw while start reads the environment, before the synthetic device connects."""
    import socket
    from threading import Event

    from httpx import HTTPTransport

    from fluctara.devices import DeviceOrchestrator
    from fluctara.sessions.models import StartSessionRequest
    from fluctara.sessions.orchestrator import SessionStateConflict
    from fluctara.sessions.registry import discard, orchestrator_for
    from fluctara.spaceweather.noaa_feed import NoaaSwpcFeed
    from fluctara.spaceweather.observation import SpaceWeatherObservation
    from fluctara.spaceweather.provider import SpaceWeatherProvider

    reading, resume = Event(), Event()

    class PausedObservation(SpaceWeatherProvider):
        """Hold the real observation until the withdrawal endpoint has returned."""

        def get_observation(self) -> SpaceWeatherObservation:
            """Signal that the socket has acquired its orchestrator."""
            observation = super().get_observation()
            reading.set()
            assert resume.wait(120)
            return observation

    owner = "withdraw-during-start"
    peer = "independent-session"
    client = _granted(owner)
    old = orchestrator_for(owner)
    devices = DeviceOrchestrator()
    try:
        with (
            socket.socket() as offline,
            # The lifespan context gives all three sockets the same event loop.
            client,
            client.websocket_connect(_socket_url("/ws/orchestrator", owner)) as ws,
            client.websocket_connect(_socket_url("/ws/orchestrator", peer)) as other,
            client.websocket_connect(_socket_url("/ws/orchestrator", owner)) as competing,
        ):
            # A bound, non-listening proxy keeps even an enabled weather feed local.
            offline.bind(("127.0.0.1", 0))
            proxy = f"http://127.0.0.1:{offline.getsockname()[1]}"
            feed = NoaaSwpcFeed(transport=HTTPTransport(proxy=proxy))
            old.configure(spaceweather=PausedObservation(feed), device_manager=devices)
            try:
                ws.send_json({"action": "start", "goal": "relax"})
                assert reading.wait(120)
                ws.send_json({"action": "status"})
                other.send_json({"action": "status"})
                assert other.receive_json()["state"] == "idle"
                competing.send_json({"action": "start", "goal": "focus"})
                assert competing.receive_json() == {
                    "type": "error",
                    "msg": "Session start already in progress",
                }
                _withdraw(client)
            finally:
                resume.set()
            assert ws.receive_json() == {"type": "error", "msg": "Session no longer available"}
            assert devices.status()["connections"] == {}
            assert old.session_id is None
            with pytest.raises(SessionStateConflict, match="Session no longer available"):
                old.start(StartSessionRequest())
            # The queued status must follow the start refusal and use the new instance.
            status = ws.receive_json()
            assert (status["type"], status["state"]) == ("status", "idle")
            assert orchestrator_for(owner) is not old
    finally:
        old.end_without_record()
        discard(owner)
        discard(peer)


def test_an_open_orchestrator_socket_follows_the_withdrawal() -> None:
    """A socket opened before the withdrawal sees the idle orchestrator afterwards."""
    alice = _granted("stream-orchestrator-socket")
    url = _socket_url("/ws/orchestrator", "stream-orchestrator-socket")
    with alice.websocket_connect(url) as ws:
        ws.send_json({"action": "start", "goal": "relax"})
        assert ws.receive_json()["type"] == "session_started"
        _withdraw(alice)
        ws.send_json({"action": "status"})
        assert ws.receive_json()["state"] == "idle"


if processing._HAS_RUST:

    def _alpha_voltages(count: int) -> list[float]:
        """Return a 10 Hz sine sampled at 256 Hz, enough for the scorer to score windows."""
        return [50.0 * math.sin(2 * math.pi * 10.0 * k / 256.0) for k in range(count)]

    def _change_elsewhere(subject: str, renew: bool) -> None:
        """Use another worker's journal connection without running a local forgetter."""
        from fluctara.privacy.rights import RightsJobStore

        other = RightsJobStore(get_rights_store().path)
        try:
            for granted in (False, True) if renew else (False,):
                other.record_grant(
                    subject,
                    "PUR-BIOMETRIC",
                    notice_version_for("PUR-BIOMETRIC"),
                    granted=granted,
                    decision_code="test.remote",
                )
        finally:
            other.close()

    @pytest.mark.parametrize("first", ["analyze", "state", "add", "renewed"])
    def test_remote_biometrics_change_discards_old_engines(first: str) -> None:
        """The first read or write after a remote decision must see a fresh window."""
        owner = f"window-{first}"
        client = _granted(owner)
        base = "/api/v1/biometrics"
        idle = client.get(f"{base}/loop/state").json()
        assert client.post(f"{base}/loop/start").json() != idle
        for i in range(12):
            response = client.post(f"{base}/hrv/add", json={"rr_ms": 800 + (i % 7) * 20})
            assert response.json()["buffer_len"] == i + 1
        assert client.get(f"{base}/hrv/analyze").json()["mean_rr_ms"] > 0
        _change_elsewhere(owner, first in {"add", "renewed"})
        if first == "state":
            assert client.get(f"{base}/loop/state").json() == idle
        if first == "add":
            assert client.post(f"{base}/hrv/add", json={"rr_ms": 850}).json() == {"buffer_len": 1}
        assert client.get(f"{base}/hrv/analyze").json() == {
            "status": "insufficient_data",
            "buffer_len": int(first == "add"),
        }
        assert client.get(f"{base}/loop/state").json() == idle

    @pytest.mark.parametrize("renew", [False, True])
    def test_remote_biometrics_change_during_signal_processing(
        monkeypatch: pytest.MonkeyPatch, renew: bool
    ) -> None:
        """An intervening decision prevents a computed EEG value from being returned."""
        owner = f"late-signal-{renew}"
        client = _granted(owner)
        base = "/api/v1/biometrics"
        assert client.post(f"{base}/hrv/add", json={"rr_ms": 800}).json()["buffer_len"] == 1
        actual = processing.BiometricsAnalyzer.eeg_has_artifact

        def inspect(analyzer: processing.BiometricsAnalyzer, signal: list[float]) -> bool:
            """Finish real feature extraction before committing the competing decision."""
            result = actual(analyzer, signal)
            _change_elsewhere(owner, renew)
            return result

        monkeypatch.setattr(processing.BiometricsAnalyzer, "eeg_has_artifact", inspect)
        response = client.post(f"{base}/eeg/artifact_check", json={"signal": _alpha_voltages(256)})
        assert response.status_code == 403
        assert response.json()["detail"]["reason"] == ("choice_changed" if renew else "withdrawn")
        assert client.get(f"{base}/hrv/analyze").json()["buffer_len"] == 0

    @pytest.mark.parametrize("first", ["read", "write"])
    def test_biometric_restriction_without_a_new_grant(first: str) -> None:
        """An active restriction must retire old data even when the grant ID is unchanged."""
        from fluctara.privacy.rights import RightsJobStore

        owner = f"restricted-{first}"
        client = _granted(owner)
        base = "/api/v1/biometrics"
        assert client.post(f"{base}/hrv/add", json={"rr_ms": 820}).json()["buffer_len"] == 1
        other = RightsJobStore(get_rights_store().path)
        try:
            other.set_restriction(
                owner, "PUR-BIOMETRIC", "restriction", active=True, decision_code="test.pause"
            )
            if first == "read":
                assert client.get(f"{base}/hrv/analyze").json()["buffer_len"] == 0
            else:
                denied = client.post(f"{base}/hrv/add", json={"rr_ms": 810})
                assert denied.status_code == 403
                assert denied.json()["detail"]["reason"] == "restricted"
            other.set_restriction(
                owner, "PUR-BIOMETRIC", "restriction", active=False, decision_code="test.resume"
            )
        finally:
            other.close()
        assert client.post(f"{base}/hrv/add", json={"rr_ms": 830}).json()["buffer_len"] == 1

    def test_decision_during_hrv_analysis_discards_the_result(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """An analysis already running must not return metrics after a grant is replaced."""
        owner = "reading-hrv"
        client = _granted(owner)
        base = "/api/v1/biometrics"
        for i in range(12):
            assert (
                client.post(f"{base}/hrv/add", json={"rr_ms": 790 + (i % 7) * 10}).status_code
                == 200
            )
        analyze = processing.BiometricsAnalyzer.analyze_hrv

        def change_after_analysis(engine: processing.BiometricsAnalyzer) -> object:
            """Let the Rust calculation finish before the other worker commits."""
            metrics = analyze(engine)
            assert metrics is not None and metrics["mean_rr_ms"] > 0
            _change_elsewhere(owner, renew=True)
            return metrics

        with monkeypatch.context() as patch:
            patch.setattr(processing.BiometricsAnalyzer, "analyze_hrv", change_after_analysis)
            response = client.get(f"{base}/hrv/analyze")
        assert response.status_code == 403
        assert response.json()["detail"]["reason"] == "choice_changed"
        assert client.get(f"{base}/hrv/analyze").json()["buffer_len"] == 0

    def test_withdrawal_empties_the_hrv_buffer_and_the_closed_loop() -> None:
        """Buffered intervals are gone and the loop is back in its first state."""
        alice = _granted("stream-hrv")
        first_state = alice.get("/api/v1/biometrics/loop/state").json()["state"]
        for interval in (810.0, 790.0, 830.0, 805.0, 795.0):
            alice.post("/api/v1/biometrics/hrv/add", json={"rr_ms": interval})
        assert alice.get("/api/v1/biometrics/hrv/analyze").json() != {
            "status": "insufficient_data",
            "buffer_len": 0,
        }
        assert alice.post("/api/v1/biometrics/loop/start").json()["state"] != first_state

        _withdraw(alice)

        assert alice.get("/api/v1/biometrics/hrv/analyze").json() == {
            "status": "insufficient_data",
            "buffer_len": 0,
        }
        assert alice.get("/api/v1/biometrics/loop/state").json() == {"state": first_state}

    def test_withdrawal_empties_the_evs_scorer() -> None:
        """Scored windows, the snapshot and the session clock are gone."""
        alice = _granted("stream-evs")
        alice.post("/api/v1/evs/session/start", json={"hz": 10.0})
        alice.post("/api/v1/evs/samples", json={"voltages": _alpha_voltages(2560)})
        assert alice.get("/api/v1/evs/history").json()["count"] > 0

        _withdraw(alice)

        assert alice.get("/api/v1/evs/history").json() == {"history": [], "count": 0}
        assert alice.get("/api/v1/evs/snapshot").json() == {"snapshot": None}

    def test_withdrawal_stops_the_closed_loop_an_open_socket_drives() -> None:
        """The REST status and a socket opened before the withdrawal see a stopped loop."""
        alice = _granted("stream-closedloop")
        assert alice.post("/api/v1/closedloop/start").json() == {"status": "started"}
        url = _socket_url("/ws/closedloop", "stream-closedloop")
        with alice.websocket_connect(url) as ws:
            ws.send_json({"action": "status"})
            assert ws.receive_json()["running"] is True
            _withdraw(alice)
            ws.send_json({"action": "status"})
            assert ws.receive_json()["running"] is False
        assert alice.get("/api/v1/closedloop/status").json()["running"] is False
