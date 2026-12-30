# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Commands that arrive on a socket
"""Read one command from a socket without ending it on a frame that is none.

``WebSocket.receive_json`` raises on a text that is no JSON and on a binary frame. A handler
that calls it alone therefore loses the connection, and what it keeps for the client, to one
wrong frame. The sockets that take commands as JSON objects read them here.

Python's decoder accepts half of a surrogate pair. It cannot be written to a database or into
an answer, so it is refused with the broken texts.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect, status
from starlette.websockets import WebSocketState

NOT_JSON = "expected a JSON text message"
NOT_AN_OBJECT = "message must be an object"


async def read_command(ws: WebSocket) -> dict[str, Any] | str:
    """Return the next command, or the reason why the frame is none.

    Parameters
    ----------
    ws : WebSocket
        Accepted socket.

    Returns
    -------
    dict[str, Any] | str
        The decoded JSON object, or :data:`NOT_JSON` or :data:`NOT_AN_OBJECT`.

    Raises
    ------
    WebSocketDisconnect
        The client has closed the socket, or an answer could not be delivered to it.
    """
    if ws.application_state is not WebSocketState.CONNECTED:
        # A writer beside the handler met the broken connection; nothing more will arrive.
        raise WebSocketDisconnect(status.WS_1006_ABNORMAL_CLOSURE)
    event = await ws.receive()
    if event["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(event["code"])
    text = event.get("text")
    if text is None:
        return NOT_JSON
    try:
        command = json.loads(text)
        if "\\u" in text:
            # Only an escape can bring half of a surrogate pair.
            json.dumps(command, ensure_ascii=False).encode()
    except ValueError, RecursionError:
        return NOT_JSON
    return command if isinstance(command, dict) else NOT_AN_OBJECT


async def receive_command(ws: WebSocket) -> dict[str, Any] | None:
    """Return the next command, or answer an error frame and return None.

    Parameters
    ----------
    ws : WebSocket
        Accepted socket that nothing else writes to at the same time.

    Returns
    -------
    dict[str, Any] | None
        The decoded JSON object, or None after a frame that is no command.
    """
    command = await read_command(ws)
    if isinstance(command, str):
        await ws.send_json({"type": "error", "msg": command})
        return None
    return command
