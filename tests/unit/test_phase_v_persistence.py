# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Phase V tests — DB persistence for presets, questionnaires, onboarding."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import (
    AuditEntry,
    Base,
    EntSession,
    Profile,
    QuestionnaireResponseRecord,
    User,
)
from fluctara.db.models import (
    Preset as PresetModel,
)
from fluctara.personalization.orm_questionnaire import ORMQuestionnaireManager
from fluctara.personalization.questionnaire import Timing
from fluctara.platform.onboarding import ExperienceLevel, OnboardingProfile, UserGoal
from fluctara.platform.orm_onboarding import process_and_persist_onboarding
from fluctara.platform.orm_presets import ORMPresetManager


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


@pytest.fixture
def user(db: Session) -> User:
    u = User(email="test@fluctara.com", display_name="Tester", password_hash="hash")
    db.add(u)
    db.commit()
    return u


# --- Profile personalization columns ---


def test_profile_personalization_columns(db: Session, user: User):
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
    assert json.loads(loaded.goals_json) == ["sleep", "relaxation"]


def test_profile_defaults(db: Session, user: User):
    p = Profile(user_id=user.id)
    db.add(p)
    db.commit()

    loaded = db.query(Profile).filter(Profile.user_id == user.id).one()
    assert loaded.has_epilepsy is False
    assert loaded.has_pacemaker is False
    assert loaded.onboarding_completed is False
    assert loaded.dosha is None


# --- ORMPresetManager ---


def test_preset_manager_builtin(db: Session):
    mgr = ORMPresetManager(db)
    builtin = mgr.get_builtin()
    assert "deep_relaxation" in builtin
    assert "sleep_induction" in builtin


def test_preset_manager_create_and_get(db: Session, user: User):
    mgr = ORMPresetManager(db)
    p = mgr.create_user_preset(
        name="My Preset",
        beat_frequency=12.0,
        carrier_frequency=220.0,
        duration_min=20,
        user_id=user.id,
        category="focus",
        description="Custom focus preset",
        tags=["work", "concentration"],
    )
    assert p.name == "My Preset"
    assert p.beat_frequency == 12.0
    assert p.carrier_frequency == 220.0

    # Verify persisted to DB
    row = db.query(PresetModel).filter(PresetModel.id == p.preset_id).one()
    assert row.name == "My Preset"
    assert row.beat_hz == 12.0

    # Retrieve via manager
    fetched = mgr.get_preset(p.preset_id)
    assert fetched is not None
    assert fetched.name == "My Preset"
    assert fetched.tags == ["work", "concentration"]


def test_preset_manager_list_includes_db(db: Session, user: User):
    mgr = ORMPresetManager(db)
    mgr.create_user_preset("DB Preset", 8.0, 200.0, 30, user_id=user.id)

    all_presets = mgr.list_all()
    names = [p.name for p in all_presets]
    assert "DB Preset" in names
    assert "Deep Relaxation" in names


def test_preset_manager_delete(db: Session, user: User):
    mgr = ORMPresetManager(db)
    p = mgr.create_user_preset("Temp", 5.0, 150.0, 15, user_id=user.id)

    assert mgr.delete_user_preset(p.preset_id) is True
    assert mgr.get_preset(p.preset_id) is None
    assert db.query(PresetModel).filter(PresetModel.id == p.preset_id).first() is None


def test_preset_manager_cannot_delete_builtin(db: Session):
    mgr = ORMPresetManager(db)
    assert mgr.delete_user_preset("deep_relaxation") is False


def test_preset_manager_search(db: Session, user: User):
    mgr = ORMPresetManager(db)
    mgr.create_user_preset(
        "Night Routine", 2.0, 100.0, 45, user_id=user.id, tags=["sleep", "night"]
    )
    results = mgr.search("night")
    assert any(p.name == "Night Routine" for p in results)


# --- ORMQuestionnaireManager ---


def test_questionnaire_submit_persists(db: Session, user: User):
    mgr = ORMQuestionnaireManager(db)
    qr = mgr.submit(
        template_id="pre_session_v1",
        responses={"mood_baseline": 7, "stress_baseline": 3},
        session_id=None,
        user_id=user.id,
    )
    assert qr.id is not None
    assert qr.template_id == "pre_session_v1"

    # Verify in DB
    row = db.query(QuestionnaireResponseRecord).filter_by(id=qr.id).one()
    assert row.user_id == user.id
    data = json.loads(row.responses_json)
    assert data["mood_baseline"] == 7


def test_questionnaire_get_for_session(db: Session, user: User):
    session = EntSession(user_id=user.id, protocol_id="test", duration_s=300.0)
    db.add(session)
    db.commit()

    mgr = ORMQuestionnaireManager(db)
    mgr.submit("pre_session_v1", {"mood_baseline": 6}, session_id=session.id, user_id=user.id)
    mgr.submit("post_session_v1", {"mood_post": 8}, session_id=session.id, user_id=user.id)

    responses = mgr.get_for_session(session.id)
    assert len(responses) == 2
    timings = {r.timing for r in responses}
    assert Timing.PRE in timings
    assert Timing.POST in timings


def test_questionnaire_statistics(db: Session, user: User):
    s1 = EntSession(user_id=user.id, protocol_id="relax", duration_s=600.0)
    db.add(s1)
    db.commit()

    mgr = ORMQuestionnaireManager(db)
    mgr.submit(
        "pre_session_v1",
        {"mood_baseline": 5, "stress_baseline": 7},
        session_id=s1.id,
        user_id=user.id,
    )
    mgr.submit(
        "post_session_v1",
        {"mood_post": 8, "stress_post": 3, "session_quality": 9, "would_repeat": "Definitely yes"},
        session_id=s1.id,
        user_id=user.id,
    )

    stats = mgr.compute_statistics([s1.id])
    assert stats["pre_count"] == 1
    assert stats["post_count"] == 1
    assert stats["changes"]["mood"] == 3.0
    assert stats["changes"]["stress"] == -4.0
    assert stats["avg_session_quality"] == 9.0
    assert stats["would_repeat_pct"] == 100.0


def test_questionnaire_get_for_user(db: Session, user: User):
    mgr = ORMQuestionnaireManager(db)
    mgr.submit("pre_session_v1", {"mood_baseline": 7}, user_id=user.id)
    mgr.submit("pre_session_v1", {"mood_baseline": 5}, user_id=user.id)

    responses = mgr.get_for_user(user.id)
    assert len(responses) == 2


# --- Onboarding persistence ---


def test_onboarding_creates_profile(db: Session, user: User):
    profile_input = OnboardingProfile(
        user_id=user.id,
        goals=[UserGoal.SLEEP, UserGoal.RELAXATION],
        experience=ExperienceLevel.BEGINNER,
        contraindications=["epilepsy", "heart_condition"],
        accepts_terms=True,
    )
    result = process_and_persist_onboarding(profile_input, db)

    assert result.completed is True
    assert "epilepsy" in result.warnings[0].lower() or "photic" in result.warnings[0].lower()

    # Verify profile saved
    saved = db.query(Profile).filter(Profile.user_id == user.id).one()
    assert saved.onboarding_completed is True
    assert saved.has_epilepsy is True
    assert saved.has_heart_condition is True
    assert saved.experience_level == "beginner"
    assert json.loads(saved.goals_json) == ["sleep", "relaxation"]


def test_onboarding_updates_existing_profile(db: Session, user: User):
    # Create existing profile
    existing = Profile(user_id=user.id, iaf_hz=10.5)
    db.add(existing)
    db.commit()

    profile_input = OnboardingProfile(
        user_id=user.id,
        goals=[UserGoal.FOCUS],
        experience=ExperienceLevel.ADVANCED,
        accepts_terms=True,
    )
    process_and_persist_onboarding(profile_input, db)

    updated = db.query(Profile).filter(Profile.user_id == user.id).one()
    assert updated.iaf_hz == 10.5  # Preserved
    assert updated.experience_level == "advanced"  # Updated
    assert updated.onboarding_completed is True


def test_onboarding_audit_trail(db: Session, user: User):
    profile_input = OnboardingProfile(
        user_id=user.id,
        goals=[UserGoal.MEDITATION],
        experience=ExperienceLevel.INTERMEDIATE,
        accepts_terms=True,
    )
    process_and_persist_onboarding(profile_input, db)

    audit = db.query(AuditEntry).filter(AuditEntry.user_id == user.id).one()
    assert audit.action == "onboarding_completed"
    details = json.loads(audit.details_json)
    assert details["recommended_preset"] == "theta_meditation"


def test_onboarding_rejected_without_terms(db: Session, user: User):
    profile_input = OnboardingProfile(
        user_id=user.id,
        goals=[UserGoal.SLEEP],
        accepts_terms=False,
    )
    result = process_and_persist_onboarding(profile_input, db)
    assert result.completed is False

    # No profile created
    assert db.query(Profile).filter(Profile.user_id == user.id).first() is None


def test_questionnaire_response_table_created(db: Session):
    """Verify QuestionnaireResponseRecord table exists in schema."""
    tables = Base.metadata.tables
    assert "questionnaire_responses" in tables
