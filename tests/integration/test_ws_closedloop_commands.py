# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop command lifecycle
"""Verify command validation and cancellation on authenticated closed-loop sockets."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.closedloop.provider import get_demo_coordinator, reset_coordinators
from fluctara.ws.closedloop import router
from tests.asgi_websocket_support import json_socket

PATH = "/ws/closedloop"
START = {"action": "start", "demo": True, "command_generation": True}


def test_invalid_commands_preserve_the_running_demo(app: FastAPI, client: TestClient) -> None:
    """Reject malformed frames without changing the active loop or the last accepted target."""
    reset_coordinators()
    try:
        # Production builds its lazy route tables in lifespan before accepting sockets.
        with client:
            before = client.get("/api/v1/closedloop/status")
            assert before.status_code == 200
            assert before.json()["running"] is False
            asyncio.run(check_acknowledgements(app))
            after = client.get("/api/v1/closedloop/status")
            assert after.status_code == 200
            assert after.json() == before.json()
    finally:
        reset_coordinators()


async def check_acknowledgements(app: FastAPI) -> None:
    """Verify the wire responses and actual coordinator state through a rejected mode switch."""
    user = "test_user"
    async with json_socket(app, user, PATH) as socket:
        await socket.send(START)
        assert await socket.receive() == {"type": "started", "command_generation": 1}
        await socket.send({"action": "start", "demo": False, "command_generation": 1})
        assert await socket.receive() == {
            "type": "error",
            "msg": "start.command_generation must be true or false",
        }
        ack: dict[str, object] = {
            "action": "command_ack",
            "command_generation": 1,
            "command_id": 7,
            "target_hz": 9.5,
        }
        await socket.send(ack)
        assert await socket.receive() == {
            "type": "command_ack",
            "accepted": True,
            "command_generation": 1,
            "command_id": 7,
            "target_hz": 9.5,
        }
        coordinator = get_demo_coordinator(user)
        for field, invalid, requirement in (
            ("command_generation", (True, -1, 1.5), "a non-negative integer"),
            ("command_id", (False, 0, "7"), "a positive integer"),
            ("target_hz", (True, "10", 0, -0.5), "a positive number"),
        ):
            for value in invalid:
                await socket.send({**ack, "target_hz": 11.0, field: value})
                assert await socket.receive() == {
                    "type": "error",
                    "msg": f"command_ack.{field} must be {requirement}",
                }
                assert coordinator.last_acknowledged_generation == 1
                assert coordinator.last_acknowledged_target_hz == 9.5
        # Send a JSON number that overflows binary64 on decoding.
        await socket.inbound.put(
            {
                "type": "websocket.receive",
                "text": '{"action":"command_ack","command_generation":1,"target_hz":1e309}',
            }
        )
        assert await socket.receive() == {
            "type": "error",
            "msg": "command_ack.target_hz must be a positive number",
        }
        assert coordinator.last_acknowledged_target_hz == 9.5
        await socket.send({"action": "stop"})
        assert await socket.receive() == {"type": "stopped", "command_generation": 1}
        assert not coordinator.is_running


def test_second_socket_stops_a_pending_adaptation() -> None:
    """Suppress a computed command before dispatch, then reject its late acknowledgement."""
    app = FastAPI()
    app.include_router(router)
    reset_coordinators()
    try:
        asyncio.run(check_concurrent_stop(app))
    finally:
        reset_coordinators()


async def check_concurrent_stop(app: FastAPI) -> None:
    """Queue both clients on one worker so stop follows evaluation and precedes delivery."""
    user = "demo-stop-owner"
    loop = asyncio.get_running_loop()
    loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
    async with json_socket(app, user, PATH) as player, json_socket(app, user, PATH) as control:
        for generation, socket in enumerate((control, player), start=1):
            await socket.send(START)
            assert await socket.receive() == {"type": "started", "command_generation": generation}

        # Queue both lookups before admitting either, then hold the worker
        # until both lookup callbacks have queued evaluation followed by stop.
        lookups = Event()
        commands = Event()
        lookup_wait = loop.run_in_executor(None, lookups.wait, 5)
        try:
            await player.send({"action": "demo_ingest", "coherence": 0.1, "step": 1})
            await control.send({"action": "stop"})
            await asyncio.sleep(0)
            lookup_boundary = loop.run_in_executor(None, lookups.is_set)
            command_wait = loop.run_in_executor(None, commands.wait, 5)
            lookups.set()
            assert await lookup_boundary
        finally:
            lookups.set()
            commands.set()
        assert await lookup_wait
        assert await command_wait
        assert await control.receive() == {"type": "stopped", "command_generation": 2}
        response = await player.receive()
        assert response == {
            "type": "stopped",
            "command_generation": 2,
            "suppressed_generation": 2,
            "reason": "remote_stop",
        }, response
        await player.send({"action": "history"})
        history = await player.receive()
        assert isinstance(history, dict) and history["type"] == "history"
        (event,) = history["events"]
        assert event["action"].startswith("adjust_frequency:")

        await player.send(START)
        assert await player.receive() == {"type": "started", "command_generation": 3}
        target = float(event["action"].split(":")[1])
        await player.send({"action": "command_ack", "command_generation": 2, "target_hz": target})
        assert await player.receive() == {
            "type": "command_ack",
            "accepted": False,
            "command_generation": 3,
        }
        assert get_demo_coordinator(user).last_acknowledged_target_hz is None
