# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebSocket backplane transport
"""Check the Redis lifecycle, channel routing, outage recovery and shutdown."""

from __future__ import annotations

import asyncio
import os
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit

import coverage
import pytest
from fastapi import FastAPI
from redis import asyncio as aioredis

from fluctara.ws import backplane
from fluctara.ws.backplane import CHANNEL, WsBackplane, make_lifespan, room_channel
from tests.device_python import run_device_python
from tests.ws_backplane_delivery_support import envelope, send, worker_settings
from tests.ws_backplane_discard_support import (
    isolated_redis,
    observe,
    received,
    refused_redis,
    wait_subscribers,
)
from tests.ws_backplane_room_support import open_room


class TestStartStop:
    """Verify transport ownership and probes against dedicated loopback services."""

    def test_start_without_sdk_returns_false(self, tmp_path: Path) -> None:
        """Import from source without site packages in a fresh interpreter."""
        (tmp_path / "coverage").symlink_to(Path(coverage.__file__).parent, target_is_directory=True)
        script = tmp_path / "no_redis.py"
        script.write_text(
            """import asyncio
from importlib.util import find_spec
from fluctara.ws import backplane
assert find_spec("redis") is None
assert not backplane.HAS_REDIS
plane = backplane.WsBackplane("redis://127.0.0.1:0/0")
assert asyncio.run(plane.start()) is False
assert not plane.running
""",
            encoding="utf-8",
        )
        source = Path(__file__).resolve().parents[2] / "src"
        result = run_device_python(
            str(script), pythonpath=os.pathsep.join(map(str, (source, tmp_path)))
        )
        assert "redis package is not installed" in result.stderr

    async def test_start_subscribes_and_runs(self, tmp_path: Path) -> None:
        """One start opens one reader and shutdown releases it on the server."""
        with isolated_redis(tmp_path) as url:
            async with aioredis.from_url(url) as observer:
                plane = WsBackplane(url)
                try:
                    assert await plane.start()
                    assert plane.running
                    await wait_subscribers(observer, CHANNEL, 1)
                finally:
                    await plane.stop()
                assert not plane.running
                await wait_subscribers(observer, CHANNEL, 0)

    async def test_repeated_start_owns_only_one_reader(self, tmp_path: Path) -> None:
        """Concurrent callers share a subscriber that a single stop can close."""
        with isolated_redis(tmp_path) as url:
            async with aioredis.from_url(url) as observer:
                plane = WsBackplane(url)
                try:
                    first, second = await asyncio.gather(plane.start(), plane.start())
                    assert first and second
                    assert await plane.start()
                    assert await plane.ready()
                    assert await observer.pubsub_numsub(CHANNEL) == [(CHANNEL.encode(), 1)]
                finally:
                    await plane.stop()
                await wait_subscribers(observer, CHANNEL, 0)
                assert not await plane.ready()

    @pytest.mark.parametrize("allow", [True, False])
    async def test_ready_requires_subscriber_and_pong(self, tmp_path: Path, allow: bool) -> None:
        """A live subscriber alone does not answer the readiness probe."""
        with isolated_redis(tmp_path, deny=None if allow else "ping") as url:
            plane = WsBackplane(url)
            assert not await plane.ready()
            try:
                assert await plane.start()
                assert await plane.ready() is allow
                assert plane.running
            finally:
                await plane.stop()
            assert not await plane.ready()

    async def test_start_connection_failure_degrades(self) -> None:
        """A refused connection leaves no running task or ready client."""
        with refused_redis() as url:
            plane = WsBackplane(url)
            assert not await plane.start()
            assert not plane.running
            assert not await plane.ready()
            await plane.stop()

    async def test_stop_tolerates_close_errors(self, tmp_path: Path) -> None:
        """Shutdown remains idempotent when the server has closed both connections."""
        with isolated_redis(tmp_path) as url:
            plane = WsBackplane(url)
            assert await plane.start()
            assert await plane.ready()
        await plane.stop()
        await plane.stop()
        assert not plane.running and not await plane.ready()

    def test_shutdown_after_the_serving_loop_stops(self, tmp_path: Path) -> None:
        """A separate shutdown loop still retires the reader and both Redis transports."""
        with (
            isolated_redis(tmp_path) as url,
            asyncio.Runner() as server,
            asyncio.Runner() as shutdown,
        ):
            plane = WsBackplane(url)
            assert server.run(plane.start())
            assert server.run(plane.ready())
            shutdown.run(plane.stop())
            server.run(asyncio.sleep(0))
            assert not plane.running
            assert not server.run(plane.ready())
            assert server.run(plane.start())
            try:
                assert server.run(plane.ready())
            finally:
                server.run(plane.stop())

    async def test_stop_without_start_is_a_noop(self) -> None:
        """Closing an unused transport cannot initiate a connection."""
        with refused_redis() as url:
            plane = WsBackplane(url)
            await plane.stop()
            assert not plane.running


class TestPublish:
    """Observe outgoing envelopes independently of the application's own reader."""

    async def test_publish_envelope_shape(self, tmp_path: Path) -> None:
        """A room message carries the sender's origin and the excluded account."""
        route = room_channel("room-1")
        with isolated_redis(tmp_path) as url:
            async with (
                aioredis.from_url(url) as observer,
                observe(observer, route) as listener,
                make_lifespan(url)(FastAPI()),
            ):
                plane = backplane.active()
                assert plane is not None
                await plane.publish("room", "room-1", {"type": "chat"}, exclude="u2")
                assert await received(listener, route) == {
                    "origin": plane.origin,
                    "kind": "room",
                    "target": "room-1",
                    "exclude": "u2",
                    "payload": {"type": "chat"},
                }

    async def test_publish_before_start_is_a_noop(self, tmp_path: Path) -> None:
        """The first frame on the base channel must be the observer's marker."""
        with isolated_redis(tmp_path) as url:
            async with aioredis.from_url(url) as observer, observe(observer, CHANNEL) as listener:
                await WsBackplane(url).publish("sessions", None, {"type": "event"})
                assert await observer.publish(CHANNEL, '{"marker":1}') == 1
                assert await received(listener, CHANNEL) == {"marker": 1}

    async def test_publish_failure_is_swallowed(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A refused publish is logged and leaves the subscriber usable."""
        with isolated_redis(tmp_path, deny="publish") as url:
            async with make_lifespan(url)(FastAPI()):
                plane = backplane.active()
                assert plane is not None
                await plane.publish("sessions", None, {"type": "event"})
                assert "ws backplane: publish failed" in caplog.messages
                assert await plane.ready()


class TestModuleLevelPublish:
    """Check the public entry points both inside and outside the worker lifetime."""

    async def test_publish_without_active_backplane_is_a_noop(self) -> None:
        """None of these calls creates a transport on an unconfigured worker."""
        assert backplane.active() is None
        await backplane.subscribe_room("idle-room")
        await backplane.publish("user", None, {"type": "event"})
        await backplane.unsubscribe_room("idle-room")
        assert backplane.active() is None

    async def test_publish_delegates_to_active(self, tmp_path: Path) -> None:
        """Read the module publication from a separate connection on the base channel."""
        with isolated_redis(tmp_path) as url:
            async with (
                aioredis.from_url(url) as observer,
                observe(observer, CHANNEL) as listener,
                make_lifespan(url)(FastAPI()),
            ):
                plane = backplane.active()
                assert plane is not None
                await backplane.publish("user", "u1", {"type": "ping"})
                assert await received(listener, CHANNEL) == {
                    "kind": "user",
                    "target": "u1",
                    "origin": plane.origin,
                    "exclude": None,
                    "payload": {"type": "ping"},
                }


class TestLifespan:
    """Check application and module ownership across start and shutdown."""

    async def test_lifespan_activates_and_deactivates(self, tmp_path: Path) -> None:
        """The serving instance exists in both locations only during the lifespan."""
        app = FastAPI()
        with isolated_redis(tmp_path) as url:
            async with make_lifespan(url)(app):
                active = backplane.active()
                assert active is not None and active.running
                assert app.state.ws_backplane is active
            assert not active.running
        assert backplane.active() is None
        assert not hasattr(app.state, "ws_backplane")

    async def test_lifespan_with_failed_start_stays_inactive(self) -> None:
        """A live application can use local delivery after a refused Redis connection."""
        app = FastAPI()
        with refused_redis() as url:
            async with make_lifespan(url)(app):
                assert backplane.active() is None
                assert not hasattr(app.state, "ws_backplane")
        assert backplane.active() is None


def test_real_redis_import_guard() -> None:
    """The normal test environment has a working Redis installation."""
    assert backplane.HAS_REDIS


class TestShardedChannelsAndReconnect:
    """Check sharded channels, bounded backoff, resubscription and cancellation."""

    async def test_sharded_room_channel_subscribe_unsubscribe_and_routing(
        self, tmp_path: Path
    ) -> None:
        """Observe room events on the shard and global events on the base channel."""
        route = room_channel("alpha")
        with isolated_redis(tmp_path) as url:
            async with aioredis.from_url(url) as observer, make_lifespan(url)(FastAPI()):
                plane = backplane.active()
                assert plane is not None
                await plane.subscribe_room("alpha")
                await plane.subscribe_room("alpha")
                assert plane.subscribed_room_channels == {route}
                await wait_subscribers(observer, route, 1)
                async with observe(observer, CHANNEL, route) as listener:
                    for kind, target, body, expected in (
                        ("room", "alpha", {"type": "chat"}, route),
                        ("room_view", "alpha", {"event": "evs"}, route),
                        ("sessions", None, {"type": "session_started"}, CHANNEL),
                        ("user", "u1", {"type": "notification"}, CHANNEL),
                    ):
                        await plane.publish(kind, target, body)
                        assert await received(listener, expected) == {
                            "kind": kind,
                            "target": target,
                            "origin": plane.origin,
                            "exclude": None,
                            "payload": body,
                        }
                await plane.unsubscribe_room("alpha")
                await wait_subscribers(observer, route, 0)
                assert not plane.subscribed_room_channels

    def test_invalid_backoff_configuration_fails_closed(self) -> None:
        """Non-positive or inverted reconnect backoff bounds raise ValueError."""
        with pytest.raises(ValueError, match="reconnect_initial_s"):
            WsBackplane("redis://127.0.0.1:0/0", reconnect_initial_s=0.0)
        with pytest.raises(ValueError, match="reconnect_max_s"):
            WsBackplane(
                "redis://127.0.0.1:0/0",
                reconnect_initial_s=2.0,
                reconnect_max_s=1.0,
            )

    async def test_subscribe_unsubscribe_empty_and_errors_and_module_wrappers(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Repeated changes are idempotent and tracking survives an unavailable transport."""
        with isolated_redis(tmp_path) as url:
            async with (
                aioredis.from_url(url) as observer,
                make_lifespan(url + "?encoding=ascii")(FastAPI()),
            ):
                plane = backplane.active()
                assert plane is not None
                await backplane.subscribe_room("")
                await backplane.unsubscribe_room("")
                assert not plane.subscribed_room_channels
                # A relay using an ASCII transport cannot encode this shard.
                await backplane.subscribe_room("pokoj-ž")
                assert plane.subscribed_room_channels == {room_channel("pokoj-ž")}
                await backplane.unsubscribe_room("pokoj-ž")
                assert any("failed to subscribe" in m for m in caplog.messages)
                assert any("failed to unsubscribe" in m for m in caplog.messages)
                for _ in range(2):
                    await backplane.subscribe_room("r-ok")
                await wait_subscribers(observer, room_channel("r-ok"), 1)
                for _ in range(2):
                    await backplane.unsubscribe_room("r-ok")
                await wait_subscribers(observer, room_channel("r-ok"), 0)
                assert not plane.subscribed_room_channels
        await plane.subscribe_room("offline")
        assert plane.subscribed_room_channels == {room_channel("offline")}
        await plane.unsubscribe_room("offline")
        assert not plane.subscribed_room_channels

    async def test_redis_drop_reconnects_with_backoff_and_resubscribes_rooms(
        self, app: FastAPI, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Recover an existing group socket and the current room set across a real outage."""
        with worker_settings(tmp_path, ""), ExitStack() as services:
            url = services.enter_context(isolated_redis(tmp_path))
            port = urlsplit(url).port
            assert port is not None
            async with make_lifespan(url + "?decode_responses=True")(app), open_room(app) as room:
                plane = backplane.active()
                assert plane is not None
                await plane.subscribe_room("withdrawn")
                async with aioredis.from_url(url) as observer:
                    await wait_subscribers(observer, room.route, 1)
                    await wait_subscribers(observer, room_channel("withdrawn"), 1)
                services.close()
                async with asyncio.timeout(120):
                    while not any("reconnect failed" in m for m in caplog.messages):
                        await asyncio.sleep(0.01)
                assert plane.running and not await plane.ready()
                await backplane.unsubscribe_room("withdrawn")
                await backplane.subscribe_room("added")
                assert services.enter_context(isolated_redis(tmp_path, port=port)) == url
                async with aioredis.from_url(url) as observer:
                    await wait_subscribers(observer, CHANNEL, 1)
                    await wait_subscribers(observer, room.route, 1)
                    await wait_subscribers(observer, room_channel("added"), 1)
                    assert await observer.pubsub_numsub(room_channel("withdrawn")) == [
                        (room_channel("withdrawn").encode(), 0)
                    ]
                    assert plane.reconnect_count == 1
                    assert await plane.ready()
                    message = {"type": "chat", "text": "after-restart"}
                    await send(observer, envelope("room", room.id, message), room.route)
                    assert await room.sockets["host"].receive() == message

    async def test_reconnect_exits_on_stop_during_backoff_and_skips_non_messages(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Cancellation interrupts the retry delay after real control frames and a drop."""
        with isolated_redis(tmp_path) as url:
            plane = WsBackplane(url, reconnect_initial_s=1.0)
            assert await plane.start()
            await plane.subscribe_room("transient")
            async with aioredis.from_url(url) as observer:
                await wait_subscribers(observer, room_channel("transient"), 1)
                await plane.unsubscribe_room("transient")
                await wait_subscribers(observer, room_channel("transient"), 0)
        try:
            async with asyncio.timeout(120):
                while not any("stream interrupted" in m for m in caplog.messages):
                    await asyncio.sleep(0.01)
        finally:
            await plane.stop()
        assert not plane.running and plane.reconnect_count == 0

    async def test_read_loop_returns_without_reconnecting_when_stopping_at_stream_end(
        self, tmp_path: Path
    ) -> None:
        """An immediate stop on server shutdown leaves no new reader or retry."""
        with isolated_redis(tmp_path) as url:
            plane = WsBackplane(url, reconnect_initial_s=0.01)
            assert await plane.start()
            assert await plane.ready()
        await plane.stop()
        assert not plane.running and plane.reconnect_count == 0
