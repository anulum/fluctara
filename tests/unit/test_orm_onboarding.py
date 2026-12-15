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

import json
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.db.models import AuditEntry, Base, Profile
from fluctara.platform.onboarding import ExperienceLevel, OnboardingProfile, UserGoal
from fluctara.platform.orm_onboarding import process_and_persist_onboarding
from tests.orm_session_support import owned_session
from tests.unit._optional import must


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return owned_session(engine)


def _profile(contraindications: Any, accepts_terms: bool = True) -> Any:
    return OnboardingProfile(
        user_id="u1",
        experience=ExperienceLevel.BEGINNER,
        goals=[UserGoal.FOCUS],
        contraindications=contraindications,
        accepts_terms=accepts_terms,
    )


class TestORMOnboarding:
    def test_persists_with_all_contraindications(self) -> None:
        db = _db()
        result = process_and_persist_onboarding(
            _profile(
                ["psychiatric_medication", "epilepsy", "heart_condition", "pacemaker", "pregnant"]
            ),
            db,
        )
        assert result.completed
        assert result.recommended_preset == ""
        row = db.query(Profile).filter(Profile.user_id == "u1").first()
        assert must(row).has_epilepsy is True
        assert must(row).has_heart_condition is True
        assert must(row).has_pacemaker is True
        assert must(row).is_pregnant is True
        assert must(row).has_psychiatric_condition is True
        assert must(row).onboarding_completed is True

    def test_updates_existing_profile(self) -> None:
        db = _db()
        db.add(Profile(user_id="u1"))
        db.commit()
        result = process_and_persist_onboarding(_profile([]), db)
        assert result.completed
        row = db.query(Profile).filter(Profile.user_id == "u1").first()
        assert must(row).experience_level == ExperienceLevel.BEGINNER.value

    def test_unknown_contraindication_does_not_set_a_profile_flag(self) -> None:
        db = _db()
        result = process_and_persist_onboarding(
            _profile(["not_listed", "epilepsy"]),
            db,
        )

        assert result.completed
        row = db.query(Profile).filter(Profile.user_id == "u1").one()
        assert row.has_epilepsy is True
        assert row.has_heart_condition is False
        assert row.has_pacemaker is False
        assert row.is_pregnant is False
        assert row.has_psychiatric_condition is False

    def test_incomplete_not_persisted(self) -> None:
        db = _db()
        result = process_and_persist_onboarding(_profile([], accepts_terms=False), db)
        assert not result.completed
        assert db.query(Profile).filter(Profile.user_id == "u1").first() is None

    def test_audit_trail_records_recommended_preset(self) -> None:
        # A completed onboarding writes an audit row whose details carry the
        # protocol recommendation (a meditation goal → theta_meditation).
        db = _db()
        profile = OnboardingProfile(
            user_id="u1",
            goals=[UserGoal.MEDITATION],
            experience=ExperienceLevel.INTERMEDIATE,
            accepts_terms=True,
        )
        process_and_persist_onboarding(profile, db)
        audit = db.query(AuditEntry).filter(AuditEntry.user_id == "u1").one()
        assert audit.action == "onboarding_completed"
        details = json.loads(must(audit.details_json))
        assert details["recommended_preset"] == "theta_meditation"

    def test_update_preserves_existing_fields_and_persists_goals(self) -> None:
        # Updating an existing profile keeps unrelated fields (iaf_hz) and stores
        # the onboarding goals as JSON.
        db = _db()
        db.add(Profile(user_id="u1", iaf_hz=10.5))
        db.commit()
        profile = OnboardingProfile(
            user_id="u1",
            goals=[UserGoal.SLEEP, UserGoal.RELAXATION],
            experience=ExperienceLevel.ADVANCED,
            accepts_terms=True,
        )
        process_and_persist_onboarding(profile, db)

        updated = db.query(Profile).filter(Profile.user_id == "u1").one()
        assert updated.iaf_hz == 10.5  # preserved across the update
        assert updated.experience_level == ExperienceLevel.ADVANCED.value
        assert updated.onboarding_completed is True
        assert json.loads(must(updated.goals_json)) == ["sleep", "relaxation"]
