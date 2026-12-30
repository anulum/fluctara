# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unfiltered ASGI WebSocket frames
"""Drive actual authenticated ASGI sockets and expose every decoded server JSON frame."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import cast

from starlette.types import ASGIApp, Message, Scope

from fluctara.platform.auth import create_token, get_auth_secret


@dataclass
class JsonSocket:
    """A real ASGI connection's inbound and outbound wire queues."""

    inbound: asyncio.Queue[Message]
    outbound: asyncio.Queue[Message]

    async def send(self, payload: dict[str, object]) -> None:
        """Send one client JSON frame to the actual mounted handler."""
        await self.inbound.put({"type": "websocket.receive", "text": json.dumps(payload)})

    async def receive(self) -> object:
        """Return the next JSON value without filtering malformed or unexpected deliveries."""
        message = await asyncio.wait_for(self.outbound.get(), timeout=120)
        assert message["type"] == "websocket.send", message
        return cast(object, json.loads(message["text"]))


@asynccontextmanager
async def json_socket(
    app: ASGIApp, user: str, path: str, unread_frames: int = 0
) -> AsyncIterator[JsonSocket]:
    """Authenticate one actual endpoint, then disconnect and join its real application task.

    With ``unread_frames`` the connection takes no more than so many frames that the client
    has not read, like the network buffer of a client that has stopped.
    """
    socket = JsonSocket(asyncio.Queue(), asyncio.Queue(unread_frames))
    token = create_token(user, get_auth_secret())
    scope: Scope = {
        "type": "websocket",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "scheme": "ws",
        "path": path,
        "raw_path": path.encode(),
        "query_string": f"token={token}".encode(),
        "headers": [],
        "client": ("127.0.8.5", 12345),
        "server": ("127.0.0.1", 8000),
        "subprotocols": [],
        "state": {},
    }
    await socket.inbound.put({"type": "websocket.connect"})
    task = asyncio.ensure_future(app(scope, socket.inbound.get, socket.outbound.put))
    try:
        accepted = await asyncio.wait_for(socket.outbound.get(), timeout=120)
        assert accepted["type"] == "websocket.accept", accepted
        yield socket
    finally:
        await socket.inbound.put({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(task, timeout=120)
