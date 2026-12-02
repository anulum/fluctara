# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account recovery service tests
"""Focused tests for account recovery service edge cases."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.platform.account_recovery_service import (
    PASSKEY_RECOVERY_PURPOSE,
    PASSWORD_RESET_PURPOSE,
    AccountRecoveryFlow,
)
from fluctara.platform.email_verification_store import EmailVerificationStore
from fluctara.platform.models import User
from fluctara.platform.refresh_store import RefreshTokenStore
from fluctara.platform.security_notification_service import SecurityNotificationFlow
from fluctara.platform.store import UserStore

_CREDENTIAL: dict[str, Any] = {
    "credential_id": b"recovered-credential",
    "public_key": b"cose-public-key",
    "sign_count": 0,
    "device_type": "single_device",
    "backed_up": False,
    "transports": ["internal"],
    "label": "Recovered laptop",
}


class VanishingUserStore(UserStore):
    """User store that simulates account deletion during password replacement."""

    def update_password(self, user_id: str, password: str) -> User | None:
        """Delete the account before delegating to the production update path."""
        self.delete_user(user_id)
        return super().update_password(user_id, password)


def test_confirm_password_reset_handles_user_deletion_race(tmp_path: Path) -> None:
    """A consumed token must not crash if the user disappears before update."""
    auth_db = tmp_path / "auth.db"
    mail_db = tmp_path / "mail.db"
    user_store = VanishingUserStore(auth_db)
    token_store = EmailVerificationStore(auth_db)
    mail_store = SQLiteMailStore(str(mail_db))
    flow = AccountRecoveryFlow(
        user_store=user_store,
        token_store=token_store,
        mail_store=mail_store,
        mail_service=MailService(mail_store),
    )
    user = user_store.create_user(
        "race@example.test",
        "Race User",
        "oldsecret1",
        email_verified=True,
    )
    issued = token_store.issue(
        user_id=user.id,
        email=user.email,
        purpose=PASSWORD_RESET_PURPOSE,
    )

    result = flow.confirm_password_reset(
        email=user.email,
        raw_token=issued.raw_token,
        new_password="newsecret1",
    )

    assert result is None
    assert user_store.get_by_email(user.email) is None


class ConcurrentWriterTokenStore(EmailVerificationStore):
    """Token store whose pre-check is followed by another writer's committed statement."""

    concurrent_db: Path | None = None
    concurrent_sql: tuple[str, tuple[object, ...]] | None = None

    def is_valid(
        self,
        *,
        raw_token: str,
        user_id: str,
        email: str,
        purpose: str,
        now: datetime | None = None,
    ) -> bool:
        """Run the production validity check, then commit the armed concurrent statement."""
        valid = super().is_valid(
            raw_token=raw_token, user_id=user_id, email=email, purpose=purpose, now=now
        )
        if self.concurrent_db is not None and self.concurrent_sql is not None:
            _auth_exec(self.concurrent_db.parent, *self.concurrent_sql)
        return valid


class VanishingAfterCommitUserStore(UserStore):
    """User store whose account disappears right after the recovery transaction commits."""

    vanish = False

    def get_user(self, user_id: str) -> User | None:
        """Delete the account first when armed, then read it through the production path."""
        if self.vanish:
            self.delete_user(user_id)
        return super().get_user(user_id)


def _recovery_flow(
    tmp_path: Path,
    *,
    user_store: UserStore | None = None,
    token_store: EmailVerificationStore | None = None,
) -> tuple[AccountRecoveryFlow, UserStore, EmailVerificationStore, SQLiteMailStore]:
    """Return a recovery flow over real SQLite auth and mail databases in ``tmp_path``."""
    users = user_store if user_store is not None else UserStore(tmp_path / "auth.db")
    tokens = (
        token_store if token_store is not None else EmailVerificationStore(tmp_path / "auth.db")
    )
    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    flow = AccountRecoveryFlow(
        user_store=users,
        token_store=tokens,
        mail_store=mail_store,
        mail_service=MailService(mail_store),
    )
    return flow, users, tokens, mail_store


def _verified_user(users: UserStore, email: str = "recover@example.test") -> User:
    """Create a verified passkey-recovery candidate account."""
    return users.create_user(email, "Recover User", "oldsecret1", email_verified=True)


def _recovery_token(tokens: EmailVerificationStore, user: User) -> str:
    """Issue one passkey recovery token for ``user`` and return its raw value."""
    return tokens.issue(
        user_id=user.id, email=user.email, purpose=PASSKEY_RECOVERY_PURPOSE
    ).raw_token


def _auth_row(tmp_path: Path, sql: str, params: tuple[object, ...] = ()) -> tuple[Any, ...]:
    """Return one row from the auth database, read through a separate connection."""
    with closing(sqlite3.connect(tmp_path / "auth.db")) as conn:
        row = conn.execute(sql, params).fetchone()
    assert row is not None
    return tuple(row)


def _auth_exec(tmp_path: Path, sql: str, params: tuple[object, ...] = ()) -> None:
    """Run and commit one statement on the auth database through a separate connection."""
    with closing(sqlite3.connect(tmp_path / "auth.db")) as conn, conn:
        conn.execute(sql, params)


def test_consume_passkey_recovery_rotates_the_epoch_once(tmp_path: Path) -> None:
    """A valid token is consumed once, rotates the security epoch, and cannot be reused."""
    flow, users, tokens, _ = _recovery_flow(tmp_path)
    user = _verified_user(users)
    raw_token = _recovery_token(tokens, user)
    (epoch_before,) = _auth_row(
        tmp_path, "SELECT security_epoch FROM users WHERE id = ?", (user.id,)
    )

    confirmation = flow.consume_passkey_recovery(email=user.email, raw_token=raw_token)

    assert confirmation is not None
    assert confirmation.user.id == user.id
    assert _auth_row(tmp_path, "SELECT security_epoch FROM users WHERE id = ?", (user.id,)) == (
        epoch_before + 1,
    )
    assert flow.consume_passkey_recovery(email=user.email, raw_token=raw_token) is None


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"credential_id": b""}, "invalid credential ID"),
        ({"credential_id": b"x" * 1025}, "invalid credential ID"),
        ({"public_key": b""}, "invalid credential public key"),
        ({"public_key": b"k" * 4097}, "invalid credential public key"),
        ({"sign_count": -1}, "invalid passkey credential"),
        ({"device_type": ""}, "invalid passkey credential"),
        ({"device_type": "d" * 65}, "invalid passkey credential"),
        ({"label": "   "}, "1 to 64 characters"),
        ({"attestation_fmt": "  "}, "invalid passkey attestation format"),
        ({"attestation_fmt": "f" * 65}, "invalid passkey attestation format"),
        ({"transports": ["internal", "bluetooth"]}, "invalid credential transports"),
    ],
)
def test_atomic_recovery_validates_the_credential_before_any_write(
    tmp_path: Path, overrides: dict[str, object], match: str
) -> None:
    """Malformed credential input is refused before the token is touched."""
    flow, users, tokens, _ = _recovery_flow(tmp_path)
    user = _verified_user(users)
    raw_token = _recovery_token(tokens, user)
    with pytest.raises(ValueError, match=match):
        flow.complete_passkey_recovery_atomically(
            email=user.email, raw_token=raw_token, **{**_CREDENTIAL, **overrides}
        )
    assert tokens.is_valid(
        raw_token=raw_token, user_id=user.id, email=user.email, purpose=PASSKEY_RECOVERY_PURPOSE
    )


def test_atomic_recovery_ignores_unknown_and_unverified_accounts(tmp_path: Path) -> None:
    """No account or an unverified account is refused before any recovery table is written."""
    flow, users, tokens, _ = _recovery_flow(tmp_path)
    unverified = users.create_user(
        "unverified@example.test", "Unverified", "oldsecret1", email_verified=False
    )
    raw_token = _recovery_token(tokens, unverified)
    for email in ("absent@example.test", unverified.email):
        assert (
            flow.complete_passkey_recovery_atomically(
                email=email, raw_token=raw_token, **_CREDENTIAL
            )
            is None
        )
    tables = _auth_row(
        tmp_path, "SELECT COUNT(*) FROM sqlite_master WHERE name = 'passkey_recovery_handoffs'"
    )
    assert tables == (0,)
    assert _auth_row(
        tmp_path,
        "SELECT consumed_at FROM email_verification_tokens WHERE user_id = ?",
        (unverified.id,),
    ) == (None,)


def test_atomic_recovery_refuses_an_expired_token(tmp_path: Path) -> None:
    """A token whose stored expiry has passed is refused and nothing is written."""
    flow, users, tokens, _ = _recovery_flow(tmp_path)
    user = _verified_user(users)
    raw_token = _recovery_token(tokens, user)
    _auth_exec(
        tmp_path,
        "UPDATE email_verification_tokens SET expires_at = ? WHERE user_id = ?",
        ("2000-01-01T00:00:00+00:00", user.id),
    )

    assert (
        flow.complete_passkey_recovery_atomically(
            email=user.email, raw_token=raw_token, **_CREDENTIAL
        )
        is None
    )
    assert _auth_row(tmp_path, "SELECT COUNT(*) FROM passkey_credentials") == (0,)
    assert _auth_row(
        tmp_path, "SELECT consumed_at FROM email_verification_tokens WHERE user_id = ?", (user.id,)
    ) == (None,)


def test_atomic_recovery_reads_a_naive_expiry_written_after_its_pre_check_as_utc(
    tmp_path: Path,
) -> None:
    """A legacy writer's naive future expiry, landing after the pre-check, is honoured as UTC."""
    token_store = ConcurrentWriterTokenStore(tmp_path / "auth.db")
    flow, users, tokens, _ = _recovery_flow(tmp_path, token_store=token_store)
    user = _verified_user(users)
    raw_token = _recovery_token(tokens, user)
    token_store.concurrent_db = tmp_path / "auth.db"
    token_store.concurrent_sql = (
        "UPDATE email_verification_tokens SET expires_at = ? WHERE user_id = ?",
        ("2999-01-01T00:00:00", user.id),
    )

    confirmation = flow.complete_passkey_recovery_atomically(
        email=user.email, raw_token=raw_token, **_CREDENTIAL
    )

    assert confirmation is not None
    assert _auth_row(tmp_path, "SELECT user_id, label FROM passkey_credentials") == (
        user.id,
        "Recovered laptop",
    )


@pytest.mark.parametrize(
    "trigger",
    [
        "CREATE TRIGGER skip_consume BEFORE UPDATE OF consumed_at ON email_verification_tokens "
        "BEGIN SELECT RAISE(IGNORE); END",
        "CREATE TRIGGER skip_epoch BEFORE UPDATE OF security_epoch ON users "
        "BEGIN SELECT RAISE(IGNORE); END",
    ],
    ids=["token-update-skipped", "epoch-update-skipped"],
)
def test_atomic_recovery_rolls_back_when_a_guarded_update_changes_no_row(
    tmp_path: Path, trigger: str
) -> None:
    """A token or epoch update that touches no row rolls the whole recovery back."""
    flow, users, tokens, _ = _recovery_flow(tmp_path)
    user = _verified_user(users)
    raw_token = _recovery_token(tokens, user)
    _auth_exec(tmp_path, trigger)

    assert (
        flow.complete_passkey_recovery_atomically(
            email=user.email, raw_token=raw_token, **_CREDENTIAL
        )
        is None
    )
    assert _auth_row(tmp_path, "SELECT COUNT(*) FROM passkey_credentials") == (0,)
    assert _auth_row(
        tmp_path, "SELECT consumed_at FROM email_verification_tokens WHERE user_id = ?", (user.id,)
    ) == (None,)


def test_atomic_recovery_refuses_an_email_changed_before_its_transaction(tmp_path: Path) -> None:
    """An account whose email changes after lookup is not recovered under the old address."""
    token_store = ConcurrentWriterTokenStore(tmp_path / "auth.db")
    flow, users, tokens, _ = _recovery_flow(tmp_path, token_store=token_store)
    user = _verified_user(users)
    raw_token = _recovery_token(tokens, user)
    token_store.concurrent_db = tmp_path / "auth.db"
    token_store.concurrent_sql = (
        "UPDATE users SET email = ? WHERE id = ?",
        ("moved@example.test", user.id),
    )

    assert (
        flow.complete_passkey_recovery_atomically(
            email=user.email, raw_token=raw_token, **_CREDENTIAL
        )
        is None
    )
    assert _auth_row(tmp_path, "SELECT COUNT(*) FROM passkey_credentials") == (0,)
    assert _auth_row(tmp_path, "SELECT email FROM users WHERE id = ?", (user.id,)) == (
        "moved@example.test",
    )


def test_atomic_recovery_returns_none_when_the_account_vanishes_after_commit(
    tmp_path: Path,
) -> None:
    """A recovery that commits but whose account is then deleted reports no confirmation."""
    user_store = VanishingAfterCommitUserStore(tmp_path / "auth.db")
    flow, users, tokens, _ = _recovery_flow(tmp_path, user_store=user_store)
    user = _verified_user(users)
    raw_token = _recovery_token(tokens, user)
    user_store.vanish = True

    assert (
        flow.complete_passkey_recovery_atomically(
            email=user.email, raw_token=raw_token, **_CREDENTIAL
        )
        is None
    )
    user_store.vanish = False
    assert user_store.get_user(user.id) is None


def test_drain_completes_partial_handoffs_and_tolerates_failures_when_asked(
    tmp_path: Path,
) -> None:
    """Drain resumes whichever half is pending, skips deleted accounts and can absorb errors.

    The failure is the real refresh store meeting a missing ``refresh_tokens`` table:
    its own revocation SQL raises, nothing is marked done, and the same handoff
    completes once the table is back.
    """
    flow, users, tokens, mail_store = _recovery_flow(tmp_path)
    notices = SecurityNotificationFlow(mail_store=mail_store, mail_service=MailService(mail_store))
    refresh = RefreshTokenStore(tmp_path / "auth.db")
    user = _verified_user(users)
    raw_token = _recovery_token(tokens, user)
    confirmation = flow.complete_passkey_recovery_atomically(
        email=user.email, raw_token=raw_token, **_CREDENTIAL
    )
    assert confirmation is not None

    _auth_exec(tmp_path, "ALTER TABLE refresh_tokens RENAME TO refresh_tokens_parked")
    assert (
        flow.drain_passkey_recovery_handoffs(
            refresh_store=refresh, security_notifications=notices, raise_on_error=False
        )
        == 0
    )
    assert _auth_row(
        tmp_path,
        "SELECT refresh_revoked_at, alert_queued_at FROM passkey_recovery_handoffs "
        "WHERE token_id = ?",
        (confirmation.token_id,),
    ) == (None, None)
    with pytest.raises(sqlite3.OperationalError, match="no such table: refresh_tokens"):
        flow.drain_passkey_recovery_handoffs(refresh_store=refresh, security_notifications=notices)
    _auth_exec(tmp_path, "ALTER TABLE refresh_tokens_parked RENAME TO refresh_tokens")

    # Alert already queued, refresh revocation pending: only the revocation runs.
    _auth_exec(
        tmp_path,
        "UPDATE passkey_recovery_handoffs SET alert_queued_at = ? WHERE token_id = ?",
        ("2026-12-02T00:00:00+00:00", confirmation.token_id),
    )
    assert (
        flow.drain_passkey_recovery_handoffs(refresh_store=refresh, security_notifications=notices)
        == 1
    )
    revoked_at, alert_at = _auth_row(
        tmp_path,
        "SELECT refresh_revoked_at, alert_queued_at FROM passkey_recovery_handoffs "
        "WHERE token_id = ?",
        (confirmation.token_id,),
    )
    assert revoked_at is not None
    assert alert_at == "2026-12-02T00:00:00+00:00"

    # Alert pending for a deleted account: the handoff completes without a notice.
    _auth_exec(
        tmp_path,
        "UPDATE passkey_recovery_handoffs SET alert_queued_at = NULL WHERE token_id = ?",
        (confirmation.token_id,),
    )
    assert users.delete_user(user.id) is True
    assert (
        flow.drain_passkey_recovery_handoffs(refresh_store=refresh, security_notifications=notices)
        == 1
    )
    assert _auth_row(
        tmp_path,
        "SELECT alert_queued_at IS NOT NULL FROM passkey_recovery_handoffs WHERE token_id = ?",
        (confirmation.token_id,),
    ) == (1,)
    with closing(sqlite3.connect(tmp_path / "mail.db")) as mail_conn:
        tables = {row[0] for row in mail_conn.execute("SELECT name FROM sqlite_master")}
        if "mail_outbox" in tables:
            assert mail_conn.execute(
                "SELECT COUNT(*) FROM mail_outbox WHERE template_key = 'security.passkey_recovered'"
            ).fetchone() == (0,)
    assert (
        flow.drain_passkey_recovery_handoffs(refresh_store=refresh, security_notifications=notices)
        == 0
    )
