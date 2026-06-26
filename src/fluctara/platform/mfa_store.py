# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — TOTP MFA store
"""Per-user TOTP secrets and one-time recovery codes.

The TOTP secret is *sealed* at rest with a key derived from the application secret
(which lives in the environment, not the database) using an HMAC-SHA256 keystream in
counter mode — the same PRF-in-CTR construction as HKDF-Expand. A database dump
alone therefore does not yield working TOTP secrets; the app secret is also needed.
Recovery codes are stored only as SHA-256 hashes and are consumed (deleted) on use.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import threading
from pathlib import Path

from fluctara.platform.auth import get_auth_secret
from fluctara.platform.sqlite_paths import ensure_sqlite_parent

_CREATE_MFA = """
CREATE TABLE IF NOT EXISTS mfa (
    user_id TEXT PRIMARY KEY,
    secret_sealed TEXT,
    pending_sealed TEXT,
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
    """Encrypt `plaintext` with an app-secret-derived keystream (hex: salt||ct)."""
    key = get_auth_secret().encode()
    salt = hashlib.sha256(key + b"mfa-seal").digest()[:8]
    data = plaintext.encode()
    ks = _keystream(key, salt, len(data))
    ct = bytes(a ^ b for a, b in zip(data, ks, strict=True))
    return salt.hex() + ":" + ct.hex()


def _unseal(sealed: str) -> str | None:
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
            self._shared.execute(_CREATE_MFA)
            self._shared.commit()
        else:
            self._local = threading.local()
            ensure_sqlite_parent(self._db_path)
            conn = self._conn()
            conn.execute(_CREATE_MFA)
            conn.commit()

    def _conn(self) -> sqlite3.Connection:
        if self._in_memory:
            return self._shared
        conn = getattr(getattr(self, "_local", None), "conn", None)
        if conn is None:
            conn = sqlite3.connect(self._db_path)
            conn.row_factory = sqlite3.Row
            conn.execute(_CREATE_MFA)
            conn.commit()
            self._local.conn = conn
        return conn

    def is_enabled(self, user_id: str) -> bool:
        row = (
            self._conn().execute("SELECT enabled FROM mfa WHERE user_id = ?", (user_id,)).fetchone()
        )
        return bool(row) and bool(row["enabled"])

    def start_enrollment(self, user_id: str, raw_secret: str) -> None:
        """Stash a not-yet-confirmed TOTP secret for this user."""
        conn = self._conn()
        conn.execute(
            "INSERT INTO mfa (user_id, pending_sealed, enabled) VALUES (?, ?, 0) "
            "ON CONFLICT(user_id) DO UPDATE SET pending_sealed = excluded.pending_sealed",
            (user_id, _seal(raw_secret)),
        )
        conn.commit()

    def pending_secret(self, user_id: str) -> str | None:
        row = (
            self._conn()
            .execute("SELECT pending_sealed FROM mfa WHERE user_id = ?", (user_id,))
            .fetchone()
        )
        return _unseal(row["pending_sealed"]) if row and row["pending_sealed"] else None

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
            "UPDATE mfa SET secret_sealed = pending_sealed, pending_sealed = NULL, "
            "enabled = 1, recovery_json = ? WHERE user_id = ?",
            (hashes, user_id),
        )
        conn.commit()

    def active_secret(self, user_id: str) -> str | None:
        row = (
            self._conn()
            .execute("SELECT secret_sealed, enabled FROM mfa WHERE user_id = ?", (user_id,))
            .fetchone()
        )
        if not row or not row["enabled"] or not row["secret_sealed"]:
            return None
        return _unseal(row["secret_sealed"])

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
