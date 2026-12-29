# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Redis transport for backplane checks
"""Run private Redis processes and observe their wire traffic and subscriptions."""

from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any, Literal

from redis import Redis
from redis import asyncio as aioredis
from redis.asyncio.client import PubSub
from redis.backoff import NoBackoff
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from redis.retry import Retry


@contextmanager
def redis_process(
    tmp_path: Path,
    *,
    port: int = 0,
    deny: Literal["ping", "publish"] | None = None,
    directory: Path | None = None,
    grace: float = 120,
) -> Iterator[tuple[subprocess.Popen[bytes], int]]:
    """Acquire one native child and retain sole responsibility for reaping it."""
    if port == 0:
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
                str(directory or tmp_path),
                *(["--rename-command", deny, ""] if deny else []),
            ],
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            yield process, port
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=120)


def ready_url(process: subprocess.Popen[bytes], port: int, *, timeout: float = 120) -> str:
    """Return the loopback address only if Redis identifies the exact expected child."""
    deadline = time.monotonic() + timeout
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
                    raise RuntimeError("Redis listener does not belong to the owned process")
            return f"redis://127.0.0.1:{port}/0"
        except OSError, RedisConnectionError, RedisTimeoutError:
            time.sleep(0.02)
    raise RuntimeError("Owned Redis process did not become ready")


@contextmanager
def isolated_redis(
    tmp_path: Path, *, port: int = 0, deny: Literal["ping", "publish"] | None = None
) -> Iterator[str]:
    """Expose a private Redis process only after its port and process ID agree."""
    with redis_process(tmp_path, port=port, deny=deny) as (child, actual_port):
        yield ready_url(child, actual_port)


async def wait_subscribers(publisher: aioredis.Redis, route: str, count: int) -> None:
    """Await Redis confirmation instead of assuming a socket write has been processed."""
    async with asyncio.timeout(120):
        while (await publisher.pubsub_numsub(route))[0][1] != count:
            await asyncio.sleep(0.01)


@asynccontextmanager
async def observe(client: aioredis.Redis, *channels: str) -> AsyncIterator[PubSub]:
    """Yield an independent Redis listener after every requested channel is active."""
    async with client.pubsub() as listener:
        await listener.subscribe(*channels)
        for index, channel in enumerate(channels, start=1):
            assert await listener.get_message(timeout=120) == {
                "type": "subscribe",
                "channel": channel.encode(),
                "pattern": None,
                "data": index,
            }
        yield listener


async def received(listener: PubSub, route: str) -> dict[str, Any]:
    """Return only the very next envelope and require the requested route on the wire."""
    message = await listener.get_message(timeout=120)
    assert message is not None and message["type"] == "message"
    assert message["channel"] == route.encode()
    envelope = json.loads(message["data"])
    assert isinstance(envelope, dict)
    return envelope


@contextmanager
def refused_redis() -> Iterator[str]:
    """Reserve an unused loopback port without allowing any incoming connection."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reserved:
        reserved.bind(("127.0.0.1", 0))
        yield f"redis://127.0.0.1:{reserved.getsockname()[1]}/0"
