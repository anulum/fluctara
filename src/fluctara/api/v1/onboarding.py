# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for user onboarding flow."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter
from pydantic import BaseModel

from fluctara.platform.onboarding import (
    CONTRAINDICATIONS,
    GOAL_PRESETS,
    ExperienceLevel,
    OnboardingProfile,
    UserGoal,
    process_onboarding,
)

router = APIRouter(prefix="/api/v1/onboarding", tags=["onboarding"])


class OnboardingRequest(BaseModel):
    user_id: str
    goals: list[str] = []
    experience: str = "beginner"
    contraindications: list[str] = []
    uses_headphones: bool = True
    accepts_terms: bool = False
    age: int | None = None


@router.post("/process")
def process(req: OnboardingRequest):
    profile = OnboardingProfile(
        user_id=req.user_id,
        goals=[UserGoal(g) for g in req.goals if g in UserGoal.__members__.values()],
        experience=ExperienceLevel(req.experience),
        contraindications=req.contraindications,
        uses_headphones=req.uses_headphones,
        accepts_terms=req.accepts_terms,
        age=req.age,
    )
    result = process_onboarding(profile)
    return asdict(result)


@router.get("/goals")
def available_goals():
    return {"goals": {g.value: GOAL_PRESETS[g] for g in UserGoal}}


@router.get("/contraindications")
def known_contraindications():
    return {"contraindications": CONTRAINDICATIONS}


@router.get("/experience-levels")
def experience_levels():
    return {"levels": [e.value for e in ExperienceLevel]}
