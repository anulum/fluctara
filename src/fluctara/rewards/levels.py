# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reward levels
"""The level curve: cumulative XP required for each level, and the level an XP total reaches.

Level ``n`` is reached at ``LEVEL_XP[n - 1]`` total XP, so level 1 starts at 0 XP and the
top level is :data:`MAX_LEVEL`. Every surface that reports a level derives it from this
table; a level stored alongside XP is never trusted.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

LEVEL_XP: tuple[int, ...] = (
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
    68000,
    80000,
)
"""Cumulative XP required for levels 1 to 20; strictly increasing."""

MAX_LEVEL = len(LEVEL_XP)
"""The highest level."""


@dataclass(frozen=True, slots=True)
class LevelThreshold:
    """One level of the curve.

    Attributes
    ----------
    level : int
        The level number, starting at 1.
    xp_required : int
        Cumulative XP at which the level is reached.
    xp_to_next : int
        XP between this level and the next; 0 at :data:`MAX_LEVEL`.
    """

    level: int
    xp_required: int
    xp_to_next: int


def level_for_xp(total_xp: int) -> int:
    """Return the level reached with ``total_xp``; a negative total is level 1."""
    return max(1, bisect_right(LEVEL_XP, total_xp))


def level_thresholds() -> list[LevelThreshold]:
    """Return every level of the curve in ascending order."""
    return [
        LevelThreshold(
            level=index + 1,
            xp_required=required,
            xp_to_next=LEVEL_XP[index + 1] - required if index + 1 < MAX_LEVEL else 0,
        )
        for index, required in enumerate(LEVEL_XP)
    ]
