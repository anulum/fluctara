# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reward challenges
"""Challenge templates, the stored challenge record and the view one account may see.

Operators create challenges; accounts join them and record their own progress. Progress
is self-reported, so a challenge credits no XP or coins, and every view says so through
``progress_source``. The view never lists other participants' account identifiers — it
shows how many joined and the caller's own standing.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

MAX_DURATION_DAYS = 92
"""Longest challenge window."""

MAX_TARGET = 10_000
"""Largest goal target."""

MAX_PROGRESS_STEP = 1_000.0
"""Largest amount one progress report may add."""


class ChallengeType(StrEnum):
    """Cadence or audience of a challenge."""

    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    COMMUNITY = "community"
    CORPORATE = "corporate"
    SEASONAL = "seasonal"


class ChallengeMetric(StrEnum):
    """What a challenge goal counts."""

    SESSIONS = "sessions"
    MINUTES = "minutes"


CHALLENGE_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "name": "7 Minutes to Calm",
        "description": "Complete one session of at least seven minutes today.",
        "type": ChallengeType.DAILY.value,
        "goal": {"metric": ChallengeMetric.SESSIONS.value, "target": 1},
        "duration_days": 1,
    },
    {
        "name": "Five Sessions This Week",
        "description": "Complete five sessions within seven days.",
        "type": ChallengeType.WEEKLY.value,
        "goal": {"metric": ChallengeMetric.SESSIONS.value, "target": 5},
        "duration_days": 7,
    },
    {
        "name": "Focus Fortnight",
        "description": "Spend 300 minutes in focus sessions within fourteen days.",
        "type": ChallengeType.COMMUNITY.value,
        "goal": {"metric": ChallengeMetric.MINUTES.value, "target": 300},
        "duration_days": 14,
    },
)
"""Ready-made bodies an operator can submit to create a challenge."""


def new_challenge_record(
    challenge_id: str,
    *,
    name: str,
    description: str,
    challenge_type: ChallengeType,
    metric: ChallengeMetric,
    target: int,
    duration_days: int,
    created_by: str,
    now: datetime,
) -> dict[str, Any]:
    """Build the stored record of a challenge that starts at ``now``."""
    return {
        "challenge_id": challenge_id,
        "name": name,
        "description": description,
        "type": challenge_type.value,
        "goal": {"metric": metric.value, "target": target},
        "starts_at": now.isoformat(),
        "ends_at": (now + timedelta(days=duration_days)).isoformat(),
        "created_by": created_by,
        "participants": {},
    }


def is_current(record: dict[str, Any]) -> bool:
    """Return whether ``record`` has the current shape (a window and a participant map).

    Records written before challenges were operator-created carry neither, were created by
    any account with any reward, and are not served.
    """
    return isinstance(record.get("ends_at"), str) and isinstance(record.get("participants"), dict)


def is_open(record: dict[str, Any], now: datetime) -> bool:
    """Return whether ``now`` falls inside the challenge window."""
    return (
        datetime.fromisoformat(record["starts_at"])
        <= now
        < datetime.fromisoformat(record["ends_at"])
    )


def challenge_view(record: dict[str, Any], caller_id: str, now: datetime) -> dict[str, Any]:
    """Return what ``caller_id`` may see of a challenge."""
    participants: dict[str, dict[str, Any]] = record["participants"]
    mine = participants.get(caller_id)
    target = int(record["goal"]["target"])
    return {
        "challenge_id": record["challenge_id"],
        "name": record["name"],
        "description": record["description"],
        "type": record["type"],
        "goal": record["goal"],
        "starts_at": record["starts_at"],
        "ends_at": record["ends_at"],
        "open": is_open(record, now),
        "participant_count": len(participants),
        "joined": mine is not None,
        "your_progress": None if mine is None else mine["progress"],
        "completed": None if mine is None else mine["progress"] >= target,
        "progress_source": "self_reported",
        "rewards_credited": False,
    }
