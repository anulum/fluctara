# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test notification rules store
"""Focused tests for durable legacy notification alert rules."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base
from fluctara.db.models import NotificationRule as NotificationRuleORM
from fluctara.db.models import User as UserORM
from fluctara.notifications.orm_rules import ORMNotificationRuleStore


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


def _make_user(db: Session, user_id: str = "rule_user") -> UserORM:
    user = UserORM(
        id=user_id,
        email=f"{user_id}@example.com",
        display_name=user_id,
        password_hash="",
    )
    db.add(user)
    db.commit()
    return user


def test_create_and_list_rules_use_legacy_shape(db: Session) -> None:
    """Created rules round-trip with the existing public API shape."""
    user = _make_user(db)
    store = ORMNotificationRuleStore(db)

    created = store.create_rule(
        user_id=user.id,
        name="High score",
        conditions=[{"metric": "score", "operator": "gte", "threshold": 7}],
        template_id="evs_milestone",
        channels=None,
    )
    listed = store.list_rules(user.id)

    assert created.rule_id
    assert created.channels == ["in_app", "push"]
    assert listed[0]["rule_id"] == created.rule_id
    assert listed[0]["conditions"] == [{"metric": "score", "operator": "gte", "threshold": 7.0}]
    assert store.list_rules("other") == []


def test_delete_rule_is_owner_scoped(db: Session) -> None:
    """Delete rejects missing and cross-user rule IDs."""
    owner = _make_user(db, "owner")
    other = _make_user(db, "other")
    store = ORMNotificationRuleStore(db)
    created = store.create_rule(
        user_id=owner.id,
        name="Private",
        conditions=[{"metric": "score", "operator": "gt", "threshold": 1}],
        template_id="evs_milestone",
        channels=["in_app"],
    )

    assert store.delete_rule("missing", user_id=owner.id) is False
    assert store.delete_rule(created.rule_id, user_id=other.id) is False
    assert store.delete_rule(created.rule_id, user_id=owner.id) is True
    assert store.list_rules(owner.id) == []


def test_evaluate_rules_honors_conditions_cooldown_and_active_state(db: Session) -> None:
    """Evaluation updates cooldown timestamps only for matching active rules."""
    user = _make_user(db)
    store = ORMNotificationRuleStore(db)
    firing = store.create_rule(
        user_id=user.id,
        name="Firing",
        conditions=[{"metric": "score", "operator": "gt", "threshold": 10}],
        template_id="evs_milestone",
        channels=["in_app"],
        cooldown_seconds=300,
    )
    store.create_rule(
        user_id=user.id,
        name="Missing metric",
        conditions=[{"metric": "missing", "operator": "gt", "threshold": 10}],
        template_id="evs_milestone",
        channels=["in_app"],
    )
    inactive = store.create_rule(
        user_id=user.id,
        name="Inactive",
        conditions=[{"metric": "score", "operator": "gt", "threshold": 10}],
        template_id="evs_milestone",
        channels=["in_app"],
    )
    store.create_rule(
        user_id=user.id,
        name="Invalid operator",
        conditions=[{"metric": "score", "operator": "unknown", "threshold": 10}],
        template_id="evs_milestone",
        channels=["in_app"],
    )
    inactive_row = db.get(NotificationRuleORM, inactive.rule_id)
    assert inactive_row is not None
    inactive_row.active = False
    db.commit()

    first = store.evaluate_rules(user.id, {"score": 11})
    second = store.evaluate_rules(user.id, {"score": 12})

    assert [rule.rule_id for rule in first] == [firing.rule_id]
    assert second == []
    assert store.evaluate_rules("other", {"score": 20}) == []


def test_evaluate_rules_allows_after_cooldown_window(db: Session) -> None:
    """Persisted cooldown state permits firing after the configured window."""
    user = _make_user(db)
    store = ORMNotificationRuleStore(db)
    created = store.create_rule(
        user_id=user.id,
        name="Cooldown",
        conditions=[{"metric": "score", "operator": "gt", "threshold": 10}],
        template_id="evs_milestone",
        channels=["in_app"],
        cooldown_seconds=1,
    )
    row = db.get(NotificationRuleORM, created.rule_id)
    assert row is not None
    row.last_fired_at = datetime.now(UTC) - timedelta(seconds=5)
    db.commit()

    assert [rule.rule_id for rule in store.evaluate_rules(user.id, {"score": 11})] == [
        created.rule_id
    ]


def test_empty_and_non_list_json_fields_fall_back_safely(db: Session) -> None:
    """Empty or wrong-shape stored JSON never fires a rule."""
    user = _make_user(db)
    store = ORMNotificationRuleStore(db)
    created = store.create_rule(
        user_id=user.id,
        name="Empty JSON",
        conditions=[{"metric": "score", "operator": "gt", "threshold": 10}],
        template_id="evs_milestone",
        channels=["in_app"],
    )
    db.execute(
        text(
            """
            UPDATE notification_rules
            SET conditions_json = '',
                channels_json = ''
            WHERE id = :rule_id
            """
        ),
        {"rule_id": created.rule_id},
    )
    db.commit()

    [empty_json] = store.list_rules(user.id)
    assert empty_json["conditions"] == []
    assert empty_json["channels"] == ["in_app", "push"]
    assert store.evaluate_rules(user.id, {"score": 11}) == []

    db.execute(
        text(
            """
            UPDATE notification_rules
            SET conditions_json = '{"bad": true}',
                channels_json = 'not-json'
            WHERE id = :rule_id
            """
        ),
        {"rule_id": created.rule_id},
    )
    db.commit()

    [wrong_shape] = store.list_rules(user.id)
    assert wrong_shape["conditions"] == []
    assert wrong_shape["channels"] == ["in_app", "push"]


def test_corrupt_json_fields_fall_back_safely(db: Session) -> None:
    """Corrupt stored JSON does not crash rule listing or evaluation."""
    user = _make_user(db)
    store = ORMNotificationRuleStore(db)
    created = store.create_rule(
        user_id=user.id,
        name="Corrupt",
        conditions=[{"metric": "score", "operator": "gt", "threshold": 10}],
        template_id="evs_milestone",
        channels=["in_app"],
    )
    db.execute(
        text(
            """
            UPDATE notification_rules
            SET conditions_json = 'not-json',
                channels_json = '{"bad": true}'
            WHERE id = :rule_id
            """
        ),
        {"rule_id": created.rule_id},
    )
    db.commit()

    [listed] = store.list_rules(user.id)
    assert listed["conditions"] == []
    assert listed["channels"] == ["in_app", "push"]
    assert store.evaluate_rules(user.id, {"score": 11}) == []
