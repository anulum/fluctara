# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auth password reset flow tests
"""Real API/storage tests for account password reset."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.auth import ACCESS_COOKIE, CSRF_COOKIE, REFRESH_COOKIE
from fluctara.platform.user_store_provider import get_user_store, reset_user_store
from fluctara.server import create_app
from tests.fixtures.hibp_server import run_hibp_server


@pytest.fixture
def recovery_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[TestClient, Path, Path]]:
    """Create an app client backed by real isolated auth and mail DB files."""
    auth_db = tmp_path / "security" / "auth.db"
    mail_db = tmp_path / "mail" / "mail.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    monkeypatch.delenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", raising=False)
    monkeypatch.setenv("FLUCTARA_APP_BASE_URL", "https://app.example.test")
    reset_user_store()
    reset_mail_provider(close_store=True)
    client = TestClient(create_app(), base_url="https://testserver")
    yield client, auth_db, mail_db
    reset_user_store()
    reset_mail_provider(close_store=True)


def _create_verified_user(email: str = "recover@example.test") -> None:
    get_user_store().create_user(
        email,
        "Recover Me",
        "oldsecret1",
        email_verified=True,
    )


def test_password_reset_request_queues_hash_only_account_mail(
    recovery_client: tuple[TestClient, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, auth_db, mail_db = recovery_client
    _create_verified_user()
    monkeypatch.setattr(
        "fluctara.platform.email_verification_store.secrets.token_urlsafe",
        lambda _size: "known-password-reset-token",
    )

    response = client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "recover@example.test"},
    )

    assert response.status_code == 202
    assert response.json() == {"status": "reset_if_needed"}
    assert ACCESS_COOKIE not in client.cookies
    assert REFRESH_COOKIE not in client.cookies
    assert CSRF_COOKIE not in client.cookies
    with closing(sqlite3.connect(auth_db)) as conn, conn:
        token_row = conn.execute(
            """
            SELECT token_hash, lookup_hash, purpose, consumed_at
            FROM email_verification_tokens
            WHERE email = ?
            """,
            ("recover@example.test",),
        ).fetchone()
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        outbox = conn.execute(
            """
            SELECT to_email, template_key, class, status, metadata_json
            FROM mail_outbox
            WHERE to_email = ?
            """,
            ("recover@example.test",),
        ).fetchone()

    assert token_row[2:] == ("password_reset", None)
    assert "known-password-reset-token" not in str(token_row)
    assert outbox[:4] == (
        "recover@example.test",
        "account.password_reset",
        "account",
        "queued",
    )
    assert "known-password-reset-token" not in str(outbox)


def test_password_reset_request_is_non_enumerating_and_skips_unverified_accounts(
    recovery_client: tuple[TestClient, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _auth_db, mail_db = recovery_client
    get_user_store().create_user(
        "unverified@example.test",
        "Not Yet",
        "oldsecret1",
        email_verified=False,
    )
    monkeypatch.setattr(
        "fluctara.platform.email_verification_store.secrets.token_urlsafe",
        lambda _size: "not-used-password-reset-token",
    )

    unknown = client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "missing@example.test"},
    )
    unverified = client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "unverified@example.test"},
    )

    assert unknown.status_code == 202
    assert unverified.status_code == 202
    assert unknown.json() == unverified.json() == {"status": "reset_if_needed"}
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        rows = conn.execute("SELECT id FROM mail_outbox").fetchall()
    assert rows == []


def test_password_reset_request_is_idempotent_while_recent(
    recovery_client: tuple[TestClient, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _auth_db, mail_db = recovery_client
    _create_verified_user("single@example.test")
    tokens = iter(("first-password-reset-token", "second-password-reset-token"))
    monkeypatch.setattr(
        "fluctara.platform.email_verification_store.secrets.token_urlsafe",
        lambda _size: next(tokens),
    )

    first = client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "single@example.test"},
    )
    second = client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "single@example.test"},
    )

    assert first.status_code == 202
    assert second.status_code == 202
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        rows = conn.execute(
            "SELECT id FROM mail_outbox WHERE to_email = ?",
            ("single@example.test",),
        ).fetchall()
    assert len(rows) == 1


def test_password_reset_request_applies_hourly_cap(
    recovery_client: tuple[TestClient, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, auth_db, mail_db = recovery_client
    _create_verified_user("cap-reset@example.test")
    tokens = iter(
        (
            "first-password-reset-token",
            "second-password-reset-token",
            "third-password-reset-token",
            "fourth-password-reset-token",
        )
    )
    monkeypatch.setattr(
        "fluctara.platform.email_verification_store.secrets.token_urlsafe",
        lambda _size: next(tokens),
    )
    old_recent_cutoff = (datetime.now(UTC) - timedelta(minutes=30)).isoformat()

    for _ in range(3):
        assert (
            client.post(
                "/api/v1/auth/password-reset/request",
                json={"email": "cap-reset@example.test"},
            ).status_code
            == 202
        )
        with closing(sqlite3.connect(auth_db)) as conn, conn:
            conn.execute(
                "UPDATE email_verification_tokens SET created_at = ?",
                (old_recent_cutoff,),
            )
            conn.commit()
    capped = client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "cap-reset@example.test"},
    )

    assert capped.status_code == 202
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        rows = conn.execute(
            "SELECT id FROM mail_outbox WHERE to_email = ?",
            ("cap-reset@example.test",),
        ).fetchall()
    assert len(rows) == 3


def test_password_reset_confirmation_changes_password_revokes_sessions_and_queues_security_notice(
    recovery_client: tuple[TestClient, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _auth_db, mail_db = recovery_client
    _create_verified_user("confirm@example.test")
    monkeypatch.setattr(
        "fluctara.platform.email_verification_store.secrets.token_urlsafe",
        lambda _size: "known-password-reset-token",
    )
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "confirm@example.test", "password": "oldsecret1"},
    )
    assert login.status_code == 200
    assert REFRESH_COOKIE in client.cookies

    requested = client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "confirm@example.test"},
    )
    confirmed = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={
            "email": "confirm@example.test",
            "token": "known-password-reset-token",
            "password": "newsecret1",
        },
    )
    assert ACCESS_COOKIE not in client.cookies
    assert REFRESH_COOKIE not in client.cookies
    assert CSRF_COOKIE not in client.cookies
    old_password = client.post(
        "/api/v1/auth/login",
        json={"email": "confirm@example.test", "password": "oldsecret1"},
    )
    new_password = client.post(
        "/api/v1/auth/login",
        json={"email": "confirm@example.test", "password": "newsecret1"},
    )
    replay = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={
            "email": "confirm@example.test",
            "token": "known-password-reset-token",
            "password": "anothersecret1",
        },
    )

    assert requested.status_code == 202
    assert confirmed.status_code == 200
    assert confirmed.json() == {"password_reset": True}
    assert old_password.status_code == 401
    assert new_password.status_code == 200
    assert replay.status_code == 400
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        notices = conn.execute(
            """
            SELECT template_key, class, status, metadata_json
            FROM mail_outbox
            WHERE to_email = ?
            ORDER BY rowid
            """,
            ("confirm@example.test",),
        ).fetchall()
    assert [row[0] for row in notices] == [
        "security.login_alert",
        "account.password_reset",
        "security.password_changed",
        "security.login_alert",
    ]
    assert notices[2][1:3] == ("security", "queued")
    assert "known-password-reset-token" not in str(notices)


def test_breached_password_is_rejected_without_consuming_reset_token(
    recovery_client: tuple[TestClient, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _auth_db, _mail_db = recovery_client
    _create_verified_user("breach-reset@example.test")
    monkeypatch.setattr(
        "fluctara.platform.email_verification_store.secrets.token_urlsafe",
        lambda _size: "breach-reset-token-value",
    )
    assert (
        client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "breach-reset@example.test"},
        ).status_code
        == 202
    )

    with run_hibp_server("breached-new-secret") as server:
        monkeypatch.setenv("FLUCTARA_HIBP_ENABLED", "true")
        monkeypatch.setenv("FLUCTARA_HIBP_RANGE_URL", server.range_url)
        blocked = client.post(
            "/api/v1/auth/password-reset/confirm",
            json={
                "email": "breach-reset@example.test",
                "token": "breach-reset-token-value",
                "password": "breached-new-secret",
            },
        )

    monkeypatch.delenv("FLUCTARA_HIBP_ENABLED", raising=False)
    accepted = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={
            "email": "breach-reset@example.test",
            "token": "breach-reset-token-value",
            "password": "safe-new-secret",
        },
    )

    assert blocked.status_code == 400
    assert blocked.json()["detail"] == "Choose a password not found in known breach data"
    assert accepted.status_code == 200


def test_password_reset_confirmation_rejects_context_mismatch(
    recovery_client: tuple[TestClient, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, auth_db, _mail_db = recovery_client
    _create_verified_user("owner@example.test")
    _create_verified_user("attacker@example.test")
    monkeypatch.setattr(
        "fluctara.platform.email_verification_store.secrets.token_urlsafe",
        lambda _size: "owned-password-reset-token",
    )

    assert (
        client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "owner@example.test"},
        ).status_code
        == 202
    )
    mismatch = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={
            "email": "attacker@example.test",
            "token": "owned-password-reset-token",
            "password": "newsecret1",
        },
    )

    assert mismatch.status_code == 400
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "owner@example.test", "password": "oldsecret1"},
        ).status_code
        == 200
    )
    with closing(sqlite3.connect(auth_db)) as conn, conn:
        event = conn.execute(
            """
            SELECT event_type
            FROM email_verification_events
            WHERE purpose = ?
            ORDER BY rowid DESC
            LIMIT 1
            """,
            ("password_reset",),
        ).fetchone()
    assert event[0] == "context_mismatch"


def test_password_reset_confirmation_rejects_unverified_accounts(
    recovery_client: tuple[TestClient, Path, Path],
) -> None:
    client, _auth_db, _mail_db = recovery_client
    get_user_store().create_user(
        "unverified-confirm@example.test",
        "Not Yet",
        "oldsecret1",
        email_verified=False,
    )

    response = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={
            "email": "unverified-confirm@example.test",
            "token": "unknown-password-reset-token",
            "password": "newsecret1",
        },
    )

    assert response.status_code == 400
