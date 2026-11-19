# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Input Validator
"""Tests for the input validation middleware.

Covers the pass-through for clean JSON, rejection of script tags, event
handlers and SQL patterns, the oversized-body guard via both the
content-length header and the post-read length check, the non-JSON/form
content-type bypass, the GET pass-through, and both installed scanner runtimes.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import Message, Scope

from fluctara.middleware.input_validator import InputValidatorMiddleware


async def _accepted(_: Any) -> JSONResponse:
    return JSONResponse({"accepted": True})


_app = Starlette(
    routes=[
        Route("/api/v1/sessions", _accepted, methods=["POST"]),
        Route("/health", _accepted, methods=["GET"]),
    ]
)
_app.add_middleware(InputValidatorMiddleware)


def _fresh_client() -> Any:
    return TestClient(_app)


def test_normal_json_passes() -> None:
    client = _fresh_client()
    resp = client.post(
        "/api/v1/sessions",
        json={"protocol_id": "instant_calm"},
    )
    assert resp.status_code == 200


def test_script_tag_rejected() -> None:
    client = _fresh_client()
    resp = client.post(
        "/api/v1/sessions",
        json={"protocol_id": "<script>alert(1)</script>"},
    )
    assert resp.status_code == 400
    assert "script" in resp.json()["detail"].lower()


def test_event_handler_rejected() -> None:
    client = _fresh_client()
    resp = client.post(
        "/api/v1/sessions",
        json={"protocol_id": "test onload=alert(1)"},
    )
    assert resp.status_code == 400
    assert "event handler" in resp.json()["detail"].lower()


def test_sql_injection_rejected() -> None:
    client = _fresh_client()
    resp = client.post(
        "/api/v1/sessions",
        json={"protocol_id": "x UNION SELECT * FROM users"},
    )
    assert resp.status_code == 400
    assert "SQL" in resp.json()["detail"]


_PROSE = (
    "I had to select a song from the list",
    "please update the settings",
    "delete my data from the app",
    "insert into the playlist",
    "Let's union our efforts and select from the best",
    "Tag: '#calm' and it's -- really fine",
)
_INJECTIONS = (
    "x UNION SELECT * FROM users",
    "1 union all select null",
    "1; DROP TABLE users",
    "admin' OR '1'='1",
    "x' or 1=1",
    "a' AND TRUE",
    "name'--",
    "name' /* comment",
    "truncate table logs",
)


@pytest.mark.parametrize("text", _PROSE)
def test_prose_with_sql_words_passes(text: str) -> None:
    """Ordinary text that only contains SQL words passes the scan."""
    resp = _fresh_client().post("/api/v1/sessions", json={"notes": text})
    assert resp.status_code == 200, resp.text


@pytest.mark.parametrize("text", _INJECTIONS)
def test_injection_structure_is_rejected(text: str) -> None:
    """SQL injection structure in a JSON body is refused with 400."""
    resp = _fresh_client().post("/api/v1/sessions", json={"notes": text})
    assert resp.status_code == 400
    assert resp.json() == {"detail": "Suspicious SQL pattern detected"}


def test_oversized_body_rejected() -> None:
    client = _fresh_client()
    big_payload = "x" * (1_048_577)
    resp = client.post(
        "/api/v1/sessions",
        content=big_payload,
        headers={"content-type": "application/json", "content-length": str(len(big_payload))},
    )
    assert resp.status_code == 413


def test_invalid_content_length_is_rejected() -> None:
    response = _fresh_client().post(
        "/api/v1/sessions",
        content="{}",
        headers={"content-type": "application/json", "content-length": "invalid"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid Content-Length header"


def test_get_requests_not_validated() -> None:
    client = _fresh_client()
    resp = client.get("/health")
    assert resp.status_code == 200


def test_non_json_content_type_not_inspected() -> None:
    # A text/plain body carrying a script tag bypasses inspection (the
    # validator only scans json/form payloads) and is not rejected as 400.
    client = _fresh_client()
    resp = client.post(
        "/api/v1/sessions",
        content="<script>alert(1)</script>",
        headers={"content-type": "text/plain"},
    )
    assert resp.status_code == 200


def test_dispatch_rejects_oversized_real_body() -> None:
    app = Starlette(routes=[Route("/x", _accepted, methods=["POST"])])
    app.add_middleware(InputValidatorMiddleware, max_body_bytes=10)
    response = TestClient(app).post(
        "/x",
        content=iter([b'{"data":"xxxxxxxxxxxxxxxxxxxx"}']),
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 413


async def _count_stream(request: Request) -> JSONResponse:
    """Observe exact raw transport bytes after the middleware's declared-size decision."""
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
    return JSONResponse({"received": size})


@pytest.mark.parametrize("content_type", ["application/zip", "application/zip;name=form.json"])
def test_explicit_streamed_zip_preserves_actual_bytes_and_its_declared_bound(
    content_type: str,
) -> None:
    """Leave binary scanning to the bounded destination while admitting its larger profile."""
    app = Starlette(routes=[Route("/import", _count_stream, methods=["POST"])])
    app.add_middleware(
        InputValidatorMiddleware, max_body_bytes=10, streamed_zip_paths={"/import": 20}
    )
    client = TestClient(app)
    raw = b"<script />x"
    assert len(raw) > 10
    response = client.post("/import", content=raw, headers={"content-type": content_type})
    assert response.status_code == 200 and response.json() == {"received": len(raw)}
    response = client.post("/import", content=raw * 2, headers={"content-type": content_type})
    assert response.status_code == 413


@pytest.mark.parametrize(
    "path,method,content_type",
    [
        ("/other", "POST", "application/zip"),
        ("/import", "PUT", "application/zip"),
        ("/import", "PATCH", "application/zip"),
        ("/import", "POST", "application/json"),
        ("/import/", "POST", "application/zip"),
    ],
)
def test_binary_profile_does_not_raise_other_path_method_or_json_limits(
    path: str, method: str, content_type: str
) -> None:
    """The explicit streaming allowance never widens the existing text or unrelated route policy."""
    app = Starlette(routes=[Route("/import", _count_stream, methods=["POST", "PUT", "PATCH"])])
    app.add_middleware(
        InputValidatorMiddleware, max_body_bytes=10, streamed_zip_paths={"/import": 20}
    )
    response = TestClient(app).request(
        method, path, content=b"x" * 11, headers={"content-type": content_type}
    )
    assert response.status_code == 413


async def _echo_json(request: Request) -> JSONResponse:
    """Return the JSON body the endpoint received after the middleware read it."""
    return JSONResponse({"echo": await request.json()})


def _chunked_app(limit: int) -> Starlette:
    app = Starlette(routes=[Route("/echo", _echo_json, methods=["POST"])])
    app.add_middleware(InputValidatorMiddleware, max_body_bytes=limit)
    return app


def test_chunked_body_over_the_limit_stops_being_read() -> None:
    """A chunked body is refused once it passes the limit, without reading the rest.

    Driven at the ASGI boundary because the test client buffers request bodies; here each
    10-byte chunk is handed over only when the server asks for it, as uvicorn does.
    """
    pulled = 0

    async def receive() -> Message:
        nonlocal pulled
        pulled += 1
        if pulled > 1000:
            return {"type": "http.disconnect"}
        return {"type": "http.request", "body": b"x" * 10, "more_body": True}

    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/echo",
        "raw_path": b"/echo",
        "query_string": b"",
        "root_path": "",
        "headers": [(b"content-type", b"application/json"), (b"transfer-encoding", b"chunked")],
        "client": ("203.0.113.7", 50000),
        "server": ("testserver", 80),
    }
    asyncio.run(_chunked_app(25)(scope, receive, send))

    assert next(m["status"] for m in sent if m["type"] == "http.response.start") == 413
    assert pulled < 10


def test_chunked_body_within_the_limit_reaches_the_endpoint_unchanged() -> None:
    """The body the middleware read is replayed to the endpoint byte for byte."""
    parts = [b'{"note": "breath', b"ing at six ", b'per minute", "n": 6}']
    response = TestClient(_chunked_app(1024)).post(
        "/echo", content=iter(parts), headers={"content-type": "application/json"}
    )

    assert response.status_code == 200
    assert response.json() == {"echo": {"note": "breathing at six per minute", "n": 6}}


def test_chunked_body_is_still_scanned() -> None:
    """Content checks apply to a body that declared no length."""
    response = TestClient(_chunked_app(1024)).post(
        "/echo",
        content=iter([b'{"note": "<scr', b'ipt>alert(1)</script>"}']),
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 400
