# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The account's latest scored sessions in chronological order
"""Read an exact session history window across UTC and older timestamp formats."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from heapq import nlargest

from fluctara.session_time import as_utc, session_instant

# SessionStore writes UTC ISO text with zero or six fractional digits. Pad whole
# seconds to keep equal instants together. Convert other offsets before limiting.
# SQLite uses the index only for the same expression, so the query repeats it.
CREATE_SCORE_INDEX = """
CREATE INDEX IF NOT EXISTS idx_session_owner_score_utc ON sessions(
    user_id,
    CASE WHEN created_at GLOB '????-??-??T??:??:??+00:00'
         THEN substr(created_at, 1, 19) || '.000000+00:00'
         WHEN created_at GLOB '????-??-??T??:??:??.??????+00:00' THEN created_at
    END
) WHERE evs_avg IS NOT NULL AND protocol_id IS NOT NULL
"""

# Two indexed ranges in one read snapshot. Inspect the exceptional rows first,
# then stream the writer's usual timestamps from the cutoff backwards.
_SCORES = """
WITH scores AS (
    SELECT rowid AS seq, protocol_id, created_at, duration_s, evs_avg,
    CASE WHEN created_at GLOB '????-??-??T??:??:??+00:00'
         THEN substr(created_at, 1, 19) || '.000000+00:00'
         WHEN created_at GLOB '????-??-??T??:??:??.??????+00:00' THEN created_at
    END AS utc_key
    FROM sessions
    WHERE user_id = ? AND protocol_id IS NOT NULL AND trim(protocol_id) <> ''
      AND evs_avg BETWEEN 0 AND 100 AND duration_s BETWEEN ? AND ?
)
SELECT * FROM scores WHERE utc_key IS NULL
UNION ALL
SELECT * FROM scores WHERE utc_key <= ?
ORDER BY utc_key DESC NULLS FIRST, seq DESC
"""


@dataclass(frozen=True, slots=True)
class SessionScore:
    """A reported score with its original timestamp and the corresponding UTC start."""

    protocol_id: str
    created_at: str
    duration_s: float
    evs_avg: float
    instant: datetime


def _eligible(
    rows: sqlite3.Cursor, cutoff: datetime, limit: int
) -> Iterator[tuple[datetime, int, SessionScore]]:
    """Read all exceptional times and at most one window of valid ordered times."""
    for seq, protocol, created, duration, score, utc_key in rows:
        start = session_instant(created)
        if start is None or start > cutoff:
            continue
        yield start, seq, SessionScore(protocol, created, duration, score, start)
        if utc_key is not None:
            limit -= 1
            if limit == 0:
                return


def recent_scores(
    conn: sqlite3.Connection,
    user_id: str,
    limit: int,
    duration_range_s: tuple[float, float],
    through: datetime,
) -> list[SessionScore]:
    """Choose by absolute start and insertion order, then replay oldest first."""
    if limit <= 0:
        return []
    cutoff = as_utc(through)
    bound = cutoff.isoformat(timespec="microseconds")
    rows = conn.execute(_SCORES, (user_id, *duration_range_s, bound))
    latest = nlargest(limit, _eligible(rows, cutoff, limit))
    return [score for _, _, score in reversed(latest)]
