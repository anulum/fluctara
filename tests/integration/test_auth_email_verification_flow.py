# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auth email verification flow tests
"""Real API/storage tests for registration email verification."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest
from fastapi.testclient import TestClient

from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.auth import ACCESS_COOKIE, CSRF_COOKIE, REFRESH_COOKIE
from fluctara.platform.user_store_provider import reset_user_store
from fluctara.server import create_app
from tests.fixtures.hibp_server import run_hibp_server


@pytest.fixture
def verification_client(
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


def _register(client: TestClient, email: str = "verify@example.test") -> dict[str, object]:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "supersecret1",
            "display_name": "Verify Me",
        },
    )
    assert response.status_code == 201
    return cast(dict[str, object], response.json())


def test_registration_rejects_password_found_in_breach_data(
    verification_client: tuple[TestClient, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, auth_db, _mail_db = verification_client
    with run_hibp_server("supersecret1") as server:
        monkeypatch.setenv("FLUCTARA_HIBP_ENABLED", "true")
        monkeypatch.setenv("FLUCTARA_HIBP_RANGE_URL", server.range_url)
        response = client.post(
            "/api/v1/auth/register",
            json={
                "email": "breached@example.test",
                "password": "supersecret1",
                "display_name": "Blocked",
            },
        )

    assert response.status_code == 400
    assert response.json()["detail"] == "Choose a password not found in known breach data"
    if auth_db.exists():
        with closing(sqlite3.connect(auth_db)) as conn, conn:
            assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


def test_registration_queues_verification_mail_without_session(
    verification_client: tuple[TestClient, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, auth_db, mail_db = verification_client
    monkeypatch.setattr(
        "fluctara.platform.email_verification_store.secrets.token_urlsafe",
        lambda _size: "known-registration-token",
    )

    body = _register(client)

    assert body["verification_required"] is True
    assert "token" not in body
    assert "csrf" not in body
    assert ACCESS_COOKIE not in client.cookies
    assert REFRESH_COOKIE not in client.cookies
    assert CSRF_COOKIE not in client.cookies

    with closing(sqlite3.connect(auth_db)) as conn, conn:
        user = conn.execute(
            "SELECT id, email_verified_at FROM users WHERE email = ?",
            ("verify@example.test",),
        ).fetchone()
        token_row = conn.execute(
            """
            SELECT token_hash, lookup_hash, purpose, consumed_at
            FROM email_verification_tokens
            WHERE user_id = ?
            """,
            (user[0],),
        ).fetchone()
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        outbox = conn.execute(
            """
            SELECT to_email, template_key, class, status, metadata_json
            FROM mail_outbox
            WHERE user_id = ?
            """,
            (user[0],),
        ).fetchone()

    assert user[1] is None
    assert token_row[2:] == ("registration", None)
    assert "known-registration-token" not in str(token_row)
    assert outbox[:4] == (
        "verify@example.test",
        "account.email_verification",
        "account",
        "queued",
    )
    assert "known-registration-token" not in str(outbox)


def test_verification_unlocks_login_and_token_is_single_use(
    verification_client: tuple[TestClient, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _auth_db, _mail_db = verification_client
    monkeypatch.setattr(
        "fluctara.platform.email_verification_store.secrets.token_urlsafe",
        lambda _size: "known-verification-token",
    )
    _register(client, email="unlock@example.test")

    blocked = client.post(
        "/api/v1/auth/login",
        json={"email": "unlock@example.test", "password": "supersecret1"},
    )
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "email_verification_required"
    assert ACCESS_COOKIE not in client.cookies

    verified = client.post(
        "/api/v1/auth/email/verify",
        json={"email": "unlock@example.test", "token": "known-verification-token"},
    )
    assert verified.status_code == 200
    assert verified.json() == {"email_verified": True}

    replay = client.post(
        "/api/v1/auth/email/verify",
        json={"email": "unlock@example.test", "token": "known-verification-token"},
    )
    assert replay.status_code == 400

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "unlock@example.test", "password": "supersecret1"},
    )
    assert login.status_code == 200
    assert login.json()["token"]
    assert login.json()["user"]["email"] == "unlock@example.test"


def test_verification_for_unknown_email_fails_generically(
    verification_client: tuple[TestClient, Path, Path],
) -> None:
    client, _auth_db, _mail_db = verification_client

    response = client.post(
        "/api/v1/auth/email/verify",
        json={"email": "missing@example.test", "token": "not-a-real-token-value"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid or expired verification token"


def test_resend_is_non_enumerating_and_idempotent_while_recent(
    verification_client: tuple[TestClient, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _auth_db, mail_db = verification_client
    tokens = iter(("first-token", "second-token", "third-token"))
    monkeypatch.setattr(
        "fluctara.platform.email_verification_store.secrets.token_urlsafe",
        lambda _size: next(tokens),
    )
    _register(client, email="resend@example.test")

    known = client.post(
        "/api/v1/auth/email/resend-verification",
        json={"email": "resend@example.test"},
    )
    unknown = client.post(
        "/api/v1/auth/email/resend-verification",
        json={"email": "missing@example.test"},
    )

    assert known.status_code == 202
    assert unknown.status_code == 202
    assert known.json() == unknown.json() == {"status": "verification_if_needed"}
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        rows = conn.execute(
            "SELECT id FROM mail_outbox WHERE to_email = ?",
            ("resend@example.test",),
        ).fetchall()
    assert len(rows) == 1


def test_resend_skips_verified_accounts_and_hourly_cap(
    verification_client: tuple[TestClient, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, auth_db, mail_db = verification_client
    tokens = iter(
        (
            "first-token-value-long",
            "second-token-value-long",
            "third-token-value-long",
            "fourth-token-value-long",
        )
    )
    monkeypatch.setattr(
        "fluctara.platform.email_verification_store.secrets.token_urlsafe",
        lambda _size: next(tokens),
    )
    _register(client, email="cap@example.test")

    old_recent_cutoff = (datetime.now(UTC) - timedelta(minutes=30)).isoformat()
    for _ in range(2):
        with closing(sqlite3.connect(auth_db)) as conn, conn:
            conn.execute(
                "UPDATE email_verification_tokens SET created_at = ?",
                (old_recent_cutoff,),
            )
            conn.commit()
        assert (
            client.post(
                "/api/v1/auth/email/resend-verification",
                json={"email": "cap@example.test"},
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
        "/api/v1/auth/email/resend-verification",
        json={"email": "cap@example.test"},
    )

    assert capped.status_code == 202
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        capped_rows = conn.execute(
            "SELECT id FROM mail_outbox WHERE to_email = ?",
            ("cap@example.test",),
        ).fetchall()
    assert len(capped_rows) == 3

    verified = client.post(
        "/api/v1/auth/email/verify",
        json={"email": "cap@example.test", "token": "first-token-value-long"},
    )
    assert verified.status_code == 200
    assert (
        client.post(
            "/api/v1/auth/email/resend-verification",
            json={"email": "cap@example.test"},
        ).status_code
        == 202
    )
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        verified_rows = conn.execute(
            "SELECT id FROM mail_outbox WHERE to_email = ?",
            ("cap@example.test",),
        ).fetchall()
    assert len(verified_rows) == 3
