# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sessions WebSocket Routes
"""Real-socket integration tests for ``/ws/sessions``."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.ws.sessions import broadcast_session_event


def _token(subject: str = "sessions-ws-user") -> str:
    return create_token(subject, _AUTH_SECRET)


def test_ws_sessions_rejects_unauthenticated_connection() -> None:
    """Connecting to ``/ws/sessions`` without credentials closes with code 1008."""

    client = TestClient(create_app())
    with pytest.raises(WebSocketDisconnect) as exc_info, client.websocket_connect("/ws/sessions"):
        pass
    assert exc_info.value.code == 1008


def test_ws_sessions_handles_ping_unknown_action_malformed_frames_and_broadcast() -> None:
    """Valid commands, unknown actions, bad frames, and live broadcasts work on one socket."""

    app = create_app()
    with (
        TestClient(app) as client,
        client.websocket_connect(f"/ws/sessions?token={_token()}") as ws,
    ):
        ws.send_json({"action": "ping"})
        assert ws.receive_json() == {"type": "pong"}

        ws.send_json({"action": "unknown_cmd"})
        assert ws.receive_json() == {
            "type": "error",
            "msg": "unknown action: unknown_cmd",
        }

        ws.send_json(["not-an-object"])
        assert ws.receive_json() == {
            "type": "error",
            "msg": "message must be a JSON object",
        }

        ws.send_text("{not-valid-json")
        assert ws.receive_json() == {
            "type": "error",
            "msg": "message must be a JSON object",
        }

        ws.send_bytes(b"\x00\x01")
        assert ws.receive_json() == {
            "type": "error",
            "msg": "message must be a JSON object",
        }

        assert client.portal is not None
        event: dict[str, object] = {"type": "session_started", "session_id": "sess-live-1"}
        client.portal.call(broadcast_session_event, event)
        assert ws.receive_json() == event

        ws.send_json({"action": "ping"})
        assert ws.receive_json() == {"type": "pong"}
