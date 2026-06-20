# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test ORM Onboarding
"""Tests for ORM-backed onboarding persistence.

Covers persisting a completed onboarding result with all four
contraindication flags mapped onto the Profile, updating an existing
profile, and the early return when onboarding is not completed (terms not
accepted). Each test runs against a fresh in-memory SQLite database.
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base, Profile
from fluctara.platform.onboarding import ExperienceLevel, OnboardingProfile, UserGoal
from fluctara.platform.orm_onboarding import process_and_persist_onboarding


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _profile(contraindications, accepts_terms=True):
    return OnboardingProfile(
        user_id="u1",
        experience=ExperienceLevel.BEGINNER,
        goals=[UserGoal.FOCUS],
        contraindications=contraindications,
        accepts_terms=accepts_terms,
    )


class TestORMOnboarding:
    def test_persists_with_all_contraindications(self):
        db = _db()
        result = process_and_persist_onboarding(
            _profile(["epilepsy", "heart_condition", "pregnant", "psychiatric_medication"]), db
        )
        assert result.completed
        row = db.query(Profile).filter(Profile.user_id == "u1").first()
        assert row.has_epilepsy is True
        assert row.has_heart_condition is True
        assert row.is_pregnant is True
        assert row.has_psychiatric_condition is True
        assert row.onboarding_completed is True

    def test_updates_existing_profile(self):
        db = _db()
        db.add(Profile(user_id="u1"))
        db.commit()
        result = process_and_persist_onboarding(_profile([]), db)
        assert result.completed
        row = db.query(Profile).filter(Profile.user_id == "u1").first()
        assert row.experience_level == ExperienceLevel.BEGINNER.value

    def test_incomplete_not_persisted(self):
        db = _db()
        result = process_and_persist_onboarding(_profile([], accepts_terms=False), db)
        assert not result.completed
        assert db.query(Profile).filter(Profile.user_id == "u1").first() is None
