# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Largest message that a socket reads
"""A message beyond the limit of the start command ends its connection unread.

A real server runs with the limit that the service unit and the container set, and a real
client sends to it over the loopback interface.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedError

from fluctara.ws.command_frames import MAX_FRAME_CHARACTERS, TOO_LONG, receive_command

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"


def _limit(script: str) -> int:
    """Read the limit in bytes from a start command."""
    (limit,) = re.findall(r"--ws-max-size (\d+)", (DEPLOY / script).read_text(encoding="utf-8"))
    return int(limit)


def _application() -> FastAPI:
    """Echo every command that the common reader of the sockets lets through."""
    app = FastAPI()

    @app.websocket("/echo")
    async def echo(ws: WebSocket) -> None:
        await ws.accept()
        with contextlib.suppress(WebSocketDisconnect):
            while True:
                await ws.send_json(await receive_command(ws))

    return app


async def test_a_message_beyond_the_limit_ends_only_its_connection() -> None:
    """Up to the limit the reader answers in words; beyond it the server closes with 1009."""
    limit = _limit("setup.sh")
    assert _limit("container-start.sh") == limit
    assert limit == 2 * MAX_FRAME_CHARACTERS

    server = uvicorn.Server(
        uvicorn.Config(_application(), port=0, log_level="warning", ws_max_size=limit)
    )
    serving = asyncio.create_task(server.serve())
    try:
        while not server.started:
            await asyncio.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        address = f"ws://127.0.0.1:{port}/echo"
        async with connect(address) as socket:
            await socket.send(" " * limit)
            assert json.loads(await socket.recv()) == {"type": "error", "msg": TOO_LONG}
            await socket.send('{"action": "status"}')
            assert json.loads(await socket.recv()) == {"action": "status"}
            await socket.send(" " * (limit + 1))
            with pytest.raises(ConnectionClosedError) as closed:
                await socket.recv()
            assert closed.value.rcvd is not None
            assert closed.value.rcvd.code == 1009
        async with connect(address) as another:
            await another.send('{"action": "status"}')
            assert json.loads(await another.recv()) == {"action": "status"}
    finally:
        server.should_exit = True
        await serving
