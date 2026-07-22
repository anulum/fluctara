# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Db Models

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import (
    Base,
    BiometricRecord,
    ClinicalOutcome,
    EntSession,
    Preset,
    Profile,
    User,
)
from tests.unit._optional import must


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    from sqlalchemy import event

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn: Any, _: Any) -> Any:
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    session.close()


def test_create_user(db: Session) -> None:
    user = User(email="test@fluctara.com", display_name="Test", password_hash="hash123")
    db.add(user)
    db.commit()
    assert user.id is not None
    assert len(user.id) == 16


def test_user_email_unique(db: Session) -> None:
    u1 = User(email="dup@test.com", display_name="A", password_hash="h")
    u2 = User(email="dup@test.com", display_name="B", password_hash="h")
    db.add(u1)
    db.commit()
    db.add(u2)
    with pytest.raises(Exception, match="UNIQUE"):
        db.commit()
    db.rollback()


def test_create_profile(db: Session) -> None:
    user = User(email="p@test.com", display_name="P", password_hash="h")
    db.add(user)
    db.commit()
    profile = Profile(user_id=user.id, birth_date="1990-01-15", iaf_hz=10.2, chronotype="morning")
    db.add(profile)
    db.commit()
    assert profile.id is not None
    assert profile.user_id == user.id


def test_create_session(db: Session) -> None:
    user = User(email="s@test.com", display_name="S", password_hash="h")
    db.add(user)
    db.commit()
    sess = EntSession(user_id=user.id, protocol_id="deep_focus", duration_s=300.0)
    db.add(sess)
    db.commit()
    assert sess.created_at is not None
    assert sess.protocol_id == "deep_focus"


def test_session_without_user(db: Session) -> None:
    sess = EntSession(protocol_id="instant_calm")
    db.add(sess)
    db.commit()
    assert sess.user_id is None
    assert sess.id is not None


def test_create_preset(db: Session) -> None:
    user = User(email="pr@test.com", display_name="PR", password_hash="h")
    db.add(user)
    db.commit()
    preset = Preset(
        user_id=user.id, name="My Calm", protocol_id="instant_calm", carrier_hz=200.0, beat_hz=4.0
    )
    db.add(preset)
    db.commit()
    assert preset.name == "My Calm"


def test_create_biometric_record(db: Session) -> None:
    sess = EntSession(protocol_id="test")
    db.add(sess)
    db.commit()
    rec = BiometricRecord(
        session_id=sess.id, device_type="synthetic", heart_rate=72.0, evs_score=65.3
    )
    db.add(rec)
    db.commit()
    assert rec.id is not None
    assert rec.heart_rate == 72.0


def test_create_clinical_outcome(db: Session) -> None:
    user = User(email="c@test.com", display_name="C", password_hash="h")
    db.add(user)
    db.commit()
    outcome = ClinicalOutcome(user_id=user.id, instrument="PHQ-9", score=12.0, severity="moderate")
    db.add(outcome)
    db.commit()
    assert outcome.instrument == "PHQ-9"


def test_user_sessions_relationship(db: Session) -> None:
    user = User(email="r@test.com", display_name="R", password_hash="h")
    db.add(user)
    db.commit()
    s1 = EntSession(user_id=user.id, protocol_id="a")
    s2 = EntSession(user_id=user.id, protocol_id="b")
    db.add_all([s1, s2])
    db.commit()
    db.refresh(user)
    assert len(user.sessions) == 2


def test_cascade_delete_user_removes_profile(db: Session) -> None:
    user = User(email="del@test.com", display_name="D", password_hash="h")
    db.add(user)
    db.commit()
    profile = Profile(user_id=user.id, chronotype="evening")
    db.add(profile)
    db.commit()
    pid = profile.id
    db.delete(user)
    db.commit()
    db.expire_all()
    assert db.get(Profile, pid) is None


def test_session_biometrics_relationship(db: Session) -> None:
    sess = EntSession(protocol_id="test")
    db.add(sess)
    db.commit()
    r1 = BiometricRecord(session_id=sess.id, heart_rate=70.0)
    r2 = BiometricRecord(session_id=sess.id, heart_rate=72.0)
    db.add_all([r1, r2])
    db.commit()
    db.refresh(sess)
    assert len(sess.biometrics) == 2


def test_all_tables_created(db: Session) -> None:
    tables = Base.metadata.tables.keys()
    expected = {
        "users",
        "profiles",
        "ent_sessions",
        "presets",
        "biometric_records",
        "clinical_outcomes",
    }
    assert expected.issubset(tables)


def test_profile_personalization_columns(db: Session) -> None:
    """The personalisation and contraindication columns persist and reload."""
    user = User(email="pers@test.com", display_name="Pers", password_hash="h")
    db.add(user)
    db.commit()
    p = Profile(
        user_id=user.id,
        dosha="vata",
        experience_level="intermediate",
        sound_sensitivity=0.3,
        has_epilepsy=True,
        has_pacemaker=False,
        has_heart_condition=False,
        is_pregnant=False,
        has_psychiatric_condition=False,
        goals_json=json.dumps(["sleep", "relaxation"]),
        onboarding_completed=True,
    )
    db.add(p)
    db.commit()

    loaded = db.query(Profile).filter(Profile.user_id == user.id).one()
    assert loaded.dosha == "vata"
    assert loaded.experience_level == "intermediate"
    assert loaded.sound_sensitivity == 0.3
    assert loaded.has_epilepsy is True
    assert loaded.has_pacemaker is False
    assert loaded.onboarding_completed is True
    assert json.loads(must(loaded.goals_json)) == ["sleep", "relaxation"]


def test_profile_contraindication_defaults(db: Session) -> None:
    """A bare Profile defaults every contraindication off and onboarding incomplete."""
    user = User(email="def@test.com", display_name="Def", password_hash="h")
    db.add(user)
    db.commit()
    p = Profile(user_id=user.id)
    db.add(p)
    db.commit()

    loaded = db.query(Profile).filter(Profile.user_id == user.id).one()
    assert loaded.has_epilepsy is False
    assert loaded.has_pacemaker is False
    assert loaded.onboarding_completed is False
    assert loaded.dosha is None
