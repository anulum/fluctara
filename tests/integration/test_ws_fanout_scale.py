# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebSocket Fan-Out Isolation & Offload Tests
"""Real-ASGI tests for bounded per-connection send queues, drop-oldest metrics, and DB offload."""

from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.ws.group_session as ws_group
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sessions.group import GroupRoomManager
from fluctara.telemetry.metrics import WS_DROPPED_MESSAGES_TOTAL
from fluctara.ws.auth import authenticate_ws as orig_authenticate_ws
from fluctara.ws.group_session import (
    DEFAULT_SEND_QUEUE_MAXSIZE,
    GROUP_SESSION_PATH,
    dropped_messages_total,
    reset_dropped_messages_total,
)

_CLIENT_IP_SEQ = 0


@pytest.fixture(autouse=True)
def _isolate_ws_group_state() -> Any:
    """Reset module-level WS group state before and after every test for shard independence."""
    from fluctara.ws import backplane as bp_mod

    ws_group._room_clients.clear()
    ws_group.reset_db_executor()
    ws_group.reset_dropped_messages_total()
    bp_mod._active = None
    yield
    ws_group._room_clients.clear()
    ws_group.reset_db_executor()
    ws_group.reset_dropped_messages_total()
    bp_mod._active = None


class _AsgiWsClient:
    """Minimal ASGI WebSocket driver against the real ``create_app()`` instance."""

    def __init__(self, app: Any, token: str) -> None:
        """Create a real ``/ws/group`` ASGI connection driver for ``token``."""
        self._app = app
        self._token = token
        self._in_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._out_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._accepted = asyncio.Event()
        self._closed = asyncio.Event()
        self._stall_send: asyncio.Event | None = None
        self._fail_send = False
        global _CLIENT_IP_SEQ
        _CLIENT_IP_SEQ = (_CLIENT_IP_SEQ % 250) + 1
        self._client_ip = f"127.0.2.{_CLIENT_IP_SEQ}"
        self._task: asyncio.Task[None] | None = None

    def stall_outbound(self) -> asyncio.Event:
        """Pause outbound ``websocket.send`` delivery until the returned event is set."""
        release = asyncio.Event()
        self._stall_send = release
        return release

    def fail_outbound(self) -> None:
        """Cause every subsequent outbound ``websocket.send`` to fail like a broken TCP socket."""
        self._fail_send = True

    async def connect(self) -> None:
        """Start the real ASGI WebSocket task and wait for server acceptance."""
        scope: dict[str, Any] = {
            "type": "websocket",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "scheme": "ws",
            "path": "/ws/group",
            "raw_path": b"/ws/group",
            "query_string": f"token={self._token}".encode(),
            "headers": [],
            "client": (self._client_ip, 12345),
            "server": ("127.0.0.1", 8000),
            "subprotocols": [],
            "state": {},
        }
        await self._in_queue.put({"type": "websocket.connect"})

        async def receive() -> dict[str, Any]:
            return await self._in_queue.get()

        async def send(message: dict[str, Any]) -> None:
            msg_type = message["type"]
            if msg_type == "websocket.accept":
                self._accepted.set()
            elif msg_type == "websocket.send":
                if self._fail_send:
                    raise ConnectionResetError("broken peer socket")
                stall = self._stall_send
                if stall is not None:
                    await stall.wait()
                text = message.get("text")
                if isinstance(text, str):
                    await self._out_queue.put(json.loads(text))
            elif msg_type == "websocket.close":
                self._closed.set()

        self._task = asyncio.create_task(self._app(scope, receive, send))
        accepted_wait = asyncio.create_task(self._accepted.wait())
        done, _ = await asyncio.wait(
            {accepted_wait, self._task},
            timeout=30.0,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if not accepted_wait.done():
            accepted_wait.cancel()
            if self._task.done():
                exc = self._task.exception()
                raise RuntimeError(f"WebSocket task exited before accept: {exc!r}")
            raise TimeoutError("Timed out waiting for WebSocket accept")

    async def send_json(self, payload: dict[str, Any]) -> None:
        """Deliver one client text JSON frame into ``/ws/group``."""
        await self._in_queue.put({"type": "websocket.receive", "text": json.dumps(payload)})

    async def recv_type(self, wanted: str, timeout: float = 30.0) -> dict[str, Any]:
        """Read server JSON frames until one matches ``type == wanted``."""
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for frame type {wanted!r}")
            frame = await asyncio.wait_for(self._out_queue.get(), timeout=remaining)
            if frame.get("type") == wanted:
                return frame

    def drain_nowait(self) -> list[dict[str, Any]]:
        """Return all frames already delivered to this client without waiting."""
        items: list[dict[str, Any]] = []
        while not self._out_queue.empty():
            items.append(self._out_queue.get_nowait())
        return items

    async def close(self) -> None:
        """Send ASGI disconnect and wait cleanly for the server coroutine to exit."""
        if self._stall_send is not None:
            self._stall_send.set()
        await self._in_queue.put({"type": "websocket.disconnect", "code": 1000})
        if self._task is not None:
            await asyncio.wait_for(self._task, timeout=30.0)


def test_slow_client_never_stalls_fast_peers_and_drops_oldest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stalled TCP peer on real ``/ws/group`` never stalls fast peers and drops oldest frames.

    Metrics are enabled, so the same drops must reach the scraped registry counter.
    """
    monkeypatch.setenv("FLUCTARA_METRICS_ENABLED", "1")
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(ws_group, "_session_factory", factory)
    app = create_app()

    total_frames = DEFAULT_SEND_QUEUE_MAXSIZE + 25

    async def _exercise() -> tuple[float, int, list[str], list[str]]:
        reset_dropped_messages_total()
        host = _AsgiWsClient(app, create_token("ws-fanout-host", _AUTH_SECRET))
        slow = _AsgiWsClient(app, create_token("ws-fanout-slow", _AUTH_SECRET))
        fast = _AsgiWsClient(app, create_token("ws-fanout-fast", _AUTH_SECRET))
        await host.connect()
        await slow.connect()
        await fast.connect()
        try:
            await host.send_json({"action": "create", "protocol_id": "calm", "max_participants": 4})
            created = await host.recv_type("room_created")
            code = str(created["join_code"])

            await slow.send_json({"action": "join", "code": code, "display_name": "Slow"})
            await slow.recv_type("joined")
            await fast.send_json({"action": "join", "code": code, "display_name": "Fast"})
            await fast.recv_type("joined")
            # Drain participant_joined frames on slow so the stall begins cleanly on chat m0.
            await slow.recv_type("participant_joined")

            release = slow.stall_outbound()
            t0 = time.monotonic()
            for seq in range(total_frames):
                await host.send_json({"action": "chat", "text": f"m{seq}"})

            fast_texts: list[str] = []
            while len(fast_texts) < total_frames:
                frame = await fast.recv_type("chat", timeout=3.0)
                fast_texts.append(str(frame["text"]))
            fanout_elapsed = time.monotonic() - t0

            # Slow client is still blocked; fast peer already got every message!
            assert slow.drain_nowait() == []
            dropped_now = dropped_messages_total()

            # Unblock slow peer and collect what survived its bounded queue.
            release.set()
            expected_slow = 1 + DEFAULT_SEND_QUEUE_MAXSIZE
            slow_texts: list[str] = []
            while len(slow_texts) < expected_slow:
                frame = await slow.recv_type("chat", timeout=3.0)
                slow_texts.append(str(frame["text"]))
            return fanout_elapsed, dropped_now, fast_texts, slow_texts
        finally:
            await fast.close()
            await slow.close()
            await host.close()

    try:
        fanout_elapsed, dropped_now, fast_texts, slow_texts = asyncio.run(_exercise())
    finally:
        engine.dispose()

    assert fanout_elapsed < 1.0, f"Slow client stalled fast peer ({fanout_elapsed:.3f}s)"
    assert fast_texts == [f"m{i}" for i in range(total_frames)]
    expected_dropped = total_frames - 1 - DEFAULT_SEND_QUEUE_MAXSIZE
    assert dropped_now == expected_dropped
    scraped, _content_type = app.state.metrics.exposition()
    drop_line = f'{WS_DROPPED_MESSAGES_TOTAL}{{endpoint="{GROUP_SESSION_PATH}"}} '
    assert [
        float(line.rsplit(" ", 1)[1])
        for line in scraped.decode().splitlines()
        if line.startswith(drop_line)
    ] == [float(expected_dropped)]
    # Item m0 was already in-flight on the stalled send; the queue kept the newest 64 frames.
    assert slow_texts[0] == "m0"
    assert slow_texts[1:] == [
        f"m{i}" for i in range(total_frames - DEFAULT_SEND_QUEUE_MAXSIZE, total_frames)
    ]


def test_group_session_db_work_runs_off_the_asyncio_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``/ws/group`` actions must execute ``_session_factory`` on a worker thread, not the loop."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    session_threads: list[int] = []
    loop_threads: list[int] = []

    def _tracked_factory() -> Any:
        session_threads.append(threading.get_ident())
        return factory()

    async def _tracked_auth(ws: Any) -> str | None:
        loop_threads.append(threading.get_ident())
        return await orig_authenticate_ws(ws)

    monkeypatch.setattr(ws_group, "_session_factory", _tracked_factory)
    monkeypatch.setattr(ws_group, "authenticate_ws", _tracked_auth)

    app = create_app()
    token = create_token("ws-offload-host", _AUTH_SECRET)
    try:
        with TestClient(app) as client, client.websocket_connect(f"/ws/group?token={token}") as ws:
            ws.send_json({"action": "create", "protocol_id": "calm", "max_participants": 4})
            created = ws.receive_json()
            assert created["type"] == "room_created"
            ws.send_json({"action": "status"})
            status_msg = ws.receive_json()
            assert status_msg["type"] == "room_status"
            ws.send_json({"action": "end"})
            ended = ws.receive_json()
            assert ended["type"] == "session_ended"
    finally:
        engine.dispose()

    assert loop_threads
    assert session_threads
    assert set(session_threads).isdisjoint(set(loop_threads)), (
        "Group session DB work ran on the asyncio event loop thread!"
    )


def test_broken_outbound_peer_is_evicted_without_disrupting_room(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A peer whose outbound socket fails is evicted cleanly while other members keep receiving."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(ws_group, "_session_factory", factory)
    app = create_app()

    async def _exercise() -> list[str]:
        host = _AsgiWsClient(app, create_token("ws-dead-host", _AUTH_SECRET))
        broken = _AsgiWsClient(app, create_token("ws-dead-peer", _AUTH_SECRET))
        await host.connect()
        await broken.connect()
        try:
            await host.send_json({"action": "create", "protocol_id": "calm", "max_participants": 4})
            created = await host.recv_type("room_created")
            await broken.send_json(
                {"action": "join", "code": str(created["join_code"]), "display_name": "Broken"}
            )
            await broken.recv_type("joined")
            await host.recv_type("participant_joined")

            # Break the peer's outbound write path; writer task evicts it and exits.
            broken.fail_outbound()
            await host.send_json({"action": "chat", "text": "first"})
            got_first = await host.recv_type("chat")
            await asyncio.sleep(0.05)

            # A subsequent direct action from the broken peer hits closed mailbox cleanly.
            await broken.send_json({"action": "ping", "t0": 1})
            await asyncio.sleep(0.05)

            # Host keeps broadcasting and receiving normally.
            await host.send_json({"action": "chat", "text": "second"})
            got_second = await host.recv_type("chat")
            return [str(got_first["text"]), str(got_second["text"])]
        finally:
            await broken.close()
            await host.close()

    try:
        received = asyncio.run(_exercise())
    finally:
        engine.dispose()

    assert received == ["first", "second"]


def test_broken_socket_before_join_and_dead_room_view_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outbound failure outside a room and dead-peer room-view projection both clean up safely."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(ws_group, "_session_factory", factory)
    app = create_app()

    class _RoomChannels:
        """Record room subscribe and unsubscribe calls for this test."""

        def __init__(self) -> None:
            self.events: list[tuple[str, str]] = []

        async def subscribe_room(self, room_id: str) -> None:
            self.events.append(("sub", room_id))

        async def unsubscribe_room(self, room_id: str) -> None:
            self.events.append(("unsub", room_id))

        async def publish(
            self,
            kind: str,
            target: str | None,
            payload: dict[str, Any],
            *,
            exclude: str | None = None,
        ) -> None:
            del kind, target, payload, exclude

    channels = _RoomChannels()
    from fluctara.ws import backplane as bp_mod

    monkeypatch.setattr(bp_mod, "_active", channels)

    async def _exercise() -> str:
        # 1. Socket fails outbound before ever joining a room -> _evict_dead no-ops safely.
        solo = _AsgiWsClient(app, create_token("ws-solo-dead", _AUTH_SECRET))
        await solo.connect()
        try:
            solo.fail_outbound()
            await solo.send_json({"action": "ping", "t0": 1})
            await asyncio.sleep(0.05)
            assert ws_group._room_clients == {}
            assert channels.events == []
        finally:
            await solo.close()

        # 2. Sole member fails before room_view projection (announce_ended) -> room slot cleared.
        host = _AsgiWsClient(app, create_token("ws-end-dead", _AUTH_SECRET))
        await host.connect()
        try:
            await host.send_json({"action": "create", "protocol_id": "calm", "max_participants": 4})
            created = await host.recv_type("room_created")
            rid = str(created["room_id"])
            assert ("sub", rid) in channels.events
            host.fail_outbound()
            await ws_group.announce_ended(rid)
            for _ in range(20):
                if rid not in ws_group._room_clients and ("unsub", rid) in channels.events:
                    break
                await asyncio.sleep(0.01)
            assert rid not in ws_group._room_clients
            assert channels.events.count(("unsub", rid)) == 1
            await ws_group.announce_ended(rid)
            assert channels.events.count(("unsub", rid)) == 1
            return rid
        finally:
            await host.close()

    try:
        cleared = asyncio.run(_exercise())
    finally:
        engine.dispose()

    assert cleared
    assert cleared not in ws_group._room_clients


def test_rejoin_before_the_unsubscribe_task_keeps_the_channel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A join that lands before the deferred unsubscribe must keep the channel."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(ws_group, "_session_factory", factory)
    app = create_app()

    class _RoomChannels:
        def __init__(self) -> None:
            self.events: list[tuple[str, str]] = []

        async def subscribe_room(self, room_id: str) -> None:
            self.events.append(("sub", room_id))

        async def unsubscribe_room(self, room_id: str) -> None:
            self.events.append(("unsub", room_id))

        async def publish(
            self,
            kind: str,
            target: str | None,
            payload: dict[str, Any],
            *,
            exclude: str | None = None,
        ) -> None:
            del kind, target, payload, exclude

    channels = _RoomChannels()
    from fluctara.ws import backplane as bp_mod

    monkeypatch.setattr(bp_mod, "_active", channels)
    held: list[Any] = []
    seen: list[str] = []
    real_ensure = asyncio.ensure_future

    def _hold_unsubscribe(coro: Any, *args: Any, **kwargs: Any) -> Any:
        name = getattr(getattr(coro, "cr_code", None), "co_name", "")
        seen.append(name)
        if "unsubscribe" in name:
            held.append(coro)
            return asyncio.get_running_loop().create_future()
        return real_ensure(coro, *args, **kwargs)

    async def _exercise() -> str:
        host = _AsgiWsClient(app, create_token("ws-rejoin-host", _AUTH_SECRET))
        guest = _AsgiWsClient(app, create_token("ws-rejoin-guest", _AUTH_SECRET))
        await host.connect()
        await guest.connect()
        try:
            await host.send_json({"action": "create", "protocol_id": "calm", "max_participants": 4})
            created = await host.recv_type("room_created")
            rid = str(created["room_id"])
            code = str(created["join_code"])
            monkeypatch.setattr(asyncio, "ensure_future", _hold_unsubscribe)
            host.fail_outbound()
            await ws_group.announce_ended(rid)
            for _ in range(30):
                if held and rid not in ws_group._room_clients:
                    break
                await asyncio.sleep(0.01)
            assert held, f"the dead room did not defer its unsubscribe; saw {seen}"
            assert ("unsub", rid) not in channels.events
            assert rid not in ws_group._room_clients
            await guest.send_json({"action": "join", "code": code, "display_name": "Guest"})
            await guest.recv_type("joined")
            assert "ws-rejoin-guest" in ws_group._room_clients.get(rid, {})
            assert ws_group._room_channel_tasks
            for coro in held:
                await coro
            assert ("unsub", rid) not in channels.events
            assert rid in ws_group._room_clients
            return rid
        finally:
            monkeypatch.setattr(asyncio, "ensure_future", real_ensure)
            await guest.close()
            await host.close()

    try:
        cleared = asyncio.run(_exercise())
    finally:
        engine.dispose()
        ws_group._room_channel_tasks.clear()

    assert cleared


def test_cross_worker_leave_and_projection_eviction_mark_local_socket_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Remote-worker leave and room_view signals evict local mailboxes cleanly."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(ws_group, "_session_factory", factory)
    app = create_app()

    async def _exercise() -> tuple[dict[str, Any], dict[str, Any]]:
        host = _AsgiWsClient(app, create_token("ws-xwk-host", _AUTH_SECRET))
        guest_a = _AsgiWsClient(app, create_token("ws-xwk-guest-a", _AUTH_SECRET))
        guest_b = _AsgiWsClient(app, create_token("ws-xwk-guest-b", _AUTH_SECRET))
        await host.connect()
        await guest_a.connect()
        await guest_b.connect()
        try:
            await host.send_json({"action": "create", "protocol_id": "calm", "max_participants": 4})
            created = await host.recv_type("room_created")
            rid = str(created["room_id"])
            code = str(created["join_code"])
            await guest_a.send_json({"action": "join", "code": code, "display_name": "Guest A"})
            await guest_a.recv_type("joined")
            await host.recv_type("participant_joined")
            await guest_b.send_json({"action": "join", "code": code, "display_name": "Guest B"})
            await guest_b.recv_type("joined")
            await host.recv_type("participant_joined")
            await guest_a.recv_type("participant_joined")

            # 1. Remote worker relays participant_left(left=True) for guest_a.
            await ws_group._local_broadcast_room(
                rid,
                {"type": "participant_left", "user_id": "ws-xwk-guest-a", "left": True},
            )
            await guest_a.send_json({"action": "chat", "text": "after remote leave"})
            guest_a_err = await guest_a.recv_type("error")

            # 2. Host disconnects; guest_b leaves in DB; room_view evicts guest_b.
            await host.close()
            await asyncio.sleep(0.05)
            with factory() as db:
                GroupRoomManager(db=db).leave_room(rid, "ws-xwk-guest-b")
            await ws_group._project_room(rid, {"event": "ended", "reason": "host_left"})
            assert rid not in ws_group._room_clients
            await guest_b.send_json({"action": "chat", "text": "after remote view eviction"})
            guest_b_err = await guest_b.recv_type("error")
            return guest_a_err, guest_b_err
        finally:
            await guest_b.close()
            await guest_a.close()
            await host.close()

    try:
        guest_a_err, guest_b_err = asyncio.run(_exercise())
    finally:
        engine.dispose()

    assert guest_a_err == {"type": "error", "msg": "not in a room"}
    assert guest_b_err == {"type": "error", "msg": "not in a room"}


def test_db_executor_sizes_by_dialect_and_resizes_cleanly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SQLite serialises onto one offload thread; PostgreSQL uses four bounded workers."""
    import fluctara.db.engine as db_engine

    class _StubDialect:
        def __init__(self, name: str) -> None:
            self.name = name

    class _StubEngine:
        def __init__(self, name: str) -> None:
            self.dialect = _StubDialect(name)

    monkeypatch.setattr(ws_group, "_session_factory", ws_group._default_session_factory)
    try:
        monkeypatch.setattr(db_engine, "get_engine", lambda: _StubEngine("sqlite"))
        assert ws_group._db_worker_count() == 1
        ex_sqlite = ws_group._get_db_executor()
        assert ws_group._db_executor_workers == 1

        monkeypatch.setattr(db_engine, "get_engine", lambda: _StubEngine("postgresql"))
        assert ws_group._db_worker_count() == 4
        ex_pg = ws_group._get_db_executor()
        assert ex_pg is not ex_sqlite
        assert ws_group._db_executor_workers == 4
    finally:
        monkeypatch.undo()
        ws_group._get_db_executor()


def test_closed_mailbox_is_pruned_during_broadcast_and_room_view_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A mailbox that closes before eviction is pruned cleanly on broadcast and projection."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(ws_group, "_session_factory", factory)
    app = create_app()

    async def _exercise() -> None:
        host = _AsgiWsClient(app, create_token("ws-prune-host", _AUTH_SECRET))
        peer_a = _AsgiWsClient(app, create_token("ws-prune-a", _AUTH_SECRET))
        peer_b = _AsgiWsClient(app, create_token("ws-prune-b", _AUTH_SECRET))
        await host.connect()
        await peer_a.connect()
        await peer_b.connect()
        try:
            await host.send_json({"action": "create", "protocol_id": "calm", "max_participants": 4})
            created = await host.recv_type("room_created")
            rid = str(created["room_id"])
            code = str(created["join_code"])
            await peer_a.send_json({"action": "join", "code": code, "display_name": "Peer A"})
            await peer_a.recv_type("joined")
            await host.recv_type("participant_joined")
            await peer_b.send_json({"action": "join", "code": code, "display_name": "Peer B"})
            await peer_b.recv_type("joined")
            await host.recv_type("participant_joined")

            # Close peer_a mailbox without popping first so _local_broadcast_room prunes it.
            await ws_group._room_clients[rid]["ws-prune-a"].close()
            await ws_group._local_broadcast_room(
                rid, {"type": "chat", "user_id": "ws-prune-host", "text": "hello"}
            )
            assert "ws-prune-a" not in ws_group._room_clients[rid]

            # Mark peer_b mailbox closed without popping it first so _project_room prunes it.
            await ws_group._room_clients[rid]["ws-prune-b"].close()
            await ws_group._project_room(rid, {"event": "ended", "reason": "host_left"})
            assert "ws-prune-b" not in ws_group._room_clients.get(rid, {})
        finally:
            await peer_b.close()
            await peer_a.close()
            await host.close()

    try:
        asyncio.run(_exercise())
    finally:
        engine.dispose()


def test_disconnect_while_leave_reply_in_flight_exits_without_unhandled_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Broken TCP send during leave transitions Starlette to DISCONNECTED without crashing."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(ws_group, "_session_factory", factory)
    app = create_app()

    async def _exercise() -> None:
        host = _AsgiWsClient(app, create_token("ws-leave-race-host", _AUTH_SECRET))
        peer = _AsgiWsClient(app, create_token("ws-leave-race-peer", _AUTH_SECRET))
        await host.connect()
        await peer.connect()
        try:
            await host.send_json({"action": "create", "protocol_id": "calm", "max_participants": 4})
            created = await host.recv_type("room_created")
            await peer.send_json(
                {"action": "join", "code": str(created["join_code"]), "display_name": "Peer"}
            )
            await peer.recv_type("joined")
            await host.recv_type("participant_joined")
            # Fail outbound sends with ConnectionResetError so Starlette flips
            # application_state to DISCONNECTED during the reply write; the next
            # receive_json() iteration then raises WebSocketDisconnected.
            host.fail_outbound()
            await host.send_json({"action": "ping", "t0": 1.0})
            await asyncio.sleep(0.05)
            await host.send_json({"action": "leave"})
            await peer.recv_type("session_ended", timeout=30.0)
            assert host._task is not None
            await asyncio.wait_for(host._task, timeout=30.0)
        finally:
            await peer.close()

    try:
        asyncio.run(_exercise())
    finally:
        engine.dispose()


def test_stale_socket_blocked_from_sending_and_receiving_after_missed_leave_pubsub(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Removed sockets cannot send or receive protected traffic even when leave pub/sub is lost."""
    db_path = tmp_path / "group_missed_leave.sqlite"
    engine = create_engine(
        sqlite_url_for_path(db_path),
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(ws_group, "_session_factory", factory)
    app = create_app()

    async def _exercise() -> None:
        host = _AsgiWsClient(app, create_token("ws-miss-host", _AUTH_SECRET))
        guest_a = _AsgiWsClient(app, create_token("ws-miss-guest-a", _AUTH_SECRET))
        guest_b = _AsgiWsClient(app, create_token("ws-miss-guest-b", _AUTH_SECRET))
        guest_c = _AsgiWsClient(app, create_token("ws-miss-guest-c", _AUTH_SECRET))
        await host.connect()
        await guest_a.connect()
        await guest_b.connect()
        await guest_c.connect()
        try:
            await host.send_json({"action": "create", "protocol_id": "calm", "max_participants": 5})
            created = await host.recv_type("room_created")
            rid = str(created["room_id"])
            code = str(created["join_code"])

            for client, name in (
                (guest_a, "Guest A"),
                (guest_b, "Guest B"),
                (guest_c, "Guest C"),
            ):
                await client.send_json({"action": "join", "code": code, "display_name": name})
                await client.recv_type("joined")
                await host.recv_type("participant_joined")

            # Drain earlier join notifications on guest sockets before testing isolation.
            await asyncio.sleep(0.05)
            guest_a.drain_nowait()
            guest_b.drain_nowait()
            guest_c.drain_nowait()
            host.drain_nowait()

            # Remove Guest A and Guest B via a separate ORM session without emitting
            # any transient participant_left pub/sub broadcast.
            with factory() as other_db:
                mgr = GroupRoomManager(db=other_db)
                assert mgr.leave_room(rid, "ws-miss-guest-a") is not None
                assert mgr.leave_room(rid, "ws-miss-guest-b") is not None
                room = mgr.get_room(rid)
                assert room is not None
                assert not room.has_member("ws-miss-guest-a")
                assert not room.has_member("ws-miss-guest-b")
                assert room.has_member("ws-miss-guest-c")

            # Stale sockets are still locally registered because leave pub/sub was missed.
            assert "ws-miss-guest-a" in ws_group._room_clients[rid]
            assert "ws-miss-guest-b" in ws_group._room_clients[rid]

            # 1. Send guard: Guest A tries to chat -> fail closed off-loop, host sees nothing.
            await guest_a.send_json({"action": "chat", "text": "sneak-after-leave"})
            err = await guest_a.recv_type("error", timeout=3.0)
            assert err["msg"] == "not in a room"
            assert "ws-miss-guest-a" not in ws_group._room_clients[rid]
            await asyncio.sleep(0.05)
            assert host.drain_nowait() == []

            # 2. Local broadcast receive guard: Host chats -> Guest B receives NOTHING and
            #    is evicted; seated Guest C still receives it.
            await host.send_json({"action": "chat", "text": "host-only-secret"})
            host_echo = await host.recv_type("chat", timeout=3.0)
            assert host_echo["text"] == "host-only-secret"
            c_msg = await guest_c.recv_type("chat", timeout=3.0)
            assert c_msg["text"] == "host-only-secret"
            await asyncio.sleep(0.05)
            assert guest_b.drain_nowait() == []
            assert "ws-miss-guest-b" not in ws_group._room_clients[rid]

            # 3. Remote backplane receive guard (member_ids=None): remove Guest C in DB
            #    without participant_left, then deliver a remote room broadcast.
            with factory() as other_db:
                assert GroupRoomManager(db=other_db).leave_room(rid, "ws-miss-guest-c") is not None
            assert "ws-miss-guest-c" in ws_group._room_clients[rid]
            await ws_group._local_broadcast_room(
                rid,
                {"type": "chat", "user_id": "ws-miss-host", "text": "remote-worker-secret"},
            )
            host_remote = await host.recv_type("chat", timeout=3.0)
            assert host_remote["text"] == "remote-worker-secret"
            await asyncio.sleep(0.05)
            assert guest_c.drain_nowait() == []
            assert "ws-miss-guest-c" not in ws_group._room_clients[rid]
        finally:
            await guest_c.close()
            await guest_b.close()
            await guest_a.close()
            await host.close()

    try:
        asyncio.run(_exercise())
    finally:
        engine.dispose()


def test_real_redis_restart_resubscribes_sharded_room_channel(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A real redis-server restart causes WsBackplane to reconnect and re-subscribe rooms."""
    from fluctara.ws import backplane as bp_mod
    from fluctara.ws.backplane import WsBackplane, room_channel

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])

    def _start_redis() -> subprocess.Popen[str]:
        proc = subprocess.Popen(
            [
                "redis-server",
                "--bind",
                "127.0.0.1",
                "--port",
                str(port),
                "--save",
                "",
                "--appendonly",
                "no",
                "--dir",
                str(tmp_path),
                "--loglevel",
                "warning",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    return proc
            except OSError:
                time.sleep(0.05)
        proc.kill()
        proc.communicate()
        raise RuntimeError(f"redis-server failed to listen on 127.0.0.1:{port}")

    del bp_mod

    received: list[tuple[str, dict[str, Any]]] = []
    delivered = asyncio.Event()

    async def _fake_local_room(
        room_id: str,
        payload: dict[str, Any],
        exclude: str | None = None,
    ) -> None:
        del exclude
        received.append((room_id, payload))
        delivered.set()

    monkeypatch.setattr(ws_group, "_local_broadcast_room", _fake_local_room)

    proc: subprocess.Popen[str] | None = None

    async def _exercise() -> None:
        nonlocal proc
        proc = _start_redis()
        url = f"redis://127.0.0.1:{port}/0"
        sub = WsBackplane(url, reconnect_initial_s=0.05, reconnect_max_s=0.2)
        pub = WsBackplane(url)
        assert await sub.start()
        assert await pub.start()
        try:
            await sub.subscribe_room("room-restart-42")
            assert room_channel("room-restart-42") in sub.subscribed_room_channels
            await asyncio.sleep(0.1)

            # 1. Pre-restart sharded delivery works over real Redis.
            delivered.clear()
            await pub.publish("room", "room-restart-42", {"type": "chat", "text": "before"})
            await asyncio.wait_for(delivered.wait(), timeout=30.0)
            assert received[-1] == ("room-restart-42", {"type": "chat", "text": "before"})

            # 2. Kill and restart the real redis-server process on the same port.
            proc.terminate()
            proc.communicate(timeout=30.0)
            await asyncio.sleep(0.15)
            proc = _start_redis()

            # 3. Wait for sub to reconnect and re-subscribe its sharded room channel.
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                if sub.reconnect_count >= 1 and await sub.ready():
                    break
                await asyncio.sleep(0.05)
            assert sub.reconnect_count >= 1
            assert await sub.ready()
            assert room_channel("room-restart-42") in sub.subscribed_room_channels

            # 4. Publish via a fresh client on the restarted Redis and verify delivery.
            pub2 = WsBackplane(url)
            assert await pub2.start()
            try:
                await asyncio.sleep(0.1)
                delivered.clear()
                await pub2.publish("room", "room-restart-42", {"type": "chat", "text": "after"})
                await asyncio.wait_for(delivered.wait(), timeout=30.0)
                assert received[-1] == ("room-restart-42", {"type": "chat", "text": "after"})
            finally:
                await pub2.stop()
        finally:
            await pub.stop()
            await sub.stop()

    try:
        asyncio.run(_exercise())
    finally:
        if proc is not None:
            if proc.poll() is None:
                proc.terminate()
            # Reading to the end also closes the server's output pipes.
            proc.communicate(timeout=30.0)


def test_socket_without_a_send_method_fails_its_first_frame_and_is_evicted() -> None:
    """A socket with neither send_text nor send_json raises TypeError and is marked dead."""
    dead: list[str] = []
    # The constructor's annotation admits only a text or JSON sender. A caller that passes
    # anything else reaches the runtime guard, so the mailbox is built through an untyped view.
    untyped_mailbox: Callable[..., ws_group._ClientMailbox] = ws_group._ClientMailbox

    async def _exercise() -> bool:
        direct = untyped_mailbox(object(), maxsize=4, on_dead=lambda: None)
        with pytest.raises(TypeError, match="neither send_text nor send_json"):
            await direct._send_raw('{"type":"hello"}')
        mb = untyped_mailbox(object(), maxsize=4, on_dead=lambda: dead.append("dead"))
        mb.start()
        mb.send_direct({"type": "room_created", "room_id": "r-none"})
        for _ in range(200):
            if dead:
                break
            await asyncio.sleep(0.005)
        refused = mb.enqueue_text(json.dumps({"type": "chat", "seq": 0}))
        await mb.close(drain_timeout_s=0.5)
        return refused

    refused = asyncio.run(_exercise())
    assert dead == ["dead"]
    # The writer closed the mailbox after the failed send, so it takes no further frames.
    assert refused is False


def test_send_direct_priority_lane_survives_broadcast_flood() -> None:
    """Direct control replies are never dropped even when the broadcast queue overflows."""
    delivered: list[str] = []
    release = asyncio.Event()

    class _SlowTextWs:
        async def send_text(self, text: str) -> None:
            await release.wait()
            delivered.append(text)

    async def _exercise() -> None:
        mb = ws_group._ClientMailbox(_SlowTextWs(), maxsize=4, on_dead=lambda: None)
        mb.start()
        try:
            mb.send_direct({"type": "room_created", "room_id": "r-prio"})
            for seq in range(12):
                assert mb.enqueue_text(json.dumps({"type": "chat", "seq": seq}))
            release.set()
            await mb.close(drain_timeout_s=2.0)
        finally:
            release.set()

    asyncio.run(_exercise())
    parsed = [json.loads(frame) for frame in delivered]
    assert parsed[0] == {"type": "room_created", "room_id": "r-prio"}


def test_deleted_room_member_lookup_and_chat_rejection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Authoritative member lookup returns None for deleted rooms and chat refuses them."""
    from sqlalchemy import delete

    from fluctara.db.models import GenericStore
    from fluctara.sessions.group import GroupRoomManager
    from fluctara.ws.group_session import _mgr_room_member_ids

    db_path = tmp_path / "group_deleted_room.sqlite"
    engine = create_engine(
        sqlite_url_for_path(db_path),
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(ws_group, "_session_factory", factory)

    db = factory()
    try:
        assert _mgr_room_member_ids(GroupRoomManager(db), "missing-room-id") is None
    finally:
        db.close()

    app = create_app()

    async def _exercise() -> None:
        host = _AsgiWsClient(app, create_token("del-host", _AUTH_SECRET))
        guest = _AsgiWsClient(app, create_token("del-guest", _AUTH_SECRET))
        await host.connect()
        await guest.connect()
        try:
            await host.send_json({"action": "create", "protocol_id": "calm", "max_participants": 5})
            created = await host.recv_type("room_created")
            room_id = str(created["room_id"])
            code = str(created["join_code"])
            await guest.send_json({"action": "join", "code": code, "display_name": "Guest"})
            await guest.recv_type("joined")
            await host.recv_type("participant_joined")

            # Remove the persisted room record directly out-of-band.
            db2 = factory()
            try:
                db2.execute(
                    delete(GenericStore).where(
                        GenericStore.engine == "group",
                        GenericStore.entity_type == "room",
                        GenericStore.entity_id == room_id,
                    )
                )
                db2.commit()
            finally:
                db2.close()

            await guest.send_json({"action": "chat", "text": "hello-after-delete"})
            err = await guest.recv_type("error")
            assert err["msg"] == "not in a room"
        finally:
            await guest.close()
            await host.close()

    asyncio.run(_exercise())
    engine.dispose()
