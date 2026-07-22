# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Questionnaire Routes

from __future__ import annotations

import time
from collections.abc import Generator
from typing import Any

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base, EntSession, User
from fluctara.personalization.orm_questionnaire import ORMQuestionnaireManager
from tests.unit._perf_budget import perf_budget


@pytest.fixture
def db() -> Generator[Session, None, None]:
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn: Any, _connection_record: object) -> None:
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    session.close()


@pytest.fixture
def user(db: Session) -> User:
    u = User(email="questionnaire@test.local", display_name="Tester", password_hash="hash")
    db.add(u)
    db.commit()
    return u


def _session(db: Session, session_id: str, user_id: str | None = None) -> None:
    db.add(EntSession(id=session_id, user_id=user_id))
    db.commit()


def test_list_responses_filters_and_roundtrip(db: Session, user: User) -> None:
    mgr = ORMQuestionnaireManager(db)
    _session(db, "sess-a", user.id)
    _session(db, "sess-b", user.id)
    first = mgr.submit("pre_session_v1", {"mood_baseline": 5}, session_id="sess-a", user_id=user.id)
    mgr.submit("post_session_v1", {"mood_post": 8}, session_id="sess-a", user_id=user.id)
    mgr.submit("pre_session_v1", {"mood_baseline": 4}, session_id="sess-b", user_id=user.id)

    session_rows = mgr.list_responses(session_id="sess-a")
    assert len(session_rows) == 2
    assert {row.session_id for row in session_rows} == {"sess-a"}
    assert any(row.id == first.id for row in session_rows)

    filtered = mgr.list_responses(user_id=user.id, template_id="pre_session_v1")
    assert len(filtered) == 2
    assert {row.session_id for row in filtered} == {"sess-a", "sess-b"}


def test_recommend_battery_adapts_to_captured_responses(db: Session, user: User) -> None:
    mgr = ORMQuestionnaireManager(db)
    _session(db, "sess-c", user.id)

    default = mgr.recommend_battery(user.id)
    assert default["response_count"] == 0
    assert [item["id"] for item in default["battery"]] == ["pre_session_v1", "post_session_v1"]

    mgr.submit("pre_session_v1", {"mood_baseline": 6}, session_id="sess-c", user_id=user.id)
    adapted = mgr.recommend_battery(user.id)
    assert adapted["response_count"] == 1
    assert [item["id"] for item in adapted["battery"]] == ["post_session_v1"]


def test_list_responses_performance(db: Session, user: User) -> None:
    mgr = ORMQuestionnaireManager(db)
    for idx in range(5):
        _session(db, f"sess-speed-{idx}", user.id)
        mgr.submit(
            "pre_session_v1",
            {"mood_baseline": idx + 1},
            session_id=f"sess-speed-{idx}",
            user_id=user.id,
        )

    start = time.perf_counter()
    rows = mgr.list_responses(user_id=user.id)
    elapsed = time.perf_counter() - start
    assert len(rows) == 5
    assert elapsed < perf_budget(3.0), f"questionnaire lookup took {elapsed:.2f}s"
