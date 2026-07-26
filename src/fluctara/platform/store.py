# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Store
"""SQLite-backed user store."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from fluctara.platform.email_identity import normalise_email
from fluctara.platform.models import User
from fluctara.platform.passkey_records import (
    ensure_passkey_schema,
    rotate_passkey_security_epoch,
)
from fluctara.platform.sqlite_paths import ensure_sqlite_parent

_CREATE_USERS = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    email_verified_at TEXT,
    preferences_json TEXT DEFAULT '{}'
)
"""


def _row_to_user(row: sqlite3.Row) -> User:
    return User(
        id=row["id"],
        email=row["email"],
        display_name=row["display_name"],
        created_at=row["created_at"],
        email_verified_at=row["email_verified_at"],
        preferences=json.loads(row["preferences_json"]) if row["preferences_json"] else {},
    )


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations=600_000)
    return salt.hex() + ":" + dk.hex()


def _verify_hash(password: str, stored: str) -> bool:
    # Only salted PBKDF2 hashes ("salt:dk", produced by hash_password) are valid.
    # A value without the separator is malformed/legacy and must NOT fall back to
    # a weak unsalted SHA-256 comparison.
    if ":" not in stored:
        return False
    salt_hex, dk_hex = stored.split(":", 1)
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations=600_000)
    return hmac.compare_digest(dk.hex(), dk_hex)


_EMAIL_NORMALISATION_USER_VERSION = 1


def _ensure_users_schema(conn: sqlite3.Connection) -> None:
    """Create or migrate the users table without locking out legacy users."""
    conn.execute(_CREATE_USERS)
    columns = {
        str(row["name"] if isinstance(row, sqlite3.Row) else row[1])
        for row in conn.execute("PRAGMA table_info(users)").fetchall()
    }
    if "email_verified_at" not in columns:
        conn.execute("ALTER TABLE users ADD COLUMN email_verified_at TEXT")
        conn.execute(
            """
            UPDATE users
            SET email_verified_at = created_at
            WHERE email_verified_at IS NULL
            """
        )
    _migrate_email_normalisation(conn)
    conn.commit()


def _migrate_email_normalisation(conn: sqlite3.Connection) -> None:
    """Fold pre-existing rows to the canonical email form, exactly once.

    Rows written before email normalisation may hold mixed-case addresses that
    the now-normalised lookups can no longer reach. This rewrites each such row
    to its canonical form. A row whose canonical form already belongs to another
    account (a duplicate that the old case-sensitive unique index allowed) is
    left untouched rather than dropped, so the migration never destroys an
    account; the collision is preserved for manual resolution. A
    ``PRAGMA user_version`` stamp gates the pass so it runs once per database.
    """
    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if version >= _EMAIL_NORMALISATION_USER_VERSION:
        return
    rows = conn.execute("SELECT id, email FROM users").fetchall()
    for row in rows:
        canonical = normalise_email(row["email"])
        if canonical == row["email"]:
            continue
        try:
            conn.execute(
                "UPDATE users SET email = ? WHERE id = ?",
                (canonical, row["id"]),
            )
        except sqlite3.IntegrityError:
            # Canonical form collides with another account; keep the raw row so
            # no data is lost and the duplicate can be resolved deliberately.
            continue
    conn.execute(f"PRAGMA user_version = {_EMAIL_NORMALISATION_USER_VERSION}")


class UserStore:
    """SQLite-backed auth user store."""

    def __init__(self, db_path: str | Path = ":memory:"):
        self._db_path = str(db_path)
        self._in_memory = self._db_path == ":memory:"
        if self._in_memory:
            # Single shared connection for in-memory DBs (test/dev).
            self._shared_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._shared_conn.row_factory = sqlite3.Row
            _ensure_users_schema(self._shared_conn)
        else:
            self._local = threading.local()
            ensure_sqlite_parent(self._db_path)
            self._get_conn()

    def _get_conn(self) -> sqlite3.Connection:
        if self._in_memory:
            return self._shared_conn
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self._db_path)
            conn.row_factory = sqlite3.Row
            _ensure_users_schema(conn)
            self._local.conn = conn
        return conn

    def create_user(
        self,
        email: str,
        display_name: str,
        password: str,
        *,
        email_verified: bool = True,
    ) -> User:
        """Create a user, defaulting to verified for migration-safe compatibility."""
        email = normalise_email(email)
        now = datetime.now(UTC).isoformat()
        uid = uuid.uuid4().hex[:16]
        pw_hash = hash_password(password)
        email_verified_at = now if email_verified else None
        conn = self._get_conn()
        try:
            conn.execute(
                "INSERT INTO users ("
                "id, email, display_name, password_hash, created_at, email_verified_at"
                ") VALUES (?, ?, ?, ?, ?, ?)",
                (uid, email, display_name, pw_hash, now, email_verified_at),
            )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Email already exists: {email}") from exc
        row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        return _row_to_user(cast(sqlite3.Row, row))

    def get_user(self, user_id: str) -> User | None:
        conn = self._get_conn()
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _row_to_user(row) if row else None

    def get_by_email(self, email: str) -> User | None:
        conn = self._get_conn()
        row = conn.execute(
            "SELECT * FROM users WHERE email = ?", (normalise_email(email),)
        ).fetchone()
        return _row_to_user(row) if row else None

    def update_preferences(self, user_id: str, prefs: dict[str, Any]) -> User | None:
        conn = self._get_conn()
        cur = conn.execute(
            "UPDATE users SET preferences_json = ? WHERE id = ?",
            (json.dumps(prefs), user_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
        return self.get_user(user_id)

    def update_password(self, user_id: str, password: str) -> User | None:
        """Replace a password and revoke pending credential registrations.

        The password hash, passkey security epoch, and deletion of every
        outstanding registration challenge share one immediate SQLite
        transaction. Any failure rolls the whole recovery boundary back.
        """
        password_hash = hash_password(password)
        conn = self._get_conn()
        ensure_passkey_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        try:
            cur = conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (password_hash, user_id),
            )
            if cur.rowcount == 0:
                conn.rollback()
                return None
            rotate_passkey_security_epoch(conn, user_id)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return self.get_user(user_id)

    def mark_email_verified(self, user_id: str, verified_at: str | None = None) -> User | None:
        """Mark a user email as verified and return the updated account."""
        timestamp = verified_at or datetime.now(UTC).isoformat()
        conn = self._get_conn()
        cur = conn.execute(
            "UPDATE users SET email_verified_at = ? WHERE id = ?",
            (timestamp, user_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
        return self.get_user(user_id)

    def is_email_verified(self, user_id: str) -> bool:
        """Return whether the user has a verified email timestamp."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT email_verified_at FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        return bool(row and row["email_verified_at"])

    def verify_password(self, email: str, password: str) -> User | None:
        conn = self._get_conn()
        row = conn.execute(
            "SELECT * FROM users WHERE email = ?", (normalise_email(email),)
        ).fetchone()
        if row is None:
            return None
        if not _verify_hash(password, row["password_hash"]):
            return None
        return _row_to_user(row)

    def delete_user(self, user_id: str) -> bool:
        conn = self._get_conn()
        cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        conn.commit()
        return cur.rowcount > 0

    def list_users(self, limit: int = 50) -> list[User]:
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM users ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_row_to_user(r) for r in rows]

    def close(self) -> None:
        if self._in_memory:
            self._shared_conn.close()
            return
        # File store: only this thread's connection is reachable via the
        # thread-local; other threads close their own on teardown.
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None
