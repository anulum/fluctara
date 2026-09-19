# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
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


class ListeningStore:
    """Serialise admission across threads and SQLite connections/workers.

    Parameters
    ----------
    path : str
        Existing billing database path, or :memory: for isolated tests.
    """

    def __init__(self, path: str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(path, timeout=10, check_same_thread=False)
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
                UNIQUE(user_id, intent_id)
            );
            CREATE INDEX IF NOT EXISTS listening_admissions_week
                ON listening_admissions(user_id, week_start, tier, status);
            """
        )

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
        user_id, intent_id, source_key : str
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
                        "INSERT INTO listening_admissions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
        """Release a failed start idempotently without deleting its audit record."""
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "UPDATE listening_admissions SET status='cancelled' "
                "WHERE admission_id=? AND user_id=? AND status='reserved'",
                (admission_id, user_id),
            )
            return cursor.rowcount == 1

    @staticmethod
    def _admission(row: sqlite3.Row) -> ListeningAdmission:
        return ListeningAdmission(
            **{field: row[field] for field in ListeningAdmission.__dataclass_fields__}
        )
