# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Turns of the workers that change one order
"""Hold the turn of an order against other workers, and give it back after a crash."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from functools import partial
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, select, text, update
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from fluctara.commerce.order_turns import only_runner, order_transaction, order_turn
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from tests.commerce_worker_support import ASKS, HANG_S, STOPPED, shop_engine, worker

_IN_TURN = "SELECT 'in turn'"


@pytest.fixture
def in_memory() -> Engine:
    """Open a database in memory, whose sessions all share one connection."""
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    return engine


def _note(content: str) -> GenericStore:
    return GenericStore(engine="turns", entity_type="note", entity_id="only", data_json=content)


def work_in_turn(db: Session, identity: str) -> str:
    """Take the turn of an order, commit once within it and go on."""
    with order_turn(db, identity):
        db.commit()
        db.execute(text(_IN_TURN))
    return "worked"


def count_order(db: Session) -> str:
    """Read a counter and write it back one higher, in one transaction."""
    with order_transaction(db, "order-a"):
        counter = db.scalars(select(GenericStore)).one()
        counter.data_json = str(int(counter.data_json) + 1)
        db.commit()
        return counter.data_json


def test_a_turn_holds_in_every_process_and_ends_with_a_crash(studio_database_url: str) -> None:
    """The second process gets no further until the first one is gone; other orders go on."""
    work = partial(work_in_turn, identity="order-a")
    other = partial(work_in_turn, identity="order-b")
    with worker(studio_database_url, work, stop_before=_IN_TURN) as holder:
        holder.reaches(STOPPED)
        with worker(studio_database_url, work, stop_before=_IN_TURN) as waiter:
            assert waiter.says() == ASKS
            with worker(studio_database_url, other) as stranger:
                assert stranger.outcome() == "worked"
            assert waiter.is_silent()

            holder.kill()

            assert waiter.says() == STOPPED
            waiter.go_on()
            assert waiter.outcome() == "worked"


def test_a_transaction_holds_in_every_process(studio_database_url: str) -> None:
    """Two processes change one record at the same time, and neither change is lost."""
    engine = shop_engine(studio_database_url)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(_note("0"))
        db.commit()
    with worker(studio_database_url, count_order, stop_before="UPDATE generic_store") as first:
        first.reaches(STOPPED)
        with worker(studio_database_url, count_order) as second:
            second.asks_or_ends()
            first.go_on()
            assert (first.outcome(), second.outcome()) == ("1", "2")
    engine.dispose()


def hold_a_job(db: Session, job: str) -> str:
    """Do a job that one process does for all."""
    with only_runner(db, job) as chosen:
        db.execute(text(_IN_TURN))
    return str(chosen)


def test_one_process_does_a_job_until_it_ends(studio_database_url: str) -> None:
    """The others go on without waiting, and one of them takes over after a crash."""
    engine = shop_engine(studio_database_url)
    job = partial(hold_a_job, job="count")
    with (
        Session(engine) as db,
        worker(studio_database_url, job, stop_before=_IN_TURN) as other,
    ):
        other.reaches(STOPPED)
        assert hold_a_job(db, "count") == "False"
        assert hold_a_job(db, "sweep") == "True"
        db.rollback()
        other.kill()
        hang = time.monotonic() + HANG_S
        while hold_a_job(db, "count") == "False":
            assert time.monotonic() < hang, "the lock outlived its process"
        db.rollback()
    engine.dispose()


def test_nobody_does_a_job_on_a_database_in_memory(in_memory: Engine) -> None:
    """Its only connection belongs to the requests."""
    with Session(in_memory) as db:
        assert hold_a_job(db, "count") == "False"


def test_a_turn_holds_between_the_requests_of_one_process(in_memory: Engine) -> None:
    """A database in memory has no file to lock, so its requests take turns in the process."""
    steps: list[str] = []
    asks = threading.Event()

    def second_request() -> None:
        with Session(in_memory) as db:
            asks.set()
            with order_turn(db, "order-a"):
                steps.append("second")

    second = threading.Thread(target=second_request)
    with Session(in_memory) as db, order_turn(db, "order-a"):
        second.start()
        assert asks.wait(HANG_S)
        second.join(0.5)
        steps.append("first")
    second.join(HANG_S)
    assert steps == ["first", "second"]


def test_a_turn_locks_a_private_file_beside_the_database(tmp_path: Path) -> None:
    """The name of the order does not appear in the file name."""
    engine = create_engine(sqlite_url_for_path(tmp_path / "shop.db"))
    with Session(engine) as db, order_turn(db, "order-a"):
        locks = list(tmp_path.glob("shop.db.order-*.lock"))
    engine.dispose()
    assert [path.name for path in locks] == ["shop.db.order-40.lock"]
    assert locks[0].stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("take", [order_turn, order_transaction])
def test_what_was_read_before_the_wait_is_read_again(
    studio_database_url: str, take: Callable[[Session, str], AbstractContextManager[None]]
) -> None:
    """Another worker can have changed a row that the session still holds."""
    engine = create_engine(studio_database_url)
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db, Session(engine) as other:
        held = _note("before")
        db.add(held)
        db.commit()
        other.execute(update(GenericStore).values(data_json="after"))
        other.commit()

        with take(db, "order-a"):
            assert held.data_json == "after"
    engine.dispose()


def test_a_transaction_keeps_only_what_was_committed(in_memory: Engine) -> None:
    """A refusal in the middle of a change leaves nothing of it behind."""
    with Session(in_memory) as db:
        with pytest.raises(LookupError), order_transaction(db, "order-a"):
            db.add(_note("half"))
            db.flush()
            raise LookupError("refused")
        assert db.scalars(select(GenericStore)).all() == []

        with order_transaction(db, "order-a"):
            db.add(_note("whole"))
            db.commit()
        assert [row.data_json for row in db.scalars(select(GenericStore))] == ["whole"]


def test_a_transaction_joins_one_that_the_shared_connection_has_begun(in_memory: Engine) -> None:
    """Sessions on a database in memory share a connection, which knows only one transaction."""
    with Session(in_memory) as elsewhere, Session(in_memory) as db:
        elsewhere.add(_note("from elsewhere"))
        elsewhere.flush()
        with order_transaction(db, "order-a"):
            assert db.scalars(select(GenericStore)).one().data_json == "from elsewhere"
