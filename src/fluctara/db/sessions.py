# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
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
    protocol_id TEXT,
    duration_s REAL DEFAULT 0.0,
    evs_grade TEXT,
    evs_avg REAL,
    evs_peak REAL,
    state_json TEXT DEFAULT '{}'
)
"""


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


def _row_to_session(row: sqlite3.Row) -> Session:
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
    )


class SessionStore:
    """Lightweight SQLite session store. Thread-safe via check_same_thread=False."""

    def __init__(self, db_path: str | Path = ":memory:"):
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(_CREATE_TABLE)
        self._conn.commit()

    def create(
        self,
        protocol_id: str | None = None,
        state: dict[str, Any] | None = None,
    ) -> Session:
        now = datetime.now(UTC).isoformat()
        sid = uuid.uuid4().hex[:16]
        self._conn.execute(
            "INSERT INTO sessions (id, created_at, updated_at, protocol_id, state_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (sid, now, now, protocol_id, json.dumps(state or {})),
        )
        self._conn.commit()
        result = self.get(sid)
        assert result is not None  # just inserted
        return result

    def get(self, session_id: str) -> Session | None:
        row = self._conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return _row_to_session(row) if row else None

    def list_recent(self, limit: int = 20) -> list[Session]:
        rows = self._conn.execute(
            "SELECT * FROM sessions ORDER BY created_at DESC LIMIT ?", (limit,)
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

    def close(self) -> None:
        self._conn.close()
