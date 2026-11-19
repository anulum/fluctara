# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cookie-auth flow tests
"""End-to-end cover for cookie sessions, CSRF, refresh rotation, and logout."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pyotp
import pytest
from fastapi.testclient import TestClient
from httpx import Request, Response

from fluctara.api.v1 import auth as auth_routes
from fluctara.api.v1.auth import MFA_COOKIE
from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.auth import ACCESS_COOKIE, CSRF_COOKIE, REFRESH_COOKIE
from fluctara.platform.mfa_store import MFAStore
from fluctara.platform.user_store_provider import get_user_store, reset_user_store
from fluctara.server import create_app

#: Fixed instant the server checks TOTP codes against in these tests (see ``_fixed_totp_clock``),
#: so codes computed for steps -1, 0 and +1 never fall out of the window at a step boundary.
_TOTP_INSTANT = datetime(2026, 11, 18, 12, 0, 15, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _fixed_totp_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Check every TOTP code against ``_TOTP_INSTANT`` instead of the wall clock."""
    monkeypatch.setattr(auth_routes, "_totp_clock", lambda: _TOTP_INSTANT)


def _totp(secret: str, steps_from_now: int = 0) -> str:
    """Return the TOTP code for a time step relative to ``_TOTP_INSTANT``.

    Each accepted code must belong to a later step than the previous one for the account
    (a code is never accepted twice), so successive MFA actions in one test use steps
    -1, 0 and +1, all inside the verification window.
    """
    return pyotp.TOTP(secret).at(_TOTP_INSTANT + timedelta(seconds=30 * steps_from_now))


@pytest.fixture
def auth_mail_db_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Path, Path]:
    """Return real isolated auth/mail database paths for auth route tests."""
    auth_db = tmp_path / "auth" / "auth.db"
    mail_db = tmp_path / "mail" / "mail.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    monkeypatch.delenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", raising=False)
    return auth_db, mail_db


@pytest.fixture
def client(auth_mail_db_paths: tuple[Path, Path]) -> Iterator[TestClient]:
    reset_user_store()
    reset_mail_provider(close_store=True)
    c = TestClient(create_app(), base_url="https://testserver")
    yield c
    reset_user_store()
    reset_mail_provider(close_store=True)


def _register(c: TestClient, email: str = "cookie@test.io") -> Response:
    return cast(
        Response,
        c.post(
            "/api/v1/auth/register",
            json={"email": email, "password": "supersecret1", "display_name": "Cookie"},
        ),
    )


def _create_verified_user(email: str = "cookie@test.io") -> None:
    get_user_store().create_user(email, "Cookie", "supersecret1")


def _login_response(c: TestClient, email: str = "cookie@test.io") -> Response:
    response = cast(
        Response,
        c.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "supersecret1"},
        ),
    )
    assert response.status_code == 200
    return response


def _login(c: TestClient, email: str = "cookie@test.io") -> dict[str, object]:
    response = _login_response(c, email)
    return cast(dict[str, object], response.json())


def _login_verified(c: TestClient, email: str = "cookie@test.io") -> dict[str, object]:
    _create_verified_user(email)
    return _login(c, email)


def _echo_csrf_like_the_app(c: TestClient) -> None:
    """Echo the current CSRF cookie on every mutating request, as the browser app does."""

    def echo(request: Request) -> None:
        """Copy the CSRF cookie into X-CSRF-Token on mutating requests, as the web app does."""
        csrf = c.cookies.get(CSRF_COOKIE)
        if csrf and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            request.headers.setdefault("X-CSRF-Token", csrf)

    c.event_hooks["request"].append(echo)


def _outbox_security_notices(mail_db: Path, email: str) -> list[tuple[str, str, str, str]]:
    """Return queued security notice rows for a recipient in insertion order."""
    if not mail_db.exists():
        return []
    with sqlite3.connect(mail_db) as conn:
        return cast(
            list[tuple[str, str, str, str]],
            conn.execute(
                """
                SELECT template_key, class, status, metadata_json
                FROM mail_outbox
                WHERE to_email = ? AND class = 'security'
                ORDER BY rowid
                """,
                (email,),
            ).fetchall(),
        )


def test_mfa_store_migrates_legacy_sealed_secret_to_versioned_aead_row(
    auth_mail_db_paths: tuple[Path, Path],
) -> None:
    """Existing MFA secrets stay readable and are resealed as versioned AEAD."""
    auth_db, _mail_db = auth_mail_db_paths
    secret = pyotp.random_base32()
    store = MFAStore(auth_db)
    store.start_enrollment("legacy-user", secret)
    with sqlite3.connect(auth_db) as conn:
        legacy = conn.execute(
            "SELECT pending_sealed FROM mfa WHERE user_id = ?",
            ("legacy-user",),
        ).fetchone()[0]
        conn.execute(
            """
            UPDATE mfa
            SET secret_sealed = ?, pending_sealed = NULL, enabled = 1
            WHERE user_id = ?
            """,
            (legacy, "legacy-user"),
        )
        conn.commit()

    migrated = MFAStore(auth_db)

    assert migrated.active_secret("legacy-user") == secret
    with sqlite3.connect(auth_db) as conn:
        row = conn.execute(
            "SELECT secret_sealed, secret_version FROM mfa WHERE user_id = ?",
            ("legacy-user",),
        ).fetchone()
    assert row[0] != legacy
    assert row[0].startswith("v2:")
    assert row[1] == 2


def test_register_requires_verification_without_session_cookies(client: TestClient) -> None:
    r = _register(client)
    assert r.status_code == 201
    set_cookie = r.headers.get("set-cookie", "")
    body = r.json()
    assert body["verification_required"] is True
    assert "token" not in body
    assert ACCESS_COOKIE not in client.cookies
    assert REFRESH_COOKIE not in client.cookies
    assert CSRF_COOKIE not in client.cookies
    assert "max-age=0" in set_cookie.lower()


def test_login_sets_httponly_session_cookies_and_queues_login_alert(
    client: TestClient,
    auth_mail_db_paths: tuple[Path, Path],
) -> None:
    _auth_db, mail_db = auth_mail_db_paths
    _create_verified_user()
    response = _login_response(client)
    body = response.json()
    set_cookie = response.headers.get("set-cookie", "")
    assert ACCESS_COOKIE in client.cookies
    assert REFRESH_COOKIE in client.cookies
    assert CSRF_COOKIE in client.cookies
    assert "httponly" in set_cookie.lower()
    assert "samesite=strict" in set_cookie.lower()
    assert body["token"] and body["csrf"]
    assert [row[0] for row in _outbox_security_notices(mail_db, "cookie@test.io")] == [
        "security.login_alert"
    ]


def test_cookie_authenticates_a_get(client: TestClient) -> None:
    _login_verified(client)
    # The persisted access cookie alone (no Authorization header) authenticates.
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 200
    assert r.json()["email"] == "cookie@test.io"


def test_cookie_mutation_without_csrf_is_blocked(client: TestClient) -> None:
    _login_verified(client)
    # A cookie-authenticated POST to a protected route without the CSRF header is
    # rejected (403), even though the session cookie is valid.
    r = client.post("/api/v1/sessions", json={})
    assert r.status_code == 403


def test_cookie_mutation_with_matching_csrf_passes(client: TestClient) -> None:
    body = _login_verified(client)
    r = client.post("/api/v1/sessions", json={}, headers={"X-CSRF-Token": body["csrf"]})
    assert r.status_code == 200


def test_cookie_write_to_an_auth_route_without_csrf_is_blocked(client: TestClient) -> None:
    """Routes under /api/v1/auth/ resolve their own session and apply the same CSRF rule."""
    body = _login_verified(client)
    assert client.get("/api/v1/auth/mfa/status").status_code == 200
    assert client.post("/api/v1/auth/mfa/enroll").status_code == 403
    assert client.post("/api/v1/auth/logout-all").status_code == 403
    enrolled = client.post("/api/v1/auth/mfa/enroll", headers={"X-CSRF-Token": str(body["csrf"])})
    assert enrolled.status_code == 200


def test_a_bearer_session_wins_over_a_stale_access_cookie(client: TestClient) -> None:
    """The Bearer header is read before the cookie, as the middleware does."""
    token = _login_verified(client)["token"]
    api = TestClient(create_app(), base_url="https://testserver")
    api.cookies.clear()
    api.cookies.set(ACCESS_COOKIE, "stale-cookie-token")
    headers = {"Authorization": f"Bearer {token}"}
    me = api.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert api.post("/api/v1/auth/mfa/enroll", headers=headers).status_code == 200


def test_logout_needs_no_csrf_header(client: TestClient) -> None:
    """A cookie session can always end itself; logout reads only the refresh cookie."""
    _login_verified(client)
    assert client.post("/api/v1/auth/logout").status_code == 200


def test_bearer_mutation_needs_no_csrf(client: TestClient) -> None:
    token = _login_verified(client)["token"]
    # A fresh client with only the Bearer header (no cookies) is an API client and
    # is not subject to CSRF.
    api = TestClient(create_app(), base_url="https://testserver")
    api.cookies.clear()
    r = api.post("/api/v1/sessions", json={}, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_refresh_rotates_and_old_token_dies(client: TestClient) -> None:
    _login_verified(client)
    first_refresh = client.cookies.get(REFRESH_COOKIE)
    r = client.post("/api/v1/auth/refresh")
    assert r.status_code == 200
    assert r.json()["token"]
    rotated = client.cookies.get(REFRESH_COOKIE)
    assert rotated != first_refresh  # the cookie was rotated


def test_reused_refresh_token_is_rejected(client: TestClient) -> None:
    _login_verified(client)
    stolen = client.cookies.get(REFRESH_COOKIE)
    client.post("/api/v1/auth/refresh")  # rotates `stolen` away
    # Replaying the old refresh token is detected → 401 + cookies cleared.
    replay = TestClient(create_app(), base_url="https://testserver")
    replay.cookies.set(REFRESH_COOKIE, stolen)
    # share the same in-memory store
    assert replay.post("/api/v1/auth/refresh").status_code == 401


def test_logout_revokes_refresh(client: TestClient) -> None:
    _login_verified(client)
    assert client.post("/api/v1/auth/logout").status_code == 200
    # After logout the (now revoked) refresh token can no longer be rotated.
    assert client.post("/api/v1/auth/refresh").status_code == 401


def _enable_mfa(client: TestClient) -> tuple[str, list[str]]:
    """Register, enroll + enable TOTP; returns (secret, recovery_codes)."""
    _echo_csrf_like_the_app(client)
    _login_verified(client, email="mfa@test.io")
    secret = client.post("/api/v1/auth/mfa/enroll").json()["secret"]
    body = client.post("/api/v1/auth/mfa/enable", json={"code": _totp(secret, -1)}).json()
    assert body["enabled"]
    return secret, body["recovery_codes"]


def test_enable_mfa_then_login_needs_the_second_factor(
    client: TestClient,
    auth_mail_db_paths: tuple[Path, Path],
) -> None:
    _auth_db, mail_db = auth_mail_db_paths
    secret, _ = _enable_mfa(client)
    assert client.get("/api/v1/auth/mfa/status").json()["enabled"] is True
    expected_before_challenge = [
        "security.login_alert",
        "security.mfa_enabled",
    ]
    assert [row[0] for row in _outbox_security_notices(mail_db, "mfa@test.io")] == (
        expected_before_challenge
    )
    client.post("/api/v1/auth/logout")

    # Password alone now yields a challenge, not a session.
    r = client.post(
        "/api/v1/auth/login",
        json={"email": "mfa@test.io", "password": "supersecret1"},
    )
    assert r.json() == {"mfa_required": True}
    assert MFA_COOKIE in client.cookies
    assert client.get("/api/v1/auth/me").status_code == 401  # no real session yet
    assert [row[0] for row in _outbox_security_notices(mail_db, "mfa@test.io")] == (
        expected_before_challenge
    )

    # The TOTP code completes the login and issues the session.
    v = client.post("/api/v1/auth/mfa/verify", json={"code": _totp(secret, 0)})
    assert v.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 200
    assert [row[0] for row in _outbox_security_notices(mail_db, "mfa@test.io")] == [
        *expected_before_challenge,
        "security.login_alert",
    ]


def test_mfa_challenge_token_cannot_be_replayed_as_a_session(client: TestClient) -> None:
    # Defence against token-type confusion: even if the raw ``mfa`` challenge
    # token is lifted out of its httpOnly cookie and presented as a Bearer header
    # or as the access cookie, it must NOT authenticate a session — only a
    # completed second factor mints an ``access`` token.
    _enable_mfa(client)
    client.post("/api/v1/auth/logout")
    client.post(
        "/api/v1/auth/login",
        json={"email": "mfa@test.io", "password": "supersecret1"},
    )
    mfa_token = client.cookies.get(MFA_COOKIE)
    assert mfa_token, "login should have set the MFA challenge cookie"

    # As a Bearer header on an auth route (hits _extract_user_id).
    bearer = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {mfa_token}"})
    assert bearer.status_code == 401

    # As a Bearer header on a middleware-protected route.
    protected = client.get("/api/v1/sessions", headers={"Authorization": f"Bearer {mfa_token}"})
    assert protected.status_code == 401

    # Forged into the access cookie slot (hits the middleware cookie path).
    client.cookies.set(ACCESS_COOKIE, mfa_token)
    assert client.get("/api/v1/auth/me").status_code == 401
    client.cookies.delete(ACCESS_COOKIE)


def test_a_totp_code_is_accepted_only_once(client: TestClient) -> None:
    """A code that completed a login cannot complete another, nor can an older one.

    RFC 6238 section 5.2: the verifier must not accept the same code twice. Before the
    replay guard, both codes below were accepted for the whole verification window.
    """
    secret, _ = _enable_mfa(client)

    def challenge() -> None:
        client.post("/api/v1/auth/logout")
        r = client.post(
            "/api/v1/auth/login",
            json={"email": "mfa@test.io", "password": "supersecret1"},
        )
        assert r.json() == {"mfa_required": True}

    challenge()
    code = _totp(secret, 0)
    assert client.post("/api/v1/auth/mfa/verify", json={"code": code}).status_code == 200

    challenge()
    assert client.post("/api/v1/auth/mfa/verify", json={"code": code}).status_code == 401
    enabling_code = _totp(secret, -1)
    assert client.post("/api/v1/auth/mfa/verify", json={"code": enabling_code}).status_code == 401
    assert (
        client.post("/api/v1/auth/mfa/verify", json={"code": _totp(secret, 1)}).status_code == 200
    )


def test_a_recovery_code_completes_login_and_is_single_use(client: TestClient) -> None:
    _secret, recovery = _enable_mfa(client)
    client.post("/api/v1/auth/logout")
    client.post(
        "/api/v1/auth/login",
        json={"email": "mfa@test.io", "password": "supersecret1"},
    )
    assert client.post("/api/v1/auth/mfa/verify", json={"code": recovery[0]}).status_code == 200
    # The same recovery code cannot be reused.
    client.post("/api/v1/auth/logout")
    client.post(
        "/api/v1/auth/login",
        json={"email": "mfa@test.io", "password": "supersecret1"},
    )
    assert client.post("/api/v1/auth/mfa/verify", json={"code": recovery[0]}).status_code == 401


def test_wrong_totp_is_rejected(client: TestClient) -> None:
    _enable_mfa(client)
    client.post("/api/v1/auth/logout")
    client.post(
        "/api/v1/auth/login",
        json={"email": "mfa@test.io", "password": "supersecret1"},
    )
    assert client.post("/api/v1/auth/mfa/verify", json={"code": "000000"}).status_code == 401


def test_repeated_bad_mfa_codes_are_throttled(
    client: TestClient,
    auth_mail_db_paths: tuple[Path, Path],
) -> None:
    """MFA verification failures lock the challenge before unlimited guesses."""
    auth_db, _mail_db = auth_mail_db_paths
    _enable_mfa(client)
    client.post("/api/v1/auth/logout")
    client.post(
        "/api/v1/auth/login",
        json={"email": "mfa@test.io", "password": "supersecret1"},
    )

    for _ in range(4):
        assert client.post("/api/v1/auth/mfa/verify", json={"code": "000000"}).status_code == 401

    locked = client.post("/api/v1/auth/mfa/verify", json={"code": "000000"})

    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) > 0
    mfa_user = get_user_store().get_by_email("mfa@test.io")
    assert mfa_user is not None
    with sqlite3.connect(auth_db) as conn:
        row = conn.execute(
            """
            SELECT failures, locked_until
            FROM mfa_attempts
            WHERE user_id = ? AND action = ?
            """,
            (mfa_user.id, "verify"),
        ).fetchone()
    assert row is not None
    assert row[1] > 0


def test_bad_mfa_enable_and_disable_attempts_are_throttled(client: TestClient) -> None:
    """MFA enrollment and disable endpoints use the same DB-backed throttle."""
    _echo_csrf_like_the_app(client)
    _login_verified(client, email="mfa@test.io")
    secret = client.post("/api/v1/auth/mfa/enroll").json()["secret"]
    assert secret
    for _ in range(4):
        assert client.post("/api/v1/auth/mfa/enable", json={"code": "000000"}).status_code == 401
    assert client.post("/api/v1/auth/mfa/enable", json={"code": "000000"}).status_code == 429

    client.post("/api/v1/auth/logout")
    reset_user_store()
    reset_mail_provider(close_store=True)
    c = TestClient(create_app(), base_url="https://testserver")
    _echo_csrf_like_the_app(c)
    _login_verified(c, email="mfa-disable@test.io")
    secret = c.post("/api/v1/auth/mfa/enroll").json()["secret"]
    code = _totp(secret, -1)
    assert c.post("/api/v1/auth/mfa/enable", json={"code": code}).status_code == 200
    for _ in range(4):
        assert c.post("/api/v1/auth/mfa/disable", json={"code": "000000"}).status_code == 401
    assert c.post("/api/v1/auth/mfa/disable", json={"code": "000000"}).status_code == 429
    locked_good_code = c.post(
        "/api/v1/auth/mfa/disable",
        json={"code": _totp(secret, 1)},
    )
    assert locked_good_code.status_code == 429


def test_disable_mfa_restores_single_factor_login_and_queues_security_notices(
    client: TestClient,
    auth_mail_db_paths: tuple[Path, Path],
) -> None:
    _auth_db, mail_db = auth_mail_db_paths
    secret, _ = _enable_mfa(client)
    enabled_notices = _outbox_security_notices(mail_db, "mfa@test.io")
    assert [row[0] for row in enabled_notices] == [
        "security.login_alert",
        "security.mfa_enabled",
    ]
    assert enabled_notices[1][1:3] == ("security", "queued")

    assert client.post("/api/v1/auth/mfa/disable", json={"code": _totp(secret, 1)}).json() == {
        "enabled": False
    }
    disabled_notices = _outbox_security_notices(mail_db, "mfa@test.io")
    assert [row[0] for row in disabled_notices] == [
        "security.login_alert",
        "security.mfa_enabled",
        "security.mfa_disabled",
    ]
    assert disabled_notices[2][1:3] == ("security", "queued")
    client.post("/api/v1/auth/logout")
    # Password alone logs in again (no challenge).
    r = client.post(
        "/api/v1/auth/login",
        json={"email": "mfa@test.io", "password": "supersecret1"},
    )
    assert "mfa_required" not in r.json()
    assert ACCESS_COOKIE in client.cookies
    assert [row[0] for row in _outbox_security_notices(mail_db, "mfa@test.io")] == [
        "security.login_alert",
        "security.mfa_enabled",
        "security.mfa_disabled",
        "security.login_alert",
    ]


def test_repeated_bad_passwords_lock_the_account(client: TestClient) -> None:
    _create_verified_user(email="lockme@test.io")
    bad = {"email": "lockme@test.io", "password": "wrong-password"}
    # Four wrong guesses are rejected as bad credentials...
    for _ in range(4):
        assert client.post("/api/v1/auth/login", json=bad).status_code == 401
    # ...the fifth crosses the threshold and locks the account.
    locked = client.post("/api/v1/auth/login", json=bad)
    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) > 0
    # Even the CORRECT password is refused while the lock holds.
    good = {"email": "lockme@test.io", "password": "supersecret1"}
    assert client.post("/api/v1/auth/login", json=good).status_code == 429
