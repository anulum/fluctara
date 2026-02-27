# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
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

    primary_goal = profile.goals[0] if profile.goals else UserGoal.RELAXATION
    preset = GOAL_PRESETS.get(primary_goal, "instant_calm")

    if "epilepsy" in profile.contraindications and preset == "gamma_40hz":
        preset = "deep_relaxation"
        warnings.append("Gamma protocol replaced due to epilepsy risk")

    return OnboardingResult(True, preset, warnings, profile)
