# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reward achievements
"""The achievement catalogue and an account's view of it.

Achievements are defined here, in code, and an account's earned identifiers are stored by
the server. A client never reports the statistics an achievement is judged on; each
``requirement`` names the server-side count it is evaluated against.

The server keeps the counts in :data:`SERVER_COUNTS` (completed sessions and the longest
streak, see :mod:`fluctara.rewards.listening`). Requirements naming any other count (focus
minutes, protocol variety, sleep sessions, connected devices, completed challenges, early
sign-up) have no server-side count yet: programmes carry no focus, calm or sleep category,
device connections and challenge progress are reported by clients, and sign-up order is
not recorded. Those achievements are listed with ``evaluated`` false and cannot be earned.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any

SERVER_COUNTS = frozenset({"sessions", "streak"})
"""Requirement names the server counts: completed sessions and the longest streak in days."""


class AchievementCategory(StrEnum):
    """Theme an achievement belongs to."""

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
    """How rarely an achievement is expected to be earned."""

    COMMON = "common"
    UNCOMMON = "uncommon"
    RARE = "rare"
    EPIC = "epic"
    LEGENDARY = "legendary"


@dataclass(frozen=True, slots=True)
class Achievement:
    """One catalogue achievement.

    Attributes
    ----------
    id : str
        Identity and presentation.
    name : str
        Identity and presentation.
    description : str
        Identity and presentation.
    category : AchievementCategory
        Classification.
    rarity : AchievementRarity
        Classification.
    xp_reward : int
        What earning it adds to the account.
    coin_reward : int
        What earning it adds to the account.
    icon : str
        Identity and presentation.
    requirement : dict[str, int | bool]
        The server-side count and the threshold it must reach.
    hidden : bool
        Listed only once earned, unless hidden entries are requested.
    """

    id: str
    name: str
    description: str
    category: AchievementCategory
    rarity: AchievementRarity
    xp_reward: int
    coin_reward: int
    icon: str
    requirement: dict[str, int | bool]
    hidden: bool = False

    @property
    def evaluated(self) -> bool:
        """Whether every count in ``requirement`` is one the server keeps."""
        return set(self.requirement) <= SERVER_COUNTS

    def to_dict(self) -> dict[str, Any]:
        """Return the wire representation, including ``evaluated``."""
        return {**asdict(self), "evaluated": self.evaluated}


ACHIEVEMENTS: tuple[Achievement, ...] = (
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
        "challenge_finisher",
        "Challenge Finisher",
        "Complete a challenge.",
        AchievementCategory.CHALLENGES,
        AchievementRarity.RARE,
        500,
        100,
        "🥇",
        {"challenges_completed": 1},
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
)
"""Every achievement, in presentation order."""


def achievement_catalogue(*, include_hidden: bool = False) -> list[dict[str, Any]]:
    """Return the catalogue, without hidden achievements unless ``include_hidden``."""
    return [a.to_dict() for a in ACHIEVEMENTS if include_hidden or not a.hidden]


def newly_earned(earned_ids: Collection[str], counts: Mapping[str, int]) -> list[Achievement]:
    """Return the evaluated achievements not in ``earned_ids`` whose thresholds ``counts`` meet.

    ``counts`` maps each name in :data:`SERVER_COUNTS` to the account's current value.
    """
    earned = set(earned_ids)
    return [
        a
        for a in ACHIEVEMENTS
        if a.evaluated
        and a.id not in earned
        and all(counts[name] >= int(threshold) for name, threshold in a.requirement.items())
    ]


def achievements_for_account(earned_ids: Collection[str]) -> list[dict[str, Any]]:
    """Return the catalogue as one account sees it, each entry flagged ``earned``.

    A hidden achievement is listed only when the account has earned it; identifiers that
    are not in the catalogue are ignored.
    """
    earned = set(earned_ids)
    return [
        {**a.to_dict(), "earned": a.id in earned}
        for a in ACHIEVEMENTS
        if not a.hidden or a.id in earned
    ]
