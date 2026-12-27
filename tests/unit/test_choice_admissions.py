# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Order of admitted requests and erasures
"""Check that an erasure covers the admitted requests and admits no new one meanwhile."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from threading import Event

import pytest
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route, WebSocketRoute
from starlette.testclient import TestClient
from starlette.websockets import WebSocket

from fluctara.middleware.choice_admission import ChoiceAdmissionMiddleware
from fluctara.privacy.admissions import ChoiceAdmissions, choice_admissions
from fluctara.privacy.consent_cleanup import CleanupFailed

_WAIT_SECONDS = 120.0
_READINGS = "PUR-BIOMETRIC"


class _Store:
    """A store without a lock of its own."""

    def __init__(self) -> None:
        self.readings: list[str] = []
        self.passes = 0

    def clean(self) -> dict[str, int]:
        """Remove every reading, as a forgetter does."""
        removed = len(self.readings)
        self.readings.clear()
        self.passes += 1
        return {"store": removed}


def _erase_elsewhere(register: ChoiceAdmissions, store: _Store) -> dict[str, int]:
    """Erase as another request does."""
    with register.operation():
        return register.erase("anna", _READINGS, store.clean)


def test_erasure_runs_at_once_and_again_after_the_admitted_request() -> None:
    """Remove the early reading first and the late one when its request has ended."""
    register, store = ChoiceAdmissions(_WAIT_SECONDS), _Store()
    admitted, first_pass, both_passes = Event(), Event(), Event()
    refused: list[bool] = []

    def request() -> None:
        with register.operation():
            assert register.admit("anna", _READINGS)
            assert register.admit("anna", _READINGS), "a second check in one request"
            store.readings.append("early")
            admitted.set()
            assert first_pass.wait(_WAIT_SECONDS)
            store.readings.append("late")

    def clean() -> dict[str, int]:
        with register.operation():
            refused.append(not register.admit("anna", _READINGS))
            assert register.admit("anna", "PUR-COGNITIVE")
            assert register.admit("boris", _READINGS)
        removed = store.clean()
        (both_passes if first_pass.is_set() else first_pass).set()
        return removed

    with ThreadPoolExecutor(1) as pool:
        writer = pool.submit(request)
        assert admitted.wait(_WAIT_SECONDS)
        assert register.erase("anna", _READINGS, clean) == {"store": 2}
        assert both_passes.is_set()
        writer.result(_WAIT_SECONDS)
    assert (store.readings, refused) == ([], [True, True])
    with register.operation():
        assert register.admit("anna", _READINGS), "the erasure has ended"


def test_erasure_without_an_admitted_request_needs_one_pass() -> None:
    """Another account and another purpose do not delay the erasure."""
    register, store = ChoiceAdmissions(drain_seconds=0.0), _Store()
    with register.operation():
        assert register.admit("boris", _READINGS)
        assert register.admit("anna", "PUR-COGNITIVE")
        assert register.erase("anna", _READINGS, store.clean) == {"store": 0}
    assert store.passes == 1


def test_erasure_reports_a_request_that_outlasts_the_wait() -> None:
    """Both passes run, and the caller learns that it has to repeat the erasure."""
    register, store = ChoiceAdmissions(drain_seconds=0.01), _Store()
    admitted, finish = Event(), Event()

    def request() -> None:
        with register.operation():
            assert register.admit("anna", _READINGS)
            admitted.set()
            assert finish.wait(_WAIT_SECONDS)
            store.readings.append("late")

    with ThreadPoolExecutor(1) as pool:
        writer = pool.submit(request)
        assert admitted.wait(_WAIT_SECONDS)
        with pytest.raises(CleanupFailed):
            register.erase("anna", _READINGS, store.clean)
        assert store.passes == 2
        finish.set()
        writer.result(_WAIT_SECONDS)
    assert register.erase("anna", _READINGS, store.clean) == {"store": 1}


def test_failed_erasure_keeps_its_error_and_ends() -> None:
    """A store that fails during the erasure does not leave the account closed."""
    register = ChoiceAdmissions()

    def fail() -> dict[str, int]:
        raise LookupError

    with pytest.raises(LookupError):
        register.erase("anna", _READINGS, fail)
    with register.operation():
        assert register.admit("anna", _READINGS)


def test_request_that_erases_does_not_wait_for_itself() -> None:
    """A request may check a choice and then end it."""
    register, store = ChoiceAdmissions(drain_seconds=0.0), _Store()
    with register.operation():
        assert register.admit("anna", _READINGS)
        register.erase("anna", _READINGS, store.clean)
    assert store.passes == 1


def test_work_outside_a_request_is_not_entered() -> None:
    """A check without an operation admits, and no erasure waits for it."""
    register, store = ChoiceAdmissions(drain_seconds=0.0), _Store()
    assert register.admit("anna", _READINGS)
    with register.operation():
        after_the_request = copy_context()
    assert after_the_request.run(register.admit, "anna", _READINGS)
    register.erase("anna", _READINGS, store.clean)
    assert store.passes == 1


def test_socket_leaves_while_it_waits_for_a_message() -> None:
    """An erasure waits for the message being handled and not for an idle connection."""
    register, store = ChoiceAdmissions(drain_seconds=0.0), _Store()
    with register.operation() as connection, ThreadPoolExecutor(1) as elsewhere:
        for _message in range(2):
            with register.idle(connection):
                assert register.admit("anna", _READINGS), "work beside the waiting reader"
                elsewhere.submit(_erase_elsewhere, register, store).result(_WAIT_SECONDS)
            assert register.admit("anna", _READINGS)
            with pytest.raises(CleanupFailed):
                elsewhere.submit(_erase_elsewhere, register, store).result(_WAIT_SECONDS)


@pytest.mark.parametrize("path", ["/async", "/thread"])
def test_middleware_keeps_a_request_entered_until_its_background_task_ended(path: str) -> None:
    """The scope covers worker threads and background work."""
    store = _Store()
    started, first_pass = Event(), Event()

    def late() -> None:
        started.set()
        assert first_pass.wait(_WAIT_SECONDS)
        store.readings.append("background")

    async def in_loop(_request: Request) -> PlainTextResponse:
        assert choice_admissions.admit("anna", _READINGS)
        return PlainTextResponse("ok", background=BackgroundTask(late))

    def in_thread(_request: Request) -> PlainTextResponse:
        assert choice_admissions.admit("anna", _READINGS)
        return PlainTextResponse("ok", background=BackgroundTask(late))

    app = Starlette(routes=[Route("/async", in_loop), Route("/thread", in_thread)])
    app.add_middleware(ChoiceAdmissionMiddleware)

    def clean() -> dict[str, int]:
        removed = store.clean()
        first_pass.set()
        return removed

    get: Callable[[str], object] = TestClient(app).get
    with ThreadPoolExecutor(1) as pool:
        reply = pool.submit(get, path)
        assert started.wait(_WAIT_SECONDS)
        assert choice_admissions.erase("anna", _READINGS, clean) == {"store": 1}
        reply.result(_WAIT_SECONDS)


def test_middleware_keeps_a_message_entered_until_the_next_one() -> None:
    """An erasure waits for the message being stored and ends while the socket is idle."""
    store = _Store()
    checked, first_pass = Event(), Event()

    def keep(reading: str) -> None:
        checked.set()
        assert first_pass.wait(_WAIT_SECONDS)
        store.readings.append(reading)

    def clean() -> dict[str, int]:
        removed = store.clean()
        first_pass.set()
        return removed

    async def socket(connection: WebSocket) -> None:
        await connection.accept()
        while (reading := await connection.receive_text()) != "end":
            assert choice_admissions.admit("anna", _READINGS)
            await run_in_threadpool(keep, reading)
            await connection.send_text("stored")
        await connection.close()

    app = Starlette(routes=[WebSocketRoute("/socket", socket)])
    app.add_middleware(ChoiceAdmissionMiddleware)
    with TestClient(app) as client, client.websocket_connect("/socket") as connection:
        connection.send_text("reading")
        assert checked.wait(_WAIT_SECONDS)
        assert choice_admissions.erase("anna", _READINGS, clean) == {"store": 1}
        assert connection.receive_text() == "stored"
        connection.send_text("end")
