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

from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.unit._rr_series import rhythm

_APP = create_app()
_CLIENT = TestClient(_APP)
_ALICE = create_token("alice", _AUTH_SECRET)
_MALLORY = create_token("mallory", _AUTH_SECRET)
_RR = [810, 790, 820, 800, 805, 795, 815, 785, 825, 805]
#: A minute of a 0.1 Hz rhythm: long enough to be scored, so a 0 means "refused".
_RHYTHM = rhythm(60)


def _op(token: str, session_id: str, action: str, **extra: object) -> dict[str, Any]:
    with _CLIENT.websocket_connect(f"/ws/breath-pacer/{session_id}?token={token}") as ws:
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


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the pacer; the biometric choice has its own tests."""
    monkeypatch.setattr(
        "fluctara.ws.breath_pacer.biometric_choice_refusal_reason", lambda user_id: None
    )


class TestNativeSessionOwnership:
    def test_owner_reads_own_phase(self) -> None:
        sid = _start_session(_ALICE)
        phase = _op(_ALICE, sid, "phase")
        assert phase["type"] == "phase"
        assert phase["phase"] in {"inhale", "hold_in", "exhale", "hold_out"}

    def test_owner_adds_own_hrv(self) -> None:
        sid = _start_session(_ALICE)
        coherence = _op(_ALICE, sid, "hrv", rr_intervals_ms=_RHYTHM)
        assert coherence["type"] == "coherence"
        assert coherence["value"] > 0.0

    def test_malformed_hrv_scores_zero_and_keeps_the_socket(self) -> None:
        """Anything but finite positive milliseconds is refused, not raised."""
        sid = _start_session(_ALICE)
        for bad in (["800", 810], [800, -1], "800", None):
            assert _op(_ALICE, sid, "hrv", rr_intervals_ms=bad) == {
                "type": "coherence",
                "value": 0.0,
            }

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
        coherence = _op(_MALLORY, sid, "hrv", rr_intervals_ms=_RHYTHM)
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


class TestNativeSessionStart:
    def test_start_sends_the_patterns_ordered_phases(self) -> None:
        """The socket names each phase in order, so the sigh's second inhale is visible."""
        started = _op(_ALICE, "seed", "start", pattern_id="physiological_sigh")
        assert started["type"] == "started"
        assert started["phases"] == [["inhale", 1.5], ["inhale_top_up", 1.5], ["exhale", 6.0]]
        assert "timings" not in started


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
            _CLIENT.websocket_connect("/ws/breath-pacer/seed") as ws,
        ):
            ws.send_json({"action": "phase"})
            ws.receive_json()
