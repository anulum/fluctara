# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Gamification
"""REST endpoints for Gamification System — ORM-backed."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.auth import _extract_user_id
from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.gamification.orm_store import ORMGamificationStore
from fluctara.gamification.suite import (
    LEVEL_XP,
    AchievementCategory,
    AchievementRarity,
    SkillTree,
)


def _require_auth(request: Request) -> str:
    return _extract_user_id(request)


router = APIRouter(
    prefix="/api/v1/gamification",
    tags=["gamification"],
    dependencies=[Depends(_require_auth)],
)


def _engine(
    db: Session = Depends(get_db),
) -> ORMGamificationStore:
    return ORMGamificationStore(db=db)


class AddXPRequest(BaseModel):
    amount: int = Field(50, ge=1)


class AddCoinsRequest(BaseModel):
    amount: int = Field(10, ge=1)


class StreakUpdateRequest(BaseModel):
    pass


class CheckAchievementsRequest(BaseModel):
    stats: dict[str, Any] = Field(default_factory=dict)


class UnlockNodeRequest(BaseModel):
    node_id: str


class CreateChallengeRequest(BaseModel):
    name: str
    description: str = ""
    type: str = "weekly"
    goal: dict[str, Any] = Field(default_factory=dict)
    xp_reward: int = Field(100, ge=0)
    coin_reward: int = Field(20, ge=0)
    badge_reward: str | None = None
    start_time: str | None = None
    end_time: str | None = None


class JoinChallengeRequest(BaseModel):
    pass


class ChallengeProgressRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    value: float


class LeaderboardUpdateRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    score_type: str = "total_xp"
    value: float


class AddFriendRequest(BaseModel):
    friend_id: str


class PurchaseRequest(BaseModel):
    user_coins: int = Field(0, ge=0)


class RedeemRequest(BaseModel):
    pass


# --- XP / Coins / Streak ---


@router.post("/xp/add")
def add_xp(
    req: AddXPRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    return eng.add_xp(user_id, req.amount)


@router.post("/coins/add")
def add_coins(
    req: AddCoinsRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    return eng.add_coins(user_id, req.amount)


@router.post("/streak/update")
def update_streak(
    req: StreakUpdateRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    return eng.update_streak(user_id)


@router.get("/progress")
def get_progress(
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    return eng.get_progress(user_id)


@router.get("/levels")
def get_levels() -> Any:
    return {
        "levels": [
            {
                "level": i + 1,
                "xp_required": xp,
                "xp_to_next": LEVEL_XP[i + 1] if i + 1 < len(LEVEL_XP) else None,
            }
            for i, xp in enumerate(LEVEL_XP)
        ]
    }


# --- Achievements ---


@router.post("/achievements/check")
def check_achievements(
    req: CheckAchievementsRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    return {"earned": eng.check_achievements(user_id, req.stats)}


@router.get("/achievements/user")
def get_user_achievements(
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    progress = eng.get_progress(user_id)
    return {"achievements": eng.get_user_achievements(user_id, progress)}


@router.get("/achievements/all")
def get_all_achievements(
    include_hidden: bool = False,
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    return {"achievements": eng.get_all_achievements(include_hidden)}


@router.get("/achievements/categories")
def get_achievement_categories() -> Any:
    return {"categories": [{"id": c.value, "name": c.name} for c in AchievementCategory]}


@router.get("/achievements/rarities")
def get_achievement_rarities() -> Any:
    return {"rarities": [{"id": r.value, "name": r.name} for r in AchievementRarity]}


# --- Skill Trees ---


@router.get("/skill-trees")
def list_skill_trees() -> Any:
    return {"trees": [{"id": t.value, "name": t.name} for t in SkillTree]}


@router.get("/skill-trees/{tree}")
def get_skill_tree(
    tree: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    progress = eng.get_progress(user_id)
    nodes = eng.get_tree(tree, progress.get("skill_nodes_unlocked", []))
    if nodes is None:
        raise HTTPException(404, f"Skill tree '{tree}' not found")
    return {"tree": tree, "nodes": nodes}


@router.post("/skill-trees/unlock")
def unlock_skill_node(
    req: UnlockNodeRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    progress = eng.get_progress(user_id)
    try:
        return eng.unlock_node(user_id, req.node_id, progress)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None


# --- Challenges ---


@router.post("/challenges/create")
def create_challenge(
    req: CreateChallengeRequest,
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    return eng.create_challenge(req.model_dump(exclude_none=True))


@router.post("/challenges/{challenge_id}/join")
def join_challenge(
    challenge_id: str,
    req: JoinChallengeRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    try:
        return eng.join_challenge(challenge_id, user_id)
    except KeyError:
        raise HTTPException(404, "Challenge not found") from None


@router.post("/challenges/{challenge_id}/progress")
def update_challenge_progress(
    challenge_id: str,
    req: ChallengeProgressRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    try:
        return eng.update_challenge_progress(challenge_id, user_id, req.value)
    except KeyError:
        raise HTTPException(404, "Challenge not found") from None


@router.get("/challenges/active")
def list_active_challenges(
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    return {"challenges": eng.list_active_challenges()}


@router.get("/challenges/templates")
def get_challenge_templates(
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    return {"templates": eng.list_active_challenges()}


@router.get("/challenges/{challenge_id}")
def get_challenge(
    challenge_id: str,
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    try:
        return eng.get_challenge(challenge_id)
    except KeyError:
        raise HTTPException(404, "Challenge not found") from None


# --- Leaderboard ---


@router.post("/leaderboard/update")
def update_leaderboard(
    req: LeaderboardUpdateRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    return eng.update_leaderboard(user_id, req.score_type, req.value)


@router.get("/leaderboard/global")
def get_global_leaderboard(
    limit: int = 50,
    offset: int = 0,
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    return {"leaderboard": eng.get_global_leaderboard(limit, offset)}


@router.post("/leaderboard/friends")
def add_friend(
    req: AddFriendRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:

    return eng.add_friend(user_id, req.friend_id)


@router.get("/leaderboard/friends")
def get_friends_leaderboard(
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    return {"leaderboard": eng.get_friends_leaderboard(user_id)}


# --- Rewards ---


@router.get("/rewards/unlockables")
def get_unlockables(
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    progress = eng.get_progress(user_id)
    return {"unlockables": eng.get_unlockables(progress.get("skill_nodes_unlocked", []))}


@router.post("/rewards/purchase/{unlock_id}")
def purchase_reward(
    unlock_id: str,
    req: PurchaseRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    try:
        return eng.purchase(user_id, unlock_id, req.user_coins)
    except KeyError:
        raise HTTPException(404, "Reward not found") from None


@router.get("/rewards/partners")
def get_partner_rewards(
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    return {"rewards": eng.get_partner_rewards()}


@router.post("/rewards/redeem/{reward_id}")
def redeem_reward(
    reward_id: str,
    req: RedeemRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    return eng.redeem(user_id, reward_id)


# --- Summary ---


@router.get("/summary")
def get_summary(
    user_id: str = Depends(get_current_user_id),
    eng: ORMGamificationStore = Depends(_engine),
) -> Any:
    return eng.get_summary(user_id)
