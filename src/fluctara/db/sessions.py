# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sessions
"""SQLite-backed session store for entrainment session persistence.

The store holds a single SQLite connection that the API shares across its worker
threads (``check_same_thread=False``). A bare shared connection is not
thread-safe — concurrent ``execute``/``commit`` calls interleave transactions
and raise ``sqlite3.ProgrammingError`` — so every database access here is
serialised by a reentrant lock, and the connection additionally enables a busy
timeout and write-ahead logging.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fluctara.db.session_scores import CREATE_SCORE_INDEX, SessionScore, recent_scores
from fluctara.platform.sqlite_paths import close_with_owner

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

_INSERT_SESSION = (
    "INSERT INTO sessions "
    "(id, created_at, updated_at, user_id, protocol_id, state_json) "
    "VALUES (?, ?, ?, ?, ?, ?)"
)

_INSERT_RECORDING = (
    "INSERT INTO session_recordings "
    "(session_id, t_s, evs_score, evs_verified, phase_name, target_hz, "
    "carrier_hz, intensity, hrv_rmssd, hrv_coherence, heart_rate, "
    "eeg_delta, eeg_theta, eeg_alpha, eeg_beta, eeg_gamma, extra_json) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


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
    """Persisted entrainment session header and its delivered/measured summary."""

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
    """Read the header and saved state, including rows that predate account attribution."""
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


def _recording_row(session_id: str, sample: RecordingSample) -> tuple[Any, ...]:
    """Bind one recording sample in the column order of the session recording insert."""
    return (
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
    )


class SessionStore:
    """Thread-safe SQLite store for sessions and their telemetry recordings.

    The single SQLite connection is shared across API worker threads, so every
    public method serialises its database access through a reentrant lock; the
    connection also enables a busy timeout and (for file-backed databases)
    write-ahead logging. Methods keep their existing signatures — the locking is
    internal and transparent to callers.
    """

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        """Open the store at ``db_path`` (default in-memory) and ensure the schema."""
        self._db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        close_with_owner(self, self._conn)
        self._conn.row_factory = sqlite3.Row
        self._configure_connection()
        with self._lock:
            self._conn.execute(_CREATE_TABLE)
            self._conn.execute(_CREATE_RECORDING_TABLE)
            self._conn.execute(_CREATE_RECORDING_IDX)
            self._migrate_user_id()
            self._conn.execute(CREATE_SCORE_INDEX)
            self._conn.commit()

    def _configure_connection(self) -> None:
        """Enable foreign keys, a busy timeout, and WAL for file-backed stores.

        Foreign keys enforce the recording → session cascade. The busy timeout
        lets a contending writer wait for the lock rather than raising
        ``database is locked`` on first contention; write-ahead logging keeps
        readers non-blocking and survives a crash mid-transaction. WAL is skipped
        for an in-memory database, which has a single owner and does not use it.
        """
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA busy_timeout = 5000")
        if self._db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")

    @contextmanager
    def _locked(self) -> Iterator[sqlite3.Connection]:
        """Yield the shared connection while holding the store's reentrant lock."""
        with self._lock:
            yield self._conn

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        """Roll back refused writes without committing an enclosing reservation.

        A failed batch may have inserted a prefix. A savepoint isolates that
        prefix even if the caller catches the refusal and keeps working.
        """
        with self._locked() as conn:
            if not conn.in_transaction:
                with conn:
                    yield conn
                return
            conn.execute("SAVEPOINT session_write")
            try:
                yield conn
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK TO session_write")
                    conn.execute("RELEASE session_write")
                raise
            conn.execute("RELEASE session_write")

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
        """Insert a new session and return the persisted row.

        Parameters
        ----------
        protocol_id : str | None
            Identifier of the protocol/preset that produced the session.
        state : dict[str, Any] | None
            Opaque session state stored as JSON.
        user_id : str | None
            Owning account, or ``None`` for an unattributed session.

        Returns
        -------
        Session
            The freshly inserted session, read back under the same lock.
        """
        now = datetime.now(UTC).isoformat()
        sid = uuid.uuid4().hex[:16]
        with self._write() as conn:
            conn.execute(
                _INSERT_SESSION,
                (sid, now, now, user_id, protocol_id, json.dumps(state or {})),
            )
            result = self.get(sid)
        assert result is not None  # just inserted
        return result

    def recording_aggregates(self, session_id: str) -> dict[str, float]:
        """Mean of each recorded telemetry channel, skipping nulls.

        Grounds the delivered parameters (beat frequency, intensity) and
        physiological summaries (HRV, EEG band powers) that feed the intelligence
        engines from what was actually played and measured during the session.

        Parameters
        ----------
        session_id : str
            Session whose recording samples are averaged.

        Returns
        -------
        dict[str, float]
            Channel name → mean over non-null samples; empty when no samples.
        """
        with self._locked() as conn:
            row = conn.execute(
                "SELECT AVG(target_hz) AS target_hz, AVG(intensity) AS intensity, "
                "AVG(hrv_rmssd) AS hrv_rmssd, AVG(hrv_coherence) AS hrv_coherence, "
                "AVG(eeg_delta) AS eeg_delta, AVG(eeg_theta) AS eeg_theta, "
                "AVG(eeg_alpha) AS eeg_alpha, AVG(eeg_beta) AS eeg_beta, "
                "AVG(eeg_gamma) AS eeg_gamma "
                "FROM session_recordings WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        # An aggregate SELECT always returns one row (all-NULL when there are no
        # samples), which the null filter collapses to an empty mapping.
        return {k: v for k, v in dict(row).items() if v is not None}

    def get(self, session_id: str) -> Session | None:
        """Return the session for ``session_id``, or ``None`` when absent."""
        with self._locked() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return _row_to_session(row) if row else None

    def list_recent(self, limit: int = 20) -> list[Session]:
        """Return the most recent sessions across all users, newest first."""
        with self._locked() as conn:
            rows = conn.execute(
                "SELECT * FROM sessions ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [_row_to_session(r) for r in rows]

    def list_recent_for_user(
        self, user_id: str, limit: int = 20, since: datetime | None = None
    ) -> list[Session]:
        """Return the most recent sessions attributed to one user, newest first.

        Legacy unattributed sessions (``user_id IS NULL``) are excluded — a
        history list must never surface another account's, or orphaned, sessions.

        Parameters
        ----------
        user_id : str
            Owning account whose sessions are listed.
        limit : int
            Maximum number of rows to return.
        since : datetime | None
            Aware UTC moment; earlier sessions are left out. None lists all of them.

        Returns
        -------
        list[Session]
            Owner-scoped sessions, most recent first.
        """
        with self._locked() as conn:
            rows = conn.execute(
                "SELECT * FROM sessions WHERE user_id = ? AND created_at >= ? "
                "ORDER BY created_at DESC LIMIT ?",
                (user_id, "" if since is None else since.isoformat(), limit),
            ).fetchall()
        return [_row_to_session(r) for r in rows]

    def recent_scores_for_user(
        self, user_id: str, limit: int, duration_range_s: tuple[float, float], *, through: datetime
    ) -> list[SessionScore]:
        """Read the caller's latest eligible scores, returned oldest first for replay.

        Filter by the UTC start time through the requested instant before
        applying the limit. A supplied zero is a score. Unscored sessions,
        cleared scores and unattributed rows cannot enter the history.
        No session state, recording or other account's data is loaded.
        """
        with self._locked() as conn:
            return recent_scores(conn, user_id, limit, duration_range_s, through)

    @contextmanager
    def score_transaction(self) -> Iterator[None]:
        """Order a score or recording write and its consent check before a concurrent purge.

        The file reservation spans the downstream writes. Other processes must
        finish this transaction before they can clear the owner's session rows.
        The reentrant lock keeps this connection private until commit or rollback.
        """
        with self._locked() as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            yield

    def update(
        self,
        session_id: str,
        duration_s: float | None = None,
        evs_grade: str | None = None,
        evs_avg: float | None = None,
        evs_peak: float | None = None,
        state: dict[str, Any] | None = None,
    ) -> Session | None:
        """Patch the supplied fields of a session and return the updated row.

        Only non-``None`` arguments are written; ``updated_at`` is always
        refreshed. Returns ``None`` when the session does not exist.
        """
        state_json = None if state is None else json.dumps(state)
        with self._write() as conn:
            if self.get(session_id) is None:
                return None
            conn.execute(
                "UPDATE sessions SET updated_at = ?, duration_s = COALESCE(?, duration_s), "
                "evs_grade = COALESCE(?, evs_grade), evs_avg = COALESCE(?, evs_avg), "
                "evs_peak = COALESCE(?, evs_peak), state_json = COALESCE(?, state_json) "
                "WHERE id = ?",
                (
                    datetime.now(UTC).isoformat(),
                    duration_s,
                    evs_grade,
                    evs_avg,
                    evs_peak,
                    state_json,
                    session_id,
                ),
            )
            return self.get(session_id)

    def delete(self, session_id: str) -> bool:
        """Delete a session (and, via cascade, its recordings). Return whether a row went."""
        with self._write() as conn:
            cur = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            return cur.rowcount > 0

    def to_dict(self, session: Session) -> dict[str, Any]:
        """Serialise a :class:`Session` to a JSON-safe dict with parsed state."""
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
        self.add_recording_batch(session_id, [sample])

    def add_recording_batch(
        self,
        session_id: str,
        samples: list[RecordingSample],
    ) -> int:
        """Append the entire batch atomically in the current or a new transaction.

        Parameters
        ----------
        session_id : str
            Session to which the operation belongs.
        samples : list[RecordingSample]
            Recording samples to append together.

        Returns
        -------
        int
            The number of samples inserted.
        """
        rows = [_recording_row(session_id, s) for s in samples]
        with self._write() as conn:
            conn.executemany(_INSERT_RECORDING, rows)
        return len(rows)

    def get_recording(
        self,
        session_id: str,
    ) -> list[RecordingSample]:
        """Retrieve the full recording timeline for a session, ordered by time."""
        with self._locked() as conn:
            rows = conn.execute(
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
        with self._locked() as conn:
            row = conn.execute(
                "SELECT COUNT(*) as cnt FROM session_recordings WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        return row["cnt"] if row else 0

    def forget_recordings(self, user_id: str) -> int:
        """Erase samples and scores while keeping each protocol and its ordinary progress."""
        with self._write() as conn:
            samples = conn.execute(
                "DELETE FROM session_recordings WHERE session_id IN "
                "(SELECT id FROM sessions WHERE user_id = ?)",
                (user_id,),
            ).rowcount
            scores = conn.execute(
                "UPDATE sessions SET evs_grade = NULL, evs_avg = NULL, evs_peak = NULL, "
                "state_json = json_remove(state_json, '$.intelligence_fed') "
                "WHERE user_id = ? AND (evs_grade IS NOT NULL OR evs_avg IS NOT NULL "
                "OR evs_peak IS NOT NULL)",
                (user_id,),
            ).rowcount
            return samples + scores

    def delete_recording(self, session_id: str) -> int:
        """Delete all recording samples for a session and return how many went."""
        with self._write() as conn:
            cur = conn.execute(
                "DELETE FROM session_recordings WHERE session_id = ?",
                (session_id,),
            )
            return cur.rowcount

    def recording_sample_to_dict(self, sample: RecordingSample) -> dict[str, Any]:
        """Serialise a RecordingSample to a JSON-safe dict."""
        return asdict(sample)

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()
