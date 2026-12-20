# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reward leaderboard
"""Leaderboard rules: the display-name policy and ranking.

An account appears on a leaderboard only after it opts in with a display name. Rows carry
that name, the XP the server holds and the level derived from it; they never carry an
account identifier.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Any

from fluctara.refusals import RequestRefusal
from fluctara.rewards.levels import level_for_xp

DISPLAY_NAME_MIN = 2
"""Shortest display name, in characters after normalisation."""

DISPLAY_NAME_MAX = 32
"""Longest display name, in characters after normalisation."""

_REFUSED_CATEGORIES = frozenset({"Cc", "Cf", "Cn", "Co", "Cs", "Zl", "Zp"})


def normalise_display_name(raw: str) -> str:
    """Return the display name to publish for ``raw``.

    The name is NFKC-normalised and its whitespace collapsed to single spaces.

    Parameters
    ----------
    raw : str
        Display name before normalisation.

    Returns
    -------
    str
        Normalised name suitable for display.

    Raises
    ------
    RequestRefusal
        If the result is shorter than :data:`DISPLAY_NAME_MIN` or longer than
        :data:`DISPLAY_NAME_MAX`, contains control, format (including bidirectional and
        zero-width), private-use, surrogate or unassigned characters, or contains ``@`` —
        an address is never published as a name.
    """
    name = " ".join(unicodedata.normalize("NFKC", raw).split())
    if not DISPLAY_NAME_MIN <= len(name) <= DISPLAY_NAME_MAX:
        raise RequestRefusal(
            f"display name must be {DISPLAY_NAME_MIN} to {DISPLAY_NAME_MAX} characters"
        )
    if any(unicodedata.category(ch) in _REFUSED_CATEGORIES for ch in name):
        raise RequestRefusal("display name contains a control or invisible character")
    if "@" in name:
        raise RequestRefusal("display name must not contain '@'")
    return name


@dataclass(frozen=True, slots=True)
class Participant:
    """One opted-in account as the ranking sees it.

    Attributes
    ----------
    user_id : str
        Used only to mark the caller's own row; never published.
    display_name : str
        The name the account chose.
    total_xp : int
        XP held by the server.
    joined_at : str
        ISO-8601 opt-in time; earlier opt-in ranks first among equal XP.
    """

    user_id: str
    display_name: str
    total_xp: int
    joined_at: str


def ranked_rows(participants: list[Participant], caller_id: str) -> list[dict[str, Any]]:
    """Rank ``participants`` by XP and return the published rows.

    Equal XP shares a rank (standard competition ranking: 1, 2, 2, 4); within a shared rank
    earlier opt-in is listed first.
    """
    ordered = sorted(participants, key=lambda p: (-p.total_xp, p.joined_at, p.user_id))
    rows: list[dict[str, Any]] = []
    rank = 0
    previous_xp: int | None = None
    for position, participant in enumerate(ordered, start=1):
        if participant.total_xp != previous_xp:
            rank = position
            previous_xp = participant.total_xp
        rows.append(
            {
                "rank": rank,
                "display_name": participant.display_name,
                "xp": participant.total_xp,
                "level": level_for_xp(participant.total_xp),
                "is_you": participant.user_id == caller_id,
            }
        )
    return rows
