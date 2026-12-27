# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests that a slow connection does not hold back the others
"""A payment provider that answers slowly and busy threads do not stop other sockets.

The server runs with one shared thread of each kind, so a call that waits in a shared thread
stops every other account for good and the test ends at its time limit.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from typing import Any

import anyio.to_thread
import httpx
import pytest
from fastapi import FastAPI
from websockets.asyncio.client import ClientConnection, connect

from fluctara.devices.catalog import DEVICE_CATALOG
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.ws.devices import _lazy_manager
from tests.integration.test_ws_devices import _live_ble_rr_frame_payload
from tests.paid_membership import own_billing
from tests.served_app_support import HANG_S, serving, socket_url

PHYSICAL = next(kind.value for kind, info in DEVICE_CATALOG.items() if info.server_connectable)
SENSOR_FRAME = _live_ble_rr_frame_payload(simulated=False)


@contextmanager
def slow_provider(asked: list[str], answers: Event) -> Iterator[str]:
    """Serve a payment provider that notes who is asked for and answers after the event."""

    class Handler(BaseHTTPRequestHandler):
        """Answer that an account has no subscription, but not before the event."""

        def do_GET(self) -> None:
            """Keep the connection alive with blanks, which JSON allows, then answer."""
            asked.append(self.path.split("/")[4])
            body = b'{"id": "customer-1", "active_subscriptions": []}'
            blanks = 600
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(blanks + len(body)))
            self.end_headers()
            while blanks and not answers.wait(1):
                self.wfile.write(b" ")
                blanks -= 1
            self.wfile.write(b" " * blanks + body)

        def log_message(self, format: str, *args: Any) -> None:
            """Keep the output of the test clean."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        answers.set()
        server.shutdown()
        thread.join(HANG_S)
        server.server_close()


def _one_thread_of_each_kind() -> None:
    """Give the server one thread for coroutines and one for its synchronous functions."""
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(1))
    anyio.to_thread.current_default_thread_limiter().total_tokens = 1


@contextmanager
def slow_membership(folder: Path) -> Iterator[tuple[list[str], Event]]:
    """Let every plan question wait; yield the accounts asked for and the event of the answer."""
    asked: list[str] = []
    answers = Event()
    with (
        slow_provider(asked, answers) as address,
        own_billing(
            folder,
            POLAR_ACCESS_TOKEN="local-provider-test",
            POLAR_API_BASE=address,
            POLAR_PRODUCT_PRO_MONTHLY="test-pro",
        ),
    ):
        yield asked, answers


async def _until(happened: Callable[[], bool]) -> None:
    """Let the server work until something has happened."""
    async with asyncio.timeout(HANG_S):
        while not happened():
            await asyncio.sleep(0.01)


async def _ask(connection: ClientConnection, message: dict[str, Any]) -> dict[str, Any]:
    """Send one message and return the answer."""
    await connection.send(json.dumps(message))
    async with asyncio.timeout(HANG_S):
        answer: dict[str, Any] = json.loads(await connection.recv())
    return answer


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("/ws/devices", {"action": "connect", "device_type": PHYSICAL}),
        ("/ws/devices", {"action": "ingest_frame", "frame": SENSOR_FRAME}),
        ("/ws/closedloop", {"action": "ingest", "frame": SENSOR_FRAME}),
        ("/ws/closedloop", {"action": "start"}),
        ("/ws/ssgf", {"action": "status"}),
    ],
    ids=["connect", "sensor", "loop-sensor", "loop-start", "paid-socket"],
)
async def test_a_question_to_a_slow_provider_leaves_other_accounts_alone(
    app: FastAPI,
    grant_biometrics: Callable[[str], None],
    tmp_path: Path,
    path: str,
    message: dict[str, Any],
) -> None:
    """Two other sockets are served while the provider still holds the answer back."""
    waiting, other = uuid.uuid4().hex, uuid.uuid4().hex
    grant_biometrics(waiting)
    _one_thread_of_each_kind()
    async with serving(app) as server:
        with slow_membership(tmp_path) as (asked, answers):
            async with connect(socket_url(server, waiting, path)) as slow:
                held = asyncio.create_task(_ask(slow, message))
                await _until(lambda: waiting in asked)
                for free in ("/ws/devices", "/ws/closedloop"):
                    async with connect(socket_url(server, other, free)) as quick:
                        assert (await _ask(quick, {"action": "status"}))["type"] == "status"
                assert not held.done()
                answers.set()
                assert (await held)["code"] == "membership_required"


@pytest.mark.parametrize(
    ("path", "status"), [("/api/v1/ssgf/state", 402), ("/api/v1/sessions", 200)]
)
async def test_the_requests_of_one_account_leave_the_others_alone(
    app: FastAPI, tmp_path: Path, path: str, status: int
) -> None:
    """In an outage eight questions of an account wait for the provider, the others for them."""
    many, other = uuid.uuid4().hex, uuid.uuid4().hex

    async def request(client: httpx.AsyncClient, account: str) -> int:
        """Send one signed-in request and return the status of the answer."""
        token = create_token(account, get_auth_secret())
        reply = await client.get(path, headers={"Authorization": f"Bearer {token}"})
        return reply.status_code

    _one_thread_of_each_kind()
    async with (
        serving(app) as server,
        httpx.AsyncClient(
            base_url=server.replace("ws:", "http:"), timeout=HANG_S, trust_env=False
        ) as client,
    ):
        with slow_membership(tmp_path) as (asked, answers):
            held = [asyncio.create_task(request(client, many)) for _ in range(40)]
            await _until(lambda: asked.count(many) >= 8)
            held.append(asyncio.create_task(request(client, other)))
            await _until(lambda: other in asked)
            async with connect(socket_url(server, other, "/ws/devices")) as quick:
                assert (await _ask(quick, {"action": "status"}))["type"] == "status"
            assert asked.count(many) == 8
            assert not any(task.done() for task in held)
            answers.set()
            assert set(await asyncio.gather(*held)) == {status}


async def test_samples_arrive_while_the_shared_thread_is_busy(app: FastAPI) -> None:
    """The way of a sample to the socket of its account takes no shared thread."""
    busy = Event()
    _one_thread_of_each_kind()
    async with (
        serving(app) as server,
        connect(socket_url(server, uuid.uuid4().hex, "/ws/devices")) as other,
        connect(socket_url(server, uuid.uuid4().hex, "/ws/devices")) as ws,
    ):
        for socket in (other, ws):
            connected = await _ask(socket, {"action": "connect", "device_type": "synthetic_eeg"})
            assert connected["type"] == "connected"
        held = asyncio.get_running_loop().run_in_executor(None, busy.wait, HANG_S)
        try:
            async with asyncio.timeout(HANG_S):
                samples = [json.loads(await ws.recv()) for _ in range(20)]
        finally:
            busy.set()
        assert await held
    assert {sample["device_id"] for sample in samples} == {connected["device_id"]}


async def test_a_socket_that_closes_during_a_question_gives_its_device_back(
    app: FastAPI, tmp_path: Path
) -> None:
    """Samples that no longer find their socket do no harm, and the device is released."""
    account = uuid.uuid4().hex
    manager = _lazy_manager()
    async with serving(app) as server:
        with slow_membership(tmp_path) as (asked, answers):
            async with connect(socket_url(server, account, "/ws/devices")) as ws:
                await _ask(ws, {"action": "connect", "device_type": "synthetic_eeg"})
                await ws.send(json.dumps({"action": "connect", "device_type": PHYSICAL}))
                await _until(lambda: account in asked)
            (device,) = manager.status(owner=account)["connections"].values()
            enough = device["samples_received"] + 5
            await _until(
                lambda: all(
                    connection["samples_received"] >= enough
                    for connection in manager.status(owner=account)["connections"].values()
                )
            )
            assert len(manager.status(owner=account)["connections"]) == 1
            answers.set()
            await _until(lambda: not manager.status(owner=account)["connections"])
