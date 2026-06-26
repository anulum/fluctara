# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Refresh-token store
"""Server-side store of refresh tokens, enabling rotation, revocation and reuse
detection.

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
from datetime import UTC, datetime
from pathlib import Path

from fluctara.platform.auth import REFRESH_TTL_S, hash_refresh
from fluctara.platform.sqlite_paths import ensure_sqlite_parent

_CREATE_REFRESH = """
CREATE TABLE IF NOT EXISTS refresh_tokens (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    family_id TEXT NOT NULL,
    expires_at REAL NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
)
"""


def _now() -> float:
    return datetime.now(UTC).timestamp()


class RefreshTokenStore:
    """SQLite-backed refresh-token registry (shares the auth database file)."""

    def __init__(self, db_path: str | Path = ":memory:"):
        self._db_path = str(db_path)
        self._in_memory = self._db_path == ":memory:"
        if self._in_memory:
            self._shared = sqlite3.connect(":memory:", check_same_thread=False)
            self._shared.row_factory = sqlite3.Row
            self._shared.execute(_CREATE_REFRESH)
            self._shared.commit()
        else:
            self._local = threading.local()
            ensure_sqlite_parent(self._db_path)
            conn = self._conn()
            conn.execute(_CREATE_REFRESH)
            conn.commit()

    def _conn(self) -> sqlite3.Connection:
        if self._in_memory:
            return self._shared
        conn = getattr(getattr(self, "_local", None), "conn", None)
        if conn is None:
            conn = sqlite3.connect(self._db_path)
            conn.row_factory = sqlite3.Row
            conn.execute(_CREATE_REFRESH)
            conn.commit()
            self._local.conn = conn
        return conn

    def issue(self, user_id: str, raw: str, family_id: str | None = None) -> str:
        """Persist a new refresh token (by hash); returns its family id."""
        fam = family_id or uuid.uuid4().hex
        conn = self._conn()
        conn.execute(
            "INSERT OR REPLACE INTO refresh_tokens "
            "(token_hash, user_id, family_id, expires_at, revoked, created_at) "
            "VALUES (?, ?, ?, ?, 0, ?)",
            (
                hash_refresh(raw),
                user_id,
                fam,
                _now() + REFRESH_TTL_S,
                datetime.now(UTC).isoformat(),
            ),
        )
        conn.commit()
        return fam

    def rotate(self, old_raw: str, new_raw: str) -> str | None:
        """Validate `old_raw` and replace it with `new_raw` in the same family.

        Returns the user id on success. Returns ``None`` if the old token is
        unknown, expired, or already revoked — and in the *revoked* case (a replay
        of a rotated token) the entire family is revoked as a theft response.
        """
        conn = self._conn()
        row = conn.execute(
            "SELECT user_id, family_id, expires_at, revoked FROM refresh_tokens "
            "WHERE token_hash = ?",
            (hash_refresh(old_raw),),
        ).fetchone()
        if row is None:
            return None
        if row["revoked"]:
            # Reuse of an already-rotated token → likely theft. Burn the family.
            self._revoke_family(conn, row["family_id"])
            return None
        if row["expires_at"] < _now():
            return None
        user_id: str = row["user_id"]
        family_id: str = row["family_id"]
        conn.execute(
            "UPDATE refresh_tokens SET revoked = 1 WHERE token_hash = ?",
            (hash_refresh(old_raw),),
        )
        conn.commit()
        self.issue(user_id, new_raw, family_id)
        return user_id

    def revoke(self, raw: str) -> None:
        """Revoke a single refresh token (logout of one session)."""
        conn = self._conn()
        conn.execute(
            "UPDATE refresh_tokens SET revoked = 1 WHERE token_hash = ?",
            (hash_refresh(raw),),
        )
        conn.commit()

    def revoke_user(self, user_id: str) -> None:
        """Revoke every refresh token for a user (log out all devices)."""
        conn = self._conn()
        conn.execute("UPDATE refresh_tokens SET revoked = 1 WHERE user_id = ?", (user_id,))
        conn.commit()

    def is_active(self, raw: str) -> bool:
        """Whether a refresh token is known, unrevoked and unexpired."""
        conn = self._conn()
        row = conn.execute(
            "SELECT expires_at, revoked FROM refresh_tokens WHERE token_hash = ?",
            (hash_refresh(raw),),
        ).fetchone()
        return bool(row) and not row["revoked"] and row["expires_at"] >= _now()

    def _revoke_family(self, conn: sqlite3.Connection, family_id: str) -> None:
        conn.execute("UPDATE refresh_tokens SET revoked = 1 WHERE family_id = ?", (family_id,))
        conn.commit()

    def purge_expired(self) -> int:
        """Delete expired rows; returns the count removed (housekeeping)."""
        conn = self._conn()
        cur = conn.execute("DELETE FROM refresh_tokens WHERE expires_at < ?", (_now(),))
        conn.commit()
        return cur.rowcount
