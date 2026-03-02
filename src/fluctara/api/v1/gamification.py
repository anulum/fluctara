# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for Gamification System (Phase 33)."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from fluctara.api.v1.auth import _extract_user_id
from fluctara.gamification.engine import (
    LEVEL_XP,
    AchievementCategory,
    AchievementRarity,
    GamificationEngine,
    SkillTree,
)


def _require_auth(request: Request) -> str:
    return _extract_user_id(request)


router = APIRouter(
    prefix="/api/v1/gamification",
    tags=["gamification"],
    dependencies=[Depends(_require_auth)],
)

_engine: GamificationEngine | None = None


def _lazy() -> GamificationEngine:
    global _engine
    if _engine is None:
        _engine = GamificationEngine()
    return _engine


class AddXPRequest(BaseModel):
    user_id: str = "default"
    amount: int = Field(50, ge=1)


class AddCoinsRequest(BaseModel):
    user_id: str = "default"
    amount: int = Field(10, ge=1)


class StreakUpdateRequest(BaseModel):
    user_id: str = "default"


class CheckAchievementsRequest(BaseModel):
    user_id: str = "default"
    stats: dict = Field(default_factory=dict)


class UnlockNodeRequest(BaseModel):
    user_id: str = "default"
    node_id: str


class CreateChallengeRequest(BaseModel):
    name: str
    description: str = ""
    type: str = "weekly"
    goal: dict = Field(default_factory=dict)
    xp_reward: int = Field(100, ge=0)
    coin_reward: int = Field(20, ge=0)
    badge_reward: str | None = None
    start_time: str | None = None
    end_time: str | None = None


class JoinChallengeRequest(BaseModel):
    user_id: str = "default"


class ChallengeProgressRequest(BaseModel):
    user_id: str = "default"
    value: float


class LeaderboardUpdateRequest(BaseModel):
    user_id: str = "default"
    score_type: str = "total_xp"
    value: float


class AddFriendRequest(BaseModel):
    friend_id: str


class PurchaseRequest(BaseModel):
    user_id: str = "default"
    user_coins: int = Field(0, ge=0)


class RedeemRequest(BaseModel):
    user_id: str = "default"


# --- XP / Coins / Streak ---


@router.post("/xp/add")
def add_xp(req: AddXPRequest):
    return _lazy().progression.add_xp(req.user_id, req.amount)


@router.post("/coins/add")
def add_coins(req: AddCoinsRequest):
    return _lazy().progression.add_coins(req.user_id, req.amount)


@router.post("/streak/update")
def update_streak(req: StreakUpdateRequest):
    return _lazy().progression.update_streak(req.user_id)


@router.get("/progress/{user_id}")
def get_progress(user_id: str):
    return asdict(_lazy().progression.get_progress(user_id))


@router.get("/levels")
def get_levels():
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
def check_achievements(req: CheckAchievementsRequest):
    return {"earned": _lazy().achievements.check_achievements(req.user_id, req.stats)}


@router.get("/achievements/user/{user_id}")
def get_user_achievements(user_id: str):
    progress = _lazy().progression.get_progress(user_id)
    return {"achievements": _lazy().achievements.get_user_achievements(user_id, progress)}


@router.get("/achievements/all")
def get_all_achievements(include_hidden: bool = False):
    return {"achievements": _lazy().achievements.get_all(include_hidden)}


@router.get("/achievements/categories")
def get_achievement_categories():
    return {"categories": [{"id": c.value, "name": c.name} for c in AchievementCategory]}


@router.get("/achievements/rarities")
def get_achievement_rarities():
    return {"rarities": [{"id": r.value, "name": r.name} for r in AchievementRarity]}


# --- Skill Trees ---


@router.get("/skill-trees")
def list_skill_trees():
    return {"trees": [{"id": t.value, "name": t.name} for t in SkillTree]}


@router.get("/skill-trees/{tree}")
def get_skill_tree(tree: str, user_id: str = "default"):
    progress = _lazy().progression.get_progress(user_id)
    nodes = _lazy().skill_trees.get_tree(tree, progress.skill_nodes_unlocked)
    if not nodes:
        raise HTTPException(404, f"Skill tree '{tree}' not found")
    return {"tree": tree, "nodes": nodes}


@router.post("/skill-trees/unlock")
def unlock_skill_node(req: UnlockNodeRequest):
    progress = _lazy().progression.get_progress(req.user_id)
    try:
        return _lazy().skill_trees.unlock_node(req.user_id, req.node_id, progress)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None


# --- Challenges ---


@router.post("/challenges/create")
def create_challenge(req: CreateChallengeRequest):
    return _lazy().challenges.create_challenge(req.model_dump(exclude_none=True))


@router.post("/challenges/{challenge_id}/join")
def join_challenge(challenge_id: str, req: JoinChallengeRequest):
    try:
        return _lazy().challenges.join(challenge_id, req.user_id)
    except KeyError:
        raise HTTPException(404, "Challenge not found") from None


@router.post("/challenges/{challenge_id}/progress")
def update_challenge_progress(challenge_id: str, req: ChallengeProgressRequest):
    try:
        return _lazy().challenges.update_progress(challenge_id, req.user_id, req.value)
    except KeyError:
        raise HTTPException(404, "Challenge not found") from None


@router.get("/challenges/active")
def list_active_challenges():
    return {"challenges": _lazy().challenges.list_active()}


@router.get("/challenges/templates")
def get_challenge_templates():
    return {"templates": _lazy().challenges.list_active()}


@router.get("/challenges/{challenge_id}")
def get_challenge(challenge_id: str):
    try:
        return _lazy().challenges.get(challenge_id)
    except KeyError:
        raise HTTPException(404, "Challenge not found") from None


# --- Leaderboard ---


@router.post("/leaderboard/update")
def update_leaderboard(req: LeaderboardUpdateRequest):
    return _lazy().leaderboard.update(req.user_id, req.score_type, req.value)


@router.get("/leaderboard/global")
def get_global_leaderboard(limit: int = 50, offset: int = 0):
    return {"leaderboard": _lazy().leaderboard.get_global(limit, offset)}


@router.post("/leaderboard/friends/{user_id}")
def add_friend(user_id: str, req: AddFriendRequest):
    return _lazy().leaderboard.add_friend(user_id, req.friend_id)


@router.get("/leaderboard/friends/{user_id}")
def get_friends_leaderboard(user_id: str):
    return {"leaderboard": _lazy().leaderboard.get_friends(user_id)}


# --- Rewards ---


@router.get("/rewards/unlockables")
def get_unlockables(user_id: str = "default"):
    progress = _lazy().progression.get_progress(user_id)
    return {"unlockables": _lazy().rewards.get_unlockables(progress.skill_nodes_unlocked)}


@router.post("/rewards/purchase/{unlock_id}")
def purchase_reward(unlock_id: str, req: PurchaseRequest):
    try:
        return _lazy().rewards.purchase(req.user_id, unlock_id, req.user_coins)
    except KeyError:
        raise HTTPException(404, "Reward not found") from None


@router.get("/rewards/partners")
def get_partner_rewards():
    return {"rewards": _lazy().rewards.get_partner_rewards()}


@router.post("/rewards/redeem/{reward_id}")
def redeem_reward(reward_id: str, req: RedeemRequest):
    return _lazy().rewards.redeem(req.user_id, reward_id)


# --- Summary ---


@router.get("/summary/{user_id}")
def get_summary(user_id: str):
    return _lazy().get_summary(user_id)
