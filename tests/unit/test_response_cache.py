# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Response Cache
"""Tests for the pure-ASGI response cache middleware.

Covers ETag and Cache-Control injection for small GET responses, 304 Not
Modified conditional handling, method/prefix/status/header bypasses, duplicate
header preservation, and bounded-memory streaming passthrough for large audio
exports and unknown-length chunked streams.
"""

from __future__ import annotations

import asyncio
import tracemalloc
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.types import Message, Receive, Scope, Send

from fluctara.db.engine import sqlite_url_for_path
from fluctara.middleware.response_cache import DEFAULT_MAX_CACHE_BYTES, ResponseCacheMiddleware


def _make_app(
    *,
    max_age: int = 0,
    prefix: str | None = None,
    private: bool = True,
    max_cache_bytes: int = DEFAULT_MAX_CACHE_BYTES,
) -> FastAPI:
    """Build a test FastAPI application wrapped in ``ResponseCacheMiddleware``."""
    app = FastAPI()
    app.add_middleware(
        ResponseCacheMiddleware,
        max_age=max_age,
        path_prefix=prefix,
        private=private,
        max_cache_bytes=max_cache_bytes,
    )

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
    async def stream() -> StreamingResponse:
        async def gen() -> AsyncIterator[str]:
            yield "hello "
            yield "world"

        return StreamingResponse(gen(), media_type="text/plain")

    @app.get("/audio-export")
    async def audio_export() -> StreamingResponse:
        async def gen() -> AsyncIterator[bytes]:
            chunk = bytes([0, 1]) * 32_768  # 64 KiB
            for _ in range(256):  # 16 MiB total
                yield chunk

        return StreamingResponse(gen(), media_type="audio/wav")

    @app.get("/large-chunked")
    async def large_chunked() -> StreamingResponse:
        async def gen() -> AsyncIterator[bytes]:
            chunk = b"x" * 65_536  # 64 KiB
            for _ in range(256):  # 16 MiB total, no Content-Length
                yield chunk

        return StreamingResponse(gen(), media_type="text/plain")

    @app.get("/declared-large")
    async def declared_large() -> Response:
        return Response(content=b"a" * 4096, media_type="application/json")

    @app.get("/no-store")
    async def no_store() -> Response:
        return JSONResponse({"secret": True}, headers={"Cache-Control": "private, no-store"})

    @app.get("/preset-etag")
    async def preset_etag() -> Response:
        return JSONResponse({"v": 1}, headers={"ETag": '"upstream-etag"'})

    @app.get("/multi-cookie")
    async def multi_cookie() -> Response:
        resp = JSONResponse({"cookies": 2})
        resp.set_cookie("a", "1")
        resp.set_cookie("b", "2")
        return resp

    return app


def test_etag_present() -> None:
    """Small JSON GET responses receive a quoted 16-hex ETag."""
    client = TestClient(_make_app())
    resp = client.get("/data")
    assert resp.status_code == 200
    assert resp.headers["ETag"].startswith('"')
    assert resp.headers["ETag"].endswith('"')
    assert len(resp.headers["ETag"]) == 18


def test_cache_control_no_cache_and_public_max_age() -> None:
    """``Cache-Control`` honours ``private`` and ``max_age`` settings."""
    resp = TestClient(_make_app(max_age=0)).get("/data")
    assert resp.headers["Cache-Control"] == "private, no-cache"

    resp_pub = TestClient(_make_app(max_age=300, private=False)).get("/data")
    assert resp_pub.headers["Cache-Control"] == "public, max-age=300"


def test_post_prefix_and_non_200_bypass() -> None:
    """Non-GET, non-matching prefix, and non-200 responses bypass caching."""
    client = TestClient(_make_app(prefix="/data"))
    assert "ETag" not in client.post("/submit").headers
    assert "ETag" not in client.get("/other").headers
    assert "ETag" in client.get("/data").headers

    created = TestClient(_make_app()).get("/created")
    assert created.status_code == 201
    assert "ETag" not in created.headers


def test_304_on_matching_etag_including_weak_and_list() -> None:
    """Matching strong, weak, wildcard, or list ``If-None-Match`` returns 304 without body."""
    client = TestClient(_make_app(max_age=60))
    resp1 = client.get("/data")
    etag = resp1.headers["ETag"]

    for header in (etag, f"W/{etag}", f'"other", {etag}', "*"):
        resp_304 = client.get("/data", headers={"If-None-Match": header})
        assert resp_304.status_code == 304
        assert resp_304.content == b""
        assert resp_304.headers["ETag"] == etag
        assert resp_304.headers["Cache-Control"] == "private, max-age=60"

    miss = client.get("/data", headers={"If-None-Match": '"0000000000000000"'})
    assert miss.status_code == 200
    assert miss.json() == {"value": 42}


def test_unknown_length_stream_of_unlisted_media_type_delivers_before_producer_finishes() -> None:
    """Unknown-length streams yield their first chunk promptly even for unlisted media types."""

    async def _run() -> None:
        release_second_chunk = asyncio.Event()
        first_chunk_delivered = asyncio.Event()
        delivered: list[bytes] = []
        headers_seen: dict[bytes, bytes] = {}

        inner = FastAPI()

        @inner.get("/slow-unlisted-stream")
        async def slow_stream() -> StreamingResponse:
            async def gen() -> AsyncIterator[bytes]:
                yield b"chunk-1\n"
                await release_second_chunk.wait()
                yield b"chunk-2\n"

            return StreamingResponse(gen(), media_type="application/x-custom-telemetry")

        mw = ResponseCacheMiddleware(inner, max_cache_bytes=1_048_576)
        scope: Scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/slow-unlisted-stream",
            "raw_path": b"/slow-unlisted-stream",
            "query_string": b"",
            "headers": [],
        }

        sent_req = False
        done_req = asyncio.Event()

        async def receive() -> Message:
            nonlocal sent_req
            if not sent_req:
                sent_req = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await done_req.wait()
            return {"type": "http.disconnect"}

        async def send(message: Message) -> None:
            if message["type"] == "http.response.start":
                for k, v in message.get("headers", ()):
                    headers_seen[k.lower()] = v
            elif message["type"] == "http.response.body":
                body = bytes(message.get("body", b""))
                if body:
                    delivered.append(body)
                    if body == b"chunk-1\n":
                        first_chunk_delivered.set()

        task = asyncio.create_task(mw(scope, receive, send))
        await asyncio.wait_for(first_chunk_delivered.wait(), timeout=2.0)
        assert delivered == [b"chunk-1\n"]
        assert b"etag" not in headers_seen
        release_second_chunk.set()
        await asyncio.wait_for(task, timeout=2.0)
        assert delivered == [b"chunk-1\n", b"chunk-2\n"]

    asyncio.run(_run())


def test_small_text_stream_without_content_length_bypasses_cache() -> None:
    """Unknown-length ``StreamingResponse`` bypasses ETag buffering even when small."""
    client = TestClient(_make_app())
    resp = client.get("/stream")
    assert resp.status_code == 200
    assert resp.text == "hello world"
    assert "ETag" not in resp.headers


def test_no_store_preset_etag_and_duplicate_headers_preserved() -> None:
    """Explicit ``no-store``, pre-existing ``ETag``, and multi-value headers are respected."""
    client = TestClient(_make_app())

    ns = client.get("/no-store")
    assert ns.status_code == 200
    assert "ETag" not in ns.headers
    assert "no-store" in ns.headers["Cache-Control"]

    pe = client.get("/preset-etag")
    assert pe.status_code == 200
    assert pe.headers["ETag"] == '"upstream-etag"'

    mc = client.get("/multi-cookie")
    assert mc.status_code == 200
    assert "ETag" in mc.headers
    cookies = mc.headers.get_list("set-cookie")
    assert len(cookies) == 2


def test_declared_content_length_above_bound_bypasses_cache() -> None:
    """Responses declaring ``Content-Length`` above ``max_cache_bytes`` bypass caching."""
    client = TestClient(_make_app(max_cache_bytes=1024))
    resp = client.get("/declared-large")
    assert resp.status_code == 200
    assert len(resp.content) == 4096
    assert "ETag" not in resp.headers


def _stream_through_asgi_and_measure_peak(
    middleware: ResponseCacheMiddleware,
    path: str,
) -> tuple[int, int, dict[bytes, bytes], int]:
    """Drive an ASGI GET directly and measure peak traced memory without buffering the result."""

    async def _run() -> tuple[int, int, dict[bytes, bytes], int]:
        total_bytes = 0
        status_code = 0
        resp_headers: dict[bytes, bytes] = {}
        scope: Scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("ascii"),
            "query_string": b"",
            "headers": [],
        }

        received = False
        disconnect = asyncio.Event()

        async def receive() -> Message:
            nonlocal received
            if not received:
                received = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await disconnect.wait()
            return {"type": "http.disconnect"}

        async def send(message: Message) -> None:
            nonlocal total_bytes, status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                for k, v in message.get("headers", ()):
                    resp_headers[k.lower()] = v
            elif message["type"] == "http.response.body":
                total_bytes += len(message.get("body", b""))

        tracemalloc.start()
        try:
            await middleware(scope, receive, send)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        return status_code, total_bytes, resp_headers, peak

    return asyncio.run(_run())


def test_large_audio_export_streams_with_bounded_memory() -> None:
    """A 16 MiB ``audio/wav`` export streams straight through with << 2 MiB peak memory."""
    app = _make_app(max_cache_bytes=262_144)
    # Build the raw ASGI middleware directly over FastAPI to measure middleware RAM accurately.
    inner = FastAPI()

    @inner.get("/audio-export")
    async def audio_export() -> StreamingResponse:
        async def gen() -> AsyncIterator[bytes]:
            chunk = bytes([0, 1]) * 32_768  # 64 KiB
            for _ in range(256):  # 16 MiB
                yield chunk

        return StreamingResponse(gen(), media_type="audio/wav")

    del app
    mw = ResponseCacheMiddleware(inner, max_cache_bytes=262_144)
    status_code, total_bytes, headers, peak = _stream_through_asgi_and_measure_peak(
        mw, "/audio-export"
    )
    assert status_code == 200
    assert total_bytes == 16 * 1024 * 1024
    assert b"etag" not in headers
    assert peak < 2 * 1024 * 1024, f"Streaming audio export buffered memory: peak={peak} bytes"


def test_large_unknown_length_chunked_stream_flushes_on_overflow_with_bounded_memory() -> None:
    """A 16 MiB chunked stream with no Content-Length flushes past ``max_cache_bytes`` cleanly."""
    inner = FastAPI()

    @inner.get("/large-chunked")
    async def large_chunked() -> StreamingResponse:
        async def gen() -> AsyncIterator[bytes]:
            chunk = b"z" * 65_536  # 64 KiB
            for _ in range(256):  # 16 MiB
                yield chunk

        return StreamingResponse(gen(), media_type="text/plain")

    mw = ResponseCacheMiddleware(inner, max_cache_bytes=262_144)
    status_code, total_bytes, headers, peak = _stream_through_asgi_and_measure_peak(
        mw, "/large-chunked"
    )
    assert status_code == 200
    assert total_bytes == 16 * 1024 * 1024
    assert b"etag" not in headers
    assert peak < 2 * 1024 * 1024, f"Chunked overflow stream buffered memory: peak={peak} bytes"


def test_non_http_and_malformed_content_length_and_invalid_config() -> None:
    """Non-HTTP scopes pass through, bad Content-Length bypasses, invalid bounds raise."""
    seen: list[str] = []

    async def dummy_app(scope: Scope, _receive: Receive, send: Send) -> None:
        seen.append(str(scope["type"]))
        if scope["type"] == "http":
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"content-length", b"not-a-number")],
                }
            )
            await send({"type": "http.response.body", "body": b"ok", "more_body": False})
            await send({"type": "http.response.trailers", "headers": []})

    mw = ResponseCacheMiddleware(dummy_app)

    async def _noop_receive() -> Message:
        return {"type": "lifespan.startup"}

    sent: list[Message] = []

    async def _capture_send(msg: Message) -> None:
        sent.append(msg)

    asyncio.run(mw({"type": "lifespan"}, _noop_receive, _capture_send))
    assert seen == ["lifespan"]

    asyncio.run(
        mw(
            {"type": "http", "method": "GET", "path": "/bad-cl", "headers": []},
            _noop_receive,
            _capture_send,
        )
    )
    assert sent[0]["type"] == "http.response.start"
    assert sent[-1]["type"] == "http.response.trailers"

    with pytest.raises(ValueError, match="max_age"):
        ResponseCacheMiddleware(dummy_app, max_age=-1)
    with pytest.raises(ValueError, match="max_cache_bytes"):
        ResponseCacheMiddleware(dummy_app, max_cache_bytes=0)


def test_non_no_store_cache_control_and_single_oversized_chunk_bypass() -> None:
    """Cacheable upstream ``Cache-Control`` still caches; first-chunk overflow bypasses."""
    app = FastAPI()
    app.add_middleware(ResponseCacheMiddleware, max_cache_bytes=128)

    @app.get("/cacheable-cc")
    async def cacheable_cc() -> Response:
        return JSONResponse({"ok": True}, headers={"Cache-Control": "public"})

    @app.get("/attachment")
    async def attachment() -> Response:
        return Response(
            content=b"csv,header\n1,2\n",
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="export.csv"'},
        )

    @app.get("/single-huge-chunk")
    async def single_huge_chunk() -> StreamingResponse:
        async def gen() -> AsyncIterator[bytes]:
            yield b"A" * 512

        return StreamingResponse(gen(), media_type="text/plain")

    @app.get("/inline-svg")
    async def inline_svg() -> Response:
        return Response(
            content=b"<svg/>",
            media_type="image/svg+xml",
            headers={"Content-Disposition": 'inline; filename="preview.svg"'},
        )

    @app.get("/te-chunked")
    async def te_chunked() -> Response:
        return Response(
            content=b"chunk",
            media_type="text/plain",
            headers={"Transfer-Encoding": "chunked"},
        )

    @app.get("/te-identity")
    async def te_identity() -> Response:
        return Response(
            content=b"plain",
            media_type="text/plain",
            headers={"Transfer-Encoding": "identity"},
        )

    client = TestClient(app)
    r1 = client.get("/cacheable-cc")
    assert r1.status_code == 200
    assert "ETag" in r1.headers
    assert r1.headers["Cache-Control"] == "public"

    att = client.get("/attachment")
    assert att.status_code == 200
    assert "ETag" not in att.headers

    r2 = client.get("/single-huge-chunk")
    assert r2.status_code == 200
    assert r2.content == b"A" * 512
    assert "ETag" not in r2.headers

    inline_resp = client.get("/inline-svg")
    assert inline_resp.status_code == 200
    assert "ETag" in inline_resp.headers
    inline_304 = client.get("/inline-svg", headers={"If-None-Match": inline_resp.headers["ETag"]})
    assert inline_304.status_code == 304

    chunked_resp = client.get("/te-chunked")
    assert chunked_resp.status_code == 200
    assert chunked_resp.content == b"chunk"
    assert "ETag" not in chunked_resp.headers

    identity_resp = client.get("/te-identity")
    assert identity_resp.status_code == 200
    assert "ETag" in identity_resp.headers


def test_misdeclared_small_content_length_overflow_flushes_safely() -> None:
    """If an upstream lies about ``Content-Length`` and overflows, flush straight through."""

    async def lying_app(_scope: Scope, _receive: Receive, send: Send) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [
                    (b"content-type", b"text/plain"),
                    (b"content-length", b"10"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": b"12345678", "more_body": True})
        await send({"type": "http.response.body", "body": b"abcdefghij", "more_body": False})

    async def _run() -> tuple[list[Message], bytes]:
        mw = ResponseCacheMiddleware(lying_app, max_cache_bytes=12)
        sent: list[Message] = []

        async def _recv() -> Message:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def _send(msg: Message) -> None:
            sent.append(msg)

        await mw({"type": "http", "method": "GET", "path": "/lie", "headers": []}, _recv, _send)
        body = b"".join(
            bytes(m.get("body", b"")) for m in sent if m["type"] == "http.response.body"
        )
        return sent, body

    sent, body = asyncio.run(_run())
    assert sent[0]["type"] == "http.response.start"
    assert body == b"12345678abcdefghij"


def test_production_app_caches_eligible_get_and_bypasses_real_audio_export(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production ``create_app()`` serves 304 on small GETs and streams real audio exports."""
    import uuid

    from fluctara.platform.auth import create_token, get_auth_secret
    from fluctara.server import create_app

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-response-cache-phi-key")
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.sqlite"))
    monkeypatch.setenv("FLUCTARA_DATABASE_URL", sqlite_url_for_path(tmp_path / "app.sqlite"))
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "test-response-cache-prod-secret-0123456789")

    app = create_app()
    token = create_token("cache-probe-user", get_auth_secret())
    auth_headers = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        # 1. Eligible small GET on production app receives ETag + Cache-Control and returns 304.
        r1 = client.get("/api/v1/devices/catalog", headers=auth_headers)
        assert r1.status_code == 200
        assert "ETag" in r1.headers
        assert "no-cache" in r1.headers.get("Cache-Control", "")

        r304 = client.get(
            "/api/v1/devices/catalog",
            headers={**auth_headers, "If-None-Match": r1.headers["ETag"]},
        )
        assert r304.status_code == 304
        assert r304.content == b""
        assert r304.headers["ETag"] == r1.headers["ETag"]
        assert "X-Content-Type-Options" in r304.headers

        # 2. Real audio export via production app streams audio/wav without ETag buffering.
        render = client.post(
            "/api/v1/audio/binaural",
            headers={**auth_headers, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "carrier_hz": 200.0,
                "beat_hz": 6.0,
                "duration_seconds": 1.0,
                "sample_rate": 44100,
                "amplitude": 0.4,
            },
        )
        assert render.status_code == 200
        assert render.headers["content-type"].startswith("audio/wav")
        op_id = render.headers.get("X-Fluctara-Operation-ID")
        assert op_id

        download = client.get(
            f"/api/v1/audio/operations/{op_id}/result",
            headers=auth_headers,
        )
        assert download.status_code == 200
        assert download.headers["content-type"].startswith("audio/wav")
        assert "ETag" not in download.headers
        assert "no-store" in download.headers.get("Cache-Control", "")
        assert download.content[:4] == b"RIFF"


def test_known_small_content_length_streaming_flushes_first_chunk_before_producer_resumes() -> None:
    """Accurate small Content-Length streams still flush their first record promptly."""
    import asyncio

    from fastapi import FastAPI
    from fastapi.responses import StreamingResponse

    from fluctara.middleware.response_cache import ResponseCacheMiddleware

    async def _run() -> None:
        release_second = asyncio.Event()
        first_record = b'{"seq":1}\n'
        second_record = b'{"seq":2}\n'
        total_len = str(len(first_record) + len(second_record))

        inner = FastAPI()

        @inner.get("/api/v1/stream-known-len")
        async def stream_known_len() -> StreamingResponse:
            async def _gen() -> AsyncIterator[bytes]:
                yield first_record
                await release_second.wait()
                yield second_record

            return StreamingResponse(
                _gen(),
                media_type="application/x-ndjson",
                headers={"Content-Length": total_len},
            )

        app = ResponseCacheMiddleware(inner, path_prefix="/api/v1/")
        sent: list[Message] = []
        first_body_seen = asyncio.Event()

        disconnect_event = asyncio.Event()

        async def _receive() -> Message:
            await disconnect_event.wait()
            return {"type": "http.disconnect"}

        async def _send(message: Message) -> None:
            sent.append(message)
            if message["type"] == "http.response.body" and message.get("body"):
                first_body_seen.set()

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/api/v1/stream-known-len",
            "raw_path": b"/api/v1/stream-known-len",
            "query_string": b"",
            "headers": [],
        }

        task = asyncio.create_task(app(scope, _receive, _send))
        # Record 1 MUST arrive BEFORE release_second is ever set (else producer stalls).
        await asyncio.wait_for(first_body_seen.wait(), timeout=2.0)
        assert sent[0]["type"] == "http.response.start"
        assert sent[0]["status"] == 200
        assert sent[1]["type"] == "http.response.body"
        assert sent[1]["body"] == first_record
        assert sent[1]["more_body"] is True
        release_second.set()
        await asyncio.wait_for(task, timeout=2.0)
        bodies = [m["body"] for m in sent if m["type"] == "http.response.body" and m.get("body")]
        assert b"".join(b for b in bodies if isinstance(b, bytes)) == first_record + second_record

    asyncio.run(_run())
