# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS profile persistence
"""Preserve legacy ARSIS history alongside sourced observations in SQLite."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict, dataclass, field, fields
from datetime import UTC, datetime
from typing import Any

from fluctara.clinical.outcomes import SessionOutcome
from fluctara.intelligence.arsis_observations import ScoreObservation
from fluctara.platform.sqlite_paths import close_with_owner

_OUTCOME_FIELDS = frozenset(item.name for item in fields(SessionOutcome))


@dataclass
class ARSISUserProfile:
    """Durable preferences, session metadata and separately sourced score observations.

    Legacy outcomes and effectiveness_scores are retained as unverified history.
    They never qualify as measurements or influence new recommendation ranks.
    Loaded outcome objects are compatibility views; original snapshots remain
    immutable history in exports, including omitted and unknown JSON fields.

    Attributes
    ----------
    user_id : str
        Owner of this durable profile; stored outcome row ownership is separate.
    preferred_goals : list[str]
        Stored canonical goal preference list, initially empty.
    circadian_preferences : dict[str, Any]
        Stored scheduling keys such as morning_goal, initially empty.
    sensitivity_profile : dict[str, float]
        Stored caller-defined scalar preferences without physiological interpretation.
    session_history : list[dict[str, Any]]
        Retained legacy history plus new session_metadata entries; completion is
        caller-reported.
    outcomes : list[SessionOutcome]
        Unverified legacy typed compatibility views; loaded exports retain original raw
        JSON.
    effectiveness_scores : dict[str, list[float]]
        Original legacy series of unknown provenance, excluded from new ranking.
    score_observations : list[ScoreObservation]
        Separately sourced bounded ratings and session rewards.
    retained_fields : dict[str, Any]
        Unknown original top-level profile fields preserved in exports.
    created_at : datetime
        Profile creation datetime, retained from storage or initialised in UTC.
    last_session : datetime | None
        Last recorded metadata datetime, or None before any session.
    total_sessions : int
        Recorded metadata count retained across restarts.
    """

    user_id: str
    preferred_goals: list[str] = field(default_factory=list)
    circadian_preferences: dict[str, Any] = field(default_factory=dict)
    sensitivity_profile: dict[str, float] = field(default_factory=dict)
    session_history: list[dict[str, Any]] = field(default_factory=list)
    outcomes: list[SessionOutcome] = field(default_factory=list)
    effectiveness_scores: dict[str, list[float]] = field(default_factory=dict)
    score_observations: list[ScoreObservation] = field(default_factory=list)
    retained_fields: dict[str, Any] = field(default_factory=dict, repr=False)
    _legacy_outcomes_json: list[dict[str, Any]] | None = field(default=None, repr=False)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    last_session: datetime | None = None
    total_sessions: int = 0

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable snapshot for durable storage.

        Returns
        -------
        dict[str, Any]
            JSON-compatible declared fields. Datetime fields use ISO 8601; legacy profile
            snapshots retain their original omitted and opaque fields.
        """
        return {
            **self.retained_fields,
            "user_id": self.user_id,
            "preferred_goals": list(self.preferred_goals),
            "circadian_preferences": dict(self.circadian_preferences),
            "sensitivity_profile": dict(self.sensitivity_profile),
            "session_history": list(self.session_history),
            "outcomes": (
                deepcopy(self._legacy_outcomes_json)
                if self._legacy_outcomes_json is not None
                else [asdict(o) for o in self.outcomes]
            ),
            "effectiveness_scores": {k: list(v) for k, v in self.effectiveness_scores.items()},
            "score_observations": [asdict(o) for o in self.score_observations],
            "created_at": self.created_at.isoformat(),
            "last_session": self.last_session.isoformat() if self.last_session else None,
            "total_sessions": self.total_sessions,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ARSISUserProfile:
        """Reconstruct a profile from its :meth:`to_dict` snapshot.

        Parameters
        ----------
        data : dict[str, Any]
            Decoded profile snapshot. Original legacy outcome JSON and unknown top-level
            fields are retained; malformed required data is refused.

        Returns
        -------
        ARSISUserProfile
            Profile with typed compatibility views and an independent raw legacy snapshot
            copy. Editing a loaded view does not rewrite original exported legacy outcomes.

        Raises
        ------
        ValueError
            Stored time, observation source or score fails reconstruction/validation.
        KeyError or TypeError
            Required profile/outcome fields are missing or malformed. Unknown legacy fields
            are retained.
        """
        last = data.get("last_session")
        created = data.get("created_at")
        return cls(
            user_id=data["user_id"],
            preferred_goals=list(data.get("preferred_goals", [])),
            circadian_preferences=dict(data.get("circadian_preferences", {})),
            sensitivity_profile=dict(data.get("sensitivity_profile", {})),
            session_history=list(data.get("session_history", [])),
            outcomes=[
                SessionOutcome(**{key: value for key, value in o.items() if key in _OUTCOME_FIELDS})
                for o in data.get("outcomes", [])
            ],
            _legacy_outcomes_json=deepcopy(data.get("outcomes", [])),
            effectiveness_scores={
                k: list(v) for k, v in data.get("effectiveness_scores", {}).items()
            },
            score_observations=[ScoreObservation(**o) for o in data.get("score_observations", [])],
            created_at=datetime.fromisoformat(created) if created else datetime.now(UTC),
            last_session=datetime.fromisoformat(last) if last else None,
            total_sessions=int(data.get("total_sessions", 0)),
            retained_fields={
                key: value
                for key, value in data.items()
                if key
                not in {
                    "user_id",
                    "preferred_goals",
                    "circadian_preferences",
                    "sensitivity_profile",
                    "session_history",
                    "outcomes",
                    "effectiveness_scores",
                    "score_observations",
                    "created_at",
                    "last_session",
                    "total_sessions",
                }
            },
        )


_CREATE_ARSIS_PROFILES = """
CREATE TABLE IF NOT EXISTS arsis_profiles (
    user_id TEXT PRIMARY KEY,
    profile_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""


class _ARSISProfileStore:
    """SQLite persistence for ARSIS per-user profiles (in-memory in dev/test)."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        close_with_owner(self, self._conn)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(_CREATE_ARSIS_PROFILES)
        self._conn.commit()

    @contextmanager
    def reserve_write(self) -> Iterator[None]:
        """Reserve before loading so another worker cannot restore withdrawn scores."""
        with self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            yield

    def save(self, profile: ARSISUserProfile) -> None:
        """Atomically persist a profile, rolling back a failed SQLite write."""
        with self._conn:
            self._conn.execute(
                "INSERT INTO arsis_profiles (user_id, profile_json, updated_at) "
                "VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET "
                "profile_json = excluded.profile_json, updated_at = excluded.updated_at",
                (profile.user_id, json.dumps(profile.to_dict()), datetime.now(UTC).isoformat()),
            )

    def load(self, user_id: str) -> ARSISUserProfile | None:
        row = self._conn.execute(
            "SELECT profile_json FROM arsis_profiles WHERE user_id = ?", (user_id,)
        ).fetchone()
        if row is None:
            return None
        return ARSISUserProfile.from_dict(json.loads(row["profile_json"]))

    def delete(self, user_id: str) -> bool:
        """Delete ``user_id``'s stored profile; ``True`` when there was one."""
        with self._conn:
            cursor = self._conn.execute("DELETE FROM arsis_profiles WHERE user_id = ?", (user_id,))
        return cursor.rowcount > 0

    def close(self) -> None:
        """Release this profile store's SQLite connection."""
        self._conn.close()
