# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — TOTP MFA store
"""Per-user TOTP secrets and one-time recovery codes.

TOTP secrets are sealed at rest with an AES-GCM key derived from the application
secret, which lives in the environment and not in the database. Existing
pre-AEAD rows are migrated non-destructively the next time they are read.
Recovery codes are stored only as SHA-256 hashes and are consumed on use.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sqlite3
import threading
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from fluctara.platform.auth import get_auth_secret
from fluctara.platform.sqlite_paths import ensure_sqlite_parent

MFA_SECRET_VERSION = 2

_CREATE_MFA = """
CREATE TABLE IF NOT EXISTS mfa (
    user_id TEXT PRIMARY KEY,
    secret_sealed TEXT,
    secret_version INTEGER NOT NULL DEFAULT 1,
    pending_sealed TEXT,
    pending_version INTEGER NOT NULL DEFAULT 1,
    enabled INTEGER NOT NULL DEFAULT 0,
    recovery_json TEXT NOT NULL DEFAULT '[]'
)
"""


def _keystream(key: bytes, salt: bytes, length: int) -> bytes:
    """HMAC-SHA256 counter-mode keystream (HKDF-Expand style)."""
    out = b""
    counter = 0
    while len(out) < length:
        out += hmac.new(key, salt + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        counter += 1
    return out[:length]


def _seal(plaintext: str) -> str:
    """Encrypt ``plaintext`` with authenticated encryption."""
    key = _aead_key()
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode(), b"fluctara-mfa-v2")
    return "v2:" + base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def _unseal(sealed: str) -> str | None:
    if sealed.startswith("v2:"):
        return _unseal_v2(sealed)
    return _unseal_legacy(sealed)


def _aead_key() -> bytes:
    return hashlib.sha256(get_auth_secret().encode() + b"fluctara-mfa-aesgcm-v2").digest()


def _unseal_v2(sealed: str) -> str | None:
    payload = sealed.removeprefix("v2:")
    try:
        raw = base64.urlsafe_b64decode(payload.encode("ascii"))
    except ValueError:
        return None
    if len(raw) < 13:
        return None
    nonce = raw[:12]
    ciphertext = raw[12:]
    try:
        data = AESGCM(_aead_key()).decrypt(nonce, ciphertext, b"fluctara-mfa-v2")
    except InvalidTag:
        return None
    return data.decode("utf-8")


def _seal_legacy(plaintext: str) -> str:
    """Legacy unauthenticated keystream seal retained only for row migration."""
    key = get_auth_secret().encode()
    salt = hashlib.sha256(key + b"mfa-seal").digest()[:8]
    data = plaintext.encode()
    ks = _keystream(key, salt, len(data))
    ct = bytes(a ^ b for a, b in zip(data, ks, strict=True))
    return salt.hex() + ":" + ct.hex()


def _unseal_legacy(sealed: str) -> str | None:
    if ":" not in sealed:
        return None
    salt_hex, ct_hex = sealed.split(":", 1)
    try:
        salt = bytes.fromhex(salt_hex)
        ct = bytes.fromhex(ct_hex)
    except ValueError:
        return None
    key = get_auth_secret().encode()
    ks = _keystream(key, salt, len(ct))
    return bytes(a ^ b for a, b in zip(ct, ks, strict=True)).decode(errors="replace")


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.strip().replace("-", "").encode()).hexdigest()


class MFAStore:
    """SQLite-backed per-user TOTP/MFA state (shares the auth database)."""

    def __init__(self, db_path: str | Path = ":memory:"):
        self._db_path = str(db_path)
        self._in_memory = self._db_path == ":memory:"
        if self._in_memory:
            self._shared = sqlite3.connect(":memory:", check_same_thread=False)
            self._shared.row_factory = sqlite3.Row
            self._ensure_schema(self._shared)
        else:
            self._local = threading.local()
            ensure_sqlite_parent(self._db_path)
            conn = self._conn()
            self._ensure_schema(conn)

    def _conn(self) -> sqlite3.Connection:
        if self._in_memory:
            return self._shared
        conn = getattr(getattr(self, "_local", None), "conn", None)
        if conn is None:
            conn = sqlite3.connect(self._db_path)
            conn.row_factory = sqlite3.Row
            self._ensure_schema(conn)
            self._local.conn = conn
        return conn

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        conn.execute(_CREATE_MFA)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(mfa)").fetchall()}
        if "secret_version" not in columns:
            conn.execute("ALTER TABLE mfa ADD COLUMN secret_version INTEGER NOT NULL DEFAULT 1")
        if "pending_version" not in columns:
            conn.execute("ALTER TABLE mfa ADD COLUMN pending_version INTEGER NOT NULL DEFAULT 1")
        if "last_totp_step" not in columns:
            conn.execute("ALTER TABLE mfa ADD COLUMN last_totp_step INTEGER")
        conn.commit()

    def is_enabled(self, user_id: str) -> bool:
        row = (
            self._conn().execute("SELECT enabled FROM mfa WHERE user_id = ?", (user_id,)).fetchone()
        )
        return bool(row) and bool(row["enabled"])

    def start_enrollment(self, user_id: str, raw_secret: str) -> None:
        """Stash a not-yet-confirmed TOTP secret for this user."""
        conn = self._conn()
        conn.execute(
            """
            INSERT INTO mfa (user_id, pending_sealed, pending_version, enabled)
            VALUES (?, ?, ?, 0)
            ON CONFLICT(user_id) DO UPDATE SET
                pending_sealed = excluded.pending_sealed,
                pending_version = excluded.pending_version
            """,
            (user_id, _seal(raw_secret), MFA_SECRET_VERSION),
        )
        conn.commit()

    def pending_secret(self, user_id: str) -> str | None:
        row = (
            self._conn()
            .execute(
                "SELECT pending_sealed, pending_version FROM mfa WHERE user_id = ?",
                (user_id,),
            )
            .fetchone()
        )
        if not row or not row["pending_sealed"]:
            return None
        secret = _unseal(row["pending_sealed"])
        if secret is not None and row["pending_version"] != MFA_SECRET_VERSION:
            self._migrate_secret_column(user_id, "pending", secret)
        return secret

    def confirm_enrollment(self, user_id: str, recovery_codes: list[str]) -> None:
        """Promote the pending secret to active, store hashed recovery codes."""
        conn = self._conn()
        row = conn.execute(
            "SELECT pending_sealed FROM mfa WHERE user_id = ?", (user_id,)
        ).fetchone()
        if not row or not row["pending_sealed"]:
            raise ValueError("no pending enrollment")
        hashes = json.dumps([_hash_code(c) for c in recovery_codes])
        conn.execute(
            "UPDATE mfa SET secret_sealed = pending_sealed, secret_version = pending_version, "
            "pending_sealed = NULL, pending_version = ?, "
            "enabled = 1, recovery_json = ? WHERE user_id = ?",
            (MFA_SECRET_VERSION, hashes, user_id),
        )
        conn.commit()

    def active_secret(self, user_id: str) -> str | None:
        row = (
            self._conn()
            .execute(
                "SELECT secret_sealed, secret_version, enabled FROM mfa WHERE user_id = ?",
                (user_id,),
            )
            .fetchone()
        )
        if not row or not row["enabled"] or not row["secret_sealed"]:
            return None
        secret = _unseal(row["secret_sealed"])
        if secret is not None and row["secret_version"] != MFA_SECRET_VERSION:
            self._migrate_secret_column(user_id, "secret", secret)
        return secret

    def accept_totp_step(self, user_id: str, step: int) -> bool:
        """Accept a TOTP time step once: only a step later than every accepted one passes.

        RFC 6238 section 5.2 requires that a code is not accepted a second time after it
        validated; recording the step makes the replay of a seen code (or of an earlier
        one still inside the verification window) fail. The check and the update are one
        statement, so two concurrent uses of one code cannot both pass.

        Parameters
        ----------
        user_id : str
            Account whose MFA row records the accepted steps.
        step : int
            Time step of the code that just matched.

        Returns
        -------
        bool
            ``True`` when the step was newer than the last accepted one and is now recorded.
        """
        conn = self._conn()
        cursor = conn.execute(
            "UPDATE mfa SET last_totp_step = ? WHERE user_id = ? "
            "AND (last_totp_step IS NULL OR last_totp_step < ?)",
            (step, user_id, step),
        )
        conn.commit()
        return cursor.rowcount == 1

    def consume_recovery(self, user_id: str, code: str) -> bool:
        """Spend a one-time recovery code (removes it); True if it matched."""
        conn = self._conn()
        row = conn.execute("SELECT recovery_json FROM mfa WHERE user_id = ?", (user_id,)).fetchone()
        if not row:
            return False
        codes: list[str] = json.loads(row["recovery_json"])
        target = _hash_code(code)
        if target not in codes:
            return False
        codes.remove(target)
        conn.execute(
            "UPDATE mfa SET recovery_json = ? WHERE user_id = ?",
            (json.dumps(codes), user_id),
        )
        conn.commit()
        return True

    def disable(self, user_id: str) -> None:
        """Turn MFA off and wipe the stored secret + recovery codes."""
        conn = self._conn()
        conn.execute("DELETE FROM mfa WHERE user_id = ?", (user_id,))
        conn.commit()

    def _migrate_secret_column(self, user_id: str, column: str, raw_secret: str) -> None:
        if column not in {"secret", "pending"}:
            raise ValueError("unknown MFA secret column")
        conn = self._conn()
        # {column} is validated against {"secret", "pending"} above, so the
        # interpolation is a fixed allowlist, not user input.
        set_clause = f"{column}_sealed = ?, {column}_version = ?"
        conn.execute(
            f"UPDATE mfa SET {set_clause} WHERE user_id = ?",  # nosec B608
            (_seal(raw_secret), MFA_SECRET_VERSION, user_id),
        )
        conn.commit()
