# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests for the measured cost of a request
"""The cost of a request counts work on every thread and names each wait outside."""

from __future__ import annotations

import socket
import subprocess
import sys
import threading
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.request_cost_support import request_cost

_app = FastAPI()


@_app.get("/plain")
def _plain() -> dict[str, bool]:
    """Answer at once."""
    return {"ok": True}


@_app.get("/computing")
def _computing() -> dict[str, int]:
    """Compute for half a second of processor time and name the serving thread."""
    until = time.thread_time() + 0.5
    while time.thread_time() < until:
        sum(range(1000))
    return {"thread": threading.get_ident()}


@_app.get("/asking/{port}")
def _asking(port: int) -> dict[str, bool]:
    """Look up a name, connect to another service, pause and start a program."""
    socket.getaddrinfo("127.0.0.1", port)
    socket.create_connection(("127.0.0.1", port), timeout=120).close()
    time.sleep(0.001)
    subprocess.run([sys.executable, "-I", "-S", "-c", ""], check=True, timeout=300)
    return {"ok": True}


def test_a_plain_request_costs_little_and_waits_for_nothing() -> None:
    """A route that only answers names no wait."""
    client = TestClient(_app)
    with request_cost() as cost:
        assert client.get("/plain").status_code == 200
    assert cost.waited_for == []
    assert cost.processor_seconds > 0.0


def test_the_work_of_the_serving_thread_is_counted() -> None:
    """The calling thread only waits, and still the whole work of the route is measured."""
    client = TestClient(_app)
    with request_cost() as cost:
        served = client.get("/computing").json()
    assert served["thread"] != threading.get_ident()
    assert cost.processor_seconds >= 0.5


def test_every_call_that_leaves_the_process_is_named() -> None:
    """A lookup, a connection, a pause and a started program appear in their order."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        client = TestClient(_app)
        with request_cost() as cost:
            assert client.get(f"/asking/{server.getsockname()[1]}").status_code == 200
    seen = list(dict.fromkeys(cost.waited_for))
    assert seen == ["socket.getaddrinfo", "socket.connect", "time.sleep", "subprocess.Popen"]


def test_nothing_is_recorded_after_the_block_has_ended() -> None:
    """A later wait belongs to nobody, and two blocks do not disturb each other."""
    with request_cost() as outer:
        with request_cost() as inner:
            time.sleep(0.001)
        time.sleep(0.001)
    paused = threading.Thread(target=time.sleep, args=(0.001,))
    paused.start()
    paused.join(timeout=300)
    assert (inner.waited_for, outer.waited_for) == (["time.sleep"], ["time.sleep"] * 2)
