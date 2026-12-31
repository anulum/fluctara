# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sign-in and number of the sensor sockets
"""Sign in a sensor socket and limit how many of them an account holds open.

``/ws/devices``, ``/ws/closedloop`` and ``/ws/evs`` count together. The number is that of one
server process.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import AsyncIterator
from threading import Lock
from typing import Annotated

from fastapi import Depends, WebSocket, status

from fluctara.ws.auth import authenticate_ws

ACCOUNT_SOCKETS = 20
"""Sensor sockets of one account: the web client opens at most two in a tab."""

_open: Counter[str] = Counter()
_lock = Lock()


async def sensor_socket(ws: WebSocket) -> AsyncIterator[str | None]:
    """Authenticate a socket and hold one of the places of its account while it is served.

    Parameters
    ----------
    ws : WebSocket
        Socket that has not been accepted yet.

    Yields
    ------
    str | None
        Account of the socket, or None after the socket was closed. A socket too many first
        receives a ``socket_limit_reached`` frame; its close code is 1013, because it may
        connect once another one is closed.
    """
    user_id = await authenticate_ws(ws)
    if user_id is None:
        yield None
        return
    with _lock:
        free = _open[user_id] < ACCOUNT_SOCKETS
        if free:
            _open[user_id] += 1
    if not free:
        await ws.send_json(
            {
                "type": "error",
                "code": "socket_limit_reached",
                "limit": ACCOUNT_SOCKETS,
                "msg": (
                    f"Your account has {ACCOUNT_SOCKETS} sensor connections open. "
                    "Close a tab or an app that uses one, then connect again."
                ),
            }
        )
        await ws.close(code=status.WS_1013_TRY_AGAIN_LATER, reason="socket_limit_reached")
        yield None
        return
    try:
        yield user_id
    finally:
        with _lock:
            _open[user_id] -= 1
            if not _open[user_id]:
                del _open[user_id]


SensorAccount = Annotated[str | None, Depends(sensor_socket)]
"""Account of a sensor socket, or None when the socket was refused and is closed."""
