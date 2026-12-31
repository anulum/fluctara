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

Rotating ``FLUCTARA_AUTH_SECRET`` would otherwise make every stored TOTP secret
unreadable and leave each MFA account with its recovery codes only. During a
rotation the old secret goes into ``FLUCTARA_AUTH_SECRET_PREVIOUS``: a row sealed
under it is opened and re-sealed under the current secret when read, and
:meth:`MFAStore.reseal_all` (run when the process store is created) re-seals every
row at once, so the previous secret can be removed afterwards.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from fluctara.config import previous_auth_secrets
from fluctara.platform.auth import get_auth_secret
from fluctara.platform.auth_tx import (
    ensure_security_notice_outbox,
    rotate_security_epoch_and_revoke_in_tx,
)
from fluctara.platform.passkey_records import ensure_passkey_schema
from fluctara.platform.sqlite_paths import (
    SchemaCheck,
    adopt_thread_connection,
    close_with_owner,
    ensure_sqlite_parent,
    release_thread_connection,
    sqlite_bootstrap,
)

logger = logging.getLogger(__name__)

#: A TOTP secret is base32; an unauthenticated legacy seal opened with a wrong key is noise.
_BASE32_SECRET = re.compile(r"[A-Z2-7]+=*")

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
    return _open(sealed)[0]


def _open(sealed: str) -> tuple[str | None, bool]:
    """Open ``sealed`` with the current secret, then with each previous one.

    Returns the plaintext (``None`` when no key opens it) and whether it must be
    re-sealed: opened only by a previous secret, or still in the legacy format.
    """
    secrets_in_order = (get_auth_secret(), *previous_auth_secrets())
    for position, secret in enumerate(secrets_in_order):
        if sealed.startswith("v2:"):
            plaintext = _unseal_v2(sealed, secret)
        else:
            plaintext = _unseal_legacy(sealed, secret)
            if plaintext is not None and not _BASE32_SECRET.fullmatch(plaintext):
                plaintext = None  # the legacy seal has no tag: a wrong key yields noise
        if plaintext is not None:
            return plaintext, position > 0 or not sealed.startswith("v2:")
    return None, False


def _aead_key(secret: str | None = None) -> bytes:
    material = get_auth_secret() if secret is None else secret
    return hashlib.sha256(material.encode() + b"fluctara-mfa-aesgcm-v2").digest()


def _unseal_v2(sealed: str, secret: str | None = None) -> str | None:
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
        data = AESGCM(_aead_key(secret)).decrypt(nonce, ciphertext, b"fluctara-mfa-v2")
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


def _unseal_legacy(sealed: str, secret: str | None = None) -> str | None:
    if ":" not in sealed:
        return None
    salt_hex, ct_hex = sealed.split(":", 1)
    try:
        salt = bytes.fromhex(salt_hex)
        ct = bytes.fromhex(ct_hex)
    except ValueError:
        return None
    key = (get_auth_secret() if secret is None else secret).encode()
    ks = _keystream(key, salt, len(ct))
    return bytes(a ^ b for a, b in zip(ct, ks, strict=True)).decode(errors="replace")


_CREATE_MFA_USED_CHALLENGES = """
CREATE TABLE IF NOT EXISTS mfa_used_challenges (
    jti TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    expires_at INTEGER NOT NULL
)
"""


def _normalise_recovery_code(code: str) -> str:
    """Canonicalise a human-entered recovery code by stripping whitespace and hyphens."""
    return code.strip().replace("-", "").replace(" ", "").upper()


def _hash_code(code: str, secret: str | None = None) -> str:
    """Keyed HMAC-SHA256 digest of a normalised recovery code."""
    key = (get_auth_secret() if secret is None else secret).encode()
    msg = b"mfa-recovery-v2:" + _normalise_recovery_code(code).encode()
    return "v2:" + hmac.new(key, msg, hashlib.sha256).hexdigest()


def _legacy_hash_code(code: str) -> str:
    """Legacy unsalted SHA-256 recovery code digest retained strictly for verifying old rows."""
    return hashlib.sha256(code.strip().replace("-", "").encode()).hexdigest()


def _match_recovery_index(codes: list[str], candidate: str) -> int | None:
    """Locate ``candidate`` across current and rotated auth secrets plus legacy digests."""
    v2_digests = tuple(
        _hash_code(candidate, secret) for secret in (get_auth_secret(), *previous_auth_secrets())
    )
    legacy_digest = _legacy_hash_code(candidate)
    for idx, stored in enumerate(codes):
        if stored.startswith("v2:"):
            if any(hmac.compare_digest(stored, digest) for digest in v2_digests):
                return idx
        elif hmac.compare_digest(stored, legacy_digest):
            return idx
    return None


_RESEAL_STATEMENTS = {
    "secret": "UPDATE mfa SET secret_sealed = ?, secret_version = ? WHERE user_id = ?",
    "pending": "UPDATE mfa SET pending_sealed = ?, pending_version = ? WHERE user_id = ?",
}
"""The statement that stores a resealed secret, for each column that holds one."""


class MFAStore:
    """SQLite-backed per-user TOTP/MFA state (shares the auth database)."""

    def __init__(self, db_path: str | Path = ":memory:"):
        """Open the store at ``db_path`` (one shared connection for ``":memory:"``)."""
        self._db_path = str(db_path)
        self._in_memory = self._db_path == ":memory:"
        if self._in_memory:
            self._shared = sqlite3.connect(":memory:", check_same_thread=False)
            close_with_owner(self, self._shared)
            self._shared.row_factory = sqlite3.Row
            self._ensure_schema(self._shared)
        else:
            self._local = threading.local()
            self._schema = SchemaCheck(self._db_path)
            ensure_sqlite_parent(self._db_path)
            self._conn()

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
                self._schema.run(conn, self._ensure_schema)
            adopt_thread_connection(self._local, conn, self)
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
        if "pending_enrollment_id" not in columns:
            conn.execute("ALTER TABLE mfa ADD COLUMN pending_enrollment_id TEXT")
        if "last_enrollment_id" not in columns:
            conn.execute("ALTER TABLE mfa ADD COLUMN last_enrollment_id TEXT")
        if "recovery_handoff_sealed" not in columns:
            conn.execute("ALTER TABLE mfa ADD COLUMN recovery_handoff_sealed TEXT")
        if "recovery_handoff_expires_at" not in columns:
            conn.execute("ALTER TABLE mfa ADD COLUMN recovery_handoff_expires_at INTEGER")
        # Explicitly retire legacy unconfirmed pending rows lacking a bound enrollment_id
        # while preserving all already-enabled (enabled = 1) factors intact.
        conn.execute(
            "DELETE FROM mfa WHERE enabled = 0 "
            "AND (pending_enrollment_id IS NULL OR pending_enrollment_id = '')"
        )
        conn.execute(_CREATE_MFA_USED_CHALLENGES)
        ensure_security_notice_outbox(conn)
        # A change of the second factor also ends the pending passkey ceremonies of the account.
        ensure_passkey_schema(conn)
        conn.commit()

    def close(self) -> None:
        """Close the active SQLite connection held by this store."""
        if self._in_memory:
            self._shared.close()
            return
        release_thread_connection(self._local)

    def is_enabled(self, user_id: str) -> bool:
        """Whether the user has confirmed MFA enrollment."""
        row = (
            self._conn().execute("SELECT enabled FROM mfa WHERE user_id = ?", (user_id,)).fetchone()
        )
        return bool(row) and bool(row["enabled"])

    def start_enrollment(
        self,
        user_id: str,
        raw_secret: str,
        *,
        in_tx_hook: Callable[[sqlite3.Connection], None] | None = None,
    ) -> str:
        """Stash a not-yet-confirmed TOTP secret bound to a fresh enrollment identifier.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        raw_secret : str
            Secret to enrol for the second factor.
        in_tx_hook : Callable[[sqlite3.Connection], None] | None
            Callback executed inside the enrolment transaction.

        Returns
        -------
        str
            Server-generated ``enrollment_id`` that must match when confirming
            enrollment so a concurrent refresh cannot promote a different secret.

        Raises
        ------
        Exception
            The enrolment transaction failed.
        ValueError
            A second factor is already enabled.
        """
        enrollment_id = secrets.token_urlsafe(24)
        conn = self._conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute("SELECT enabled FROM mfa WHERE user_id = ?", (user_id,)).fetchone()
            if row and row["enabled"]:
                conn.rollback()
                raise ValueError("MFA is already enabled")
            conn.execute(
                """
                INSERT INTO mfa (
                    user_id, pending_sealed, pending_version, pending_enrollment_id, enabled
                )
                VALUES (?, ?, ?, ?, 0)
                ON CONFLICT(user_id) DO UPDATE SET
                    pending_sealed = excluded.pending_sealed,
                    pending_version = excluded.pending_version,
                    pending_enrollment_id = excluded.pending_enrollment_id
                WHERE mfa.enabled = 0
                """,
                (user_id, _seal(raw_secret), MFA_SECRET_VERSION, enrollment_id),
            )
            if in_tx_hook is not None:
                in_tx_hook(conn)
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        return enrollment_id

    def pending_enrollment(self, user_id: str) -> tuple[str, str] | None:
        """Return ``(unsealed_secret, enrollment_id)`` for a bound pending row, else ``None``."""
        row = (
            self._conn()
            .execute(
                "SELECT pending_sealed, pending_version, pending_enrollment_id "
                "FROM mfa WHERE user_id = ? AND enabled = 0 "
                "AND pending_sealed IS NOT NULL "
                "AND pending_enrollment_id IS NOT NULL AND pending_enrollment_id != ''",
                (user_id,),
            )
            .fetchone()
        )
        if not row or not row["pending_sealed"] or not row["pending_enrollment_id"]:
            return None
        secret, reseal = _open(row["pending_sealed"])
        if secret is None:
            return None
        if reseal or row["pending_version"] != MFA_SECRET_VERSION:
            self._migrate_secret_column(user_id, "pending", secret)
        return secret, str(row["pending_enrollment_id"])

    def pending_secret(self, user_id: str) -> str | None:
        """Return the unconfirmed TOTP secret, unsealed (resealed if stale); else ``None``."""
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
        secret, reseal = _open(row["pending_sealed"])
        if secret is not None and (reseal or row["pending_version"] != MFA_SECRET_VERSION):
            self._migrate_secret_column(user_id, "pending", secret)
        return secret

    def confirm_enrollment(
        self,
        user_id: str,
        recovery_codes: list[str],
        *,
        expected_enrollment_id: str,
        rotate_sessions: bool = False,
        handoff_ttl_seconds: int = 300,
        in_tx_hook: Callable[[sqlite3.Connection, int | None], None] | None = None,
    ) -> int | None:
        """Atomically promote the verified bound pending secret, rotate sessions, and commit hooks.

        Parameters
        ----------
        user_id : str
            Account identifier.
        recovery_codes : list[str]
            Freshly minted one-time recovery codes bound to this factor.
        expected_enrollment_id : str
            Mandatory server-issued enrollment identifier verified verbatim inside
            ``BEGIN IMMEDIATE``; unbound legacy rows cannot be promoted.
        rotate_sessions : bool
            When ``True``, advances ``users.security_epoch``, rotates passkey
            epochs, and revokes active ``refresh_tokens`` inside the same SQLite
            transaction.
        handoff_ttl_seconds : int
            Short sealed recovery window enabling safe idempotent recovery when a
            just-committed response is lost in transit.
        in_tx_hook : Callable[[sqlite3.Connection, int | None], None] | None
            Optional transactional hook (for example chained audit + outbox insert)
            executed inside the same ``BEGIN IMMEDIATE`` transaction before commit.

        Returns
        -------
        int | None
            New ``users.security_epoch`` when ``rotate_sessions`` is ``True`` and
            the ``users`` table lives on this connection, else ``None``.

        Raises
        ------
        Exception
            The confirmation transaction failed.
        ValueError
            The enrolment is missing or cannot be confirmed for this account.
        """
        if not expected_enrollment_id:
            raise ValueError("enrollment_id is required")
        conn = self._conn()
        hashes = json.dumps([_hash_code(c) for c in recovery_codes])
        handoff_sealed = _seal(json.dumps(recovery_codes))
        handoff_exp = int(time.time()) + max(1, handoff_ttl_seconds)
        new_epoch: int | None = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT pending_sealed, pending_enrollment_id, enabled FROM mfa WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if row and row["enabled"]:
                conn.rollback()
                raise ValueError("MFA is already enabled")
            if not row or not row["pending_sealed"]:
                conn.rollback()
                raise ValueError("no pending enrollment")
            if (
                not row["pending_enrollment_id"]
                or row["pending_enrollment_id"] != expected_enrollment_id
            ):
                conn.rollback()
                raise ValueError("MFA enrollment state changed")
            cur = conn.execute(
                "UPDATE mfa SET secret_sealed = pending_sealed, "
                "secret_version = pending_version, pending_sealed = NULL, "
                "pending_enrollment_id = NULL, pending_version = ?, "
                "last_enrollment_id = ?, recovery_handoff_sealed = ?, "
                "recovery_handoff_expires_at = ?, enabled = 1, recovery_json = ? "
                "WHERE user_id = ? AND enabled = 0 AND pending_sealed IS NOT NULL "
                "AND pending_enrollment_id = ?",
                (
                    MFA_SECRET_VERSION,
                    expected_enrollment_id,
                    handoff_sealed,
                    handoff_exp,
                    hashes,
                    user_id,
                    expected_enrollment_id,
                ),
            )
            if cur.rowcount != 1:
                conn.rollback()
                raise ValueError("MFA enrollment state changed")
            if rotate_sessions:
                new_epoch = rotate_security_epoch_and_revoke_in_tx(conn, user_id)
            if in_tx_hook is not None:
                in_tx_hook(conn, new_epoch)
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        return new_epoch

    def recover_confirmed_enrollment(
        self,
        user_id: str,
        enrollment_id: str,
    ) -> tuple[str, list[str], int] | None:
        """Return sealed handoff recovery codes for a just-committed enrollment retry.

        Purges expired handoff blobs automatically and returns ``None`` unless
        ``enrollment_id`` matches ``last_enrollment_id`` inside the TTL window.
        """
        if not enrollment_id:
            return None
        conn = self._conn()
        now = int(time.time())
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                "UPDATE mfa SET recovery_handoff_sealed = NULL, "
                "recovery_handoff_expires_at = NULL "
                "WHERE recovery_handoff_expires_at IS NOT NULL "
                "AND recovery_handoff_expires_at <= ?",
                (now,),
            )
            row = conn.execute(
                "SELECT secret_sealed, last_enrollment_id, recovery_handoff_sealed, "
                "recovery_handoff_expires_at FROM mfa WHERE user_id = ? AND enabled = 1",
                (user_id,),
            ).fetchone()
            if (
                not row
                or row["last_enrollment_id"] != enrollment_id
                or not row["recovery_handoff_sealed"]
                or row["recovery_handoff_expires_at"] is None
                or int(row["recovery_handoff_expires_at"]) <= now
            ):
                conn.commit()
                return None
            secret, _ = _open(row["secret_sealed"])
            codes_raw, _ = _open(row["recovery_handoff_sealed"])
            if secret is None or codes_raw is None:
                conn.commit()
                return None
            epoch = 0
            has_users = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'users'"
            ).fetchone()
            if has_users is not None:
                u_row = conn.execute(
                    "SELECT security_epoch FROM users WHERE id = ?",
                    (user_id,),
                ).fetchone()
                if u_row is not None:
                    epoch = int(u_row["security_epoch"])
            conn.commit()
            codes: list[str] = json.loads(codes_raw)
            return secret, codes, epoch
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise

    def regenerate_recovery_codes(
        self,
        user_id: str,
        recovery_codes: list[str],
        *,
        rotate_sessions: bool = False,
        in_tx_hook: Callable[[sqlite3.Connection, int | None], None] | None = None,
    ) -> int | None:
        """Atomically replace one-time recovery codes for an enabled MFA factor."""
        conn = self._conn()
        hashes = json.dumps([_hash_code(c) for c in recovery_codes])
        new_epoch: int | None = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            cur = conn.execute(
                "UPDATE mfa SET recovery_json = ?, recovery_handoff_sealed = NULL, "
                "recovery_handoff_expires_at = NULL WHERE user_id = ? AND enabled = 1",
                (hashes, user_id),
            )
            if cur.rowcount != 1:
                conn.rollback()
                raise ValueError("MFA is not enabled")
            if rotate_sessions:
                new_epoch = rotate_security_epoch_and_revoke_in_tx(conn, user_id)
            if in_tx_hook is not None:
                in_tx_hook(conn, new_epoch)
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        return new_epoch

    def active_secret(self, user_id: str) -> str | None:
        """Return the confirmed TOTP secret when MFA is enabled, unsealed (resealed if stale)."""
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
        secret, reseal = _open(row["secret_sealed"])
        if secret is not None and (reseal or row["secret_version"] != MFA_SECRET_VERSION):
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
        """Atomically spend a one-time recovery code across current and rotated auth secrets."""
        conn = self._conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT recovery_json FROM mfa WHERE user_id = ?", (user_id,)
            ).fetchone()
            if not row:
                conn.rollback()
                return False
            codes: list[str] = json.loads(row["recovery_json"])
            match_idx = _match_recovery_index(codes, code)
            if match_idx is None:
                conn.rollback()
                return False
            codes.pop(match_idx)
            conn.execute(
                "UPDATE mfa SET recovery_json = ? WHERE user_id = ?",
                (json.dumps(codes), user_id),
            )
            conn.commit()
            return True
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise

    def consume_mfa_challenge(self, jti: str, user_id: str, expires_at: int) -> bool:
        """Atomically mark an ``fl_mfa`` challenge ``jti`` spent so it cannot be replayed."""
        conn = self._conn()
        now = int(time.time())
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("DELETE FROM mfa_used_challenges WHERE expires_at < ?", (now,))
            cur = conn.execute(
                "INSERT OR IGNORE INTO mfa_used_challenges (jti, user_id, expires_at) "
                "VALUES (?, ?, ?)",
                (jti, user_id, expires_at),
            )
            conn.commit()
            return cur.rowcount == 1
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise

    def complete_mfa_challenge(
        self,
        user_id: str,
        *,
        expected_security_epoch: int,
        challenge_jti: str | None,
        challenge_exp: int,
        totp_step: int | None = None,
        recovery_code: str | None = None,
    ) -> tuple[bool, str]:
        """Atomically verify epoch + unspent challenge and spend TOTP step or recovery code.

        Guarantees that a replayed, expired, or epoch-stale challenge can never
        consume a one-time recovery code or advance ``last_totp_step``, and that
        an invalid proof rolls back without burning the challenge ``jti``.
        """
        conn = self._conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            now = int(time.time())
            if now >= challenge_exp:
                conn.rollback()
                return False, "challenge_expired"
            has_users = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'users'"
            ).fetchone()
            if has_users is not None:
                u_row = conn.execute(
                    "SELECT security_epoch FROM users WHERE id = ?",
                    (user_id,),
                ).fetchone()
                if u_row is None or int(u_row["security_epoch"]) != expected_security_epoch:
                    conn.rollback()
                    return False, "epoch_mismatch"
            if challenge_jti is not None:
                conn.execute("DELETE FROM mfa_used_challenges WHERE expires_at < ?", (now,))
                cur_jti = conn.execute(
                    "INSERT OR IGNORE INTO mfa_used_challenges (jti, user_id, expires_at) "
                    "VALUES (?, ?, ?)",
                    (challenge_jti, user_id, challenge_exp),
                )
                if cur_jti.rowcount != 1:
                    conn.rollback()
                    return False, "challenge_already_used"
            if totp_step is not None:
                cur_step = conn.execute(
                    "UPDATE mfa SET last_totp_step = ? WHERE user_id = ? AND enabled = 1 "
                    "AND (last_totp_step IS NULL OR last_totp_step < ?)",
                    (totp_step, user_id, totp_step),
                )
                if cur_step.rowcount != 1:
                    conn.rollback()
                    return False, "invalid_code"
            elif recovery_code is not None:
                m_row = conn.execute(
                    "SELECT recovery_json FROM mfa WHERE user_id = ? AND enabled = 1",
                    (user_id,),
                ).fetchone()
                if m_row is None:
                    conn.rollback()
                    return False, "invalid_code"
                codes: list[str] = json.loads(m_row["recovery_json"])
                match_idx = _match_recovery_index(codes, recovery_code)
                if match_idx is None:
                    conn.rollback()
                    return False, "invalid_code"
                codes.pop(match_idx)
                conn.execute(
                    "UPDATE mfa SET recovery_json = ? WHERE user_id = ?",
                    (json.dumps(codes), user_id),
                )
            else:
                conn.rollback()
                return False, "invalid_code"
            conn.commit()
            return True, "ok"
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise

    def disable(
        self,
        user_id: str,
        *,
        rotate_sessions: bool = False,
        in_tx_hook: Callable[[sqlite3.Connection, int | None], None] | None = None,
    ) -> int | None:
        """Turn MFA off, wipe secret + recovery codes, rotate sessions, and run tx hooks."""
        conn = self._conn()
        new_epoch: int | None = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("DELETE FROM mfa WHERE user_id = ?", (user_id,))
            if rotate_sessions:
                new_epoch = rotate_security_epoch_and_revoke_in_tx(conn, user_id)
            if in_tx_hook is not None:
                in_tx_hook(conn, new_epoch)
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        return new_epoch

    def reseal_all(self) -> tuple[int, int]:
        """Re-seal every stored TOTP secret under the current auth secret.

        Returns
        -------
        int
            Number of TOTP secrets resealed.
        int
            Unreadable sealed values. Affected accounts can still use a recovery code.
        """
        resealed = unreadable = 0
        rows = (
            self._conn()
            .execute(
                "SELECT user_id, secret_sealed, secret_version, pending_sealed, pending_version "
                "FROM mfa"
            )
            .fetchall()
        )
        for row in rows:
            for column in ("secret", "pending"):
                sealed = row[f"{column}_sealed"]
                if not sealed:
                    continue
                plaintext, reseal = _open(sealed)
                if plaintext is None:
                    unreadable += 1
                elif reseal or row[f"{column}_version"] != MFA_SECRET_VERSION:
                    self._migrate_secret_column(row["user_id"], column, plaintext)
                    resealed += 1
        if unreadable:
            logger.warning("%d stored MFA secrets open under no configured auth secret", unreadable)
        return resealed, unreadable

    def _migrate_secret_column(self, user_id: str, column: str, raw_secret: str) -> None:
        if column not in _RESEAL_STATEMENTS:
            raise ValueError("unknown MFA secret column")
        conn = self._conn()
        conn.execute(_RESEAL_STATEMENTS[column], (_seal(raw_secret), MFA_SECRET_VERSION, user_id))
        conn.commit()
