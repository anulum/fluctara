# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM tests for notifications, group sessions, SCIP

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base, EntSession
from fluctara.db.models import User as UserORM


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
    u = UserORM(email=email, display_name="U", password_hash="h")
    db.add(u)
    db.commit()
    return u


# --- Notifications ---


def test_notif_send(db: Session):
    from fluctara.notifications.orm_engine import ORMNotificationEngine

    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    result = eng.send(user.id, "Session complete", "Your EVS was 85")
    assert result["id"] is not None
    assert result["title"] == "Session complete"


def test_notif_list(db: Session):
    from fluctara.notifications.orm_engine import ORMNotificationEngine

    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    eng.send(user.id, "A")
    eng.send(user.id, "B")
    assert len(eng.list_for_user(user.id)) == 2


def test_notif_mark_read(db: Session):
    from fluctara.notifications.orm_engine import ORMNotificationEngine

    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    result = eng.send(user.id, "Test")
    assert eng.mark_read(result["id"]) is True
    assert eng.unread_count(user.id) == 0


def test_notif_unread_count(db: Session):
    from fluctara.notifications.orm_engine import ORMNotificationEngine

    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    eng.send(user.id, "A")
    eng.send(user.id, "B")
    assert eng.unread_count(user.id) == 2


def test_notif_delete(db: Session):
    from fluctara.notifications.orm_engine import ORMNotificationEngine

    user = _make_user(db)
    eng = ORMNotificationEngine(db)
    result = eng.send(user.id, "Delete me")
    assert eng.delete(result["id"]) is True
    assert len(eng.list_for_user(user.id)) == 0


# --- Group Sessions ---


def test_group_create(db: Session):
    from fluctara.sessions.orm_group import ORMGroupSessionManager

    user = _make_user(db)
    mgr = ORMGroupSessionManager(db)
    room = mgr.create_room(user.id, "instant_calm")
    assert room["room_id"] is not None
    assert room["status"] == "waiting"


def test_group_start(db: Session):
    from fluctara.sessions.orm_group import ORMGroupSessionManager

    user = _make_user(db)
    mgr = ORMGroupSessionManager(db)
    room = mgr.create_room(user.id)
    assert mgr.start_room(room["room_id"], user.id) is True


def test_group_start_wrong_host(db: Session):
    from fluctara.sessions.orm_group import ORMGroupSessionManager

    user = _make_user(db)
    mgr = ORMGroupSessionManager(db)
    room = mgr.create_room(user.id)
    assert mgr.start_room(room["room_id"], "intruder") is False


def test_group_end(db: Session):
    from fluctara.sessions.orm_group import ORMGroupSessionManager

    user = _make_user(db)
    mgr = ORMGroupSessionManager(db)
    room = mgr.create_room(user.id)
    mgr.start_room(room["room_id"], user.id)
    result = mgr.end_room(room["room_id"])
    assert result["status"] == "ended"


def test_group_list_active(db: Session):
    from fluctara.sessions.orm_group import ORMGroupSessionManager

    user = _make_user(db)
    mgr = ORMGroupSessionManager(db)
    mgr.create_room(user.id, "a")
    mgr.create_room(user.id, "b")
    active = mgr.list_active()
    assert len(active) == 2


# --- ORM SCIP ---


def test_scip_recommend_no_history(db: Session):
    from fluctara.personalization.orm_scip import ORMSCIPEngine

    eng = ORMSCIPEngine(db)
    rec = eng.recommend("new_user", "focus")
    assert rec.protocol_id == "deep_focus"
    assert rec.confidence == 0.0


def test_scip_recommend_with_history(db: Session):
    from fluctara.personalization.orm_scip import ORMSCIPEngine

    user = _make_user(db)
    for i in range(3):
        s = EntSession(
            user_id=user.id,
            protocol_id="zen_meditation",
            duration_s=1800.0,
            evs_avg=70.0 + i * 5,
            evs_peak=85.0,
        )
        db.add(s)
    db.commit()

    eng = ORMSCIPEngine(db)
    rec = eng.recommend(user.id, "meditation")
    assert rec.protocol_id == "zen_meditation"
    assert rec.confidence > 0


def test_scip_learning_curve(db: Session):
    from fluctara.personalization.orm_scip import ORMSCIPEngine

    user = _make_user(db)
    for i in range(5):
        s = EntSession(
            user_id=user.id,
            protocol_id="p1",
            duration_s=1200.0,
            evs_avg=50.0 + i * 5,
            evs_peak=70.0,
        )
        db.add(s)
    db.commit()

    eng = ORMSCIPEngine(db)
    curve = eng.get_learning_curve(user.id)
    assert len(curve) == 5
    assert curve[4]["running_avg"] > curve[0]["running_avg"]
