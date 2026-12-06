# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebSocket /ws/evs Explicit Sample Rate Integration Tests
"""Verify /ws/evs refuses missing or invalid sample_rate and honours declared rates."""

from __future__ import annotations

import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.platform.user_store_provider import reset_user_store
from fluctara.ws.evs import SAMPLE_RATE_REQUIRED


def _sine(hz: float, rate: float, seconds: float, amplitude: float = 20.0) -> list[float]:
    n = int(round(rate * seconds))
    return [amplitude * math.sin(2.0 * math.pi * hz * i / rate) for i in range(n)]


@pytest.fixture
def app_client(
    app: FastAPI,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    """Return an isolated per-test app client with PUR-BIOMETRIC consent and no mocks."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_user_store()
    reset_rights_store()
    try:
        client = TestClient(app)
        token = create_token("ws-evs-rate-tester", get_auth_secret())
        consent = client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-BIOMETRIC", "granted": True},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert consent.status_code == 200, consent.text
        yield client
    finally:
        reset_rights_store()
        reset_user_store()


def _ws_url(user_id: str = "ws-evs-rate-tester") -> str:
    return f"/ws/evs?token={create_token(user_id, get_auth_secret())}"


@pytest.mark.parametrize(
    "payload",
    [
        {"action": "configure"},
        {"action": "configure", "target_hz": 10.0},
        {"action": "configure", "sample_rate": None, "target_hz": 10.0},
        {"action": "baseline_start"},
        {"action": "start", "target_hz": 10.0},
    ],
)
def test_ws_evs_refuses_missing_sample_rate_without_creating_scorer(
    app_client: TestClient, payload: dict[str, Any]
) -> None:
    """Omitting sample_rate or starting without configure returns sample_rate_required."""
    with app_client.websocket_connect(_ws_url()) as ws:
        ws.send_json(payload)
        assert ws.receive_json() == SAMPLE_RATE_REQUIRED

        # No silent 256 Hz scorer was created; subsequent scorer actions report not configured.
        ws.send_json({"action": "baseline_finalize"})
        assert ws.receive_json() == {"type": "error", "msg": "not configured"}
        ws.send_json({"action": "samples", "voltages": [1.0]})
        assert ws.receive_json() == {"type": "error", "msg": "not configured"}
        ws.send_json({"action": "stop"})
        assert ws.receive_json() == {"type": "error", "msg": "not configured"}


@pytest.mark.parametrize(
    "bad_rate",
    [0, -10.0, 63.9, 4096.1, True, False, "256", [], {}],
    ids=repr,
)
def test_ws_evs_refuses_unusable_sample_rate_with_named_error(
    app_client: TestClient, bad_rate: Any
) -> None:
    """Out-of-range, boolean, and non-numeric sample rates return invalid_sample_rate."""
    with app_client.websocket_connect(_ws_url()) as ws:
        ws.send_json({"action": "configure", "sample_rate": bad_rate, "target_hz": 10.0})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert resp["code"] == "invalid_sample_rate"
        assert "64 to 4096 Hz" in resp["msg"]

        ws.send_json({"action": "stop"})
        assert ws.receive_json() == {"type": "error", "msg": "not configured"}


@pytest.mark.parametrize("raw_token", ["NaN", "Infinity", "-Infinity"])
def test_ws_evs_refuses_non_finite_sample_rate_tokens(
    app_client: TestClient, raw_token: str
) -> None:
    """Non-finite JSON sample_rate tokens return invalid_sample_rate."""
    with app_client.websocket_connect(_ws_url()) as ws:
        ws.send_text(f'{{"action": "configure", "sample_rate": {raw_token}}}')
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert resp["code"] == "invalid_sample_rate"


@pytest.mark.parametrize("rate", [64.0, 64, 4096.0, 4096])
def test_ws_evs_accepts_the_inclusive_range_ends(app_client: TestClient, rate: float) -> None:
    """The 64 and 4096 Hz ends of the shared EEG range are accepted, as integers or floats."""
    with app_client.websocket_connect(_ws_url()) as ws:
        ws.send_json({"action": "configure", "sample_rate": rate, "target_hz": 10.0})
        assert ws.receive_json() == {
            "type": "configured",
            "target_hz": 10.0,
            "sample_rate": float(rate),
        }


def test_ws_evs_bad_reconfigure_preserves_existing_scorer(app_client: TestClient) -> None:
    """A rejected configure frame does not discard an already-configured scorer."""
    with app_client.websocket_connect(_ws_url()) as ws:
        ws.send_json({"action": "configure", "sample_rate": 200.0, "target_hz": 7.0})
        assert ws.receive_json() == {"type": "configured", "target_hz": 7.0, "sample_rate": 200.0}

        ws.send_json({"action": "configure", "target_hz": 10.0})
        assert ws.receive_json() == SAMPLE_RATE_REQUIRED

        ws.send_json({"action": "baseline_start"})
        assert ws.receive_json() == {"type": "baseline_started"}


@pytest.mark.parametrize(
    ("rate", "signal_hz", "expected_band"),
    [
        (200.0, 7.0, "theta"),
        (250.0, 7.0, "theta"),
        (256.0, 7.0, "theta"),
        (500.0, 10.0, "alpha"),
        (1000.0, 10.0, "alpha"),
    ],
)
def test_ws_evs_real_engine_honours_explicit_sample_rate(
    app_client: TestClient,
    rate: float,
    signal_hz: float,
    expected_band: str,
) -> None:
    """Baseline band powers and live EVS snapshots match the configured sample rate."""
    with app_client.websocket_connect(_ws_url()) as ws:
        ws.send_json(
            {
                "action": "configure",
                "sample_rate": rate,
                "window_seconds": 1.0,
                "update_interval_ms": 200,
                "target_hz": signal_hz,
            }
        )
        cfg = ws.receive_json()
        assert cfg == {"type": "configured", "target_hz": signal_hz, "sample_rate": rate}

        ws.send_json({"action": "baseline_start"})
        assert ws.receive_json() == {"type": "baseline_started"}

        ws.send_json(
            {
                "action": "baseline_data",
                "voltages": _sine(signal_hz, rate, 2.0, amplitude=10.0),
            }
        )
        assert ws.receive_json()["type"] == "baseline_data_received"

        ws.send_json({"action": "baseline_finalize"})
        fin = ws.receive_json()
        assert fin["type"] == "baseline_finalized"
        baseline = fin["baseline"]
        assert baseline is not None
        dominant = max(("delta", "theta", "alpha", "beta", "gamma"), key=lambda b: baseline[b])
        assert dominant == expected_band, (
            f"{signal_hz} Hz @ {rate} Hz misread as {dominant}: {baseline}"
        )

        ws.send_json({"action": "start", "target_hz": signal_hz})
        assert ws.receive_json() == {"type": "session_started"}

        ws.send_json(
            {
                "action": "samples",
                "voltages": _sine(signal_hz, rate, 3.0, amplitude=30.0),
            }
        )
        snapshots: list[dict[str, Any]] = []
        while True:
            msg = ws.receive_json()
            if msg["type"] == "evs_snapshot":
                snapshots.append(msg["data"])
            elif msg["type"] == "batch_complete":
                break
        assert snapshots
        assert any(s["evs_score"] > 0.0 for s in snapshots)


def test_builtin_evs_panel_sends_explicit_sample_rate() -> None:
    """The built-in static EVS panel sends sample_rate explicitly in configure()."""
    evs_js = Path(__file__).resolve().parents[2] / "src/fluctara/static/js/panels/evs.js"
    text = evs_js.read_text(encoding="utf-8")
    assert "action: 'configure', sample_rate: 256.0" in text
