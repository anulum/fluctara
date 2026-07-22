# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native Breath-Pacer WebSocket Authorisation Tests
"""Two-token authorisation for the native breath-pacer WebSocket.

``/ws/breath-pacer/{session_id}`` drives a process-global ``BreathPacer``
shared by every socket. A session carries live HRV coherence — a biometric
signal — under an opaque id, so without owner-scoping any authenticated user
could read, tamper with or stop another user's session (or drive their
resonance test) by that id. Each test opens two real bearer tokens (alice, the
owner, and mallory, holding only her own) and asserts the boundary from the
wire: the owner operates on her session, a foreign caller is folded into the
same idle / not-found / no-active-test result, and a socket without a token is
rejected before any action is processed.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import fluctara.ws.breath_pacer as breath_pacer_ws
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_APP = create_app()
_ALICE = create_token("alice", _AUTH_SECRET)
_MALLORY = create_token("mallory", _AUTH_SECRET)
_RR = [810, 790, 820, 800, 805, 795, 815, 785, 825, 805]


@pytest.fixture(autouse=True)
def _reset_native_engine() -> Iterator[None]:
    """The engine is a module-global singleton; drop it so each test starts with
    an empty session/test store and coverage is order-independent."""
    breath_pacer_ws._engine = None
    yield
    breath_pacer_ws._engine = None


def _op(token: str, session_id: str, action: str, **extra: object) -> dict[str, Any]:
    with TestClient(_APP).websocket_connect(f"/ws/breath-pacer/{session_id}?token={token}") as ws:
        ws.send_json({"action": action, **extra})
        return cast("dict[Any, Any]", ws.receive_json())


def _start_session(token: str) -> str:
    started = _op(token, "seed", "start", pattern_id="coherence", duration_min=10)
    assert started["type"] == "started"
    return cast("str", started["session_id"])


def _start_resonance(token: str) -> str:
    started = _op(token, "seed", "resonance_start")
    assert started["type"] == "resonance_started"
    return cast("str", started["test_id"])


class TestNativeSessionOwnership:
    def test_owner_reads_own_phase(self) -> None:
        sid = _start_session(_ALICE)
        phase = _op(_ALICE, sid, "phase")
        assert phase["type"] == "phase"
        assert phase["phase"] in {"inhale", "hold_in", "exhale", "hold_out"}

    def test_owner_adds_own_hrv(self) -> None:
        sid = _start_session(_ALICE)
        coherence = _op(_ALICE, sid, "hrv", rr_intervals_ms=_RR)
        assert coherence["type"] == "coherence"
        assert coherence["value"] > 0.0

    def test_owner_stops_own_session(self) -> None:
        sid = _start_session(_ALICE)
        stopped = _op(_ALICE, sid, "stop")
        assert stopped["type"] == "stopped"
        assert stopped["session_id"] == sid

    def test_foreign_phase_is_idle(self) -> None:
        sid = _start_session(_ALICE)
        phase = _op(_MALLORY, sid, "phase")
        assert phase == {"type": "phase", "phase": "idle", "progress": 0.0}

    def test_foreign_hrv_is_rejected(self) -> None:
        sid = _start_session(_ALICE)
        coherence = _op(_MALLORY, sid, "hrv", rr_intervals_ms=_RR)
        assert coherence == {"type": "coherence", "value": 0.0}

    def test_foreign_stop_is_not_found(self) -> None:
        sid = _start_session(_ALICE)
        stopped = _op(_MALLORY, sid, "stop")
        assert stopped == {"type": "stopped", "error": "not found"}

    def test_foreign_stop_does_not_end_owner_session(self) -> None:
        sid = _start_session(_ALICE)
        _op(_MALLORY, sid, "stop")
        # The owner's session is untouched: she can still read a live phase.
        phase = _op(_ALICE, sid, "phase")
        assert phase["phase"] != "idle"


class TestNativeResonanceOwnership:
    def test_owner_drives_own_test(self) -> None:
        test_id = _start_resonance(_ALICE)
        result = _op(_ALICE, "seed", "resonance_hrv", test_id=test_id, rr_intervals_ms=_RR)
        assert result["type"] == "resonance_hrv"
        assert "frequency" in result

    def test_owner_advances_own_test(self) -> None:
        test_id = _start_resonance(_ALICE)
        result = _op(_ALICE, "seed", "resonance_advance", test_id=test_id)
        assert result["type"] == "resonance_advance"
        assert result["complete"] is False

    def test_foreign_resonance_hrv_is_rejected(self) -> None:
        test_id = _start_resonance(_ALICE)
        result = _op(_MALLORY, "seed", "resonance_hrv", test_id=test_id, rr_intervals_ms=_RR)
        assert result == {"type": "resonance_hrv", "error": "no active test"}

    def test_foreign_resonance_advance_is_rejected(self) -> None:
        test_id = _start_resonance(_ALICE)
        result = _op(_MALLORY, "seed", "resonance_advance", test_id=test_id)
        assert result == {"type": "resonance_advance", "error": "no active test"}


class TestNativeSharedSurfaces:
    def test_patterns_are_open(self) -> None:
        result = _op(_ALICE, "seed", "patterns")
        assert result["type"] == "patterns"
        assert "coherence" in result["patterns"]

    def test_unknown_action_reports_error(self) -> None:
        result = _op(_ALICE, "seed", "nonsense")
        assert result["type"] == "error"
        assert "unknown action" in result["msg"]


class TestNativeGuard:
    def test_socket_without_token_is_rejected(self) -> None:
        with (
            pytest.raises(WebSocketDisconnect),
            TestClient(_APP).websocket_connect("/ws/breath-pacer/seed") as ws,
        ):
            ws.send_json({"action": "phase"})
            ws.receive_json()
