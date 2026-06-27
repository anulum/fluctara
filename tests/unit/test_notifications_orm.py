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

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base
from fluctara.db.models import User as UserORM
from fluctara.notifications.orm_engine import ORMNotificationEngine


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn: Any, _: object) -> None:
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


def test_send_returns_identity(db: Session) -> None:
    user = _make_user(db)
    result = ORMNotificationEngine(db).send(user.id, "Session complete", "EVS was 85")
    assert result["id"] is not None
    assert result["title"] == "Session complete"
    assert result["channel"] == "in_app"


def test_list_for_user(db: Session) -> None:
    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    eng.send(user.id, "A", "body-a")
    eng.send(user.id, "B")
    rows = eng.list_for_user(user.id)
    assert len(rows) == 2
    assert {r["title"] for r in rows} == {"A", "B"}
    assert all("created_at" in r for r in rows)


def test_list_for_user_filters_status(db: Session) -> None:
    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    delivered = eng.send(user.id, "A")
    read = eng.send(user.id, "B")
    assert eng.mark_read(read["id"]) is True

    delivered_rows = eng.list_for_user(user.id, status="delivered")
    read_rows = eng.list_for_user(user.id, status="read")

    assert [row["id"] for row in delivered_rows] == [delivered["id"]]
    assert [row["id"] for row in read_rows] == [read["id"]]


def test_list_empty_for_unknown_user(db: Session) -> None:
    assert ORMNotificationEngine(db).list_for_user("nobody") == []


def test_mark_read_success(db: Session) -> None:
    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    result = eng.send(user.id, "Test")
    assert eng.mark_read(result["id"]) is True
    assert eng.unread_count(user.id) == 0


def test_mark_read_not_found(db: Session) -> None:
    assert ORMNotificationEngine(db).mark_read("no-such-id") is False


def test_mark_read_rejects_other_user(db: Session) -> None:
    owner = _make_user(db, "owner@example.com")
    other = _make_user(db, "other@example.com")
    eng = ORMNotificationEngine(db)
    result = eng.send(owner.id, "Private")

    assert eng.mark_read(result["id"], user_id=other.id) is False
    assert eng.unread_count(owner.id) == 1


def test_unread_count(db: Session) -> None:
    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    eng.send(user.id, "A")
    eng.send(user.id, "B")
    assert eng.unread_count(user.id) == 2


def test_dismiss_success_and_not_found(db: Session) -> None:
    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    result = eng.send(user.id, "Dismiss me")

    assert eng.dismiss(result["id"], user_id=user.id) is True
    assert eng.dismiss("missing", user_id=user.id) is False
    [dismissed] = eng.list_for_user(user.id, status="dismissed")
    assert dismissed["dismissed_at"] is not None


def test_mark_all_read_and_stats(db: Session) -> None:
    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    first = eng.send(user.id, "A")
    eng.send(user.id, "B")
    assert eng.dismiss(first["id"], user_id=user.id) is True

    assert eng.mark_all_read(user.id) == 1
    assert eng.mark_all_read("missing-user") == 0
    assert eng.user_stats(user.id) == {
        "total": 2,
        "unread": 0,
        "read": 1,
        "dismissed": 1,
    }


def test_delete_success(db: Session) -> None:
    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    result = eng.send(user.id, "Delete me")
    assert eng.delete(result["id"]) is True
    assert eng.list_for_user(user.id) == []


def test_delete_not_found(db: Session) -> None:
    assert ORMNotificationEngine(db).delete("no-such-id") is False


def test_engine_initializes_when_notification_table_is_absent() -> None:
    """Schema compatibility is a no-op before the notification table exists."""
    engine = create_engine("sqlite:///:memory:")
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        assert ORMNotificationEngine(session) is not None
    finally:
        session.close()


def test_legacy_json_fallbacks_are_bounded(db: Session) -> None:
    """Corrupt legacy JSON fields fall back without leaking exceptions."""
    user = _make_user(db)
    notifier = ORMNotificationEngine(db)
    created = notifier.send(user.id, "Legacy payload", None)

    db.execute(
        text(
            """
            UPDATE notifications
            SET channels_json = 'not-json',
                metadata_json = '',
                status = ''
            WHERE id = :notification_id
            """
        ),
        {"notification_id": created["id"]},
    )
    db.commit()

    [row] = notifier.list_for_user(user.id)
    assert row["channels"] == ["in_app"]
    assert row["metadata"] == {}
    assert row["status"] == "delivered"


def test_engine_adds_missing_notification_columns_without_dropping_rows() -> None:
    """Legacy notification tables receive additive columns and keep existing rows."""
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE users (
                    id VARCHAR(16) PRIMARY KEY,
                    email VARCHAR(255) NOT NULL UNIQUE,
                    display_name VARCHAR(128) NOT NULL,
                    password_hash VARCHAR(256) NOT NULL,
                    created_at DATETIME,
                    is_active BOOLEAN
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE notifications (
                    id VARCHAR(16) PRIMARY KEY,
                    user_id VARCHAR(16) NOT NULL,
                    channel VARCHAR(32),
                    title VARCHAR(256) NOT NULL,
                    body TEXT,
                    is_read BOOLEAN,
                    created_at DATETIME,
                    read_at DATETIME
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO users (id, email, display_name, password_hash, created_at, is_active)
                VALUES ('legacy_user', 'legacy@example.com', 'Legacy', '', CURRENT_TIMESTAMP, 1)
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO notifications (
                    id, user_id, channel, title, body, is_read, created_at, read_at
                )
                VALUES (
                    'legacy_note', 'legacy_user', 'in_app', 'Old note', 'Old body',
                    0, CURRENT_TIMESTAMP, NULL
                )
                """
            )
        )

    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        notifier = ORMNotificationEngine(session)
        legacy_rows = notifier.list_for_user("legacy_user")
        assert legacy_rows[0]["notification_id"] == "legacy_note"
        assert legacy_rows[0]["channels"] == ["in_app"]
        created = notifier.send(
            "legacy_user",
            "New note",
            "New body",
            template_id="system_alert",
            channels=["in_app"],
            category="ops",
            metadata={"source": "migration-test"},
        )
        assert created["metadata"] == {"source": "migration-test"}
        assert len(notifier.list_for_user("legacy_user")) == 2
    finally:
        session.close()
