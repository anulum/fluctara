# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — What the outer layers add to every request
"""Request id, trace and access line of real requests, and what passes the layers untouched."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import pytest
import structlog
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route, WebSocketRoute
from starlette.testclient import TestClient
from starlette.websockets import WebSocket

from fluctara.logging import configure_logging
from fluctara.middleware.observability import (
    REQUEST_ID_HEADER,
    TRACEPARENT_HEADER,
    AccessLogMiddleware,
    RequestIDMiddleware,
    TraceparentMiddleware,
)
from fluctara.middleware.security_headers import CSP_HEADER, SecurityHeadersMiddleware

_DOWNLOAD = "/api/v1/public-purchases/downloads/secret-bearer"


async def _seen(request: Request) -> JSONResponse:
    """Answer with what the handler finds on the request and in its log context."""
    return JSONResponse(
        {
            "request_id": request.state.request_id,
            "trace_id": request.state.trace_id,
            "logged_trace": structlog.contextvars.get_contextvars().get("trace_id"),
        }
    )


async def _stream(_request: Request) -> StreamingResponse:
    """Answer in two parts."""

    async def parts() -> AsyncIterator[bytes]:
        yield b"one,"
        yield b"two"

    return StreamingResponse(parts(), status_code=206)


async def _broken(_request: Request) -> JSONResponse:
    raise RuntimeError("no answer")


async def _echo(socket: WebSocket) -> None:
    await socket.accept()
    await socket.send_text(await socket.receive_text())
    await socket.close()


def _client(started: list[str]) -> TestClient:
    """Build the server's order of layers around four routes and a start-up hook."""

    @asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        started.append("up")
        yield
        started.append("down")

    app = Starlette(
        routes=[
            Route("/seen", _seen),
            Route("/stream", _stream),
            Route("/broken", _broken),
            Route(_DOWNLOAD, _seen),
            WebSocketRoute("/echo", _echo),
        ],
        lifespan=lifespan,
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(TraceparentMiddleware)
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def access(caplog: pytest.LogCaptureFixture) -> Callable[[], list[dict[str, Any]]]:
    """Return the access lines written so far, through the server's own log configuration."""
    configure_logging("INFO")
    caplog.set_level(logging.INFO, logger="fluctara.access")

    def lines() -> list[dict[str, Any]]:
        return [record.msg for record in caplog.records if isinstance(record.msg, dict)]

    return lines


def _summary(lines: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [
        tuple(line[key] for key in ("method", "path", "status", "request_id")) for line in lines
    ]


def test_the_handler_the_answer_and_the_access_line_carry_the_same_ids(
    access: Callable[[], list[dict[str, Any]]],
) -> None:
    """A caller's id is kept, a missing one is made, and the log context ends with the request."""
    client = _client([])
    answer = client.get("/seen", headers={REQUEST_ID_HEADER: "from-the-caller"})
    own = client.get("/seen")
    seen = answer.json()
    assert seen["request_id"] == answer.headers[REQUEST_ID_HEADER] == "from-the-caller"
    assert seen["trace_id"] == seen["logged_trace"] == answer.headers[TRACEPARENT_HEADER][3:35]
    assert len(own.headers[REQUEST_ID_HEADER]) == 16
    assert _summary(access()) == [
        ("GET", "/seen", 200, "from-the-caller"),
        ("GET", "/seen", 200, own.headers[REQUEST_ID_HEADER]),
    ]
    assert all(entry["duration_ms"] >= 0 for entry in access())
    assert structlog.contextvars.get_contextvars() == {}


def test_a_streamed_answer_is_logged_once_with_its_status(
    access: Callable[[], list[dict[str, Any]]],
) -> None:
    """The line is written when the answer starts, not for each part."""
    client = _client([])
    answer = client.get("/stream")
    assert (answer.status_code, answer.text) == (206, "one,two")
    assert CSP_HEADER in answer.headers
    assert [line[:3] for line in _summary(access())] == [("GET", "/stream", 206)]


def test_the_access_line_hides_a_bearer_part_and_drops_line_breaks(
    access: Callable[[], list[dict[str, Any]]],
) -> None:
    """A log line holds neither a credential nor a second line."""
    client = _client([])
    client.get(_DOWNLOAD)
    client.get("/see%0An")
    assert [line[1] for line in _summary(access())] == [
        "/api/v1/public-purchases/downloads/[REDACTED]",
        "/seen",
    ]


def test_a_request_without_an_answer_writes_no_line_and_leaves_no_trace_behind(
    access: Callable[[], list[dict[str, Any]]],
) -> None:
    """The error page of the server is no answer of the route."""
    client = _client([])
    assert client.get("/broken").status_code == 500
    assert _summary(access()) == []
    assert structlog.contextvars.get_contextvars() == {}


def test_an_access_line_without_the_id_layer_says_so(
    access: Callable[[], list[dict[str, Any]]],
) -> None:
    """The layer also works on its own."""
    app = Starlette(routes=[Route("/stream", _stream)])
    app.add_middleware(AccessLogMiddleware)
    TestClient(app).get("/stream")
    assert _summary(access()) == [("GET", "/stream", 206, "-")]


def test_sockets_and_the_start_of_the_server_pass_untouched() -> None:
    """Only HTTP requests get headers, ids and lines."""
    started: list[str] = []
    with _client(started) as client, client.websocket_connect("/echo") as socket:
        socket.send_text("hello")
        assert socket.receive_text() == "hello"
    assert started == ["up", "down"]
