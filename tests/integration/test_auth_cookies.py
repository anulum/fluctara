# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cookie-auth flow tests
"""End-to-end cover for cookie sessions, CSRF, refresh rotation, and logout."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator
from contextlib import closing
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
from fluctara.platform.auth import (
    ACCESS_COOKIE,
    CSRF_COOKIE,
    REFRESH_COOKIE,
    create_token,
    get_auth_secret,
)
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
    with closing(sqlite3.connect(mail_db)) as conn, conn:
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
    with closing(sqlite3.connect(auth_db)) as conn, conn:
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
    with closing(sqlite3.connect(auth_db)) as conn, conn:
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
    csrf = body["csrf"]
    assert isinstance(csrf, str)
    r = client.post("/api/v1/sessions", json={}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200


def test_cookie_write_to_an_auth_route_without_csrf_is_blocked(client: TestClient) -> None:
    """Routes under /api/v1/auth/ resolve their own session and apply the same CSRF rule."""
    body = _login_verified(client)
    assert client.get("/api/v1/auth/mfa/status").status_code == 200
    assert (
        client.post("/api/v1/auth/mfa/enroll", json={"password": "supersecret1"}).status_code == 403
    )
    assert client.post("/api/v1/auth/logout-all").status_code == 403
    enrolled = client.post(
        "/api/v1/auth/mfa/enroll",
        json={"password": "supersecret1"},
        headers={"X-CSRF-Token": str(body["csrf"])},
    )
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
    assert (
        api.post(
            "/api/v1/auth/mfa/enroll",
            json={"password": "supersecret1"},
            headers=headers,
        ).status_code
        == 200
    )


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
    assert stolen is not None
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
    enroll_body = client.post("/api/v1/auth/mfa/enroll", json={"password": "supersecret1"}).json()
    secret = enroll_body["secret"]
    body = client.post(
        "/api/v1/auth/mfa/enable",
        json={"code": _totp(secret, -1), "enrollment_id": enroll_body["enrollment_id"]},
    ).json()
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
    with closing(sqlite3.connect(auth_db)) as conn, conn:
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
    enroll_data = client.post("/api/v1/auth/mfa/enroll", json={"password": "supersecret1"}).json()
    secret = enroll_data["secret"]
    eid = enroll_data["enrollment_id"]
    assert secret
    for _ in range(4):
        assert (
            client.post(
                "/api/v1/auth/mfa/enable", json={"code": "000000", "enrollment_id": eid}
            ).status_code
            == 401
        )
    assert (
        client.post(
            "/api/v1/auth/mfa/enable", json={"code": "000000", "enrollment_id": eid}
        ).status_code
        == 429
    )

    client.post("/api/v1/auth/logout")
    reset_user_store()
    reset_mail_provider(close_store=True)
    c = TestClient(create_app(), base_url="https://testserver")
    _echo_csrf_like_the_app(c)
    _login_verified(c, email="mfa-disable@test.io")
    enroll2 = c.post("/api/v1/auth/mfa/enroll", json={"password": "supersecret1"}).json()
    secret = enroll2["secret"]
    code = _totp(secret, -1)
    assert (
        c.post(
            "/api/v1/auth/mfa/enable",
            json={"code": code, "enrollment_id": enroll2["enrollment_id"]},
        ).status_code
        == 200
    )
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

    disabled = client.post("/api/v1/auth/mfa/disable", json={"code": _totp(secret, 1)})
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False
    assert disabled.json()["token"]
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


def test_repeated_bad_passwords_lock_the_account(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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

    # Password step-up reauthentication uses the same lockout guard.
    monkeypatch.setenv("FLUCTARA_AUTH_RATE_LIMIT_REQUESTS", "100")
    monkeypatch.setenv("FLUCTARA_AUTH_GLOBAL_RATE_LIMIT_REQUESTS", "100")
    step_client = TestClient(create_app(), base_url="https://testserver")
    _echo_csrf_like_the_app(step_client)
    _login_verified(step_client, email="reauth-lock@test.io")
    for _ in range(4):
        denied = step_client.post("/api/v1/auth/mfa/enroll", json={"password": "wrong-password"})
        assert denied.status_code == 401
        assert denied.headers["X-Fluctara-Auth-Error"] == "step_up_failed"
    step_up_locked = step_client.post(
        "/api/v1/auth/mfa/enroll", json={"password": "wrong-password"}
    )
    assert step_up_locked.status_code == 429
    assert int(step_up_locked.headers["Retry-After"]) > 0
    still_locked = step_client.post("/api/v1/auth/mfa/enroll", json={"password": "supersecret1"})
    assert still_locked.status_code == 429
    assert int(still_locked.headers["Retry-After"]) > 0

    # A concurrent email change between password check and identity snapshot fails closed.
    _create_verified_user(email="race-login@test.io")
    store = get_user_store()
    original_snapshot = store.session_identity_snapshot
    monkeypatch.setattr(store, "session_identity_snapshot", lambda _uid: ("moved@test.io", 0))
    changed = step_client.post(
        "/api/v1/auth/login",
        json={"email": "race-login@test.io", "password": "supersecret1"},
    )
    monkeypatch.setattr(store, "session_identity_snapshot", original_snapshot)
    assert (changed.status_code, changed.json()) == (
        401,
        {"detail": "Account identity changed during login"},
    )


def test_logout_without_refresh_cookie_and_logout_all_revokes_other_devices(
    client: TestClient,
) -> None:
    """Logout without a refresh cookie succeeds, and logout-all revokes every device."""
    empty_logout = client.post("/api/v1/auth/logout")
    assert empty_logout.status_code == 200
    assert empty_logout.json() == {"status": "logged_out"}

    _echo_csrf_like_the_app(client)
    _login_verified(client, email="all-devices@test.io")

    second_device = TestClient(create_app(), base_url="https://testserver")
    _login(second_device, email="all-devices@test.io")
    assert REFRESH_COOKIE in second_device.cookies

    revoked = client.post("/api/v1/auth/logout-all")
    assert revoked.status_code == 200
    assert revoked.json() == {"status": "logged_out_all"}
    assert ACCESS_COOKIE not in client.cookies
    assert REFRESH_COOKIE not in client.cookies
    assert second_device.post("/api/v1/auth/refresh").status_code == 401


def test_mfa_enable_disable_and_verify_refuse_missing_prerequisites_and_audit(
    client: TestClient,
    auth_mail_db_paths: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MFA routes refuse missing challenge, missing enrollment and inactive TOTP with audits."""
    monkeypatch.setenv("FLUCTARA_AUTH_RATE_LIMIT_REQUESTS", "100")
    monkeypatch.setenv("FLUCTARA_AUTH_GLOBAL_RATE_LIMIT_REQUESTS", "100")
    del client
    client = TestClient(create_app(), base_url="https://testserver")
    auth_db, _mail_db = auth_mail_db_paths
    no_challenge = client.post("/api/v1/auth/mfa/verify", json={"code": "123456"})
    assert no_challenge.status_code == 401
    assert no_challenge.json()["detail"] == "No or expired MFA challenge"

    client.cookies.set(MFA_COOKIE, "tampered.challenge.token")
    bad_challenge = client.post("/api/v1/auth/mfa/verify", json={"code": "123456"})
    assert bad_challenge.status_code == 401
    assert bad_challenge.json()["detail"] == "No or expired MFA challenge"
    client.cookies.delete(MFA_COOKIE)

    _echo_csrf_like_the_app(client)
    _login_verified(client, email="mfa-prereq@test.io")

    def _failing_drain(*, user_id: str | None = None, limit: int = 10) -> int:
        del user_id, limit
        raise RuntimeError("transient outbox failure")

    with monkeypatch.context() as mp:
        mp.setattr(auth_routes, "drain_auth_security_notice_outbox", _failing_drain)
        assert client.get("/api/v1/auth/me").status_code == 200
        assert client.get("/api/v1/auth/mfa/status").json() == {"enabled": False}

    no_enroll = client.post(
        "/api/v1/auth/mfa/enable", json={"code": "123456", "enrollment_id": "missing"}
    )
    assert no_enroll.status_code == 400
    assert no_enroll.json()["detail"] == "No enrollment in progress"

    no_mfa = client.post("/api/v1/auth/mfa/disable", json={"code": "123456"})
    assert no_mfa.status_code == 400
    assert no_mfa.json()["detail"] == "MFA is not enabled"

    no_regen = client.post(
        "/api/v1/auth/mfa/recovery-codes/regenerate",
        json={"password": "supersecret1", "code": "123456"},
    )
    assert (no_regen.status_code, no_regen.json()) == (400, {"detail": "MFA is not enabled"})

    orig_start = MFAStore.start_enrollment

    def _raced_start(
        self: MFAStore,
        user_id: str,
        secret: str,
        *,
        in_tx_hook: object = None,
    ) -> str:
        del self, user_id, secret, in_tx_hook
        raise ValueError("MFA already enabled")

    monkeypatch.setattr(MFAStore, "start_enrollment", _raced_start)
    raced_enroll = client.post("/api/v1/auth/mfa/enroll", json={"password": "supersecret1"})
    monkeypatch.setattr(MFAStore, "start_enrollment", orig_start)
    assert raced_enroll.status_code == 409

    first_enroll = client.post("/api/v1/auth/mfa/enroll", json={"password": "supersecret1"}).json()
    second_enroll = client.post("/api/v1/auth/mfa/enroll", json={"password": "supersecret1"}).json()
    stale_enable = client.post(
        "/api/v1/auth/mfa/enable",
        json={"code": "123456", "enrollment_id": first_enroll["enrollment_id"]},
    )
    assert (stale_enable.status_code, stale_enable.json()) == (
        409,
        {"detail": "Pending MFA enrollment changed; restart enrollment"},
    )

    orig_confirm = MFAStore.confirm_enrollment

    def _raced_confirm(
        self: MFAStore,
        user_id: str,
        recovery_codes: list[str],
        *,
        expected_enrollment_id: str | None = None,
        rotate_sessions: bool = False,
        in_tx_hook: object = None,
    ) -> int | None:
        del self, user_id, recovery_codes, expected_enrollment_id, rotate_sessions, in_tx_hook
        raise ValueError("enrollment changed")

    monkeypatch.setattr(MFAStore, "confirm_enrollment", _raced_confirm)
    raced_enable = client.post(
        "/api/v1/auth/mfa/enable",
        json={
            "code": _totp(second_enroll["secret"], -1),
            "enrollment_id": second_enroll["enrollment_id"],
        },
    )
    monkeypatch.setattr(MFAStore, "confirm_enrollment", orig_confirm)
    assert raced_enable.status_code == 409

    orig_notice_flow = auth_routes._security_notification_flow

    class _FailingNoticeFlow:
        def queue_mfa_enabled(self, *, user: object, event_id: str) -> None:
            del user, event_id
            raise RuntimeError("mail sink outage")

    monkeypatch.setattr(auth_routes, "_security_notification_flow", _FailingNoticeFlow)
    enabled = client.post(
        "/api/v1/auth/mfa/enable",
        json={
            "code": _totp(second_enroll["secret"], 0),
            "enrollment_id": second_enroll["enrollment_id"],
        },
    )
    monkeypatch.setattr(auth_routes, "_security_notification_flow", orig_notice_flow)
    assert enabled.status_code == 200
    assert enabled.json()["notification_queued"] is False
    assert enabled.json()["security_notice_status"] == "queued"

    already_enrolled = client.post("/api/v1/auth/mfa/enroll", json={"password": "supersecret1"})
    assert already_enrolled.status_code == 409

    bad_recovery = client.post(
        "/api/v1/auth/mfa/enable",
        json={"code": "000000", "enrollment_id": second_enroll["enrollment_id"]},
    )
    assert bad_recovery.status_code == 401

    with monkeypatch.context() as mp:
        mp.setattr(auth_routes, "drain_auth_security_notice_outbox", _failing_drain)
        recovered_first = client.post(
            "/api/v1/auth/mfa/enable",
            json={
                "code": _totp(second_enroll["secret"], 0),
                "enrollment_id": second_enroll["enrollment_id"],
            },
        )
    assert recovered_first.status_code == 200
    assert recovered_first.json()["recovered"] is True
    assert recovered_first.json()["notification_queued"] is True
    assert recovered_first.json()["security_notice_status"] == "sent"

    recovered_again = client.post(
        "/api/v1/auth/mfa/enable",
        json={
            "code": _totp(second_enroll["secret"], 0),
            "enrollment_id": second_enroll["enrollment_id"],
        },
    )
    assert recovered_again.status_code == 200
    assert recovered_again.json()["recovered"] is True
    assert recovered_again.json()["security_notice_status"] == "sent"

    wrong_eid = client.post(
        "/api/v1/auth/mfa/enable",
        json={"code": _totp(second_enroll["secret"], 0), "enrollment_id": "other-enrollment"},
    )
    assert (wrong_eid.status_code, wrong_eid.json()) == (409, {"detail": "MFA is already enabled"})

    bad_regen = client.post(
        "/api/v1/auth/mfa/recovery-codes/regenerate",
        json={"password": "supersecret1", "code": "000000"},
    )
    assert bad_regen.status_code == 401

    later_instant = _TOTP_INSTANT + timedelta(seconds=120)
    monkeypatch.setattr(auth_routes, "_totp_clock", lambda: later_instant)
    orig_regen = MFAStore.regenerate_recovery_codes

    def _raced_regen(
        self: MFAStore,
        user_id: str,
        recovery_codes: list[str],
        *,
        rotate_sessions: bool = False,
        in_tx_hook: object = None,
    ) -> int | None:
        del self, user_id, recovery_codes, rotate_sessions, in_tx_hook
        raise ValueError("MFA not enabled")

    monkeypatch.setattr(MFAStore, "regenerate_recovery_codes", _raced_regen)
    raced_regen = client.post(
        "/api/v1/auth/mfa/recovery-codes/regenerate",
        json={
            "password": "supersecret1",
            "code": pyotp.TOTP(second_enroll["secret"]).at(later_instant - timedelta(seconds=30)),
        },
    )
    monkeypatch.setattr(MFAStore, "regenerate_recovery_codes", orig_regen)
    assert (raced_regen.status_code, raced_regen.json()) == (400, {"detail": "MFA is not enabled"})

    regenerated = client.post(
        "/api/v1/auth/mfa/recovery-codes/regenerate",
        json={
            "password": "supersecret1",
            "code": pyotp.TOTP(second_enroll["secret"]).at(later_instant),
        },
    )
    assert regenerated.status_code == 200
    regen_codes = regenerated.json()["recovery_codes"]
    assert len(regen_codes) == 10
    assert regenerated.json()["security_notice_status"] == "sent"

    client.post("/api/v1/auth/logout")
    challenged = client.post(
        "/api/v1/auth/login",
        json={"email": "mfa-prereq@test.io", "password": "supersecret1"},
    )
    assert challenged.json() == {"mfa_required": True}
    used_mfa_cookie = client.cookies.get(MFA_COOKIE)
    assert used_mfa_cookie is not None
    assert client.post("/api/v1/auth/mfa/verify", json={"code": regen_codes[0]}).status_code == 200

    client.cookies.set(MFA_COOKIE, used_mfa_cookie)
    replayed_challenge = client.post("/api/v1/auth/mfa/verify", json={"code": regen_codes[1]})
    assert (replayed_challenge.status_code, replayed_challenge.json()) == (
        401,
        {"detail": "No or expired MFA challenge"},
    )

    client.cookies.clear()
    assert client.post(
        "/api/v1/auth/login",
        json={"email": "mfa-prereq@test.io", "password": "supersecret1"},
    ).json() == {"mfa_required": True}
    store = get_user_store()
    orig_get_user = store.get_user
    monkeypatch.setattr(store, "get_user", lambda _uid: None)
    missing_after_verify = client.post("/api/v1/auth/mfa/verify", json={"code": regen_codes[2]})
    monkeypatch.setattr(store, "get_user", orig_get_user)
    assert (missing_after_verify.status_code, missing_after_verify.json()) == (
        404,
        {"detail": "User not found"},
    )

    with closing(sqlite3.connect(auth_db)) as conn, conn:
        event_types = [
            row[0]
            for row in conn.execute(
                "SELECT event_type FROM auth_audit_events ORDER BY sequence"
            ).fetchall()
        ]
    assert "mfa_verify_failed" in event_types
    assert "mfa_enable_failed" in event_types
    assert "mfa_disable_failed" in event_types
    assert "mfa_enroll_failed" in event_types
    assert "mfa_recovery_regenerated" in event_types


def test_mfa_challenge_cookie_dies_after_password_reset_epoch_rotation(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pre-reset access tokens and MFA challenges are refused after password reset."""
    secret, _ = _enable_mfa(client)
    pre_reset_access = client.cookies.get(ACCESS_COOKIE)
    assert pre_reset_access is not None
    client.post("/api/v1/auth/logout")
    challenged = client.post(
        "/api/v1/auth/login",
        json={"email": "mfa@test.io", "password": "supersecret1"},
    )
    assert challenged.json() == {"mfa_required": True}
    stale_mfa_cookie = client.cookies.get(MFA_COOKIE)
    assert stale_mfa_cookie is not None

    monkeypatch.setattr(
        "fluctara.platform.email_verification_store.secrets.token_urlsafe",
        lambda _size: "epoch-rotation-reset-token",
    )
    assert (
        client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "mfa@test.io"},
        ).status_code
        == 202
    )
    assert (
        client.post(
            "/api/v1/auth/password-reset/confirm",
            json={
                "email": "mfa@test.io",
                "token": "epoch-rotation-reset-token",
                "password": "newsupersecret2",
            },
        ).status_code
        == 200
    )

    replay = TestClient(create_app(), base_url="https://testserver")
    assert (
        replay.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {pre_reset_access}"},
        ).status_code
        == 401
    )
    replay.cookies.set(MFA_COOKIE, stale_mfa_cookie)
    denied = replay.post("/api/v1/auth/mfa/verify", json={"code": _totp(secret, 0)})
    assert denied.status_code == 401
    assert denied.json()["detail"] == "No or expired MFA challenge"


def test_oversized_request_id_header_is_hashed_in_auth_audit(
    client: TestClient,
    auth_mail_db_paths: tuple[Path, Path],
) -> None:
    """Request IDs longer than 128 characters are stored as a SHA-256 hex digest in auth audits."""
    auth_db, _mail_db = auth_mail_db_paths
    long_rid = "r" * 200
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "missing@test.io", "password": "wrongpassword"},
        headers={"X-Request-ID": long_rid},
    )
    assert response.status_code == 401
    expected_digest = hashlib.sha256(long_rid.encode("utf-8")).hexdigest()
    with closing(sqlite3.connect(auth_db)) as conn, conn:
        stored_rids = [
            row[0] for row in conn.execute("SELECT request_id FROM auth_audit_events").fetchall()
        ]
    assert expected_digest in stored_rids
    assert long_rid not in stored_rids


def test_valid_access_token_for_absent_user_returns_404_on_profile_and_mfa_routes(
    client: TestClient,
) -> None:
    """Profile and MFA endpoints return 404 when a signed access token names no stored account."""
    token = create_token("absent-account", get_auth_secret(), token_type="access")
    headers = {"Authorization": f"Bearer {token}"}

    me = client.get("/api/v1/auth/me", headers=headers)
    prefs = client.patch(
        "/api/v1/auth/preferences",
        json={"preferences": {"theme": "dark"}},
        headers=headers,
    )
    enroll = client.post(
        "/api/v1/auth/mfa/enroll", json={"password": "supersecret1"}, headers=headers
    )
    enable = client.post(
        "/api/v1/auth/mfa/enable",
        json={"code": "123456", "enrollment_id": "missing"},
        headers=headers,
    )
    regen = client.post(
        "/api/v1/auth/mfa/recovery-codes/regenerate",
        json={"password": "supersecret1", "code": "123456"},
        headers=headers,
    )
    disable = client.post("/api/v1/auth/mfa/disable", json={"code": "123456"}, headers=headers)

    for response in (me, prefs, enroll, enable, regen, disable):
        assert response.status_code == 404
        assert response.json()["detail"] == "User not found"
