# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebSocket identity epoch guard
"""Stop an already-open socket from doing work after an account identity change."""

from __future__ import annotations

from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send
from starlette.websockets import WebSocketDisconnect

_POLICY_VIOLATION = 1008


class WebSocketEpochGuard:
    """Recheck authenticated account epochs at every socket input and output."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Proxy ASGI traffic, closing stale authenticated WebSocket connections."""
        if scope["type"] != "websocket":
            await self.app(scope, receive, send)
            return
        closed = False

        def stale() -> bool:
            state: dict[str, Any] = scope.get("state", {})
            user_id = state.get("user_id")
            epoch = state.get("security_epoch")
            if not isinstance(user_id, str) or not isinstance(epoch, int):
                return False
            from fluctara.platform.user_store_provider import get_user_store

            return epoch != get_user_store().session_epoch(user_id)

        async def close_stale() -> None:
            nonlocal closed
            if not closed:
                closed = True
                await send({"type": "websocket.close", "code": _POLICY_VIOLATION})

        async def guarded_receive() -> Message:
            message = await receive()
            if message["type"] == "websocket.receive" and stale():
                await close_stale()
                return {"type": "websocket.disconnect", "code": _POLICY_VIOLATION}
            return message

        async def guarded_send(message: Message) -> None:
            if message["type"] == "websocket.send" and stale():
                await close_stale()
                raise WebSocketDisconnect(code=_POLICY_VIOLATION)
            if not closed:
                await send(message)

        await self.app(scope, guarded_receive, guarded_send)
