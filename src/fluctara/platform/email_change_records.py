# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Email-change records
"""Atomic auth-database state for a verified account email change."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from fluctara.platform.email_identity import normalise_email
from fluctara.platform.passkey_records import ensure_passkey_schema, rotate_passkey_security_epoch
from fluctara.platform.refresh_store import _CREATE_REFRESH

_CREATE_REQUESTS = """
CREATE TABLE IF NOT EXISTS email_change_requests (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    old_email TEXT NOT NULL,
    new_email TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    consumed_at TEXT,
    FOREIGN KEY(user_id) REFERENCES users(id)
)
"""

_CREATE_RESERVATIONS = """
CREATE TABLE IF NOT EXISTS email_change_reservations (
    email TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    change_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    released_at TEXT,
    FOREIGN KEY(user_id) REFERENCES users(id)
)
"""

_CREATE_APPROVALS = """
CREATE TABLE IF NOT EXISTS email_change_approvals (
    change_id TEXT NOT NULL,
    authority TEXT NOT NULL CHECK (authority IN ('grant', 'operator')),
    approver_user_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(change_id, authority)
)
"""

_ADD_USER_COLUMNS = {
    "security_epoch": "ALTER TABLE users ADD COLUMN security_epoch INTEGER NOT NULL DEFAULT 0",
    "operator_suspended": (
        "ALTER TABLE users ADD COLUMN operator_suspended INTEGER NOT NULL DEFAULT 0"
    ),
    "grant_suspended": "ALTER TABLE users ADD COLUMN grant_suspended INTEGER NOT NULL DEFAULT 0",
}
"""The statement that adds each account column a table from an earlier release lacks."""


@dataclass(frozen=True)
class IssuedEmailChange:
    """One new-address proof; raw token exists only until mail is queued."""

    id: str
    user_id: str
    old_email: str
    new_email: str
    token: str
    expires_at: str


@dataclass(frozen=True)
class ConfirmedEmailChange:
    """Committed transition identity and old-address custody."""

    id: str
    user_id: str
    old_email: str
    new_email: str
    security_epoch: int


@contextmanager
def user_schema_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """Lock before inspecting the users table, leaving an outer transaction to its owner."""
    if conn.in_transaction:
        yield
        return
    conn.execute("BEGIN IMMEDIATE")
    with conn:
        yield


def user_column_names(conn: sqlite3.Connection) -> set[str]:
    """Match SQLite's ASCII case rules for identifiers, including generated columns."""
    return {row[0] for row in conn.execute("SELECT lower(name) FROM pragma_table_xinfo('users')")}


def ensure_email_change_schema(conn: sqlite3.Connection) -> None:
    """Add identity holds and change records in the same transaction as the users table."""
    with user_schema_transaction(conn):
        columns = user_column_names(conn)
        for name, statement in _ADD_USER_COLUMNS.items():
            if name not in columns:
                conn.execute(statement)
        conn.execute(_CREATE_REQUESTS)
        conn.execute(_CREATE_RESERVATIONS)
        conn.execute(_CREATE_APPROVALS)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_email_change_request_user "
            "ON email_change_requests(user_id, consumed_at, expires_at)"
        )


def email_is_reserved(conn: sqlite3.Connection, email: str) -> bool:
    """Whether a former address remains unavailable for registration."""
    row = conn.execute(
        "SELECT 1 FROM email_change_reservations WHERE email = ? AND released_at IS NULL",
        (normalise_email(email),),
    ).fetchone()
    return row is not None


def issue_email_change(
    conn: sqlite3.Connection,
    *,
    user_id: str,
    new_email: str,
    ttl_seconds: int = 1800,
) -> IssuedEmailChange | None:
    """Replace a user's pending proof without disclosing address occupancy."""
    if ttl_seconds <= 0:
        raise ValueError("Email-change proof lifetime must be positive")
    canonical = normalise_email(new_email)
    now = datetime.now(UTC)
    raw_token = secrets.token_urlsafe(48)
    change_id = uuid.uuid4().hex
    conn.execute("BEGIN IMMEDIATE")
    try:
        user = conn.execute(
            "SELECT email, email_verified_at, grant_suspended, operator_suspended "
            "FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if (
            user is None
            or not user["email_verified_at"]
            or user["grant_suspended"]
            or user["operator_suspended"]
            or canonical == user["email"]
        ):
            conn.rollback()
            return None
        occupied = conn.execute("SELECT 1 FROM users WHERE email = ?", (canonical,)).fetchone()
        if occupied is not None or email_is_reserved(conn, canonical):
            conn.rollback()
            return None
        conn.execute(
            "UPDATE email_change_requests SET consumed_at = ? "
            "WHERE user_id = ? AND consumed_at IS NULL",
            (now.isoformat(), user_id),
        )
        expires_at = (now + timedelta(seconds=ttl_seconds)).isoformat()
        conn.execute(
            "INSERT INTO email_change_requests "
            "(id, user_id, old_email, new_email, token_hash, expires_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                change_id,
                user_id,
                user["email"],
                canonical,
                hashlib.sha256(raw_token.encode()).hexdigest(),
                expires_at,
                now.isoformat(),
            ),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return IssuedEmailChange(
        id=change_id,
        user_id=user_id,
        old_email=user["email"],
        new_email=canonical,
        token=raw_token,
        expires_at=expires_at,
    )


def confirm_email_change(
    conn: sqlite3.Connection,
    *,
    user_id: str,
    new_email: str,
    raw_token: str,
) -> ConfirmedEmailChange | None:
    """Commit verification, both holds, session revocation and reservation together."""
    canonical = normalise_email(new_email)
    now = datetime.now(UTC)
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    conn.execute(_CREATE_REFRESH)
    conn.commit()
    ensure_passkey_schema(conn)
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "SELECT * FROM email_change_requests WHERE user_id = ? AND new_email = ? "
            "AND token_hash = ? AND consumed_at IS NULL",
            (user_id, canonical, token_hash),
        ).fetchone()
        user = conn.execute(
            "SELECT email, security_epoch FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if (
            row is None
            or user is None
            or user["email"] != row["old_email"]
            or datetime.fromisoformat(row["expires_at"]) <= now
            or email_is_reserved(conn, canonical)
            or conn.execute("SELECT 1 FROM users WHERE email = ?", (canonical,)).fetchone()
            is not None
        ):
            conn.rollback()
            return None
        epoch = int(user["security_epoch"])
        if epoch < 0 or epoch >= 2**63 - 1:
            raise RuntimeError("Account security epoch is invalid or exhausted")
        conn.execute(
            "INSERT INTO email_change_reservations "
            "(email, user_id, change_id, created_at) VALUES (?, ?, ?, ?)",
            (row["old_email"], user_id, row["id"], now.isoformat()),
        )
        conn.execute(
            "UPDATE users SET email = ?, email_verified_at = ?, security_epoch = ?, "
            "operator_suspended = 1, grant_suspended = 1 WHERE id = ?",
            (canonical, now.isoformat(), epoch + 1, user_id),
        )
        conn.execute("UPDATE refresh_tokens SET revoked = 1 WHERE user_id = ?", (user_id,))
        rotate_passkey_security_epoch(conn, user_id)
        conn.execute(
            "UPDATE email_change_requests SET consumed_at = ? WHERE id = ?",
            (now.isoformat(), row["id"]),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return ConfirmedEmailChange(
        id=row["id"],
        user_id=user_id,
        old_email=row["old_email"],
        new_email=canonical,
        security_epoch=epoch + 1,
    )


def pending_email_change(conn: sqlite3.Connection, user_id: str) -> ConfirmedEmailChange | None:
    """Read the unresolved identity transition without exposing proof material."""
    row = conn.execute(
        "SELECT r.change_id, r.email AS old_email, q.new_email, "
        "u.security_epoch, u.email AS current_email, u.email_verified_at "
        "FROM email_change_reservations r "
        "JOIN email_change_requests q ON q.id = r.change_id "
        "JOIN users u ON u.id = r.user_id "
        "WHERE r.user_id = ? AND r.released_at IS NULL AND q.consumed_at IS NOT NULL "
        "AND q.new_email = u.email",
        (user_id,),
    ).fetchone()
    if row is None or row["current_email"] != row["new_email"] or not row["email_verified_at"]:
        return None
    return ConfirmedEmailChange(
        id=row["change_id"],
        user_id=user_id,
        old_email=row["old_email"],
        new_email=row["new_email"],
        security_epoch=int(row["security_epoch"]),
    )


def approve_email_change_authority(
    conn: sqlite3.Connection,
    *,
    user_id: str,
    approver_user_id: str,
    change_id: str,
    authority: Literal["grant", "operator"],
) -> bool:
    """Release exactly one authority hold with a non-self durable approval."""
    if user_id == approver_user_id:
        return False
    if authority not in {"grant", "operator"}:
        raise ValueError("Unknown email-change authority")
    conn.execute("BEGIN IMMEDIATE")
    try:
        transition = pending_email_change(conn, user_id)
        if transition is None or transition.id != change_id:
            conn.rollback()
            return False
        existing = conn.execute(
            "SELECT approver_user_id FROM email_change_approvals "
            "WHERE change_id = ? AND authority = ?",
            (change_id, authority),
        ).fetchone()
        if existing is not None:
            conn.rollback()
            return bool(existing["approver_user_id"] != user_id)
        current = conn.execute(
            "SELECT grant_suspended, operator_suspended FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if (
            current is None
            or not current["grant_suspended" if authority == "grant" else "operator_suspended"]
        ):
            conn.rollback()
            return False
        conn.execute(
            "INSERT INTO email_change_approvals "
            "(change_id, authority, approver_user_id, created_at) VALUES (?, ?, ?, ?)",
            (change_id, authority, approver_user_id, datetime.now(UTC).isoformat()),
        )
        if authority == "grant":
            conn.execute("UPDATE users SET grant_suspended = 0 WHERE id = ?", (user_id,))
        else:
            conn.execute("UPDATE users SET operator_suspended = 0 WHERE id = ?", (user_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return True
