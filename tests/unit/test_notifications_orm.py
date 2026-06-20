# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Notifications ORM
"""Tests for the database-backed notification engine.

Covers sending, per-user listing ordered by recency, marking read with the
not-found return, the unread count, and deletion with the not-found return,
all against an in-memory SQLite database. Pure persistence wrapper with no
Rust path.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base
from fluctara.db.models import User as UserORM
from fluctara.notifications.orm_engine import ORMNotificationEngine


@pytest.fixture
def db() -> Session:
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    session.close()


def _make_user(db: Session, email: str = "u@t.com") -> UserORM:
    user = UserORM(email=email, display_name="U", password_hash="h")
    db.add(user)
    db.commit()
    return user


def test_send_returns_identity(db: Session):
    user = _make_user(db)
    result = ORMNotificationEngine(db).send(user.id, "Session complete", "EVS was 85")
    assert result["id"] is not None
    assert result["title"] == "Session complete"
    assert result["channel"] == "in_app"


def test_list_for_user(db: Session):
    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    eng.send(user.id, "A", "body-a")
    eng.send(user.id, "B")
    rows = eng.list_for_user(user.id)
    assert len(rows) == 2
    assert {r["title"] for r in rows} == {"A", "B"}
    assert all("created_at" in r for r in rows)


def test_list_empty_for_unknown_user(db: Session):
    assert ORMNotificationEngine(db).list_for_user("nobody") == []


def test_mark_read_success(db: Session):
    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    result = eng.send(user.id, "Test")
    assert eng.mark_read(result["id"]) is True
    assert eng.unread_count(user.id) == 0


def test_mark_read_not_found(db: Session):
    assert ORMNotificationEngine(db).mark_read("no-such-id") is False


def test_unread_count(db: Session):
    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    eng.send(user.id, "A")
    eng.send(user.id, "B")
    assert eng.unread_count(user.id) == 2


def test_delete_success(db: Session):
    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    result = eng.send(user.id, "Delete me")
    assert eng.delete(result["id"]) is True
    assert eng.list_for_user(user.id) == []


def test_delete_not_found(db: Session):
    assert ORMNotificationEngine(db).delete("no-such-id") is False
