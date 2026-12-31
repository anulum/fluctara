# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Gamification Standalone Compatibility
"""Standalone-compatible /api/v3/gamification/* routes.

Mirrors the contract surface of CCW Standalone gamification
system — XP/coin progression, level requirements, achievements,
skill trees, challenges, leaderboards, and partner rewards.

**Authorisation (lead first):**
Every per-user route carries the target ``user_id`` in its body, path or
query for standalone wire-compatibility, but this surface runs behind the
multi-user ``AuthMiddleware`` (it is not exempt), so the authenticated
caller is authoritative. A request may only read or mutate the caller's
own account: a client-supplied ``user_id`` must equal the caller's id or
the request is refused with 403 (the existence of the named account is
neither confirmed nor denied).

**Integrity (lead first):**
- XP, coins, streak days and achievements are never awarded by the account
  that receives them. ``/xp/add``, ``/coins/add``, ``/streak/update/{user_id}``
  and ``/achievements/check`` are operator adjustments of the named account
  (``require_operator``); an earned achievement credits its XP and coins.
- ``/rewards/purchase`` spends the stored balance under the state lock and
  refuses an item already unlocked; a client-supplied balance is ignored.
- There are no partner rewards: ``/rewards/partners`` is empty and
  ``/rewards/redeem`` refuses every id. Partner rewards exist only through a
  partner programme with signed agreements.
- The leaderboard score and level come from the stored progress; the caller
  chooses only a display name, which follows the display-name policy of
  :mod:`fluctara.rewards.leaderboard`. Leaderboard rows and challenge views
  carry no account identifier except the caller's own participation.
- Friendship needs both accounts to ask; a request never writes into the
  other account's friends.
- Only operators create challenges. Challenge progress is self-reported and
  bounded, and credits no reward.

**Caveats (lead first):**
- All state is in-memory and process-local. Restart wipes user
  progress, achievements, challenges, leaderboards and friend requests.
- Achievements are matched against a 6-rule heuristic on operator-supplied
  statistics.
- Skill tree unlocks check XP and the prerequisite chain only; XP is not spent.
- Leaderboards are sorted in-memory; pagination is correct but
  there is NO sharding or caching.
- Tests do NOT verify game balance or long-term progression curves.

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

from fluctara.api.retention import AccountOrder, checked, keep_latest
from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.refusals import refusal_detail
from fluctara.rewards.leaderboard import normalise_display_name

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
    are not coerced by Pydantic; a JSON boolean is refused instead of being read
    as 1 or 0, a non-numeric value used to reach ``int(...)`` unguarded and
    surface as a 500, and ``int(float("inf"))`` raises ``OverflowError``, not
    ``ValueError`` — a JSON ``Infinity`` used to escape the guard and surface
    as a 500.
    """
    if isinstance(value, bool):
        raise HTTPException(400, f"{label} must be an integer")
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(400, f"{label} must be an integer") from exc


# -----------------------------------------------------------------------------
# Enums
# -----------------------------------------------------------------------------


class SkillTree(StrEnum):
    """Practice theme of a skill tree."""

    FOCUS = "focus"
    CALM = "calm"
    SLEEP = "sleep"
    ENERGY = "energy"
    CREATIVITY = "creativity"
    RESILIENCE = "resilience"


class ChallengeType(StrEnum):
    """Cadence or audience of a challenge."""

    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    COMMUNITY = "community"
    CORPORATE = "corporate"
    SEASONAL = "seasonal"


class AchievementCategory(StrEnum):
    """Theme of an achievement."""

    PROGRESS = "progress"
    STREAK = "streak"
    EXPLORATION = "exploration"
    SOCIAL = "social"
    MASTERY = "mastery"


class AchievementRarity(StrEnum):
    """How rarely an achievement is expected to be earned."""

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


MAX_GRANT = 10_000
"""Largest XP or coin adjustment one operator request may make."""

MAX_PROGRESS_INCREMENT = 1_000
"""Largest session count one challenge progress report may add."""


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
_progress: dict[str, dict[str, Any]] = {}
_user_achievements: dict[str, list[dict[str, Any]]] = {}
_challenges: dict[str, dict[str, Any]] = {}
_enrolled: AccountOrder[str] = AccountOrder()
_leaderboard: dict[str, dict[str, Any]] = {}
_friend_requests: dict[str, dict[str, None]] = {}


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
    """Operator adjustment adding XP to the named account."""

    user_id: str = Field(..., min_length=1)
    amount: int = Field(..., ge=1, le=MAX_GRANT)
    source: str = Field("", max_length=64)


class AddCoinsRequest(BaseModel):
    """Operator adjustment adding coins to the named account."""

    user_id: str = Field(..., min_length=1)
    amount: int = Field(..., ge=1, le=MAX_GRANT)
    source: str = Field("", max_length=64)


class CheckAchievementsRequest(BaseModel):
    """Named account and the statistics its achievements are judged on."""

    user_id: str = Field(..., min_length=1)
    stats: dict[str, Any]


class UnlockNodeRequest(BaseModel):
    """Skill node the caller unlocks."""

    user_id: str = Field(..., min_length=1)
    node_id: str = Field(..., min_length=1)


class CreateChallengeRequest(BaseModel):
    """Template, window and optional goal of a new challenge."""

    template_index: int = 0
    duration_hours: int = Field(24, ge=1, le=720)
    custom_goal: dict[str, Any] | None = None


class JoinChallengeRequest(BaseModel):
    """Account joining a challenge."""

    user_id: str = Field(..., min_length=1)


class UpdateChallengeProgressRequest(BaseModel):
    """Account and the session count to add to its challenge progress."""

    user_id: str = Field(..., min_length=1)
    progress_data: dict[str, Any]


class UpdateLeaderboardRequest(BaseModel):
    """Opt-in display name; the score and level come from stored progress."""

    user_id: str = Field(..., min_length=1)
    username: str = Field(..., min_length=1, max_length=256)


class AddFriendRequest(BaseModel):
    """Account asking and the account it asks for friendship."""

    user_id: str = Field(..., min_length=1)
    friend_id: str = Field(..., min_length=1)


class PurchaseUnlockRequest(BaseModel):
    """Unlock to buy with the stored coin balance."""

    user_id: str = Field(..., min_length=1)
    unlock_id: str = Field(..., min_length=1)


class RedeemRewardRequest(BaseModel):
    """Partner reward to redeem; none exist."""

    user_id: str = Field(..., min_length=1)
    reward_id: str = Field(..., min_length=1)


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


@router.get("/status", dependencies=[Depends(require_operator)])
def get_gamification_status() -> dict[str, Any]:
    """Show operators the service status and counts across all accounts in this process."""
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


@router.post("/xp/add", dependencies=[Depends(require_operator)])
def add_xp(request: AddXPRequest) -> dict[str, Any]:
    """Add XP to the named account (operator adjustment)."""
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


@router.post("/coins/add", dependencies=[Depends(require_operator)])
def add_coins(request: AddCoinsRequest) -> dict[str, Any]:
    """Add coins to the named account (operator adjustment)."""
    with _LOCK:
        record = _ensure_progress(request.user_id)
        record["wellness_coins"] += request.amount
    return {
        "user_id": request.user_id,
        "added_coins": request.amount,
        "total_coins": record["wellness_coins"],
    }


@router.post("/streak/update/{user_id}", dependencies=[Depends(require_operator)])
def update_streak(user_id: str) -> dict[str, Any]:
    """Record a practice day for the named account (operator adjustment)."""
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
    """Return the caller's progress and the XP still needed for the next level."""
    _require_self(user_id, caller_id)
    with _LOCK:
        record = _ensure_progress(user_id)
        return {**record, "xp_to_next_level": _xp_to_next_level(record["total_xp"])}


@router.get("/levels")
def get_level_requirements() -> dict[str, Any]:
    """Return the level curve."""
    levels = []
    for i, xp in enumerate(_LEVEL_XP_REQUIREMENTS):
        previous = _LEVEL_XP_REQUIREMENTS[i - 1] if i > 0 else 0
        levels.append({"level": i + 1, "xp_required": xp, "xp_from_previous": xp - previous})
    return {"levels": levels, "max_level": len(_LEVEL_XP_REQUIREMENTS)}


# -----------------------------------------------------------------------------
# Achievements
# -----------------------------------------------------------------------------


def _achievement_matches(rule: dict[str, Any], stats: dict[str, Any]) -> bool:
    """Return whether every statistic named by ``rule`` reaches its threshold."""
    for key, threshold in rule.items():
        observed = _client_int(stats.get(key, 0), f"stats['{key}']")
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


@router.post("/achievements/check", dependencies=[Depends(require_operator)])
def check_achievements(request: CheckAchievementsRequest) -> dict[str, Any]:
    """Award the named account every achievement its statistics reach (operator adjustment).

    Every statistic is validated before anything is written, and each achievement earned
    credits its XP and coins to the account.
    """
    matched = [a for a in _ACHIEVEMENTS_CATALOGUE if _achievement_matches(a["rule"], request.stats)]
    with _LOCK:
        already = {a["id"] for a in _user_achievements.get(request.user_id, [])}
        earned = [_public_achievement(a) for a in matched if a["id"] not in already]
        record = _ensure_progress(request.user_id)
        for ach in (a for a in matched if a["id"] not in already):
            _user_achievements.setdefault(request.user_id, []).append(
                {**ach, "earned_at": _now_iso()}
            )
            record["total_xp"] += ach["xp_reward"]
            record["wellness_coins"] += ach["coin_reward"]
        record["level"] = _level_for_xp(record["total_xp"])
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
    """Return the achievements the caller earned."""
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
    """Return the achievement catalogue."""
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
    """Return the achievement categories."""
    return {
        "categories": [
            {"id": c.value, "name": c.name.replace("_", " ").title()} for c in AchievementCategory
        ]
    }


@router.get("/achievements/rarities")
def list_achievement_rarities() -> dict[str, Any]:
    """Return the achievement rarities with their contract-locked colours."""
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
    """Return the skill trees."""
    return {"skill_trees": [{"id": st.value, "name": st.name.title()} for st in SkillTree]}


@router.get("/skill-trees/{tree_id}")
def get_skill_tree(
    tree_id: str,
    user_id: str | None = Query(None),
    caller_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return a tree's nodes, flagged ``unlocked`` for the caller when ``user_id`` is given."""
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
    """Unlock a skill node for the caller when XP and prerequisites allow it."""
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


@router.post("/challenges/create", dependencies=[Depends(require_operator)])
def create_challenge(request: CreateChallengeRequest) -> dict[str, Any]:
    """Create a challenge from a template (operators only)."""
    if not 0 <= request.template_index < len(_CHALLENGE_TEMPLATES):
        raise HTTPException(400, "Invalid template index")
    if request.custom_goal is not None and "sessions" in request.custom_goal:
        # ``custom_goal`` is ``dict[str, Any]`` (not coerced by Pydantic); reject a
        # non-numeric or non-positive ``sessions`` at the boundary so it cannot surface
        # as a 500, or a challenge completed on joining, when progress reads it.
        sessions = _client_int(request.custom_goal["sessions"], "custom_goal['sessions']")
        if sessions < 1:
            raise HTTPException(400, "custom_goal['sessions'] must be at least 1")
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
    """Return the stored challenge, answering 404 when it does not exist."""
    challenge = _challenges.get(challenge_id)
    if challenge is None:
        raise HTTPException(404, f"Challenge {challenge_id} not found")
    return challenge


def _challenge_view(challenge: dict[str, Any], caller_id: str) -> dict[str, Any]:
    """Return a challenge without other participants' account identifiers."""
    view = {key: value for key, value in challenge.items() if key != "participants"}
    view["participant_count"] = len(challenge["participants"])
    view["your_participation"] = challenge["participants"].get(caller_id)
    return view


@router.post("/challenges/{challenge_id}/join")
def join_challenge(
    challenge_id: str,
    request: JoinChallengeRequest,
    caller_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Join an active challenge."""
    _require_self(request.user_id, caller_id)
    with _LOCK:
        challenge = _require_challenge(challenge_id)
        if challenge["status"] != "active":
            raise HTTPException(400, "Challenge is not active")
        if request.user_id in challenge["participants"]:
            raise HTTPException(400, "Already joined")
        previous = _enrolled.add(request.user_id, challenge_id)
        if previous is not None:
            del _challenges[previous]["participants"][request.user_id]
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
    """Add self-reported sessions to the caller's challenge progress."""
    _require_self(request.user_id, caller_id)
    with _LOCK:
        challenge = _require_challenge(challenge_id)
        participant = challenge["participants"].get(request.user_id)
        if participant is None:
            raise HTTPException(400, "User has not joined this challenge")
        increment = _client_int(
            request.progress_data.get("sessions", 0), "progress_data['sessions']"
        )
        if not 0 <= increment <= MAX_PROGRESS_INCREMENT:
            raise HTTPException(
                400, f"progress_data['sessions'] must be 0 to {MAX_PROGRESS_INCREMENT}"
            )
        _enrolled.add(request.user_id, challenge_id)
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
    """Return the challenge templates."""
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
def get_challenge(
    challenge_id: str, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Return one challenge as the caller sees it."""
    with _LOCK:
        return _challenge_view(_require_challenge(challenge_id), caller_id)


@router.get("/challenges")
def list_active_challenges(
    challenge_type: str | None = Query(None),
    caller_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return active challenges, optionally of one type, as the caller sees them."""
    parsed_type: ChallengeType | None = None
    if challenge_type is not None:
        try:
            parsed_type = ChallengeType(challenge_type)
        except ValueError as exc:
            raise HTTPException(400, "Invalid challenge type") from exc
    with _LOCK:
        items = [
            _challenge_view(c, caller_id) for c in _challenges.values() if c["status"] == "active"
        ]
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
    """Opt the caller in under a display name, or change the name.

    The row's score and level are read from the stored progress whenever the leaderboard
    is ranked, so they follow every later change to the account's XP.
    """
    _require_self(request.user_id, caller_id)
    try:
        username = normalise_display_name(request.username)
    except ValueError as exc:
        raise HTTPException(400, refusal_detail(exc, "Invalid display name")) from None
    with _LOCK:
        record = _ensure_progress(request.user_id)
        _leaderboard[request.user_id] = {"username": username, "updated_at": _now_iso()}
        score = record["total_xp"]
    return {"success": True, "user_id": request.user_id, "score": score}


def _ranked_leaderboard(caller_id: str) -> list[tuple[str, dict[str, Any]]]:
    """Return ``(account, published row)`` pairs ranked by stored XP; call under ``_LOCK``.

    The published row carries no account identifier; the account is kept beside it only
    for filtering by the caller.
    """
    accounts = sorted(
        _leaderboard, key=lambda account: _progress[account]["total_xp"], reverse=True
    )
    return [
        (
            account,
            {
                "rank": idx + 1,
                "username": _leaderboard[account]["username"],
                "score": _progress[account]["total_xp"],
                "level": _progress[account]["level"],
                "updated_at": _leaderboard[account]["updated_at"],
                "is_you": account == caller_id,
            },
        )
        for idx, account in enumerate(accounts)
    ]


@router.get("/leaderboard/global")
def get_global_leaderboard(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user_id: str | None = Query(None),
    caller_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return one page of the leaderboard; ``user_rank`` is the caller's rank when asked."""
    if user_id:
        _require_self(user_id, caller_id)
    with _LOCK:
        ranked = [row for _, row in _ranked_leaderboard(caller_id)]
    page = ranked[offset : offset + limit]
    user_rank = None
    if user_id:
        user_rank = next((row["rank"] for row in ranked if row["is_you"]), None)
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
    """Ask an account for friendship, or accept its request.

    ``status`` is ``"friends"`` once both accounts asked, otherwise ``"requested"``.
    """
    _require_self(request.user_id, caller_id)
    if request.user_id == request.friend_id:
        raise HTTPException(400, "Cannot befriend yourself")
    with _LOCK:
        checked(request.friend_id)
        keep_latest(_friend_requests.setdefault(request.user_id, {}), request.friend_id, None)
        mutual = request.user_id in _friend_requests.get(request.friend_id, {})
    return {
        "success": True,
        "user_id": request.user_id,
        "friend_id": request.friend_id,
        "status": "friends" if mutual else "requested",
    }


@router.get("/leaderboard/friends/{user_id}")
def get_friend_leaderboard(
    user_id: str, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Return the leaderboard rows of the caller and the accounts it is friends with."""
    _require_self(user_id, caller_id)
    with _LOCK:
        friend_ids = {
            other
            for other in _friend_requests.get(user_id, {})
            if user_id in _friend_requests.get(other, {})
        }
        entries = [
            row
            for account, row in _ranked_leaderboard(caller_id)
            if account in friend_ids or row["is_you"]
        ]
    return {"user_id": user_id, "entries": entries, "total": len(entries)}


# -----------------------------------------------------------------------------
# Rewards & unlockables
# -----------------------------------------------------------------------------


@router.get("/rewards/unlockables")
def list_unlockables(
    user_id: str | None = Query(None),
    caller_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the unlockables, flagged ``unlocked`` for the caller when ``user_id`` is given."""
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
    """Buy an unlock with the caller's stored coins."""
    _require_self(request.user_id, caller_id)
    target = next((u for u in _UNLOCKABLES if u["id"] == request.unlock_id), None)
    if target is None:
        raise HTTPException(400, "Unlock not found")
    with _LOCK:
        record = _ensure_progress(request.user_id)
        if request.unlock_id in record["unlocked_content"]:
            raise HTTPException(400, "Already unlocked")
        if record["wellness_coins"] < int(target["cost_coins"]):
            raise HTTPException(400, "Insufficient coins")
        record["wellness_coins"] -= int(target["cost_coins"])
        record["unlocked_content"].append(request.unlock_id)
        remaining = record["wellness_coins"]
    return {
        "success": True,
        "user_id": request.user_id,
        "unlock_id": request.unlock_id,
        "remaining_coins": remaining,
    }


@router.get("/rewards/partners")
def list_partner_rewards() -> dict[str, Any]:
    """Return partner rewards; there are none without a signed partner agreement."""
    return {"rewards": [], "total": 0}


@router.post("/rewards/redeem")
def redeem_partner_reward(
    request: RedeemRewardRequest, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Refuse every redemption: no partner reward exists."""
    _require_self(request.user_id, caller_id)
    raise HTTPException(400, "Reward not found")


# -----------------------------------------------------------------------------
# Summary
# -----------------------------------------------------------------------------


@router.get("/summary/{user_id}")
def get_user_summary(user_id: str, caller_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the caller's progress and recent achievements."""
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


def erase_user_data(user_id: str) -> int:
    """Erase all process-memory gamification records belonging to ``user_id``.

    Removes progress, earned achievements, leaderboard participation (keeping
    leaderboard ranking consistent), outbound and inbound friend requests, and
    challenge participation entries under :data:`_LOCK`.
    """
    removed = 0
    with _LOCK:
        if _progress.pop(user_id, None) is not None:
            removed += 1
        achs = _user_achievements.pop(user_id, None)
        if achs is not None:
            removed += len(achs) or 1
        if _leaderboard.pop(user_id, None) is not None:
            removed += 1
        outbound = _friend_requests.pop(user_id, None)
        if outbound is not None:
            removed += len(outbound) or 1
        for sender, targets in list(_friend_requests.items()):
            if user_id in targets:
                del targets[user_id]
                removed += 1
                if not targets:
                    del _friend_requests[sender]
        for challenge_id in _enrolled.forget(user_id):
            del _challenges[challenge_id]["participants"][user_id]
            removed += 1
    return removed
