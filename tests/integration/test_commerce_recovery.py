# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recovery of stored provider messages
"""Finish stored messages of the provider while other deliveries and locks interfere."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from fluctara.commerce.fulfilment import MAX_RETRIES
from fluctara.contracts.checkout import RecoveryResult
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base
from tests.commerce_shop_support import (
    MERCHANT,
    PRICE,
    PlacedOrder,
    deliver,
    entry,
    fulfilment,
    open_shop,
    order_view,
    place_order,
    provider_order,
    provider_orders,
)


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    """Open a shop in a database file. A write waits a tenth of a second for a lock."""
    opened = create_engine(sqlite_url_for_path(tmp_path / "shop.db"), connect_args={"timeout": 0.1})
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


def _wait_in_vain(db: Session, placed: PlacedOrder) -> None:
    """Deliver a refund whose payment is missing, and use up its attempts."""
    assert deliver(db, placed, "refunded").state == "retry"
    row = entry(db, placed, "refunded")
    row.state, row.retry_count, row.next_retry_at = "dead_letter", MAX_RETRIES, None
    db.commit()


def test_a_refund_finished_during_the_question_to_the_provider_stays_finished(
    sessions: sessionmaker[Session],
) -> None:
    """The payment arrives while the recovery asks about its refund, and finishes both."""
    with sessions() as recovery, sessions() as webhook:
        placed = place_order(webhook)
        _wait_in_vain(webhook, placed)

        def answer() -> Mapping[str, object]:
            assert deliver(webhook, placed, "paid").state == "processed"
            assert entry(webhook, placed, "refunded").state == "processed"
            return provider_order(placed, refunded=PRICE)

        with provider_orders(answer) as address:
            result = fulfilment(recovery, address).recover(MERCHANT, 10)

        refund = entry(webhook, placed, "refunded")
        assert (refund.state, refund.last_error) == ("processed", "")
        assert result == RecoveryResult(examined=1, processed=1, retried=0, dead_lettered=0)
        view = order_view(webhook, placed)
        assert view.order.state == "refunded"
        assert [event.reason_code for event in view.events].count("provider.order_refunded") == 1


def test_two_recoveries_at_once_book_one_attempt(sessions: sessionmaker[Session]) -> None:
    """The second recovery ends while the first one still waits for the provider."""
    with sessions() as first, sessions() as second:
        placed = place_order(first)
        _wait_in_vain(first, placed)
        asked = 0

        def answer() -> Mapping[str, object] | None:
            nonlocal asked
            asked += 1
            if asked == 1:
                assert fulfilment(second, address).recover(MERCHANT, 10).dead_lettered == 1
            return None

        with provider_orders(answer) as address:
            result = fulfilment(first, address).recover(MERCHANT, 10)

        assert (asked, result.dead_lettered) == (2, 1)
        refund = entry(first, placed, "refunded")
        assert (refund.state, refund.retry_count) == ("dead_letter", MAX_RETRIES + 1)
        assert refund.last_error == "Polar sandbox order could not be reconciled"


def _refuse(engine: Engine, operation: str) -> None:
    """Let the database refuse one kind of write, as a damaged or full one does."""
    with engine.begin() as connection:
        connection.exec_driver_sql(
            f"CREATE TRIGGER refusal BEFORE {operation} BEGIN SELECT RAISE(ABORT, 'refused'); END"
        )


def _accept(engine: Engine) -> None:
    """Let the database take every write again."""
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TRIGGER refusal")


def _payment_after_its_refund(engine: Engine, db: Session) -> PlacedOrder:
    """Leave a payment for the recovery whose refund already waits for it."""
    placed = place_order(db)
    assert deliver(db, placed, "refunded").state == "retry"
    _refuse(engine, "INSERT ON commerce_entitlements")
    assert deliver(db, placed, "paid").state == "retry"
    _accept(engine)
    entry(db, placed, "paid").next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    return placed


def _finish_later(db: Session, placed: PlacedOrder) -> None:
    """Let the next recovery take the refund, and check that it ends the access."""
    entry(db, placed, "refunded").next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    assert fulfilment(db).recover(MERCHANT, 10).processed == 1
    assert entry(db, placed, "refunded").state == "processed"
    assert order_view(db, placed).entitlements[0].state == "refunded"


def test_a_refund_that_cannot_be_written_down_is_not_booked_on_its_payment(
    engine: Engine, sessions: sessionmaker[Session]
) -> None:
    with sessions() as db:
        placed = _payment_after_its_refund(engine, db)
        _refuse(engine, "UPDATE ON commerce_provider_events WHEN OLD.event_type = 'order.refunded'")

        result = fulfilment(db).recover(MERCHANT, 10)

        assert result == RecoveryResult(examined=2, processed=1, retried=0, dead_lettered=0)
        payment = entry(db, placed, "paid")
        assert (payment.state, payment.retry_count, payment.last_error) == ("processed", 1, "")
        assert entry(db, placed, "refunded").state == "retry"
        _accept(engine)
        _finish_later(db, placed)


def test_a_database_locked_during_the_waiting_refund_leaves_it_to_the_next_recovery(
    engine: Engine, sessions: sessionmaker[Session], tmp_path: Path
) -> None:
    """Another program takes the write lock as soon as the payment is finished."""
    finished = "SELECT state FROM commerce_provider_events WHERE event_type = 'order.paid'"
    with (
        sessions() as db,
        closing(
            sqlite3.connect(tmp_path / "shop.db", isolation_level=None, check_same_thread=False)
        ) as other,
    ):
        placed = _payment_after_its_refund(engine, db)

        def lock_after_the_payment(*_statement: object) -> None:
            if not other.in_transaction and other.execute(finished).fetchone() == ("processed",):
                other.execute("BEGIN IMMEDIATE")

        event.listen(engine, "before_cursor_execute", lock_after_the_payment)
        result = fulfilment(db).recover(MERCHANT, 10)
        event.remove(engine, "before_cursor_execute", lock_after_the_payment)

        assert other.in_transaction
        assert result == RecoveryResult(examined=2, processed=1, retried=0, dead_lettered=0)
        assert entry(db, placed, "paid").state == "processed"
        refund = entry(db, placed, "refunded")
        assert (refund.state, refund.retry_count) == ("retry", 1)
        other.execute("ROLLBACK")
        _finish_later(db, placed)
