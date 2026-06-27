# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test notification escalation store
"""Focused tests for durable legacy notification escalation policies."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base
from fluctara.db.models import User as UserORM
from fluctara.notifications.orm_escalation import ORMNotificationEscalationStore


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


def _make_user(db: Session, user_id: str = "escalation_user") -> UserORM:
    user = UserORM(
        id=user_id,
        email=f"{user_id}@example.com",
        display_name=user_id,
        password_hash="",
    )
    db.add(user)
    db.commit()
    return user


def test_create_and_list_policies_use_legacy_shape(db: Session) -> None:
    """Created policies round-trip with the existing public API shape."""
    user = _make_user(db)
    store = ORMNotificationEscalationStore(db)

    created = store.create_policy(
        user_id=user.id,
        name="On-call",
        stages=[{"after_minutes": 5, "channels": ["in_app"]}],
    )
    listed = store.list_policies(user.id)

    assert created.policy_id
    assert created.name == "On-call"
    assert created.stages == [{"after_minutes": 5, "channels": ["in_app"]}]
    assert created.created_at
    assert listed == [
        {
            "policy_id": created.policy_id,
            "name": "On-call",
            "stages": [{"after_minutes": 5, "channels": ["in_app"]}],
            "created_at": created.created_at,
        }
    ]


def test_list_policies_is_user_scoped(db: Session) -> None:
    """Escalation policies are not visible across authenticated users."""
    owner = _make_user(db, "owner")
    other = _make_user(db, "other")
    store = ORMNotificationEscalationStore(db)

    created = store.create_policy(
        user_id=owner.id,
        name="Private",
        stages=[{"after_minutes": 10, "channels": ["push"]}],
    )

    assert [policy["policy_id"] for policy in store.list_policies(owner.id)] == [
        created.policy_id
    ]
    assert store.list_policies(other.id) == []


def test_empty_wrong_shape_and_corrupt_stage_json_fall_back_safely(db: Session) -> None:
    """Invalid stored stage JSON never breaks policy listing."""
    user = _make_user(db)
    store = ORMNotificationEscalationStore(db)
    created = store.create_policy(
        user_id=user.id,
        name="Resilient",
        stages=[{"after_minutes": 1}],
    )

    db.execute(
        text(
            """
            UPDATE notification_escalation_policies
            SET stages_json = ''
            WHERE id = :policy_id
            """
        ),
        {"policy_id": created.policy_id},
    )
    db.commit()
    assert store.list_policies(user.id)[0]["stages"] == []

    db.execute(
        text(
            """
            UPDATE notification_escalation_policies
            SET stages_json = '{"bad": true}'
            WHERE id = :policy_id
            """
        ),
        {"policy_id": created.policy_id},
    )
    db.commit()
    assert store.list_policies(user.id)[0]["stages"] == []

    db.execute(
        text(
            """
            UPDATE notification_escalation_policies
            SET stages_json = 'not-json'
            WHERE id = :policy_id
            """
        ),
        {"policy_id": created.policy_id},
    )
    db.commit()
    assert store.list_policies(user.id)[0]["stages"] == []


def test_non_dict_stage_items_are_ignored(db: Session) -> None:
    """Only object-shaped escalation stages are exposed through the legacy API."""
    user = _make_user(db)
    store = ORMNotificationEscalationStore(db)
    created = store.create_policy(
        user_id=user.id,
        name="Mixed",
        stages=[{"after_minutes": 1}],
    )
    db.execute(
        text(
            """
            UPDATE notification_escalation_policies
            SET stages_json = '[{"after_minutes": 1}, "skip", 42]'
            WHERE id = :policy_id
            """
        ),
        {"policy_id": created.policy_id},
    )
    db.commit()

    assert store.list_policies(user.id)[0]["stages"] == [{"after_minutes": 1}]
