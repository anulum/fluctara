# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Onboarding
"""Unit tests for the base process_onboarding flow (goal→preset mapping, terms
gate, epilepsy safety substitution).

Relocated from the dissolved test_platform_extended.py bucket, which was the only
cover of the base onboarding flow — in particular the epilepsy → gamma-protocol
replacement path (onboarding.py:84-85); the ORM onboarding store is tested
separately in test_orm_onboarding.py.
"""

from __future__ import annotations

from fluctara.platform.onboarding import (
    CONTRAINDICATIONS,
    PACEMAKER_CAUTION,
    PREGNANCY_CAUTION,
    OnboardingProfile,
    UserGoal,
    process_onboarding,
)


def test_onboarding_success() -> None:
    profile = OnboardingProfile(
        user_id="u1",
        goals=[UserGoal.SLEEP],
        accepts_terms=True,
    )
    result = process_onboarding(profile)
    assert result.completed
    assert result.recommended_preset == "sleep_induction"


def test_onboarding_rejected_without_terms() -> None:
    profile = OnboardingProfile(user_id="u1", accepts_terms=False)
    result = process_onboarding(profile)
    assert not result.completed


def test_onboarding_epilepsy_safety() -> None:
    profile = OnboardingProfile(
        user_id="u1",
        goals=[UserGoal.PERFORMANCE],
        contraindications=["epilepsy"],
        accepts_terms=True,
    )
    result = process_onboarding(profile)
    assert result.completed
    assert result.recommended_preset != "gamma_40hz"
    assert any("epilepsy" in w.lower() for w in result.warnings)

    # A cardiac pacemaker is an absolute contraindication: warn once and withhold
    # any automated preset recommendation.
    assert "pacemaker" in CONTRAINDICATIONS
    pm = OnboardingProfile(
        user_id="u2",
        goals=[UserGoal.PERFORMANCE],
        contraindications=["pacemaker", "pacemaker"],
        accepts_terms=True,
    )
    pm_result = process_onboarding(pm)
    assert pm_result.completed
    assert pm_result.recommended_preset == ""
    assert pm_result.warnings == [PACEMAKER_CAUTION]


def test_onboarding_pregnancy_caution() -> None:
    """A declared pregnancy is cautioned; the recommendation itself is unchanged."""
    profile = OnboardingProfile(
        user_id="u1",
        goals=[UserGoal.SLEEP],
        contraindications=["pregnant"],
        accepts_terms=True,
    )
    result = process_onboarding(profile)
    assert result.completed
    assert result.recommended_preset == "sleep_induction"
    assert result.warnings == [PREGNANCY_CAUTION]
