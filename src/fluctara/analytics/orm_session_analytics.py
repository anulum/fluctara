# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Session Analytics
"""ORM-backed session analytics — full replacement with persistent storage."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from fluctara.analytics.session_analytics import Goal, Insight, SessionRecord
from fluctara.analytics.windows import ReportWindow
from fluctara.db.orm.shared import GenericStore
from fluctara.db.persistent import PersistentEngineMixin


class ORMSessionAnalytics(PersistentEngineMixin):
    """Analytics engine with persistent storage.

    Stores session records, goals, and insights in GenericStore.
    Falls back to in-memory when no DB session is provided.
    """

    _engine_name = "analytics"
    _seal_at_rest = True
    _account_namespace = 5526093

    def __init__(self, db: Session | None = None) -> None:
        """Initialise the analytics store with an optional SQLAlchemy session."""
        self._init_persistent(db)

    def record_session(self, rec: SessionRecord) -> dict[str, Any]:
        """Persist one session record and generate any triggered insights."""
        data = asdict(rec)
        self._store("session", rec.session_id, data, user_id=rec.user_id)
        self._generate_insights(rec)
        return {"recorded": True, "session_id": rec.session_id}

    def _generate_insights(self, rec: SessionRecord) -> None:
        """Derive and PERSIST the insights the in-memory twin generates.

        Mirrors ``SessionAnalytics._generate_insights``: a milestone insight
        at 5/10/25/50/100 recorded sessions, and a completion-drop warning
        when the three most recent sessions are all incomplete. Without this
        the ORM-wired production routes never had any insight to serve —
        ``GET /insights`` was always empty and the dismiss success branch was
        dead (round-3 finding, api/v1/analytics.py:212).
        """
        count = self._count_entities("session", user_id=rec.user_id)
        if count in (5, 10, 25, 50, 100):
            self._store_insight(
                rec.user_id,
                insight_type="milestone",
                title=f"{count} Sessions Milestone",
                description=f"You've completed {count} sessions!",
                action_items=["Keep your streak going"],
            )
        if count >= 3:
            # _list_entities orders newest-first on the DB path but
            # insertion-order in the in-memory fallback — sort on the
            # server-stamped started_at so "most recent three" is
            # deterministic on both paths.
            sessions = self._list_entities("session", user_id=rec.user_id, limit=None)
            recent = sorted(sessions, key=lambda s: s.get("started_at") or "", reverse=True)[:3]
            if all(not s.get("completed") for s in recent):
                self._store_insight(
                    rec.user_id,
                    insight_type="warning",
                    title="Completion dropping",
                    description="Last 3 sessions incomplete. Try shorter protocols.",
                    action_items=["Try a 10-minute session", "Reduce distractions"],
                )

    def _store_insight(
        self,
        user_id: str,
        *,
        insight_type: str,
        title: str,
        description: str,
        action_items: list[str],
    ) -> None:
        insight = Insight(
            insight_id=uuid.uuid4().hex[:12],
            user_id=user_id,
            insight_type=insight_type,
            title=title,
            description=description,
            priority="high",
            action_items=action_items,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._store("insight", insight.insight_id, asdict(insight), user_id=user_id)

    def forget_biometrics(self, user_id: str) -> int:
        """Empty the readings of ``user_id``'s recorded sessions; returns how many changed.

        The sessions themselves (protocol, duration, ratings, tags) are the caller's reports
        and stay, as do the insights, which never use readings. The reservation waits for a
        session that is being recorded, so none is missed.
        """
        self.reserve_account(user_id)
        changed = 0
        for record in self._list_entities("session", user_id=user_id, limit=None):
            if record.get("biometrics"):
                record["biometrics"] = {}
                self._store("session", str(record["session_id"]), record, user_id=user_id)
                changed += 1
        self._commit()
        return changed

    def get_sessions(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """List up to ``limit`` session records owned by ``user_id``."""
        return self._list_entities("session", user_id=user_id, limit=limit)

    def create_goal(
        self,
        user_id: str,
        goal_type: str,
        target_value: float,
        unit: str = "sessions",
    ) -> dict[str, Any]:
        """Persist a new practice goal owned by ``user_id``."""
        gid = uuid.uuid4().hex[:16]
        goal = Goal(
            goal_id=gid,
            user_id=user_id,
            goal_type=goal_type,
            target_value=target_value,
            unit=unit,
        )
        data = asdict(goal)
        self._store("goal", gid, data, user_id=user_id)
        return data

    def get_goals(self, user_id: str) -> list[dict[str, Any]]:
        """List up to 100 stored practice goals owned by ``user_id``."""
        return self._list_entities("goal", user_id=user_id)

    def delete_goal(self, goal_id: str, user_id: str | None = None) -> bool:
        """Delete a goal by ID, scoped to ``user_id`` when provided."""
        if user_id is not None:
            return self._delete_owned("goal", goal_id, user_id)
        return self._delete("goal", goal_id)

    def session_count(self, user_id: str) -> int:
        """Count all stored session records owned by ``user_id``."""
        return self._count_entities("session", user_id=user_id)

    def get_history(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Return up to ``limit`` recent session records for ``user_id``."""
        return self._list_entities("session", user_id=user_id, limit=limit)

    def iter_sessions(self, user_id: str) -> Iterator[dict[str, Any]]:
        """Stream caller-owned records without retaining the entire decrypted history."""
        if self._db is None:
            yield from self._list_entities("session", user_id=user_id, limit=None)
            return
        statement = (
            select(GenericStore.data_json)
            .where(
                GenericStore.engine == self._engine_name,
                GenericStore.entity_type == "session",
                GenericStore.user_id == user_id,
            )
            .execution_options(yield_per=64)
        )
        with self._db.scalars(statement) as rows:
            for payload in rows:
                yield self._decode_payload(payload)

    def get_metrics(self, user_id: str, time_range: str = "month") -> dict[str, Any]:
        """Aggregate the selected UTC interval or the progress overview's newest 100."""
        recent = time_range == "recent_records"
        window = None if recent else ReportWindow.for_range(time_range)
        sessions = iter(self.get_history(user_id, 100)) if recent else self.iter_sessions(user_id)
        total = completed = seconds = 0
        for session in sessions:
            if window is not None and not window.includes(session.get("started_at")):
                continue
            total += 1
            completed += bool(session.get("completed"))
            seconds += session.get("duration_seconds", 0)
        return {
            "user_id": user_id,
            "time_range": time_range,
            "total_sessions": total,
            "completed_sessions": completed,
            "total_duration_min": round(seconds / 60, 1),
            "avg_duration_min": round(seconds / total / 60, 1) if total else 0,
            "completion_rate": round(completed / total, 2) if total else 0,
        }

    def get_trends(self, user_id: str, metric: str = "duration") -> dict[str, Any]:
        """Compare the older and newer halves of ``user_id``'s chronological sessions.

        Sessions are fetched without a silent cap and ordered chronologically
        (oldest first) by ``started_at`` so both the SQLAlchemy backend (which
        queries newest-first) and the in-memory fallback report consistent
        trend directions. Supported ``metric`` values are ``"duration"``
        (default), ``"completion"`` / ``"completion_rate"``, and
        ``"rating"`` / ``"post_rating"`` / ``"effectiveness"``.
        """
        sessions = self._list_entities("session", user_id=user_id, limit=None)
        chronological = list(reversed(sessions)) if self._db is not None else list(sessions)
        ordered = sorted(chronological, key=lambda s: str(s.get("started_at") or ""))
        if metric in ("completion", "completion_rate"):
            values = [1.0 if s.get("completed") else 0.0 for s in ordered]
        elif metric in ("rating", "post_rating", "effectiveness"):
            values = [float(s["post_rating"]) for s in ordered if s.get("post_rating") is not None]
        else:
            values = [float(s.get("duration_seconds", 0)) for s in ordered]
        if len(values) < 2:
            return {"metric": metric, "direction": "stable", "data_points": len(values)}
        half = len(values) // 2
        avg_first = sum(values[:half]) / half
        avg_second = sum(values[half:]) / (len(values) - half)
        if avg_second > avg_first:
            direction = "improving"
        elif avg_second < avg_first:
            direction = "declining"
        else:
            direction = "stable"
        return {"metric": metric, "direction": direction, "data_points": len(values)}

    def update_goal(
        self, user_id: str, goal_id: str, current_value: float
    ) -> dict[str, Any] | None:
        """Update progress on ``user_id``'s goal, returning ``None`` if absent or foreign."""
        # Owner-scoped: a foreign or unknown goal_id is indistinguishable
        # (None -> 404 at the route), never a cross-account write.
        goal = self._load_owned("goal", goal_id, user_id)
        if not goal:
            return None
        goal["current_value"] = current_value
        goal["achieved"] = current_value >= goal.get("target_value", 0)
        self._store("goal", goal_id, goal, user_id=user_id)
        return goal

    def get_insights(self, user_id: str, limit: int = 10) -> list[dict[str, Any]]:
        """Return up to ``limit`` persisted insights owned by ``user_id``."""
        return self._list_entities("insight", user_id=user_id, limit=limit)

    def dismiss_insight(self, user_id: str, insight_id: str) -> bool:
        """Delete one insight owned by ``user_id``, returning ``False`` if absent or foreign."""
        # Owner-scoped: dismissing a foreign insight id returns False (404),
        # identical to a nonexistent one.
        return self._delete_owned("insight", insight_id, user_id)


def forget_session_biometrics(user_id: str, db: Session) -> int:
    """Empty the readings of ``user_id``'s recorded analytics sessions; returns how many."""
    return ORMSessionAnalytics(db).forget_biometrics(user_id)
