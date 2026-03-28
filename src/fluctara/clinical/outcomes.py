# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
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
    timestamp TEXT NOT NULL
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
        self._conn.commit()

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
    ) -> SessionOutcome:
        sid = uuid.uuid4().hex[:16]
        now = datetime.now(UTC).isoformat()
        self._conn.execute(
            "INSERT INTO outcomes "
            "(session_id, protocol_id, duration_s, evs_grade, evs_avg, evs_peak, "
            "band_powers_json, hrv_json, adaptation_count, timestamp) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
            ),
        )
        self._conn.commit()
        result = self.get(sid)
        assert result is not None  # just inserted
        return result

    def get(self, session_id: str) -> SessionOutcome | None:
        row = self._conn.execute(
            "SELECT * FROM outcomes WHERE session_id = ?", (session_id,)
        ).fetchone()
        return _row_to_outcome(row) if row else None

    def list_recent(self, limit: int = 20) -> list[SessionOutcome]:
        rows = self._conn.execute(
            "SELECT * FROM outcomes ORDER BY timestamp DESC, rowid DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [_row_to_outcome(r) for r in rows]

    def compliance_summary(self) -> dict[str, Any]:
        rows = self._conn.execute("SELECT * FROM outcomes ORDER BY timestamp DESC").fetchall()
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
