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

import asyncio
import contextlib
import json
import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import WebSocket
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
from fluctara.ws import notifications as ws_notifications
from fluctara.ws.backplane import WsBackplane, room_channel
from tests.ws_backplane_discard_support import isolated_redis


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


class _RecordingSocket:
    """Minimal WebSocket sink capturing delivered notification payloads."""

    def __init__(self) -> None:
        self.received: list[dict[str, Any]] = []
        self.delivered = asyncio.Event()

    async def send_json(self, payload: dict[str, Any]) -> None:
        """Record one delivered JSON payload and signal waiters."""
        self.received.append(payload)
        self.delivered.set()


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


def test_redis_ws_backplane_cross_worker_relay_and_sharded_rooms(tmp_path: Path) -> None:
    """Two live WsBackplane workers relay user broadcasts, filter echoes and shard rooms."""
    run_id = uuid.uuid4().hex
    channel = f"fluctara:ws:ci:{run_id}"
    user_id = f"user-ci-{run_id}"
    room_id = f"room-ci-{run_id}"

    async def _exercise(redis_url: str) -> None:
        sink = _RecordingSocket()
        ws_notifications._subscribers[user_id] = {cast(WebSocket, sink)}
        receiver = WsBackplane(redis_url, channel=channel)
        sender = WsBackplane(redis_url, channel=channel)
        observer = aioredis.from_url(redis_url, decode_responses=True)
        obs_pubsub = observer.pubsub()
        try:
            assert await receiver.start() is True
            assert await receiver.ready() is True

            sharded_ch = room_channel(room_id, base_channel=channel)
            await receiver.subscribe_room(room_id)
            assert sharded_ch in receiver.subscribed_room_channels
            await obs_pubsub.subscribe(sharded_ch)

            # Receiver ignores its own origin before a second worker joins.
            await receiver.publish("user", user_id, {"kind": "self-echo"})

            # Second worker joins and publishes: sender drops self-echo, receiver delivers once.
            assert await sender.start() is True
            assert await sender.ready() is True
            await sender.publish("user", user_id, {"kind": "remote-alert", "run": run_id})
            await asyncio.wait_for(sink.delivered.wait(), timeout=5.0)
            assert sink.received == [{"kind": "remote-alert", "run": run_id}]

            # Sharded room channel carries the room payload across Redis pub/sub.
            await sender.publish("room", room_id, {"kind": "room-cue", "run": run_id})
            wire_payload: dict[str, Any] | None = None
            async with asyncio.timeout(5.0):
                while wire_payload is None:
                    msg = await obs_pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
                    if msg is not None:
                        wire_payload = json.loads(str(msg["data"]))
            assert wire_payload["origin"] == sender.origin
            assert wire_payload["kind"] == "room"
            assert wire_payload["target"] == room_id
            assert wire_payload["payload"] == {"kind": "room-cue", "run": run_id}

            await receiver.unsubscribe_room(room_id)
            assert sharded_ch not in receiver.subscribed_room_channels
        finally:
            ws_notifications._subscribers.pop(user_id, None)
            await obs_pubsub.aclose()
            await observer.aclose()
            await sender.stop()
            await receiver.stop()

    with _redis_service_url(tmp_path) as url:
        asyncio.run(_exercise(url))
