# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Onboarding
"""User onboarding — goal selection, contraindication check, preset recommendation."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class ExperienceLevel(StrEnum):
    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"


class UserGoal(StrEnum):
    SLEEP = "sleep"
    FOCUS = "focus"
    RELAXATION = "relaxation"
    MEDITATION = "meditation"
    PERFORMANCE = "performance"
    EXPLORATION = "exploration"


GOAL_PRESETS: dict[UserGoal, str] = {
    UserGoal.SLEEP: "sleep_induction",
    UserGoal.FOCUS: "focus_attention",
    UserGoal.RELAXATION: "deep_relaxation",
    UserGoal.MEDITATION: "theta_meditation",
    UserGoal.PERFORMANCE: "gamma_40hz",
    UserGoal.EXPLORATION: "instant_calm",
}

#: The caution for a declared pregnancy: entrainment has little safety data there, as the
#: research parameters and the clinical protocols also say.
PREGNANCY_CAUTION = "Limited safety data in pregnancy; consult provider before using entrainment"

CONTRAINDICATIONS = [
    "epilepsy",
    "heart_condition",
    "pregnant",
    "psychiatric_medication",
]


@dataclass
class OnboardingProfile:
    user_id: str
    goals: list[UserGoal] = field(default_factory=list)
    experience: ExperienceLevel = ExperienceLevel.BEGINNER
    contraindications: list[str] = field(default_factory=list)
    uses_headphones: bool = True
    accepts_terms: bool = False
    age: int | None = None


@dataclass
class OnboardingResult:
    completed: bool
    recommended_preset: str
    warnings: list[str]
    profile: OnboardingProfile


def process_onboarding(profile: OnboardingProfile) -> OnboardingResult:
    warnings = []
    if not profile.accepts_terms:
        return OnboardingResult(False, "", ["Must accept terms"], profile)

    for c in profile.contraindications:
        if c == "epilepsy":
            warnings.append("Avoid photic/visual stimulation protocols")
        elif c == "heart_condition":
            warnings.append("Monitor heart rate during sessions")
        elif c == "psychiatric_medication":
            warnings.append("Consult provider before using entrainment")
        elif c == "pregnant":
            warnings.append(PREGNANCY_CAUTION)

    primary_goal = profile.goals[0] if profile.goals else UserGoal.RELAXATION
    preset = GOAL_PRESETS.get(primary_goal, "instant_calm")

    if "epilepsy" in profile.contraindications and preset == "gamma_40hz":
        preset = "deep_relaxation"
        warnings.append("Gamma protocol replaced due to epilepsy risk")

    return OnboardingResult(True, preset, warnings, profile)
