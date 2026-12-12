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
import weakref
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from fluctara.platform.email_identity import normalise_email
from fluctara.platform.models import User
from fluctara.platform.passkey_records import (
    ensure_passkey_schema,
    rotate_passkey_security_epoch,
)
from fluctara.platform.sqlite_paths import ensure_sqlite_parent, init_sqlite_wal, sqlite_bootstrap

if TYPE_CHECKING:
    from typing import Protocol

    from fluctara.platform.email_change_records import ConfirmedEmailChange, IssuedEmailChange

    class _WorkerCleanup(Protocol):
        """Only worker teardown or explicit close may retire a thread-bound handle."""

        atexit: bool

        def detach(self) -> object:
            """Cancel the pending release after explicit close."""
            ...


_CREATE_USERS = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    email_verified_at TEXT,
    preferences_json TEXT DEFAULT '{}',
    tenant_profile TEXT
)
"""


#: Stored sentinel for accounts created with a passkey alone (never matches ``_verify_hash``).
PASSKEY_ONLY_PASSWORD_SENTINEL = "!passkey-only"


def _password_hash_is_usable(stored: str) -> bool:
    """Return whether a persisted password-hash column contains a usable PBKDF2 hash."""
    return stored != PASSKEY_ONLY_PASSWORD_SENTINEL and ":" in stored


def _row_to_user(row: sqlite3.Row) -> User:
    """Decode a migrated account row using SQLite's case-insensitive column lookup."""
    return User(
        id=row["id"],
        email=row["email"],
        display_name=row["display_name"],
        created_at=row["created_at"],
        email_verified_at=row["email_verified_at"],
        preferences=json.loads(row["preferences_json"]) if row["preferences_json"] else {},
        has_password=_password_hash_is_usable(str(row["password_hash"])),
        tenant_profile=(
            str(row["tenant_profile"]).strip().lower()
            if isinstance(row["tenant_profile"], str) and row["tenant_profile"].strip()
            else None
        ),
    )


def hash_password(password: str) -> str:
    """Return ``salt:key`` in hex: PBKDF2-HMAC-SHA256, 600 000 iterations, 16-byte salt."""
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations=600_000)
    return salt.hex() + ":" + dk.hex()


def _verify_hash(password: str, stored: str) -> bool:
    """Verify a password against the stored salted hash, rejecting legacy formats."""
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
    """Create or migrate the users table atomically across concurrent worker processes."""
    from fluctara.platform.email_change_records import (
        ensure_email_change_schema,
        user_column_names,
        user_schema_transaction,
    )

    # Imported where used: the server's import budget keeps this module out of startup.
    from fluctara.platform.erasure_tombstones import ensure_tombstone_schema

    with user_schema_transaction(conn):
        conn.execute(_CREATE_USERS)
        columns = user_column_names(conn)
        if "email_verified_at" not in columns:
            # Backfill only when this transaction actually added the column. An
            # existing NULL belongs to an account still waiting for verification.
            conn.execute("ALTER TABLE users ADD COLUMN email_verified_at TEXT")
            conn.execute(
                "UPDATE users SET email_verified_at = created_at WHERE email_verified_at IS NULL"
            )
        if "tenant_profile" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN tenant_profile TEXT")
        _migrate_email_normalisation(conn)
        ensure_email_change_schema(conn)
        ensure_tombstone_schema(conn)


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


_DUMMY_PASSWORD_HASH: str | None = None


def _dummy_password_hash() -> str:
    """Return one cached PBKDF2 hash used to equalise unknown-email login timing."""
    global _DUMMY_PASSWORD_HASH
    if _DUMMY_PASSWORD_HASH is None:
        _DUMMY_PASSWORD_HASH = hash_password("fluctara-constant-work-timing-dummy")
    return _DUMMY_PASSWORD_HASH


class _WorkerLifetime:
    """A weak-reference target owned only by the current worker thread."""


class _Workers(threading.local):
    """Keep a worker's lifetime independent of stores released by other threads."""

    def __init__(self) -> None:
        """Create one lifetime per thread, shared by its open account handles."""
        self.lifetime = _WorkerLifetime()


_workers = _Workers()


class UserStore:
    """SQLite-backed auth user store."""

    def __init__(self, db_path: str | Path = ":memory:"):
        """Open the store at ``db_path``; ``":memory:"`` keeps one shared in-memory database."""
        self._db_path = str(db_path)
        self._in_memory = self._db_path == ":memory:"
        self._local = threading.local()
        if self._in_memory:
            # Keep one named in-memory database alive, but never share a cursor
            # or connection across concurrent request threads.
            self._memory_uri = f"file:fluctara-users-{uuid.uuid4().hex}?mode=memory&cache=shared"
            # Only the keeper crosses threads, for shutdown after all users have stopped.
            self._keeper_conn = sqlite3.connect(self._memory_uri, uri=True, check_same_thread=False)
            with sqlite_bootstrap(self._keeper_conn):
                self._keeper_conn.row_factory = sqlite3.Row
                _ensure_users_schema(self._keeper_conn)
        else:
            ensure_sqlite_parent(self._db_path)
            self._get_conn()

    def _get_conn(self) -> sqlite3.Connection:
        """Open and migrate this thread's connection before sharing it with account operations."""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = (
                sqlite3.connect(self._memory_uri, uri=True)
                if self._in_memory
                else sqlite3.connect(self._db_path, timeout=15.0)
            )
            conn.row_factory = sqlite3.Row
            if not self._in_memory:
                with sqlite_bootstrap(conn):
                    init_sqlite_wal(conn, enable_foreign_keys=True)
                    _ensure_users_schema(conn)
            # Request workers outlive individual sockets. Retire their handles
            # on worker exit, never on the interpreter's main shutdown thread.
            if threading.current_thread() is not threading.main_thread():
                release: _WorkerCleanup = weakref.finalize(_workers.lifetime, conn.close)
                release.atexit = False
                self._local.release = release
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
        from fluctara.platform.email_change_records import email_is_reserved

        email = normalise_email(email)
        now = datetime.now(UTC).isoformat()
        uid = uuid.uuid4().hex[:16]
        pw_hash = hash_password(password)
        email_verified_at = now if email_verified else None
        conn = self._get_conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            if email_is_reserved(conn, email):
                raise ValueError("Email is unavailable")
            conn.execute(
                "INSERT INTO users ("
                "id, email, display_name, password_hash, created_at, email_verified_at"
                ") VALUES (?, ?, ?, ?, ?, ?)",
                (uid, email, display_name, pw_hash, now, email_verified_at),
            )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            raise ValueError(f"Email already exists: {email}") from exc
        except Exception:
            conn.rollback()
            raise
        row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        return _row_to_user(cast(sqlite3.Row, row))

    def create_passkey_user(
        self,
        email: str,
        display_name: str,
        *,
        user_id: str | None = None,
        email_verified: bool = False,
        preferences: dict[str, Any] | None = None,
        tenant_profile: str | None = None,
    ) -> User:
        """Create a passwordless account bound to passkeys alone.

        The stored password column carries :data:`PASSKEY_ONLY_PASSWORD_SENTINEL`,
        which lacks a PBKDF2 separator and therefore fails closed on every
        password login attempt.

        Parameters
        ----------
        email : str
            Account email address (normalised before insertion).
        display_name : str
            Human-readable display name.
        user_id : str | None, optional
            Pre-allocated opaque user handle from a passkey signup ceremony.
        email_verified : bool, optional
            Whether the address starts verified (defaults to ``False``).
        preferences : dict[str, Any] | None, optional
            Initial JSON preferences payload, if any.

        Returns
        -------
        User
            Newly persisted account record with ``has_password=False``.
        """
        from fluctara.platform.email_change_records import email_is_reserved

        email = normalise_email(email)
        now = datetime.now(UTC).isoformat()
        uid = user_id if user_id is not None else uuid.uuid4().hex[:16]
        if not uid or len(uid) > 128:
            raise ValueError("Invalid user identifier")
        email_verified_at = now if email_verified else None
        prefs_json = json.dumps(preferences or {})
        norm_tenant = (
            tenant_profile.strip().lower()
            if isinstance(tenant_profile, str) and tenant_profile.strip()
            else None
        )
        conn = self._get_conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            if email_is_reserved(conn, email):
                raise ValueError("Email is unavailable")
            conn.execute(
                "INSERT INTO users ("
                "id, email, display_name, password_hash, created_at, "
                "email_verified_at, preferences_json, tenant_profile"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    uid,
                    email,
                    display_name,
                    PASSKEY_ONLY_PASSWORD_SENTINEL,
                    now,
                    email_verified_at,
                    prefs_json,
                    norm_tenant,
                ),
            )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            raise ValueError(f"Email already exists: {email}") from exc
        except Exception:
            conn.rollback()
            raise
        row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        return _row_to_user(cast(sqlite3.Row, row))

    def has_password(self, user_id: str) -> bool:
        """Return whether ``user_id`` has a usable password configured.

        Parameters
        ----------
        user_id : str
            Account identifier.

        Returns
        -------
        bool
            ``True`` when the account has a salted PBKDF2 password hash,
            ``False`` for passkey-only or unknown accounts.
        """
        row = (
            self._get_conn()
            .execute("SELECT password_hash FROM users WHERE id = ?", (user_id,))
            .fetchone()
        )
        return bool(row and _password_hash_is_usable(str(row["password_hash"])))

    def is_email_available(self, email: str) -> bool:
        """Return whether ``email`` is neither registered nor reserved.

        Parameters
        ----------
        email : str
            Candidate account email address.

        Returns
        -------
        bool
            ``True`` when the normalised email can begin signup.
        """
        from fluctara.platform.email_change_records import email_is_reserved

        canonical = normalise_email(email)
        conn = self._get_conn()
        if conn.execute("SELECT 1 FROM users WHERE email = ? LIMIT 1", (canonical,)).fetchone():
            return False
        return not email_is_reserved(conn, canonical)

    def get_user(self, user_id: str) -> User | None:
        """Return the user with ``user_id``, or ``None``."""
        conn = self._get_conn()
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _row_to_user(row) if row else None

    def get_by_email(self, email: str) -> User | None:
        """Return the user with the normalised ``email``, or ``None``."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT * FROM users WHERE email = ?", (normalise_email(email),)
        ).fetchone()
        return _row_to_user(row) if row else None

    def set_tenant_profile(self, user_id: str, tenant_profile: str | None) -> User | None:
        """Set the server-authoritative tenant attestation profile outside user preferences."""
        cleaned = (
            tenant_profile.strip().lower()
            if isinstance(tenant_profile, str) and tenant_profile.strip()
            else None
        )
        conn = self._get_conn()
        cur = conn.execute(
            "UPDATE users SET tenant_profile = ? WHERE id = ?",
            (cleaned, user_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
        return self.get_user(user_id)

    def update_preferences(
        self,
        user_id: str,
        prefs: dict[str, Any],
        *,
        set_if_missing: bool = False,
    ) -> User | None:
        """Atomically merge ``prefs`` into ``users.preferences_json``; ``None`` if unknown.

        Existing unrelated preference keys are always preserved inside one
        ``BEGIN IMMEDIATE`` transaction. When ``set_if_missing`` is ``True``,
        each key in ``prefs`` is written only when absent or blank in the
        authoritative stored JSON, so a delayed implicit default cannot
        overwrite an already confirmed value.
        """
        conn = self._get_conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT preferences_json FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if row is None:
                conn.rollback()
                return None
            existing_raw = row["preferences_json"]
            existing: dict[str, Any] = {}
            if isinstance(existing_raw, str) and existing_raw.strip():
                loaded = json.loads(existing_raw)
                if isinstance(loaded, dict):
                    existing = dict(loaded)
            if set_if_missing:
                for key, value in prefs.items():
                    current = existing.get(key)
                    if key not in existing or current is None or current == "":
                        existing[key] = value
            else:
                existing.update(prefs)
            conn.execute(
                "UPDATE users SET preferences_json = ? WHERE id = ?",
                (json.dumps(existing), user_id),
            )
            updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        return _row_to_user(updated) if updated is not None else None

    def update_password(self, user_id: str, password: str) -> User | None:
        """Replace a password and revoke active sessions and pending registrations.

        The password hash, account session epoch, passkey security epoch, and
        deletion of every outstanding registration challenge share one immediate
        SQLite transaction. Any failure rolls the whole recovery boundary back.
        """
        password_hash = hash_password(password)
        conn = self._get_conn()
        ensure_passkey_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        try:
            cur = conn.execute(
                "UPDATE users SET password_hash = ?, security_epoch = security_epoch + 1 "
                "WHERE id = ?",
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

    def rotate_security_epoch(self, user_id: str) -> User | None:
        """Atomically advance session and passkey epochs without setting a password.

        Used by verified-email passkey recovery so active sessions, MFA
        challenges, and pending passkey ceremonies terminate in one SQLite
        transaction while preserving a passwordless account state.

        Parameters
        ----------
        user_id : str
            Account identifier.

        Returns
        -------
        User | None
            Updated account record, or ``None`` if ``user_id`` does not exist.
        """
        conn = self._get_conn()
        ensure_passkey_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        try:
            cur = conn.execute(
                "UPDATE users SET security_epoch = security_epoch + 1 WHERE id = ?",
                (user_id,),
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

    def session_epoch(self, user_id: str) -> int:
        """Return the committed account epoch used to invalidate old sessions.

        An id without an account row reads as 0, the epoch a new account starts with;
        an erased account reads :data:`~fluctara.platform.erasure_tombstones.ERASED_EPOCH`
        (-1), which no token carries, so its sessions end at erasure.
        """
        conn = self._get_conn()
        row = conn.execute("SELECT security_epoch FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            from fluctara.platform.erasure_tombstones import ERASED_EPOCH, erasure_epoch

            return ERASED_EPOCH if erasure_epoch(conn, user_id) is not None else 0
        value = row["security_epoch"]
        if not isinstance(value, int) or value < 0:
            raise RuntimeError("Account security epoch is invalid")
        return value

    def session_identity_snapshot(self, user_id: str) -> tuple[str, int] | None:
        """Read the current email and epoch from one committed account row."""
        row = (
            self._get_conn()
            .execute("SELECT email, security_epoch FROM users WHERE id = ?", (user_id,))
            .fetchone()
        )
        if row is None:
            return None
        epoch = row["security_epoch"]
        if not isinstance(epoch, int) or epoch < 0:
            raise RuntimeError("Account security epoch is invalid")
        return str(row["email"]), epoch

    def has_operator_suspension(self, user_id: str) -> bool:
        """Fail closed when the account's operator approval is on hold."""
        row = (
            self._get_conn()
            .execute("SELECT operator_suspended FROM users WHERE id = ?", (user_id,))
            .fetchone()
        )
        return bool(row and row["operator_suspended"])

    def has_grant_suspension(self, user_id: str) -> bool:
        """Whether direct product grants must be withheld from this account."""
        row = (
            self._get_conn()
            .execute("SELECT grant_suspended FROM users WHERE id = ?", (user_id,))
            .fetchone()
        )
        return bool(row and row["grant_suspended"])

    def request_email_change(self, user_id: str, new_email: str) -> IssuedEmailChange | None:
        """Replace an account's pending new-address proof."""
        from fluctara.platform.email_change_records import issue_email_change

        return issue_email_change(self._get_conn(), user_id=user_id, new_email=new_email)

    def confirm_email_change(
        self, user_id: str, new_email: str, raw_token: str
    ) -> ConfirmedEmailChange | None:
        """Apply a verified email transition and all auth holds atomically."""
        from fluctara.platform.email_change_records import confirm_email_change

        return confirm_email_change(
            self._get_conn(), user_id=user_id, new_email=new_email, raw_token=raw_token
        )

    def pending_email_change(self, user_id: str) -> ConfirmedEmailChange | None:
        """Read the committed identity transition awaiting independent approvals."""
        from fluctara.platform.email_change_records import pending_email_change

        return pending_email_change(self._get_conn(), user_id)

    def approve_email_change_authority(
        self,
        *,
        user_id: str,
        approver_user_id: str,
        change_id: str,
        authority: Literal["grant", "operator"],
    ) -> bool:
        """Record one non-self approval and release only its matching hold."""
        if authority not in {"grant", "operator"}:
            raise ValueError("Unknown email-change authority")
        from fluctara.platform.email_change_records import approve_email_change_authority

        return approve_email_change_authority(
            self._get_conn(),
            user_id=user_id,
            approver_user_id=approver_user_id,
            change_id=change_id,
            authority=authority,
        )

    def bump_security_epoch(self, user_id: str) -> int:
        """Increment ``users.security_epoch`` and rotate passkey epoch atomically.

        Invalidates every previously issued access token and open WebSocket for
        ``user_id`` once committed.

        Parameters
        ----------
        user_id : str
            Account identifier whose security epoch should advance.

        Returns
        -------
        int
            Updated security epoch (``0`` if the account does not exist).
        """
        conn = self._get_conn()
        ensure_passkey_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        try:
            cur = conn.execute(
                "UPDATE users SET security_epoch = security_epoch + 1 WHERE id = ?",
                (user_id,),
            )
            if cur.rowcount == 0:
                conn.rollback()
                return 0
            rotate_passkey_security_epoch(conn, user_id)
            row = conn.execute(
                "SELECT security_epoch FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return int(row["security_epoch"]) if row is not None else 0

    def logout_all_atomic(self, user_id: str) -> int:
        """Atomically advance security epochs and revoke all active refresh tokens."""
        from fluctara.platform.auth_tx import rotate_security_epoch_and_revoke_in_tx

        conn = self._get_conn()
        ensure_passkey_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        try:
            new_epoch = rotate_security_epoch_and_revoke_in_tx(conn, user_id)
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        return 0 if new_epoch is None else new_epoch

    def verify_password(self, email: str, password: str) -> User | None:
        """Return the user when ``password`` matches using constant-work PBKDF2.

        Runs a dummy PBKDF2 verification when ``email`` does not match any
        account so unknown-email lookups cannot be distinguished by response
        timing.
        """
        conn = self._get_conn()
        row = conn.execute(
            "SELECT * FROM users WHERE email = ?", (normalise_email(email),)
        ).fetchone()
        if row is None:
            _verify_hash(password, _dummy_password_hash())
            return None
        if not _verify_hash(password, row["password_hash"]):
            return None
        return _row_to_user(row)

    def erasure_epoch(self, user_id: str) -> int | None:
        """Return the epoch an erased account had at erasure, or ``None`` if not erased.

        Only the erasure route uses it, so a token that was current at erasure can
        resume or replay that erasure; every other route reads :meth:`session_epoch`.
        """
        from fluctara.platform.erasure_tombstones import erasure_epoch

        return erasure_epoch(self._get_conn(), user_id)

    def delete_user(self, user_id: str) -> bool:
        """Delete the account row and tombstone the id so its sessions end now."""
        conn = self._get_conn()
        from fluctara.platform.erasure_tombstones import account_epoch, record_erasure

        prior_epoch = account_epoch(conn, user_id)
        cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        if cur.rowcount > 0:
            record_erasure(conn, user_id, prior_epoch)
        conn.commit()
        return cur.rowcount > 0

    def list_users(self, limit: int = 50) -> list[User]:
        """Return up to ``limit`` users, newest first."""
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM users ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_row_to_user(r) for r in rows]

    def close_thread_connection(self) -> None:
        """Release only the current worker's connection, keeping shared data available."""
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            if release := getattr(self._local, "release", None):
                release.detach()
                self._local.release = None
            self._local.conn = None

    def close(self) -> None:
        """Close this thread's connection and the in-memory keeper, if present."""
        self.close_thread_connection()
        if self._in_memory:
            self._keeper_conn.close()
