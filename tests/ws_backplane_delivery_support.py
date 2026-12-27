# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual Redis to ASGI dispatch guards
"""Observe malformed dispatch isolation with live authenticated downstream WebSockets."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from redis import asyncio as aioredis

from fluctara.db import engine as db_engine
from fluctara.db.engine import sqlite_url_for_path
from fluctara.server import create_app
from fluctara.ws import backplane, group_session, notifications
from tests.asgi_websocket_support import JsonSocket, json_socket
from tests.ws_backplane_discard_support import isolated_redis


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
    """Wait for Redis to confirm subscription before publishing ordered delivery probes."""
    async with asyncio.timeout(120):
        while (await publisher.pubsub_numsub(route))[0][1] != 1:
            await asyncio.sleep(0)


async def exercise_dispatch_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """Start the real application lifespan before timing authenticated socket delivery."""
    monkeypatch.setattr(db_engine, "_engine", None)
    monkeypatch.setattr(db_engine, "_SessionLocal", None)
    monkeypatch.setattr(notifications, "_subscribers", {})
    monkeypatch.setattr(group_session, "_room_clients", {})
    database = tmp_path / "dispatch.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(database))
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(database))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-backplane-lifespan-key")
    for store in (
        "AUTH",
        "RIGHTS",
        "MAIL",
        "BILLING",
        "DELIVERY",
        "EVIDENCE_GRAPH",
        "CLAIM_LIFECYCLE",
    ):
        monkeypatch.setenv(f"FLUCTARA_{store}_DB_PATH", str(tmp_path / (store.lower() + ".db")))
    db_engine.init_db(sqlite_url_for_path(database))
    delivery_kind = "user" if kind == "malformed" else kind
    endpoint = "/ws/notifications" if delivery_kind == "user" else "/ws/group"
    channel = backplane.CHANNEL
    try:
        with isolated_redis(tmp_path) as url:
            monkeypatch.setenv("FLUCTARA_REDIS_URL", url)
            app = create_app()
            async with app.router.lifespan_context(app):
                subscriber = backplane.active()
                assert subscriber is not None and app.state.ws_backplane is subscriber
                assert subscriber.running
                publisher = aioredis.from_url(url)
                try:
                    async with json_socket(app, "5", endpoint) as socket:
                        target: str | None = None
                        if delivery_kind == "user":
                            await socket.send({"action": "subscribe", "user_id": "5"})
                            assert await socket.receive() == {
                                "type": "subscribed",
                                "user_id": "5",
                                "unread_count": 0,
                            }
                            target = "5"
                        else:
                            await socket.send(
                                {"action": "create", "protocol_id": "calm", "max_participants": 4}
                            )
                            created = await socket.receive()
                            assert isinstance(created, dict)
                            assert created["type"] == "room_created"
                            target = str(created["room_id"])
                        route = subscriber.channel_for(delivery_kind, target)
                        await wait_for_single_subscriber(publisher, route)

                        def payload(marker: str) -> dict[str, object]:
                            """Use a room projection signal or an ordinary delivered object."""
                            if delivery_kind == "room_view":
                                return {"event": "ended", "reason": marker}
                            return {"type": "dispatch-observation", "marker": marker}

                        def expected(marker: str) -> dict[str, object]:
                            """Describe the actual projection without filtering other frames."""
                            if delivery_kind == "room_view":
                                return {
                                    "type": "session_ended",
                                    "room_id": target,
                                    "group_avg": None,
                                    "reason": marker,
                                }
                            return payload(marker)

                        def envelope(body: object) -> dict[str, object]:
                            """Build a remote-worker envelope with a distinct origin."""
                            return {
                                "origin": "external-dispatch-test-peer",
                                "kind": delivery_kind,
                                "target": target,
                                "payload": body,
                                "exclude": None,
                            }

                        assert (
                            await publisher.publish(route, json.dumps(envelope(payload("before"))))
                            == 1
                        )
                        if kind == "malformed":
                            malformed = [
                                {**envelope(payload("forbidden")), "kind": "mystery"},
                                envelope("not a dict"),
                            ]
                        else:
                            malformed = [
                                {**envelope(payload("forbidden")), "target": value}
                                for value in (5, None, False, [5], {"user": "5"})
                            ]
                            missing = envelope(payload("forbidden"))
                            del missing["target"]
                            malformed.append(missing)
                        for invalid in malformed:
                            assert await publisher.publish(channel, json.dumps(invalid)) == 1
                        assert (
                            await publisher.publish(route, json.dumps(envelope(payload("after"))))
                            == 1
                        )
                        assert await receive_through(socket, expected("after")) == [
                            expected("before"),
                            expected("after"),
                        ]
                        assert subscriber.running
                        assert subscriber.reconnect_count == 0
                finally:
                    await publisher.aclose()
            assert not subscriber.running
            assert backplane.active() is None
            assert not hasattr(app.state, "ws_backplane")
    finally:
        group_session.reset_db_executor()
        db_engine.get_engine().dispose()
