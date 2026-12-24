# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unfinished consent erasure
"""Operational state beside consent decisions, separate from consent evidence."""

from __future__ import annotations

from fluctara.privacy._rights_db import RightsDatabase


class CleanupJournal(RightsDatabase):
    """Keep only the account, purpose and time until every store has finished."""

    def _enqueue_cleanup(self, user: str, purpose: str) -> None:
        """Write inside the transaction that owns the decision."""
        self._conn.execute(
            """INSERT INTO rights_pending_cleanup(subject_id,purpose_id,requested_at)
               VALUES(?,?,?) ON CONFLICT(subject_id,purpose_id) DO NOTHING""",
            (user, purpose, self._timestamp()),
        )

    def repeat_cleanup(self, user: str, purpose: str) -> None:
        """Track an explicit retry even for a denial recorded by an older server."""
        with self._lock, self._conn:
            self._enqueue_cleanup(user, purpose)

    def pending_purposes(self, user: str) -> set[str]:
        """Return the unresolved purposes of one authenticated account."""
        with self._lock:
            return {
                row[0]
                for row in self._conn.execute(
                    "SELECT purpose_id FROM rights_pending_cleanup WHERE subject_id=?", (user,)
                )
            }

    def pending_cleanups(self) -> list[tuple[str, str]]:
        """Snapshot outstanding work without holding a database lock during deletion."""
        with self._lock:
            return [
                (row[0], row[1])
                for row in self._conn.execute(
                    "SELECT subject_id,purpose_id FROM rights_pending_cleanup ORDER BY requested_at"
                )
            ]

    def finish_cleanup(self, user: str, purpose: str) -> None:
        """Acknowledge the current erasure under the same reservation as a new grant."""
        with self._lock, self._conn:
            self._conn.execute(
                "DELETE FROM rights_pending_cleanup WHERE subject_id=? AND purpose_id=?",
                (user, purpose),
            )
