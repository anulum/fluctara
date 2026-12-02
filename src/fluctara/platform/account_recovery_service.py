# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account recovery service
"""Password reset orchestration across auth tokens and durable mail outbox."""

from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from fluctara.mail.bootstrap import (
    ensure_account_recovery_mail_contract,
    ensure_passkey_recovery_mail_contract,
)
from fluctara.mail.models import MailQueueRequest
from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.platform.email_identity import normalise_email
from fluctara.platform.email_verification_store import (
    EmailVerificationStore,
    _hash_context_token,
    _hash_raw_token,
)
from fluctara.platform.models import User
from fluctara.platform.passkey_aaguid import ZERO_AAGUID, normalise_aaguid
from fluctara.platform.passkey_records import (
    ensure_passkey_schema,
    rotate_passkey_security_epoch,
)
from fluctara.platform.store import UserStore

PASSWORD_RESET_TTL_SECONDS = 60 * 60
# Token purpose label used in stored audit rows and API policy, not a secret.
PASSWORD_RESET_PURPOSE = "password_reset"
PASSKEY_RECOVERY_PURPOSE = "passkey_recovery"

_CREATE_RECOVERY_HANDOFFS = """
CREATE TABLE IF NOT EXISTS passkey_recovery_handoffs (
    token_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    email TEXT NOT NULL,
    created_at TEXT NOT NULL,
    refresh_revoked_at TEXT,
    alert_queued_at TEXT
)
"""
_RECENT_RESET_WINDOW_SECONDS = 15 * 60
_MAX_RESETS_PER_HOUR = 3


@dataclass(frozen=True)
class PasswordResetConfirmation:
    """Result of a successful password reset confirmation."""

    user: User
    token_id: str


class AccountRecoveryFlow:
    """Coordinate non-enumerating password reset requests and confirmations."""

    def __init__(
        self,
        *,
        user_store: UserStore,
        token_store: EmailVerificationStore,
        mail_store: SQLiteMailStore,
        mail_service: MailService,
    ) -> None:
        """Wire the flow to the user, token and mail stores and the mail service."""
        self._user_store = user_store
        self._token_store = token_store
        self._mail_store = mail_store
        self._mail_service = mail_service

    def request_password_reset(self, *, email: str) -> None:
        """Queue password reset mail when safe without revealing accounts."""
        user = self._user_store.get_by_email(email)
        if user is None or user.email_verified_at is None:
            return
        now = datetime.now(UTC)
        if self._token_store.has_recent_issue(
            user_id=user.id,
            email=user.email,
            purpose=PASSWORD_RESET_PURPOSE,
            since=now - timedelta(seconds=_RECENT_RESET_WINDOW_SECONDS),
        ):
            return
        if (
            self._token_store.issue_count_since(
                user_id=user.id,
                email=user.email,
                purpose=PASSWORD_RESET_PURPOSE,
                since=now - timedelta(hours=1),
            )
            >= _MAX_RESETS_PER_HOUR
        ):
            return
        self._issue_and_queue(user)

    def confirm_password_reset(
        self,
        *,
        email: str,
        raw_token: str,
        new_password: str,
    ) -> PasswordResetConfirmation | None:
        """Consume a reset token once and replace the account password."""
        user = self._user_store.get_by_email(email)
        if user is None or user.email_verified_at is None:
            return None
        consumed = self._token_store.consume(
            raw_token=raw_token,
            user_id=user.id,
            email=user.email,
            purpose=PASSWORD_RESET_PURPOSE,
        )
        if consumed is None:
            return None
        updated = self._user_store.update_password(user.id, new_password)
        if updated is None:
            return None
        return PasswordResetConfirmation(user=updated, token_id=consumed.id)

    def _issue_and_queue(self, user: User) -> dict[str, Any]:
        ensure_account_recovery_mail_contract(self._mail_store)
        issued = self._token_store.issue(
            user_id=user.id,
            email=user.email,
            purpose=PASSWORD_RESET_PURPOSE,
            ttl_seconds=PASSWORD_RESET_TTL_SECONDS,
        )
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key="account.password_reset",
                message_class="account",
                sender_role="no-reply",
                to_email=user.email,
                user_id=user.id,
                locale="en",
                variables={"reset_url": _reset_url(user.email, issued.raw_token)},
                idempotency_key=f"account.password_reset:{issued.id}",
                metadata={
                    "flow": "password_reset",
                    "token_id": issued.id,
                    "expires_at": issued.expires_at,
                    "contains_marketing": False,
                },
            )
        )

    def request_passkey_recovery(self, *, email: str) -> None:
        """Queue verified-email passkey recovery mail without revealing accounts.

        Parameters
        ----------
        email : str
            Account email address requesting passkey recovery.
        """
        user = self._user_store.get_by_email(email)
        if user is None or user.email_verified_at is None:
            return
        now = datetime.now(UTC)
        if self._token_store.has_recent_issue(
            user_id=user.id,
            email=user.email,
            purpose=PASSKEY_RECOVERY_PURPOSE,
            since=now - timedelta(seconds=_RECENT_RESET_WINDOW_SECONDS),
        ):
            return
        if (
            self._token_store.issue_count_since(
                user_id=user.id,
                email=user.email,
                purpose=PASSKEY_RECOVERY_PURPOSE,
                since=now - timedelta(hours=1),
            )
            >= _MAX_RESETS_PER_HOUR
        ):
            return
        self._issue_and_queue_passkey_recovery(user)

    def verify_passkey_recovery_token(self, *, email: str, raw_token: str) -> User | None:
        """Return the verified user if a passkey recovery token is currently valid.

        Parameters
        ----------
        email : str
            Account email address.
        raw_token : str
            Single-use recovery token presented by the caller.

        Returns
        -------
        User | None
            Verified account eligible for passkey recovery, or ``None``.
        """
        user = self._user_store.get_by_email(email)
        if user is None or user.email_verified_at is None:
            return None
        if not self._token_store.is_valid(
            raw_token=raw_token,
            user_id=user.id,
            email=user.email,
            purpose=PASSKEY_RECOVERY_PURPOSE,
        ):
            return None
        return user

    def consume_passkey_recovery(
        self,
        *,
        email: str,
        raw_token: str,
    ) -> PasswordResetConfirmation | None:
        """Consume a passkey recovery token once and rotate account security epochs.

        Parameters
        ----------
        email : str
            Account email address.
        raw_token : str
            Single-use recovery token presented by the caller.

        Returns
        -------
        PasswordResetConfirmation | None
            Updated user and consumed token identifier, or ``None``.
        """
        user = self._user_store.get_by_email(email)
        if user is None or user.email_verified_at is None:
            return None
        consumed = self._token_store.consume(
            raw_token=raw_token,
            user_id=user.id,
            email=user.email,
            purpose=PASSKEY_RECOVERY_PURPOSE,
        )
        if consumed is None:
            return None
        updated = self._user_store.rotate_security_epoch(user.id)
        if updated is None:
            return None
        return PasswordResetConfirmation(user=updated, token_id=consumed.id)

    def complete_passkey_recovery_atomically(
        self,
        *,
        email: str,
        raw_token: str,
        credential_id: bytes,
        public_key: bytes,
        sign_count: int,
        device_type: str,
        backed_up: bool,
        transports: list[str],
        label: str,
        aaguid: str = ZERO_AAGUID,
        attestation_fmt: str = "none",
        attestation_verified: bool = False,
    ) -> PasswordResetConfirmation | None:
        """Atomically consume token, store credential, rotate epochs, and persist handoff.

        Runs inside one ``BEGIN IMMEDIATE`` transaction on the shared auth SQLite
        database so any credential insertion failure rolls back token consumption
        and security-epoch rotation cleanly.
        """
        if not credential_id or len(credential_id) > 1024:
            raise ValueError("invalid credential ID")
        if not public_key or len(public_key) > 4096:
            raise ValueError("invalid credential public key")
        if sign_count < 0 or not device_type or len(device_type) > 64:
            raise ValueError("invalid passkey credential")
        clean_label = label.strip()
        if not clean_label or len(clean_label) > 64:
            raise ValueError("passkey label must contain 1 to 64 characters")
        clean_fmt = attestation_fmt.strip().lower()
        if not clean_fmt or len(clean_fmt) > 64:
            raise ValueError("invalid passkey attestation format")
        norm_aaguid = normalise_aaguid(aaguid)
        allowed_transports = {"ble", "cable", "hybrid", "internal", "nfc", "smart-card", "usb"}
        clean_transports = sorted(set(transports))
        if any(item not in allowed_transports for item in clean_transports):
            raise ValueError("invalid credential transports")
        canonical_email = normalise_email(email)
        user = self._user_store.get_by_email(canonical_email)
        if user is None or user.email_verified_at is None:
            return None
        # Ensure schema tables exist before opening the atomic transaction.
        conn = self._user_store._get_conn()
        ensure_passkey_schema(conn)
        conn.execute(_CREATE_RECOVERY_HANDOFFS)
        # Ensure token store schema exists on the same database.
        self._token_store.is_valid(
            raw_token=raw_token,
            user_id=user.id,
            email=user.email,
            purpose=PASSKEY_RECOVERY_PURPOSE,
        )
        now_iso = datetime.now(UTC).isoformat()
        now_unix = int(time.time())
        lookup = _hash_raw_token(raw_token)
        context_hash = _hash_context_token(
            raw_token,
            user_id=user.id,
            email=user.email,
            purpose=PASSKEY_RECOVERY_PURPOSE,
        )
        conn.execute("BEGIN IMMEDIATE")
        try:
            user_row = conn.execute(
                "SELECT id, email, email_verified_at FROM users WHERE id = ?",
                (user.id,),
            ).fetchone()
            if (
                user_row is None
                or user_row["email_verified_at"] is None
                or str(user_row["email"]) != user.email
            ):
                conn.rollback()
                return None
            tok_row = conn.execute(
                "SELECT id, expires_at, consumed_at FROM email_verification_tokens "
                "WHERE lookup_hash = ? AND token_hash = ? AND user_id = ? "
                "AND email = ? AND purpose = ?",
                (lookup, context_hash, user.id, user.email, PASSKEY_RECOVERY_PURPOSE),
            ).fetchone()
            if tok_row is None or tok_row["consumed_at"] is not None:
                conn.rollback()
                return None
            expires_dt = datetime.fromisoformat(str(tok_row["expires_at"]))
            if expires_dt.tzinfo is None:
                expires_dt = expires_dt.replace(tzinfo=UTC)
            if expires_dt <= datetime.now(UTC):
                conn.rollback()
                return None
            token_id = str(tok_row["id"])
            upd_tok = conn.execute(
                "UPDATE email_verification_tokens SET consumed_at = ? "
                "WHERE id = ? AND consumed_at IS NULL",
                (now_iso, token_id),
            )
            if upd_tok.rowcount != 1:
                conn.rollback()
                return None
            conn.execute(
                "UPDATE email_verification_tokens SET consumed_at = ? "
                "WHERE user_id = ? AND email = ? AND purpose = ? "
                "AND consumed_at IS NULL AND id != ?",
                (now_iso, user.id, user.email, PASSKEY_RECOVERY_PURPOSE, token_id),
            )
            conn.execute(
                "INSERT INTO email_verification_events "
                "(id, token_id, user_id, email, purpose, event_type, created_at, metadata_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    uuid.uuid4().hex,
                    token_id,
                    user.id,
                    user.email,
                    PASSKEY_RECOVERY_PURPOSE,
                    "consumed",
                    now_iso,
                    "{}",
                ),
            )
            conn.execute(
                "INSERT INTO passkey_credentials "
                "(credential_id, user_id, public_key, sign_count, device_type, backed_up, "
                "transports_json, label, created_at, last_used_at, aaguid, attestation_fmt, "
                "attestation_verified) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)",
                (
                    sqlite3.Binary(credential_id),
                    user.id,
                    sqlite3.Binary(public_key),
                    sign_count,
                    device_type,
                    int(backed_up),
                    json.dumps(clean_transports),
                    clean_label,
                    now_unix,
                    norm_aaguid,
                    clean_fmt,
                    int(attestation_verified),
                ),
            )
            upd_user = conn.execute(
                "UPDATE users SET security_epoch = security_epoch + 1 WHERE id = ?",
                (user.id,),
            )
            if upd_user.rowcount != 1:
                conn.rollback()
                return None
            rotate_passkey_security_epoch(conn, user.id)
            conn.execute(
                "INSERT INTO passkey_recovery_handoffs "
                "(token_id, user_id, email, created_at, refresh_revoked_at, alert_queued_at) "
                "VALUES (?, ?, ?, ?, NULL, NULL)",
                (token_id, user.id, user.email, now_iso),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        updated = self._user_store.get_user(user.id)
        if updated is None:
            return None
        return PasswordResetConfirmation(user=updated, token_id=token_id)

    def drain_passkey_recovery_handoffs(
        self,
        *,
        refresh_store: Any,
        security_notifications: Any,
        user_id: str | None = None,
        raise_on_error: bool = True,
    ) -> int:
        """Complete pending durable recovery handoffs (refresh revocation + idempotent alert)."""
        conn = self._user_store._get_conn()
        conn.execute(_CREATE_RECOVERY_HANDOFFS)
        if user_id is not None:
            rows = conn.execute(
                "SELECT token_id, user_id, email, refresh_revoked_at, alert_queued_at "
                "FROM passkey_recovery_handoffs "
                "WHERE user_id = ? AND (refresh_revoked_at IS NULL OR alert_queued_at IS NULL)",
                (user_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT token_id, user_id, email, refresh_revoked_at, alert_queued_at "
                "FROM passkey_recovery_handoffs "
                "WHERE refresh_revoked_at IS NULL OR alert_queued_at IS NULL"
            ).fetchall()
        completed = 0
        for row in rows:
            token_id = str(row["token_id"])
            uid = str(row["user_id"])
            try:
                if row["refresh_revoked_at"] is None:
                    refresh_store.revoke_user(uid)
                    conn.execute(
                        "UPDATE passkey_recovery_handoffs "
                        "SET refresh_revoked_at = ? WHERE token_id = ?",
                        (datetime.now(UTC).isoformat(), token_id),
                    )
                    conn.commit()
                if row["alert_queued_at"] is None:
                    target_user = self._user_store.get_user(uid)
                    if target_user is not None:
                        security_notifications.queue_passkey_recovered(
                            user=target_user,
                            event_id=token_id,
                        )
                    conn.execute(
                        "UPDATE passkey_recovery_handoffs "
                        "SET alert_queued_at = ? WHERE token_id = ?",
                        (datetime.now(UTC).isoformat(), token_id),
                    )
                    conn.commit()
                completed += 1
            except Exception:
                if raise_on_error:
                    raise
        return completed

    def _issue_and_queue_passkey_recovery(self, user: User) -> dict[str, Any]:
        ensure_passkey_recovery_mail_contract(self._mail_store)
        issued = self._token_store.issue(
            user_id=user.id,
            email=user.email,
            purpose=PASSKEY_RECOVERY_PURPOSE,
            ttl_seconds=PASSWORD_RESET_TTL_SECONDS,
        )
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key="account.passkey_recovery",
                message_class="account",
                sender_role="no-reply",
                to_email=user.email,
                user_id=user.id,
                locale="en",
                variables={"recovery_url": _passkey_recovery_url(user.email, issued.raw_token)},
                idempotency_key=f"account.passkey_recovery:{issued.id}",
                metadata={
                    "flow": "passkey_recovery",
                    "token_id": issued.id,
                    "expires_at": issued.expires_at,
                    "contains_marketing": False,
                },
            )
        )


def _reset_url(email: str, raw_token: str) -> str:
    base_url = os.environ.get("FLUCTARA_APP_BASE_URL", "https://app.fluctara.com").rstrip("/")
    return f"{base_url}/reset-password?{urlencode({'email': email, 'token': raw_token})}"


def _passkey_recovery_url(email: str, raw_token: str) -> str:
    base_url = os.environ.get("FLUCTARA_APP_BASE_URL", "https://app.fluctara.com").rstrip("/")
    params = urlencode({"mode": "passkey", "email": email, "token": raw_token})
    return f"{base_url}/reset-password?{params}"
