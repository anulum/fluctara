# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Verified email-change integration tests
"""Public auth/mail journey against isolated persistent SQLite stores."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.api.v1 import billing as billing_routes
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.auth import CSRF_COOKIE
from fluctara.platform.user_store_provider import get_user_store, reset_user_store
from fluctara.server import create_app


@pytest.fixture
def email_change_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, Path, Path]]:
    """Provide real auth, billing and mail files with no external transport."""
    auth_db = tmp_path / "auth.db"
    mail_db = tmp_path / "mail.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    monkeypatch.setenv("FLUCTARA_APP_BASE_URL", "https://app.example.test")
    reset_user_store()
    reset_mail_provider(close_store=True)
    monkeypatch.setattr(billing_routes, "_engine", None)
    client = TestClient(create_app(), base_url="https://testserver")
    yield client, auth_db, mail_db
    reset_user_store()
    reset_mail_provider(close_store=True)


def test_verified_change_suspends_operator_and_revokes_prior_session(
    email_change_client: tuple[TestClient, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Request, mail proof, confirm and new login exercise the public boundary."""
    client, auth_db, mail_db = email_change_client
    user = get_user_store().create_user("old@example.test", "Owner", "good-password")
    approver = get_user_store().create_user("approver@example.test", "Approver", "good-password")
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", f"{user.id},{approver.id}")
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", user.email)
    monkeypatch.setattr(
        "fluctara.platform.email_change_records.secrets.token_urlsafe",
        lambda _size: "known-email-change-proof",
    )
    login = client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": "good-password"}
    )
    assert login.status_code == 200
    old_access = login.json()["token"]
    old_refresh = client.cookies.get("fl_refresh")
    assert old_refresh
    assert client.get("/api/v1/auth/audit/events").status_code == 200
    before_membership = client.get("/api/v1/membership/access")
    assert before_membership.status_code == 200
    assert before_membership.json()["tier"] == "ENTERPRISE"

    url = "/api/v1/auth/email/change/request"
    payload = {"new_email": "NEW@example.test", "password": "good-password"}
    assert client.post(url, json=payload).status_code == 403
    csrf = client.cookies[CSRF_COOKIE]
    requested = client.post(url, json=payload, headers={"X-CSRF-Token": csrf})
    assert requested.status_code == 202
    assert requested.json() == {"status": "confirmation_if_available"}
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        rows = conn.execute(
            "SELECT to_email, template_key, text_body, metadata_json FROM mail_outbox "
            "WHERE user_id = ? AND template_key LIKE 'account.email_change_%' "
            "ORDER BY template_key",
            (user.id,),
        ).fetchall()
    assert len(rows) == 2
    by_key = {row[1]: row for row in rows}
    new_mail = by_key["account.email_change_confirmation"]
    old_notice = by_key["account.email_change_notice"]
    assert new_mail[0] == "new@example.test"
    assert "known-email-change-proof" in new_mail[2]
    assert "known-email-change-proof" not in new_mail[3]
    assert old_notice[0] == "old@example.test"
    assert "known-email-change-proof" not in str(old_notice)

    confirm_url = "/api/v1/auth/email/change/confirm"
    bad = client.post(
        confirm_url,
        json={"new_email": "new@example.test", "token": "wrong-change-proof"},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad.status_code == 400
    with client.websocket_connect(f"/ws/evs?token={old_access}") as socket:
        socket.send_json({"action": "unknown"})
        assert socket.receive_json()["type"] == "error"
        confirmed = client.post(
            confirm_url,
            json={"new_email": "new@example.test", "token": "known-email-change-proof"},
            headers={"X-CSRF-Token": csrf},
        )
        socket.send_json({"action": "unknown"})
        with pytest.raises(WebSocketDisconnect) as disconnected:
            socket.receive_json()
        assert disconnected.value.code == 1008
    assert confirmed.status_code == 200
    assert confirmed.json() == {
        "email_changed": True,
        "grant_suspended": True,
        "operator_suspended": True,
    }
    stale_access = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_access}"})
    assert stale_access.status_code == 401
    with (
        pytest.raises(WebSocketDisconnect) as denied_socket,
        client.websocket_connect(f"/ws/evs?token={old_access}"),
    ):
        pass
    assert denied_socket.value.code == 1008
    client.cookies.set("fl_refresh", old_refresh)
    stale_refresh = client.post("/api/v1/auth/refresh")
    assert stale_refresh.status_code == 401

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "new@example.test", "password": "good-password"},
    )
    assert login.status_code == 200
    assert client.get("/api/v1/auth/audit/events").status_code == 403
    held_membership = client.get("/api/v1/membership/access")
    assert held_membership.status_code in {200, 503}
    if held_membership.status_code == 200:
        assert held_membership.json()["tier"] != "ENTERPRISE"
    self_headers = {"X-CSRF-Token": client.cookies[CSRF_COOKIE]}
    for path in ("approve-role", "approve-grant"):
        refused = client.post(
            f"/api/v1/auth/email/change/{path}",
            json={"target_user_id": user.id},
            headers=self_headers,
        )
        assert refused.status_code == 403

    operator_client = TestClient(create_app(), base_url="https://testserver")
    operator_login = operator_client.post(
        "/api/v1/auth/login",
        json={"email": approver.email, "password": "good-password"},
    )
    assert operator_login.status_code == 200
    operator_headers = {"X-CSRF-Token": operator_client.cookies[CSRF_COOKIE]}
    grant_while_configured = operator_client.post(
        "/api/v1/auth/email/change/approve-grant",
        json={"target_user_id": user.id},
        headers=operator_headers,
    )
    assert grant_while_configured.status_code == 409
    role_approval = operator_client.post(
        "/api/v1/auth/email/change/approve-role",
        json={"target_user_id": user.id},
        headers=operator_headers,
    )
    assert role_approval.status_code == 200
    assert client.get("/api/v1/auth/audit/events").status_code == 200
    monkeypatch.delenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS")
    grant_approval = operator_client.post(
        "/api/v1/auth/email/change/approve-grant",
        json={"target_user_id": user.id},
        headers=operator_headers,
    )
    assert grant_approval.status_code == 200
    after_membership = client.get("/api/v1/membership/access")
    assert after_membership.status_code == 200
    assert after_membership.json()["tier"] == "ENTERPRISE"
    assert billing_routes._get_engine()._store.get_grant(user.email) is None
    assert billing_routes._get_engine()._store.get_grant("new@example.test") is not None
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", user.email)
    restarted = SubscriptionBilling()
    assert restarted._store.get_grant(user.email) is None
    assert restarted._store.get_grant("new@example.test") is not None
    with closing(sqlite3.connect(auth_db)) as conn, conn:
        assert conn.execute(
            "SELECT security_epoch, operator_suspended, grant_suspended FROM users WHERE id = ?",
            (user.id,),
        ).fetchone() == (1, 0, 0)


def test_unprivileged_account_can_clear_both_holds_without_invented_grant(
    email_change_client: tuple[TestClient, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Independent approval works for an ordinary account with no old grant or role."""
    client, _, _ = email_change_client
    user = get_user_store().create_user("ordinary@example.test", "Member", "good-password")
    approver = get_user_store().create_user("approver@example.test", "Operator", "good-password")
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", approver.id)
    monkeypatch.setattr(
        "fluctara.platform.email_change_records.secrets.token_urlsafe",
        lambda _size: "ordinary-email-change-proof",
    )
    assert (
        client.post(
            "/api/v1/auth/login", json={"email": user.email, "password": "good-password"}
        ).status_code
        == 200
    )
    csrf = {"X-CSRF-Token": client.cookies[CSRF_COOKIE]}
    assert (
        client.post(
            "/api/v1/auth/email/change/request",
            json={"new_email": "changed@example.test", "password": "good-password"},
            headers=csrf,
        ).status_code
        == 202
    )
    assert (
        client.post(
            "/api/v1/auth/email/change/confirm",
            json={"new_email": "changed@example.test", "token": "ordinary-email-change-proof"},
            headers=csrf,
        ).status_code
        == 200
    )

    operator_client = TestClient(create_app(), base_url="https://testserver")
    assert (
        operator_client.post(
            "/api/v1/auth/login", json={"email": approver.email, "password": "good-password"}
        ).status_code
        == 200
    )
    approval_headers = {"X-CSRF-Token": operator_client.cookies[CSRF_COOKIE]}
    role = operator_client.post(
        "/api/v1/auth/email/change/approve-role",
        json={"target_user_id": user.id},
        headers=approval_headers,
    )
    assert role.status_code == 200
    assert role.json() == {"operator_approved": True, "operator_reinstated": False}
    grant = operator_client.post(
        "/api/v1/auth/email/change/approve-grant",
        json={"target_user_id": user.id},
        headers=approval_headers,
    )
    assert grant.status_code == 200
    assert grant.json() == {"grant_approved": True, "grant_transferred": False}
    assert not get_user_store().has_operator_suspension(user.id)
    assert not get_user_store().has_grant_suspension(user.id)
    monkeypatch.setattr(
        "fluctara.platform.email_change_records.secrets.token_urlsafe",
        lambda _size: "second-ordinary-email-change-proof",
    )
    assert get_user_store().request_email_change(user.id, "again@example.test") is not None


def test_email_change_request_refuses_bad_proof_and_hides_occupied_address(
    email_change_client: tuple[TestClient, Path, Path],
) -> None:
    """The public route requires an account proof but never enumerates a destination."""
    client, _, mail_db = email_change_client
    owner = get_user_store().create_user("owner@example.test", "Owner", "valid-password")
    get_user_store().create_user("taken@example.test", "Other", "valid-password")
    route = "/api/v1/auth/email/change/request"
    assert (
        client.post(
            route, json={"new_email": "new@example.test", "password": "valid-password"}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/login", json={"email": owner.email, "password": "valid-password"}
        ).status_code
        == 200
    )
    headers = {"X-CSRF-Token": client.cookies[CSRF_COOKIE]}
    assert (
        client.post(
            route,
            json={"new_email": "new@example.test", "password": "wrong-password"},
            headers=headers,
        ).status_code
        == 401
    )
    assert (
        client.post(
            route,
            json={"new_email": "not-an-address", "password": "valid-password"},
            headers=headers,
        ).status_code
        == 400
    )
    occupied = client.post(
        route,
        json={"new_email": "taken@example.test", "password": "valid-password"},
        headers=headers,
    )
    assert occupied.status_code == 202
    assert occupied.json() == {"status": "confirmation_if_available"}
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        assert conn.execute(
            "SELECT count(*) FROM mail_outbox WHERE template_key LIKE 'account.email_change_%'"
        ).fetchone() == (0,)


def test_email_change_shares_the_authentication_rate_budget(
    email_change_client: tuple[TestClient, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The password-checking request cannot bypass the auth abuse budget."""
    get_user_store().create_user("owner@example.test", "Owner", "valid-password")
    monkeypatch.setenv("FLUCTARA_AUTH_RATE_LIMIT_REQUESTS", "2")
    client = TestClient(create_app(), base_url="https://testserver")
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "owner@example.test", "password": "valid-password"},
        ).status_code
        == 200
    )
    route = "/api/v1/auth/email/change/request"
    payload = {"new_email": "other@example.test", "password": "wrong-password"}
    headers = {"X-CSRF-Token": client.cookies[CSRF_COOKIE]}
    assert client.post(route, json=payload, headers=headers).status_code == 401
    assert client.post(route, json=payload, headers=headers).status_code == 429
