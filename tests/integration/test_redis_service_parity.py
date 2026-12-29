# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Live Redis service parity suite
"""Verify all four Redis-backed runtime subsystems against a live Redis server.

When ``FLUCTARA_TEST_REDIS_URL`` is set (as in the CI ``redis`` service job),
every test talks directly to that external Redis service and verifies live
reachability fail-closed. When ``FLUCTARA_REQUIRE_REDIS_SERVICE=1`` is set,
an empty URL raises instead of falling back. In local and sharded lanes where
no external URL is exported, the suite starts an owned loopback ``redis-server``
via :func:`tests.ws_backplane_discard_support.isolated_redis` so zero tests
are skipped.
"""

from __future__ import annotations

import contextlib
import json
import os
import uuid
from collections.abc import Iterator
from contextlib import AsyncExitStack, contextmanager
from pathlib import Path

import pytest
from fastapi import FastAPI
from redis import Redis
from redis import asyncio as aioredis
from redis.backoff import NoBackoff
from redis.retry import Retry

from fluctara.middleware.shared_counters import RedisSharedCounterStore
from fluctara.safety.flight_bundle_store import (
    SAFETY_FLIGHT_BUNDLE_BOUND,
    SAFETY_FLIGHT_BUNDLE_TTL_S,
    RedisFlightBundleStore,
)
from fluctara.webhooks.replay_store import (
    REPLAY_ACQUIRED,
    REPLAY_IN_FLIGHT,
    REPLAY_PROCESSED,
    RedisReplayStore,
)
from fluctara.ws.backplane import WsBackplane, room_channel
from tests.ws_backplane_delivery_support import envelope, inbox, worker_settings
from tests.ws_backplane_discard_support import isolated_redis, observe, received, wait_subscribers
from tests.ws_backplane_room_support import open_room


@contextmanager
def _redis_service_url(tmp_path: Path) -> Iterator[str]:
    """Resolve the external CI Redis service URL or start an isolated local server."""
    configured = os.environ.get("FLUCTARA_TEST_REDIS_URL", "").strip()
    require_service = os.environ.get("FLUCTARA_REQUIRE_REDIS_SERVICE", "").strip() == "1"
    if configured:
        client = Redis.from_url(
            configured,
            socket_timeout=2.0,
            socket_connect_timeout=2.0,
            retry=Retry(NoBackoff(), 0),
        )
        try:
            assert client.ping() is True
        finally:
            client.close()
        yield configured
        return
    if require_service:
        raise RuntimeError(
            "FLUCTARA_REQUIRE_REDIS_SERVICE=1 requires FLUCTARA_TEST_REDIS_URL to be set"
        )
    with isolated_redis(tmp_path) as local_url:
        yield local_url


def _delete_prefix(redis_url: str, prefix: str) -> None:
    """Remove test keys matching ``prefix`` from a shared Redis instance."""
    client = Redis.from_url(redis_url, decode_responses=True)
    try:
        keys = list(client.scan_iter(match=f"{prefix}*", count=200))
        if keys:
            client.delete(*keys)
    finally:
        client.close()


def _restore_env(saved: dict[str, str | None]) -> None:
    """Restore previously saved environment variables."""
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def test_redis_service_url_contract_enforces_strict_mode_and_external_ping(
    tmp_path: Path,
) -> None:
    """Strict CI mode fails closed on an empty URL and verifies external PING directly."""
    keys = ("FLUCTARA_TEST_REDIS_URL", "FLUCTARA_REQUIRE_REDIS_SERVICE")
    saved = {key: os.environ.get(key) for key in keys}
    try:
        os.environ["FLUCTARA_TEST_REDIS_URL"] = ""
        os.environ["FLUCTARA_REQUIRE_REDIS_SERVICE"] = "1"
        _restore_env({"FLUCTARA_REQUIRE_REDIS_SERVICE": "1"})
        with pytest.raises(RuntimeError, match="FLUCTARA_REQUIRE_REDIS_SERVICE=1"):
            _redis_service_url(tmp_path).__enter__()

        # A job that supplies the service has no local server binary; the supplied URL is
        # then the live endpoint. Without one, a disposable local server stands in.
        supplied = saved["FLUCTARA_TEST_REDIS_URL"]
        live: contextlib.AbstractContextManager[str] = (
            contextlib.nullcontext(supplied) if supplied else isolated_redis(tmp_path)
        )
        with live as live_url:
            os.environ["FLUCTARA_TEST_REDIS_URL"] = live_url
            os.environ["FLUCTARA_REQUIRE_REDIS_SERVICE"] = "1"
            with _redis_service_url(tmp_path) as resolved:
                assert resolved == live_url
            _delete_prefix(live_url, f"fluctara:ci-test:empty:{uuid.uuid4().hex}")
    finally:
        _restore_env(saved)


def test_redis_shared_counter_store_atomic_rate_limit_and_quota(tmp_path: Path) -> None:
    """Two RedisSharedCounterStore clients enforce shared Lua rate limits and quotas."""
    prefix = f"fluctara:ci-test:counters:{uuid.uuid4().hex}"
    with _redis_service_url(tmp_path) as url:
        first = RedisSharedCounterStore(redis_url=url, key_prefix=prefix)
        second = RedisSharedCounterStore(redis_url=url, key_prefix=prefix)
        try:
            d1 = first.check_rate_limit(
                namespace="api",
                client_key="client-a",
                limit=2,
                global_limit=3,
                window_seconds=60,
                now=1_000.0,
            )
            d2 = second.check_rate_limit(
                namespace="api",
                client_key="client-a",
                limit=2,
                global_limit=3,
                window_seconds=60,
                now=1_001.0,
            )
            d3 = first.check_rate_limit(
                namespace="api",
                client_key="client-a",
                limit=2,
                global_limit=3,
                window_seconds=60,
                now=1_002.0,
            )
            d4 = second.check_rate_limit(
                namespace="api",
                client_key="client-b",
                limit=2,
                global_limit=3,
                window_seconds=60,
                now=1_003.0,
            )
            d5 = first.check_rate_limit(
                namespace="api",
                client_key="client-b",
                limit=2,
                global_limit=3,
                window_seconds=60,
                now=1_004.0,
            )
            d_expired = second.check_rate_limit(
                namespace="api",
                client_key="client-a",
                limit=2,
                global_limit=3,
                window_seconds=60,
                now=1_070.0,
            )

            assert d1.allowed and d1.remaining == 1 and d1.global_remaining == 2
            assert d2.allowed and d2.remaining == 0 and d2.global_remaining == 1
            assert not d3.allowed and d3.limited_scope == "client"
            assert d4.allowed and d4.global_remaining == 0
            assert not d5.allowed and d5.limited_scope == "global"
            assert d_expired.allowed and d_expired.remaining == 1

            q1 = first.increment_quota(subject_key="user-1", bucket="2026-12-14", window_seconds=60)
            q2 = second.increment_quota(
                subject_key="user-1", bucket="2026-12-14", window_seconds=60
            )
            assert (q1, q2) == (1, 2)
        finally:
            first.close()
            second.close()
            _delete_prefix(url, prefix)


def test_redis_webhook_replay_store_claim_release_finish_and_forget(tmp_path: Path) -> None:
    """Two RedisReplayStore clients share atomic Lua claim, ownership release and finish."""
    namespace = f"ci-polar-{uuid.uuid4().hex}"
    with _redis_service_url(tmp_path) as url:
        first = RedisReplayStore(url)
        second = RedisReplayStore(url)
        try:
            claim1 = first.claim(namespace, "evt-1", expires_at=1_060.0, now=1_000.0)
            assert claim1.state == REPLAY_ACQUIRED and claim1.token

            contended = second.claim(namespace, "evt-1", expires_at=1_060.0, now=1_001.0)
            assert contended.state == REPLAY_IN_FLIGHT

            second.release(namespace, "evt-1", "wrong-token")
            still_held = second.claim(namespace, "evt-1", expires_at=1_060.0, now=1_002.0)
            assert still_held.state == REPLAY_IN_FLIGHT

            first.release(namespace, "evt-1", claim1.token)
            claim2 = second.claim(namespace, "evt-1", expires_at=1_060.0, now=1_003.0)
            assert claim2.state == REPLAY_ACQUIRED

            second.finish(namespace, "evt-1", expires_at=1_300.0, now=1_004.0)
            done = first.claim(namespace, "evt-1", expires_at=1_060.0, now=1_005.0)
            assert done.state == REPLAY_PROCESSED

            first.forget(namespace)
            reacquired = second.claim(namespace, "evt-1", expires_at=1_060.0, now=1_006.0)
            assert reacquired.state == REPLAY_ACQUIRED
        finally:
            first.forget(namespace)
            first.close()
            second.close()


def test_redis_safety_flight_bundle_store_window_bound_and_erasure(tmp_path: Path) -> None:
    """Two RedisFlightBundleStore clients share TTL window, ring cap and full erasure."""
    user_id = f"ci-safety-{uuid.uuid4().hex}"
    with _redis_service_url(tmp_path) as url:
        first = RedisFlightBundleStore(url)
        second = RedisFlightBundleStore(url)
        try:
            assert first.append(user_id, '{"seq":0}', 100.0) == 1
            assert second.count(user_id, 100.0 + SAFETY_FLIGHT_BUNDLE_TTL_S - 0.5) == 1
            assert second.count(user_id, 100.0 + SAFETY_FLIGHT_BUNDLE_TTL_S) == 0

            for index in range(SAFETY_FLIGHT_BUNDLE_BOUND + 3):
                first.append(user_id, json.dumps({"seq": index}), 200.0 + index)
            assert (
                second.count(user_id, 200.0 + SAFETY_FLIGHT_BUNDLE_BOUND + 2)
                == SAFETY_FLIGHT_BUNDLE_BOUND
            )
            assert second.forget(user_id) == SAFETY_FLIGHT_BUNDLE_BOUND
            assert first.count(user_id, 200.0 + SAFETY_FLIGHT_BUNDLE_BOUND + 2) == 0
        finally:
            first.forget(user_id)
            first.close()
            second.close()


async def test_redis_ws_backplane_cross_worker_relay_and_sharded_rooms(
    app: FastAPI, tmp_path: Path
) -> None:
    """Follow worker publications through Redis to authenticated notification and group clients."""
    run_id = uuid.uuid4().hex
    channel = f"fluctara:ws:ci:{run_id}"
    user_id = f"user-ci-{run_id}"
    with _redis_service_url(tmp_path) as url, worker_settings(tmp_path, ""):
        async with (
            open_room(app) as room,
            inbox(app, user_id) as user,
            aioredis.from_url(url) as observer,
            AsyncExitStack() as workers,
        ):
            receiver = WsBackplane(url, channel=channel)
            workers.push_async_callback(receiver.stop)
            assert await receiver.start() and await receiver.ready()
            await wait_subscribers(observer, channel, 1)
            route = room_channel(room.id, base_channel=channel)
            await receiver.subscribe_room(room.id)
            assert receiver.subscribed_room_channels == {route}
            await wait_subscribers(observer, route, 1)

            # Only the publishing worker is listening when its own alert reaches Redis.
            async with observe(observer, channel) as wire:
                echo = {"kind": "self-echo"}
                await receiver.publish("user", user_id, echo)
                assert await received(wire, channel) == {
                    **envelope("user", user_id, echo),
                    "origin": receiver.origin,
                }

            sender = WsBackplane(url, channel=channel)
            workers.push_async_callback(sender.stop)
            assert await sender.start() and await sender.ready()
            await wait_subscribers(observer, channel, 2)
            alert = {"kind": "remote-alert", "run": run_id}
            await sender.publish("user", user_id, alert)
            assert await user.receive() == alert

            # The other worker must process its own alert before it can relay this reply.
            reply = {"kind": "reply", "run": run_id}
            await receiver.publish("user", user_id, reply)
            assert await user.receive() == reply

            async with observe(observer, route) as wire:
                cue = {"kind": "room-cue", "run": run_id}
                await sender.publish("room", room.id, cue)
                assert await received(wire, route) == {
                    **envelope("room", room.id, cue),
                    "origin": sender.origin,
                }
                assert await room.sockets["host"].receive() == cue

            await receiver.unsubscribe_room(room.id)
            assert not receiver.subscribed_room_channels
            await wait_subscribers(observer, route, 0)
