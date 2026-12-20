# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Legacy ARSIS outcome annotations
"""Retain known synthetic ARSIS rows while excluding them from clinical reads."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

_CREATE_ANNOTATIONS = """
CREATE TABLE IF NOT EXISTS arsis_synthetic_outcomes (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    source TEXT NOT NULL CHECK(source = 'legacy_arsis_profile')
)
"""


def annotate_legacy_arsis(conn: sqlite3.Connection, db_path: str | Path) -> None:
    """Add separate annotations for outcomes linked to pre-upgrade ARSIS profiles.

    The original outcomes and profile JSON are never edited or removed. Only
    exact session-ID, owner, protocol and duration matches qualify. The old
    writer retained all metadata IDs but only its last 50 outcome snapshots;
    both links are used. New session_metadata entries are not legacy links.
    Missing links remain unknown; absence of an annotation proves no validity.
    Restart trackers after restoring historical profile/outcome databases.

    Parameters
    ----------
    conn : sqlite3.Connection
        Writable outcome SQLite connection; new annotations participate in its
        caller-managed transaction.
    db_path : str | Path
        SQLite file path, or :memory: for a process-local database.

    Notes
    -----
    ``sqlite3.Error`` — An existing profile/outcome database cannot be read or
    annotated.

    ``ValueError, KeyError or TypeError`` — Stored profile JSON or its required
    legacy link fields are malformed.
    """
    conn.execute(_CREATE_ANNOTATIONS)
    if str(db_path) == ":memory:":
        return
    profiles_path = Path(db_path).resolve().parent / "arsis_profiles.db"
    if not profiles_path.is_file():
        return
    profiles = sqlite3.connect(f"{profiles_path.as_uri()}?mode=ro", uri=True)
    try:
        exists = profiles.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'arsis_profiles'"
        ).fetchone()
        if not exists:
            return
        for owner, snapshot in profiles.execute("SELECT user_id, profile_json FROM arsis_profiles"):
            data: dict[str, Any] = json.loads(snapshot)
            for session in data.get("session_history", []):
                if "observation_source" not in session:
                    _annotate_link(
                        conn,
                        owner,
                        session["session_id"],
                        session["protocol"],
                        float(session["duration_minutes"]) * 60.0,
                    )
            for outcome in data.get("outcomes", []):
                _annotate_link(
                    conn,
                    owner,
                    outcome["session_id"],
                    outcome["protocol_id"],
                    outcome["duration_s"],
                )
    finally:
        profiles.close()


def _annotate_link(
    conn: sqlite3.Connection, owner: str, session_id: str, protocol: str, duration_s: float
) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO arsis_synthetic_outcomes (session_id, user_id, source) "
        "SELECT session_id, ?, 'legacy_arsis_profile' FROM outcomes "
        "WHERE session_id = ? AND protocol_id = ? AND duration_s = ? "
        "AND (user_id = ? OR user_id IS NULL)",
        (owner, session_id, protocol, duration_s, owner),
    )
