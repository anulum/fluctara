# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests of the plan behind a running closed loop
"""A closed loop on own readings lasts as long as its plan, and no reading waits for the plan.

The loops run in the real service. The plan is asked for every ten seconds, so each test
sends readings for a little longer than that.
"""

from __future__ import annotations

import os
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from fluctara.api.v1 import billing
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.closedloop.provider import get_coordinator
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.sessions import registry
from tests.integration.test_ws_devices import _live_ble_rr_frame_payload
from tests.membership_provider import PolarState, membership_provider
from tests.paid_membership import join_plan, own_billing

ACCOUNT = "loop-member"
HANG_S = 120.0
ASK_AGAIN_S = 10.0


@pytest.fixture
def member(
    app: FastAPI, grant_biometrics: Callable[[str], None], tmp_path: Path
) -> Iterator[TestClient]:
    """Sign in an account that allows its readings, on a billing store of its own."""
    grant_biometrics(ACCOUNT)
    with own_billing(tmp_path):
        client = TestClient(app)
        client.headers["Authorization"] = f"Bearer {create_token(ACCOUNT, get_auth_secret())}"
        yield client


def _socket(client: TestClient, path: str) -> WebSocketTestSession:
    """Open one of the two sockets that feed the loop."""
    return client.websocket_connect(f"{path}?token={create_token(ACCOUNT, get_auth_secret())}")


def _read(socket: WebSocketTestSession, path: str) -> dict[str, Any]:
    """Send one reading over the socket and return the answer."""
    if path == "/ws/devices":
        socket.send_json({"action": "ingest_frame", "frame": _live_ble_rr_frame_payload()})
    else:
        socket.send_json({"action": "ingest", "data": {}})
    answer: dict[str, Any] = socket.receive_json()
    return answer


def _read_until(
    socket: WebSocketTestSession, path: str, enough: Callable[[dict[str, Any]], bool]
) -> dict[str, Any]:
    """Send readings, about ten a second, until one answer or the time is enough."""
    hang = time.monotonic() + HANG_S
    while time.monotonic() < hang:
        answer = _read(socket, path)
        if enough(answer):
            return answer
        assert answer["type"] in {"ingested", "frame_ingested"}
        time.sleep(0.1)
    raise AssertionError("the loop never came to the expected state")


@pytest.mark.parametrize("path", ["/ws/closedloop", "/ws/devices"])
def test_a_running_loop_ends_with_its_plan(member: TestClient, tmp_path: Path, path: str) -> None:
    """The loop stops whichever socket feeds it, and the refusal is told once."""
    join_plan(ACCOUNT)
    ended = tmp_path / "ended"
    ended.mkdir()
    assert member.post("/api/v1/closedloop/start").status_code == 200
    coordinator = get_coordinator(ACCOUNT)
    with _socket(member, path) as socket:
        accepted = _read(socket, path)["type"]
        with own_billing(ended):  # the store of an account whose membership is over
            refused = _read_until(socket, path, lambda answer: answer["type"] == "error")
            assert not get_coordinator(ACCOUNT).is_running
            assert _read(socket, path)["type"] == accepted
    # A guided session keeps this coordinator and may start it later, without the paid rules.
    assert get_coordinator(ACCOUNT) is coordinator
    assert not coordinator.status()["has_loop"]
    assert (refused["code"], refused["feature"]) == ("membership_required", "tab:biofeedback")


def test_a_plan_renewed_between_two_readings_keeps_the_loop(
    member: TestClient, tmp_path: Path
) -> None:
    """A refusal that has waited for the next reading is asked for again, and the loop goes on."""
    path = "/ws/closedloop"
    join_plan(ACCOUNT)
    ended = tmp_path / "ended"
    ended.mkdir()
    assert member.post("/api/v1/closedloop/start").status_code == 200
    with _socket(member, path) as socket:
        time.sleep(ASK_AGAIN_S + 0.5)
        with own_billing(ended):
            assert _read(socket, path)["type"] == "ingested"  # asks, and the plan is over
            time.sleep(ASK_AGAIN_S + 2.0)
        # The plan is renewed now. This reading finds the old refusal and asks again.
        assert _read(socket, path)["type"] == "ingested"
        enough = time.monotonic() + 3.0
        _read_until(socket, path, lambda _: time.monotonic() > enough)
    assert get_coordinator(ACCOUNT).is_running


def test_a_loop_with_rare_readings_ends_with_its_plan(member: TestClient, tmp_path: Path) -> None:
    """Every answer is old when the next reading comes, and the second refusal ends the loop."""
    path = "/ws/closedloop"
    join_plan(ACCOUNT)
    ended = tmp_path / "ended"
    ended.mkdir()
    assert member.post("/api/v1/closedloop/start").status_code == 200
    answers = []
    with _socket(member, path) as socket, own_billing(ended):
        for _ in range(3):
            time.sleep(ASK_AGAIN_S + 2.0)
            answers.append(_read(socket, path))
    assert [answer["type"] for answer in answers] == ["ingested", "ingested", "error"]
    assert answers[-1]["code"] == "membership_required"
    assert not get_coordinator(ACCOUNT).is_running


def test_a_loop_that_no_plan_opened_is_not_ended_by_it(member: TestClient) -> None:
    """A guided session runs the same coordinator on every plan."""
    get_coordinator(ACCOUNT).start()
    enough = time.monotonic() + ASK_AGAIN_S + 2.0
    with _socket(member, "/ws/closedloop") as socket:
        _read_until(socket, "/ws/closedloop", lambda _: time.monotonic() > enough)
    assert get_coordinator(ACCOUNT).is_running


def test_a_guided_session_keeps_no_rules_of_an_ended_plan(
    member: TestClient, tmp_path: Path
) -> None:
    """A guided session that took over a paid loop goes on without what the plan had opened."""
    join_plan(ACCOUNT)
    ended = tmp_path / "ended"
    ended.mkdir()
    assert member.post("/api/v1/closedloop/start").status_code == 200
    coordinator = get_coordinator(ACCOUNT)
    coordinator.start()
    assert coordinator.status()["has_loop"]
    with _socket(member, "/ws/closedloop") as socket, own_billing(ended):
        _read_until(socket, "/ws/closedloop", lambda _: not coordinator.status()["has_loop"])
        assert _read(socket, "/ws/closedloop")["type"] == "ingested"
    assert get_coordinator(ACCOUNT) is coordinator
    assert coordinator.is_running


@pytest.mark.parametrize("over_socket", [True, False])
def test_the_readings_of_a_guided_session_ask_for_the_plan(
    member: TestClient, tmp_path: Path, over_socket: bool
) -> None:
    """The rules end with the plan also when nothing but the session feeds the loop."""
    join_plan(ACCOUNT)
    ended = tmp_path / "ended"
    ended.mkdir()
    session = {"goal": "relax", "baseline_duration_s": 10.0}
    assert member.post("/api/v1/orchestrator/start", json=session).status_code == 200
    assert member.post("/api/v1/closedloop/start").status_code == 200
    coordinator = get_coordinator(ACCOUNT)
    paid_run = coordinator.command_generation

    with _socket(member, "/ws/orchestrator") as socket:

        def tick_until(reached: Callable[[], bool]) -> str:
            hang = time.monotonic() + HANG_S
            while time.monotonic() < hang:
                if over_socket:
                    socket.send_json({"action": "tick", "data": {}})
                    state = str(socket.receive_json()["state"])
                else:
                    state = str(member.post("/api/v1/orchestrator/tick", json={}).json()["state"])
                if reached():
                    return state
                time.sleep(0.1)
            raise AssertionError("the session never came to the expected state")

        tick_until(lambda: coordinator.command_generation != paid_run)
        assert coordinator.status()["has_loop"]
        with own_billing(ended):
            assert tick_until(lambda: not coordinator.status()["has_loop"]) == "adapting"
    assert coordinator.is_running
    assert member.post("/api/v1/orchestrator/abort").status_code == 200


def test_a_session_without_a_loop_asks_for_no_plan(member: TestClient, tmp_path: Path) -> None:
    """A loop whose store cannot be opened is missing, and the session still answers a tick."""
    name = "FLUCTARA_CLOSEDLOOP_STATE_DB_PATH"
    before = os.environ.get(name)
    registry.discard(ACCOUNT)
    os.environ[name] = str(tmp_path)  # a folder is no database
    try:
        assert member.post("/api/v1/orchestrator/start", json={"goal": "relax"}).status_code == 503
        assert member.post("/api/v1/orchestrator/tick", json={}).json() == {"state": "idle"}
        with _socket(member, "/ws/orchestrator") as socket:
            socket.send_json({"action": "tick", "data": {}})
            assert socket.receive_json() == {"type": "tick_result", "state": "idle"}
    finally:
        registry.discard(ACCOUNT)
        del os.environ[name]
        if before is not None:
            os.environ[name] = before


def test_a_store_that_cannot_be_read_does_not_end_a_loop(
    member: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The question fails once, the readings go on, and the plan is asked for again."""
    path = "/ws/closedloop"
    join_plan(ACCOUNT)
    ended = tmp_path / "ended"
    ended.mkdir()
    assert member.post("/api/v1/closedloop/start").status_code == 200
    with (
        closing(sqlite3.connect(tmp_path / "billing.db")) as store,
        _socket(member, path) as socket,
    ):
        store.execute("ALTER TABLE subscriptions RENAME TO set_aside")
        store.commit()
        _read_until(socket, path, lambda _: "could not be read" in caplog.text)
        store.execute("ALTER TABLE set_aside RENAME TO subscriptions")
        store.commit()
        assert [_read(socket, path)["type"] for _ in range(20)] == ["ingested"] * 20
        assert get_coordinator(ACCOUNT).is_running
        with own_billing(ended):
            refused = _read_until(socket, path, lambda answer: answer["type"] == "error")
    assert refused["code"] == "membership_required"


def test_no_reading_waits_for_a_silent_provider(member: TestClient, tmp_path: Path) -> None:
    """The loop goes on beside an open question, and also after one without an answer."""
    path, polar = "/ws/closedloop", PolarState(product="test-pro")
    store = tmp_path / "polar"
    store.mkdir()
    with (
        membership_provider({ACCOUNT: polar}) as address,
        own_billing(
            store,
            POLAR_ACCESS_TOKEN="local-provider-test",
            POLAR_API_BASE=address,
            POLAR_PRODUCT_PRO_MONTHLY="test-pro",
        ),
        _socket(member, path) as socket,
    ):
        socket.send_json({"action": "start"})
        assert socket.receive_json()["type"] == "started"
        assert polar.reads == 1
        billing.billing_engine().invalidate_subscription(ACCOUNT)
        polar.readable.clear()

        _read_until(socket, path, lambda _: polar.reads >= 2)
        assert [_read(socket, path)["type"] for _ in range(20)] == ["ingested"] * 20
        _read_until(socket, path, lambda _: polar.reads >= 3)

        polar.readable.set()
        assert get_coordinator(ACCOUNT).is_running
        socket.send_json({"action": "stop"})
        assert socket.receive_json()["type"] == "stopped"


def test_an_outage_is_not_waited_for_at_every_read(tmp_path: Path) -> None:
    """The kept answer is served for its usual time before the provider is asked again."""
    kept_for = 1.0
    polar = PolarState()
    with (
        membership_provider({ACCOUNT: polar}) as address,
        own_billing(
            tmp_path,
            POLAR_ACCESS_TOKEN="local-provider-test",
            POLAR_API_BASE=address,
            POLAR_PRODUCT_PREMIUM_MONTHLY="test-premium",
        ),
    ):
        engine = SubscriptionBilling(subscription_cache_ttl_s=kept_for)
        paid = engine.get_subscription(ACCOUNT)
        polar.unreadable = True
        time.sleep(kept_for * 1.1)
        started, before = time.monotonic(), polar.reads
        assert [engine.get_subscription(ACCOUNT) for _ in range(50)] == [paid] * 50
        questions = polar.reads - before
        assert 1 <= questions <= 1 + (time.monotonic() - started) / kept_for
