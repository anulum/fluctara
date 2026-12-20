# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Breath Pacer Compatibility Authorisation Tests
"""Two-token authorisation for the /api/v2/breath-pacer compat surface.

A single-token contract suite cannot see a cross-user boundary because the caller
and the subject are the same account. These tests hold two real bearer tokens —
ALICE and MALLORY — and prove that MALLORY, naming ALICE's ids, can neither read
nor write ALICE's stored resonance, her breath session (live HRV coherence), nor
her resonance test, and cannot start a session or test that binds to ALICE. The
owning account keeps full access, and the static / shared surfaces stay open.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.platform.auth import create_token
from fluctara.protocols.breath_pacer_compat import get_breath_pacer_compat_service
from fluctara.server import _AUTH_SECRET, create_app

_APP = create_app()
# No default Authorization header: every request carries its own principal.
_CLIENT = TestClient(_APP)

_ALICE = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
_MALLORY = {"Authorization": f"Bearer {create_token('mallory', _AUTH_SECRET)}"}

_RR = [810, 790, 820, 800, 805, 795, 815, 785, 825, 805]


@pytest.fixture(autouse=True)
def _biometric_choice_given(grant_biometrics: Callable[[str], None]) -> None:
    """Exercise the pacer with real grants, including both sides of an ownership check."""
    grant_biometrics("alice")
    grant_biometrics("mallory")


@pytest.fixture(autouse=True)
def _reset_service() -> None:
    """Clear the module-global singleton so ids never leak across tests."""
    service = get_breath_pacer_compat_service()
    service._sessions.clear()
    service._resonance_tests.clear()
    service._user_resonance_frequencies.clear()
    service._session_owner.clear()
    service._test_owner.clear()


def _start_session(headers: dict[str, str]) -> str:
    resp = _CLIENT.post(
        "/api/v2/breath-pacer/session/start",
        json={"pattern_id": "coherence", "duration_minutes": 5.0},
        headers=headers,
    )
    assert resp.status_code == 200
    return str(resp.json()["session_id"])


def _start_test(headers: dict[str, str]) -> str:
    resp = _CLIENT.post(
        "/api/v2/breath-pacer/resonance/test/start",
        json={"test_duration_per_frequency_seconds": 60.0, "baseline_duration_seconds": 60.0},
        headers=headers,
    )
    assert resp.status_code == 200
    return str(resp.json()["test_id"])


class TestGuard:
    def test_user_resonance_read_requires_token(self) -> None:
        assert _CLIENT.get("/api/v2/breath-pacer/resonance/user/alice").status_code == 401

    def test_session_start_requires_token(self) -> None:
        resp = _CLIENT.post(
            "/api/v2/breath-pacer/session/start",
            json={"pattern_id": "coherence", "duration_minutes": 5.0},
        )
        assert resp.status_code == 401

    def test_owner_can_disconnect_from_an_active_compatibility_stream(self) -> None:
        session_id = _start_session(_ALICE)
        token = create_token("alice", _AUTH_SECRET)

        with _CLIENT.websocket_connect(f"/api/v2/breath-pacer/ws/{session_id}?token={token}") as ws:
            update = ws.receive_json()

        assert update["type"] == "phase_update"
        assert update["user_id"] == "alice"

    def test_compatibility_stream_without_token_is_rejected(self) -> None:
        with (
            pytest.raises(WebSocketDisconnect) as rejected,
            _CLIENT.websocket_connect("/api/v2/breath-pacer/ws/seed"),
        ):
            pass

        assert rejected.value.code == 1008

    def test_stopped_session_stream_returns_its_real_summary(self) -> None:
        session_id = _start_session(_ALICE)
        stopped = _CLIENT.post(
            f"/api/v2/breath-pacer/session/{session_id}/stop",
            headers=_ALICE,
        )
        assert stopped.status_code == 200
        token = create_token("alice", _AUTH_SECRET)

        with _CLIENT.websocket_connect(f"/api/v2/breath-pacer/ws/{session_id}?token={token}") as ws:
            complete = ws.receive_json()

        assert complete["type"] == "session_complete"
        assert complete["summary"]["session_id"] == session_id


class TestUserResonanceBinding:
    def test_owner_reads_and_writes_own_resonance(self) -> None:
        saved = _CLIENT.post(
            "/api/v2/breath-pacer/resonance/user/alice",
            params={"frequency_hz": 0.08},
            headers=_ALICE,
        )
        assert saved.status_code == 200
        assert saved.json()["status"] == "saved"
        read = _CLIENT.get("/api/v2/breath-pacer/resonance/user/alice", headers=_ALICE)
        assert read.status_code == 200
        assert read.json()["resonance_frequency_hz"] == 0.08

    def test_foreign_read_is_forbidden(self) -> None:
        _CLIENT.post(
            "/api/v2/breath-pacer/resonance/user/alice",
            params={"frequency_hz": 0.08},
            headers=_ALICE,
        )
        assert (
            _CLIENT.get("/api/v2/breath-pacer/resonance/user/alice", headers=_MALLORY).status_code
            == 403
        )

    def test_foreign_write_is_forbidden_and_leaves_value_intact(self) -> None:
        _CLIENT.post(
            "/api/v2/breath-pacer/resonance/user/alice",
            params={"frequency_hz": 0.08},
            headers=_ALICE,
        )
        tamper = _CLIENT.post(
            "/api/v2/breath-pacer/resonance/user/alice",
            params={"frequency_hz": 0.15},
            headers=_MALLORY,
        )
        assert tamper.status_code == 403
        # ALICE's value is untouched.
        read = _CLIENT.get("/api/v2/breath-pacer/resonance/user/alice", headers=_ALICE)
        assert read.json()["resonance_frequency_hz"] == 0.08


class TestRecommendBinding:
    def test_recommend_without_user_id_is_open(self) -> None:
        resp = _CLIENT.get(
            "/api/v2/breath-pacer/recommend", params={"goal": "sleep"}, headers=_MALLORY
        )
        assert resp.status_code == 200
        assert resp.json()["user_resonance_applied"] is False

    def test_recommend_naming_own_id_is_allowed(self) -> None:
        resp = _CLIENT.get(
            "/api/v2/breath-pacer/recommend",
            params={"goal": "focus", "user_id": "alice"},
            headers=_ALICE,
        )
        assert resp.status_code == 200

    def test_recommend_naming_foreign_id_is_forbidden(self) -> None:
        resp = _CLIENT.get(
            "/api/v2/breath-pacer/recommend",
            params={"goal": "focus", "user_id": "alice"},
            headers=_MALLORY,
        )
        assert resp.status_code == 403


class TestSessionOwnership:
    def test_owner_operates_full_lifecycle(self) -> None:
        sid = _start_session(_ALICE)
        assert _CLIENT.get(f"/api/v2/breath-pacer/session/{sid}", headers=_ALICE).status_code == 200
        hrv = _CLIENT.post(
            f"/api/v2/breath-pacer/session/{sid}/hrv", json={"rr_intervals": _RR}, headers=_ALICE
        )
        assert hrv.status_code == 200
        assert (
            _CLIENT.post(f"/api/v2/breath-pacer/session/{sid}/pause", headers=_ALICE).status_code
            == 200
        )
        assert (
            _CLIENT.post(f"/api/v2/breath-pacer/session/{sid}/resume", headers=_ALICE).status_code
            == 200
        )
        assert (
            _CLIENT.post(f"/api/v2/breath-pacer/session/{sid}/stop", headers=_ALICE).status_code
            == 200
        )

    def test_foreign_read_is_not_found(self) -> None:
        sid = _start_session(_ALICE)
        assert (
            _CLIENT.get(f"/api/v2/breath-pacer/session/{sid}", headers=_MALLORY).status_code == 404
        )

    def test_foreign_hrv_write_is_rejected(self) -> None:
        sid = _start_session(_ALICE)
        resp = _CLIENT.post(
            f"/api/v2/breath-pacer/session/{sid}/hrv", json={"rr_intervals": _RR}, headers=_MALLORY
        )
        assert resp.status_code == 400

    def test_foreign_pause_resume_stop_are_rejected(self) -> None:
        sid = _start_session(_ALICE)
        assert (
            _CLIENT.post(f"/api/v2/breath-pacer/session/{sid}/pause", headers=_MALLORY).status_code
            == 400
        )
        assert (
            _CLIENT.post(f"/api/v2/breath-pacer/session/{sid}/resume", headers=_MALLORY).status_code
            == 400
        )
        assert (
            _CLIENT.post(f"/api/v2/breath-pacer/session/{sid}/stop", headers=_MALLORY).status_code
            == 404
        )
        # ALICE's session survived the foreign stop attempt (no DoS).
        assert _CLIENT.get(f"/api/v2/breath-pacer/session/{sid}", headers=_ALICE).status_code == 200

    def test_session_start_with_foreign_user_id_is_forbidden(self) -> None:
        resp = _CLIENT.post(
            "/api/v2/breath-pacer/session/start",
            params={"user_id": "alice"},
            json={"pattern_id": "coherence", "duration_minutes": 5.0},
            headers=_MALLORY,
        )
        assert resp.status_code == 403

    def test_session_start_with_own_user_id_is_allowed(self) -> None:
        resp = _CLIENT.post(
            "/api/v2/breath-pacer/session/start",
            params={"user_id": "alice"},
            json={"pattern_id": "coherence", "duration_minutes": 5.0},
            headers=_ALICE,
        )
        assert resp.status_code == 200


class TestResonanceTestOwnership:
    def test_owner_reads_and_drives_own_test(self) -> None:
        tid = _start_test(_ALICE)
        assert (
            _CLIENT.get(f"/api/v2/breath-pacer/resonance/test/{tid}", headers=_ALICE).status_code
            == 200
        )
        hrv = _CLIENT.post(
            f"/api/v2/breath-pacer/resonance/test/{tid}/hrv",
            json={"rr_intervals": _RR},
            headers=_ALICE,
        )
        assert hrv.status_code == 200

    def test_foreign_read_is_not_found(self) -> None:
        tid = _start_test(_ALICE)
        assert (
            _CLIENT.get(f"/api/v2/breath-pacer/resonance/test/{tid}", headers=_MALLORY).status_code
            == 404
        )

    def test_foreign_hrv_write_is_rejected(self) -> None:
        tid = _start_test(_ALICE)
        resp = _CLIENT.post(
            f"/api/v2/breath-pacer/resonance/test/{tid}/hrv",
            json={"rr_intervals": _RR},
            headers=_MALLORY,
        )
        assert resp.status_code == 400

    def test_test_start_with_foreign_user_id_is_forbidden(self) -> None:
        resp = _CLIENT.post(
            "/api/v2/breath-pacer/resonance/test/start",
            params={"user_id": "alice"},
            json={"test_duration_per_frequency_seconds": 60.0, "baseline_duration_seconds": 60.0},
            headers=_MALLORY,
        )
        assert resp.status_code == 403


class TestResonanceTestCompletionWriteBinding:
    def test_completed_test_writes_only_to_its_owner(self) -> None:
        # ALICE saves a distinctive resonance MALLORY must not be able to clobber.
        _CLIENT.post(
            "/api/v2/breath-pacer/resonance/user/alice",
            params={"frequency_hz": 0.05},
            headers=_ALICE,
        )
        # MALLORY runs and completes a test of her own — it may only rewrite MALLORY's
        # resonance, never ALICE's (the completion write is bound to the test owner).
        started = _CLIENT.post(
            "/api/v2/breath-pacer/resonance/test/start",
            json={
                "test_duration_per_frequency_seconds": 0.001,
                "baseline_duration_seconds": 0.001,
                "frequencies_to_test": [0.09, 0.12],
            },
            headers=_MALLORY,
        )
        tid = started.json()["test_id"]
        for _ in range(5):
            _CLIENT.post(
                f"/api/v2/breath-pacer/resonance/test/{tid}/hrv",
                json={"rr_intervals": _RR},
                headers=_MALLORY,
            )
        # ALICE's resonance is exactly what she set — MALLORY's completed test did not
        # reach across the boundary.
        alice_read = _CLIENT.get("/api/v2/breath-pacer/resonance/user/alice", headers=_ALICE)
        assert alice_read.json()["resonance_frequency_hz"] == 0.05


class TestWebSocketOwnership:
    def test_owner_streams_own_session(self) -> None:
        sid = _start_session(_ALICE)
        token = create_token("alice", _AUTH_SECRET)
        with (
            TestClient(_APP) as ws_client,
            ws_client.websocket_connect(f"/api/v2/breath-pacer/ws/{sid}?token={token}") as ws,
        ):
            message = ws.receive_json()
            assert message["type"] in {"phase_update", "session_complete"}
            if message["type"] == "phase_update":
                assert message["user_id"] == "alice"

    def test_foreign_stream_reports_not_found(self) -> None:
        sid = _start_session(_ALICE)
        token = create_token("mallory", _AUTH_SECRET)
        with (
            TestClient(_APP) as ws_client,
            ws_client.websocket_connect(f"/api/v2/breath-pacer/ws/{sid}?token={token}") as ws,
        ):
            message = ws.receive_json()
            assert message == {"error": "Session not found"}


class TestSharedSurfacesOpen:
    @pytest.mark.parametrize(
        "path",
        [
            "/api/v2/breath-pacer/status",
            "/api/v2/breath-pacer/patterns",
            "/api/v2/breath-pacer/patterns/coherence",
        ],
    )
    def test_static_surfaces_need_no_ownership(self, path: str) -> None:
        assert _CLIENT.get(path, headers=_MALLORY).status_code == 200
