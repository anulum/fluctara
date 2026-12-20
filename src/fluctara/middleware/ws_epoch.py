# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebSocket identity epoch and token expiry guard
"""Enforce token expiry and account identity epoch on every WebSocket frame boundary.

Revocation and expiry are re-verified off the event loop right before every
inbound ``websocket.receive`` frame reaches the handler and right before every
outbound ``websocket.send`` frame (including server heartbeats) reaches the
wire. Completely silent sockets with zero inbound or outbound traffic close on
their next frame or heartbeat.
"""

from __future__ import annotations

import time
from typing import Any

import anyio
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from starlette.websockets import WebSocketDisconnect

_POLICY_VIOLATION = 1008
_TOKEN_EXPIRED = 4401


def _lookup_session_epoch(user_id: str) -> int:
    """Resolve the user store and read ``session_epoch`` off the asyncio event loop."""
    from fluctara.platform.user_store_provider import get_user_store

    return get_user_store().session_epoch(user_id)


def _is_expired(state: dict[str, Any]) -> bool:
    """Return whether the socket's recorded token expiry has elapsed."""
    token_exp = state.get("token_exp")
    return (
        isinstance(token_exp, int | float)
        and not isinstance(token_exp, bool)
        and time.time() >= float(token_exp)
    )


class WebSocketEpochGuard:
    """Recheck authenticated token expiry and account epoch on every frame boundary."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap ``app`` with frame-boundary WebSocket expiry and epoch verification."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Proxy ASGI traffic, closing expired or revoked WebSockets at frame delivery."""
        if scope["type"] != "websocket":
            await self.app(scope, receive, send)
            return
        closed = False

        async def close_reason() -> int | None:
            """Check expiry on both sides of the account epoch lookup.

            Expiry takes precedence if the token lapses while the lookup is
            running. Without both an account and a recorded epoch, only the
            expiry check applies.
            """
            state: dict[str, Any] = scope.get("state", {})
            if _is_expired(state):
                return _TOKEN_EXPIRED
            user_id = state.get("user_id")
            epoch = state.get("security_epoch")
            if not isinstance(user_id, str) or not isinstance(epoch, int):
                return None
            current_epoch = await anyio.to_thread.run_sync(_lookup_session_epoch, user_id)
            if _is_expired(state):
                return _TOKEN_EXPIRED
            if epoch != current_epoch:
                return _POLICY_VIOLATION
            return None

        async def close_socket(code: int) -> None:
            """Mark the socket closed before awaiting I/O to prevent duplicate closes."""
            nonlocal closed
            if not closed:
                closed = True
                await send({"type": "websocket.close", "code": code})

        async def guarded_receive() -> Message:
            """Replace a refused incoming data frame with a disconnect carrying the close code."""
            message = await receive()
            if message["type"] == "websocket.receive":
                code = await close_reason()
                if code is not None:
                    await close_socket(code)
                    return {"type": "websocket.disconnect", "code": code}
            return message

        async def guarded_send(message: Message) -> None:
            """Check outgoing data before delivery and raise WebSocketDisconnect on refusal."""
            if message["type"] == "websocket.send":
                code = await close_reason()
                if code is not None:
                    await close_socket(code)
                    raise WebSocketDisconnect(code=code)
            if not closed:
                await send(message)

        await self.app(scope, guarded_receive, guarded_send)
