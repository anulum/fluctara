# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Listening admission ledger
"""Atomic weekly listening allowances stored alongside existing billing data."""

from __future__ import annotations

import math
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fluctara.platform.membership import Tier, get_limits
from fluctara.platform.sqlite_paths import close_with_owner

#: Bounded prefetch and seek-reanchor allowance beyond ``duration_s`` (32 two-second chunks).
AMBIENT_ADMISSION_PREFETCH_SLACK_S = 64.0


class ListeningDenied(ValueError):
    """An admission conflicts with a prior intent or exceeds its allowance."""


@dataclass(frozen=True)
class ListeningUsage:
    """Free admissions in the UTC calendar week, including reserved starts."""

    used: int
    limit: int | None
    remaining: int | None
    resets_at: str


@dataclass(frozen=True)
class ListeningAdmission:
    """One durable account-bound permission to start the requested source."""

    admission_id: str
    user_id: str
    intent_id: str
    source_key: str
    duration_s: float
    tier: str
    status: str
    created_at: str


def _week(now: datetime) -> tuple[str, str]:
    if now.tzinfo is None:
        raise ValueError("Listening clock must be timezone-aware")
    utc = now.astimezone(UTC)
    start = (utc - timedelta(days=utc.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return start.isoformat(), (start + timedelta(days=7)).isoformat()


REFUND_PARTS = 2
"""A preparation gives its place back while less than one of two parts of it was served."""


class ListeningStore:
    """Serialise admission across threads and SQLite connections/workers."""

    def __init__(self, path: str) -> None:
        """Open the database at ``path`` and create the admission tables when missing.

        The parent directory is created for a file path.

        Parameters
        ----------
        path : str
            Existing billing database path, or :memory: for isolated tests.
        """
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(path, timeout=10, check_same_thread=False)
        close_with_owner(self, self._connection)
        self._connection.row_factory = sqlite3.Row
        self._connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS listening_admissions (
                admission_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                intent_id TEXT NOT NULL,
                source_key TEXT NOT NULL,
                duration_s REAL NOT NULL CHECK(duration_s > 0),
                tier TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('reserved', 'started', 'cancelled')),
                created_at TEXT NOT NULL,
                week_start TEXT NOT NULL,
                ambient_seconds_used REAL NOT NULL DEFAULT 0.0,
                served_bytes INTEGER NOT NULL DEFAULT 0,
                file_bytes INTEGER NOT NULL DEFAULT 0,
                UNIQUE(user_id, intent_id)
            );
            CREATE INDEX IF NOT EXISTS listening_admissions_week
                ON listening_admissions(user_id, week_start, tier, status);
            """
        )
        columns = {
            str(row["name"])
            for row in self._connection.execute("PRAGMA table_info(listening_admissions)")
        }
        if "ambient_seconds_used" not in columns:
            self._connection.execute(
                "ALTER TABLE listening_admissions "
                "ADD COLUMN ambient_seconds_used REAL NOT NULL DEFAULT 0.0"
            )
        if "served_bytes" not in columns:
            self._connection.execute(
                "ALTER TABLE listening_admissions "
                "ADD COLUMN served_bytes INTEGER NOT NULL DEFAULT 0"
            )
        if "file_bytes" not in columns:
            self._connection.execute(
                "ALTER TABLE listening_admissions ADD COLUMN file_bytes INTEGER NOT NULL DEFAULT 0"
            )
        self._connection.commit()

    def close(self) -> None:
        """Release this store's SQLite connection."""
        with self._lock:
            self._connection.close()

    def usage(self, user_id: str, tier: Tier, now: datetime) -> ListeningUsage:
        """Return free-start consumption and current-tier remaining allowance."""
        start, end = _week(now)
        with self._lock:
            used = self._used(user_id, start)
        limit = get_limits(tier).sessions_per_week
        return ListeningUsage(used, limit, None if limit is None else max(0, limit - used), end)

    def _used(self, user_id: str, start: str) -> int:
        row = self._connection.execute(
            "SELECT COUNT(*) FROM listening_admissions "
            "WHERE user_id=? AND week_start=? AND tier='FREE' AND status!='cancelled'",
            (user_id, start),
        ).fetchone()
        return int(row[0])

    def admit(
        self,
        user_id: str,
        intent_id: str,
        source_key: str,
        duration_s: float,
        tier: Tier,
        now: datetime,
    ) -> ListeningAdmission:
        """Reserve one start atomically; exact retries never consume another slot.

        Parameters
        ----------
        user_id : str
            Account, idempotency intent and immutable playback source binding.
        intent_id : str
            Account, idempotency intent and immutable playback source binding.
        source_key : str
            Account, idempotency intent and immutable playback source binding.
        duration_s : float
            Positive finite session duration in seconds.
        tier : Tier
            Server-resolved membership, never a client-supplied assertion.
        now : datetime
            Timezone-aware admission time.

        Returns
        -------
        ListeningAdmission
            Existing exact retry or newly persisted admission.

        Raises
        ------
        BaseException
            Propagate the failure after rolling back admission.
        ListeningDenied
            Duration, weekly allowance or idempotency contract is violated.
        ValueError
            Identity or clock input is invalid.
        """
        if not all(
            isinstance(v, str) and 0 < len(v) <= 512 for v in (user_id, intent_id, source_key)
        ):
            raise ValueError("Listening identities must be nonempty bounded strings")
        start, _end = _week(now)
        if (
            not math.isfinite(duration_s)
            or not 0 < duration_s <= get_limits(tier).max_duration_min * 60
        ):
            raise ListeningDenied("Session duration exceeds the plan limit")
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(
                    "SELECT * FROM listening_admissions WHERE user_id=? AND intent_id=?",
                    (user_id, intent_id),
                ).fetchone()
                if row is not None:
                    if (
                        row["source_key"] != source_key
                        or row["duration_s"] != duration_s
                        or row["status"] == "cancelled"
                    ):
                        raise ListeningDenied("Listening intent already belongs to another attempt")
                    result = self._admission(row)
                else:
                    cap = get_limits(tier).sessions_per_week
                    if tier == Tier.FREE and cap is not None and self._used(user_id, start) >= cap:
                        raise ListeningDenied("Weekly Free session allowance exhausted")
                    result = ListeningAdmission(
                        uuid.uuid4().hex,
                        user_id,
                        intent_id,
                        source_key,
                        duration_s,
                        tier.name,
                        "reserved",
                        now.astimezone(UTC).isoformat(),
                    )
                    self._connection.execute(
                        "INSERT INTO listening_admissions ("
                        "admission_id, user_id, intent_id, source_key, duration_s, "
                        "tier, status, created_at, week_start, ambient_seconds_used"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0.0)",
                        (
                            result.admission_id,
                            user_id,
                            intent_id,
                            source_key,
                            duration_s,
                            tier.name,
                            result.status,
                            result.created_at,
                            start,
                        ),
                    )
                self._connection.commit()
                return result
            except BaseException:
                self._connection.rollback()
                raise

    def get(self, admission_id: str, user_id: str) -> ListeningAdmission | None:
        """Return an admission only for its owning account."""
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM listening_admissions WHERE admission_id=? AND user_id=?",
                (admission_id, user_id),
            ).fetchone()
            return self._admission(row) if row is not None else None

    def start(self, admission_id: str, user_id: str) -> bool:
        """Confirm output start; the slot can no longer be refunded as preparation."""
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "UPDATE listening_admissions SET status='started' "
                "WHERE admission_id=? AND user_id=? AND status IN ('reserved','started')",
                (admission_id, user_id),
            )
            return cursor.rowcount == 1

    def cancel(self, admission_id: str, user_id: str) -> bool:
        """Release a failed start idempotently without deleting its audit record.

        A preparation of which half or more was served (:data:`REFUND_PARTS`) keeps its place,
        whether or not the client has confirmed the start.
        """
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "UPDATE listening_admissions SET status='cancelled' "
                "WHERE admission_id=? AND user_id=? AND status='reserved' "
                "AND (served_bytes = 0 OR served_bytes * ? < file_bytes) "
                "AND ambient_seconds_used * ? < duration_s",
                (admission_id, user_id, REFUND_PARTS, REFUND_PARTS),
            )
            return cursor.rowcount == 1

    def serve(self, admission_id: str, user_id: str, count: int, size: int) -> bool | None:
        """Record bytes of the audio just before they are served.

        Parameters
        ----------
        admission_id : str
            Admission that the audio belongs to.
        user_id : str
            Account that owns the admission.
        count : int
            Number of bytes that are served next.
        size : int
            Number of bytes in the whole file.

        Returns
        -------
        bool | None
            Whether the place is used up by now, or ``None`` when the admission was cancelled,
            so that nothing more may be served.
        """
        with self._lock, self._connection:
            row = self._connection.execute(
                "UPDATE listening_admissions SET served_bytes = served_bytes + ?, file_bytes = ? "
                "WHERE admission_id=? AND user_id=? AND status!='cancelled' "
                "RETURNING served_bytes * ? >= file_bytes AS used",
                (count, size, admission_id, user_id, REFUND_PARTS),
            ).fetchone()
            return bool(row["used"]) if row is not None else None

    def meter_ambient_chunk(
        self,
        admission_id: str,
        user_id: str,
        chunk_seconds: float = 2.0,
    ) -> bool:
        """Account one ambient chunk against an active owning listening admission.

        Parameters
        ----------
        admission_id : str
            Admission identifier supplied by the authenticated listener.
        user_id : str
            Authenticated caller identifier verified by ``AuthMiddleware``.
        chunk_seconds : float
            Positive duration of the requested ambient interval in seconds.
            Defaults to ``2.0``.

        Returns
        -------
        bool
            ``True`` when the admission belongs to ``user_id``, is ``reserved`` or
            ``started``, and remains within ``duration_s + 64.0`` seconds; ``False``
            otherwise so callers fall back to standard request-quota metering.
        """
        if not math.isfinite(chunk_seconds) or not 0.0 < chunk_seconds <= 8.0:
            return False
        return self.meter_listening_chunk(admission_id, user_id, chunk_seconds=chunk_seconds)

    def has_active_listening_admission(
        self,
        admission_id: str,
        user_id: str,
    ) -> bool:
        """Check whether ``admission_id`` is an active owning admission with remaining headroom.

        Does not mutate metered playback seconds so middleware can meter the exact validated
        rendered audio duration only after a successful 2xx audio render response.
        """
        if (
            not isinstance(admission_id, str)
            or not 0 < len(admission_id) <= 128
            or not isinstance(user_id, str)
            or not 0 < len(user_id) <= 512
        ):
            return False
        with self._lock:
            row = self._connection.execute(
                "SELECT 1 FROM listening_admissions "
                "WHERE admission_id=? AND user_id=? "
                "AND status IN ('reserved','started') "
                "AND ambient_seconds_used < duration_s + ?",
                (admission_id, user_id, AMBIENT_ADMISSION_PREFETCH_SLACK_S),
            ).fetchone()
            return row is not None

    def meter_listening_chunk(
        self,
        admission_id: str,
        user_id: str,
        chunk_seconds: float = 2.0,
    ) -> bool:
        """Account one sleep or ambient audio chunk against an active owning listening admission.

        Parameters
        ----------
        admission_id : str
            Admission identifier supplied by the authenticated listener.
        user_id : str
            Authenticated caller identifier verified by ``AuthMiddleware``.
        chunk_seconds : float
            Positive chunk duration in seconds (bounded to ``<= 60.0``).
            Defaults to ``2.0``.

        Returns
        -------
        bool
            ``True`` when the admission belongs to ``user_id``, is ``reserved`` or
            ``started``, and remains within ``duration_s + 64.0`` seconds; ``False``
            otherwise.
        """
        if (
            not isinstance(admission_id, str)
            or not 0 < len(admission_id) <= 128
            or not isinstance(user_id, str)
            or not 0 < len(user_id) <= 512
            or not math.isfinite(chunk_seconds)
            or not 0.0 < chunk_seconds <= 60.0
        ):
            return False
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "UPDATE listening_admissions "
                "SET ambient_seconds_used = ambient_seconds_used + ? "
                "WHERE admission_id=? AND user_id=? "
                "AND status IN ('reserved','started') "
                "AND ambient_seconds_used + ? <= duration_s + ?",
                (
                    chunk_seconds,
                    admission_id,
                    user_id,
                    chunk_seconds,
                    AMBIENT_ADMISSION_PREFETCH_SLACK_S,
                ),
            )
            return cursor.rowcount == 1

    def ambient_seconds_used(self, admission_id: str, user_id: str) -> float | None:
        """Return metered ambient playback seconds for an owning admission."""
        with self._lock:
            row = self._connection.execute(
                "SELECT ambient_seconds_used FROM listening_admissions "
                "WHERE admission_id=? AND user_id=?",
                (admission_id, user_id),
            ).fetchone()
            return float(row["ambient_seconds_used"]) if row is not None else None

    @staticmethod
    def _admission(row: sqlite3.Row) -> ListeningAdmission:
        return ListeningAdmission(
            **{field: row[field] for field in ListeningAdmission.__dataclass_fields__}
        )
