# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebAuthn passkey store
"""Persistent one-use WebAuthn ceremonies and registered public credentials."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fluctara.platform.auth_tx import (
    ensure_security_notice_outbox,
    rotate_security_epoch_and_revoke_in_tx,
)
from fluctara.platform.passkey_aaguid import ZERO_AAGUID, normalise_aaguid
from fluctara.platform.passkey_records import (
    PasskeyChallenge,
    PasskeyCredential,
    credential_from_row,
    ensure_passkey_schema,
    passkey_security_epoch,
    rotate_passkey_security_epoch,
)
from fluctara.platform.sqlite_paths import (
    adopt_thread_connection,
    close_with_owner,
    ensure_sqlite_parent,
    release_thread_connection,
)

PASSKEY_CHALLENGE_TTL_S = 300
# Live authentication ceremonies across every client. One client cannot fill this
# by itself: each client network keeps at most PASSKEY_AUTHENTICATION_CLIENT_QUOTA.
PASSKEY_AUTHENTICATION_CHALLENGE_CAP = 1024
PASSKEY_AUTHENTICATION_CLIENT_QUOTA = 8
_PURPOSES = frozenset({"authentication", "registration", "signup", "recovery", "reauthentication"})
_EPOCH_BOUND_PURPOSES = frozenset({"registration", "recovery", "reauthentication"})
_TRANSPORTS = frozenset({"ble", "cable", "hybrid", "internal", "nfc", "smart-card", "usb"})


def _decode_challenge_metadata(raw: object) -> dict[str, Any] | None:
    """Decode stored JSON metadata for one ceremony challenge, failing closed on corruption."""
    if not isinstance(raw, str):
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    return parsed


class PasskeyStore:
    """SQLite-backed credential and ceremony state sharing the auth database."""

    def __init__(self, db_path: str | Path = ":memory:"):
        """Open the store at ``db_path`` (one shared connection for ``":memory:"``)."""
        self._db_path = str(db_path)
        self._in_memory = self._db_path == ":memory:"
        self._local = threading.local()
        self._lock = threading.RLock()
        if self._in_memory:
            self._shared = sqlite3.connect(":memory:", check_same_thread=False)
            close_with_owner(self, self._shared)
            self._shared.row_factory = sqlite3.Row
            ensure_passkey_schema(self._shared)
        else:
            ensure_sqlite_parent(self._db_path)
            ensure_passkey_schema(self._conn())

    def _conn(self) -> sqlite3.Connection:
        if self._in_memory:
            return self._shared
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self._db_path, timeout=5.0, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout = 5000")
            adopt_thread_connection(self._local, conn, self)
        return conn

    def begin_challenge(
        self,
        purpose: str,
        user_id: str | None,
        *,
        now: int | None = None,
        expected_security_epoch: int | None = None,
        metadata: dict[str, Any] | None = None,
        client_key: str | None = None,
    ) -> tuple[str, bytes]:
        """Persist and return an opaque one-use ceremony token plus challenge.

        Epoch-bound ceremonies (``registration``, ``recovery``,
        ``reauthentication``) bind the account's current passkey security epoch
        so intervening password resets or account recoveries invalidate them
        atomically.
        """
        if purpose not in _PURPOSES:
            raise ValueError("unknown passkey challenge purpose")
        if user_id is not None and (not user_id or len(user_id) > 128):
            raise ValueError("invalid passkey challenge user")
        if (purpose in _EPOCH_BOUND_PURPOSES or purpose == "signup") and user_id is None:
            raise ValueError(f"{purpose} challenge requires a user")
        if expected_security_epoch is not None and expected_security_epoch < 0:
            raise ValueError("invalid expected passkey security epoch")
        if client_key is not None and (
            not isinstance(client_key, str) or not 1 <= len(client_key) <= 64
        ):
            raise ValueError("invalid passkey challenge client")
        issued_at = int(time.time()) if now is None else now
        token = secrets.token_urlsafe(32)
        challenge = os.urandom(32)
        metadata_json = json.dumps(metadata or {}, separators=(",", ":"))
        with self._lock:
            conn = self._conn()
            conn.execute("BEGIN IMMEDIATE")
            try:
                security_epoch = (
                    passkey_security_epoch(conn, user_id)
                    if purpose in _EPOCH_BOUND_PURPOSES and user_id is not None
                    else None
                )
                if (
                    expected_security_epoch is not None
                    and security_epoch != expected_security_epoch
                ):
                    raise ValueError("passkey security epoch changed")
                conn.execute("DELETE FROM passkey_challenges WHERE expires_at < ?", (issued_at,))
                conn.execute(
                    "INSERT INTO passkey_challenges "
                    "(token_hash, purpose, user_id, challenge, expires_at, "
                    "security_epoch, metadata_json, client_key) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        hashlib.sha256(token.encode("ascii")).digest(),
                        purpose,
                        user_id,
                        challenge,
                        issued_at + PASSKEY_CHALLENGE_TTL_S,
                        security_epoch,
                        metadata_json,
                        client_key,
                    ),
                )
                if purpose == "authentication":
                    _enforce_authentication_challenge_bounds(conn, issued_at, client_key)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return token, challenge

    def count_challenges(self, purpose: str | None = None) -> int:
        """How many ceremonies are stored. Tests use this to see the cap."""
        if purpose is None:
            row = self._conn().execute("SELECT COUNT(*) FROM passkey_challenges").fetchone()
        else:
            row = (
                self._conn()
                .execute(
                    "SELECT COUNT(*) FROM passkey_challenges WHERE purpose = ?",
                    (purpose,),
                )
                .fetchone()
            )
        return int(row[0] if row else 0)

    def consume_challenge(
        self,
        token: str,
        purpose: str,
        *,
        now: int | None = None,
    ) -> PasskeyChallenge | None:
        """Atomically consume a non-expired challenge bound to ``purpose``."""
        if purpose not in _PURPOSES or not token or len(token) > 256:
            return None
        checked_at = int(time.time()) if now is None else now
        token_hash = hashlib.sha256(token.encode("utf-8")).digest()
        with self._lock:
            conn = self._conn()
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT purpose, user_id, challenge, expires_at, "
                    "security_epoch, metadata_json "
                    "FROM passkey_challenges "
                    "WHERE token_hash = ?",
                    (token_hash,),
                ).fetchone()
                conn.execute(
                    "DELETE FROM passkey_challenges WHERE token_hash = ?",
                    (token_hash,),
                )
                valid_epoch = True
                if row is not None and row["purpose"] in _EPOCH_BOUND_PURPOSES:
                    stored_user = row["user_id"]
                    stored_epoch = row["security_epoch"]
                    valid_epoch = (
                        isinstance(stored_user, str)
                        and isinstance(stored_epoch, int)
                        and not isinstance(stored_epoch, bool)
                        and stored_epoch == passkey_security_epoch(conn, stored_user)
                    )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        if (
            row is None
            or row["purpose"] != purpose
            or int(row["expires_at"]) < checked_at
            or not valid_epoch
        ):
            return None
        metadata = _decode_challenge_metadata(row["metadata_json"])
        if metadata is None:
            return None
        return PasskeyChallenge(
            purpose=str(row["purpose"]),
            user_id=str(row["user_id"]) if row["user_id"] is not None else None,
            challenge=bytes(row["challenge"]),
            security_epoch=(
                int(row["security_epoch"]) if row["security_epoch"] is not None else None
            ),
            metadata=metadata,
        )

    def security_epoch(self, user_id: str) -> int:
        """Return the epoch that binds new registration and recovery ceremonies."""
        if not user_id or len(user_id) > 128:
            raise ValueError("invalid passkey security-epoch user")
        with self._lock:
            return passkey_security_epoch(self._conn(), user_id)

    def rotate_security_epoch(self, user_id: str) -> int:
        """Atomically rotate an epoch and invalidate epoch-bound ceremonies."""
        if not user_id or len(user_id) > 128:
            raise ValueError("invalid passkey security-epoch user")
        with self._lock:
            conn = self._conn()
            conn.execute("BEGIN IMMEDIATE")
            try:
                rotated = rotate_passkey_security_epoch(conn, user_id)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return rotated

    def add_credential(
        self,
        *,
        credential_id: bytes,
        user_id: str,
        public_key: bytes,
        sign_count: int,
        device_type: str,
        backed_up: bool,
        transports: list[str],
        label: str,
        aaguid: str = ZERO_AAGUID,
        attestation_fmt: str = "none",
        attestation_verified: bool = False,
        now: int | None = None,
    ) -> None:
        """Persist one verified credential, rejecting invalid or duplicate state."""
        if not credential_id or len(credential_id) > 1024:
            raise ValueError("invalid credential ID")
        if not public_key or len(public_key) > 4096:
            raise ValueError("invalid credential public key")
        if not user_id or len(user_id) > 128 or sign_count < 0:
            raise ValueError("invalid credential owner or sign count")
        if not device_type or len(device_type) > 64:
            raise ValueError("invalid credential device type")
        clean_transports = sorted(set(transports))
        if any(item not in _TRANSPORTS for item in clean_transports):
            raise ValueError("invalid credential transports")
        clean_label = label.strip()
        if not clean_label or len(clean_label) > 64:
            raise ValueError("passkey label must contain 1 to 64 characters")
        clean_aaguid = normalise_aaguid(aaguid)
        clean_fmt = attestation_fmt.strip().lower()
        if not clean_fmt or len(clean_fmt) > 64:
            raise ValueError("invalid attestation format")
        created_at = int(time.time()) if now is None else now
        with self._lock:
            conn = self._conn()
            try:
                conn.execute(
                    "INSERT INTO passkey_credentials "
                    "(credential_id, user_id, public_key, sign_count, device_type, backed_up, "
                    "transports_json, label, created_at, aaguid, attestation_fmt, "
                    "attestation_verified) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        credential_id,
                        user_id,
                        public_key,
                        sign_count,
                        device_type,
                        int(backed_up),
                        json.dumps(clean_transports, separators=(",", ":")),
                        clean_label,
                        created_at,
                        clean_aaguid,
                        clean_fmt,
                        int(attestation_verified),
                    ),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def get_credential(self, credential_id: bytes) -> PasskeyCredential | None:
        """Return one passkey credential by credential identifier."""
        row = (
            self._conn()
            .execute("SELECT * FROM passkey_credentials WHERE credential_id = ?", (credential_id,))
            .fetchone()
        )
        return credential_from_row(row) if row else None

    def list_credentials(self, user_id: str) -> list[PasskeyCredential]:
        """List passkey credentials registered to one user."""
        rows = (
            self._conn()
            .execute(
                "SELECT * FROM passkey_credentials WHERE user_id = ? "
                "ORDER BY created_at, credential_id",
                (user_id,),
            )
            .fetchall()
        )
        return [credential_from_row(row) for row in rows]

    def has_credentials(self, user_id: str) -> bool:
        """Return whether a user has any registered passkey credentials."""
        row = (
            self._conn()
            .execute("SELECT 1 FROM passkey_credentials WHERE user_id = ? LIMIT 1", (user_id,))
            .fetchone()
        )
        return row is not None

    def mark_authenticated(
        self,
        credential_id: bytes,
        *,
        expected_sign_count: int,
        new_sign_count: int,
        backed_up: bool,
        now: int | None = None,
    ) -> bool:
        """Atomically advance verified authenticator state, rejecting races/replay."""
        if expected_sign_count < 0 or new_sign_count < 0:
            return False
        used_at = int(time.time()) if now is None else now
        with self._lock:
            conn = self._conn()
            cur = conn.execute(
                "UPDATE passkey_credentials SET sign_count = ?, backed_up = ?, last_used_at = ? "
                "WHERE credential_id = ? AND sign_count = ?",
                (new_sign_count, int(backed_up), used_at, credential_id, expected_sign_count),
            )
            conn.commit()
        return cur.rowcount == 1

    def delete_credential(
        self,
        user_id: str,
        credential_id: bytes,
        *,
        keep_minimum: int = 0,
    ) -> bool:
        """Delete one passkey credential owned by a user.

        Parameters
        ----------
        user_id : str
            Account identifier owning the credential.
        credential_id : bytes
            Raw credential identifier to delete.
        keep_minimum : int
            Minimum number of credentials that must remain on the account
            (for example ``1`` for passwordless accounts). When deleting the
            target credential would drop the count below ``keep_minimum``, a
            :class:`ValueError` is raised inside the immediate transaction.
            Optional.

        Returns
        -------
        bool
            ``True`` when the owned credential was deleted, ``False`` if it was
            not found for ``user_id``.

        Raises
        ------
        Exception
            The credential deletion transaction failed.
        ValueError
            Deleting this credential would remove the last passkey.
        """
        with self._lock:
            conn = self._conn()
            conn.execute("BEGIN IMMEDIATE")
            try:
                if keep_minimum > 0:
                    owned = conn.execute(
                        "SELECT 1 FROM passkey_credentials WHERE user_id = ? AND credential_id = ?",
                        (user_id, credential_id),
                    ).fetchone()
                    if owned is None:
                        conn.rollback()
                        return False
                    total = int(
                        conn.execute(
                            "SELECT COUNT(*) FROM passkey_credentials WHERE user_id = ?",
                            (user_id,),
                        ).fetchone()[0]
                    )
                    if total <= keep_minimum:
                        raise ValueError("cannot remove the last remaining passkey")
                cur = conn.execute(
                    "DELETE FROM passkey_credentials WHERE user_id = ? AND credential_id = ?",
                    (user_id, credential_id),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return cur.rowcount == 1

    def delete_credential_and_revoke(
        self,
        user_id: str,
        credential_id: bytes,
        *,
        keep_minimum: int = 0,
        in_tx_hook: Callable[[sqlite3.Connection, int | None], None] | None = None,
    ) -> tuple[bool, int | None]:
        """Delete one passkey, rotate epochs, revoke refresh tokens, and commit hooks atomically."""
        with self._lock:
            conn = self._conn()
            ensure_security_notice_outbox(conn)
            conn.execute("BEGIN IMMEDIATE")
            try:
                if keep_minimum > 0:
                    owned = conn.execute(
                        "SELECT 1 FROM passkey_credentials WHERE user_id = ? AND credential_id = ?",
                        (user_id, credential_id),
                    ).fetchone()
                    if owned is None:
                        conn.rollback()
                        return False, None
                    total = int(
                        conn.execute(
                            "SELECT COUNT(*) FROM passkey_credentials WHERE user_id = ?",
                            (user_id,),
                        ).fetchone()[0]
                    )
                    if total <= keep_minimum:
                        conn.rollback()
                        raise ValueError("Cannot delete the last remaining passkey")
                cur = conn.execute(
                    "DELETE FROM passkey_credentials WHERE user_id = ? AND credential_id = ?",
                    (user_id, credential_id),
                )
                if cur.rowcount != 1:
                    conn.rollback()
                    return False, None
                new_epoch = rotate_security_epoch_and_revoke_in_tx(conn, user_id)
                if in_tx_hook is not None:
                    in_tx_hook(conn, new_epoch)
                conn.commit()
                return True, new_epoch
            except Exception:
                if conn.in_transaction:
                    conn.rollback()
                raise

    def close(self) -> None:
        """Close the backing store and release its database resources."""
        with self._lock:
            if self._in_memory:
                self._shared.close()
                return
            release_thread_connection(self._local)


# Two fixed statements rather than one assembled at run time: every value is a bound
# parameter, so no part of the SQL text depends on data.
_DELETE_OLDEST_UNKEYED_AUTHENTICATION = """
    DELETE FROM passkey_challenges
    WHERE rowid IN (
        SELECT rowid FROM passkey_challenges
        WHERE purpose = 'authentication' AND expires_at >= ? AND client_key IS NULL
        ORDER BY rowid ASC
        LIMIT ?
    )
"""
_DELETE_OLDEST_KEYED_AUTHENTICATION = """
    DELETE FROM passkey_challenges
    WHERE rowid IN (
        SELECT rowid FROM passkey_challenges
        WHERE purpose = 'authentication' AND expires_at >= ? AND client_key = ?
        ORDER BY rowid ASC
        LIMIT ?
    )
"""


def _delete_oldest_authentication(
    conn: sqlite3.Connection,
    now: int,
    *,
    client_key: str | None,
    limit: int,
) -> None:
    """Delete the oldest live authentication rows for one client, or for every client."""
    if limit <= 0:
        return
    if client_key is None:
        conn.execute(_DELETE_OLDEST_UNKEYED_AUTHENTICATION, (now, limit))
    else:
        conn.execute(_DELETE_OLDEST_KEYED_AUTHENTICATION, (now, client_key, limit))


def _enforce_authentication_challenge_bounds(
    conn: sqlite3.Connection,
    now: int,
    client_key: str | None,
) -> None:
    """Keep one client's ceremonies inside the quota, then the whole table inside the cap.

    The quota drops that client's own oldest rows, so a refresh cannot fill the
    table. When the table is still over the cap, the oldest row of the client
    who currently holds the most is dropped. A client with fewer live ceremonies
    is left alone.
    """
    if client_key is not None:
        row = conn.execute(
            """
            SELECT COUNT(*) FROM passkey_challenges
            WHERE purpose = 'authentication' AND expires_at >= ? AND client_key = ?
            """,
            (now, client_key),
        ).fetchone()
        held = int(row[0] if row else 0)
        _delete_oldest_authentication(
            conn,
            now,
            client_key=client_key,
            limit=held - PASSKEY_AUTHENTICATION_CLIENT_QUOTA,
        )
    row = conn.execute(
        """
        SELECT COUNT(*) FROM passkey_challenges
        WHERE purpose = 'authentication' AND expires_at >= ?
        """,
        (now,),
    ).fetchone()
    overflow = int(row[0] if row else 0) - PASSKEY_AUTHENTICATION_CHALLENGE_CAP
    for _ in range(max(0, overflow)):
        hog = conn.execute(
            """
            SELECT client_key FROM passkey_challenges
            WHERE purpose = 'authentication' AND expires_at >= ?
            GROUP BY client_key
            ORDER BY COUNT(*) DESC, MIN(rowid) ASC
            LIMIT 1
            """,
            (now,),
        ).fetchone()
        if hog is None:
            return
        _delete_oldest_authentication(conn, now, client_key=hog[0], limit=1)
