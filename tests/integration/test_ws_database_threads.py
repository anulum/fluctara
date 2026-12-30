# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests of sockets that keep their data in the database
"""A socket asks the database in a worker thread, and the tabs of one account take turns."""

from __future__ import annotations

import asyncio
import threading
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

from fluctara.server import create_app
from tests.asgi_websocket_support import JsonSocket, json_socket

COHERENCE = "/ws/lazarus/one"
SOCKET_COMMANDS: dict[str, list[dict[str, object]]] = {
    "/ws/notifications": [
        {"action": "send"},
        {"action": "subscribe"},
        {"action": "send"},
        {"action": "list"},
        {"action": "stats"},
        {"action": "mark_read", "notification_id": "none"},
        {"action": "dismiss", "notification_id": "none"},
        {"action": "mark_all_read"},
        {"action": "evaluate_rules", "metrics": {"streak": 3}},
    ],
    COHERENCE: [
        {"action": "start"},
        {"action": "update", "dt": 0.1},
        {"action": "stop"},
        {"action": "status"},
    ],
}


async def _next(socket: JsonSocket) -> dict[str, Any]:
    """Return the next frame, which is always an object on this socket."""
    frame = await socket.receive()
    assert isinstance(frame, dict)
    return frame


async def _ask(socket: JsonSocket, command: dict[str, object]) -> list[dict[str, Any]]:
    """Send one command and return the notifications before its reply, and the reply."""
    await socket.send(command)
    frames = [await _next(socket)]
    while frames[-1]["type"] == "notification":
        frames.append(await _next(socket))
    return frames


@pytest.mark.asyncio
@pytest.mark.parametrize("path", SOCKET_COMMANDS)
async def test_the_database_is_asked_outside_the_event_loop(path: str) -> None:
    """No action of the socket runs a query in the thread that serves every connection."""
    app, user = create_app(), f"threads-{uuid4().hex}"
    asked: set[int] = set()

    def note(*_call: Any) -> None:
        asked.add(threading.get_ident())

    async with json_socket(app, user, path) as socket:
        event.listen(Engine, "before_cursor_execute", note)
        try:
            for command in SOCKET_COMMANDS[path]:
                asked.clear()
                reply = (await _ask(socket, {"user_id": user, **command}))[-1]
                assert reply["type"] != "error", command
                assert asked, command
                assert threading.get_ident() not in asked, command
        finally:
            event.remove(Engine, "before_cursor_execute", note)


@pytest.mark.asyncio
async def test_two_tabs_of_one_account_lose_no_step() -> None:
    """Steps that two tabs ask for at the same time add up to those of one tab."""
    app, user = create_app(), f"steps-{uuid4().hex}"
    step: dict[str, object] = {"action": "update", "dt": 0.1}

    async def advance(socket: JsonSocket, steps: int) -> None:
        for _ in range(steps):
            assert (await _ask(socket, step))[-1]["type"] == "state"

    async with json_socket(app, user, COHERENCE) as one, json_socket(app, user, COHERENCE) as two:
        states = []
        for shares in ((20, 0), (10, 10)):
            await _ask(one, {"action": "start"})
            await asyncio.gather(advance(one, shares[0]), advance(two, shares[1]))
            states.append((await _ask(two, {"action": "status"}))[-1]["phi"])
        assert states[0] == states[1]
