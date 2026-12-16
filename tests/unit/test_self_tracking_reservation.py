# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal study write reservation
"""The study write reservation orders health-record writes against a withdrawal's erasure."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from fluctara.experiments.persistence import StudyPersistence


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    """Return a file-backed SQLite engine whose second writer gives up at once."""
    database = create_engine(f"sqlite:///{tmp_path / 'studies.db'}", connect_args={"timeout": 0})
    with database.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE marks (value INTEGER)")
    try:
        yield database
    finally:
        database.dispose()


def _in_write_transaction(db: Session) -> bool:
    """Say whether the session's SQLite connection holds an open transaction."""
    dbapi_conn = db.connection().connection.dbapi_connection
    return bool(getattr(dbapi_conn, "in_transaction", False))


def test_the_reservation_blocks_another_writer_until_commit(engine: Engine) -> None:
    """A second session cannot start writing while the first holds the reservation."""
    with Session(engine) as first, Session(engine) as second:
        StudyPersistence(first).reserve_subject("account-1")
        with pytest.raises(OperationalError, match="locked"):
            second.connection().exec_driver_sql("BEGIN IMMEDIATE")
        first.commit()
        second.rollback()
        second.connection().exec_driver_sql("BEGIN IMMEDIATE")
        second.rollback()


def test_an_idle_read_is_closed_before_the_reservation_starts(engine: Engine) -> None:
    """A read left open by an earlier query does not stop the reservation from beginning."""
    with Session(engine) as db:
        assert db.execute(text("SELECT count(*) FROM marks")).scalar_one() == 0
        assert db.in_transaction()
        assert not _in_write_transaction(db)
        StudyPersistence(db).reserve_subject("account-1")
        assert _in_write_transaction(db)
        db.rollback()


def test_an_open_write_transaction_is_kept_rather_than_rolled_back(engine: Engine) -> None:
    """Writes another forgetter left uncommitted in the session survive the reservation."""
    with Session(engine) as db:
        db.execute(text("INSERT INTO marks (value) VALUES (1)"))
        StudyPersistence(db).reserve_subject("account-1")
        db.commit()
    with Session(engine) as db:
        assert db.execute(text("SELECT count(*) FROM marks")).scalar_one() == 1


class _Base(DeclarativeBase):
    """Declarative base of the test's own table."""


class _Mark(_Base):
    """One row of the test's ``marks`` table."""

    __tablename__ = "marks"
    value: Mapped[int] = mapped_column(primary_key=True)


def test_pending_objects_and_an_open_write_transaction_are_both_kept(engine: Engine) -> None:
    """With writes already flushed and more pending, the reservation changes nothing."""
    with Session(engine) as db:
        db.execute(text("INSERT INTO marks (value) VALUES (1)"))
        db.add(_Mark(value=2))
        StudyPersistence(db).reserve_subject("account-1")
        db.commit()
    with Session(engine) as db:
        assert db.execute(text("SELECT count(*) FROM marks")).scalar_one() == 2


class _PostgresBind:
    """A bind that reports the PostgreSQL dialect."""

    class dialect:  # noqa: N801 - mirrors the SQLAlchemy attribute name
        """The dialect the reservation reads."""

        name = "postgresql"


class _RecordingSession:
    """Records what the reservation executes instead of reaching a database."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get_bind(self) -> _PostgresBind:
        """Return the PostgreSQL bind."""
        return _PostgresBind()

    def execute(self, statement: object, parameters: dict[str, Any]) -> None:
        """Record the statement text and its parameters."""
        self.calls.append((str(statement), parameters))


def test_postgresql_takes_a_transaction_advisory_lock_per_account() -> None:
    """PostgreSQL orders one account's study writes with its own advisory namespace."""
    session = _RecordingSession()
    StudyPersistence(cast(Session, session)).reserve_subject("account-1")
    assert session.calls == [
        (
            "SELECT pg_advisory_xact_lock(:namespace, hashtext(:subject))",
            {"namespace": 5523540, "subject": "account-1"},
        )
    ]
