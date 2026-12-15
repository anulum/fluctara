# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test WebSocket Redis Backplane
"""Tests for the cross-worker WebSocket backplane.

Controlled ``redis.asyncio`` inputs exercise the import guard and connection
success and failure, envelope publishing, the reader loop with origin
filtering and malformed input, notification and room re-delivery,
module-level activation, and the FastAPI lifespan wiring.
The reader's control-frame and malformed-payload discard journeys additionally
use an actual disposable loopback Redis server and real SDK wire messages.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.models import Base
from fluctara.sessions.group import GroupRoomManager
from fluctara.ws import backplane, group_session, notifications
from fluctara.ws.backplane import CHANNEL, WsBackplane, make_lifespan, room_channel
from tests.group_clock_support import install_group_clock
from tests.unit._module_copy import fresh_copy
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget
from tests.ws_backplane_delivery_support import exercise_dispatch_guard
from tests.ws_backplane_discard_support import exercise_discarded_frames


class _FakePubSub:
    """Stands in for redis.asyncio PubSub: queue-fed listen, recorded closes."""

    def __init__(self) -> None:
        self.subscribed: list[str] = []
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.closed = False
        self.fail_subscribe = False

    async def subscribe(self, channel: str) -> None:
        if self.fail_subscribe:
            raise ConnectionError("no redis")
        self.subscribed.append(channel)

    async def unsubscribe(self, channel: str) -> None:
        self.subscribed = [ch for ch in self.subscribed if ch != channel]

    async def aclose(self) -> None:
        self.closed = True

    async def listen(self) -> Any:
        while True:
            yield await self.queue.get()


class _FakeRedis:
    """Stands in for the redis.asyncio client: records publishes and closes."""

    def __init__(self) -> None:
        self.published: list[tuple[str, str]] = []
        self.pubsub_obj = _FakePubSub()
        self.closed = False
        self.fail_publish = False
        self.fail_ping = False

    async def ping(self) -> bool:
        """Answer a PING or simulate loss of the Redis connection."""
        if self.fail_ping:
            raise ConnectionError("gone")
        return True

    def pubsub(self) -> _FakePubSub:
        return self.pubsub_obj

    async def publish(self, channel: str, data: str) -> None:
        if self.fail_publish:
            raise ConnectionError("gone")
        self.published.append((channel, data))

    async def aclose(self) -> None:
        self.closed = True


class _FakeAioredis:
    """Stands in for the ``redis.asyncio`` module surface the backplane uses."""

    def __init__(self, client: _FakeRedis) -> None:
        self.client = client
        self.urls: list[str] = []

    def from_url(self, url: str) -> _FakeRedis:
        self.urls.append(url)
        return self.client


@pytest.fixture()
def fake_redis(monkeypatch: pytest.MonkeyPatch) -> _FakeRedis:
    client = _FakeRedis()
    monkeypatch.setattr(backplane, "aioredis", _FakeAioredis(client), raising=False)
    monkeypatch.setattr(backplane, "HAS_REDIS", True)
    return client


class _FakeSocket:
    """Minimal WebSocket double for the ws registries."""

    def __init__(self, *, fail: bool = False) -> None:
        self.sent: list[dict[str, Any]] = []
        self.fail = fail

    async def send_json(self, payload: dict[str, Any]) -> None:
        if self.fail:
            raise RuntimeError("socket gone")
        self.sent.append(payload)


class TestStartStop:
    async def test_start_without_sdk_returns_false(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(backplane, "HAS_REDIS", False)
        bp = WsBackplane("redis://localhost:6379/0")
        assert await bp.start() is False
        assert bp.running is False

    async def test_start_subscribes_and_runs(self, fake_redis: _FakeRedis) -> None:
        bp = WsBackplane("redis://localhost:6379/0")
        assert await bp.start() is True
        assert fake_redis.pubsub_obj.subscribed == [CHANNEL]
        assert bp.running is True
        await bp.stop()
        assert bp.running is False
        assert fake_redis.pubsub_obj.closed is True
        assert fake_redis.closed is True

    async def test_ready_requires_subscriber_and_pong(self, fake_redis: _FakeRedis) -> None:
        """The probe requires both the subscriber task and a successful Redis round trip."""
        bp = WsBackplane("redis://localhost:6379/0")
        assert await bp.ready() is False
        assert await bp.start() is True
        try:
            assert await bp.ready() is True
            fake_redis.fail_ping = True
            assert await bp.ready() is False
        finally:
            await bp.stop()
        assert await bp.ready() is False

    async def test_start_connection_failure_degrades(self, fake_redis: _FakeRedis) -> None:
        fake_redis.pubsub_obj.fail_subscribe = True
        bp = WsBackplane("redis://localhost:6379/0")
        assert await bp.start() is False
        assert bp.running is False
        # The failed start cleaned up the half-open resources.
        assert fake_redis.closed is True

    async def test_stop_tolerates_close_errors(
        self, fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        bp = WsBackplane("redis://localhost:6379/0")
        assert await bp.start() is True

        async def _boom() -> None:
            raise ConnectionError("already gone")

        monkeypatch.setattr(fake_redis.pubsub_obj, "aclose", _boom)
        monkeypatch.setattr(fake_redis, "aclose", _boom)
        await bp.stop()
        assert bp.running is False

    async def test_stop_without_start_is_a_noop(self) -> None:
        bp = WsBackplane("redis://localhost:6379/0")
        await bp.stop()
        assert bp.running is False


class TestPublish:
    async def test_publish_envelope_shape(self, fake_redis: _FakeRedis) -> None:
        bp = WsBackplane("redis://localhost:6379/0")
        await bp.start()
        await bp.publish("room", "room-1", {"type": "chat"}, exclude="u2")
        await bp.stop()
        (channel, data), *_ = fake_redis.published
        assert channel == room_channel("room-1")
        envelope = json.loads(data)
        assert envelope == {
            "origin": bp.origin,
            "kind": "room",
            "target": "room-1",
            "exclude": "u2",
            "payload": {"type": "chat"},
        }

    async def test_publish_before_start_is_a_noop(self, fake_redis: _FakeRedis) -> None:
        bp = WsBackplane("redis://localhost:6379/0")
        await bp.publish("sessions", None, {"type": "event"})
        assert fake_redis.published == []

    async def test_publish_failure_is_swallowed(self, fake_redis: _FakeRedis) -> None:
        fake_redis.fail_publish = True
        bp = WsBackplane("redis://localhost:6379/0")
        await bp.start()
        await bp.publish("sessions", None, {"type": "event"})
        await bp.stop()
        assert fake_redis.published == []


class TestReaderLoop:
    async def _started(self, fake_redis: _FakeRedis) -> WsBackplane:
        bp = WsBackplane("redis://localhost:6379/0")
        assert await bp.start() is True
        return bp

    async def test_retired_sessions_envelope_is_ignored(
        self, fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A retired sessions envelope reaches no subscriber and leaves the reader running.

        A following user envelope must still arrive. The test fails if the reader
        dispatches ``sessions`` onto a local socket, and it fails if that envelope
        stops the reader before the next delivery.
        """
        user_socket = _FakeSocket()
        room_socket = _FakeSocket()
        monkeypatch.setattr(notifications, "_subscribers", {"u1": {user_socket}})
        monkeypatch.setattr(group_session, "_room_clients", {"r1": {"u1": room_socket}})
        bp = await self._started(fake_redis)
        retired = {
            "origin": "another-worker",
            "kind": "sessions",
            "target": "u1",
            "exclude": None,
            "payload": {"type": "session_started"},
        }
        await fake_redis.pubsub_obj.queue.put(
            {"type": "message", "data": json.dumps(retired).encode()}
        )
        await asyncio.sleep(0)
        assert user_socket.sent == []
        assert room_socket.sent == []
        assert bp.running is True
        await fake_redis.pubsub_obj.queue.put(
            {
                "type": "message",
                "data": json.dumps(
                    {
                        "origin": "another-worker",
                        "kind": "user",
                        "target": "u1",
                        "payload": {"type": "still-alive"},
                    }
                ).encode(),
            }
        )
        await asyncio.sleep(0)
        assert user_socket.sent == [{"type": "still-alive"}]
        assert room_socket.sent == []
        assert bp.running is True
        await bp.stop()

    async def test_own_origin_is_skipped(
        self, fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ws = _FakeSocket()
        monkeypatch.setattr(notifications, "_subscribers", {"u1": {ws}})
        bp = await self._started(fake_redis)
        envelope = {
            "origin": bp.origin,
            "kind": "user",
            "target": "u1",
            "payload": {"type": "echo"},
        }
        await fake_redis.pubsub_obj.queue.put({"type": "message", "data": json.dumps(envelope)})
        await asyncio.sleep(0)
        await bp.stop()
        assert ws.sent == []

    async def test_non_message_types_are_ignored(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Actual subscribe/unsubscribe frames do not stop or leak through the live reader."""
        await exercise_discarded_frames(tmp_path, monkeypatch, malformed=False)

    async def test_malformed_payloads_are_discarded(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Actual malformed wire payloads are absent from dispatch before the valid sentinel."""
        await exercise_discarded_frames(tmp_path, monkeypatch, malformed=True)


class TestDeliverLocal:
    async def test_user_kind_delivers_to_notifications(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ws = _FakeSocket()
        monkeypatch.setattr(notifications, "_subscribers", {"u1": {ws}})
        await backplane._deliver_local(
            {"kind": "user", "target": "u1", "payload": {"type": "notification"}}
        )
        assert ws.sent == [{"type": "notification"}]

    async def test_room_kind_honours_exclude(self, monkeypatch: pytest.MonkeyPatch) -> None:
        included, excluded = _FakeSocket(), _FakeSocket()
        monkeypatch.setattr(
            group_session, "_room_clients", {"r1": {"u1": included, "u2": excluded}}
        )
        await backplane._deliver_local(
            {"kind": "room", "target": "r1", "exclude": "u2", "payload": {"type": "chat"}}
        )
        assert included.sent == [{"type": "chat"}]
        assert excluded.sent == []

    async def test_an_explicit_leave_stops_delivery_on_every_worker(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A ``participant_left`` with ``left`` drops the leaver here too; presence does not."""
        stays, leaver = _FakeSocket(), _FakeSocket()
        clients = {"u1": stays, "u2": leaver}
        monkeypatch.setattr(group_session, "_room_clients", {"r1": clients})
        presence = {"type": "participant_left", "user_id": "u2"}
        await backplane._deliver_local({"kind": "room", "target": "r1", "payload": presence})
        assert "u2" in clients and leaver.sent == [presence]
        left = {"type": "participant_left", "user_id": "u2", "left": True}
        await backplane._deliver_local({"kind": "room", "target": "r1", "payload": left})
        assert "u2" not in clients and leaver.sent == [presence] and stays.sent[-1] == left

    async def test_a_deleted_room_is_dropped_on_every_worker_after_the_frame(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``room_deleted`` reaches each socket here, then the room has none on this worker."""
        first, second = _FakeSocket(), _FakeSocket()
        registry = {"r1": {"u1": first, "u2": second}, "r2": {"u1": _FakeSocket()}}
        monkeypatch.setattr(group_session, "_room_clients", registry)
        deleted = {"type": "room_deleted", "room_id": "r1"}
        await backplane._deliver_local({"kind": "room", "target": "r1", "payload": deleted})
        assert first.sent == [deleted] and second.sent == [deleted]
        assert set(registry) == {"r2"}

    async def test_room_kind_with_non_string_exclude_sends_to_all(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        first, second = _FakeSocket(), _FakeSocket()
        monkeypatch.setattr(group_session, "_room_clients", {"r1": {"u1": first, "u2": second}})
        await backplane._deliver_local(
            {"kind": "room", "target": "r1", "exclude": 7, "payload": {"type": "chat"}}
        )
        assert first.sent == [{"type": "chat"}]
        assert second.sent == [{"type": "chat"}]

    async def test_room_view_projects_each_member_from_the_stored_room(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A score-free signal becomes each local member's own view; strangers get nothing."""
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(bind=engine)
        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        db = factory()
        mgr = GroupRoomManager(db=db)
        rid = mgr.create_room("host").room_id
        for uid in ("host", "sharer", "other"):
            mgr.join_room(rid, uid, uid)
        mgr.update_evs(rid, "sharer", 42.0)
        mgr.set_share(rid, "sharer", "host")
        db.close()
        sockets = {uid: _FakeSocket() for uid in ("host", "sharer", "other", "stranger")}
        gone = _FakeSocket(fail=True)
        clients = {**sockets, "gone": gone}
        mgr_db = factory()
        GroupRoomManager(db=mgr_db).join_room(rid, "gone", "Gone")
        mgr_db.close()
        monkeypatch.setattr(
            group_session,
            "_room_clients",
            {rid: clients, "no-room": {"host": _FakeSocket()}},
        )
        monkeypatch.setattr(group_session, "_session_factory", factory)

        await backplane._deliver_local(
            {"kind": "room_view", "target": rid, "payload": {"event": "evs", "sender_id": "sharer"}}
        )
        seen = {"type": "evs_update", "user_id": "sharer", "evs_score": 42.0, "group_avg": None}
        assert sockets["host"].sent == [seen] and sockets["sharer"].sent == [seen]
        assert sockets["other"].sent == [] and sockets["stranger"].sent == []
        assert "gone" in clients

        await backplane._deliver_local(
            {"kind": "room_view", "target": rid, "payload": {"event": "ended"}}
        )
        ended = {"type": "session_ended", "room_id": rid, "group_avg": None}
        assert sockets["other"].sent == [ended] and sockets["stranger"].sent == []
        assert "gone" not in clients
        await backplane._deliver_local({"kind": "room_view", "target": 3, "payload": {}})
        await backplane._deliver_local(
            {"kind": "room_view", "target": "nobody-here", "payload": {"event": "ended"}}
        )
        await backplane._deliver_local(
            {"kind": "room_view", "target": "no-room", "payload": {"event": "ended"}}
        )

    async def test_a_private_or_withdrawn_sender_reaches_nobody_else(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No ``group_update`` for an update that does not count, nor after a withdrawal.

        Nor for a sharer's update that released no new band: the others learn of a band
        change, not of each score.
        """
        clock = install_group_clock(monkeypatch)
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(bind=engine)
        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        db = factory()
        mgr = GroupRoomManager(db=db)
        rid = mgr.create_room("host").room_id
        for uid, score in (("u1", 30.0), ("u2", 60.0), ("u3", 90.0), ("private", 55.0)):
            mgr.join_room(rid, uid, uid)
            mgr.update_evs(rid, uid, score)
            if uid != "private":
                mgr.set_share(rid, uid, "aggregate")
        db.close()
        clock.advance_ticks(2)
        sockets = {uid: _FakeSocket() for uid in ("host", "u1", "u2", "u3", "private")}
        monkeypatch.setattr(group_session, "_room_clients", {rid: dict(sockets)})
        monkeypatch.setattr(group_session, "_session_factory", factory)
        private = {
            "kind": "room_view",
            "target": rid,
            "payload": {"event": "evs", "sender_id": "private"},
        }

        await backplane._deliver_local(private)
        assert sockets["private"].sent == [
            {"type": "evs_update", "user_id": "private", "evs_score": 55.0, "group_avg": 60.0}
        ]
        assert all(sockets[uid].sent == [] for uid in ("host", "u1", "u2", "u3"))

        await backplane._deliver_local({**private, "payload": {"event": "evs", "sender_id": "u1"}})
        assert sockets["host"].sent == []
        changed = {"event": "evs", "sender_id": "u1", "band_changed": True}
        await backplane._deliver_local({**private, "payload": changed})
        assert sockets["host"].sent == [{"type": "group_update", "group_avg": 60.0}]

        db = factory()
        GroupRoomManager(db=db).forget_evs("private")
        db.close()
        before = {uid: len(sock.sent) for uid, sock in sockets.items()}
        await backplane._deliver_local(private)
        assert {uid: len(sock.sent) for uid, sock in sockets.items()} == before

    async def test_feelings_reach_whom_their_scope_says_and_bands_only_when_announced(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``feeling_update`` where visible; ``group_feeling`` only for an announced band."""
        clock = install_group_clock(monkeypatch)
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(bind=engine)
        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        db = factory()
        mgr = GroupRoomManager(db=db)
        rid = mgr.create_room("host").room_id
        for uid, scope, calm, alert in (
            ("r", "room", 4, 3),
            ("g", "aggregate", 5, 1),
            ("a", "aggregate", 2, 4),
            ("p", "none", 1, 1),
            ("q", "room", None, None),
        ):
            mgr.join_room(rid, uid, uid)
            mgr.set_self_report_share(rid, uid, scope)
            if calm is not None:
                mgr.store_feeling(rid, uid, calm, alert)
        db.close()
        clock.advance_ticks(2)
        sockets = {uid: _FakeSocket() for uid in ("host", "r", "g", "a", "p", "q")}
        monkeypatch.setattr(group_session, "_room_clients", {rid: dict(sockets)})
        monkeypatch.setattr(group_session, "_session_factory", factory)

        def feeling(sender: str, band_changed: bool) -> dict[str, Any]:
            payload = {"event": "feeling", "sender_id": sender, "band_changed": band_changed}
            return {"kind": "room_view", "target": rid, "payload": payload}

        await backplane._deliver_local(feeling("r", False))
        # 4, 5, 2 → 3.5 and 3, 1, 4 → 2.5; g and a each see exactly one hidden value.
        assert sockets["host"].sent == [
            {
                "type": "feeling_update",
                "user_id": "r",
                "calm": 4,
                "alert": 3,
                "group_calm": 3.5,
                "group_alert": 2.5,
            }
        ]
        assert sockets["g"].sent[0]["group_calm"] is None
        for sock in sockets.values():
            sock.sent.clear()

        await backplane._deliver_local(feeling("g", False))
        assert [m["type"] for m in sockets["g"].sent] == ["feeling_update"]
        assert all(sockets[uid].sent == [] for uid in ("host", "r", "a", "p", "q"))
        await backplane._deliver_local(feeling("g", True))
        told = {"type": "group_feeling", "group_calm": 3.5, "group_alert": 2.5}
        assert sockets["host"].sent == [told] and sockets["r"].sent == [told]
        assert sockets["a"].sent == []
        for sock in sockets.values():
            sock.sent.clear()

        for sender in ("p", "q", "ghost"):
            await backplane._deliver_local(feeling(sender, True))
        assert [m["type"] for m in sockets["p"].sent] == ["feeling_update"]
        assert all(sockets[uid].sent == [] for uid in ("host", "r", "g", "a", "q"))

    async def test_a_synchrony_band_goes_out_once_announced_by_a_sharer(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``group_sync`` to every viewer with a band; nothing unannounced or from the private."""
        clock = install_group_clock(monkeypatch)
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(bind=engine)
        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        db = factory()
        mgr = GroupRoomManager(db=db)
        rid = mgr.create_room("host").room_id
        for uid, share in (("a", "aggregate"), ("b", "aggregate"), ("c", "room"), ("p", "none")):
            mgr.join_room(rid, uid, uid)
            mgr.set_share(rid, uid, share)
        for k in range(8):
            step = k * (1 + k % 2)
            for uid, score in (("a", 50.0 + step), ("b", 60.0 + step), ("c", 90.0 - step)):
                mgr.update_evs(rid, uid, score)
            mgr.update_evs(rid, "p", 70.0)
            clock.advance_ticks(1)
        db.close()
        sockets = {uid: _FakeSocket() for uid in ("host", "a", "b", "c", "p")}
        monkeypatch.setattr(group_session, "_room_clients", {rid: dict(sockets)})
        monkeypatch.setattr(group_session, "_session_factory", factory)

        def sync(sender: str, band_changed: bool) -> dict[str, Any]:
            payload = {"event": "sync", "sender_id": sender, "band_changed": band_changed}
            return {"kind": "room_view", "target": rid, "payload": payload}

        for quiet in (sync("a", False), sync("p", True), sync("ghost", True)):
            await backplane._deliver_local(quiet)
        assert all(sock.sent == [] for sock in sockets.values())
        await backplane._deliver_local(sync("a", True))
        told = [{"type": "group_sync", "group_sync": -0.3}]
        # a and b each see c's room-shared score and one hidden pair-mate: withheld for them.
        assert sockets["host"].sent == told and sockets["c"].sent == told
        assert sockets["p"].sent == told
        assert sockets["a"].sent == [] and sockets["b"].sent == []

    @pytest.mark.parametrize("kind", ["user", "room", "room_view"])
    async def test_missing_or_non_string_target_is_ignored(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
    ) -> None:
        """Live notification and room sockets receive no malformed-target messages."""
        await exercise_dispatch_guard(tmp_path, monkeypatch, kind)

    async def test_unknown_kind_and_bad_payload_are_ignored(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A live notification socket receives neither unknown kinds nor nonobject payloads."""
        await exercise_dispatch_guard(tmp_path, monkeypatch, "malformed")


class TestModuleLevelPublish:
    async def test_publish_without_active_backplane_is_a_noop(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(backplane, "_active", None)
        await backplane.publish("user", None, {"type": "event"})
        assert backplane.active() is None

    async def test_publish_delegates_to_active(
        self, fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        bp = WsBackplane("redis://localhost:6379/0")
        await bp.start()
        monkeypatch.setattr(backplane, "_active", bp)
        assert backplane.active() is bp
        await backplane.publish("user", "u1", {"type": "ping"})
        await bp.stop()
        assert len(fake_redis.published) == 1


class TestBroadcastWrappers:
    """The public fan-outs deliver locally AND relay through the backplane."""

    async def test_user_broadcast_publishes(
        self, fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ws = _FakeSocket()
        monkeypatch.setattr(notifications, "_subscribers", {"u1": {ws}})
        bp = WsBackplane("redis://localhost:6379/0")
        await bp.start()
        monkeypatch.setattr(backplane, "_active", bp)
        sent = await notifications.broadcast_to_user("u1", {"type": "notification"})
        await bp.stop()
        assert sent == 1
        envelope = json.loads(fake_redis.published[0][1])
        assert envelope["kind"] == "user"
        assert envelope["target"] == "u1"

    async def test_room_broadcast_publishes_with_exclude(
        self, fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ws = _FakeSocket()
        monkeypatch.setattr(group_session, "_room_clients", {"r1": {"u1": ws}})
        bp = WsBackplane("redis://localhost:6379/0")
        await bp.start()
        monkeypatch.setattr(backplane, "_active", bp)
        await group_session._broadcast_room("r1", {"type": "chat"}, exclude="u1")
        await bp.stop()
        assert ws.sent == []  # excluded locally
        envelope = json.loads(fake_redis.published[0][1])
        assert envelope["kind"] == "room"
        assert envelope["target"] == "r1"
        assert envelope["exclude"] == "u1"

    async def test_user_registry_drops_dead_sockets(self, monkeypatch: pytest.MonkeyPatch) -> None:
        dead, live = _FakeSocket(fail=True), _FakeSocket()
        registry = {"u1": {dead, live}}
        monkeypatch.setattr(notifications, "_subscribers", registry)
        sent = await notifications._local_broadcast_to_user("u1", {"type": "n"})
        assert sent == 1
        assert registry["u1"] == {live}

    async def test_room_registry_drops_dead_sockets(self, monkeypatch: pytest.MonkeyPatch) -> None:
        dead, live = _FakeSocket(fail=True), _FakeSocket()
        registry = {"r1": {"u1": dead, "u2": live}}
        monkeypatch.setattr(group_session, "_room_clients", registry)
        await group_session._local_broadcast_room("r1", {"type": "chat"})
        assert registry["r1"] == {"u2": live}


class TestLifespan:
    async def test_lifespan_activates_and_deactivates(
        self, fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(backplane, "_active", None)
        lifespan = make_lifespan("redis://localhost:6379/0")
        app = FastAPI()
        async with lifespan(app):
            assert backplane.active() is not None
            assert must(backplane.active()).running is True
            assert app.state.ws_backplane is backplane.active()
        assert not hasattr(app.state, "ws_backplane")
        assert backplane.active() is None
        assert fake_redis.closed is True

    async def test_lifespan_with_failed_start_stays_inactive(
        self, fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(backplane, "_active", None)
        fake_redis.pubsub_obj.fail_subscribe = True
        lifespan = make_lifespan("redis://localhost:6379/0")
        app = FastAPI()
        async with lifespan(app):
            assert backplane.active() is None
            assert not hasattr(app.state, "ws_backplane")
        assert backplane.active() is None


def test_real_redis_import_guard() -> None:
    """With the real SDK installed the guard reports it (CI runs this arm)."""
    pytest.importorskip("redis")
    assert backplane.HAS_REDIS is True


class TestShardedChannelsAndReconnect:
    """Verify per-room sharded pub/sub channels and bounded exponential-backoff reconnect."""

    async def test_sharded_room_channel_subscribe_unsubscribe_and_routing(
        self, fake_redis: _FakeRedis
    ) -> None:
        """Room events publish to ``fluctara:ws:room:<id>``; global/user stay on base channel."""
        bp = WsBackplane("redis://localhost:6379/0")
        assert await bp.start() is True
        await bp.subscribe_room("alpha")
        await bp.subscribe_room("alpha")  # idempotent
        assert room_channel("alpha") in fake_redis.pubsub_obj.subscribed
        assert room_channel("alpha") in bp.subscribed_room_channels

        await bp.publish("room", "alpha", {"type": "chat"})
        await bp.publish("room_view", "alpha", {"event": "evs"})
        await bp.publish("sessions", None, {"type": "session_started"})
        await bp.publish("user", "u1", {"type": "notification"})

        channels = [ch for ch, _ in fake_redis.published]
        assert channels == [
            room_channel("alpha"),
            room_channel("alpha"),
            CHANNEL,
            CHANNEL,
        ]

        await bp.unsubscribe_room("alpha")
        assert room_channel("alpha") not in fake_redis.pubsub_obj.subscribed
        assert room_channel("alpha") not in bp.subscribed_room_channels
        await bp.stop()

    async def test_redis_drop_reconnects_with_backoff_and_resubscribes_rooms(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A dropped Redis stream reconnects cleanly and re-subscribes all active room channels."""
        delivered: list[dict[str, Any]] = []
        created_clients: list[Any] = []
        attempt = 0

        class _DropPubSub:
            def __init__(self, *, drop_after_first: bool, fail_subscribe: bool = False) -> None:
                self.subscribed: list[str] = []
                self.drop_after_first = drop_after_first
                self.fail_subscribe = fail_subscribe
                self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
                self.closed = False

            async def subscribe(self, channel: str) -> None:
                if self.fail_subscribe:
                    raise ConnectionError("redis restarting")
                self.subscribed.append(channel)

            async def aclose(self) -> None:
                self.closed = True

            async def listen(self) -> Any:
                if self.drop_after_first:
                    raise ConnectionError("redis connection reset")
                while True:
                    yield await self.queue.get()

        class _SeqRedis:
            def __init__(self, ps: _DropPubSub) -> None:
                self._ps = ps
                self.closed = False

            def pubsub(self) -> _DropPubSub:
                return self._ps

            async def publish(self, _channel: str, _data: str) -> None:
                return None

            async def aclose(self) -> None:
                self.closed = True

        class _SeqAioredis:
            def from_url(self, _url: str) -> _SeqRedis:
                nonlocal attempt
                attempt += 1
                if attempt == 1:
                    ps = _DropPubSub(drop_after_first=True)
                elif attempt == 2:
                    ps = _DropPubSub(drop_after_first=False, fail_subscribe=True)
                else:
                    ps = _DropPubSub(drop_after_first=False)
                cli = _SeqRedis(ps)
                created_clients.append(cli)
                return cli

        monkeypatch.setattr(backplane, "aioredis", _SeqAioredis(), raising=False)
        monkeypatch.setattr(backplane, "HAS_REDIS", True)

        async def _capture(env: dict[str, Any]) -> None:
            delivered.append(env)

        monkeypatch.setattr(backplane, "_deliver_local", _capture)

        bp = WsBackplane(
            "redis://localhost:6379/0",
            reconnect_initial_s=0.01,
            reconnect_max_s=0.04,
        )
        await bp.subscribe_room("room-42")
        assert await bp.start() is True

        # Wait for drop -> failed retry -> successful reconnect.
        # Each logged failure renders a traceback, which coverage tracing slows down.
        deadline = asyncio.get_running_loop().time() + perf_budget(2.0)
        while bp.reconnect_count < 1 and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.01)

        assert bp.reconnect_count >= 1
        live_ps = created_clients[-1]._ps
        assert CHANNEL in live_ps.subscribed
        assert room_channel("room-42") in live_ps.subscribed

        envelope = {
            "origin": "remote-worker",
            "kind": "room",
            "target": "room-42",
            "payload": {"type": "chat", "text": "after-restart"},
        }
        await live_ps.queue.put({"type": "message", "data": json.dumps(envelope).encode()})
        deadline = asyncio.get_running_loop().time() + perf_budget(1.0)
        while not delivered and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.01)

        await bp.stop()
        assert delivered == [envelope]

    def test_invalid_backoff_configuration_fails_closed(self) -> None:
        """Non-positive or inverted reconnect backoff bounds raise ValueError."""
        with pytest.raises(ValueError, match="reconnect_initial_s"):
            WsBackplane("redis://localhost:6379/0", reconnect_initial_s=0.0)
        with pytest.raises(ValueError, match="reconnect_max_s"):
            WsBackplane(
                "redis://localhost:6379/0",
                reconnect_initial_s=2.0,
                reconnect_max_s=1.0,
            )

    async def test_subscribe_unsubscribe_empty_and_errors_and_module_wrappers(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Empty room ids no-op, Redis errors are swallowed, and module wrappers delegate."""

        class _FlakyPubSub:
            """Pub/sub double that can fail room subscribe and unsubscribe."""

            def __init__(self) -> None:
                self.fail_room = True
                self.subscribed: list[str] = []
                self.unsubscribed: list[str] = []

            async def subscribe(self, *channels: str) -> None:
                if self.fail_room and any(":room:" in ch for ch in channels):
                    raise RuntimeError("subscribe error")
                self.subscribed.extend(channels)

            async def unsubscribe(self, *channels: str) -> None:
                if self.fail_room and any(":room:" in ch for ch in channels):
                    raise RuntimeError("unsubscribe error")
                self.unsubscribed.extend(channels)

            async def aclose(self) -> None:
                return None

            async def listen(self) -> Any:
                await asyncio.sleep(60)
                yield {}

        class _FlakyRedis:
            """Redis client double returning a single ``_FlakyPubSub``."""

            def __init__(self) -> None:
                self.ps = _FlakyPubSub()

            def pubsub(self) -> _FlakyPubSub:
                return self.ps

            async def publish(self, _channel: str, _data: str) -> None:
                return None

            async def aclose(self) -> None:
                return None

        client = _FlakyRedis()

        class _FakeAioredis:
            """Factory returning the fixed flaky Redis client."""

            def from_url(self, _url: str) -> _FlakyRedis:
                return client

        monkeypatch.setattr(backplane, "aioredis", _FakeAioredis(), raising=False)
        monkeypatch.setattr(backplane, "HAS_REDIS", True)

        plane = WsBackplane("redis://localhost:6379/0")
        assert await plane.start() is True
        monkeypatch.setattr(backplane, "_active", plane)
        try:
            await backplane.subscribe_room("")
            await backplane.unsubscribe_room("")
            await backplane.subscribe_room("r-err")
            await backplane.unsubscribe_room("r-err")
            client.ps.fail_room = False
            await backplane.subscribe_room("r-ok")
            await backplane.subscribe_room("r-ok")
            await backplane.unsubscribe_room("r-ok")
            await backplane.unsubscribe_room("r-ok")
            assert room_channel("r-ok") in client.ps.subscribed
            assert room_channel("r-ok") in client.ps.unsubscribed
        finally:
            monkeypatch.setattr(backplane, "_active", None)
            await plane.stop()

    async def test_reconnect_exits_on_stop_during_backoff_and_skips_non_messages(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Non-message frames are ignored, stream end triggers reconnect, and stop exits."""
        ended = asyncio.Event()

        class _EndingPubSub:
            """Yields a subscribe ack, then terminates listen() cleanly."""

            async def subscribe(self, *channels: str) -> None:
                return None

            async def aclose(self) -> None:
                return None

            async def listen(self) -> Any:
                yield {"type": "subscribe", "data": 1}
                ended.set()

        class _EndingRedis:
            """Redis double returning ``_EndingPubSub``."""

            def pubsub(self) -> _EndingPubSub:
                return _EndingPubSub()

            async def aclose(self) -> None:
                return None

        class _FakeAioredis:
            """Factory yielding ending Redis doubles."""

            def from_url(self, _url: str) -> _EndingRedis:
                return _EndingRedis()

        monkeypatch.setattr(backplane, "aioredis", _FakeAioredis(), raising=False)
        monkeypatch.setattr(backplane, "HAS_REDIS", True)

        plane = WsBackplane(
            "redis://localhost:6379/0",
            reconnect_initial_s=0.05,
            reconnect_max_s=0.1,
        )
        assert await plane.start() is True
        await asyncio.wait_for(ended.wait(), timeout=2.0)
        await asyncio.sleep(0.01)
        plane._stopping = True
        await asyncio.sleep(0.08)
        await plane.stop()

    async def test_read_loop_returns_without_reconnecting_when_stopping_at_stream_end(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Stopping at stream end exits ``_read_loop`` without reconnecting."""
        plane_holder: list[WsBackplane] = []
        done = asyncio.Event()

        class _StoppingPubSub:
            """Marks the backplane stopping as its listen stream finishes."""

            async def subscribe(self, *channels: str) -> None:
                return None

            async def aclose(self) -> None:
                return None

            async def listen(self) -> Any:
                if False:
                    yield {}
                plane_holder[0]._stopping = True
                done.set()

        class _StoppingRedis:
            """Returns ``_StoppingPubSub``."""

            def pubsub(self) -> _StoppingPubSub:
                return _StoppingPubSub()

            async def aclose(self) -> None:
                return None

        class _FakeAioredis:
            """Factory returning ``_StoppingRedis``."""

            def from_url(self, _url: str) -> _StoppingRedis:
                return _StoppingRedis()

        monkeypatch.setattr(backplane, "aioredis", _FakeAioredis(), raising=False)
        monkeypatch.setattr(backplane, "HAS_REDIS", True)

        plane = WsBackplane("redis://localhost:6379/0", reconnect_initial_s=0.05)
        plane_holder.append(plane)
        assert await plane.start() is True
        await asyncio.wait_for(done.wait(), timeout=2.0)
        await asyncio.sleep(0.02)
        assert plane.reconnect_count == 0
        await plane.stop()

        without = fresh_copy(backplane, monkeypatch, modules={"redis": None, "redis.asyncio": None})
        assert without.HAS_REDIS is False
        assert await without.WsBackplane("redis://localhost:6379/0").start() is False

        monkeypatch.setattr(backplane, "_active", None)
        await backplane.subscribe_room("idle-room")
        await backplane.unsubscribe_room("idle-room")
        await backplane.publish("user", "u1", {"type": "ping"})
