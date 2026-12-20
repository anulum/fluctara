# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Refresh-token store
"""Server-side refresh token rotation, revocation and reuse detection.

Only the SHA-256 hash of each refresh token is stored. Tokens are grouped into a
*family* (one per login): rotating a token revokes the one it replaces, and if a
revoked (already-rotated) token is ever presented again — the signature of a stolen,
replayed token — the whole family is revoked so neither the attacker nor the victim
can keep using it. This is the OWASP "refresh token rotation with automatic reuse
detection" pattern.
"""

from __future__ import annotations

import sqlite3
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from fluctara.platform.auth import REFRESH_TTL_S, hash_refresh
from fluctara.platform.sqlite_paths import (
    adopt_thread_connection,
    close_with_owner,
    ensure_sqlite_parent,
    release_thread_connection,
    sqlite_bootstrap,
)

_CREATE_REFRESH = """
CREATE TABLE IF NOT EXISTS refresh_tokens (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    family_id TEXT NOT NULL,
    expires_at REAL NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    security_epoch INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
)
"""


def _now() -> float:
    return datetime.now(UTC).timestamp()


class RefreshTokenStore:
    """SQLite-backed refresh-token registry (shares the auth database file)."""

    def __init__(
        self, db_path: str | Path = ":memory:", epoch_resolver: Callable[[str], int] | None = None
    ):
        """Open the store at ``db_path``; ``epoch_resolver`` maps a user to an epoch (else 0)."""
        self._db_path = str(db_path)
        self._in_memory = self._db_path == ":memory:"
        self._epoch_resolver = epoch_resolver or (lambda _user_id: 0)
        if self._in_memory:
            self._shared = sqlite3.connect(":memory:", check_same_thread=False)
            close_with_owner(self, self._shared)
            self._shared.row_factory = sqlite3.Row
            self._shared.execute(_CREATE_REFRESH)
            self._ensure_epoch_column(self._shared)
            self._shared.commit()
        else:
            self._local = threading.local()
            ensure_sqlite_parent(self._db_path)
            self._conn()

    @staticmethod
    def _ensure_epoch_column(conn: sqlite3.Connection) -> None:
        """Upgrade legacy refresh rows without treating them as newly authenticated."""
        columns = {
            str(row["name"] if isinstance(row, sqlite3.Row) else row[1])
            for row in conn.execute("PRAGMA table_info(refresh_tokens)").fetchall()
        }
        if "security_epoch" not in columns:
            conn.execute(
                "ALTER TABLE refresh_tokens ADD COLUMN security_epoch INTEGER NOT NULL DEFAULT 0"
            )

    def _conn(self) -> sqlite3.Connection:
        """Publish the thread connection only after its schema is ready."""
        if self._in_memory:
            return self._shared
        conn = getattr(getattr(self, "_local", None), "conn", None)
        if conn is None:
            conn = sqlite3.connect(self._db_path, timeout=5.0, check_same_thread=False)
            with sqlite_bootstrap(conn):
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA busy_timeout=5000")
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute(_CREATE_REFRESH)
                self._ensure_epoch_column(conn)
                conn.commit()
            adopt_thread_connection(self._local, conn, self)
        return conn

    def close(self) -> None:
        """Close the active SQLite connection held by this store."""
        if self._in_memory:
            self._shared.close()
            return
        release_thread_connection(self._local)

    def _commit_write(self, sql: str, params: tuple[object, ...]) -> int:
        """Run one write statement and commit it, rolling back when it fails.

        A failed statement must not leave this thread's connection inside the
        transaction the driver opened for it: that transaction would keep the auth
        database's write lock and refuse every other writer until the connection
        is used again.

        Parameters
        ----------
        sql : str
            Statement to execute in the write transaction.
        params : tuple[object, ...]
            Bound values for the SQL statement.

        Returns
        -------
        int
            The number of rows the statement changed.

        Raises
        ------
        Exception
            Propagate a failed write after rolling back the transaction.
        """
        conn = self._conn()
        try:
            cur = conn.execute(sql, params)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return int(cur.rowcount)

    def issue(
        self,
        user_id: str,
        raw: str,
        family_id: str | None = None,
        security_epoch: int | None = None,
    ) -> str:
        """Persist a new refresh token (by hash); returns its family id."""
        fam = family_id or uuid.uuid4().hex
        epoch = self._epoch_resolver(user_id) if security_epoch is None else security_epoch
        if epoch < 0:
            raise ValueError("security_epoch must not be negative")
        self._commit_write(
            "INSERT OR REPLACE INTO refresh_tokens "
            "(token_hash, user_id, family_id, expires_at, revoked, security_epoch, created_at) "
            "VALUES (?, ?, ?, ?, 0, ?, ?)",
            (
                hash_refresh(raw),
                user_id,
                fam,
                _now() + REFRESH_TTL_S,
                epoch,
                datetime.now(UTC).isoformat(),
            ),
        )
        return fam

    def rotate(self, old_raw: str, new_raw: str) -> str | None:
        """Validate `old_raw` and replace it with `new_raw` in the same family.

        Returns the user id on success. Returns ``None`` if the old token is
        unknown, expired, or already revoked — and in the *revoked* case (a replay
        of a rotated token) the entire family is revoked as a theft response.
        """
        result = self.rotate_with_epoch(old_raw, new_raw)
        return result[0] if result is not None else None

    def rotate_with_epoch(self, old_raw: str, new_raw: str) -> tuple[str, int] | None:
        """Rotate atomically and return the proof's original account epoch.

        The account's current epoch is resolved before the write transaction opens. The resolver
        reads the users table, which usually lives in this same database file, through another
        connection; that connection could never take its write lock while this one holds it.
        """
        conn = self._conn()
        owners = conn.execute(
            "SELECT user_id FROM refresh_tokens WHERE token_hash = ?",
            (hash_refresh(old_raw),),
        ).fetchall()
        if not owners:
            return None
        current_epoch = self._epoch_resolver(owners[0]["user_id"])
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT user_id, family_id, expires_at, revoked, security_epoch "
                "FROM refresh_tokens WHERE token_hash = ?",
                (hash_refresh(old_raw),),
            ).fetchone()
            if row is None:
                conn.rollback()
                return None
            user_id: str = row["user_id"]
            if row["revoked"]:
                conn.execute(
                    "UPDATE refresh_tokens SET revoked = 1 WHERE family_id = ?",
                    (row["family_id"],),
                )
                conn.commit()
                return None
            if row["expires_at"] < _now():
                conn.rollback()
                return None
            epoch: int = row["security_epoch"]
            if epoch != current_epoch:
                conn.execute("UPDATE refresh_tokens SET revoked = 1 WHERE user_id = ?", (user_id,))
                conn.commit()
                return None
            conn.execute(
                "UPDATE refresh_tokens SET revoked = 1 WHERE token_hash = ?",
                (hash_refresh(old_raw),),
            )
            conn.execute(
                "INSERT INTO refresh_tokens "
                "(token_hash, user_id, family_id, expires_at, revoked, security_epoch, created_at) "
                "VALUES (?, ?, ?, ?, 0, ?, ?)",
                (
                    hash_refresh(new_raw),
                    user_id,
                    row["family_id"],
                    _now() + REFRESH_TTL_S,
                    epoch,
                    datetime.now(UTC).isoformat(),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return user_id, epoch

    def revoke(self, raw: str) -> None:
        """Revoke a single refresh token (logout of one session)."""
        self._commit_write(
            "UPDATE refresh_tokens SET revoked = 1 WHERE token_hash = ?",
            (hash_refresh(raw),),
        )

    def revoke_user(self, user_id: str) -> None:
        """Revoke every refresh token for a user (log out all devices)."""
        self._commit_write("UPDATE refresh_tokens SET revoked = 1 WHERE user_id = ?", (user_id,))

    def is_active(self, raw: str) -> bool:
        """Whether a refresh token is known, unrevoked and unexpired."""
        conn = self._conn()
        row = conn.execute(
            "SELECT expires_at, revoked FROM refresh_tokens WHERE token_hash = ?",
            (hash_refresh(raw),),
        ).fetchone()
        return bool(row) and not row["revoked"] and row["expires_at"] >= _now()

    def purge_expired(self) -> int:
        """Delete expired rows; returns the count removed (housekeeping)."""
        return self._commit_write("DELETE FROM refresh_tokens WHERE expires_at < ?", (_now(),))
