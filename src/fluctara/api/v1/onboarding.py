# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Onboarding
"""REST endpoints for user onboarding flow."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.platform.onboarding import (
    CONTRAINDICATIONS,
    GOAL_PRESETS,
    ExperienceLevel,
    OnboardingProfile,
    UserGoal,
)
from fluctara.platform.orm_identity import ensure_orm_user
from fluctara.platform.orm_onboarding import process_and_persist_onboarding

router = APIRouter(prefix="/api/v1/onboarding", tags=["onboarding"])


class OnboardingRequest(BaseModel):
    goals: list[str] = []
    experience: str = "beginner"
    contraindications: list[str] = []
    uses_headphones: bool = True
    accepts_terms: bool = False
    age: int | None = None


@router.post("/process")
def process(
    req: OnboardingRequest,
    db: Session = Depends(get_db),
    uid: str = Depends(get_current_user_id),
) -> Any:
    # Anchor the auth-store user in the ORM database so the profile's foreign key
    # resolves (credentials stay in the separate auth store).
    ensure_orm_user(db, uid)
    profile = OnboardingProfile(
        user_id=uid,
        goals=[UserGoal(g) for g in req.goals if g in {goal.value for goal in UserGoal}],
        experience=ExperienceLevel(req.experience),
        contraindications=req.contraindications,
        uses_headphones=req.uses_headphones,
        accepts_terms=req.accepts_terms,
        age=req.age,
    )
    result = process_and_persist_onboarding(profile, db)
    return asdict(result)


@router.get("/goals")
def available_goals() -> Any:
    return {"goals": {g.value: GOAL_PRESETS[g] for g in UserGoal}}


@router.get("/contraindications")
def known_contraindications() -> Any:
    return {"contraindications": CONTRAINDICATIONS}


@router.get("/experience-levels")
def experience_levels() -> Any:
    return {"levels": [e.value for e in ExperienceLevel]}
