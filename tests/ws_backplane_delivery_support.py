# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Backplane delivery through authenticated sockets
"""Serve a worker and retain every received frame through an ordered marker."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from fastapi import FastAPI
from redis import asyncio as aioredis

from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform.user_store_provider import service_auth_cleanup
from fluctara.server import create_app
from fluctara.ws import backplane, group_session
from tests.asgi_websocket_support import JsonSocket, json_socket
from tests.ws_backplane_discard_support import isolated_redis, wait_subscribers


async def receive_through(socket: JsonSocket, sentinel: object) -> list[object]:
    """Retain every frame up to an ordered valid sentinel, including any invalid delivery."""
    frames: list[object] = []
    async with asyncio.timeout(120):
        while True:
            frame = await socket.receive()
            frames.append(frame)
            if frame == sentinel:
                return frames


async def wait_for_single_subscriber(publisher: aioredis.Redis, route: str) -> None:
    """Wait until the application's only subscriber is listening on this channel."""
    await wait_subscribers(publisher, route, 1)


@contextmanager
def worker_settings(tmp_path: Path, url: str) -> Iterator[None]:
    """Keep the worker's service files and its Redis connection local to this test."""
    database = tmp_path / "dispatch.db"
    settings = {
        "FLUCTARA_DB_PATH": str(database),
        "FLUCTARA_DB_URL": sqlite_url_for_path(database),
        "FLUCTARA_REDIS_URL": url,
    }
    for store in (
        "AUTH",
        "RIGHTS",
        "MAIL",
        "BILLING",
        "DELIVERY",
        "EVIDENCE_GRAPH",
        "CLAIM_LIFECYCLE",
    ):
        settings[f"FLUCTARA_{store}_DB_PATH"] = str(tmp_path / (store.lower() + ".db"))
    if url:
        settings["FLUCTARA_PHI_ENCRYPTION_KEY"] = "synthetic-backplane-lifespan-key"
    else:
        settings["FLUCTARA_AUTH_DB_PATH"] = ":memory:"
        settings["FLUCTARA_RIGHTS_DB_PATH"] = ":memory:"
    before = {key: os.getenv(key) for key in settings}
    release_accounts = service_auth_cleanup()
    os.environ.update(settings)
    try:
        yield
    finally:
        release_accounts()
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


@asynccontextmanager
async def worker(tmp_path: Path) -> AsyncIterator[tuple[FastAPI, aioredis.Redis]]:
    """Start the real application and its private Redis server, then check both shut down."""
    with isolated_redis(tmp_path) as url, worker_settings(tmp_path, url):
        app = create_app()
        try:
            async with aioredis.from_url(url) as publisher:
                async with app.router.lifespan_context(app):
                    plane = backplane.active()
                    assert plane is not None and app.state.ws_backplane is plane
                    await wait_for_single_subscriber(publisher, backplane.CHANNEL)
                    assert await plane.ready()
                    yield app, publisher
                    assert plane.running and plane.reconnect_count == 0
                assert not plane.running and backplane.active() is None
                assert not hasattr(app.state, "ws_backplane")
                await wait_subscribers(publisher, backplane.CHANNEL, 0)
        finally:
            group_session.reset_db_executor()


@asynccontextmanager
async def inbox(app: FastAPI, uid: str = "5") -> AsyncIterator[JsonSocket]:
    """Authenticate, subscribe and require the initial acknowledgement before delivery."""
    async with json_socket(app, uid, "/ws/notifications") as socket:
        await socket.send({"action": "subscribe", "user_id": uid})
        assert await socket.receive() == {"type": "subscribed", "user_id": uid, "unread_count": 0}
        yield socket


def envelope(
    kind: str, target: str, payload: object, *, exclude: object = None
) -> dict[str, object]:
    """Encode a publication from a distinct worker without any access to the local registry."""
    return {
        "origin": "external-dispatch-test-peer",
        "kind": kind,
        "target": target,
        "payload": payload,
        "exclude": exclude,
    }


async def send(
    publisher: aioredis.Redis, message: dict[str, object], route: str = backplane.CHANNEL
) -> None:
    """Require one recipient on the actual channel for every remote envelope."""
    assert await publisher.publish(route, json.dumps(message)) == 1


async def exercise_dispatch_guard(tmp_path: Path, kind: str) -> None:
    """Check both good deliveries and the complete absence of every rejected payload."""
    delivery_kind = "user" if kind == "malformed" else kind
    async with worker(tmp_path) as (app, publisher):
        subscriber = backplane.active()
        assert subscriber is not None
        connection = inbox(app) if delivery_kind == "user" else json_socket(app, "5", "/ws/group")
        async with connection as socket:
            target = "5"
            if delivery_kind != "user":
                await socket.send(
                    {"action": "create", "protocol_id": "calm", "max_participants": 4}
                )
                created = await socket.receive()
                assert isinstance(created, dict) and created["type"] == "room_created"
                target = str(created["room_id"])
            route = subscriber.channel_for(delivery_kind, target)
            await wait_for_single_subscriber(publisher, route)

            def frame(marker: str) -> dict[str, object]:
                """Select a room projection signal or an ordinary delivered object."""
                if delivery_kind == "room_view":
                    return {"event": "ended", "reason": marker}
                return {"type": "dispatch-observation", "marker": marker}

            def expected(marker: str) -> dict[str, object]:
                """Specify the complete frame expected by the authenticated client."""
                if delivery_kind == "room_view":
                    return {
                        "type": "session_ended",
                        "room_id": target,
                        "group_avg": None,
                        "reason": marker,
                    }
                return frame(marker)

            await send(publisher, envelope(delivery_kind, target, frame("before")), route)
            invalid = envelope(delivery_kind, target, frame("forbidden"))
            if kind == "malformed":
                await send(publisher, {**invalid, "kind": "mystery"})
                await send(publisher, {**invalid, "payload": "not a dict"})
            else:
                for value in (5, None, False, [5], {"user": "5"}):
                    await send(publisher, {**invalid, "target": value})
                del invalid["target"]
                await send(publisher, invalid)
            await send(publisher, envelope(delivery_kind, target, frame("after")), route)
            assert await receive_through(socket, expected("after")) == [
                expected("before"),
                expected("after"),
            ]
