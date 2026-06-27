# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test notification preference store
"""Focused tests for durable legacy notification preferences."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base
from fluctara.db.models import User as UserORM
from fluctara.notifications.orm_preferences import (
    ORMNotificationPreferenceStore,
    apply_preferences,
)


@pytest.fixture
def db() -> Iterator[Session]:
    """Return an isolated SQLite session with real ORM tables."""
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn: Any, _: object) -> None:
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()


def _make_user(db: Session, user_id: str = "pref_user") -> UserORM:
    user = UserORM(
        id=user_id,
        email=f"{user_id}@example.com",
        display_name=user_id,
        password_hash="",
    )
    db.add(user)
    db.commit()
    return user


def test_get_preferences_returns_legacy_defaults(db: Session) -> None:
    """Users without rows receive the legacy non-email defaults."""
    store = ORMNotificationPreferenceStore(db)
    prefs = store.get_preferences("new_user")

    assert store.get_configured_preferences("new_user") is None
    assert prefs.user_id == "new_user"
    assert prefs.enabled_channels == ["in_app"]
    assert prefs.digest_frequency == "realtime"
    assert prefs.quiet_hours_start is None
    assert prefs.quiet_hours_end is None
    assert prefs.muted_categories == []


def test_update_preferences_merges_partial_updates(db: Session) -> None:
    """Partial updates preserve existing durable preference values."""
    user = _make_user(db)
    store = ORMNotificationPreferenceStore(db)

    initial = store.update_preferences(
        user.id,
        enabled_channels=["in_app", "push"],
        digest_frequency="daily",
        quiet_hours_start=22,
        quiet_hours_end=6,
        muted_categories=["marketing"],
    )
    changed = store.update_preferences(user.id, digest_frequency="weekly")

    assert initial.enabled_channels == ["in_app", "push"]
    assert changed.enabled_channels == ["in_app", "push"]
    assert changed.digest_frequency == "weekly"
    assert changed.quiet_hours_start == 22
    assert changed.quiet_hours_end == 6
    assert changed.muted_categories == ["marketing"]


def test_apply_preferences_filters_or_mutes_channels(db: Session) -> None:
    """Send-time preference application preserves legacy filtering semantics."""
    user = _make_user(db)
    prefs = ORMNotificationPreferenceStore(db).update_preferences(
        user.id,
        enabled_channels=["push"],
        muted_categories=["digest"],
    )

    assert apply_preferences(
        channels=["in_app", "push"],
        category="system",
        preferences=prefs,
    ) == ["push"]
    assert (
        apply_preferences(
            channels=["in_app", "push"],
            category="digest",
            preferences=prefs,
        )
        == []
    )


def test_invalid_json_fields_fall_back_to_safe_defaults(db: Session) -> None:
    """Corrupt legacy JSON fields do not break preference reads."""
    user = _make_user(db)
    store = ORMNotificationPreferenceStore(db)
    store.update_preferences(user.id, enabled_channels=["push"], muted_categories=["digest"])
    db.execute(
        text(
            """
            UPDATE notification_preferences
            SET enabled_channels_json = '',
                muted_categories_json = 'not-json'
            WHERE user_id = :user_id
            """
        ),
        {"user_id": user.id},
    )
    db.commit()

    prefs = store.get_preferences(user.id)

    assert prefs.enabled_channels == ["in_app"]
    assert prefs.muted_categories == []

    db.execute(
        text(
            """
            UPDATE notification_preferences
            SET enabled_channels_json = '{"bad": true}',
                muted_categories_json = '[]'
            WHERE user_id = :user_id
            """
        ),
        {"user_id": user.id},
    )
    db.commit()

    assert store.get_preferences(user.id).enabled_channels == ["in_app"]
