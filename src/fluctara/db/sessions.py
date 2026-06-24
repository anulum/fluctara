# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sessions
"""SQLite-backed session store for entrainment session persistence."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    user_id TEXT,
    protocol_id TEXT,
    duration_s REAL DEFAULT 0.0,
    evs_grade TEXT,
    evs_avg REAL,
    evs_peak REAL,
    state_json TEXT DEFAULT '{}'
)
"""

_CREATE_RECORDING_TABLE = """
CREATE TABLE IF NOT EXISTS session_recordings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    t_s REAL NOT NULL,
    evs_score REAL,
    evs_verified INTEGER DEFAULT 0,
    phase_name TEXT,
    target_hz REAL,
    carrier_hz REAL,
    intensity REAL,
    hrv_rmssd REAL,
    hrv_coherence REAL,
    heart_rate REAL,
    eeg_delta REAL,
    eeg_theta REAL,
    eeg_alpha REAL,
    eeg_beta REAL,
    eeg_gamma REAL,
    extra_json TEXT DEFAULT '{}'
)
"""

_CREATE_RECORDING_IDX = """
CREATE INDEX IF NOT EXISTS idx_recording_session_t
ON session_recordings(session_id, t_s)
"""


@dataclass
class RecordingSample:
    """Single timestamped telemetry sample within a session recording."""

    t_s: float
    evs_score: float | None = None
    evs_verified: bool = False
    phase_name: str | None = None
    target_hz: float | None = None
    carrier_hz: float | None = None
    intensity: float | None = None
    hrv_rmssd: float | None = None
    hrv_coherence: float | None = None
    heart_rate: float | None = None
    eeg_delta: float | None = None
    eeg_theta: float | None = None
    eeg_alpha: float | None = None
    eeg_beta: float | None = None
    eeg_gamma: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Session:
    id: str
    created_at: str
    updated_at: str
    protocol_id: str | None = None
    duration_s: float = 0.0
    evs_grade: str | None = None
    evs_avg: float | None = None
    evs_peak: float | None = None
    state: dict[str, Any] = field(default_factory=dict)
    user_id: str | None = None


def _row_to_session(row: sqlite3.Row) -> Session:
    keys = row.keys()
    return Session(
        id=row["id"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        protocol_id=row["protocol_id"],
        duration_s=row["duration_s"],
        evs_grade=row["evs_grade"],
        evs_avg=row["evs_avg"],
        evs_peak=row["evs_peak"],
        state=json.loads(row["state_json"]) if row["state_json"] else {},
        user_id=row["user_id"] if "user_id" in keys else None,
    )


class SessionStore:
    """Lightweight SQLite session store. Thread-safe via check_same_thread=False."""

    def __init__(self, db_path: str | Path = ":memory:"):
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute(_CREATE_TABLE)
        self._conn.execute(_CREATE_RECORDING_TABLE)
        self._conn.execute(_CREATE_RECORDING_IDX)
        self._migrate_user_id()
        self._conn.commit()

    def _migrate_user_id(self) -> None:
        """Add the user_id column to sessions tables created before attribution."""
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(sessions)")}
        if "user_id" not in cols:
            self._conn.execute("ALTER TABLE sessions ADD COLUMN user_id TEXT")

    def create(
        self,
        protocol_id: str | None = None,
        state: dict[str, Any] | None = None,
        user_id: str | None = None,
    ) -> Session:
        now = datetime.now(UTC).isoformat()
        sid = uuid.uuid4().hex[:16]
        self._conn.execute(
            "INSERT INTO sessions (id, created_at, updated_at, user_id, protocol_id, state_json) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (sid, now, now, user_id, protocol_id, json.dumps(state or {})),
        )
        self._conn.commit()
        result = self.get(sid)
        assert result is not None  # just inserted
        return result

    def recording_aggregates(self, session_id: str) -> dict[str, float]:
        """Mean of each recorded telemetry channel, skipping nulls.

        Grounds the delivered parameters (beat frequency, intensity) and
        physiological summaries (HRV, EEG band powers) that feed the intelligence
        engines from what was actually played and measured during the session.
        """
        row = self._conn.execute(
            "SELECT AVG(target_hz) AS target_hz, AVG(intensity) AS intensity, "
            "AVG(hrv_rmssd) AS hrv_rmssd, AVG(hrv_coherence) AS hrv_coherence, "
            "AVG(eeg_delta) AS eeg_delta, AVG(eeg_theta) AS eeg_theta, "
            "AVG(eeg_alpha) AS eeg_alpha, AVG(eeg_beta) AS eeg_beta, "
            "AVG(eeg_gamma) AS eeg_gamma "
            "FROM session_recordings WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if row is None:
            return {}
        return {k: v for k, v in dict(row).items() if v is not None}

    def get(self, session_id: str) -> Session | None:
        row = self._conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return _row_to_session(row) if row else None

    def list_recent(self, limit: int = 20) -> list[Session]:
        rows = self._conn.execute(
            "SELECT * FROM sessions ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_row_to_session(r) for r in rows]

    def list_recent_for_user(self, user_id: str, limit: int = 20) -> list[Session]:
        """The most recent sessions attributed to one user, newest first.

        Legacy unattributed sessions (``user_id IS NULL``) are excluded — a
        history list must never surface another account's, or orphaned, sessions.
        """
        rows = self._conn.execute(
            "SELECT * FROM sessions WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        return [_row_to_session(r) for r in rows]

    def update(
        self,
        session_id: str,
        duration_s: float | None = None,
        evs_grade: str | None = None,
        evs_avg: float | None = None,
        evs_peak: float | None = None,
        state: dict[str, Any] | None = None,
    ) -> Session | None:
        existing = self.get(session_id)
        if existing is None:
            return None

        sets = ["updated_at = ?"]
        vals: list[Any] = [datetime.now(UTC).isoformat()]

        if duration_s is not None:
            sets.append("duration_s = ?")
            vals.append(duration_s)
        if evs_grade is not None:
            sets.append("evs_grade = ?")
            vals.append(evs_grade)
        if evs_avg is not None:
            sets.append("evs_avg = ?")
            vals.append(evs_avg)
        if evs_peak is not None:
            sets.append("evs_peak = ?")
            vals.append(evs_peak)
        if state is not None:
            sets.append("state_json = ?")
            vals.append(json.dumps(state))

        vals.append(session_id)
        self._conn.execute(
            f"UPDATE sessions SET {', '.join(sets)} WHERE id = ?",  # noqa: S608
            vals,
        )
        self._conn.commit()
        return self.get(session_id)

    def delete(self, session_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        self._conn.commit()
        return cur.rowcount > 0

    def to_dict(self, session: Session) -> dict[str, Any]:
        d = asdict(session)
        d.pop("state", None)
        d["state"] = session.state
        return d

    # ── Recording ──────────────────────────────────────────────────

    def add_recording_sample(
        self,
        session_id: str,
        sample: RecordingSample,
    ) -> None:
        """Append a single telemetry sample to a session recording."""
        self._conn.execute(
            "INSERT INTO session_recordings "
            "(session_id, t_s, evs_score, evs_verified, phase_name, target_hz, "
            "carrier_hz, intensity, hrv_rmssd, hrv_coherence, heart_rate, "
            "eeg_delta, eeg_theta, eeg_alpha, eeg_beta, eeg_gamma, extra_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                sample.t_s,
                sample.evs_score,
                int(sample.evs_verified),
                sample.phase_name,
                sample.target_hz,
                sample.carrier_hz,
                sample.intensity,
                sample.hrv_rmssd,
                sample.hrv_coherence,
                sample.heart_rate,
                sample.eeg_delta,
                sample.eeg_theta,
                sample.eeg_alpha,
                sample.eeg_beta,
                sample.eeg_gamma,
                json.dumps(sample.extra) if sample.extra else "{}",
            ),
        )
        self._conn.commit()

    def add_recording_batch(
        self,
        session_id: str,
        samples: list[RecordingSample],
    ) -> int:
        """Append multiple telemetry samples in a single transaction."""
        rows = [
            (
                session_id,
                s.t_s,
                s.evs_score,
                int(s.evs_verified),
                s.phase_name,
                s.target_hz,
                s.carrier_hz,
                s.intensity,
                s.hrv_rmssd,
                s.hrv_coherence,
                s.heart_rate,
                s.eeg_delta,
                s.eeg_theta,
                s.eeg_alpha,
                s.eeg_beta,
                s.eeg_gamma,
                json.dumps(s.extra) if s.extra else "{}",
            )
            for s in samples
        ]
        self._conn.executemany(
            "INSERT INTO session_recordings "
            "(session_id, t_s, evs_score, evs_verified, phase_name, target_hz, "
            "carrier_hz, intensity, hrv_rmssd, hrv_coherence, heart_rate, "
            "eeg_delta, eeg_theta, eeg_alpha, eeg_beta, eeg_gamma, extra_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        self._conn.commit()
        return len(rows)

    def get_recording(
        self,
        session_id: str,
    ) -> list[RecordingSample]:
        """Retrieve the full recording timeline for a session."""
        rows = self._conn.execute(
            "SELECT * FROM session_recordings WHERE session_id = ? ORDER BY t_s",
            (session_id,),
        ).fetchall()
        return [
            RecordingSample(
                t_s=r["t_s"],
                evs_score=r["evs_score"],
                evs_verified=bool(r["evs_verified"]),
                phase_name=r["phase_name"],
                target_hz=r["target_hz"],
                carrier_hz=r["carrier_hz"],
                intensity=r["intensity"],
                hrv_rmssd=r["hrv_rmssd"],
                hrv_coherence=r["hrv_coherence"],
                heart_rate=r["heart_rate"],
                eeg_delta=r["eeg_delta"],
                eeg_theta=r["eeg_theta"],
                eeg_alpha=r["eeg_alpha"],
                eeg_beta=r["eeg_beta"],
                eeg_gamma=r["eeg_gamma"],
                extra=json.loads(r["extra_json"]) if r["extra_json"] else {},
            )
            for r in rows
        ]

    def recording_sample_count(self, session_id: str) -> int:
        """Count telemetry samples for a session."""
        row = self._conn.execute(
            "SELECT COUNT(*) as cnt FROM session_recordings WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        return row["cnt"] if row else 0

    def delete_recording(self, session_id: str) -> int:
        """Delete all recording samples for a session."""
        cur = self._conn.execute(
            "DELETE FROM session_recordings WHERE session_id = ?",
            (session_id,),
        )
        self._conn.commit()
        return cur.rowcount

    def recording_sample_to_dict(self, sample: RecordingSample) -> dict[str, Any]:
        """Serialise a RecordingSample to a JSON-safe dict."""
        return asdict(sample)

    def close(self) -> None:
        self._conn.close()
