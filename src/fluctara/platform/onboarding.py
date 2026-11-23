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
    """The user's stated experience with entrainment."""

    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"


class UserGoal(StrEnum):
    """A goal the user picks; the first one chooses the recommended preset."""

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

#: The caution for a cardiac pacemaker or implanted defibrillator: absolute contraindication
#: matching :data:`fluctara.personalization.research_params.ABSOLUTE_CONTRAINDICATIONS`.
PACEMAKER_CAUTION = (
    "Cardiac pacemaker or implanted defibrillator: absolute contraindication — "
    "consult cardiologist before using entrainment"
)

CONTRAINDICATIONS = [
    "epilepsy",
    "heart_condition",
    "pacemaker",
    "pregnant",
    "psychiatric_medication",
]


@dataclass
class OnboardingProfile:
    """What the user answers at onboarding: goals, experience, contraindications, terms, age."""

    user_id: str
    goals: list[UserGoal] = field(default_factory=list)
    experience: ExperienceLevel = ExperienceLevel.BEGINNER
    contraindications: list[str] = field(default_factory=list)
    uses_headphones: bool = True
    accepts_terms: bool = False
    age: int | None = None


@dataclass
class OnboardingResult:
    """Whether onboarding completed, the recommended preset and the cautions raised."""

    completed: bool
    recommended_preset: str
    warnings: list[str]
    profile: OnboardingProfile


def process_onboarding(profile: OnboardingProfile) -> OnboardingResult:
    """Recommend a preset from the first goal and raise cautions for the contraindications.

    Without accepted terms onboarding does not complete. Without a goal the relaxation preset
    is recommended. Each known contraindication raises a caution once (``pregnant`` the
    :data:`PREGNANCY_CAUTION`, ``pacemaker`` the :data:`PACEMAKER_CAUTION`), a declared
    pacemaker withholds any automated preset recommendation (``""``), and epilepsy swaps the
    40 Hz gamma preset (the performance goal's) for deep relaxation.
    """
    warnings: list[str] = []
    if not profile.accepts_terms:
        return OnboardingResult(False, "", ["Must accept terms"], profile)

    seen_contraindications = tuple(dict.fromkeys(profile.contraindications))
    for c in seen_contraindications:
        if c == "epilepsy":
            warnings.append("Avoid photic/visual stimulation protocols")
        elif c == "heart_condition":
            warnings.append("Monitor heart rate during sessions")
        elif c == "pacemaker":
            warnings.append(PACEMAKER_CAUTION)
        elif c == "psychiatric_medication":
            warnings.append("Consult provider before using entrainment")
        elif c == "pregnant":
            warnings.append(PREGNANCY_CAUTION)

    primary_goal = profile.goals[0] if profile.goals else UserGoal.RELAXATION
    preset = GOAL_PRESETS.get(primary_goal, "instant_calm")

    if "pacemaker" in seen_contraindications:
        preset = ""
    elif "epilepsy" in seen_contraindications and preset == "gamma_40hz":
        preset = "deep_relaxation"
        warnings.append("Gamma protocol replaced due to epilepsy risk")

    return OnboardingResult(True, preset, warnings, profile)
