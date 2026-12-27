# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real Redis reader-discard test journeys
"""Observe real Redis control/data frames through the production backplane reader."""

from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from redis import Redis
from redis import asyncio as aioredis
from redis.asyncio.client import PubSub
from redis.backoff import NoBackoff
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from redis.retry import Retry

from fluctara.ws import backplane
from fluctara.ws.backplane import WsBackplane


@contextmanager
def isolated_redis(tmp_path: Path) -> Iterator[str]:
    """Start one actual loopback-only Redis process and reap only that owned child."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    with (tmp_path / "redis.log").open("wb") as output:
        process = subprocess.Popen(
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
            ],
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("Owned Redis process exited before readiness")
                try:
                    with Redis(
                        host="127.0.0.1",
                        port=port,
                        socket_timeout=0.1,
                        socket_connect_timeout=0.1,
                        retry=Retry(NoBackoff(), 0),
                    ) as client:
                        info = client.info("server")
                        if not isinstance(info, dict) or info.get("process_id") != process.pid:
                            raise RuntimeError(
                                "Redis listener does not belong to the owned process"
                            )
                    break
                except OSError, RedisConnectionError, RedisTimeoutError:
                    time.sleep(0.02)
            else:
                raise RuntimeError("Owned Redis process did not become ready")
            yield f"redis://127.0.0.1:{port}/0"
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=120)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=120)


async def exercise_discarded_frames(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, malformed: bool
) -> None:
    """Require reader survival and exact delivery around real control or malformed wire frames."""
    channel = "fluctara:ws:discard-qualification"
    controls: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    deliveries: list[object] = []
    delivered = asyncio.Event()
    warmup = {
        "origin": "external-test-peer",
        "kind": "user",
        "target": "test-user",
        "payload": {"type": "notification", "message": "before"},
        "exclude": None,
    }
    sentinel = {**warmup, "payload": {"type": "notification", "message": "after"}}
    original_listen = PubSub.listen

    async def observed_listen(pubsub: PubSub) -> AsyncIterator[dict[str, Any]]:
        """Forward actual SDK messages unchanged and record subscription acknowledgements."""
        async for message in original_listen(pubsub):
            if message["type"] != "message":
                controls.put_nowait(message)
            yield message

    async def observe_delivery(envelope: dict[str, Any]) -> None:
        """Record actual parser dispatch, including any forwarded invalid value."""
        deliveries.append(envelope)
        if envelope == sentinel:
            delivered.set()

    monkeypatch.setattr(PubSub, "listen", observed_listen)
    monkeypatch.setattr(backplane, "_deliver_local", observe_delivery)

    async def expect_control(kind: str, name: str) -> None:
        """Require the actual Redis acknowledgement for a subscription transition."""
        message = await asyncio.wait_for(controls.get(), timeout=120)
        assert message["type"] == kind
        assert message["channel"] == name.encode()

    with isolated_redis(tmp_path) as url:
        subscriber = WsBackplane(url, channel=channel)
        publisher = aioredis.from_url(url)
        try:
            assert await subscriber.start()
            await expect_control("subscribe", channel)
            assert subscriber.running
            assert await publisher.publish(channel, json.dumps(warmup)) == 1
            if malformed:
                for payload in (b"\xff\xfe", b"not json", b"[1, 2]"):
                    assert await publisher.publish(channel, payload) == 1
            else:
                room = subscriber.channel_for("room", "discard-room")
                await subscriber.subscribe_room("discard-room")
                await expect_control("subscribe", room)
                assert subscriber.running
                await subscriber.unsubscribe_room("discard-room")
                await expect_control("unsubscribe", room)
                assert subscriber.running
            assert await publisher.publish(channel, json.dumps(sentinel)) == 1
            await asyncio.wait_for(delivered.wait(), timeout=120)
            assert deliveries == [warmup, sentinel]
            assert subscriber.running
            assert subscriber.reconnect_count == 0
        finally:
            await subscriber.stop()
            await publisher.aclose()
