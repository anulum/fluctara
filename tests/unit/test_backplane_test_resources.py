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
from pathlib import Path

import pytest
from redis import Redis
from redis import asyncio as aioredis

from tests.ws_backplane_delivery_support import wait_for_single_subscriber
from tests.ws_backplane_discard_support import isolated_redis, ready_url, redis_process


async def test_subscription_readiness_observes_real_zero_then_delivery(tmp_path: Path) -> None:
    """Wait for an actual subscription and see its first ordered publication."""
    route = "backplane-readiness-observation"
    with isolated_redis(tmp_path) as url:
        async with (
            aioredis.from_url(url) as publisher,
            publisher.pubsub() as listener,
            asyncio.timeout(120),
            asyncio.TaskGroup() as tasks,
        ):
            waiter = tasks.create_task(wait_for_single_subscriber(publisher, route))
            assert await publisher.pubsub_numsub(route) == [(route.encode(), 0)]
            assert not waiter.done()
            await listener.subscribe(route)
            await waiter
            assert await publisher.pubsub_numsub(route) == [(route.encode(), 1)]
            assert await listener.get_message(timeout=120) == {
                "type": "subscribe",
                "pattern": None,
                "channel": route.encode(),
                "data": 1,
            }
            assert await publisher.publish(route, "first-real-frame") == 1
            assert await listener.get_message(timeout=120) == {
                "type": "message",
                "pattern": None,
                "channel": route.encode(),
                "data": b"first-real-frame",
            }


def test_startup_refusal_reaps_the_actual_failed_redis(tmp_path: Path) -> None:
    """An absent data directory causes a real Redis refusal before any URL is returned."""
    with (
        pytest.raises(RuntimeError, match="exited before readiness"),
        redis_process(tmp_path, directory=tmp_path / "absent") as (child, port),
    ):
        ready_url(child, port)
    assert child.returncode not in (None, 0)
    assert b"FATAL CONFIG FILE ERROR" in (tmp_path / "redis.log").read_bytes()


def test_stopped_startup_has_a_deadline_and_reaps_only_its_actual_child(tmp_path: Path) -> None:
    """Bound the readiness and graceful shutdown of a child stopped before its reply."""
    with (
        pytest.raises(RuntimeError, match="did not become ready"),
        redis_process(tmp_path, grace=0.1) as (child, port),
    ):
        child.send_signal(signal.SIGSTOP)
        pid, status = os.waitpid(child.pid, os.WUNTRACED)
        assert pid == child.pid and os.WIFSTOPPED(status)
        ready_url(child, port, timeout=0.1)
    assert child.returncode == -signal.SIGKILL


def test_already_stopped_redis_is_reaped_after_its_real_shutdown_command(tmp_path: Path) -> None:
    """A successful clean shutdown precedes the context's final wait."""
    with redis_process(tmp_path) as (child, port):
        with Redis.from_url(ready_url(child, port), socket_timeout=1) as client:
            info = client.info("server")
            assert isinstance(info, dict) and info["process_id"] == child.pid
            client.shutdown(nosave=True)
        assert child.wait(timeout=120) == 0
    assert child.returncode == 0


def test_another_owned_listener_cannot_impersonate_the_expected_redis_child(tmp_path: Path) -> None:
    """Cross two real loopback addresses and confirm refusal and independent teardown."""
    other = tmp_path / "companion"
    other.mkdir()
    with redis_process(other) as (companion, actual):
        companion_url = ready_url(companion, actual)
        with (
            pytest.raises(RuntimeError, match="does not belong to the owned process"),
            redis_process(tmp_path) as (child, expected),
        ):
            assert child.pid != companion.pid and actual != expected
            assert ready_url(child, expected) != companion_url
            ready_url(child, actual)
        assert child.returncode is not None
        assert companion.poll() is None
        assert ready_url(companion, actual) == companion_url
    assert companion.returncode == 0
