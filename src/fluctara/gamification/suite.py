# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Gamification Suite
"""Gamification suite — XP, achievements, skill trees, challenges, leaderboards."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any


class AchievementCategory(StrEnum):
    SESSIONS = "sessions"
    STREAKS = "streaks"
    MILESTONES = "milestones"
    SKILLS = "skills"
    EXPLORATION = "exploration"
    SOCIAL = "social"
    CHALLENGES = "challenges"
    BIOMETRICS = "biometrics"
    SPECIAL = "special"


class AchievementRarity(StrEnum):
    COMMON = "common"
    UNCOMMON = "uncommon"
    RARE = "rare"
    EPIC = "epic"
    LEGENDARY = "legendary"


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


class RewardType(StrEnum):
    XP = "xp"
    COINS = "coins"
    BADGE = "badge"
    UNLOCK = "unlock"
    DISCOUNT = "discount"
    DONATION = "donation"


# XP required to reach each level (index = level, value = total XP needed)
LEVEL_XP: list[int] = [
    0,
    100,
    250,
    500,
    1000,
    1750,
    2750,
    4000,
    5500,
    7500,
    10000,
    13500,
    18000,
    23500,
    30000,
    38000,
    47000,
    57000,
    60000,
    60000,
]


@dataclass
class Achievement:
    id: str
    name: str
    description: str
    category: str
    rarity: str
    xp_reward: int
    coin_reward: int
    icon: str
    requirement: dict[str, Any]
    hidden: bool = False
    repeatable: bool = False


@dataclass
class UserAchievement:
    achievement_id: str
    user_id: str
    earned_at: str
    progress: float
    times_earned: int = 1


@dataclass
class SkillNode:
    id: str
    skill_tree: str
    name: str
    description: str
    level_required: int
    xp_cost: int
    prerequisites: list[str]
    benefits: list[str]
    unlocked: bool = False


@dataclass
class Challenge:
    id: str
    name: str
    description: str
    type: str
    goal: dict[str, Any]
    xp_reward: int
    coin_reward: int
    badge_reward: str | None
    start_time: str
    end_time: str
    participants: list[str] = field(default_factory=list)
    leaderboard: list[dict[str, Any]] = field(default_factory=list)
    is_active: bool = True


@dataclass
class UserProgress:
    user_id: str
    level: int = 1
    current_xp: int = 0
    total_xp: int = 0
    wellness_coins: int = 0
    current_streak: int = 0
    longest_streak: int = 0
    last_activity: str | None = None
    achievements: list[UserAchievement] = field(default_factory=list)
    skill_nodes_unlocked: list[str] = field(default_factory=list)
    active_challenges: list[str] = field(default_factory=list)
    completed_challenges: list[str] = field(default_factory=list)
    badges: list[str] = field(default_factory=list)
    statistics: dict[str, Any] = field(default_factory=dict)


_ACHIEVEMENTS: list[Achievement] = [
    Achievement(
        "first_session",
        "First Step",
        "Complete your first session.",
        AchievementCategory.SESSIONS,
        AchievementRarity.COMMON,
        50,
        10,
        "🌱",
        {"sessions": 1},
    ),
    Achievement(
        "session_10",
        "Consistent Learner",
        "Complete 10 sessions.",
        AchievementCategory.SESSIONS,
        AchievementRarity.COMMON,
        100,
        20,
        "📅",
        {"sessions": 10},
    ),
    Achievement(
        "session_50",
        "Dedicated Practitioner",
        "Complete 50 sessions.",
        AchievementCategory.SESSIONS,
        AchievementRarity.UNCOMMON,
        250,
        50,
        "🏅",
        {"sessions": 50},
    ),
    Achievement(
        "session_100",
        "Century Club",
        "Complete 100 sessions.",
        AchievementCategory.SESSIONS,
        AchievementRarity.RARE,
        500,
        100,
        "💯",
        {"sessions": 100},
    ),
    Achievement(
        "session_500",
        "Master Practitioner",
        "Complete 500 sessions.",
        AchievementCategory.SESSIONS,
        AchievementRarity.EPIC,
        1000,
        200,
        "🏆",
        {"sessions": 500},
    ),
    Achievement(
        "streak_3",
        "Three-Day Habit",
        "Maintain a 3-day streak.",
        AchievementCategory.STREAKS,
        AchievementRarity.COMMON,
        75,
        15,
        "🔥",
        {"streak": 3},
    ),
    Achievement(
        "streak_7",
        "Week Warrior",
        "Maintain a 7-day streak.",
        AchievementCategory.STREAKS,
        AchievementRarity.UNCOMMON,
        150,
        30,
        "⚡",
        {"streak": 7},
    ),
    Achievement(
        "streak_30",
        "Monthly Master",
        "Maintain a 30-day streak.",
        AchievementCategory.STREAKS,
        AchievementRarity.RARE,
        500,
        100,
        "🌟",
        {"streak": 30},
    ),
    Achievement(
        "streak_90",
        "Iron Discipline",
        "Maintain a 90-day streak.",
        AchievementCategory.STREAKS,
        AchievementRarity.LEGENDARY,
        2000,
        500,
        "⚜️",
        {"streak": 90},
    ),
    Achievement(
        "focus_master",
        "Focus Master",
        "Accumulate 10 hours in focus protocols.",
        AchievementCategory.SKILLS,
        AchievementRarity.RARE,
        1000,
        200,
        "🎯",
        {"focus_minutes": 600},
    ),
    Achievement(
        "calm_explorer",
        "Calm Explorer",
        "Try 5 different calm protocols.",
        AchievementCategory.EXPLORATION,
        AchievementRarity.UNCOMMON,
        200,
        40,
        "🌊",
        {"unique_protocols": 5},
    ),
    Achievement(
        "night_owl",
        "Night Owl",
        "Complete 10 sleep sessions.",
        AchievementCategory.BIOMETRICS,
        AchievementRarity.COMMON,
        150,
        30,
        "🦉",
        {"sleep_sessions": 10},
    ),
    Achievement(
        "biometric_pioneer",
        "Biometric Pioneer",
        "Connect a biometric device.",
        AchievementCategory.BIOMETRICS,
        AchievementRarity.UNCOMMON,
        300,
        60,
        "📡",
        {"devices_connected": 1},
    ),
    Achievement(
        "challenge_winner",
        "Challenge Champion",
        "Win a community challenge.",
        AchievementCategory.CHALLENGES,
        AchievementRarity.RARE,
        500,
        100,
        "🥇",
        {"challenges_won": 1},
    ),
    Achievement(
        "early_adopter",
        "Early Adopter",
        "Join Fluctara in the first 1000 users.",
        AchievementCategory.SPECIAL,
        AchievementRarity.LEGENDARY,
        1000,
        250,
        "🚀",
        {"early_user": True},
        hidden=True,
    ),
]

_SKILL_NODES: list[SkillNode] = [
    SkillNode(
        "focus_1",
        SkillTree.FOCUS,
        "Sustained Attention",
        "Improve attention span by 10%.",
        1,
        100,
        [],
        ["attention_span_+10%"],
    ),
    SkillNode(
        "focus_2",
        SkillTree.FOCUS,
        "Deep Focus",
        "Unlock 60-minute focus sessions.",
        3,
        250,
        ["focus_1"],
        ["max_session_60min"],
    ),
    SkillNode(
        "focus_3",
        SkillTree.FOCUS,
        "Flow State",
        "Access flow state protocols.",
        6,
        500,
        ["focus_2"],
        ["flow_protocols_unlocked"],
    ),
    SkillNode(
        "calm_1",
        SkillTree.CALM,
        "Breath Mastery",
        "Unlock advanced breathing protocols.",
        1,
        100,
        [],
        ["breath_protocols_+5"],
    ),
    SkillNode(
        "calm_2",
        SkillTree.CALM,
        "Stress Shield",
        "Reduce stress recovery time by 15%.",
        3,
        250,
        ["calm_1"],
        ["stress_recovery_-15%"],
    ),
    SkillNode(
        "sleep_1",
        SkillTree.SLEEP,
        "Sleep Hygiene",
        "Unlock sleep hygiene protocol.",
        1,
        100,
        [],
        ["sleep_hygiene_unlocked"],
    ),
    SkillNode(
        "sleep_2",
        SkillTree.SLEEP,
        "Dream Recall",
        "Unlock dream journal integration.",
        4,
        300,
        ["sleep_1"],
        ["dream_journal_unlocked"],
    ),
    SkillNode(
        "energy_1",
        SkillTree.ENERGY,
        "Morning Boost",
        "Unlock energising morning protocols.",
        1,
        100,
        [],
        ["morning_protocols_unlocked"],
    ),
    SkillNode(
        "creativity_1",
        SkillTree.CREATIVITY,
        "Creative Flow",
        "Unlock gamma creativity sessions.",
        2,
        200,
        [],
        ["gamma_creativity_unlocked"],
    ),
    SkillNode(
        "resilience_1",
        SkillTree.RESILIENCE,
        "Resilience Training",
        "Unlock HRV resilience protocols.",
        2,
        200,
        [],
        ["hrv_resilience_unlocked"],
    ),
    SkillNode(
        "resilience_2",
        SkillTree.RESILIENCE,
        "Antifragile",
        "Unlock stress inoculation protocols.",
        5,
        400,
        ["resilience_1"],
        ["stress_inoculation_unlocked"],
    ),
]

_UNLOCKABLES: list[dict[str, Any]] = [
    {
        "id": "premium_pack_1",
        "name": "Premium Protocol Pack",
        "description": "10 premium audio protocols.",
        "cost": 500,
        "type": RewardType.UNLOCK,
    },
    {
        "id": "avatar_warrior",
        "name": "Warrior Avatar",
        "description": "Exclusive warrior avatar frame.",
        "cost": 200,
        "type": RewardType.BADGE,
    },
    {
        "id": "discount_10pct",
        "name": "10% Subscription Discount",
        "description": "One month 10% off.",
        "cost": 1000,
        "type": RewardType.DISCOUNT,
    },
    {
        "id": "tree_donation",
        "name": "Plant a Tree",
        "description": "We plant a tree on your behalf.",
        "cost": 300,
        "type": RewardType.DONATION,
    },
]


def _xp_to_level(total_xp: int) -> tuple[int, int]:
    for lvl in range(len(LEVEL_XP) - 1, 0, -1):
        if total_xp >= LEVEL_XP[lvl]:
            current_xp = total_xp - LEVEL_XP[lvl]
            return lvl, current_xp
    return 1, total_xp


class AchievementEvaluator:
    """Evaluates achievement unlock rules against user stats; serves the catalogue."""

    def check_achievements(self, user_id: str, stats: dict[str, Any]) -> list[dict[str, Any]]:
        earned = []
        for ach in _ACHIEVEMENTS:
            req = ach.requirement
            unlocked = False
            if (
                "sessions" in req
                and stats.get("total_sessions", 0) >= req["sessions"]
                or "streak" in req
                and stats.get("current_streak", 0) >= req["streak"]
                or "focus_minutes" in req
                and stats.get("focus_minutes", 0) >= req["focus_minutes"]
                or "unique_protocols" in req
                and stats.get("unique_protocols", 0) >= req["unique_protocols"]
                or "sleep_sessions" in req
                and stats.get("sleep_sessions", 0) >= req["sleep_sessions"]
                or "devices_connected" in req
                and stats.get("devices_connected", 0) >= req["devices_connected"]
                or "challenges_won" in req
                and stats.get("challenges_won", 0) >= req["challenges_won"]
            ):
                unlocked = True
            if unlocked:
                earned.append(
                    {**asdict(ach), "user_id": user_id, "earned_at": datetime.now(UTC).isoformat()}
                )
        return earned

    def get_user_achievements(self, user_id: str, progress: UserProgress) -> list[dict[str, Any]]:
        earned_ids = {ua.achievement_id for ua in progress.achievements}
        return [
            {**asdict(a), "earned": a.id in earned_ids}
            for a in _ACHIEVEMENTS
            if not a.hidden or a.id in earned_ids
        ]

    def get_all(self, include_hidden: bool = False) -> list[dict[str, Any]]:
        return [asdict(a) for a in _ACHIEVEMENTS if include_hidden or not a.hidden]


class ProgressionTracker:
    """Per-user XP, levels, streaks and wellness-coin progression."""

    def __init__(self) -> None:
        self._users: dict[str, UserProgress] = {}

    def _get_or_create(self, user_id: str) -> UserProgress:
        if user_id not in self._users:
            self._users[user_id] = UserProgress(user_id=user_id)
        return self._users[user_id]

    def add_xp(self, user_id: str, amount: int) -> dict[str, Any]:
        progress = self._get_or_create(user_id)
        old_level = progress.level
        progress.total_xp += amount
        progress.level, progress.current_xp = _xp_to_level(progress.total_xp)
        leveled_up = progress.level > old_level
        return {
            "user_id": user_id,
            "xp_added": amount,
            "total_xp": progress.total_xp,
            "level": progress.level,
            "current_xp": progress.current_xp,
            "leveled_up": leveled_up,
            "next_level_xp": LEVEL_XP[min(progress.level, len(LEVEL_XP) - 1)],
        }

    def add_coins(self, user_id: str, amount: int) -> dict[str, Any]:
        progress = self._get_or_create(user_id)
        progress.wellness_coins += amount
        return {"user_id": user_id, "coins_added": amount, "total_coins": progress.wellness_coins}

    def update_streak(self, user_id: str) -> dict[str, Any]:
        progress = self._get_or_create(user_id)
        now = datetime.now(UTC)
        last = progress.last_activity
        progress.last_activity = now.isoformat()

        if last:
            last_dt = datetime.fromisoformat(last)
            delta = (now - last_dt).days
            if delta == 1:
                progress.current_streak += 1
            elif delta == 0:
                pass
            else:
                progress.current_streak = 1
        else:
            progress.current_streak = 1

        progress.longest_streak = max(progress.longest_streak, progress.current_streak)
        return {
            "user_id": user_id,
            "current_streak": progress.current_streak,
            "longest_streak": progress.longest_streak,
        }

    def get_progress(self, user_id: str) -> UserProgress:
        return self._get_or_create(user_id)


class SkillTreeLibrary:
    """Skill-tree catalogue with per-user unlock/availability flags."""

    def get_tree(self, tree: str, user_unlocked: list[str]) -> list[dict[str, Any]]:
        nodes = [asdict(n) for n in _SKILL_NODES if n.skill_tree == tree]
        for n in nodes:
            n["unlocked"] = n["id"] in user_unlocked
            n["available"] = all(p in user_unlocked for p in n["prerequisites"])
        return nodes

    def unlock_node(
        self, user_id: str, node_id: str, user_progress: UserProgress
    ) -> dict[str, Any]:
        node = next((n for n in _SKILL_NODES if n.id == node_id), None)
        if not node:
            raise KeyError(f"Unknown node: {node_id}")
        if node_id in user_progress.skill_nodes_unlocked:
            return {"error": "already_unlocked", "node_id": node_id}
        if user_progress.level < node.level_required:
            return {
                "error": "level_too_low",
                "required": node.level_required,
                "current": user_progress.level,
            }
        missing = [p for p in node.prerequisites if p not in user_progress.skill_nodes_unlocked]
        if missing:
            return {"error": "prerequisites_missing", "missing": missing}
        if user_progress.total_xp < node.xp_cost:
            return {
                "error": "insufficient_xp",
                "required": node.xp_cost,
                "available": user_progress.total_xp,
            }
        user_progress.total_xp -= node.xp_cost
        user_progress.level, user_progress.current_xp = _xp_to_level(user_progress.total_xp)
        user_progress.skill_nodes_unlocked.append(node_id)
        return {"unlocked": True, "node_id": node_id, "benefits": node.benefits}


class ChallengeTracker:
    """Challenge templates, participation and per-challenge leaderboards."""

    def __init__(self) -> None:
        self._challenges: dict[str, Challenge] = {}
        self._seed_templates()

    def _seed_templates(self) -> None:
        now = datetime.now(UTC)
        templates = [
            Challenge(
                "daily_7min",
                "7 Minutes to Calm",
                "Complete one 7-minute session today.",
                ChallengeType.DAILY,
                {"type": "sessions", "count": 1, "min_duration": 420},
                50,
                10,
                None,
                now.isoformat(),
                (now + timedelta(days=1)).isoformat(),
            ),
            Challenge(
                "weekly_5x",
                "Five Sessions This Week",
                "Complete 5 sessions this week.",
                ChallengeType.WEEKLY,
                {"type": "sessions", "count": 5},
                200,
                40,
                "weekly_achiever",
                now.isoformat(),
                (now + timedelta(days=7)).isoformat(),
            ),
            Challenge(
                "community_focus",
                "Community Focus Sprint",
                "Community collective 1000 focus minutes.",
                ChallengeType.COMMUNITY,
                {"type": "collective_minutes", "target": 1000, "protocol": "focus"},
                500,
                100,
                "community_hero",
                now.isoformat(),
                (now + timedelta(days=14)).isoformat(),
            ),
        ]
        for c in templates:
            self._challenges[c.id] = c

    def create_challenge(self, data: dict[str, Any]) -> dict[str, Any]:
        c = Challenge(
            id=uuid.uuid4().hex[:16],
            name=data["name"],
            description=data.get("description", ""),
            type=data.get("type", ChallengeType.WEEKLY),
            goal=data.get("goal", {}),
            xp_reward=data.get("xp_reward", 100),
            coin_reward=data.get("coin_reward", 20),
            badge_reward=data.get("badge_reward"),
            start_time=data.get("start_time", datetime.now(UTC).isoformat()),
            end_time=data.get("end_time", (datetime.now(UTC) + timedelta(days=7)).isoformat()),
        )
        self._challenges[c.id] = c
        return asdict(c)

    def join(self, challenge_id: str, user_id: str) -> dict[str, Any]:
        c = self._challenges.get(challenge_id)
        if not c:
            raise KeyError(challenge_id)
        if user_id not in c.participants:
            c.participants.append(user_id)
        return {"joined": True, "challenge_id": challenge_id, "participants": len(c.participants)}

    def update_progress(self, challenge_id: str, user_id: str, value: float) -> dict[str, Any]:
        c = self._challenges.get(challenge_id)
        if not c:
            raise KeyError(challenge_id)
        entry = next((e for e in c.leaderboard if e["user_id"] == user_id), None)
        if entry:
            entry["value"] = value
        else:
            c.leaderboard.append({"user_id": user_id, "value": value, "rank": 0})
        c.leaderboard.sort(key=lambda x: x["value"], reverse=True)
        for i, e in enumerate(c.leaderboard):
            e["rank"] = i + 1
        return {"challenge_id": challenge_id, "user_id": user_id, "value": value}

    def get(self, challenge_id: str) -> dict[str, Any]:
        c = self._challenges.get(challenge_id)
        if not c:
            raise KeyError(challenge_id)
        return asdict(c)

    def list_active(self) -> list[dict[str, Any]]:
        now = datetime.now(UTC).isoformat()
        return [asdict(c) for c in self._challenges.values() if c.is_active and c.end_time >= now]


class Leaderboard:
    """Global ranking board with friend lists."""

    def __init__(self) -> None:
        self._global: list[dict[str, Any]] = []
        self._friendships: dict[str, list[str]] = {}

    def update(self, user_id: str, score_type: str, value: float) -> dict[str, Any]:
        entry = next((e for e in self._global if e["user_id"] == user_id), None)
        if entry:
            entry[score_type] = value
            entry["updated_at"] = datetime.now(UTC).isoformat()
        else:
            self._global.append(
                {
                    "user_id": user_id,
                    score_type: value,
                    "rank": 0,
                    "updated_at": datetime.now(UTC).isoformat(),
                }
            )
        self._global.sort(key=lambda x: x.get(score_type, 0), reverse=True)
        for i, e in enumerate(self._global):
            e["rank"] = i + 1
        return {
            "user_id": user_id,
            "rank": next((e["rank"] for e in self._global if e["user_id"] == user_id), 0),
        }

    def get_global(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        return self._global[offset : offset + limit]

    def add_friend(self, user_id: str, friend_id: str) -> dict[str, Any]:
        self._friendships.setdefault(user_id, [])
        if friend_id not in self._friendships[user_id]:
            self._friendships[user_id].append(friend_id)
        return {"user_id": user_id, "friend_id": friend_id, "added": True}

    def get_friends(self, user_id: str) -> list[dict[str, Any]]:
        friends = self._friendships.get(user_id, [])
        return [e for e in self._global if e["user_id"] in friends]


class RewardCatalog:
    """Unlockable rewards catalogue and redemption tracking."""

    def __init__(self) -> None:
        self._redeemed: dict[str, list[str]] = {}

    def get_unlockables(self, user_unlocked: list[str]) -> list[dict[str, Any]]:
        return [{**u, "owned": u["id"] in user_unlocked} for u in _UNLOCKABLES]

    def purchase(self, user_id: str, unlock_id: str, user_coins: int) -> dict[str, Any]:
        item = next((u for u in _UNLOCKABLES if u["id"] == unlock_id), None)
        if not item:
            raise KeyError(unlock_id)
        if user_coins < item["cost"]:
            return {
                "success": False,
                "error": "insufficient_coins",
                "required": item["cost"],
                "available": user_coins,
            }
        return {
            "success": True,
            "unlock_id": unlock_id,
            "coins_spent": item["cost"],
            "remaining_coins": user_coins - item["cost"],
        }

    def get_partner_rewards(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "partner_headspace",
                "partner": "Headspace",
                "description": "1 month free Headspace.",
                "cost": 2000,
                "type": RewardType.UNLOCK,
            },
            {
                "id": "partner_oura",
                "partner": "Oura Ring",
                "description": "10% off Oura Ring.",
                "cost": 1500,
                "type": RewardType.DISCOUNT,
            },
            {
                "id": "partner_calm",
                "partner": "Calm",
                "description": "3 months free Calm.",
                "cost": 2500,
                "type": RewardType.UNLOCK,
            },
        ]

    def redeem(self, user_id: str, reward_id: str) -> dict[str, Any]:
        self._redeemed.setdefault(user_id, []).append(reward_id)
        return {
            "redeemed": True,
            "reward_id": reward_id,
            "user_id": user_id,
            "redeemed_at": datetime.now(UTC).isoformat(),
        }


class GamificationSuite:
    """Facade over achievements, progression, skill trees, challenges, leaderboards, rewards."""

    def __init__(self) -> None:
        self._achievement_mgr = AchievementEvaluator()
        self._progression = ProgressionTracker()
        self._skill_trees = SkillTreeLibrary()
        self._challenges = ChallengeTracker()
        self._leaderboard = Leaderboard()
        self._rewards = RewardCatalog()

    def get_summary(self, user_id: str) -> dict[str, Any]:
        progress = self._progression.get_progress(user_id)
        return {
            "user_id": user_id,
            "level": progress.level,
            "current_xp": progress.current_xp,
            "total_xp": progress.total_xp,
            "wellness_coins": progress.wellness_coins,
            "current_streak": progress.current_streak,
            "longest_streak": progress.longest_streak,
            "achievements_count": len(progress.achievements),
            "skills_unlocked": len(progress.skill_nodes_unlocked),
            "active_challenges": len(progress.active_challenges),
            "completed_challenges": len(progress.completed_challenges),
            "next_level_xp": LEVEL_XP[min(progress.level, len(LEVEL_XP) - 1)],
        }

    @property
    def achievements(self) -> AchievementEvaluator:
        return self._achievement_mgr

    @property
    def progression(self) -> ProgressionTracker:
        return self._progression

    @property
    def skill_trees(self) -> SkillTreeLibrary:
        return self._skill_trees

    @property
    def challenges(self) -> ChallengeTracker:
        return self._challenges

    @property
    def leaderboard(self) -> Leaderboard:
        return self._leaderboard

    @property
    def rewards(self) -> RewardCatalog:
        return self._rewards
