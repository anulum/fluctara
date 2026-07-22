# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Closedloop

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.provider import get_coordinator, set_coordinator
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

try:  # the closed-loop biometrics + adaptation engines are Rust-backed
    import fluctara_engine  # noqa: F401 — Rust availability probe

    _HAS_RUST = True
except ImportError:  # pragma: no cover - exercised only in no-Rust CI jobs
    _HAS_RUST = False

_token = None


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client() -> TestClient:
    global _token
    set_coordinator(ClosedLoopCoordinator())
    c = TestClient(create_app())
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_token}"
    return c


def test_ws_status() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert "running" in resp


def test_ws_stop() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "stop"})
        resp = ws.receive_json()
        assert resp["type"] == "stopped"


def test_ws_history() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "history"})
        resp = ws.receive_json()
        assert resp["type"] == "history"
        assert resp["events"] == []


def test_ws_unknown_action() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_ingest_when_idle_returns_null_event() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "ingest", "data": {"hrv_coherence": 0.8}})
        resp = ws.receive_json()
        assert resp["type"] == "ingested"
        assert resp["event"] is None


def test_ws_ingest_rejects_non_dict_data() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "ingest", "data": "not-a-dict"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "object" in resp["msg"]


@pytest.mark.skipif(not _HAS_RUST, reason="requires the Rust extension")
def test_ws_start_configures_biometrics_engine() -> None:
    """`start` wires the biometrics engine so ingested HRV can drive the rules."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "start"})
        started = ws.receive_json()
        assert started["type"] == "started"
        ws.send_json({"action": "status"})
        status = ws.receive_json()
        assert status["has_bio"] is True
        assert status["has_loop"] is True


@pytest.mark.skipif(not _HAS_RUST, reason="requires the Rust extension")
def test_ws_real_biometrics_hrv_drives_a_frequency_update() -> None:
    """End-to-end over the real Rust engine: a started session fed a stream of
    RR intervals (plus EEG) computes HRV, runs the adaptation rules, and emits
    at least one typed `frequency_update` with a numeric target."""
    client = _fresh_client()
    eeg = [[0.01 * ((i % 17) - 8) for i in range(300)]]
    # A spread of RR intervals so the HRV analyser has enough beats to score.
    rr_stream = [760.0, 1080.0, 720.0, 1100.0, 690.0, 1010.0, 880.0, 940.0, 700.0, 1120.0]
    updates: list[float] = []
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "start"})
        assert ws.receive_json()["type"] == "started"
        for rr in rr_stream:
            ws.send_json({"action": "ingest", "data": {"hr_rr_ms": rr, "eeg_channels": eeg}})
            msg = ws.receive_json()
            if msg["type"] == "adaptation" and str(msg["event"]["action"]).startswith(
                "adjust_frequency:"
            ):
                freq = ws.receive_json()
                assert freq["type"] == "frequency_update"
                assert isinstance(freq["target_hz"], (int, float))
                updates.append(freq["target_hz"])
    assert updates, "HRV ingestion did not produce any frequency_update"


def test_ws_ingest_emits_frequency_update_on_adjust(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the coordinator yields `adjust_frequency:X`, the WS emits a
    typed `frequency_update` message in addition to the raw adaptation
    event."""
    client = _fresh_client()
    coord = get_coordinator()

    def fake_on_data(_data: object) -> dict[str, object]:
        return {
            "timestamp": 1234.5,
            "evs_score": 42.0,
            "metrics": [],
            "outcomes": [{"action": "adjust_frequency", "value": 8.5}],
            "action": "adjust_frequency:8.5",
        }

    monkeypatch.setattr(coord, "on_data", fake_on_data)

    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "ingest", "data": {"hrv_coherence": 0.3}})
        adaptation = ws.receive_json()
        freq = ws.receive_json()

    assert adaptation["type"] == "adaptation"
    assert adaptation["event"]["action"] == "adjust_frequency:8.5"
    assert freq["type"] == "frequency_update"
    assert freq["target_hz"] == 8.5
    assert freq["evs_score"] == 42.0
