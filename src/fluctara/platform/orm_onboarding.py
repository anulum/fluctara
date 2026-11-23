# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Orm Onboarding
"""ORM-backed onboarding — persists onboarding results to user Profile."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from fluctara.db.models import AuditEntry, Profile
from fluctara.platform.onboarding import OnboardingProfile, OnboardingResult, process_onboarding


def process_and_persist_onboarding(
    profile_input: OnboardingProfile,
    db: Session,
) -> OnboardingResult:
    """Run onboarding workflow and persist results to Profile + audit log."""
    result = process_onboarding(profile_input)
    if not result.completed:
        return result

    db_profile = db.query(Profile).filter(Profile.user_id == profile_input.user_id).first()
    if db_profile is None:
        db_profile = Profile(user_id=profile_input.user_id)
        db.add(db_profile)

    db_profile.experience_level = profile_input.experience.value
    db_profile.goals_json = json.dumps([g.value for g in profile_input.goals])
    db_profile.onboarding_completed = True

    for c in profile_input.contraindications:
        if c == "epilepsy":
            db_profile.has_epilepsy = True
        elif c == "heart_condition":
            db_profile.has_heart_condition = True
        elif c == "pacemaker":
            db_profile.has_pacemaker = True
        elif c == "pregnant":
            db_profile.is_pregnant = True
        elif c == "psychiatric_medication":
            db_profile.has_psychiatric_condition = True

    audit = AuditEntry(
        user_id=profile_input.user_id,
        action="onboarding_completed",
        resource_type="profile",
        details_json=json.dumps(
            {
                "recommended_preset": result.recommended_preset,
                "warnings": result.warnings,
                "goals": [g.value for g in profile_input.goals],
            }
        ),
    )
    db.add(audit)
    db.commit()
    return result
