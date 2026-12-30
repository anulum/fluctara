# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Backplane delivery
"""Verify multi-worker delivery, membership and disclosure on authenticated sockets."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from redis import asyncio as aioredis

from fluctara.db.engine import get_session, service_engine_cleanup
from fluctara.sessions.group import GroupRoomManager
from fluctara.ws import backplane, group_session, notifications
from fluctara.ws.backplane import CHANNEL, make_lifespan, room_channel
from tests.asgi_websocket_support import json_socket
from tests.ws_backplane_delivery_support import (
    envelope,
    exercise_dispatch_guard,
    inbox,
    receive_through,
    send,
    wait_for_single_subscriber,
    worker_settings,
)
from tests.ws_backplane_discard_support import isolated_redis, observe, received, wait_subscribers
from tests.ws_backplane_room_support import expect_pong, join, open_room, resume_history


@pytest.fixture
async def publisher(tmp_path: Path, app: FastAPI) -> AsyncIterator[aioredis.Redis]:
    """Share a mounted application, keeping the actual Redis lifespan local to one case."""
    release = service_engine_cleanup()
    try:
        with isolated_redis(tmp_path) as url, worker_settings(tmp_path, url):
            async with aioredis.from_url(url) as peer, make_lifespan(url)(app):
                plane = backplane.active()
                assert plane is not None
                await wait_for_single_subscriber(peer, CHANNEL)
                yield peer
                assert plane.running and plane.reconnect_count == 0
            assert not plane.running and backplane.active() is None
    finally:
        release()


class TestReaderLoop:
    """Require uninterrupted delivery after unsupported, malformed and local traffic."""

    async def test_retired_sessions_envelope_is_ignored(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """No notification or group connection receives a retired session event."""
        async with inbox(app) as user, open_room(app) as room:
            await wait_for_single_subscriber(publisher, room.route)
            for target in ("5", room.id):
                await send(publisher, envelope("sessions", target, {"type": "session_started"}))
            marker = {"type": "still-alive"}
            await send(publisher, envelope("user", "5", marker))
            assert await user.receive() == marker
            assert await room.deliveries(publisher) == {}

    async def test_own_origin_is_skipped(self, app: FastAPI, publisher: aioredis.Redis) -> None:
        """Only the next remote event is visible, even on a decoded JSON channel."""
        async with inbox(app) as user:
            plane = backplane.active()
            assert plane is not None
            own = envelope("user", "5", {"type": "echo"})
            await send(publisher, {**own, "origin": plane.origin})
            await send(publisher, envelope("user", "5", {"type": "remote"}))
            assert await user.receive() == {"type": "remote"}

    async def test_non_message_types_are_ignored(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """Real subscribe and unsubscribe replies do not leak to the notification socket."""
        route = room_channel("discard-room")
        async with inbox(app) as user:
            await send(publisher, envelope("user", "5", {"type": "before"}))
            await backplane.subscribe_room("discard-room")
            await wait_for_single_subscriber(publisher, route)
            await backplane.unsubscribe_room("discard-room")
            await wait_subscribers(publisher, route, 0)
            await send(publisher, envelope("user", "5", {"type": "after"}))
            assert await receive_through(user, {"type": "after"}) == [
                {"type": "before"},
                {"type": "after"},
            ]

    async def test_malformed_payloads_are_discarded(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """Invalid UTF-8, broken JSON and non-object JSON cannot interrupt the reader."""
        async with inbox(app) as user:
            await send(publisher, envelope("user", "5", {"type": "before"}))
            for payload in (b"\xff\xfe", b"not json", b"[1, 2]"):
                assert await publisher.publish(CHANNEL, payload) == 1
            await send(publisher, envelope("user", "5", {"type": "after"}))
            assert await receive_through(user, {"type": "after"}) == [
                {"type": "before"},
                {"type": "after"},
            ]


class TestDeliverLocal:
    """Confirm exactly what each recipient sees on the mounted group and inbox routes."""

    async def test_user_kind_delivers_to_notifications(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """An account-specific notification reaches only its subscriber."""
        async with inbox(app) as target, inbox(app, "6") as other:
            await send(publisher, envelope("user", "5", {"type": "notification"}))
            await send(publisher, envelope("user", "6", {"type": "marker"}))
            assert await target.receive() == {"type": "notification"}
            assert await other.receive() == {"type": "marker"}

    async def test_room_kind_honours_exclude(self, app: FastAPI, publisher: aioredis.Redis) -> None:
        """The named member gets no copy of the remote room event."""
        async with open_room(app, "u2") as room:
            await wait_for_single_subscriber(publisher, room.route)
            frame = {"type": "chat"}
            await send(publisher, envelope("room", room.id, frame, exclude="u2"), room.route)
            assert await room.deliveries(publisher) == {"host": [frame]}

    async def test_an_explicit_leave_stops_delivery_on_every_worker(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """Presence changes reach everyone, whereas explicit departure evicts the member."""
        async with open_room(app, "u2") as room:
            await wait_for_single_subscriber(publisher, room.route)
            presence = {"type": "participant_left", "user_id": "u2"}
            await send(publisher, envelope("room", room.id, presence), room.route)
            assert await room.deliveries(publisher) == {"host": [presence], "u2": [presence]}
            left = {**presence, "left": True}
            await send(publisher, envelope("room", room.id, left), room.route)
            departed = room.sockets.pop("u2")
            assert await room.deliveries(publisher) == {"host": [left]}
            await expect_pong(departed)

    async def test_a_deleted_room_is_dropped_on_every_worker_after_the_frame(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """A final deletion reaches both members and releases just that subscription."""
        async with open_room(app, "guest") as room, open_room(app, host="another") as other:
            for route in (room.route, other.route):
                await wait_for_single_subscriber(publisher, route)
            deleted = {"type": "room_deleted", "room_id": room.id}
            await send(publisher, envelope("room", room.id, deleted), room.route)
            for socket in room.sockets.values():
                assert await socket.receive() == deleted
            await wait_subscribers(publisher, room.route, 0)
            await send(publisher, envelope("room", room.id, {"type": "chat"}))
            assert await other.deliveries(publisher) == {}
            for socket in room.sockets.values():
                await expect_pong(socket)

    async def test_local_and_remote_departures_do_not_evict_twice(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """A repeated leave from a peer leaves the other subscriptions in place."""
        async with open_room(app, "guest") as room:
            await wait_for_single_subscriber(publisher, room.route)
            guest = room.sockets.pop("guest")
            await guest.send({"action": "leave"})
            assert await guest.receive() == {"type": "left", "room_id": room.id}
            left = {"type": "participant_left", "user_id": "guest", "left": True}
            assert await room.sockets["host"].receive() == left
            await send(publisher, envelope("room", room.id, left), room.route)
            assert await room.deliveries(publisher) == {"host": [left]}
            await expect_pong(guest)

    @pytest.mark.parametrize("kind", ["room", "room_view"])
    async def test_missed_departure_drops_the_last_local_member(
        self, app: FastAPI, publisher: aioredis.Redis, kind: str
    ) -> None:
        """Recheck stored membership even when this worker did not see the departure."""
        with get_session() as db:
            remote = GroupRoomManager(db)
            room = remote.create_room("remote")
            route = room_channel(room.room_id)
            try:
                assert remote.join_room(room.room_id, "remote", "Host")
                async with json_socket(app, "guest", "/ws/group") as guest:
                    await join(guest, room.join_code, room.room_id)
                    await wait_for_single_subscriber(publisher, route)
                    assert remote.leave_room(room.room_id, "guest") is not None
                    body = {"type": "chat"} if kind == "room" else {"event": "ended"}
                    await send(publisher, envelope(kind, room.room_id, body), route)
                    await wait_subscribers(publisher, route, 0)
                    await guest.send({"action": "chat", "text": "unseated"})
                    assert await guest.receive() == {"type": "error", "msg": "not in a room"}
            finally:
                remote.delete_room(room.room_id, "remote")
                group_session.reset_db_executor()

    @pytest.mark.parametrize("event", ["deleted", "ended"])
    async def test_announcement_as_a_member_disconnects(
        self, app: FastAPI, publisher: aioredis.Redis, event: str
    ) -> None:
        """An announcement during a disconnect still reaches the other member exactly once."""
        async with open_room(app, "guest") as room:
            await wait_for_single_subscriber(publisher, room.route)
            member = room.sockets.pop("guest")
            host = room.sockets["host"]
            # The join response precedes its relay. A pong confirms the server is reading again.
            await expect_pong(member)
            snapshot = room.manager.end_room(room.id)
            assert snapshot is not None
            # Deliver the disconnect to the serving coroutine in the turn before announcement.
            await member.inbound.put({"type": "websocket.disconnect", "code": 1000})
            await asyncio.sleep(0)
            if event == "deleted":
                assert room.manager.delete_room(room.id, "host")
                await group_session.announce_deleted(room.id)
                assert await host.receive() == {"type": "room_deleted", "room_id": room.id}
                await wait_subscribers(publisher, room.route, 0)
            else:
                await group_session.announce_ended(room.id, room=snapshot)
                assert await room.deliveries(publisher) == {
                    "host": [{"type": "session_ended", "room_id": room.id, "group_avg": None}]
                }
            await expect_pong(host)

    async def test_room_kind_with_non_string_exclude_sends_to_all(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """The integer 7 excludes nobody, even the member with the string account 7."""
        async with open_room(app, "7") as room:
            await wait_for_single_subscriber(publisher, room.route)
            frame = {"type": "chat"}
            await send(publisher, envelope("room", room.id, frame, exclude=7), room.route)
            assert await room.deliveries(publisher) == {"host": [frame], "7": [frame]}

    async def test_room_view_projects_each_member_from_the_stored_room(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """Check the sender, host, another member and a former member on one stream."""
        async with open_room(app, "sharer", "other", "stranger") as room:
            await wait_for_single_subscriber(publisher, room.route)
            manager = room.manager
            assert manager.update_evs(room.id, "sharer", 42.0)
            assert manager.set_share(room.id, "sharer", "host")
            assert manager.leave_room(room.id, "stranger") is not None
            stranger = room.sockets.pop("stranger")
            seen = {"type": "evs_update", "user_id": "sharer", "evs_score": 42.0, "group_avg": None}
            assert await room.project(publisher, {"event": "evs", "sender_id": "sharer"}) == {
                "host": [seen],
                "sharer": [seen],
            }
            await send(publisher, envelope("room_view", "nobody-here", {"event": "ended"}))
            ended = {"type": "session_ended", "room_id": room.id, "group_avg": None}
            assert await room.project(publisher, {"event": "ended"}) == {
                uid: [ended] for uid in room.sockets
            }
            await expect_pong(stranger)
            assert manager.delete_room(room.id, "host")
            await send(publisher, envelope("room_view", room.id, {"event": "ended"}), room.route)
            async with inbox(app) as barrier:
                await send(publisher, envelope("user", "5", {"type": "finished"}))
                assert await barrier.receive() == {"type": "finished"}
            for socket in room.sockets.values():
                await expect_pong(socket)

    async def test_a_private_or_withdrawn_sender_reaches_nobody_else(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """Differentiate a private observation, a released band and withdrawn consent."""
        private = uuid4().hex
        async with open_room(app, "u1", "u2", "u3", private) as room:
            await wait_for_single_subscriber(publisher, room.route)
            manager = room.manager
            for uid, score in (("u1", 30.0), ("u2", 60.0), ("u3", 90.0)):
                assert manager.update_evs(room.id, uid, score)
                assert manager.set_share(room.id, uid, "aggregate")
            assert manager.update_evs(room.id, private, 55.0)
            resume_history(room)
            signal = {"event": "evs", "sender_id": private}
            assert await room.project(publisher, signal) == {
                private: [
                    {"type": "evs_update", "user_id": private, "evs_score": 55.0, "group_avg": 60.0}
                ]
            }
            own = {"type": "evs_update", "user_id": "u1", "evs_score": 30.0, "group_avg": 60.0}
            sharing = {"event": "evs", "sender_id": "u1"}
            assert await room.project(publisher, sharing) == {"u1": [own]}
            band = {"type": "group_update", "group_avg": 60.0}
            assert await room.project(publisher, {**sharing, "band_changed": True}) == {
                "host": [band],
                "u1": [own],
                "u2": [band],
                "u3": [band],
                private: [band],
            }
            assert manager.forget_evs(private) == 1
            assert await room.project(publisher, signal) == {}

    async def test_feelings_reach_whom_their_scope_says_and_bands_only_when_announced(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """Withhold bands when one unseen value could be inferred by subtraction."""
        async with open_room(app, "r", "g", "a", "p", "q") as room:
            await wait_for_single_subscriber(publisher, room.route)
            manager = room.manager
            for uid, scope, calm, alert in (
                ("r", "room", 4, 3),
                ("g", "aggregate", 5, 1),
                ("a", "aggregate", 2, 4),
                ("p", "none", 1, 1),
                ("q", "room", None, None),
            ):
                assert manager.set_self_report_share(room.id, uid, scope)
                if calm is not None:
                    assert manager.store_feeling(room.id, uid, calm, alert) is not None
            resume_history(room)
            visible = {"group_calm": 3.5, "group_alert": 2.5}
            hidden = {"group_calm": None, "group_alert": None}
            report = {"type": "feeling_update", "user_id": "r", "calm": 4, "alert": 3}
            assert await room.project(publisher, {"event": "feeling", "sender_id": "r"}) == {
                uid: [{**report, **(hidden if uid in ("g", "a") else visible)}]
                for uid in room.sockets
            }
            signal = {"event": "feeling", "sender_id": "g"}
            own = {"type": "feeling_update", "user_id": "g", "calm": 5, "alert": 1, **hidden}
            assert await room.project(publisher, signal) == {"g": [own]}
            band = {"type": "group_feeling", **visible}
            assert await room.project(publisher, {**signal, "band_changed": True}) == {
                "host": [band],
                "r": [band],
                "p": [band],
                "q": [band],
                "g": [own],
            }
            private = {"event": "feeling", "sender_id": "p", "band_changed": True}
            assert await room.project(publisher, private) == {
                "p": [{"type": "feeling_update", "user_id": "p", "calm": 1, "alert": 1, **visible}]
            }
            for sender in ("q", "ghost"):
                assert await room.project(publisher, {**private, "sender_id": sender}) == {}

    async def test_a_synchrony_band_goes_out_once_announced_by_a_sharer(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """Synchrony requires an announcement, a sharing sender and enough hidden values."""
        async with open_room(app, "a", "b", "c", "p") as room:
            await wait_for_single_subscriber(publisher, room.route)
            steps = [k * (1 + k % 2) for k in range(8)]
            scores = {
                "a": [50.0 + step for step in steps],
                "b": [60.0 + step for step in steps],
                "c": [90.0 - step for step in steps],
                "p": [70.0] * len(steps),
            }
            for uid, share in (
                ("a", "aggregate"),
                ("b", "aggregate"),
                ("c", "room"),
                ("p", "none"),
            ):
                assert room.manager.set_share(room.id, uid, share)
                assert room.manager.update_evs(room.id, uid, scores[uid][-1])
            resume_history(room, rings={uid: scores[uid] for uid in ("a", "b", "c")})
            for user, changed in (("a", False), ("p", True), ("ghost", True)):
                assert (
                    await room.project(
                        publisher, {"event": "sync", "sender_id": user, "band_changed": changed}
                    )
                    == {}
                )
            announcement = room.manager.post_evs(room.id, "a", scores["a"][-1])
            assert announcement is not None and announcement.synchrony
            band = {"type": "group_sync", "group_sync": -0.3}
            assert await room.project(
                publisher,
                {"event": "sync", "sender_id": "a", "band_changed": announcement.synchrony},
            ) == {"host": [band], "c": [band], "p": [band]}

    @pytest.mark.parametrize("kind", ["user", "room", "room_view"])
    async def test_missing_or_non_string_target_is_ignored(self, tmp_path: Path, kind: str) -> None:
        """Live notification and room sockets receive no malformed-target messages."""
        await exercise_dispatch_guard(tmp_path, kind)

    async def test_unknown_kind_and_bad_payload_are_ignored(self, tmp_path: Path) -> None:
        """A live notification socket receives neither unknown kinds nor nonobject payloads."""
        await exercise_dispatch_guard(tmp_path, "malformed")


class TestBroadcastWrappers:
    """Exercise both local delivery and the envelope observed by another worker."""

    async def test_user_broadcast_publishes(self, app: FastAPI, publisher: aioredis.Redis) -> None:
        """The local recipient sees exactly one copy and Redis contains the same payload."""
        async with inbox(app) as user, observe(publisher, CHANNEL) as listener:
            frame = {"type": "notification"}
            assert await notifications.broadcast_to_user("5", frame) == 1
            outgoing = await received(listener, CHANNEL)
            assert (outgoing["kind"], outgoing["target"], outgoing["payload"]) == (
                "user",
                "5",
                frame,
            )
            assert (
                await publisher.publish(
                    CHANNEL, json.dumps(envelope("user", "5", {"type": "after"}))
                )
                == 2
            )
            assert await receive_through(user, {"type": "after"}) == [frame, {"type": "after"}]

    async def test_room_broadcast_publishes_with_exclude(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """A join is announced locally and remotely with the new member excluded."""
        async with open_room(app) as room:
            await wait_for_single_subscriber(publisher, room.route)
            async with (
                observe(publisher, room.route) as listener,
                json_socket(app, "guest", "/ws/group") as guest,
            ):
                await join(guest, room.code, room.id)
                frame = {"type": "participant_joined", "user_id": "guest", "display_name": ""}
                assert await room.sockets["host"].receive() == frame
                outgoing = await received(listener, room.route)
                assert outgoing["kind"] == "room" and outgoing["target"] == room.id
                assert outgoing["exclude"] == "guest" and outgoing["payload"] == frame
                await expect_pong(guest)

    async def test_user_registry_drops_dead_sockets(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """A real failed ASGI send on one subscription does not fail the other."""
        async with inbox(app) as live, inbox(app) as gone:
            assert await notifications.broadcast_to_user("5", {"type": "first"}) == 2
            assert await live.receive() == await gone.receive() == {"type": "first"}
            gone.outbound.shutdown()
            # Both take the frame; the failure shows when the writer of the second sends it.
            assert await notifications.broadcast_to_user("5", {"type": "second"}) == 2
            assert await live.receive() == {"type": "second"}
            async with asyncio.timeout(120):
                while len(notifications._subscribers["5"]) > 1:
                    await asyncio.sleep(0)
            assert await notifications.broadcast_to_user("5", {"type": "third"}) == 1
            assert await live.receive() == {"type": "third"}
        assert await notifications.broadcast_to_user("5", {"type": "last"}) == 0

    async def test_room_registry_drops_dead_sockets(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """After each writer fails, the remaining member gets frames until the shard empties."""
        async with open_room(app, "departed") as room:
            await wait_for_single_subscriber(publisher, room.route)
            room.sockets["departed"].outbound.shutdown()
            host = room.sockets["host"]
            for name in ("first", "second"):
                frame = {"type": "chat", "text": name}
                await send(publisher, envelope("room", room.id, frame), room.route)
                assert await host.receive() == frame
            host.outbound.shutdown()
            await send(publisher, envelope("room_view", room.id, {"event": "ended"}), room.route)
            await wait_subscribers(publisher, room.route, 0)

    async def test_superseded_disconnect_preserves_the_new_connection(
        self, app: FastAPI, publisher: aioredis.Redis
    ) -> None:
        """A late disconnect from an older tab cannot remove its replacement."""
        async with open_room(app) as room, AsyncExitStack() as first:
            await wait_for_single_subscriber(publisher, room.route)
            old = await first.enter_async_context(json_socket(app, "guest", "/ws/group"))
            await join(old, room.code, room.id)
            host = room.sockets["host"]
            arrival = {"type": "participant_joined", "user_id": "guest", "display_name": ""}
            assert await host.receive() == arrival
            async with json_socket(app, "guest", "/ws/group") as current:
                await join(current, room.code, room.id)
                assert await host.receive() == arrival
                await first.aclose()
                frame = {"type": "chat", "text": "new connection"}
                await send(publisher, envelope("room", room.id, frame), room.route)
                assert await host.receive() == frame
                assert await current.receive() == frame
