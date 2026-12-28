# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recovery of the payment provider's messages without an operator
"""The running server finishes what could not be applied when the provider sent it."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from fluctara.commerce.fulfilment import (
    MAX_AUTOMATIC_TRIES,
    MAX_RETRIES,
    CommerceFulfilment,
    messages_are_due,
)
from fluctara.commerce.order_turns import only_runner
from fluctara.commerce.recovery_worker import (
    commerce_recovery_worker,
    recover_due_messages,
    recover_this_shop,
)
from fluctara.contracts.checkout import RecoveryResult
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base
from fluctara.server import create_app
from tests.commerce_shop_support import (
    MERCHANT,
    PAID_AT,
    PlacedOrder,
    accept,
    configured_shop,
    deliver,
    entry,
    fulfilment,
    open_shop,
    order_view,
    place_order,
    provider_order,
    provider_orders,
    refuse,
)
from tests.commerce_worker_support import STOPPED, worker

HANG_S = 120.0
_ON_THE_JOB = "SELECT 'on the job'"


@pytest.fixture
def database(tmp_path: Path) -> str:
    """Address the main database of a test."""
    return sqlite_url_for_path(tmp_path / "shop.db")


@pytest.fixture
def engine(database: str) -> Iterator[Engine]:
    """Open the shop in a database file."""
    opened = create_engine(database)
    with opened.connect() as connection:
        connection.exec_driver_sql("PRAGMA journal_mode=WAL")
    Base.metadata.create_all(opened)
    with Session(opened) as db:
        open_shop(db)
    yield opened
    opened.dispose()


@pytest.fixture
def sessions(engine: Engine) -> sessionmaker[Session]:
    """Return sessions with the settings of the server."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _payment_that_failed(engine: Engine, db: Session, name: str = "first") -> PlacedOrder:
    """Deliver a payment while the database refuses to open the access, and make it due."""
    placed = place_order(db, name)
    refuse(engine, "INSERT ON commerce_entitlements")
    assert deliver(db, placed, "paid").state == "retry"
    accept(engine)
    entry(db, placed, "paid").next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    return placed


def _wait_until(reached: Callable[[], bool]) -> None:
    """Look several times a second until the server has done its work."""
    hang = time.monotonic() + HANG_S
    while not reached():
        assert time.monotonic() < hang, "the server never came to the expected state"
        time.sleep(0.05)


def _state(db: Session, placed: PlacedOrder, kind: str = "paid") -> str:
    """Read the present state of a message and leave no transaction open."""
    state = str(entry(db, placed, kind).state)
    db.rollback()
    return state


def test_the_server_finishes_a_payment_without_an_operator(
    engine: Engine, sessions: sessionmaker[Session], database: str
) -> None:
    """The buyer gets the access soon after the start, and nothing is left running."""
    with sessions() as db:
        placed = _payment_that_failed(engine, db)
        with configured_shop(database), TestClient(create_app()) as client:
            _wait_until(lambda: _state(db, placed) == "processed")
            _wait_until(lambda: client.get("/ready").json()["workers"] == "ok")
        assert order_view(db, placed).entitlements[0].state == "active"
    assert not any(thread.name.startswith("fluctara-drain") for thread in threading.enumerate())


def _one_round_of_the_server() -> bool:
    """Let the worker do a round with the present settings; return whether it reports ready."""
    done = threading.Event()

    def work(stopping: Callable[[], bool]) -> None:
        recover_this_shop(stopping)
        done.set()

    async def run() -> bool:
        async with commerce_recovery_worker(HANG_S, work) as ready:
            assert await asyncio.to_thread(done.wait, HANG_S)
            return ready()

    return asyncio.run(run())


@pytest.mark.parametrize("missing", ["OWNER_ID", "POLAR_ACCESS_TOKEN"])
def test_a_shop_that_cannot_sell_keeps_its_messages_and_the_server(
    engine: Engine, sessions: sessionmaker[Session], database: str, missing: str
) -> None:
    """A missing setting of the shop does not take the whole server out of service."""
    with sessions() as db:
        placed = _payment_that_failed(engine, db)
        with configured_shop(database, **{f"FLUCTARA_COMMERCE_{missing}": ""}):
            assert _one_round_of_the_server()
        assert _state(db, placed) == "retry"
        with configured_shop(database):
            assert _one_round_of_the_server()
        assert _state(db, placed) == "processed"


def test_a_database_out_of_reach_is_reported_until_it_is_back(tmp_path: Path) -> None:
    """The server is not ready while its rounds fail, and also not when it has stopped."""
    folder = tmp_path / "comes later"
    opened = create_engine(sqlite_url_for_path(folder / "shop.db"))
    work = partial(recover_due_messages, sessionmaker(bind=opened), MERCHANT, fulfilment)

    async def exercise() -> None:
        async with asyncio.timeout(HANG_S), commerce_recovery_worker(0.01, work) as ready:
            while ready():
                await asyncio.sleep(0.01)
            folder.mkdir()
            Base.metadata.create_all(opened)
            while not ready():
                await asyncio.sleep(0.01)
        assert not ready()

    asyncio.run(exercise())
    opened.dispose()


def test_a_stop_is_told_to_the_round_under_way() -> None:
    """The server does not wait for the messages that the round has not taken yet."""
    begun, told = threading.Event(), threading.Event()

    def work(stopping: Callable[[], bool]) -> None:
        begun.set()
        _wait_until(stopping)
        told.set()

    async def exercise() -> None:
        async with commerce_recovery_worker(HANG_S, work):
            assert await asyncio.to_thread(begun.wait, HANG_S)

    asyncio.run(exercise())
    assert told.is_set()


def test_a_worker_that_was_cancelled_is_reported() -> None:
    """The server is not ready without its recovery, and still stops in good order."""

    async def exercise() -> None:
        async with commerce_recovery_worker(HANG_S, lambda _stopping: None) as ready:
            assert ready()
            (task,) = (t for t in asyncio.all_tasks() if t.get_name() == "commerce-recovery")
            task.cancel()
            await asyncio.wait((task,))
            assert not ready()

    asyncio.run(exercise())


def test_a_stopped_recovery_leaves_the_rest_for_the_next_one(
    engine: Engine, sessions: sessionmaker[Session]
) -> None:
    """A recovery that is told to stop finishes the message in hand and leaves the others due."""
    with sessions() as db:
        placed = [_payment_that_failed(engine, db, name) for name in ("first", "second")]
        stops = iter([False, True])
        result = fulfilment(db).recover_due(MERCHANT, 10, lambda: next(stops))
        assert result == RecoveryResult(examined=1, processed=1, retried=0, dead_lettered=0)
        assert [_state(db, order) for order in placed] == ["processed", "retry"]


def test_a_message_that_waits_does_not_hold_up_a_due_one(
    engine: Engine, sessions: sessionmaker[Session]
) -> None:
    """The round takes one message only, and the oldest one is not due yet."""
    with sessions() as db:
        waiting = _payment_that_failed(engine, db, "first")
        entry(db, waiting, "paid").next_retry_at = datetime.now(UTC) + timedelta(hours=1)
        db.commit()
        due = _payment_that_failed(engine, db, "second")
        assert fulfilment(db).recover_due(MERCHANT, 1, lambda: False).processed == 1
        assert (_state(db, waiting), _state(db, due)) == ("retry", "processed")
        assert not messages_are_due(db, MERCHANT)


def test_the_shop_is_not_assembled_without_a_due_message(sessions: sessionmaker[Session]) -> None:
    """An incomplete shop without messages writes no warning into the log at every round."""

    def assemble(_db: Session) -> CommerceFulfilment:
        raise AssertionError("nothing was due")

    recover_due_messages(sessions, MERCHANT, assemble, lambda: False)


def hold_the_job(db: Session) -> str:
    """Do the recovery in another server process until the test ends it."""
    with only_runner(db, "commerce-recovery") as chosen:
        db.execute(text(_ON_THE_JOB))
    return str(chosen)


def test_one_server_process_at_a_time_recovers(
    engine: Engine, sessions: sessionmaker[Session], database: str
) -> None:
    """The round of a process that was killed is taken over by the next one."""
    with sessions() as db, worker(database, hold_the_job, stop_before=_ON_THE_JOB) as other:
        placed = _payment_that_failed(engine, db)
        other.reaches(STOPPED)
        recover_due_messages(sessions, MERCHANT, fulfilment, lambda: False)
        assert _state(db, placed) == "retry"
        other.kill()
        recover_due_messages(sessions, MERCHANT, fulfilment, lambda: False)
        assert _state(db, placed) == "processed"


def _give_up(db: Session, placed: PlacedOrder, kind: str) -> None:
    """Use up the quick attempts of a message."""
    row = entry(db, placed, kind)
    row.state, row.retry_count, row.next_retry_at = "dead_letter", MAX_RETRIES, None
    db.commit()


def test_an_outage_of_the_provider_does_not_hold_up_a_signed_payment(
    engine: Engine, sessions: sessionmaker[Session]
) -> None:
    """The present state of the order cannot be asked for, and the stored message is applied."""
    with sessions() as db, provider_orders(lambda: None) as address:
        placed = _payment_that_failed(engine, db)
        _give_up(db, placed, "paid")
        assert fulfilment(db, address).recover_due(MERCHANT, 10, lambda: False).processed == 1
        assert order_view(db, placed).entitlements[0].state == "active"


def test_a_payment_given_up_is_finished_from_the_present_state_of_the_order(
    engine: Engine, sessions: sessionmaker[Session]
) -> None:
    """The answer of the provider is newer than the stored message, so it is the one applied."""
    with sessions() as db, provider_orders(lambda: provider_order(placed)) as address:
        placed = _payment_that_failed(engine, db)
        _give_up(db, placed, "paid")
        assert fulfilment(db, address).recover_due(MERCHANT, 10, lambda: False).processed == 1
        view = order_view(db, placed)
        assert view.entitlements[0].state == "active"
        assert view.events[-1].occurred_at == PAID_AT + timedelta(minutes=1)


def test_a_partial_refund_is_finished_from_the_present_state_of_the_order(
    engine: Engine, sessions: sessionmaker[Session]
) -> None:
    """The provider goes on showing the order as paid, and the access stays."""
    with sessions() as db:
        placed = place_order(db)
        deliver(db, placed, "paid")
        refuse(engine, "INSERT ON commerce_events")
        assert deliver(db, placed, "refunded", refunded=1000).state == "retry"
        accept(engine)
        _give_up(db, placed, "refunded")

        with provider_orders(lambda: provider_order(placed, refunded=1000)) as address:
            result = fulfilment(db, address).recover_due(MERCHANT, 10, lambda: False)

        assert result == RecoveryResult(examined=1, processed=1, retried=0, dead_lettered=0)
        view = order_view(db, placed)
        assert view.entitlements[0].state == "active"
        assert view.events[-1].reason_code == "provider.order_partially_refunded"


def _clock(moment: datetime) -> Callable[[], datetime]:
    """Return a clock that stands still."""
    return lambda: moment


def test_a_refund_whose_payment_never_comes_is_tried_ever_less_often(
    sessions: sessionmaker[Session],
) -> None:
    """The pauses grow to one day. After the last attempt only an operator tries again."""
    with sessions() as db:
        placed = place_order(db)
        assert deliver(db, placed, "refunded").state == "retry"
        pauses: list[timedelta] = []
        while (planned := entry(db, placed, "refunded").next_retry_at) is not None:
            due = planned.replace(tzinfo=UTC)
            early = fulfilment(db, now=_clock(due - timedelta(milliseconds=1)))
            assert early.recover_due(MERCHANT, 10, lambda: False).examined == 0
            at_the_time = fulfilment(db, now=_clock(due))
            assert at_the_time.recover_due(MERCHANT, 10, lambda: False).examined == 1
            after = entry(db, placed, "refunded").next_retry_at
            pauses += [] if after is None else [after - planned]

        assert pauses == sorted(pauses)
        assert (pauses[0], pauses[-1]) == (timedelta(seconds=4), timedelta(days=1))
        years_later = fulfilment(db, now=_clock(due + timedelta(days=1000)))
        assert years_later.recover_due(MERCHANT, 10, lambda: False).examined == 0
        assert years_later.recover(MERCHANT, 10).dead_lettered == 1
        assert years_later.journal(MERCHANT, 10)[0].retry_count == MAX_AUTOMATIC_TRIES
