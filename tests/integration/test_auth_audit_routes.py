# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Authentication audit route integration tests
"""Real FastAPI, authentication, operator-query, and SQLite audit boundaries."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pyotp
import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import auth as auth_routes
from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.account_recovery_service import PASSWORD_RESET_PURPOSE
from fluctara.platform.auth import REFRESH_COOKIE
from fluctara.platform.user_store_provider import (
    get_email_verification_store,
    get_mfa_store,
    get_user_store,
    reset_user_store,
)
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
def audit_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[TestClient, Path]]:
    """Run auth routes against isolated, real file-backed auth and mail stores."""
    auth_db = tmp_path / "security" / "auth.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail" / "mail.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "audit-route-integration-secret-32-bytes")
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    monkeypatch.delenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", raising=False)
    monkeypatch.delenv("FLUCTARA_OPERATOR_USERS", raising=False)
    reset_user_store()
    reset_mail_provider(close_store=True)
    client = TestClient(
        create_app(),
        base_url="https://testserver",
        raise_server_exceptions=False,
    )
    yield client, auth_db
    reset_user_store()
    reset_mail_provider(close_store=True)


def _create_verified_user(email: str = "audit@example.test") -> str:
    user = get_user_store().create_user(
        email,
        "Audit User",
        "old-password-1",
        email_verified=True,
    )
    return user.id


def _login(
    client: TestClient,
    *,
    email: str = "audit@example.test",
    password: str = "old-password-1",
    user_agent: str = "AuditBrowser/1.0",
    request_id: str = "audit-login-1",
) -> dict[str, Any]:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
        headers={"User-Agent": user_agent, "X-Request-ID": request_id},
    )
    assert response.status_code == 200
    return cast(dict[str, Any], response.json())


def _query(
    client: TestClient,
    token: str,
    **params: str | int,
) -> dict[str, Any]:
    response = client.get(
        "/api/v1/auth/audit/events",
        params=params,
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    return cast(dict[str, Any], response.json())


def _audit_rows(db_path: Path) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(db_path)) as conn, conn:
        return conn.execute(
            """
            SELECT event_type, outcome, user_id, subject_hash, client_hash,
                   request_id, metadata_json, previous_mac, event_mac
            FROM auth_audit_events
            ORDER BY sequence
            """
        ).fetchall()


def _reject_audit_event(db_path: Path, event_type: str) -> None:
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            f"""
            CREATE TRIGGER reject_selected_audit
            BEFORE INSERT ON auth_audit_events
            WHEN NEW.event_type = '{event_type}'
            BEGIN
                SELECT RAISE(ABORT, 'forced selective audit outage');
            END
            """
        )
        conn.commit()


def test_login_audit_is_persistent_private_and_operator_queryable(
    audit_client: tuple[TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, auth_db = audit_client
    user_id = _create_verified_user()
    failed = client.post(
        "/api/v1/auth/login",
        json={"email": "Audit@Example.Test", "password": "wrong-password"},
        headers={"User-Agent": "AuditBrowser/1.0", "X-Request-ID": "audit-failure-1"},
    )
    assert failed.status_code == 401
    login = _login(client)
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", user_id)

    body = _query(client, login["token"])

    assert body["integrity"]["valid"] is True
    assert body["integrity"]["verified_events"] == 3
    assert body["integrity"]["first_invalid_sequence"] is None
    assert body["integrity"]["head_sequence"] == body["events"][0]["sequence"]
    assert body["integrity"]["head_event_mac"] == body["events"][0]["event_mac"]
    assert [event["event_type"] for event in body["events"]] == [
        "login_succeeded",
        "new_client_fingerprint",
        "login_failed",
    ]
    assert body["events"][0]["metadata"] == {
        "first_seen_client": True,
        "mfa_satisfied": False,
    }
    rows = _audit_rows(auth_db)
    assert rows[0][5] == "audit-failure-1"
    audit_only = repr(rows)
    for forbidden in (
        "audit@example.test",
        "Audit@Example.Test",
        "AuditBrowser/1.0",
        "wrong-password",
        login["token"],
    ):
        assert forbidden not in audit_only


def test_new_client_detection_correlates_real_login_request_context(
    audit_client: tuple[TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _auth_db = audit_client
    user_id = _create_verified_user()
    first = _login(client, user_agent="Browser/A", request_id="login-a1")
    _login(client, user_agent="Browser/A", request_id="login-a2")
    changed = _login(client, user_agent="Browser/B", request_id="login-b1")
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", user_id)

    clients = _query(
        client,
        changed["token"],
        event_type="new_client_fingerprint",
        limit=10,
    )["events"]
    logins = _query(client, first["token"], event_type="login_succeeded", limit=10)["events"]

    assert len(clients) == 2
    assert [event["metadata"]["first_seen_client"] for event in logins] == [
        True,
        False,
        True,
    ]
    assert len({event["client_hash"] for event in clients}) == 2


def test_audit_query_requires_operator_and_fails_closed_on_tamper(
    audit_client: tuple[TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, auth_db = audit_client
    user_id = _create_verified_user()
    token = _login(client)["token"]

    denied = client.get(
        "/api/v1/auth/audit/events",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert denied.status_code == 403
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", user_id)
    with closing(sqlite3.connect(auth_db)) as conn, conn:
        conn.execute(
            "UPDATE auth_audit_events SET metadata_json = '{\"first_seen_client\":false}' "
            "WHERE event_type = 'login_succeeded'"
        )
        conn.commit()

    body = _query(client, token)

    assert body["events"] == []
    assert body["integrity"]["valid"] is False
    assert body["integrity"]["first_invalid_sequence"] is not None


def test_mfa_lifecycle_and_completed_login_are_audited_through_real_routes(
    audit_client: tuple[TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _auth_db = audit_client
    user_id = _create_verified_user("mfa-audit@example.test")
    login = _login(client, email="mfa-audit@example.test")
    enrolled = client.post(
        "/api/v1/auth/mfa/enroll",
        json={"password": "old-password-1"},
        headers={"Authorization": f"Bearer {login['token']}"},
    )
    assert enrolled.status_code == 200
    secret = enrolled.json()["secret"]
    eid = enrolled.json()["enrollment_id"]
    enabled = client.post(
        "/api/v1/auth/mfa/enable",
        json={"code": _totp(secret, -1), "enrollment_id": eid},
        headers={"Authorization": f"Bearer {login['token']}"},
    )
    assert enabled.status_code == 200
    client.post("/api/v1/auth/logout")
    challenged = client.post(
        "/api/v1/auth/login",
        json={"email": "mfa-audit@example.test", "password": "old-password-1"},
    )
    assert challenged.json() == {"mfa_required": True}
    verified = client.post(
        "/api/v1/auth/mfa/verify",
        json={"code": _totp(secret, 0)},
    )
    assert verified.status_code == 200
    disabled = client.post(
        "/api/v1/auth/mfa/disable",
        json={"code": _totp(secret, 1)},
        headers={"Authorization": f"Bearer {verified.json()['token']}"},
    )
    assert disabled.status_code == 200
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", user_id)

    events = _query(client, disabled.json()["token"])["events"]
    event_types = [event["event_type"] for event in events]

    for expected in (
        "mfa_enrollment_started",
        "mfa_enabled",
        "login_mfa_challenged",
        "mfa_verified",
        "mfa_disabled",
    ):
        assert expected in event_types
    mfa_login = next(
        event
        for event in events
        if event["event_type"] == "login_succeeded" and event["metadata"]["mfa_satisfied"]
    )
    assert mfa_login["outcome"] == "success"


def test_password_reset_success_failure_and_request_use_the_real_audit_store(
    audit_client: tuple[TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, auth_db = audit_client
    user_id = _create_verified_user("reset-audit@example.test")
    issued = get_email_verification_store().issue(
        user_id=user_id,
        email="reset-audit@example.test",
        purpose=PASSWORD_RESET_PURPOSE,
    )

    requested = client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "unknown@example.test"},
    )
    confirmed = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={
            "email": "reset-audit@example.test",
            "token": issued.raw_token,
            "password": "new-password-2",
        },
    )
    replay = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={
            "email": "reset-audit@example.test",
            "token": issued.raw_token,
            "password": "new-password-3",
        },
    )
    assert requested.status_code == 202
    assert confirmed.status_code == 200
    assert replay.status_code == 400
    login = _login(
        client,
        email="reset-audit@example.test",
        password="new-password-2",
    )
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", user_id)

    events = _query(client, login["token"])["events"]
    event_types = [event["event_type"] for event in events]

    assert "password_reset_requested" in event_types
    assert "password_reset_succeeded" in event_types
    assert "password_reset_failed" in event_types
    audit_rows = repr(_audit_rows(auth_db))
    assert issued.raw_token not in audit_rows
    assert "new-password-2" not in audit_rows
    assert "new-password-3" not in audit_rows


def test_password_reset_audit_outage_cannot_leave_refresh_sessions_active(
    audit_client: tuple[TestClient, Path],
    tmp_path: Path,
) -> None:
    client, auth_db = audit_client
    user_id = _create_verified_user("reset-outage@example.test")
    _login(client, email="reset-outage@example.test")
    refresh_token = client.cookies.get(REFRESH_COOKIE)
    assert refresh_token is not None
    issued = get_email_verification_store().issue(
        user_id=user_id,
        email="reset-outage@example.test",
        purpose=PASSWORD_RESET_PURPOSE,
    )
    _reject_audit_event(auth_db, "password_reset_succeeded")

    failed = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={
            "email": "reset-outage@example.test",
            "token": issued.raw_token,
            "password": "new-password-2",
        },
    )

    assert failed.status_code == 500
    assert get_user_store().verify_password("reset-outage@example.test", "old-password-1") is None
    assert (
        get_user_store().verify_password("reset-outage@example.test", "new-password-2") is not None
    )
    replay = TestClient(client.app, base_url="https://testserver")
    replay.cookies.set(REFRESH_COOKIE, refresh_token)
    assert replay.post("/api/v1/auth/refresh").status_code == 401
    with closing(sqlite3.connect(tmp_path / "mail" / "mail.db")) as conn, conn:
        notices = conn.execute(
            "SELECT template_key FROM mail_outbox WHERE user_id = ? ORDER BY rowid",
            (user_id,),
        ).fetchall()
    assert ("security.password_changed",) in notices


def test_mfa_enrollment_audit_outage_leaves_no_pending_secret(
    audit_client: tuple[TestClient, Path],
) -> None:
    client, auth_db = audit_client
    user_id = _create_verified_user("enroll-outage@example.test")
    login = _login(client, email="enroll-outage@example.test")
    _reject_audit_event(auth_db, "mfa_enrollment_started")

    failed = client.post(
        "/api/v1/auth/mfa/enroll",
        json={"password": "old-password-1"},
        headers={"Authorization": f"Bearer {login['token']}"},
    )

    assert failed.status_code == 500
    assert get_mfa_store().pending_secret(user_id) is None
    assert get_mfa_store().is_enabled(user_id) is False


def test_mfa_enable_audit_outage_preserves_pending_disabled_state(
    audit_client: tuple[TestClient, Path],
) -> None:
    client, auth_db = audit_client
    user_id = _create_verified_user("enable-outage@example.test")
    login = _login(client, email="enable-outage@example.test")
    enrolled = client.post(
        "/api/v1/auth/mfa/enroll",
        json={"password": "old-password-1"},
        headers={"Authorization": f"Bearer {login['token']}"},
    )
    secret = enrolled.json()["secret"]
    eid = enrolled.json()["enrollment_id"]
    _reject_audit_event(auth_db, "mfa_enabled")

    failed = client.post(
        "/api/v1/auth/mfa/enable",
        json={"code": _totp(secret, -1), "enrollment_id": eid},
        headers={"Authorization": f"Bearer {login['token']}"},
    )

    assert failed.status_code == 500
    assert get_mfa_store().is_enabled(user_id) is False
    assert get_mfa_store().pending_secret(user_id) == secret


def test_mfa_disable_audit_outage_preserves_enabled_state(
    audit_client: tuple[TestClient, Path],
) -> None:
    client, auth_db = audit_client
    user_id = _create_verified_user("disable-outage@example.test")
    login = _login(client, email="disable-outage@example.test")
    enrolled = client.post(
        "/api/v1/auth/mfa/enroll",
        json={"password": "old-password-1"},
        headers={"Authorization": f"Bearer {login['token']}"},
    )
    secret = enrolled.json()["secret"]
    eid = enrolled.json()["enrollment_id"]
    enabled = client.post(
        "/api/v1/auth/mfa/enable",
        json={"code": _totp(secret, -1), "enrollment_id": eid},
        headers={"Authorization": f"Bearer {login['token']}"},
    )
    assert enabled.status_code == 200
    _reject_audit_event(auth_db, "mfa_disabled")

    failed = client.post(
        "/api/v1/auth/mfa/disable",
        json={"code": _totp(secret, 1)},
        headers={"Authorization": f"Bearer {enabled.json()['token']}"},
    )

    assert failed.status_code == 500
    assert get_mfa_store().is_enabled(user_id) is True
    assert get_mfa_store().active_secret(user_id) == secret


def test_audit_query_refusals_name_the_rule_without_echoing_input(
    audit_client: tuple[TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A malformed event type is refused with the rule, not a repr of the input."""
    client, _ = audit_client
    user_id = _create_verified_user()
    token = _login(client)["token"]
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", user_id)

    refused = client.get(
        "/api/v1/auth/audit/events",
        params={"event_type": "Login-Succeeded'"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert (refused.status_code, refused.json()) == (
        400,
        {
            "detail": "invalid auth audit event type: it must be 3 to 64 lowercase letters, "
            "digits or underscores, starting with a letter"
        },
    )
