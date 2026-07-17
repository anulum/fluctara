# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 33 Gamification Standalone Compatibility (Batch E Phase 3)
"""Standalone-compatible /api/v3/gamification/* routes.

Mirrors the contract surface of CCW Standalone Phase 33 gamification
system — XP/coin progression, level requirements, achievements,
skill trees, challenges, leaderboards, and partner rewards.

**Authorisation (lead first):**
Every per-user route carries the target ``user_id`` in its body, path or
query for standalone wire-compatibility, but this surface runs behind the
multi-user ``AuthMiddleware`` (it is not exempt), so the authenticated
caller is authoritative. A request may only read or mutate the caller's
own account: a client-supplied ``user_id`` must equal the caller's id or
the request is refused with 403 (the existence of the named account is
neither confirmed nor denied). Shared community surfaces stay open by
contract — the global leaderboard, challenge objects (their participant
rosters included) and the static catalogues. Friendship is symmetric and
auto-accepted (a stub limitation: there is no request/accept handshake, so
befriending writes a reverse edge into the target's friend set without its
consent), but the acting ``user_id`` is still bound to the caller.

**Caveats (lead first):**
- Closed-form stub only — there is NO real progression engine, NO
  social graph, NO challenge scoring backend, NO real reward
  inventory. Achievements are matched against a 6-rule heuristic.
- All state is in-memory and process-local. Restart wipes user
  progress, achievements, challenges, leaderboards, and friend
  edges.
- Skill tree unlocks check XP and prerequisite chain only — NO
  XP cost rebate, NO catalogue traversal beyond the seeded nodes.
- Leaderboards are sorted in-memory; pagination is correct but
  there is NO sharding or caching.
- Partner rewards / unlockables manipulate a per-user wellness coin
  balance held in the progression record — NO transactional
  guarantees, NO ledger.
- Tests verify SHAPE only — they do NOT verify game-balance,
  long-term progression curves, or anti-cheat properties.

**Contract-locked American spellings (do NOT rename):**
- The `/achievements/rarities` route returns each rarity with a
  `"color"` field (American spelling). This is part of the
  standalone wire contract.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v3/gamification", tags=["gamification"])


def _require_self(claimed: str, caller: str) -> None:
    """Bind a client-supplied ``user_id`` to the authenticated caller.

    The standalone wire carries the target ``user_id`` in the request body,
    path or query. Behind the multi-user ``AuthMiddleware`` the authenticated
    principal is authoritative, so a caller may only read or mutate its own
    gamification account; a request naming another account is refused with 403
    (the existence of that account is neither confirmed nor denied).
    """
    if claimed != caller:
        raise HTTPException(403, "Forbidden")


def _client_int(value: Any, label: str) -> int:
    """Coerce a client-supplied value to int, answering 400 on a bad value.

    ``progress_data`` and ``custom_goal`` are ``dict[str, Any]``, so their values
    are not coerced by Pydantic; a non-numeric value used to reach ``int(...)``
    unguarded and surface as a 500. ``int(float("inf"))`` raises
    ``OverflowError``, not ``ValueError`` — a JSON ``Infinity`` used to escape
    the guard and surface as a 500.
    """
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(400, f"{label} must be an integer") from exc


# -----------------------------------------------------------------------------
# Enums
# -----------------------------------------------------------------------------


class SkillTree(StrEnum):
    FOCUS = "focus"
    CALM = "calm"
    SLEEP = "sleep"
    ENERGY = "energy"
    CREATIVITY = "creativity"
    RESILIENCE = "resilience"


class ChallengeType(StrEnum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    COMMUNITY = "community"
    CORPORATE = "corporate"
    SEASONAL = "seasonal"


class AchievementCategory(StrEnum):
    PROGRESS = "progress"
    STREAK = "streak"
    EXPLORATION = "exploration"
    SOCIAL = "social"
    MASTERY = "mastery"


class AchievementRarity(StrEnum):
    COMMON = "common"
    UNCOMMON = "uncommon"
    RARE = "rare"
    EPIC = "epic"
    LEGENDARY = "legendary"


# -----------------------------------------------------------------------------
# Static catalogues
# -----------------------------------------------------------------------------


_LEVEL_XP_REQUIREMENTS: list[int] = [
    0,
    100,
    250,
    500,
    1000,
    2000,
    3500,
    5500,
    8000,
    11000,
    15000,
    20000,
    26000,
    33000,
    41000,
    50000,
    60000,
    71000,
    83000,
    96000,
    110000,
]


# Contract-locked: standalone returns the rarity colour as the "color"
# JSON key (American spelling). The route surface MUST use "color" — do
# NOT rename to "colour".
_RARITY_COLORS: dict[str, str] = {
    "common": "#9CA3AF",
    "uncommon": "#10B981",
    "rare": "#3B82F6",
    "epic": "#8B5CF6",
    "legendary": "#F59E0B",
}


_ACHIEVEMENTS_CATALOGUE: list[dict[str, Any]] = [
    {
        "id": "first_session",
        "name": "First Session",
        "description": "Complete your first session",
        "category": AchievementCategory.PROGRESS.value,
        "rarity": AchievementRarity.COMMON.value,
        "icon": "🌱",
        "xp_reward": 50,
        "coin_reward": 10,
        "hidden": False,
        "rule": {"sessions": 1},
    },
    {
        "id": "ten_sessions",
        "name": "Consistent",
        "description": "Complete ten sessions",
        "category": AchievementCategory.PROGRESS.value,
        "rarity": AchievementRarity.UNCOMMON.value,
        "icon": "🌿",
        "xp_reward": 150,
        "coin_reward": 30,
        "hidden": False,
        "rule": {"sessions": 10},
    },
    {
        "id": "seven_day_streak",
        "name": "Week Warrior",
        "description": "Maintain a 7-day streak",
        "category": AchievementCategory.STREAK.value,
        "rarity": AchievementRarity.RARE.value,
        "icon": "🔥",
        "xp_reward": 250,
        "coin_reward": 75,
        "hidden": False,
        "rule": {"streak_days": 7},
    },
    {
        "id": "thirty_day_streak",
        "name": "Month of Mastery",
        "description": "Maintain a 30-day streak",
        "category": AchievementCategory.STREAK.value,
        "rarity": AchievementRarity.EPIC.value,
        "icon": "🏆",
        "xp_reward": 750,
        "coin_reward": 250,
        "hidden": False,
        "rule": {"streak_days": 30},
    },
    {
        "id": "explorer",
        "name": "Explorer",
        "description": "Try sessions from three different families",
        "category": AchievementCategory.EXPLORATION.value,
        "rarity": AchievementRarity.UNCOMMON.value,
        "icon": "🧭",
        "xp_reward": 100,
        "coin_reward": 25,
        "hidden": False,
        "rule": {"distinct_families": 3},
    },
    {
        "id": "secret_master",
        "name": "Hidden Sage",
        "description": "Discover the hidden master achievement",
        "category": AchievementCategory.MASTERY.value,
        "rarity": AchievementRarity.LEGENDARY.value,
        "icon": "✨",
        "xp_reward": 2000,
        "coin_reward": 500,
        "hidden": True,
        "rule": {"sessions": 100, "streak_days": 30},
    },
]


_SKILL_TREE_NODES: dict[str, list[dict[str, Any]]] = {
    "focus": [
        {
            "id": "focus_root",
            "name": "Focus Foundations",
            "tier": 1,
            "xp_cost": 100,
            "prerequisites": [],
        },
        {
            "id": "focus_pomodoro",
            "name": "Pomodoro Technique",
            "tier": 2,
            "xp_cost": 250,
            "prerequisites": ["focus_root"],
        },
        {
            "id": "focus_flow",
            "name": "Flow State",
            "tier": 3,
            "xp_cost": 500,
            "prerequisites": ["focus_pomodoro"],
        },
    ],
    "calm": [
        {
            "id": "calm_root",
            "name": "Calm Foundations",
            "tier": 1,
            "xp_cost": 100,
            "prerequisites": [],
        },
        {
            "id": "calm_breath",
            "name": "Box Breathing",
            "tier": 2,
            "xp_cost": 250,
            "prerequisites": ["calm_root"],
        },
    ],
    "sleep": [
        {
            "id": "sleep_root",
            "name": "Sleep Hygiene",
            "tier": 1,
            "xp_cost": 100,
            "prerequisites": [],
        },
    ],
    "energy": [
        {
            "id": "energy_root",
            "name": "Energy Foundations",
            "tier": 1,
            "xp_cost": 100,
            "prerequisites": [],
        },
    ],
    "creativity": [
        {
            "id": "creativity_root",
            "name": "Creative Spark",
            "tier": 1,
            "xp_cost": 100,
            "prerequisites": [],
        },
    ],
    "resilience": [
        {
            "id": "resilience_root",
            "name": "Inner Resilience",
            "tier": 1,
            "xp_cost": 100,
            "prerequisites": [],
        },
    ],
}


_CHALLENGE_TEMPLATES: list[dict[str, Any]] = [
    {
        "name": "Daily Focus",
        "description": "Complete 2 focus sessions today",
        "type": ChallengeType.DAILY.value,
        "goal": {"sessions": 2, "family": "focus"},
        "xp_reward": 100,
        "coin_reward": 25,
        "default_duration_hours": 24,
    },
    {
        "name": "Weekly Calm",
        "description": "Complete 5 calm sessions this week",
        "type": ChallengeType.WEEKLY.value,
        "goal": {"sessions": 5, "family": "calm"},
        "xp_reward": 350,
        "coin_reward": 100,
        "default_duration_hours": 168,
    },
    {
        "name": "Monthly Master",
        "description": "Complete 30 sessions this month",
        "type": ChallengeType.MONTHLY.value,
        "goal": {"sessions": 30},
        "xp_reward": 1000,
        "coin_reward": 300,
        "default_duration_hours": 720,
    },
]


_UNLOCKABLES: list[dict[str, Any]] = [
    {
        "id": "theme_aurora",
        "name": "Aurora Theme",
        "category": "theme",
        "cost_coins": 100,
        "description": "A shimmering aurora visualisation theme.",
    },
    {
        "id": "ambient_ocean",
        "name": "Ocean Ambient",
        "category": "audio",
        "cost_coins": 150,
        "description": "Looping ocean ambient track.",
    },
    {
        "id": "preset_deep_work",
        "name": "Deep Work Preset",
        "category": "preset",
        "cost_coins": 200,
        "description": "A 90-minute deep work entrainment preset.",
    },
]


_PARTNER_REWARDS: list[dict[str, Any]] = [
    {
        "id": "partner_calm_app_25",
        "partner": "Calm App",
        "name": "25% off Calm",
        "cost_coins": 500,
        "description": "25% discount on a Calm subscription.",
    },
    {
        "id": "partner_oura_50",
        "partner": "Oura Ring",
        "name": "CHF 50 off Oura",
        "cost_coins": 1500,
        "description": "CHF 50 off any Oura Ring purchase.",
    },
]


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
_progress: dict[str, dict[str, Any]] = {}
_user_achievements: dict[str, list[dict[str, Any]]] = {}
_challenges: dict[str, dict[str, Any]] = {}
_leaderboard: dict[str, dict[str, Any]] = {}
_friends: dict[str, set[str]] = {}


def _now() -> datetime:
    return datetime.now(UTC)


def _now_iso() -> str:
    return _now().isoformat()


def _new_challenge_id() -> str:
    return f"chal_{uuid.uuid4().hex[:12]}"


def _ensure_progress(user_id: str) -> dict[str, Any]:
    record = _progress.get(user_id)
    if record is None:
        record = {
            "user_id": user_id,
            "total_xp": 0,
            "level": 1,
            "wellness_coins": 0,
            "current_streak": 0,
            "longest_streak": 0,
            "last_streak_iso": None,
            "skill_nodes_unlocked": [],
            "unlocked_content": [],
            "sources": {},
        }
        _progress[user_id] = record
    return record


def _level_for_xp(xp: int) -> int:
    level = 1
    for idx, requirement in enumerate(_LEVEL_XP_REQUIREMENTS):
        if xp >= requirement:
            level = idx + 1
    return level


def _xp_to_next_level(xp: int) -> int:
    level = _level_for_xp(xp)
    if level >= len(_LEVEL_XP_REQUIREMENTS):
        return 0
    return _LEVEL_XP_REQUIREMENTS[level] - xp


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class AddXPRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    amount: int = Field(..., ge=1)
    source: str = ""


class AddCoinsRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    amount: int = Field(..., ge=1)
    source: str = ""


class CheckAchievementsRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    stats: dict[str, Any]


class UnlockNodeRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    node_id: str = Field(..., min_length=1)


class CreateChallengeRequest(BaseModel):
    template_index: int = 0
    duration_hours: int = Field(24, ge=1, le=720)
    custom_goal: dict[str, Any] | None = None


class JoinChallengeRequest(BaseModel):
    user_id: str = Field(..., min_length=1)


class UpdateChallengeProgressRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    progress_data: dict[str, Any]


class UpdateLeaderboardRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    username: str = Field(..., min_length=1)
    score: int = Field(..., ge=0)
    level: int = Field(1, ge=1)


class AddFriendRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    friend_id: str = Field(..., min_length=1)


class PurchaseUnlockRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    unlock_id: str = Field(..., min_length=1)
    user_coins: int = Field(..., ge=0)


class RedeemRewardRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    reward_id: str = Field(..., min_length=1)
    user_coins: int = Field(..., ge=0)


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


@router.get("/status")
def get_gamification_status() -> dict[str, Any]:
    with _LOCK:
        return {
            "status": "operational",
            "phase": 33,
            "module": "gamification_system",
            "active_users": len(_progress),
            "active_challenges": sum(1 for c in _challenges.values() if c["status"] == "active"),
            "leaderboard_size": len(_leaderboard),
        }


# -----------------------------------------------------------------------------
# XP & progression
# -----------------------------------------------------------------------------


@router.post("/xp/add")
def add_xp(request: AddXPRequest, caller_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    _require_self(request.user_id, caller_id)
    with _LOCK:
        record = _ensure_progress(request.user_id)
        previous_level = record["level"]
        record["total_xp"] += request.amount
        record["level"] = _level_for_xp(record["total_xp"])
        record["sources"].setdefault(request.source or "unknown", 0)
        record["sources"][request.source or "unknown"] += request.amount
    return {
        "user_id": request.user_id,
        "added_xp": request.amount,
        "total_xp": record["total_xp"],
        "level": record["level"],
        "level_up": record["level"] > previous_level,
        "xp_to_next_level": _xp_to_next_level(record["total_xp"]),
    }


@router.post("/coins/add")
def add_coins(
    request: AddCoinsRequest, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    _require_self(request.user_id, caller_id)
    with _LOCK:
        record = _ensure_progress(request.user_id)
        record["wellness_coins"] += request.amount
    return {
        "user_id": request.user_id,
        "added_coins": request.amount,
        "total_coins": record["wellness_coins"],
    }


@router.post("/streak/update/{user_id}")
def update_streak(user_id: str, caller_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    _require_self(user_id, caller_id)
    with _LOCK:
        record = _ensure_progress(user_id)
        last_iso = record["last_streak_iso"]
        today = _now().date()
        if last_iso is None:
            record["current_streak"] = 1
        else:
            last_date = datetime.fromisoformat(last_iso).date()
            delta = (today - last_date).days
            if delta == 0:
                pass
            elif delta == 1:
                record["current_streak"] += 1
            else:
                record["current_streak"] = 1
        record["last_streak_iso"] = _now_iso()
        if record["current_streak"] > record["longest_streak"]:
            record["longest_streak"] = record["current_streak"]
    return {
        "user_id": user_id,
        "current_streak": record["current_streak"],
        "longest_streak": record["longest_streak"],
        "last_updated": record["last_streak_iso"],
    }


@router.get("/progress/{user_id}")
def get_user_progress(
    user_id: str, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    _require_self(user_id, caller_id)
    with _LOCK:
        record = _ensure_progress(user_id)
        return {**record, "xp_to_next_level": _xp_to_next_level(record["total_xp"])}


@router.get("/levels")
def get_level_requirements() -> dict[str, Any]:
    levels = []
    for i, xp in enumerate(_LEVEL_XP_REQUIREMENTS):
        previous = _LEVEL_XP_REQUIREMENTS[i - 1] if i > 0 else 0
        levels.append({"level": i + 1, "xp_required": xp, "xp_from_previous": xp - previous})
    return {"levels": levels, "max_level": len(_LEVEL_XP_REQUIREMENTS)}


# -----------------------------------------------------------------------------
# Achievements
# -----------------------------------------------------------------------------


def _achievement_matches(rule: dict[str, Any], stats: dict[str, Any]) -> bool:
    for key, threshold in rule.items():
        observed = stats.get(key, 0)
        if observed < threshold:
            return False
    return True


def _public_achievement(ach: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": ach["id"],
        "name": ach["name"],
        "description": ach["description"],
        "category": ach["category"],
        "rarity": ach["rarity"],
        "icon": ach["icon"],
        "xp_reward": ach["xp_reward"],
        "coin_reward": ach["coin_reward"],
        "hidden": ach["hidden"],
    }


@router.post("/achievements/check")
def check_achievements(
    request: CheckAchievementsRequest, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    _require_self(request.user_id, caller_id)
    with _LOCK:
        already = {a["id"] for a in _user_achievements.get(request.user_id, [])}
        earned: list[dict[str, Any]] = []
        for ach in _ACHIEVEMENTS_CATALOGUE:
            if ach["id"] in already:
                continue
            if _achievement_matches(ach["rule"], request.stats):
                earned.append(_public_achievement(ach))
                _user_achievements.setdefault(request.user_id, []).append(
                    {**ach, "earned_at": _now_iso()}
                )
    return {
        "user_id": request.user_id,
        "achievements_earned": earned,
        "count": len(earned),
        "total_xp_earned": sum(a["xp_reward"] for a in earned),
        "total_coins_earned": sum(a["coin_reward"] for a in earned),
    }


@router.get("/achievements/user/{user_id}")
def get_user_achievements(
    user_id: str, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    _require_self(user_id, caller_id)
    with _LOCK:
        records = list(_user_achievements.get(user_id, []))
    return {
        "user_id": user_id,
        "achievements": [{**_public_achievement(a), "earned_at": a["earned_at"]} for a in records],
        "total": len(records),
    }


@router.get("/achievements")
def list_all_achievements(include_hidden: bool = Query(False)) -> dict[str, Any]:
    items = [
        _public_achievement(a) for a in _ACHIEVEMENTS_CATALOGUE if include_hidden or not a["hidden"]
    ]
    return {
        "achievements": items,
        "total": len(items),
        "hidden_included": include_hidden,
    }


@router.get("/achievements/categories")
def list_achievement_categories() -> dict[str, Any]:
    return {
        "categories": [
            {"id": c.value, "name": c.name.replace("_", " ").title()} for c in AchievementCategory
        ]
    }


@router.get("/achievements/rarities")
def list_achievement_rarities() -> dict[str, Any]:
    return {
        "rarities": [
            {
                "id": r.value,
                "name": r.name.title(),
                "color": _RARITY_COLORS.get(r.value, "#9CA3AF"),
            }
            for r in AchievementRarity
        ]
    }


# -----------------------------------------------------------------------------
# Skill trees
# -----------------------------------------------------------------------------


@router.get("/skill-trees")
def list_skill_trees() -> dict[str, Any]:
    return {"skill_trees": [{"id": st.value, "name": st.name.title()} for st in SkillTree]}


@router.get("/skill-trees/{tree_id}")
def get_skill_tree(
    tree_id: str,
    user_id: str | None = Query(None),
    caller_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    if user_id:
        _require_self(user_id, caller_id)
    if tree_id not in _SKILL_TREE_NODES:
        raise HTTPException(404, f"Skill tree {tree_id} not found")
    user_unlocked: list[str] = []
    if user_id:
        with _LOCK:
            record = _ensure_progress(user_id)
            user_unlocked = list(record["skill_nodes_unlocked"])
    nodes = [
        {**node, "unlocked": node["id"] in user_unlocked} for node in _SKILL_TREE_NODES[tree_id]
    ]
    return {
        "tree_id": tree_id,
        "tree_name": tree_id.title(),
        "nodes": nodes,
        "total_nodes": len(nodes),
        "unlocked_nodes": sum(1 for n in nodes if n["unlocked"]),
    }


@router.post("/skill-trees/unlock")
def unlock_skill_node(
    request: UnlockNodeRequest, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    _require_self(request.user_id, caller_id)
    with _LOCK:
        record = _ensure_progress(request.user_id)
        target = None
        for nodes in _SKILL_TREE_NODES.values():
            for node in nodes:
                if node["id"] == request.node_id:
                    target = node
                    break
            if target is not None:
                break
        if target is None:
            raise HTTPException(400, f"Skill node {request.node_id} not found")
        if request.node_id in record["skill_nodes_unlocked"]:
            raise HTTPException(400, "Node already unlocked")
        for prereq in target["prerequisites"]:
            if prereq not in record["skill_nodes_unlocked"]:
                raise HTTPException(400, f"Missing prerequisite: {prereq}")
        if record["total_xp"] < target["xp_cost"]:
            raise HTTPException(400, "Insufficient XP")
        record["skill_nodes_unlocked"].append(request.node_id)
    return {
        "user_id": request.user_id,
        "node_id": request.node_id,
        "unlocked": True,
        "xp_cost": target["xp_cost"],
    }


# -----------------------------------------------------------------------------
# Challenges
# -----------------------------------------------------------------------------


@router.post("/challenges/create")
def create_challenge(request: CreateChallengeRequest) -> dict[str, Any]:
    if not 0 <= request.template_index < len(_CHALLENGE_TEMPLATES):
        raise HTTPException(400, "Invalid template index")
    if request.custom_goal is not None and "sessions" in request.custom_goal:
        # ``custom_goal`` is ``dict[str, Any]`` (not coerced by Pydantic); reject a
        # non-numeric ``sessions`` at the boundary so it cannot surface as a 500
        # later when ``update_challenge_progress`` reads ``goal["sessions"]``.
        _client_int(request.custom_goal["sessions"], "custom_goal['sessions']")
    template = _CHALLENGE_TEMPLATES[request.template_index]
    challenge_id = _new_challenge_id()
    start = _now()
    end = start + timedelta(hours=request.duration_hours)
    challenge = {
        "id": challenge_id,
        "name": template["name"],
        "description": template["description"],
        "challenge_type": template["type"],
        "goal": request.custom_goal or template["goal"],
        "xp_reward": template["xp_reward"],
        "coin_reward": template["coin_reward"],
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
        "status": "active",
        "participants": {},
    }
    with _LOCK:
        _challenges[challenge_id] = challenge
    return {
        "challenge_id": challenge_id,
        "name": challenge["name"],
        "description": challenge["description"],
        "type": challenge["challenge_type"],
        "goal": challenge["goal"],
        "xp_reward": challenge["xp_reward"],
        "coin_reward": challenge["coin_reward"],
        "start_time": challenge["start_time"],
        "end_time": challenge["end_time"],
    }


def _require_challenge(challenge_id: str) -> dict[str, Any]:
    challenge = _challenges.get(challenge_id)
    if challenge is None:
        raise HTTPException(404, f"Challenge {challenge_id} not found")
    return challenge


@router.post("/challenges/{challenge_id}/join")
def join_challenge(
    challenge_id: str,
    request: JoinChallengeRequest,
    caller_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    _require_self(request.user_id, caller_id)
    with _LOCK:
        challenge = _require_challenge(challenge_id)
        if challenge["status"] != "active":
            raise HTTPException(400, "Challenge is not active")
        if request.user_id in challenge["participants"]:
            raise HTTPException(400, "Already joined")
        challenge["participants"][request.user_id] = {
            "joined_at": _now_iso(),
            "progress": 0,
            "completed": False,
        }
    return {
        "success": True,
        "challenge_id": challenge_id,
        "user_id": request.user_id,
    }


@router.post("/challenges/{challenge_id}/progress")
def update_challenge_progress(
    challenge_id: str,
    request: UpdateChallengeProgressRequest,
    caller_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    _require_self(request.user_id, caller_id)
    with _LOCK:
        challenge = _require_challenge(challenge_id)
        participant = challenge["participants"].get(request.user_id)
        if participant is None:
            raise HTTPException(400, "User has not joined this challenge")
        increment = _client_int(
            request.progress_data.get("sessions", 0), "progress_data['sessions']"
        )
        participant["progress"] += increment
        target = int(challenge["goal"].get("sessions", 1))
        if participant["progress"] >= target:
            participant["completed"] = True
    return {
        "challenge_id": challenge_id,
        "user_id": request.user_id,
        "progress": participant["progress"],
        "target": target,
        "completed": participant["completed"],
    }


# Static /challenges/templates registered BEFORE dynamic
# /challenges/{challenge_id} so the literal matches first. The
# standalone declares them in the opposite order which makes the
# templates endpoint unreachable upstream — we deliberately diverge
# to honour the contract intent.
@router.get("/challenges/templates")
def list_challenge_templates() -> dict[str, Any]:
    return {
        "templates": [
            {
                "index": i,
                "name": t["name"],
                "description": t["description"],
                "type": t["type"],
                "xp_reward": t["xp_reward"],
                "coin_reward": t["coin_reward"],
            }
            for i, t in enumerate(_CHALLENGE_TEMPLATES)
        ]
    }


@router.get("/challenges/{challenge_id}")
def get_challenge(challenge_id: str) -> dict[str, Any]:
    with _LOCK:
        return _require_challenge(challenge_id)


@router.get("/challenges")
def list_active_challenges(
    challenge_type: str | None = Query(None),
) -> dict[str, Any]:
    parsed_type: ChallengeType | None = None
    if challenge_type is not None:
        try:
            parsed_type = ChallengeType(challenge_type)
        except ValueError as exc:
            raise HTTPException(400, "Invalid challenge type") from exc
    with _LOCK:
        items = [c for c in _challenges.values() if c["status"] == "active"]
    if parsed_type is not None:
        items = [c for c in items if c["challenge_type"] == parsed_type.value]
    return {
        "challenges": items,
        "total": len(items),
        "filter": parsed_type.value if parsed_type else None,
    }


# -----------------------------------------------------------------------------
# Leaderboards
# -----------------------------------------------------------------------------


@router.post("/leaderboard/update")
def update_leaderboard(
    request: UpdateLeaderboardRequest, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    _require_self(request.user_id, caller_id)
    with _LOCK:
        _leaderboard[request.user_id] = {
            "user_id": request.user_id,
            "username": request.username,
            "score": request.score,
            "level": request.level,
            "updated_at": _now_iso(),
        }
    return {"success": True, "user_id": request.user_id, "score": request.score}


def _ranked_leaderboard() -> list[dict[str, Any]]:
    items = sorted(_leaderboard.values(), key=lambda x: x["score"], reverse=True)
    return [{**item, "rank": idx + 1} for idx, item in enumerate(items)]


@router.get("/leaderboard/global")
def get_global_leaderboard(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user_id: str | None = Query(None),
    caller_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    if user_id:
        _require_self(user_id, caller_id)
    with _LOCK:
        ranked = _ranked_leaderboard()
    page = ranked[offset : offset + limit]
    user_rank = None
    if user_id:
        for entry in ranked:
            if entry["user_id"] == user_id:
                user_rank = entry["rank"]
                break
    return {
        "entries": page,
        "total": len(ranked),
        "limit": limit,
        "offset": offset,
        "user_rank": user_rank,
    }


@router.post("/leaderboard/friends/add")
def add_friend(
    request: AddFriendRequest, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    _require_self(request.user_id, caller_id)
    if request.user_id == request.friend_id:
        raise HTTPException(400, "Cannot befriend yourself")
    with _LOCK:
        _friends.setdefault(request.user_id, set()).add(request.friend_id)
        _friends.setdefault(request.friend_id, set()).add(request.user_id)
    return {"success": True, "user_id": request.user_id, "friend_id": request.friend_id}


@router.get("/leaderboard/friends/{user_id}")
def get_friend_leaderboard(
    user_id: str, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    _require_self(user_id, caller_id)
    with _LOCK:
        friend_ids = _friends.get(user_id, set())
        ranked = _ranked_leaderboard()
    entries = [e for e in ranked if e["user_id"] in friend_ids or e["user_id"] == user_id]
    return {"user_id": user_id, "entries": entries, "total": len(entries)}


# -----------------------------------------------------------------------------
# Rewards & unlockables
# -----------------------------------------------------------------------------


@router.get("/rewards/unlockables")
def list_unlockables(
    user_id: str | None = Query(None),
    caller_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    if user_id:
        _require_self(user_id, caller_id)
    user_unlocked: list[str] = []
    if user_id:
        with _LOCK:
            record = _ensure_progress(user_id)
            user_unlocked = list(record["unlocked_content"])
    items = [{**u, "unlocked": u["id"] in user_unlocked} for u in _UNLOCKABLES]
    return {
        "unlockables": items,
        "total": len(items),
        "unlocked_count": sum(1 for u in items if u["unlocked"]),
    }


@router.post("/rewards/purchase")
def purchase_unlock(
    request: PurchaseUnlockRequest, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    _require_self(request.user_id, caller_id)
    target = next((u for u in _UNLOCKABLES if u["id"] == request.unlock_id), None)
    if target is None:
        raise HTTPException(400, "Unlock not found")
    if request.user_coins < int(target["cost_coins"]):
        raise HTTPException(400, "Insufficient coins")
    remaining = request.user_coins - int(target["cost_coins"])
    with _LOCK:
        record = _ensure_progress(request.user_id)
        if request.unlock_id not in record["unlocked_content"]:
            record["unlocked_content"].append(request.unlock_id)
        record["wellness_coins"] = remaining
    return {
        "success": True,
        "user_id": request.user_id,
        "unlock_id": request.unlock_id,
        "remaining_coins": remaining,
    }


@router.get("/rewards/partners")
def list_partner_rewards() -> dict[str, Any]:
    return {"rewards": _PARTNER_REWARDS, "total": len(_PARTNER_REWARDS)}


@router.post("/rewards/redeem")
def redeem_partner_reward(
    request: RedeemRewardRequest, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    _require_self(request.user_id, caller_id)
    target = next((r for r in _PARTNER_REWARDS if r["id"] == request.reward_id), None)
    if target is None:
        raise HTTPException(400, "Reward not found")
    if request.user_coins < int(target["cost_coins"]):
        raise HTTPException(400, "Insufficient coins")
    remaining = request.user_coins - int(target["cost_coins"])
    with _LOCK:
        record = _ensure_progress(request.user_id)
        record["wellness_coins"] = remaining
    return {
        "success": True,
        "user_id": request.user_id,
        "reward_id": request.reward_id,
        "remaining_coins": remaining,
        "voucher_code": f"VOUCH-{uuid.uuid4().hex[:8].upper()}",
    }


# -----------------------------------------------------------------------------
# Summary
# -----------------------------------------------------------------------------


@router.get("/summary/{user_id}")
def get_user_summary(user_id: str, caller_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    _require_self(user_id, caller_id)
    with _LOCK:
        record = _ensure_progress(user_id)
        achievements = list(_user_achievements.get(user_id, []))
    return {
        "user_id": user_id,
        "progress": {**record, "xp_to_next_level": _xp_to_next_level(record["total_xp"])},
        "achievements": {
            "earned": len(achievements),
            "recent": [
                {**_public_achievement(a), "earned_at": a["earned_at"]} for a in achievements[:5]
            ],
        },
        "timestamp": _now_iso(),
    }
