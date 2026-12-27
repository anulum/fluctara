# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Serve the application under test on a real port
"""Run the application behind its real server and talk to its sockets over TCP."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any

import uvicorn
from fastapi import FastAPI
from websockets.sync.client import ClientConnection, connect

from fluctara.platform.auth import create_token, get_auth_secret

HANG_S = 120.0


@contextmanager
def served(app: FastAPI) -> Iterator[str]:
    """Serve an application on a free port and yield the address of its sockets.

    Parameters
    ----------
    app : FastAPI
        Application that is built already; its lifespan is not run.

    Yields
    ------
    str
        Address without a path, for example ``ws://127.0.0.1:43210``.
    """
    with socket.create_server(("127.0.0.1", 0)) as listener:
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_config=None))
        thread = threading.Thread(target=server.run, args=([listener],))
        thread.start()
        try:
            hang = time.monotonic() + HANG_S
            while not server.started:
                assert thread.is_alive() and time.monotonic() < hang, "the server did not start"
                time.sleep(0.01)
            yield f"ws://127.0.0.1:{listener.getsockname()[1]}"
        finally:
            server.should_exit = True
            thread.join(HANG_S)
            assert not thread.is_alive()


@asynccontextmanager
async def serving(app: FastAPI) -> AsyncIterator[str]:
    """Serve an application on the running event loop, whose threads the test can then set.

    Parameters
    ----------
    app : FastAPI
        Application that is built already; its lifespan is not run.

    Yields
    ------
    str
        Address without a path, for example ``ws://127.0.0.1:43210``.
    """
    with socket.create_server(("127.0.0.1", 0)) as listener:
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_config=None))
        running = asyncio.create_task(server.serve([listener]))
        try:
            async with asyncio.timeout(HANG_S):
                while not server.started:
                    await asyncio.sleep(0.01)
            yield f"ws://127.0.0.1:{listener.getsockname()[1]}"
        finally:
            server.should_exit = True
            await running


def socket_url(address: str, account: str, path: str) -> str:
    """Return the address of a socket with the token of an account.

    Parameters
    ----------
    address : str
        Address from :func:`served` or :func:`serving`.
    account : str
        Account that signs in.
    path : str
        Path of the socket.

    Returns
    -------
    str
        Address with the token.
    """
    return f"{address}{path}?token={create_token(account, get_auth_secret())}"


def open_socket(address: str, account: str, path: str) -> ClientConnection:
    """Open one socket of an account.

    Parameters
    ----------
    address : str
        Address from :func:`served`.
    account : str
        Account that signs in.
    path : str
        Path of the socket.

    Returns
    -------
    ClientConnection
        Open connection; use it as a context manager.
    """
    return connect(socket_url(address, account, path), open_timeout=HANG_S)


def answer(connection: ClientConnection) -> dict[str, Any]:
    """Read the next message of the server.

    Parameters
    ----------
    connection : ClientConnection
        Open connection.

    Returns
    -------
    dict[str, Any]
        Decoded message.
    """
    message: dict[str, Any] = json.loads(connection.recv(timeout=HANG_S))
    return message


def ask(connection: ClientConnection, message: dict[str, Any]) -> dict[str, Any]:
    """Send one message and read the answer.

    Parameters
    ----------
    connection : ClientConnection
        Open connection on which nothing else arrives.
    message : dict[str, Any]
        Message with its ``action``.

    Returns
    -------
    dict[str, Any]
        Decoded answer.
    """
    connection.send(json.dumps(message))
    return answer(connection)
