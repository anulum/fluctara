# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Cymatics

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

_app = None
_client = None
_token = None


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client() -> TestClient:
    global _app, _client, _token
    if _app is None:
        _app = create_app()
    if _client is None:
        _client = TestClient(_app)
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    _client.headers["Authorization"] = f"Bearer {_token}"
    return _client


def test_ws_cymatics_configure() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "configure", "resolution": 64})
        resp = ws.receive_json()
        assert resp["type"] == "configured"
        assert resp["resolution"] == 64


def test_ws_cymatics_rejects_an_unauthenticated_upgrade() -> None:
    with (
        pytest.raises(WebSocketDisconnect) as rejected,
        _fresh_client().websocket_connect("/ws/cymatics"),
    ):
        pass

    assert rejected.value.code == 1008


def test_ws_cymatics_chladni() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "configure", "resolution": 32})
        ws.receive_json()

        ws.send_json({"action": "chladni", "m": 2, "n": 3, "frequency": 220.0})
        resp = ws.receive_json()
        assert resp["type"] == "chladni"
        assert resp["m"] == 2
        assert resp["n"] == 3
        assert "data" in resp


def test_ws_cymatics_chladni_default_engine() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "chladni"})
        resp = ws.receive_json()
        assert resp["type"] == "chladni"


def test_ws_cymatics_unknown_action() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


# ---------------------------------------------------------------------------
# faraday / lissajous / oscilloscope / spectrum visualisation modes
# Relocated from the dissolved test_ws_coverage.py bucket — the only cover of
# these four cymatics_stream action branches (ws/cymatics.py:47-94).
# ---------------------------------------------------------------------------


def test_ws_cymatics_faraday() -> None:
    """Engine auto-created when not pre-configured."""
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "faraday"})
        resp = ws.receive_json()
        assert resp["type"] == "faraday"
        assert "data" in resp


def test_ws_cymatics_faraday_with_params() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "configure", "resolution": 32})
        ws.receive_json()
        ws.send_json(
            {
                "action": "faraday",
                "frequency": 60.0,
                "amplitude": 0.5,
                "viscosity": 0.2,
            }
        )
        resp = ws.receive_json()
        assert resp["type"] == "faraday"


def test_ws_cymatics_lissajous() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "lissajous"})
        resp = ws.receive_json()
        assert resp["type"] == "lissajous"


def test_ws_cymatics_lissajous_with_params() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "configure", "resolution": 32})
        ws.receive_json()
        ws.send_json(
            {
                "action": "lissajous",
                "freq_x": 5.0,
                "freq_y": 7.0,
                "phase": 1.57,
            }
        )
        resp = ws.receive_json()
        assert resp["type"] == "lissajous"


def test_ws_cymatics_oscilloscope() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "oscilloscope"})
        resp = ws.receive_json()
        assert resp["type"] == "oscilloscope"


def test_ws_cymatics_oscilloscope_with_params() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "configure", "resolution": 32})
        ws.receive_json()
        ws.send_json(
            {
                "action": "oscilloscope",
                "frequencies": [20.0, 40.0],
                "duration_ms": 50.0,
                "sample_rate": 8000,
            }
        )
        resp = ws.receive_json()
        assert resp["type"] == "oscilloscope"


def test_ws_cymatics_spectrum_requires_a_source() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "spectrum"})
        resp = ws.receive_json()
        assert resp == {"type": "error", "msg": "Invalid cymatics request"}


def test_ws_cymatics_spectrum_with_frequencies() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "configure", "resolution": 32})
        ws.receive_json()
        ws.send_json(
            {
                "action": "spectrum",
                "frequencies": [10.0, 20.0, 30.0],
                "sample_rate": 8000,
            }
        )
        resp = ws.receive_json()
        assert resp["type"] == "spectrum"


@pytest.mark.parametrize(
    "payload",
    [
        {"action": "configure", "resolution": 2**60},
        {"action": "configure", "resolution": "32"},
        {"action": "chladni", "m": True},
        {"action": "chladni", "frequency": float("nan")},
        {"action": "faraday", "amplitude": -1.0},
        {"action": "lissajous", "n_points": -1},
        {"action": "oscilloscope", "frequencies": []},
        {"action": "oscilloscope", "frequencies": [1.0], "amplitudes": [1.0, 0.5]},
        {"action": "spectrum", "signal": [0.0, 0.0], "frequencies": [1.0]},
    ],
)
def test_ws_invalid_requests_preserve_last_valid_configuration(payload: dict[str, object]) -> None:
    """A refused request leaves the actual connection and configured grid usable."""
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "configure", "resolution": 16})
        assert ws.receive_json() == {"type": "configured", "resolution": 16}
        ws.send_json(payload)
        assert ws.receive_json() == {"type": "error", "msg": "Invalid cymatics request"}
        ws.send_json({"action": "chladni", "m": 2, "n": 3})
        result = ws.receive_json()
        assert result["resolution"] == 16
        assert len(result["data"]) == 16


@pytest.mark.parametrize(
    "text",
    [
        "{private-probe",
        "[]",
        "null",
        "42",
        "[" * 1100 + "]" * 1100,
        '{"action":"configure","resolution":' + "9" * 5000 + "}",
    ],
)
def test_ws_malformed_json_refuses_without_reflecting_input(text: str) -> None:
    """Malformed/nonobject/nested text yields fixed error and preserves the stream."""
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_text(text)
        assert ws.receive_json() == {"type": "error", "msg": "Invalid cymatics request"}
        ws.send_json({"action": "lissajous", "n_points": 2})
        assert len(ws.receive_json()["x"]) == 2


def test_ws_binary_and_oversized_messages_refuse_safely() -> None:
    """The text-JSON wire budget is enforced before JSON decoding/generation."""
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_bytes(b"private-probe")
        assert ws.receive_json() == {"type": "error", "msg": "Invalid cymatics request"}
        ws.send_text("x" * (8 * 1024 * 1024 + 1))
        assert ws.receive_json() == {"type": "error", "msg": "Invalid cymatics request"}
        ws.send_json({"action": ["private-probe"]})
        assert ws.receive_json() == {"type": "error", "msg": "Unknown cymatics action"}
        ws.send_json({"action": "spectrum", "signal": [0.0, 0.0], "sample_rate": 16})
        result = ws.receive_json()
        assert result["peak_frequency"] is None
        assert result["source"] == "supplied_signal"


def test_ws_grid_override_is_bounded_and_connection_local() -> None:
    """Distinct real accounts retain independent grids across overrides and reconnect."""
    from uuid import uuid4

    from fluctara.platform.user_store_provider import get_user_store

    client = _fresh_client()
    store = get_user_store()
    users = [
        store.create_user(
            f"cymatics-isolation-{uuid4().hex}@example.test",
            "Cymatics isolation account",
            "isolation-test-passphrase",
        )
        for _ in range(2)
    ]
    tokens = [
        create_token(user.id, _AUTH_SECRET, security_epoch=store.session_epoch(user.id))
        for user in users
    ]
    urls = [f"/ws/cymatics?token={token}" for token in tokens]
    assert users[0].id != users[1].id
    with (
        client.websocket_connect(urls[0]) as first,
        client.websocket_connect(urls[1]) as second,
    ):
        first.send_json({"action": "configure", "resolution": 16})
        first.receive_json()
        first.send_json({"action": "chladni", "resolution": 9, "m": 2, "n": 3})
        result = first.receive_json()
        assert result["resolution"] == 9
        assert result["data"][0][-1] == 1.0
        first.send_json({"action": "faraday", "amplitude": 0.25, "frequency": 0.0})
        assert first.receive_json()["resolution"] == 16
        second.send_json({"action": "chladni"})
        assert second.receive_json()["resolution"] == 128
    with client.websocket_connect(urls[0]) as reconnected:
        reconnected.send_json({"action": "chladni"})
        assert reconnected.receive_json()["resolution"] == 128


def test_ws_expired_token_closes_before_processing(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shared frame guard closes an authenticated socket on input after expiry."""
    client = _fresh_client()
    now = time.time()
    clock = SimpleNamespace(time=lambda: now)
    monkeypatch.setattr("fluctara.platform.auth.time", clock)
    monkeypatch.setattr("fluctara.middleware.ws_epoch.time", clock)
    token = create_token("cymatics-expiry-input", _AUTH_SECRET, ttl_s=2)
    with client.websocket_connect(f"/ws/cymatics?token={token}") as ws:
        ws.send_json({"action": "configure", "resolution": 8})
        assert ws.receive_json()["type"] == "configured"
        now += 3
        ws.send_json({"action": "chladni"})
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 4401


def test_ws_expiry_after_frame_admission_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    """The route refuses work when access expires just after frame admission."""
    client = _fresh_client()
    now = time.time()
    admission_clock_reads = 0

    def frame_time() -> float:
        nonlocal now, admission_clock_reads
        observed = now
        if admission_clock_reads:
            admission_clock_reads -= 1
            if admission_clock_reads == 0:
                now += 3
        return observed

    monkeypatch.setattr("fluctara.platform.auth.time", SimpleNamespace(time=lambda: now))
    monkeypatch.setattr("fluctara.middleware.ws_epoch.time", SimpleNamespace(time=frame_time))
    token = create_token("cymatics-expiry-at-route", _AUTH_SECRET, ttl_s=2)
    with client.websocket_connect(f"/ws/cymatics?token={token}") as ws:
        ws.send_json({"action": "configure", "resolution": 8})
        assert ws.receive_json()["type"] == "configured"
        # Admission checks expiry on both sides of the account epoch read.
        admission_clock_reads = 2
        ws.send_json({"action": "chladni"})
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 1008


def test_ws_expired_token_closes_before_output(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real calculation's delayed completion cannot emit after access expires."""
    from fluctara.cymatics.generator import CymaticsGenerator

    original = CymaticsGenerator.lissajous
    client = _fresh_client()
    now = time.time()
    clock = SimpleNamespace(time=lambda: now)
    monkeypatch.setattr("fluctara.platform.auth.time", clock)
    monkeypatch.setattr("fluctara.middleware.ws_epoch.time", clock)

    def delayed(
        self: CymaticsGenerator,
        freq_x: float = 3.0,
        freq_y: float = 4.0,
        phase: float = 0.0,
        n_points: int = 1000,
    ) -> dict[str, Any]:
        nonlocal now
        result = original(self, freq_x, freq_y, phase, n_points)
        now += 3
        return result

    monkeypatch.setattr(CymaticsGenerator, "lissajous", delayed)
    token = create_token("cymatics-expiry-output", _AUTH_SECRET, ttl_s=2)
    with client.websocket_connect(f"/ws/cymatics?token={token}") as ws:
        ws.send_json({"action": "lissajous", "n_points": 2})
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 1008


def test_ws_unexpected_kernel_fault_is_safe_and_connection_recovers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Inject a fault only after real success, then restore and repeat the real path."""
    from fluctara.cymatics.generator import CymaticsGenerator

    def broken(
        self: CymaticsGenerator, m: int = 3, n: int = 5, frequency: float = 440.0
    ) -> dict[str, Any]:
        raise RuntimeError("private kernel probe")

    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "chladni", "resolution": 8})
        assert ws.receive_json()["resolution"] == 8
        with monkeypatch.context() as fault:
            fault.setattr(CymaticsGenerator, "chladni", broken)
            ws.send_json({"action": "chladni"})
            assert ws.receive_json() == {"type": "error", "msg": "Cymatics generation failed"}
        ws.send_json({"action": "chladni", "resolution": 8})
        assert ws.receive_json()["resolution"] == 8


def test_ws_account_epoch_change_during_real_work_refuses_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A committed email-identity transition invokes the existing output epoch guard."""
    from uuid import uuid4

    from fluctara.cymatics.generator import CymaticsGenerator
    from fluctara.platform.user_store_provider import get_user_store

    store = get_user_store()
    user = store.create_user(
        f"cymatics-epoch-{uuid4().hex}@example.test",
        "Cymatics test account",
        "initial-test-passphrase",
    )
    token = create_token(user.id, _AUTH_SECRET, security_epoch=store.session_epoch(user.id))
    original = CymaticsGenerator.lissajous

    def rotate_after_calculation(
        self: CymaticsGenerator,
        freq_x: float = 3.0,
        freq_y: float = 4.0,
        phase: float = 0.0,
        n_points: int = 1000,
    ) -> dict[str, Any]:
        result = original(self, freq_x, freq_y, phase, n_points)
        issued = store.request_email_change(user.id, f"cymatics-new-{uuid4().hex}@example.test")
        assert issued is not None
        assert store.confirm_email_change(user.id, issued.new_email, issued.token) is not None
        assert store.session_epoch(user.id) == 1
        return result

    with _fresh_client().websocket_connect(f"/ws/cymatics?token={token}") as ws:
        ws.send_json({"action": "configure", "resolution": 8})
        assert ws.receive_json()["type"] == "configured"
        monkeypatch.setattr(CymaticsGenerator, "lissajous", rotate_after_calculation)
        ws.send_json({"action": "lissajous", "n_points": 2})
        with pytest.raises(WebSocketDisconnect) as revoked:
            ws.receive_json()
        assert revoked.value.code == 1008
