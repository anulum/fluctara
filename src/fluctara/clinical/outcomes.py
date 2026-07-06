# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Outcomes
"""Session outcome tracking and compliance summaries."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_CREATE_OUTCOMES = """
CREATE TABLE IF NOT EXISTS outcomes (
    session_id TEXT PRIMARY KEY,
    protocol_id TEXT NOT NULL,
    duration_s REAL NOT NULL,
    evs_grade TEXT,
    evs_avg REAL DEFAULT 0.0,
    evs_peak REAL DEFAULT 0.0,
    band_powers_json TEXT DEFAULT '{}',
    hrv_json TEXT,
    adaptation_count INTEGER DEFAULT 0,
    timestamp TEXT NOT NULL,
    user_id TEXT
)
"""


@dataclass(frozen=True)
class SessionOutcome:
    session_id: str
    protocol_id: str
    duration_s: float
    evs_grade: str
    evs_avg: float
    evs_peak: float
    band_powers_avg: dict[str, Any] = field(default_factory=dict)
    hrv_metrics: dict[str, Any] | None = None
    adaptation_count: int = 0
    timestamp: str = ""


def _row_to_outcome(row: sqlite3.Row) -> SessionOutcome:
    return SessionOutcome(
        session_id=row["session_id"],
        protocol_id=row["protocol_id"],
        duration_s=row["duration_s"],
        evs_grade=row["evs_grade"] or "F",
        evs_avg=row["evs_avg"] or 0.0,
        evs_peak=row["evs_peak"] or 0.0,
        band_powers_avg=json.loads(row["band_powers_json"]) if row["band_powers_json"] else {},
        hrv_metrics=json.loads(row["hrv_json"]) if row["hrv_json"] else None,
        adaptation_count=row["adaptation_count"],
        timestamp=row["timestamp"],
    )


class OutcomeTracker:
    def __init__(self, db_path: str | Path = ":memory:"):
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(_CREATE_OUTCOMES)
        self._migrate_user_id()
        self._conn.commit()

    def _migrate_user_id(self) -> None:
        """Add the ``user_id`` owner column to a pre-existing table.

        Legacy rows written before ownership existed keep a NULL owner and
        so are matched by no authenticated caller — they fail closed
        (invisible) rather than leaking.
        """
        columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(outcomes)")}
        if "user_id" not in columns:
            self._conn.execute("ALTER TABLE outcomes ADD COLUMN user_id TEXT")

    def record(
        self,
        protocol_id: str,
        duration_s: float,
        evs_grade: str = "F",
        evs_avg: float = 0.0,
        evs_peak: float = 0.0,
        band_powers_avg: dict[str, Any] | None = None,
        hrv_metrics: dict[str, Any] | None = None,
        adaptation_count: int = 0,
        user_id: str | None = None,
    ) -> SessionOutcome:
        sid = uuid.uuid4().hex[:16]
        now = datetime.now(UTC).isoformat()
        self._conn.execute(
            "INSERT INTO outcomes "
            "(session_id, protocol_id, duration_s, evs_grade, evs_avg, evs_peak, "
            "band_powers_json, hrv_json, adaptation_count, timestamp, user_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                sid,
                protocol_id,
                duration_s,
                evs_grade,
                evs_avg,
                evs_peak,
                json.dumps(band_powers_avg or {}),
                json.dumps(hrv_metrics) if hrv_metrics else None,
                adaptation_count,
                now,
                user_id,
            ),
        )
        self._conn.commit()
        result = self.get(sid)
        assert result is not None  # just inserted
        return result

    def get(self, session_id: str, user_id: str | None = None) -> SessionOutcome | None:
        if user_id is None:
            row = self._conn.execute(
                "SELECT * FROM outcomes WHERE session_id = ?", (session_id,)
            ).fetchone()
        else:
            row = self._conn.execute(
                "SELECT * FROM outcomes WHERE session_id = ? AND user_id = ?",
                (session_id, user_id),
            ).fetchone()
        return _row_to_outcome(row) if row else None

    def list_recent(self, limit: int = 20, user_id: str | None = None) -> list[SessionOutcome]:
        if user_id is None:
            rows = self._conn.execute(
                "SELECT * FROM outcomes ORDER BY timestamp DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM outcomes WHERE user_id = ? "
                "ORDER BY timestamp DESC, rowid DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [_row_to_outcome(r) for r in rows]

    def compliance_summary(self, user_id: str | None = None) -> dict[str, Any]:
        if user_id is None:
            rows = self._conn.execute("SELECT * FROM outcomes ORDER BY timestamp DESC").fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM outcomes WHERE user_id = ? ORDER BY timestamp DESC",
                (user_id,),
            ).fetchall()
        if not rows:
            return {
                "total_sessions": 0,
                "avg_duration": 0.0,
                "avg_evs": 0.0,
                "grade_distribution": {},
            }
        outcomes = [_row_to_outcome(r) for r in rows]
        total = len(outcomes)
        avg_dur = sum(o.duration_s for o in outcomes) / total
        avg_evs = sum(o.evs_avg for o in outcomes) / total
        grades: dict[str, int] = {}
        for o in outcomes:
            grades[o.evs_grade] = grades.get(o.evs_grade, 0) + 1
        return {
            "total_sessions": total,
            "avg_duration": round(avg_dur, 1),
            "avg_evs": round(avg_evs, 1),
            "grade_distribution": grades,
        }

    def to_dict(self, outcome: SessionOutcome) -> dict[str, Any]:
        return asdict(outcome)

    def close(self) -> None:
        self._conn.close()


# --- Adverse Event Tracking (clinical safety) ---

_CREATE_ADVERSE_EVENTS = """
CREATE TABLE IF NOT EXISTS adverse_events (
    id TEXT PRIMARY KEY,
    session_id TEXT,
    symptom TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'mild',
    timestamp TEXT NOT NULL,
    notes TEXT
)
"""


@dataclass(frozen=True)
class AdverseEvent:
    id: str
    session_id: str | None
    symptom: str
    severity: str  # mild, moderate, severe
    timestamp: str
    notes: str | None = None


class AdverseEventTracker:
    """Track adverse events (headache, dizziness, nausea) during/after sessions.

    Critical for clinical credibility — no entrainment platform tracks this.
    """

    VALID_SEVERITIES = ("mild", "moderate", "severe")

    def __init__(self, db_path: str | Path = ":memory:"):
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(_CREATE_ADVERSE_EVENTS)
        self._conn.commit()

    def record(
        self,
        symptom: str,
        severity: str = "mild",
        session_id: str | None = None,
        notes: str | None = None,
    ) -> AdverseEvent:
        if severity not in self.VALID_SEVERITIES:
            severity = "mild"
        ae_id = uuid.uuid4().hex[:16]
        now = datetime.now(UTC).isoformat()
        self._conn.execute(
            "INSERT INTO adverse_events (id, session_id, symptom, severity, timestamp, notes) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (ae_id, session_id, symptom, severity, now, notes),
        )
        self._conn.commit()
        return AdverseEvent(
            id=ae_id,
            session_id=session_id,
            symptom=symptom,
            severity=severity,
            timestamp=now,
            notes=notes,
        )

    def list_recent(self, limit: int = 50) -> list[AdverseEvent]:
        rows = self._conn.execute(
            "SELECT * FROM adverse_events ORDER BY timestamp DESC LIMIT ?", (limit,)
        ).fetchall()
        return [
            AdverseEvent(
                id=r["id"],
                session_id=r["session_id"],
                symptom=r["symptom"],
                severity=r["severity"],
                timestamp=r["timestamp"],
                notes=r["notes"],
            )
            for r in rows
        ]

    def rate(self, last_n_sessions: int = 50) -> dict[str, Any]:
        """Compute adverse event rate and severity distribution."""
        events = self.list_recent(last_n_sessions)
        if not events:
            return {"total": 0, "rate_pct": 0.0, "by_symptom": {}, "by_severity": {}}

        by_symptom: dict[str, int] = {}
        by_severity: dict[str, int] = {}
        for e in events:
            by_symptom[e.symptom] = by_symptom.get(e.symptom, 0) + 1
            by_severity[e.severity] = by_severity.get(e.severity, 0) + 1

        return {
            "total": len(events),
            "rate_pct": round(100.0 * len(events) / max(last_n_sessions, 1), 1),
            "by_symptom": by_symptom,
            "by_severity": by_severity,
        }

    def close(self) -> None:
        self._conn.close()
