# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests of the delivery of notifications to several tabs
"""A tab that does not read, and one that comes or goes, leave the other tabs undisturbed."""

from __future__ import annotations

import threading
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

from fluctara.server import create_app
from fluctara.ws import notifications
from tests.asgi_websocket_support import JsonSocket, json_socket

PATH = "/ws/notifications"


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
async def test_a_tab_that_does_not_read_holds_up_no_other_tab() -> None:
    """The others receive every notification, also one that arrives while the tab hangs."""
    app, user = create_app(), f"tabs-{uuid4().hex}"
    subscribe: dict[str, object] = {"action": "subscribe", "user_id": user}
    async with (
        json_socket(app, user, PATH, unread_frames=1) as hanging,
        json_socket(app, user, PATH) as sender,
    ):
        # Its one place is taken by the acknowledgement, which it never reads here.
        await hanging.send(subscribe)
        assert (await _ask(sender, subscribe))[0]["type"] == "subscribed"
        while len(notifications._subscribers.get(user, ())) < 2:
            await _ask(sender, {"action": "stats"})

        first = await _ask(sender, {"action": "send", "context": {"message": "one"}})
        assert [frame["type"] for frame in first] == ["notification", "sent"]
        assert first[0]["data"]["notification_id"] == first[1]["notification_id"]

        # Another tab joins while the frame for the hanging one is still on its way.
        async with json_socket(app, user, PATH) as late:
            assert (await _ask(late, subscribe))[0]["unread_count"] == 1
            second = await _ask(sender, {"action": "send", "context": {"message": "two"}})
            assert [frame["type"] for frame in second] == ["notification", "sent"]
            assert await _next(late) == second[0]

        kept = [(await _next(hanging))["type"] for _ in range(3)]
        assert kept == ["subscribed", "notification", "notification"]
    assert user not in notifications._subscribers


@pytest.mark.asyncio
async def test_the_database_is_asked_outside_the_event_loop() -> None:
    """No action of the socket runs a query in the thread that serves every connection."""
    app, user = create_app(), f"threads-{uuid4().hex}"
    asked: set[int] = set()

    def note(*_call: Any) -> None:
        asked.add(threading.get_ident())

    commands: list[dict[str, object]] = [
        {"action": "send"},
        {"action": "subscribe", "user_id": user},
        {"action": "send"},
        {"action": "list"},
        {"action": "stats"},
        {"action": "mark_read", "notification_id": "none"},
        {"action": "dismiss", "notification_id": "none"},
        {"action": "mark_all_read"},
        {"action": "evaluate_rules", "metrics": {"streak": 3}},
    ]
    async with json_socket(app, user, PATH) as socket:
        event.listen(Engine, "before_cursor_execute", note)
        try:
            for command in commands:
                asked.clear()
                reply = (await _ask(socket, command))[-1]
                assert reply["type"] != "error", command
                assert asked, command
                assert threading.get_ident() not in asked, command
        finally:
            event.remove(Engine, "before_cursor_execute", note)
