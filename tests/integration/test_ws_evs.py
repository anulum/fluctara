# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Evs

from __future__ import annotations

import math

import pytest
from fastapi.testclient import TestClient

from fluctara.evs.scorer import _HAS_RUST
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the session and the scorer; the biometric choice has its own tests."""
    monkeypatch.setattr("fluctara.ws.evs.biometric_choice_refusal_reason", lambda user_id: None)


pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")

_app = None
_token = None


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client() -> TestClient:
    global _app, _token
    if _app is None:
        _app = create_app()
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_token}"
    return c


def _alpha_voltages(n: int, sr: float = 256.0, amplitude: float = 30.0) -> list[float]:
    return [amplitude * math.sin(2 * math.pi * 10.0 * i / sr) for i in range(n)]


def test_ws_evs_configure() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/evs")) as ws:
        ws.send_json({"action": "configure", "sample_rate": 256.0, "target_hz": 10.0})
        resp = ws.receive_json()
        assert resp["type"] == "configured"
        assert resp["target_hz"] == 10.0
        assert resp["sample_rate"] == 256.0


def test_ws_evs_baseline_flow() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/evs")) as ws:
        ws.send_json({"action": "configure", "sample_rate": 256.0, "target_hz": 10.0})
        ws.receive_json()

        ws.send_json({"action": "baseline_start"})
        resp = ws.receive_json()
        assert resp["type"] == "baseline_started"

        voltages = _alpha_voltages(512, amplitude=5.0)
        ws.send_json({"action": "baseline_data", "voltages": voltages})
        resp = ws.receive_json()
        assert resp["type"] == "baseline_data_received"
        assert resp["count"] == 512

        ws.send_json({"action": "baseline_finalize"})
        resp = ws.receive_json()
        assert resp["type"] == "baseline_finalized"
        assert resp["baseline"] is not None
        assert "alpha" in resp["baseline"]


def test_ws_evs_sample_streaming() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/evs")) as ws:
        ws.send_json(
            {
                "action": "configure",
                "sample_rate": 256.0,
                "target_hz": 10.0,
                "window_seconds": 1.0,
                "update_interval_ms": 100,
            }
        )
        ws.receive_json()

        ws.send_json({"action": "baseline_start"})
        ws.receive_json()
        ws.send_json({"action": "baseline_data", "voltages": _alpha_voltages(256, amplitude=5.0)})
        ws.receive_json()
        ws.send_json({"action": "baseline_finalize"})
        ws.receive_json()

        ws.send_json({"action": "start", "target_hz": 10.0})
        resp = ws.receive_json()
        assert resp["type"] == "session_started"

        voltages = _alpha_voltages(1024, amplitude=50.0)
        ws.send_json({"action": "samples", "voltages": voltages})

        snapshots = []
        while True:
            resp = ws.receive_json()
            if resp["type"] == "evs_snapshot":
                snapshots.append(resp["data"])
            elif resp["type"] == "batch_complete":
                break

        assert len(snapshots) > 0
        assert "evs_score" in snapshots[0]


def test_ws_evs_session_stop() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/evs")) as ws:
        ws.send_json({"action": "configure", "sample_rate": 256.0, "target_hz": 10.0})
        ws.receive_json()
        ws.send_json({"action": "start"})
        ws.receive_json()
        ws.send_json({"action": "stop"})
        resp = ws.receive_json()
        assert resp["type"] == "session_summary"
        assert "verification_grade" in resp["data"]


def test_ws_evs_reset() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/evs")) as ws:
        ws.send_json({"action": "configure", "sample_rate": 256.0, "target_hz": 10.0})
        ws.receive_json()
        ws.send_json({"action": "reset"})
        resp = ws.receive_json()
        assert resp["type"] == "reset"


def test_ws_evs_error_on_unknown_action() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/evs")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_evs_error_before_configure() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/evs")) as ws:
        ws.send_json({"action": "samples", "voltages": [1.0, 2.0]})
        resp = ws.receive_json()
        assert resp["type"] == "error"
