# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests of the threads for calls that may wait long
"""Calls that wait long have threads of their own, and samples need none."""

from __future__ import annotations

import asyncio
import json
import threading
import uuid
from contextvars import ContextVar
from queue import Full
from threading import Event

import pytest
from fastapi import FastAPI
from websockets.asyncio.client import connect

from fluctara.platform.waiting_threads import (
    ACCOUNT_QUESTIONS,
    WAITING_THREADS,
    ask_in_turn,
    run_waiting,
)
from fluctara.ws.device_samples import SampleQueue
from fluctara.ws.devices import _lazy_manager
from fluctara.ws.sensor_socket import ACCOUNT_SOCKETS
from tests.served_app_support import HANG_S, serving, socket_url

request_name: ContextVar[str] = ContextVar("request_name")


async def test_a_waiting_call_keeps_the_context_and_raises_its_error() -> None:
    """The call reads the caller's variables in a thread of the waiting calls."""

    def describe(greeting: str, *, end: str) -> tuple[str, bool]:
        """Return what the call sees."""
        kept_for_waiting = threading.current_thread().name.startswith("fluctara-waiting")
        return f"{greeting} {request_name.get()}{end}", kept_for_waiting

    request_name.set("first tab")
    assert await run_waiting(describe, "hello", end="!") == ("hello first tab!", True)
    with pytest.raises(ValueError, match="no number"):
        await run_waiting(int, "no number")


def test_one_account_cannot_take_every_waiting_thread() -> None:
    """All sockets and all questions of an account together leave threads free."""
    assert ACCOUNT_SOCKETS + ACCOUNT_QUESTIONS < WAITING_THREADS


async def test_the_questions_of_an_account_take_turns() -> None:
    """The next question waits for a thread that is done, also when its caller has left."""
    started: list[int] = []
    answers = [Event() for _ in range(ACCOUNT_QUESTIONS + 2)]

    def question(number: int) -> int:
        """Wait for the answer in the thread of the question."""
        started.append(number)
        assert answers[number].wait(HANG_S)
        return number

    async with asyncio.timeout(HANG_S):
        asked = [
            asyncio.create_task(ask_in_turn("busy", question, number))
            for number in range(len(answers))
        ]
        while len(started) < ACCOUNT_QUESTIONS:
            await asyncio.sleep(0.01)
        asked[0].cancel()
        with pytest.raises(asyncio.CancelledError):
            await asked[0]
        assert await ask_in_turn("other", str.upper, "at once") == "AT ONCE"
        assert sorted(started) == list(range(ACCOUNT_QUESTIONS))
        answers[0].set()
        while len(started) == ACCOUNT_QUESTIONS:
            await asyncio.sleep(0.01)
        assert started[-1] == ACCOUNT_QUESTIONS
        for answer in answers:
            answer.set()
        assert await asyncio.gather(*asked[1:]) == list(range(1, len(answers)))


async def test_an_ended_socket_waits_for_its_device_beside_the_server(app: FastAPI) -> None:
    """With every waiting thread taken the device stays until one is free, and nobody waits."""
    account, taken = uuid.uuid4().hex, Event()
    manager = _lazy_manager()
    async with serving(app) as server, asyncio.timeout(HANG_S):
        async with connect(socket_url(server, account, "/ws/devices")) as ws:
            await ws.send(json.dumps({"action": "connect", "device_type": "synthetic_hr"}))
            assert json.loads(await ws.recv())["type"] == "connected"
            held = [run_waiting(taken.wait, HANG_S) for _ in range(WAITING_THREADS)]
        try:
            async with connect(socket_url(server, uuid.uuid4().hex, "/ws/devices")) as other:
                await other.send(json.dumps({"action": "status"}))
                assert json.loads(await other.recv())["type"] == "status"
            assert len(manager.status(owner=account)["connections"]) == 1
        finally:
            taken.set()
        assert all(await asyncio.gather(*held))
        while manager.status(owner=account)["connections"]:
            await asyncio.sleep(0.01)


async def test_samples_from_a_thread_arrive_in_order() -> None:
    """The reader sleeps until a device thread delivers, however often it was woken before."""
    samples = SampleQueue(maxsize=3)
    for expected in range(3):
        reader = asyncio.create_task(samples.next())
        await asyncio.sleep(0)
        await asyncio.to_thread(samples.put_nowait, {"number": expected})
        async with asyncio.timeout(HANG_S):
            assert await reader == {"number": expected}
    for number in range(3):
        samples.put_nowait({"number": number})
    with pytest.raises(Full):
        samples.put_nowait({"number": 3})
    assert [(await samples.next())["number"] for _ in range(3)] == [0, 1, 2]


def test_a_sample_after_the_end_of_the_server_is_only_kept() -> None:
    """A device that delivers once more does not fail on the closed event loop."""

    async def make() -> SampleQueue:
        """Bind a queue to an event loop that ends with this call."""
        return SampleQueue(maxsize=1)

    samples = asyncio.run(make())
    samples.put_nowait({"number": 1})
    assert samples.get_nowait() == {"number": 1}
