# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Backplane group checks
"""Join real group sockets and compare every member's ordered Redis deliveries."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from uuid import uuid4

from fastapi import FastAPI
from redis import asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.orm import Session

from fluctara.db import field_seal
from fluctara.db.engine import get_session, service_engine_cleanup
from fluctara.db.models import GenericStore
from fluctara.sessions.group import GroupRoomManager
from fluctara.sessions.group_state import (
    RELEASED_METRICS,
    SET_CHANGE_WAIT_TICKS,
    advance_release,
    average_tick,
    server_now,
)
from fluctara.ws import group_session
from fluctara.ws.backplane import room_channel
from tests.asgi_websocket_support import JsonSocket, json_socket
from tests.ws_backplane_delivery_support import envelope, receive_through, send


async def join(socket: JsonSocket, code: str, room_id: str) -> None:
    """Join an invitation-only room through its actual code."""
    await socket.send({"action": "join", "code": code})
    joined = await socket.receive()
    assert isinstance(joined, dict) and joined["type"] == "joined" and joined["room_id"] == room_id


@dataclass
class ConnectedRoom:
    """A room with one authenticated client per account and an independent store session."""

    id: str
    code: str
    sockets: dict[str, JsonSocket]
    db: Session

    @property
    def route(self) -> str:
        """Return the separate pub/sub channel for this room."""
        return room_channel(self.id)

    @property
    def manager(self) -> GroupRoomManager:
        """Access the same database the serving worker uses for fresh projections."""
        return GroupRoomManager(db=self.db)

    async def deliveries(self, publisher: aioredis.Redis) -> dict[str, list[object]]:
        """Compare streams up to a unique ordered marker, including every unexpected frame."""
        marker = {"type": "chat", "text": uuid4().hex}
        await send(publisher, envelope("room", self.id, marker), self.route)
        frames = {}
        for user, socket in self.sockets.items():
            observed = await receive_through(socket, marker)
            if len(observed) > 1:
                frames[user] = observed[:-1]
        return frames

    async def project(
        self, publisher: aioredis.Redis, signal: Mapping[str, object]
    ) -> dict[str, list[object]]:
        """Publish a score-free signal as another worker and read every local view."""
        await send(publisher, envelope("room_view", self.id, dict(signal)), self.route)
        return await self.deliveries(publisher)


@asynccontextmanager
async def open_room(
    app: FastAPI, *members: str, host: str = "host"
) -> AsyncIterator[ConnectedRoom]:
    """Create a room and consume exactly the acknowledgements for its invited accounts."""
    release = service_engine_cleanup()
    try:
        with get_session() as db:
            async with AsyncExitStack() as clients:
                owner = await clients.enter_async_context(json_socket(app, host, "/ws/group"))
                await owner.send({"action": "create", "protocol_id": "calm"})
                result = await owner.receive()
                assert isinstance(result, dict) and result["type"] == "room_created"
                room = ConnectedRoom(result["room_id"], result["join_code"], {host: owner}, db)
                try:
                    for member in members:
                        socket = await clients.enter_async_context(
                            json_socket(app, member, "/ws/group")
                        )
                        await join(socket, room.code, room.id)
                        for participant in room.sockets.values():
                            assert await participant.receive() == {
                                "type": "participant_joined",
                                "user_id": member,
                                "display_name": "",
                            }
                        room.sockets[member] = socket
                    yield room
                finally:
                    await clients.aclose()
                    room.manager.delete_room(room.id, host)
    finally:
        group_session.reset_db_executor()
        release()


def resume_history(room: ConnectedRoom, *, rings: dict[str, list[float]] | None = None) -> None:
    """Resume persisted observations from prior ticks so only the worker releases a band."""
    record = room.db.scalar(
        select(GenericStore).where(
            GenericStore.engine == "group",
            GenericStore.entity_type == "room",
            GenericStore.entity_id == room.id,
        )
    )
    assert record is not None
    data = json.loads(field_seal.unseal(record.data_json))
    tick = average_tick(server_now())
    if rings is not None:
        for member in data["participants"]:
            observations = rings.get(member["user_id"], [])
            member["evs_ring"] = [
                [tick - len(observations) + i, score] for i, score in enumerate(observations)
            ]
    for metric in RELEASED_METRICS:
        data.pop(metric.pending, None)
    for previous in range(tick - SET_CHANGE_WAIT_TICKS, tick):
        advance_release(data, previous)
    assert all(data[metric.state]["band"] is None for metric in RELEASED_METRICS)
    record.data_json = field_seal.seal(json.dumps(data))
    room.db.commit()


async def expect_pong(socket: JsonSocket) -> None:
    """Confirm the connection is still alive and has no preceding delivery."""
    await socket.send({"action": "ping", "t0": 731})
    reply = await socket.receive()
    assert isinstance(reply, dict) and reply["type"] == "pong" and reply["t0"] == 731
