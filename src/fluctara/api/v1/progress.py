# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Progress
"""REST endpoints for progress overview and achievements.

This compatibility router keeps the progress slice separate from the
gamification and analytics routers while still assembling its payload
from those existing engines.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db

if TYPE_CHECKING:
    from fluctara.analytics.orm_session_analytics import ORMSessionAnalytics
    from fluctara.gamification.orm_engine import ORMGamificationEngine


router = APIRouter(prefix="/api/v1/progress", tags=["progress"])


def _gamification_engine(db: Session = Depends(get_db)) -> ORMGamificationEngine:
    from fluctara.gamification.orm_engine import ORMGamificationEngine

    return ORMGamificationEngine(db=db)


def _analytics_engine(db: Session = Depends(get_db)) -> ORMSessionAnalytics:
    from fluctara.analytics.orm_session_analytics import ORMSessionAnalytics

    return ORMSessionAnalytics(db=db)


@router.get("/summary")
def get_summary(
    user_id: str = Depends(get_current_user_id),
    gamification: ORMGamificationEngine = Depends(_gamification_engine),
    analytics: ORMSessionAnalytics = Depends(_analytics_engine),
) -> Any:
    progress = gamification.get_progress(user_id)
    achievements = gamification.get_user_achievements(user_id, progress)
    return {
        "user_id": user_id,
        "progress": progress,
        "metrics": analytics.get_metrics(user_id),
        "goals": analytics.get_goals(user_id),
        "achievements_count": len(achievements),
    }


@router.get("/achievements")
def get_achievements(
    user_id: str = Depends(get_current_user_id),
    gamification: ORMGamificationEngine = Depends(_gamification_engine),
) -> Any:
    progress = gamification.get_progress(user_id)
    return {
        "user_id": user_id,
        "earned": gamification.get_user_achievements(user_id, progress),
        "available": gamification.get_all_achievements(),
    }


@router.get("/level")
def get_level(
    user_id: str = Depends(get_current_user_id),
    gamification: ORMGamificationEngine = Depends(_gamification_engine),
) -> Any:
    progress = gamification.get_progress(user_id)
    xp = int(progress.get("xp", 0))
    level = int(progress.get("level", 1))
    xp_to_next_level = 1000 - (xp % 1000)
    if xp_to_next_level == 1000 and xp > 0:
        xp_to_next_level = 0
    return {
        "user_id": user_id,
        "level": level,
        "xp": xp,
        "xp_to_next_level": xp_to_next_level,
        "streak_days": int(progress.get("streak_days", 0)),
        "streak_best": int(progress.get("streak_best", 0)),
    }
