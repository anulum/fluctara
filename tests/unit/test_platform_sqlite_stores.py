# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite-backed platform store tests
"""Regression tests for file-backed platform stores."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from typing import Any

import pytest

import fluctara.platform.security_notice_drain as security_notice_drain
from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.auth_tx import (
    drain_pending_security_notices,
    enqueue_security_notice_in_tx,
    has_pending_security_notices,
    list_pending_security_notices,
    mark_security_notice_result,
    rotate_security_epoch_and_revoke_in_tx,
    security_notice_status,
)
from fluctara.platform.email_verification_store import EmailVerificationStore
from fluctara.platform.login_guard import LoginGuard
from fluctara.platform.mfa_store import MFAStore
from fluctara.platform.passkey_store import PasskeyStore
from fluctara.platform.refresh_store import RefreshTokenStore
from fluctara.platform.security_notice_drain import (
    SecurityNoticeDrainReport,
    drain_auth_security_notice_outbox,
    security_notice_worker,
)
from fluctara.platform.security_notification_service import SecurityNotificationFlow
from fluctara.platform.store import UserStore
from fluctara.platform.user_store_provider import (
    get_mfa_store,
    get_user_store,
    reset_user_store,
)


def test_file_backed_auth_stores_create_their_configured_parent(
    tmp_path: Path,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Auth stores create parent paths, rotate epochs atomically, and drain security notices."""
    db_path = tmp_path / "missing" / "auth.db"

    user_store = UserStore(db_path=db_path)
    request.addfinalizer(user_store.close)
    user = user_store.create_user("new@example.com", "New User", "correct horse battery staple")
    assert user_store.verify_password("new@example.com", "correct horse battery staple") == user

    guard = LoginGuard(db_path=db_path)
    request.addfinalizer(guard._conn().close)
    assert guard.record_failure("new@example.com") == 0
    assert guard.retry_after("new@example.com") == 0

    refresh = RefreshTokenStore(db_path=db_path)
    request.addfinalizer(refresh.close)
    family = refresh.issue(user.id, "raw-refresh-token")
    assert family
    assert refresh.is_active("raw-refresh-token") is True

    mfa = MFAStore(db_path=db_path)
    request.addfinalizer(mfa.close)
    mfa.start_enrollment(user.id, "JBSWY3DPEHPK3PXP")
    assert mfa.pending_secret(user.id) == "JBSWY3DPEHPK3PXP"

    passkey = PasskeyStore(db_path=db_path)
    request.addfinalizer(passkey.close)
    assert passkey.security_epoch(user.id) == 0

    email_verification = EmailVerificationStore(db_path=db_path)
    request.addfinalizer(email_verification.close)
    issued = email_verification.issue(
        user_id=user.id,
        email=user.email,
        purpose="registration",
    )
    assert issued.raw_token

    assert db_path.exists()

    # Shared auth.db atomic epoch rotation and refresh-token revocation.
    mfa_conn = mfa._conn()
    mfa_conn.execute("BEGIN IMMEDIATE")
    rotated = rotate_security_epoch_and_revoke_in_tx(mfa_conn, user.id)
    missing_rotated = rotate_security_epoch_and_revoke_in_tx(mfa_conn, "missing-user")
    mfa_conn.commit()
    assert rotated == 1
    assert missing_rotated == 0
    assert passkey.security_epoch(user.id) == 1
    assert refresh.is_active("raw-refresh-token") is False

    # Pre-table and table-backed outbox helpers on a fresh SQLite connection.
    bare_conn = sqlite3.connect(":memory:")
    try:
        assert security_notice_status(bare_conn, "ev-none") is None
        assert has_pending_security_notices(bare_conn) is False
        assert list_pending_security_notices(bare_conn) == []
        assert drain_pending_security_notices(bare_conn, lambda _item: True) == (0, 0)

        assert mark_security_notice_result(bare_conn, event_id="ghost-ok", delivered=True) == "sent"
        assert (
            mark_security_notice_result(
                bare_conn,
                event_id="ghost-pend",
                delivered=False,
                max_attempts=3,
            )
            == "pending"
        )
        assert (
            mark_security_notice_result(
                bare_conn,
                event_id="ghost-dead",
                delivered=False,
                permanent_failure=True,
            )
            == "dead_letter"
        )

        enqueue_security_notice_in_tx(
            bare_conn,
            event_id="ev-ok",
            user_id=user.id,
            event_type="mfa_enabled",
        )
        enqueue_security_notice_in_tx(
            bare_conn,
            event_id="ev-false",
            user_id=user.id,
            event_type="mfa_disabled",
        )
        enqueue_security_notice_in_tx(
            bare_conn,
            event_id="ev-err",
            user_id=user.id,
            event_type="passkey_removed",
        )
        bare_conn.commit()

        assert security_notice_status(bare_conn, "ev-ok") == "pending"
        assert security_notice_status(bare_conn, "ev-unknown") is None
        assert has_pending_security_notices(bare_conn) is True
        assert has_pending_security_notices(bare_conn, user_id=user.id) is True
        assert has_pending_security_notices(bare_conn, user_id="other-user") is False
        assert len(list_pending_security_notices(bare_conn)) == 3
        assert len(list_pending_security_notices(bare_conn, user_id=user.id)) == 3

        def _dispatch(item: dict[str, Any]) -> bool:
            """Exercise delivered, false-return, and raising outbox callbacks."""
            if item["event_id"] == "ev-ok":
                return True
            if item["event_id"] == "ev-false":
                return False
            raise RuntimeError("smtp-down")

        assert drain_pending_security_notices(bare_conn, _dispatch, max_attempts=3) == (1, 2)
        assert mark_security_notice_result(bare_conn, event_id="ev-ok", delivered=False) == "sent"
    finally:
        bare_conn.close()

    # Durable security-notice outbox drainer and lifespan worker contracts.
    drain_auth_db = tmp_path / "drain" / "auth.db"
    drain_mail_db = tmp_path / "drain" / "mail.db"
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(drain_auth_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(drain_mail_db))
    reset_user_store()
    reset_mail_provider(close_store=True)
    try:
        assert drain_auth_security_notice_outbox() == SecurityNoticeDrainReport(
            sent=0,
            retried=0,
            dead_lettered=0,
        )

        drain_users = get_user_store()
        request.addfinalizer(drain_users.close)
        drain_user = drain_users.create_user(
            "drain@example.com",
            "Drain User",
            "correct horse battery staple",
        )
        drain_conn = get_mfa_store()._conn()
        for event_id, target_user, event_type in (
            ("ev-mfa-on", drain_user.id, "mfa_enabled"),
            ("ev-mfa-off", drain_user.id, "mfa_disabled"),
            ("ev-mfa-regen", drain_user.id, "mfa_recovery_codes_regenerated"),
            ("ev-pk-rm", drain_user.id, "passkey_removed"),
            ("ev-unknown", drain_user.id, "legacy_unknown"),
            ("ev-deleted", "deleted-user", "mfa_enabled"),
        ):
            enqueue_security_notice_in_tx(
                drain_conn,
                event_id=event_id,
                user_id=target_user,
                event_type=event_type,
            )
        drain_conn.commit()

        with monkeypatch.context() as mp:
            mp.setattr(
                security_notice_drain,
                "list_pending_security_notices",
                lambda *_args, **_kwargs: [],
            )
            assert drain_auth_security_notice_outbox() == SecurityNoticeDrainReport(
                sent=0,
                retried=0,
                dead_lettered=0,
            )

        assert drain_auth_security_notice_outbox() == SecurityNoticeDrainReport(
            sent=4,
            retried=0,
            dead_lettered=2,
        )

        enqueue_security_notice_in_tx(
            drain_conn,
            event_id="ev-transient",
            user_id=drain_user.id,
            event_type="mfa_enabled",
        )
        drain_conn.commit()

        def _raise_mail_locked(*_args: object, **_kwargs: object) -> dict[str, Any]:
            """Simulate a transient mail-outbox failure."""
            raise RuntimeError("mail-locked")

        with monkeypatch.context() as mp:
            mp.setattr(SecurityNotificationFlow, "queue_mfa_enabled", _raise_mail_locked)
            assert drain_auth_security_notice_outbox(max_attempts=2) == SecurityNoticeDrainReport(
                sent=0,
                retried=1,
                dead_lettered=0,
            )
            assert drain_auth_security_notice_outbox(max_attempts=2) == SecurityNoticeDrainReport(
                sent=0,
                retried=0,
                dead_lettered=1,
            )

        # Concurrent worker finishing first: terminal "sent" stays monotonic on every branch.
        for event_id, target_user, event_type in (
            ("ev-race-missing", "no-user", "mfa_enabled"),
            ("ev-race-unknown", drain_user.id, "unknown_kind"),
            ("ev-race-err", drain_user.id, "mfa_enabled"),
        ):
            enqueue_security_notice_in_tx(
                drain_conn,
                event_id=event_id,
                user_id=target_user,
                event_type=event_type,
            )
        drain_conn.commit()
        race_snapshot = list_pending_security_notices(drain_conn)
        for item in race_snapshot:
            assert (
                mark_security_notice_result(
                    drain_conn,
                    event_id=str(item["event_id"]),
                    delivered=True,
                )
                == "sent"
            )

        with monkeypatch.context() as mp:
            mp.setattr(
                security_notice_drain,
                "has_pending_security_notices",
                lambda *_args, **_kwargs: True,
            )
            mp.setattr(
                security_notice_drain,
                "list_pending_security_notices",
                lambda *_args, **_kwargs: race_snapshot,
            )
            mp.setattr(SecurityNotificationFlow, "queue_mfa_enabled", _raise_mail_locked)
            assert drain_auth_security_notice_outbox() == SecurityNoticeDrainReport(
                sent=0,
                retried=0,
                dead_lettered=0,
            )

        async def _exercise_worker() -> None:
            """Verify lifespan worker failure recovery and cancelled-task teardown."""
            calls = 0

            def _flaky_drain() -> SecurityNoticeDrainReport:
                """Fail the first poll cycle and succeed on subsequent ticks."""
                nonlocal calls
                calls += 1
                if calls == 1:
                    raise RuntimeError("transient-poll-error")
                return SecurityNoticeDrainReport(sent=0, retried=0, dead_lettered=0)

            with monkeypatch.context() as mp:
                mp.setattr(security_notice_drain, "drain_auth_security_notice_outbox", _flaky_drain)
                async with security_notice_worker(0.01) as ready:
                    assert ready() is False
                    for _ in range(200):
                        if ready():
                            break
                        await asyncio.sleep(0.005)
                    assert ready() is True
                    assert calls >= 2

            async with security_notice_worker(0.5) as ready:
                for _ in range(200):
                    if ready():
                        break
                    await asyncio.sleep(0.005)
                assert ready() is True
                poller = next(
                    task
                    for task in asyncio.all_tasks()
                    if task.get_name() == "security-notice-poller"
                )
                poller.cancel()
                assert ready() is False
                await asyncio.sleep(0)
                assert ready() is False

        asyncio.run(_exercise_worker())
    finally:
        get_mfa_store().close()
        reset_user_store()
        reset_mail_provider(close_store=True)
