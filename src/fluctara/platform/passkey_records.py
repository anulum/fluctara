# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebAuthn passkey records
"""Passkey schema, immutable records, and strict SQLite row decoding."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

_CREATE_CREDENTIALS = """
CREATE TABLE IF NOT EXISTS passkey_credentials (
    credential_id BLOB PRIMARY KEY,
    user_id TEXT NOT NULL,
    public_key BLOB NOT NULL,
    sign_count INTEGER NOT NULL,
    device_type TEXT NOT NULL,
    backed_up INTEGER NOT NULL,
    transports_json TEXT NOT NULL,
    label TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    last_used_at INTEGER
)
"""

_CREATE_CHALLENGES = """
CREATE TABLE IF NOT EXISTS passkey_challenges (
    token_hash BLOB PRIMARY KEY,
    purpose TEXT NOT NULL,
    user_id TEXT,
    challenge BLOB NOT NULL,
    expires_at INTEGER NOT NULL,
    security_epoch INTEGER
)
"""

_CREATE_SECURITY_EPOCHS = """
CREATE TABLE IF NOT EXISTS passkey_security_epochs (
    user_id TEXT PRIMARY KEY,
    security_epoch INTEGER NOT NULL
)
"""

_MAX_SQLITE_INTEGER = (1 << 63) - 1


@dataclass(frozen=True)
class PasskeyCredential:
    """Public credential state required to verify an authenticator assertion."""

    credential_id: bytes
    user_id: str
    public_key: bytes
    sign_count: int
    device_type: str
    backed_up: bool
    transports: tuple[str, ...]
    label: str
    created_at: int
    last_used_at: int | None


@dataclass(frozen=True)
class PasskeyChallenge:
    """A consumed, purpose-bound WebAuthn ceremony challenge."""

    purpose: str
    user_id: str | None
    challenge: bytes
    security_epoch: int | None


def ensure_passkey_schema(conn: sqlite3.Connection) -> None:
    """Create passkey tables and lookup indexes on an auth database connection."""
    conn.execute(_CREATE_CREDENTIALS)
    conn.execute(_CREATE_CHALLENGES)
    challenge_columns = {
        str(row["name"] if isinstance(row, sqlite3.Row) else row[1])
        for row in conn.execute("PRAGMA table_info(passkey_challenges)").fetchall()
    }
    if "security_epoch" not in challenge_columns:
        # Existing unbound ceremonies deliberately remain NULL and therefore
        # fail closed when consumed after this migration.
        conn.execute("ALTER TABLE passkey_challenges ADD COLUMN security_epoch INTEGER")
    conn.execute(_CREATE_SECURITY_EPOCHS)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_passkey_credentials_user ON passkey_credentials(user_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_passkey_challenges_expiry ON passkey_challenges(expires_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_passkey_challenges_user_purpose "
        "ON passkey_challenges(user_id, purpose)"
    )
    conn.commit()


def passkey_security_epoch(conn: sqlite3.Connection, user_id: str) -> int:
    """Return a user's non-negative passkey security epoch.

    Accounts without an explicit row are at epoch zero. Invalid persisted
    values raise instead of silently reopening ceremonies against a guessed
    epoch.
    """
    row = conn.execute(
        "SELECT security_epoch FROM passkey_security_epochs WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if row is None:
        return 0
    value = row["security_epoch"] if isinstance(row, sqlite3.Row) else row[0]
    if not isinstance(value, int) or value < 0:
        raise RuntimeError("stored passkey security epoch is invalid")
    return value


def rotate_passkey_security_epoch(conn: sqlite3.Connection, user_id: str) -> int:
    """Advance an epoch and invalidate its registration ceremonies.

    The caller owns the surrounding SQLite transaction, allowing password
    mutation, epoch rotation, and challenge invalidation to commit or roll back
    as one recovery boundary.
    """
    current = passkey_security_epoch(conn, user_id)
    if current >= _MAX_SQLITE_INTEGER:
        raise OverflowError("passkey security epoch exhausted")
    rotated = current + 1
    conn.execute(
        "INSERT INTO passkey_security_epochs (user_id, security_epoch) VALUES (?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET security_epoch = excluded.security_epoch",
        (user_id, rotated),
    )
    conn.execute(
        "DELETE FROM passkey_challenges WHERE user_id = ? AND purpose = 'registration'",
        (user_id,),
    )
    return rotated


def credential_from_row(row: sqlite3.Row) -> PasskeyCredential:
    """Decode a credential row and reject corrupt transport metadata."""
    transports = json.loads(row["transports_json"])
    if not isinstance(transports, list) or not all(isinstance(item, str) for item in transports):
        raise RuntimeError("stored passkey transports are invalid")
    return PasskeyCredential(
        credential_id=bytes(row["credential_id"]),
        user_id=str(row["user_id"]),
        public_key=bytes(row["public_key"]),
        sign_count=int(row["sign_count"]),
        device_type=str(row["device_type"]),
        backed_up=bool(row["backed_up"]),
        transports=tuple(transports),
        label=str(row["label"]),
        created_at=int(row["created_at"]),
        last_used_at=int(row["last_used_at"]) if row["last_used_at"] is not None else None,
    )
