# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Lazarus Authorisation Tests
"""Two-token authorisation for the Lazarus healing protocol (REST + WebSocket).

Both ``/api/v1/lazarus/*`` and ``/ws/lazarus/{session_id}`` drive a process-global
``CoherenceHealingSimulator`` that carries live biometric-driven healing state — the coherence
order parameter Phi, per-layer activation and accumulating epigenetic markers —
under an opaque session id. Without owner-scoping any authenticated user could
read, mutate or stop another user's session on either surface. Each test opens two
real bearer tokens (alice, the owner, and mallory, holding only her own) and
asserts the boundary from the wire: the owner operates on her session, a foreign
caller folds into an inactive / no-session result, alice's session survives every
foreign attempt, and an unauthenticated caller is rejected before any action.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.coherencehealing.simulator import reset_shared_engine
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_APP = create_app()
_ALICE = create_token("alice", _AUTH_SECRET)
_MALLORY = create_token("mallory", _AUTH_SECRET)


@pytest.fixture(autouse=True)
def _reset_engines() -> Iterator[None]:
    """Both surfaces hold a module-global engine; drop them so each test starts
    with an empty session store and coverage is order-independent."""
    reset_shared_engine()
    yield
    reset_shared_engine()


def _hdr(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class TestLazarusRestOwnership:
    def _start(self, client: TestClient, token: str, target: str = "longevity") -> str:
        r = client.post(
            "/api/v1/lazarus/sessions/start", json={"target": target}, headers=_hdr(token)
        )
        assert r.status_code == 200
        return cast("str", r.json()["session_id"])

    def test_owner_reads_own_session(self) -> None:
        client = TestClient(_APP)
        sid = self._start(client, _ALICE)
        r = client.get("/api/v1/lazarus/session", headers=_hdr(_ALICE))
        assert r.status_code == 200
        body = r.json()
        assert body["active"] is True
        assert body["session_id"] == sid
        assert body["target"] == "longevity"

    def test_owner_updates_and_stops_own_session(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        client = TestClient(_APP)
        sid = self._start(client, _ALICE)
        r = client.post(
            "/api/v1/lazarus/sessions/update",
            json={"dt": 0.01, "biometric_coherence": 0.9},
            headers=_hdr(_ALICE),
        )
        assert r.status_code == 200
        assert "phi" in r.json()
        assert r.json()["provenance"] == "manual"
        r = client.post("/api/v1/lazarus/sessions/stop", headers=_hdr(_ALICE))
        assert r.json()["session_id"] == sid

    def test_foreign_read_is_inactive(self) -> None:
        client = TestClient(_APP)
        self._start(client, _ALICE)
        r = client.get("/api/v1/lazarus/session", headers=_hdr(_MALLORY))
        assert r.json() == {"active": False}

    def test_foreign_update_is_rejected(self, grant_biometrics: Callable[[str], None]) -> None:
        grant_biometrics("mallory")
        client = TestClient(_APP)
        self._start(client, _ALICE)
        r = client.post(
            "/api/v1/lazarus/sessions/update",
            json={"dt": 0.01, "biometric_coherence": 0.9},
            headers=_hdr(_MALLORY),
        )
        assert r.json() == {"error": "no active session"}

    def test_foreign_stop_is_rejected(self) -> None:
        client = TestClient(_APP)
        self._start(client, _ALICE)
        r = client.post("/api/v1/lazarus/sessions/stop", headers=_hdr(_MALLORY))
        assert r.json() == {"error": "no session"}

    def test_owner_session_survives_foreign_attempts(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("mallory")
        client = TestClient(_APP)
        sid = self._start(client, _ALICE)
        client.post(
            "/api/v1/lazarus/sessions/update",
            json={"dt": 0.01, "biometric_coherence": 0.9},
            headers=_hdr(_MALLORY),
        )
        client.post("/api/v1/lazarus/sessions/stop", headers=_hdr(_MALLORY))
        r = client.get("/api/v1/lazarus/session", headers=_hdr(_ALICE))
        body = r.json()
        assert body["active"] is True
        assert body["session_id"] == sid
        assert body["phi"] == 0.0  # never mutated by mallory

    def test_targets_catalogue_is_open(self) -> None:
        # The healing-target catalogue is a static, non-user resource.
        client = TestClient(_APP)
        r = client.get("/api/v1/lazarus/targets", headers=_hdr(_ALICE))
        assert r.status_code == 200
        assert "stress_reduction" in r.json()["targets"]

    def test_unauthenticated_is_rejected(self) -> None:
        client = TestClient(_APP)
        r = client.get("/api/v1/lazarus/session")
        assert r.status_code == 401


class TestLazarusWsOwnership:
    def _op(self, token: str, action: str, **extra: object) -> dict[str, Any]:
        with TestClient(_APP).websocket_connect(f"/ws/lazarus/seed?token={token}") as ws:
            ws.send_json({"action": action, **extra})
            return cast("dict[Any, Any]", ws.receive_json())

    def _start_ws(self, token: str, target: str = "immune_boost") -> str:
        started = self._op(token, "start", target=target)
        assert started["type"] == "started"
        return cast("str", started["session_id"])

    def test_owner_drives_own_session(self, grant_biometrics: Callable[[str], None]) -> None:
        grant_biometrics("alice")
        # A single socket: start, update and read status on the caller's session.
        with TestClient(_APP).websocket_connect(f"/ws/lazarus/seed?token={_ALICE}") as ws:
            ws.send_json({"action": "start", "target": "immune_boost"})
            sid = ws.receive_json()["session_id"]
            ws.send_json({"action": "update", "dt": 0.01, "biometric_coherence": 0.9})
            state = ws.receive_json()
            assert state["type"] == "state"
            assert state["provenance"] == "manual"
            assert "phi" in state and "error" not in state
            ws.send_json({"action": "status"})
            status = ws.receive_json()
            assert status["active"] is True
            ws.send_json({"action": "stop"})
            assert ws.receive_json()["session_id"] == sid

    def test_foreign_status_is_inactive(self) -> None:
        self._start_ws(_ALICE)
        assert self._op(_MALLORY, "status") == {"type": "status", "active": False}

    def test_foreign_update_is_rejected(self, grant_biometrics: Callable[[str], None]) -> None:
        grant_biometrics("mallory")
        self._start_ws(_ALICE)
        result = self._op(_MALLORY, "update", dt=0.01, biometric_coherence=0.9)
        assert result == {"type": "state", "error": "no active session"}

    def test_foreign_stop_is_rejected(self) -> None:
        self._start_ws(_ALICE)
        result = self._op(_MALLORY, "stop")
        assert result == {"type": "stopped", "error": "no session"}

    def test_owner_session_survives_foreign_attempts(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("mallory")
        self._start_ws(_ALICE)
        self._op(_MALLORY, "update", dt=0.01, biometric_coherence=0.9)
        self._op(_MALLORY, "stop")
        status = self._op(_ALICE, "status")
        assert status["active"] is True

    def test_unknown_action_reports_error(self) -> None:
        result = self._op(_ALICE, "nonsense")
        assert result["type"] == "error"
        assert "unknown action" in result["msg"]

    def test_socket_without_token_is_rejected(self) -> None:
        with (
            pytest.raises(WebSocketDisconnect),
            TestClient(_APP).websocket_connect("/ws/lazarus/seed") as ws,
        ):
            ws.send_json({"action": "status"})
            ws.receive_json()


def test_sensor_free_step_and_untrusted_measurement_labels() -> None:
    """A caller cannot assert measurement provenance or bypass the choice with zero."""
    client = TestClient(_APP)
    root = "/api/v1/lazarus/sessions"
    headers = _hdr(_ALICE)
    start = client.post(f"{root}/start", json={"target": "longevity"}, headers=headers)
    sid = start.json()["session_id"]
    forged = {"dt": 0.05, "provenance": "measured"}
    assert (
        client.post(f"{root}/update", json=forged, headers=headers).json()["provenance"]
        == "simulated"
    )
    zero = {**forged, "biometric_coherence": 0}
    assert client.post(f"{root}/update", json=zero, headers=headers).status_code == 403
    with client.websocket_connect(f"/ws/lazarus/{sid}?token={_ALICE}") as ws:
        ws.send_json({"action": "update", **forged})
        assert ws.receive_json()["provenance"] == "simulated"
        ws.send_json({"action": "update", **zero})
        assert "PUR-BIOMETRIC" in str(ws.receive_json())
        ws.send_json({"action": "stop"})
        assert ws.receive_json()["session_id"] == sid
    assert client.get("/api/v1/lazarus/session", headers=headers).json() == {"active": False}
