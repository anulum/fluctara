# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — How the layers hand a request on
"""A checked body reaches the route whole, sockets pass, and no layer wraps a request in a task."""

from __future__ import annotations

import asyncio

from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import WebSocketRoute
from starlette.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send
from starlette.websockets import WebSocket

from fluctara.middleware.auth import AuthMiddleware
from fluctara.middleware.input_validator import InputValidatorMiddleware
from fluctara.middleware.quota_manager import QuotaManagerMiddleware
from fluctara.server import create_app


def test_the_route_reads_the_checked_body_and_then_the_live_connection() -> None:
    """Three chunks arrive as one body; the hang-up after it still reaches the route."""
    arriving: list[Message] = [
        {"type": "http.request", "body": part, "more_body": more}
        for part, more in ((b"one ", True), (b"two ", True), (b"three", False))
    ]
    arriving.append({"type": "http.disconnect"})
    seen: list[object] = []

    async def receive() -> Message:
        return arriving.pop(0)

    async def send(_message: Message) -> None:
        return None

    async def route(scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope, receive)
        seen.extend([await request.body(), await request.is_disconnected()])
        seen.append((await receive())["type"] if arriving else "read")
        await PlainTextResponse("ok")(scope, receive, send)

    scope: Scope = {"type": "http", "method": "POST", "path": "/", "headers": []}
    asyncio.run(InputValidatorMiddleware(route)(scope, receive, send))
    assert seen == [b"one two three", True, "read"]


def test_a_socket_passes_the_guards_of_plain_requests() -> None:
    """Sockets sign in at their endpoint, so the three guards leave them alone."""

    async def echo(socket: WebSocket) -> None:
        await socket.accept()
        await socket.send_text(await socket.receive_text())
        await socket.close()

    app = Starlette(routes=[WebSocketRoute("/echo", echo)])
    app.add_middleware(InputValidatorMiddleware)
    app.add_middleware(QuotaManagerMiddleware)
    app.add_middleware(AuthMiddleware, secret="s" * 32)
    with TestClient(app).websocket_connect("/echo") as socket:
        socket.send_text("hello")
        assert socket.receive_text() == "hello"


def test_no_layer_of_the_server_opens_a_task_for_each_request() -> None:
    """``BaseHTTPMiddleware`` costs a task group and a queue in every layer that uses it."""
    layers = [layer.cls for layer in create_app().user_middleware]
    assert len(layers) >= 14
    wrapping = [
        cls for cls in layers if isinstance(cls, type) and issubclass(cls, BaseHTTPMiddleware)
    ]
    assert wrapping == []
