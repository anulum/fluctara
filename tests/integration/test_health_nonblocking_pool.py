# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Non-Blocking Health Probe & ORM Pool Safety Tests
"""Integration and route-audit tests for non-blocking health probes and DB pool safety.

Verifies that:
1. Exhausting every slot in a file-backed SQLAlchemy ``QueuePool`` never freezes
   the asyncio event loop or stalls ``GET /health`` or sibling endpoints.
2. An unreachable ``QueuePool`` database degrades ``/health`` cleanly and quickly.
3. No registered ``async def`` API route calls synchronous SQLAlchemy ORM code on
   the event loop without explicit threadpool offloading via ``run_in_threadpool``.
4. ``/ws/group`` answers ``ping`` frames without checking out a database session.
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import textwrap
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import fluctara.db.engine as engine_mod
import fluctara.ws.group_session as ws_group
from fluctara.api.v1.registry import ROUTERS
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.ops.service_health import database_state, service_health
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

# Audited async routes whose dependency graph reaches ``get_db`` because they await
# asynchronous I/O (request streaming / WebSocket broadcasts) and explicitly offload
# their synchronous ORM work via ``starlette.concurrency.run_in_threadpool``.
_AUDITED_THREADPOOL_OFFLOADED_ASYNC_DB_ROUTES: frozenset[str] = frozenset(
    {
        "fluctara.api.v1.experience_bundles.import_experience",
        "fluctara.api.v1.groupsessions.adapt_room",
        "fluctara.api.v1.groupsessions.check_in",
        "fluctara.api.v1.groupsessions.delete_room",
        "fluctara.api.v1.groupsessions.end_room",
        "fluctara.api.v1.groupsessions.leave_room",
        "fluctara.api.v1.groupsessions.pause_room",
        "fluctara.api.v1.groupsessions.resume_room",
        "fluctara.api.v1.groupsessions.start_room",
        "fluctara.api.v1.order_checkout.polar_webhook",
        "fluctara.api.v1.purchase_access.create_public_purchase_redirect",
        "fluctara.api.v1.purchase_pages.submit_recovery",
        "fluctara.api.v1.withdrawal_pages.submit_withdrawal",
    }
)


@pytest.fixture
def restore_engine() -> Iterator[None]:
    """Save, dispose created test engines, and restore module-level DB globals."""
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    try:
        yield
    finally:
        current = engine_mod._engine
        if current is not None and current is not saved_engine:
            current.dispose()
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory


def _dep_reaches_get_db(dep: Any) -> bool:
    """Return True if a FastAPI Dependant tree depends on ``fluctara.db.deps.get_db``."""
    call = getattr(dep, "call", None)
    if call is get_db or getattr(call, "__name__", None) == "get_db":
        return True
    return any(_dep_reaches_get_db(sub) for sub in getattr(dep, "dependencies", ()))


def _calls_run_in_threadpool(func: Any) -> bool:
    """Return True if ``func``'s AST explicitly invokes ``run_in_threadpool``."""
    source = textwrap.dedent(inspect.getsource(func))
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == "run_in_threadpool":
                return True
            if isinstance(node.func, ast.Attribute) and node.func.attr == "run_in_threadpool":
                return True
    return False


def test_health_and_routes_stay_responsive_when_db_pool_is_exhausted(
    tmp_path: Path,
    restore_engine: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exhausting every QueuePool slot must not block ``/health`` or the event loop."""
    monkeypatch.setenv("FLUCTARA_DB_POOL_SIZE", "2")
    monkeypatch.setenv("FLUCTARA_DB_MAX_OVERFLOW", "0")
    monkeypatch.setenv("FLUCTARA_DB_POOL_TIMEOUT_S", "5.0")
    engine_mod.init_db(sqlite_url_for_path(tmp_path / "exhausted_pool.db"))
    engine = engine_mod.get_engine()

    token = create_token("pool-exhausted-user", _AUTH_SECRET)
    headers = {"Authorization": f"Bearer {token}"}
    held: list[Any] = []

    app = create_app()

    async def _exercise() -> tuple[httpx.Response, httpx.Response, float]:
        transport = httpx.ASGITransport(app=app)
        # ASGITransport omits startup. Run the server's route warm-up before
        # exhausting the pool so the timed pair sees the same app as production.
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=transport, base_url="http://testserver") as client,
        ):
            # Warm up Starlette's one-time middleware stack build before timing pool contention.
            warmup = await client.get("/health")
            assert warmup.status_code == 200
            # Check out and hold every single slot in the application QueuePool.
            held.extend([engine.connect(), engine.connect()])
            t0 = time.monotonic()
            health_resp, other_resp = await asyncio.gather(
                client.get("/health"),
                client.get("/api/v1/genus/tests", headers=headers),
            )
            elapsed = time.monotonic() - t0
        return health_resp, other_resp, elapsed

    try:
        health_resp, other_resp, elapsed = asyncio.run(_exercise())
    finally:
        for conn in held:
            conn.close()

    assert elapsed < 2.0, f"Event loop stalled under exhausted DB pool ({elapsed:.2f}s)"
    assert health_resp.status_code == 200
    body = health_resp.json()
    assert body["api"] == "ok"
    assert body["database"] == "ok"
    assert body["status"] == "ok"
    assert other_resp.status_code == 200


def test_health_and_waiting_pool_request_never_deadlock_event_loop(
    tmp_path: Path,
    restore_engine: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pooled request waiting on checkout alongside ``/health`` must complete cleanly."""
    monkeypatch.setenv("FLUCTARA_DB_POOL_SIZE", "1")
    monkeypatch.setenv("FLUCTARA_DB_MAX_OVERFLOW", "0")
    monkeypatch.setenv("FLUCTARA_DB_POOL_TIMEOUT_S", "5.0")
    engine_mod.init_db(sqlite_url_for_path(tmp_path / "release_midflight.db"))
    engine = engine_mod.get_engine()
    app = create_app()
    token = create_token("pool-smoke-user", _AUTH_SECRET)
    headers = {"Authorization": f"Bearer {token}"}

    held: list[Any] = []

    async def _exercise() -> tuple[httpx.Response, httpx.Response, float]:
        transport = httpx.ASGITransport(app=app)
        # ASGITransport omits startup. Run the server's route warm-up before
        # exhausting the pool so the timed pair sees the same app as production.
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=transport, base_url="http://testserver") as client,
        ):
            warmup = await client.get("/health")
            assert warmup.status_code == 200
            conn = engine.connect()
            held.append(conn)
            t0 = time.monotonic()

            async def _release_soon() -> None:
                await asyncio.sleep(0.15)
                conn.close()

            health_task = asyncio.create_task(client.get("/health"))
            db_task = asyncio.create_task(
                client.get("/api/v1/personalization/profile", headers=headers)
            )
            release_task = asyncio.create_task(_release_soon())
            health_resp, db_resp, _ = await asyncio.gather(health_task, db_task, release_task)
            elapsed = time.monotonic() - t0
        return health_resp, db_resp, elapsed

    try:
        health_resp, db_resp, elapsed = asyncio.run(_exercise())
    finally:
        for conn in held:
            if not conn.closed:
                conn.close()

    assert elapsed < 3.0, f"Concurrent health + pooled DB request stalled ({elapsed:.2f}s)"
    assert health_resp.status_code == 200
    assert health_resp.json()["status"] == "ok"
    assert db_resp.status_code == 200


def test_unreachable_queue_pool_database_degrades_health_fast(
    tmp_path: Path,
    restore_engine: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unreachable pooled SQLite engine reports ``unavailable`` without hanging."""
    import sqlalchemy

    bad_path = tmp_path / "missing_dir" / "nested" / "nope.db"
    broken_engine = sqlalchemy.create_engine(
        sqlite_url_for_path(bad_path),
        connect_args={"check_same_thread": False},
        pool_size=2,
        max_overflow=0,
        pool_timeout=5.0,
    )
    monkeypatch.setattr(engine_mod, "get_engine", lambda: broken_engine)
    t0 = time.monotonic()
    try:
        state = database_state()
        checks = service_health()
    finally:
        broken_engine.dispose()
    elapsed = time.monotonic() - t0

    assert elapsed < 2.0
    assert state == "unavailable"
    assert checks["database"] == "unavailable"
    assert checks["status"] == "degraded"
    assert checks["api"] == "ok"


# Not an integer, and not a hexadecimal substring: request and trace ids in the
# captured log are random hexadecimal, so a value such as "abc" can occur in them.
_MALFORMED_POOL_SIZE = "pool-size-not-an-integer"


def test_malformed_pool_size_starts_and_degrades_health(
    restore_engine: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A postgres URL with a non-integer ``FLUCTARA_DB_POOL_SIZE`` must not abort startup.

    ``/health`` reports the database degraded. The log names the exception
    class and not the setting or the URL. The malformed value contains letters
    outside hexadecimal, so a random request or trace id cannot contain it.
    """
    monkeypatch.setenv("FLUCTARA_DB_URL", "postgresql://fluctara.example/fluctara")
    monkeypatch.setenv("FLUCTARA_DB_POOL_SIZE", _MALFORMED_POOL_SIZE)
    engine_mod._engine = None
    engine_mod._SessionLocal = None
    with TestClient(create_app()) as client:
        response = client.get("/health")
    captured = capsys.readouterr().out
    assert response.status_code == 200
    body = response.json()
    assert body["database"] == "unavailable"
    assert body["status"] == "degraded"
    assert body["api"] == "ok"
    assert "process database open failed: ValueError" in captured
    assert _MALFORMED_POOL_SIZE not in captured
    assert "postgresql://fluctara.example/fluctara" not in captured


def test_health_route_is_sync_and_no_async_route_blocks_event_loop_on_get_db() -> None:
    """Every ``get_db`` route across ``ROUTERS`` and ``/health`` must be event-loop safe."""
    from fluctara.ops.service_health import probe_router

    probe_routes = list(probe_router(redis_configured=False).routes)
    health_routes = [r for r in probe_routes if isinstance(r, APIRoute) and r.path == "/health"]
    assert len(health_routes) == 1
    assert not inspect.iscoroutinefunction(health_routes[0].endpoint), (
        "/health must be a synchronous `def` endpoint so it runs in the worker threadpool"
    )

    found_async_db: dict[str, Any] = {}
    for lazy in ROUTERS:
        router = lazy.load()
        for route in router.routes:
            if not isinstance(route, APIRoute):
                continue
            if inspect.iscoroutinefunction(route.endpoint) and _dep_reaches_get_db(route.dependant):
                qual = f"{route.endpoint.__module__}.{route.endpoint.__name__}"
                found_async_db[qual] = route.endpoint

    unexpected = sorted(set(found_async_db) - _AUDITED_THREADPOOL_OFFLOADED_ASYNC_DB_ROUTES)
    assert not unexpected, (
        "Async routes depending on get_db must either be `def` endpoints or explicitly "
        f"offload ORM calls via run_in_threadpool: {unexpected}"
    )

    for qual, endpoint in sorted(found_async_db.items()):
        assert _calls_run_in_threadpool(endpoint), (
            f"Audited async DB route {qual} must offload synchronous DB work via run_in_threadpool"
        )


def test_ws_group_ping_does_not_open_db_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """``/ws/group`` ``ping`` heartbeats must reply without allocating a database session."""
    app = create_app()
    token = create_token("ws-ping-user", _AUTH_SECRET)

    def _forbid_session() -> Any:
        raise AssertionError("ping must not call _session_factory()")

    monkeypatch.setattr(ws_group, "_session_factory", _forbid_session)
    with TestClient(app) as client, client.websocket_connect(f"/ws/group?token={token}") as ws:
        ws.send_json({"action": "ping", "t0": 1234.5})
        reply = ws.receive_json()
    assert reply["type"] == "pong"
    assert reply["t0"] == 1234.5
    assert isinstance(reply["server_ms"], int)


@pytest.mark.asyncio
async def test_group_session_create_does_not_block_health_when_pool_is_held(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Holding a 1-slot file SQLite pool keeps WS room creation off-loop so /health stays fast."""
    import asyncio
    import time
    from typing import cast

    from fastapi import WebSocket
    from starlette.websockets import WebSocketDisconnect

    from fluctara.db import engine as engine_mod
    from fluctara.db.models import Base
    from fluctara.ws import group_session as gs_mod

    db_file = tmp_path / "ws_pool_starve.db"
    monkeypatch.setenv("FLUCTARA_DB_POOL_SIZE", "1")
    monkeypatch.setenv("FLUCTARA_DB_MAX_OVERFLOW", "0")
    monkeypatch.setenv("FLUCTARA_DB_POOL_TIMEOUT_S", "5.0")
    engine_mod.init_db(sqlite_url_for_path(db_file))
    Base.metadata.create_all(engine_mod.get_engine())

    # Hold the sole pool connection on the test side for 0.25 s.
    held = engine_mod.get_engine().connect()
    sent: list[dict[str, object]] = []
    inbox: asyncio.Queue[dict[str, object] | None] = asyncio.Queue()
    await inbox.put({"action": "create", "protocol_id": "alpha_relaxation"})
    await inbox.put(None)

    class _FakeWS:
        query_params: dict[str, str] = {}
        headers: dict[str, str] = {}
        cookies: dict[str, str] = {}
        # A Starlette socket exposes its application; this one has no metrics registry.
        app = SimpleNamespace(state=SimpleNamespace())

        async def accept(self) -> None:
            return None

        async def receive_json(self) -> dict[str, object]:
            item = await inbox.get()
            if item is None:
                raise WebSocketDisconnect()
            return item

        async def send_json(self, data: dict[str, object]) -> None:
            sent.append(data)

    async def _release_soon() -> None:
        await asyncio.sleep(0.25)
        held.close()

    async def _probe_event_loop() -> float:
        await asyncio.sleep(0.05)
        t0 = time.perf_counter()
        await asyncio.sleep(0.01)
        return time.perf_counter() - t0

    monkeypatch.setattr(gs_mod, "authenticate_ws", _async_return("ws-pool-user"))
    ws_task = asyncio.create_task(gs_mod.group_session_stream(cast(WebSocket, _FakeWS())))
    rel_task = asyncio.create_task(_release_soon())
    loop_lag = await _probe_event_loop()
    await asyncio.gather(ws_task, rel_task)

    assert loop_lag < 0.12, f"event loop stalled for {loop_lag:.3f}s while pool was held"
    assert any(msg.get("type") == "room_created" for msg in sent)


def _async_return(value: str) -> Any:
    async def _inner(*_args: object, **_kwargs: object) -> str:
        return value

    return _inner


def test_ws_group_create_feeling_and_rest_checkin_run_zero_sql_on_event_loop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real authenticated /ws/group create, feeling, and REST check-in run zero SQL on-loop."""
    import threading

    from sqlalchemy import event

    from fluctara.db import engine as engine_mod
    from fluctara.db.models import Base

    db_file = tmp_path / "ws_zero_onloop_sql.db"
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(db_file))
    engine_mod.init_db(sqlite_url_for_path(db_file))
    engine = engine_mod.get_engine()
    Base.metadata.create_all(engine)

    loop_tids: set[int] = set()
    sql_tids: list[int] = []

    def _before_cursor_execute(*_args: object) -> None:
        sql_tids.append(threading.get_ident())

    orig_project = ws_group._project_room

    async def _traced_project_room(room_id: str, signal: dict[str, Any]) -> None:
        loop_tids.add(threading.get_ident())
        await orig_project(room_id, signal)

    orig_stream = ws_group.group_session_stream

    async def _traced_stream(ws: Any) -> None:
        loop_tids.add(threading.get_ident())
        await orig_stream(ws)

    monkeypatch.setattr(ws_group, "_project_room", _traced_project_room)
    monkeypatch.setattr(ws_group, "group_session_stream", _traced_stream)

    app = create_app()
    user_id = "ws-feeling-user"
    token = create_token(user_id, _AUTH_SECRET)
    event.listen(engine, "before_cursor_execute", _before_cursor_execute)
    try:
        from fluctara.platform.auth import ACCESS_COOKIE

        peer_token = create_token("ws-feeling-peer", _AUTH_SECRET)
        with TestClient(app) as client:
            client.cookies.set(ACCESS_COOKIE, token)
            with client.websocket_connect("/ws/group") as ws:
                ws.send_json({"action": "create", "protocol_id": "alpha_relaxation"})
                created = ws.receive_json()
                assert created["type"] == "room_created"
                room_id = created["room_id"]
                join_code = created["join_code"]

                # Second member joins via REST so the room can start and receive check-ins.
                join_resp = client.post(
                    "/api/v1/sessions/group/rooms/join",
                    json={"code": join_code, "display_name": "Peer"},
                    headers={"Authorization": f"Bearer {peer_token}"},
                )
                assert join_resp.status_code == 200

                ws.send_json({"action": "feeling", "calm": 4, "alert": 2})
                feeling_msg = ws.receive_json()
                assert feeling_msg["type"] in ("feeling_update", "group_feeling")

                start_resp = client.post(
                    f"/api/v1/sessions/group/rooms/{room_id}/start",
                    json={"lead_seconds": 2},
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert start_resp.status_code == 200
                assert start_resp.json().get("started") is True
                _ = ws.receive_json()  # session_start broadcast

                resp = client.post(
                    f"/api/v1/sessions/group/rooms/{room_id}/checkin",
                    json={"calm": 5, "alert": 1},
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert resp.status_code == 200
                assert resp.json().get("checked_in") is True
                checkin_msg = ws.receive_json()
                assert checkin_msg["type"] in ("feeling_update", "group_feeling")

            health = client.get("/health")
            assert health.status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", _before_cursor_execute)

    assert loop_tids, "expected event-loop thread id to be recorded during /ws/group traffic"
    assert sql_tids, "expected real SQLite ORM statements during room create/feeling/check-in"
    on_loop_sql = [tid for tid in sql_tids if tid in loop_tids]
    assert on_loop_sql == [], (
        f"observed {len(on_loop_sql)} SQL statements executing on the event loop thread "
        f"(loop_tids={loop_tids}, total_sql={len(sql_tids)})"
    )
