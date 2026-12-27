# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Owned Redis test-resource startup and retirement
"""Exercise real Redis failures, listener identity, shutdown and stopped-child reaping."""

from __future__ import annotations

import asyncio
import os
import signal
import subprocess
from contextlib import ExitStack
from pathlib import Path
from typing import BinaryIO, cast

import pytest
from redis import Redis
from redis import asyncio as aioredis
from redis.backoff import ExponentialBackoff
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from redis.retry import Retry

from tests.ws_backplane_delivery_support import wait_for_single_subscriber
from tests.ws_backplane_discard_support import isolated_redis


@pytest.mark.asyncio
async def test_subscription_readiness_observes_real_zero_then_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An actual subscriber registration releases the waiter and receives its first message."""
    route = "backplane-readiness-observation"
    observed: list[list[tuple[bytes, int]]] = []
    first_reply = asyncio.Event()
    with isolated_redis(tmp_path) as url:
        publisher = aioredis.from_url(url)
        subscriber = aioredis.from_url(url)
        pubsub = subscriber.pubsub()
        original = publisher.pubsub_numsub

        async def observe(*channels: str) -> list[tuple[bytes, int]]:
            """Forward the real Redis reply and expose its arrival without inventing counts."""
            reply = cast(list[tuple[bytes, int]], await original(*channels))
            observed.append(reply)
            first_reply.set()
            return reply

        monkeypatch.setattr(publisher, "pubsub_numsub", observe)
        try:
            async with asyncio.timeout(120), asyncio.TaskGroup() as tasks:
                waiter = tasks.create_task(wait_for_single_subscriber(publisher, route))
                await first_reply.wait()
                assert observed[0] == [(route.encode(), 0)]
                assert not waiter.done()
                await pubsub.subscribe(route)
                await waiter
                assert observed[-1] == [(route.encode(), 1)]
                assert await pubsub.get_message(timeout=120) == {
                    "type": "subscribe",
                    "pattern": None,
                    "channel": route.encode(),
                    "data": 1,
                }
                assert await publisher.publish(route, "first-real-frame") == 1
                assert await pubsub.get_message(timeout=120) == {
                    "type": "message",
                    "pattern": None,
                    "channel": route.encode(),
                    "data": b"first-real-frame",
                }
        finally:
            await pubsub.aclose()
            await subscriber.aclose()
            await publisher.aclose()


def test_startup_refusal_reaps_the_actual_failed_redis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real Redis configuration refusal cannot yield a ready URL or leave a child."""
    original = subprocess.Popen
    children: list[subprocess.Popen[bytes]] = []

    def launch(
        command: list[str], *, stdin: int, stdout: BinaryIO, stderr: int
    ) -> subprocess.Popen[bytes]:
        """Forward actual execution with a deliberately absent owned data directory."""
        command = list(command)
        command[command.index("--dir") + 1] = str(tmp_path / "absent")
        child = original(command, stdin=stdin, stdout=stdout, stderr=stderr)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", launch)
    with ExitStack() as stack, pytest.raises(RuntimeError, match="exited before readiness"):
        stack.enter_context(isolated_redis(tmp_path))
    assert len(children) == 1 and children[0].returncode not in (None, 0)
    assert b"FATAL CONFIG FILE ERROR" in (tmp_path / "redis.log").read_bytes()


def test_stopped_startup_has_a_deadline_and_reaps_only_its_actual_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stopped real child misses readiness and is killed after bounded graceful shutdown."""
    original = subprocess.Popen
    children: list[subprocess.Popen[bytes]] = []

    def launch(
        command: list[str], *, stdin: int, stdout: BinaryIO, stderr: int
    ) -> subprocess.Popen[bytes]:
        """Stop only the exact native child returned by the original process constructor."""
        child = original(command, stdin=stdin, stdout=stdout, stderr=stderr)
        children.append(child)
        os.kill(child.pid, signal.SIGSTOP)
        return child

    monkeypatch.setattr(subprocess, "Popen", launch)
    with ExitStack() as stack, pytest.raises(RuntimeError, match="did not become ready"):
        stack.enter_context(isolated_redis(tmp_path))
    assert len(children) == 1
    assert children[0].returncode == -signal.SIGKILL


def test_already_stopped_redis_is_reaped_after_its_real_shutdown_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Normal server shutdown before context exit still joins the exact owned child."""
    original = subprocess.Popen
    children: list[subprocess.Popen[bytes]] = []

    def launch(
        command: list[str], *, stdin: int, stdout: BinaryIO, stderr: int
    ) -> subprocess.Popen[bytes]:
        """Retain the actual child without replacing its streams, commands or process state."""
        child = original(command, stdin=stdin, stdout=stdout, stderr=stderr)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", launch)
    with isolated_redis(tmp_path) as url:
        with Redis.from_url(url, socket_timeout=1) as client:
            info = client.info("server")
            assert isinstance(info, dict) and info["process_id"] == children[0].pid
            client.shutdown(nosave=True)
        assert children[0].wait(timeout=120) == 0
    assert len(children) == 1 and children[0].returncode == 0


def test_another_owned_listener_cannot_impersonate_the_expected_redis_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An actual second Redis on the requested port must not satisfy the first child's readiness."""
    original = subprocess.Popen
    expected: list[subprocess.Popen[bytes]] = []
    companions: list[subprocess.Popen[bytes]] = []
    other = tmp_path / "companion"
    other.mkdir()
    with (other / "redis.log").open("wb") as companion_log:

        def launch(
            command: list[str], *, stdin: int, stdout: BinaryIO, stderr: int
        ) -> subprocess.Popen[bytes]:
            """Run two native Redis children with distinct actual ports and private directories."""
            port = int(command[command.index("--port") + 1])
            companion_command = list(command)
            companion_command[companion_command.index("--dir") + 1] = str(other)
            companion = original(
                companion_command, stdin=stdin, stdout=companion_log, stderr=stderr
            )
            companions.append(companion)
            with Redis(
                host="127.0.0.1",
                port=port,
                socket_timeout=0.1,
                socket_connect_timeout=0.1,
                retry=Retry(ExponentialBackoff(cap=0.1, base=0.01), 50),
                retry_on_error=[RedisConnectionError, RedisTimeoutError],
            ) as client:
                info = client.info("server")
                assert isinstance(info, dict) and info["process_id"] == companion.pid
            command = list(command)
            command[command.index("--port") + 1] = "0"
            command.extend(["--unixsocket", "expected.sock"])
            child = original(command, stdin=stdin, stdout=stdout, stderr=stderr, cwd=tmp_path)
            expected.append(child)
            return child

        monkeypatch.setattr(subprocess, "Popen", launch)
        try:
            with (
                ExitStack() as stack,
                pytest.raises(RuntimeError, match="does not belong to the owned process"),
            ):
                stack.enter_context(isolated_redis(tmp_path))
            assert len(expected) == len(companions) == 1
            assert expected[0].pid != companions[0].pid
            assert expected[0].returncode is not None
            assert companions[0].poll() is None
        finally:
            for companion in companions:
                companion.terminate()
                companion.wait(timeout=120)
