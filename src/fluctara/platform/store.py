# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""SQLite-backed user store."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fluctara.platform.models import User

_CREATE_USERS = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    preferences_json TEXT DEFAULT '{}'
)
"""


def _row_to_user(row: sqlite3.Row) -> User:
    return User(
        id=row["id"],
        email=row["email"],
        display_name=row["display_name"],
        created_at=row["created_at"],
        preferences=json.loads(row["preferences_json"]) if row["preferences_json"] else {},
    )


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


class UserStore:
    def __init__(self, db_path: str | Path = ":memory:"):
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(_CREATE_USERS)
        self._conn.commit()

    def create_user(self, email: str, display_name: str, password: str) -> User:
        now = datetime.now(UTC).isoformat()
        uid = uuid.uuid4().hex[:16]
        pw_hash = hash_password(password)
        try:
            self._conn.execute(
                "INSERT INTO users (id, email, display_name, password_hash, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (uid, email, display_name, pw_hash, now),
            )
            self._conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Email already exists: {email}") from exc
        return self.get_user(uid)

    def get_user(self, user_id: str) -> User | None:
        row = self._conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _row_to_user(row) if row else None

    def get_by_email(self, email: str) -> User | None:
        row = self._conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        return _row_to_user(row) if row else None

    def update_preferences(self, user_id: str, prefs: dict) -> User | None:
        cur = self._conn.execute(
            "UPDATE users SET preferences_json = ? WHERE id = ?",
            (json.dumps(prefs), user_id),
        )
        self._conn.commit()
        if cur.rowcount == 0:
            return None
        return self.get_user(user_id)

    def verify_password(self, email: str, password: str) -> User | None:
        row = self._conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if row is None:
            return None
        if row["password_hash"] != hash_password(password):
            return None
        return _row_to_user(row)

    def delete_user(self, user_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        self._conn.commit()
        return cur.rowcount > 0

    def list_users(self, limit: int = 50) -> list[User]:
        rows = self._conn.execute(
            "SELECT * FROM users ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_row_to_user(r) for r in rows]

    def close(self):
        self._conn.close()
