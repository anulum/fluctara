# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Progress
"""REST endpoints for a progress overview: rewards, analytics and the level.

This router keeps the progress slice separate from the rewards and analytics routers
while assembling its payload from the same stores, which are imported on first use.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.rewards.achievements import achievement_catalogue, achievements_for_account
from fluctara.rewards.levels import LEVEL_XP, MAX_LEVEL

if TYPE_CHECKING:
    from fluctara.analytics.orm_session_analytics import ORMSessionAnalytics
    from fluctara.rewards.store import RewardsStore


router = APIRouter(prefix="/api/v1/progress", tags=["progress"])


def _rewards_store(db: Session = Depends(get_db)) -> RewardsStore:
    """Return the rewards store bound to the request's database session."""
    from fluctara.rewards.store import RewardsStore

    return RewardsStore(db=db)


def _analytics_engine(db: Session = Depends(get_db)) -> ORMSessionAnalytics:
    """Return the session analytics store bound to the request's database session."""
    from fluctara.analytics.orm_session_analytics import ORMSessionAnalytics

    return ORMSessionAnalytics(db=db)


@router.get("/summary")
def get_summary(
    user_id: str = Depends(get_current_user_id),
    rewards: RewardsStore = Depends(_rewards_store),
    analytics: ORMSessionAnalytics = Depends(_analytics_engine),
) -> Any:
    """Return the caller's rewards progress, analytics metrics and goals."""
    progress = rewards.progress(user_id)
    return {
        "user_id": user_id,
        "progress": progress,
        "metrics": analytics.get_metrics(user_id),
        "goals": analytics.get_goals(user_id),
        "achievements_count": len(progress["achievements"]),
    }


@router.get("/achievements")
def get_achievements(
    user_id: str = Depends(get_current_user_id),
    rewards: RewardsStore = Depends(_rewards_store),
) -> Any:
    """Return the achievements the caller earned and the visible catalogue."""
    earned_ids = rewards.progress(user_id)["achievements"]
    return {
        "user_id": user_id,
        "earned": [a for a in achievements_for_account(earned_ids) if a["earned"]],
        "available": achievement_catalogue(),
    }


@router.get("/level")
def get_level(
    user_id: str = Depends(get_current_user_id),
    rewards: RewardsStore = Depends(_rewards_store),
) -> Any:
    """Return the caller's level, XP, XP still needed for the next level and streaks.

    ``xp_to_next_level`` is 0 at the top level.
    """
    progress = rewards.progress(user_id)
    level = progress["level"]
    xp_to_next_level = LEVEL_XP[level] - progress["xp"] if level < MAX_LEVEL else 0
    return {
        "user_id": user_id,
        "level": level,
        "xp": progress["xp"],
        "xp_to_next_level": xp_to_next_level,
        "streak_days": progress["streak_days"],
        "streak_best": progress["streak_best"],
    }
