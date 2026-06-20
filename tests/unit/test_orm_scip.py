# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test ORM SCIP
"""Tests for the database-backed SCIP engine.

Covers history loading from EntSession rows including the skip of rows without
an EVS average and the null-protocol and null-duration fallbacks, recommendation
with no history and with persisted history, the sensitivity profile, and the
learning curve. Uses an in-memory SQLite database; pure persistence wrapper
around SCIPEngine with no Rust path.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base, EntSession
from fluctara.db.models import User as UserORM
from fluctara.personalization.orm_scip import ORMSCIPEngine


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


def _add_session(db: Session, user_id: str, **kw) -> None:
    defaults = {
        "user_id": user_id,
        "protocol_id": "p1",
        "duration_s": 1800.0,
        "evs_avg": 70.0,
        "evs_peak": 85.0,
    }
    defaults.update(kw)
    db.add(EntSession(**defaults))
    db.commit()


def test_load_history_empty(db: Session):
    assert ORMSCIPEngine(db).load_history("new_user") == 0


def test_load_history_counts_rows(db: Session):
    user = _make_user(db)
    for score in (60.0, 70.0, 80.0):
        _add_session(db, user.id, evs_avg=score)
    assert ORMSCIPEngine(db).load_history(user.id) == 3


def test_load_history_skips_rows_without_evs(db: Session):
    user = _make_user(db)
    _add_session(db, user.id, evs_avg=70.0)
    _add_session(db, user.id, evs_avg=None)  # skipped
    assert ORMSCIPEngine(db).load_history(user.id) == 1


def test_load_history_handles_null_protocol_and_duration(db: Session):
    user = _make_user(db)
    _add_session(db, user.id, protocol_id=None, duration_s=None, evs_avg=65.0)
    eng = ORMSCIPEngine(db)
    assert eng.load_history(user.id) == 1
    curve = eng.get_learning_curve(user.id)
    assert curve[0]["protocol_id"] == "unknown"


def test_recommend_no_history(db: Session):
    rec = ORMSCIPEngine(db).recommend("new_user", "focus")
    assert rec.protocol_id == "deep_focus"
    assert rec.confidence == 0.0


def test_recommend_with_history(db: Session):
    user = _make_user(db)
    for i in range(3):
        _add_session(db, user.id, protocol_id="zen_meditation", evs_avg=70.0 + i * 5)
    rec = ORMSCIPEngine(db).recommend(user.id, "meditation")
    assert rec.protocol_id == "zen_meditation"
    assert rec.confidence > 0


def test_get_profile(db: Session):
    user = _make_user(db)
    _add_session(db, user.id, protocol_id="zen_meditation", evs_avg=75.0)
    profile = ORMSCIPEngine(db).get_profile(user.id)
    assert profile.sessions_analyzed == 1
    assert profile.best_protocol == "zen_meditation"


def test_get_learning_curve(db: Session):
    user = _make_user(db)
    for i in range(5):
        _add_session(db, user.id, protocol_id="p1", duration_s=1200.0, evs_avg=50.0 + i * 5)
    curve = ORMSCIPEngine(db).get_learning_curve(user.id)
    assert len(curve) == 5
    assert curve[4]["running_avg"] > curve[0]["running_avg"]
