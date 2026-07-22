# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Response Cache
"""Tests for the response cache middleware.

Covers ETag generation, Cache-Control with both no-cache and max-age scopes,
the 304 Not Modified short-circuit on a matching If-None-Match, the method and
path-prefix bypasses, the non-200 bypass, and string-chunk encoding for
streaming response bodies.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse

from fluctara.middleware.response_cache import ResponseCacheMiddleware


def _make_app(max_age: int = 0, prefix: str | None = None) -> FastAPI:
    app = FastAPI()
    app.add_middleware(ResponseCacheMiddleware, max_age=max_age, path_prefix=prefix)

    @app.get("/data")
    async def data() -> Any:
        return {"value": 42}

    @app.post("/submit")
    async def submit() -> Any:
        return {"ok": True}

    @app.get("/other")
    async def other() -> Any:
        return {"other": True}

    @app.get("/created")
    async def created() -> Any:
        return JSONResponse({"new": True}, status_code=201)

    @app.get("/stream")
    async def stream() -> Any:
        async def gen() -> Any:
            yield "hello "
            yield "world"

        return StreamingResponse(gen(), media_type="text/plain")

    return app


def test_etag_present() -> None:
    client = TestClient(_make_app())
    resp = client.get("/data")
    assert resp.status_code == 200
    assert "ETag" in resp.headers


def test_cache_control_no_cache() -> None:
    client = TestClient(_make_app(max_age=0))
    resp = client.get("/data")
    assert "no-cache" in resp.headers.get("Cache-Control", "")


def test_cache_control_max_age() -> None:
    client = TestClient(_make_app(max_age=300))
    resp = client.get("/data")
    assert "max-age=300" in resp.headers.get("Cache-Control", "")


def test_post_not_cached() -> None:
    client = TestClient(_make_app())
    resp = client.post("/submit")
    assert "ETag" not in resp.headers


def test_prefix_filter() -> None:
    client = TestClient(_make_app(prefix="/data"))
    resp = client.get("/other")
    assert "ETag" not in resp.headers
    resp2 = client.get("/data")
    assert "ETag" in resp2.headers


def test_304_on_matching_etag() -> None:
    client = TestClient(_make_app())
    resp1 = client.get("/data")
    etag = resp1.headers["ETag"]
    resp2 = client.get("/data", headers={"If-None-Match": etag})
    assert resp2.status_code == 304


def test_non_200_not_cached() -> None:
    client = TestClient(_make_app())
    resp = client.get("/created")
    assert resp.status_code == 201
    assert "ETag" not in resp.headers


def test_str_chunks_encoded() -> None:
    client = TestClient(_make_app())
    resp = client.get("/stream")
    assert resp.status_code == 200
    assert resp.text == "hello world"
    assert "ETag" in resp.headers


def test_dispatch_encodes_raw_str_body_iterator() -> None:
    # Through ASGI, Starlette encodes streaming str chunks to bytes before the
    # middleware sees them. Driving dispatch() directly with a body_iterator
    # that yields str exercises the encode guard the transport path hides.
    async def run() -> Any:
        middleware = ResponseCacheMiddleware(app=None)

        async def gen() -> Any:
            yield "abc"
            yield "def"

        async def call_next(_request: Request) -> StreamingResponse:
            return StreamingResponse(gen())

        scope = {
            "type": "http",
            "method": "GET",
            "path": "/raw",
            "headers": [],
            "query_string": b"",
        }
        return await middleware.dispatch(Request(scope), call_next)

    response = asyncio.run(run())
    assert response.status_code == 200
    assert response.body == b"abcdef"
    assert response.headers["ETag"]
