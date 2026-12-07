# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operator grant authority tests
"""Exercise product-grant lifecycle through HTTP and persistent SQLite files."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from fluctara.api.v1 import billing as billing_routes
from fluctara.billing.grant_authority_store import GrantAction, GrantAuthorityStore
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.platform.auth import CSRF_COOKIE, create_token
from fluctara.platform.user_store_provider import get_user_store, reset_user_store
from fluctara.server import _AUTH_SECRET, create_app

API = "/api/v1/operations/grants"


@pytest.fixture
def grant_clients(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, TestClient, str, str]]:
    """Provide independent operator and target sessions on real auth/billing files."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.delenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", raising=False)
    monkeypatch.delenv("FLUCTARA_BILLING_GRANTED_ACCESS", raising=False)
    reset_user_store()
    monkeypatch.setattr(billing_routes, "_engine", None)
    users = get_user_store()
    operator = users.create_user("operator@example.test", "Operator", "good-password")
    target = users.create_user("target@example.test", "Target", "good-password")
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", operator.id)
    operator_client = TestClient(create_app(), base_url="https://testserver")
    target_client = TestClient(create_app(), base_url="https://testserver")
    assert (
        operator_client.post(
            "/api/v1/auth/login", json={"email": operator.email, "password": "good-password"}
        ).status_code
        == 200
    )
    assert (
        target_client.post(
            "/api/v1/auth/login", json={"email": target.email, "password": "good-password"}
        ).status_code
        == 200
    )
    try:
        yield operator_client, target_client, operator.id, target.id
    finally:
        operator_client.close()
        target_client.close()
        reset_user_store()
        monkeypatch.setattr(billing_routes, "_engine", None)


def _intent(
    target_user_id: str, action: str, *, tier: str | None = "ENTERPRISE"
) -> dict[str, str | None]:
    """Build one bounded owner-grant request with explicit action semantics."""
    return {
        "target_user_id": target_user_id,
        "action": action,
        "tier": tier,
        "reason": "owner lifetime access",
    }


def _preview(client: TestClient, payload: dict[str, str | None]) -> dict[str, object]:
    """Fetch a preview using the cookie session's CSRF proof."""
    result = client.post(
        f"{API}/preview",
        json=payload,
        headers={"X-CSRF-Token": client.cookies[CSRF_COOKIE]},
    )
    assert result.status_code == 200, result.text
    return cast(dict[str, object], result.json())


def _apply(
    client: TestClient,
    payload: dict[str, str | None],
    preview: dict[str, object],
    operation_id: str,
) -> Response:
    """Submit exactly one preview-bound HTTP mutation."""
    return client.post(
        f"{API}/apply",
        json={
            **payload,
            "preview_sha256": preview["preview_sha256"],
            "operation_id": operation_id,
        },
        headers={"X-CSRF-Token": client.cookies[CSRF_COOKIE]},
    )


def test_apply_replay_restart_revoke_and_role_isolation(
    grant_clients: tuple[TestClient, TestClient, str, str],
) -> None:
    """Lifetime rights persist and revoke without ever conferring operator access."""
    operator, target, _, target_id = grant_clients
    payload = _intent(target_id, "apply")
    assert target.get("/api/v1/membership/access").json()["tier"] == "FREE"
    assert target.post(f"{API}/preview", json=payload).status_code == 403
    assert operator.post(f"{API}/preview", json=payload).status_code == 403
    preview = _preview(operator, payload)
    receipt = _apply(operator, payload, preview, "grant-owner-operation-0001")
    assert receipt.status_code == 200
    assert receipt.json()["grant_active"] is True
    assert receipt.json()["tier"] == "ENTERPRISE"
    assert "target@example.test" not in receipt.text
    assert target.get("/api/v1/membership/access").json()["tier"] == "ENTERPRISE"
    assert target.get("/api/v1/operations/dashboard").status_code == 403
    assert _apply(operator, payload, preview, "grant-owner-operation-0001").json()["replayed"]
    assert _preview(operator, payload)["current_tier"] == "ENTERPRISE"

    previous = billing_routes._get_engine()
    previous._store.close()
    billing_routes._engine = SubscriptionBilling()
    assert target.get("/api/v1/membership/access").json()["tier"] == "ENTERPRISE"
    readback = operator.get(f"{API}/actions/grant-owner-operation-0001")
    assert readback.status_code == 200
    assert readback.json()["grant_active"] is True

    revoke = _intent(target_id, "revoke", tier=None)
    revoke_preview = _preview(operator, revoke)
    revoked = _apply(operator, revoke, revoke_preview, "grant-owner-operation-0002")
    assert revoked.status_code == 200
    assert revoked.json()["grant_active"] is False
    billing_routes._get_engine()._store.close()
    billing_routes._engine = SubscriptionBilling()
    assert target.get("/api/v1/membership/access").json()["tier"] == "FREE"
    assert operator.get(f"{API}/actions/grant-owner-operation-0001").json()["grant_active"] is False
    assert _apply(operator, payload, preview, "grant-owner-operation-0001").json()["replayed"]
    assert target.get("/api/v1/membership/access").json()["tier"] == "FREE"


def test_conflicts_and_verified_identity_guard(
    grant_clients: tuple[TestClient, TestClient, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject stale previews, self-escalation, config-backed revoke and unverified targets."""
    operator, _, operator_id, target_id = grant_clients
    assert (
        operator.post(
            f"{API}/preview",
            json=_intent(operator_id, "apply"),
            headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
        ).status_code
        == 403
    )
    payload = _intent(target_id, "apply")
    preview = _preview(operator, payload)
    changed = {**payload, "tier": "PRO"}
    stale = _apply(operator, changed, preview, "grant-owner-operation-0003")
    assert (stale.status_code, stale.json()) == (409, {"detail": "Grant preview is stale"})
    assert _apply(operator, payload, preview, "grant-owner-operation-0003").status_code == 200
    rebound = _apply(operator, changed, preview, "grant-owner-operation-0003")
    assert (rebound.status_code, rebound.json()) == (
        409,
        {"detail": "Operation ID is already bound to another action"},
    )
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "target@example.test")
    assert (
        operator.post(
            f"{API}/preview",
            json=_intent(target_id, "revoke", tier=None),
            headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
        ).status_code
        == 409
    )
    unverified = get_user_store().create_user(
        "unverified@example.test", "Unverified", "good-password", email_verified=False
    )
    assert (
        operator.post(
            f"{API}/preview",
            json=_intent(unverified.id, "apply"),
            headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
        ).status_code
        == 409
    )
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", f"{operator_id},{unverified.id}")
    unverified_operator = TestClient(create_app(), base_url="https://testserver")
    unverified_operator.headers["Authorization"] = (
        f"Bearer {create_token(unverified.id, _AUTH_SECRET)}"
    )
    assert (
        unverified_operator.post(f"{API}/preview", json=_intent(target_id, "apply")).status_code
        == 403
    )
    unverified_operator.close()
    blank_email_user = get_user_store().create_user(
        "blank-email@example.test", "Blank Email", "good-password"
    )
    conn = get_user_store()._get_conn()
    conn.execute("UPDATE users SET email = '   ' WHERE id = ?", (blank_email_user.id,))
    conn.commit()
    no_canonical = operator.post(
        f"{API}/preview",
        json=_intent(blank_email_user.id, "apply"),
        headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
    )
    assert (no_canonical.status_code, no_canonical.json()) == (
        409,
        {"detail": "Target account has no canonical email"},
    )


def test_stale_preview_config_retirement_and_reseed_guard(
    grant_clients: tuple[TestClient, TestClient, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A revoked configured grant stays absent after a restart and stale source restore."""
    operator, target, _, target_id = grant_clients
    payload = _intent(target_id, "apply")
    preview = _preview(operator, payload)
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "target@example.test")
    configured = _apply(operator, payload, preview, "grant-owner-operation-0004")
    assert (configured.status_code, configured.json()) == (
        409,
        {"detail": "Configured grant terms conflict with the requested grant"},
    )
    monkeypatch.delenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS")
    assert _apply(operator, payload, preview, "grant-owner-operation-0004").status_code == 200
    assert operator.get(f"{API}/actions/unknown-operation-0000").status_code == 404

    revoke = _intent(target_id, "revoke", tier=None)
    revoke_preview = _preview(operator, revoke)
    assert _apply(operator, revoke, revoke_preview, "grant-owner-operation-0005").status_code == 200
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "target@example.test")
    billing_routes._get_engine()._store.close()
    billing_routes._engine = SubscriptionBilling()
    assert target.get("/api/v1/membership/access").json()["tier"] == "FREE"
    assert billing_routes._get_engine()._store.get_grant("target@example.test") is None
    assert operator.get(f"{API}/actions/grant-owner-operation-0005").json()["grant_active"] is False
    assert _apply(operator, payload, preview, "grant-owner-operation-0007").status_code == 409


def test_identity_and_existing_term_conflicts(
    grant_clients: tuple[TestClient, TestClient, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A preview cannot overwrite different terms or an existing binding."""
    operator, _, _, target_id = grant_clients
    payload = _intent(target_id, "apply")
    preview = _preview(operator, payload)
    assert _apply(operator, payload, preview, "grant-owner-operation-0006").status_code == 200
    changed = _intent(target_id, "apply", tier="PRO")
    assert (
        operator.post(
            f"{API}/preview",
            json=changed,
            headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
        ).status_code
        == 409
    )
    assert (
        operator.post(
            f"{API}/preview",
            json={**payload, "reason": "bad\nreason"},
            headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
        ).status_code
        == 422
    )
    assert (
        operator.post(
            f"{API}/preview",
            json={**payload, "tier": None},
            headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
        ).status_code
        == 422
    )
    monkeypatch.setenv(
        "FLUCTARA_BILLING_GRANTED_ACCESS",
        '{"target@example.test":{"tier":"PRO","reason":"different"}}',
    )
    assert (
        operator.post(
            f"{API}/preview",
            json=payload,
            headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
        ).status_code
        == 409
    )


def test_account_bound_grant_survives_approved_email_transfer(
    grant_clients: tuple[TestClient, TestClient, str, str],
) -> None:
    """Identity change holds access; independent approval moves the exact binding."""
    operator, target, _, target_id = grant_clients
    payload = _intent(target_id, "apply")
    preview = _preview(operator, payload)
    assert _apply(operator, payload, preview, "grant-owner-operation-0008").status_code == 200
    users = get_user_store()
    issued = users.request_email_change(target_id, "new-target@example.test")
    assert issued is not None
    assert users.confirm_email_change(target_id, issued.new_email, issued.token) is not None
    assert operator.get(f"{API}/actions/grant-owner-operation-0008").json()["grant_active"] is False
    assert (
        operator.post(
            f"{API}/preview",
            json=_intent(target_id, "apply"),
            headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
        ).status_code
        == 409
    )
    approved = operator.post(
        "/api/v1/auth/email/change/approve-grant",
        json={"target_user_id": target_id},
        headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["grant_transferred"] is True
    moved = billing_routes._get_engine()._store.get_bound_grant("new-target@example.test")
    assert moved is not None
    assert moved["bound_user_id"] == target_id
    assert billing_routes._get_engine()._store.get_grant("target@example.test") is None
    assert (
        target.post(
            "/api/v1/auth/login",
            json={"email": "new-target@example.test", "password": "good-password"},
        ).status_code
        == 200
    )
    assert target.get("/api/v1/membership/access").json()["tier"] == "ENTERPRISE"


def test_preview_refuses_retired_or_other_account_bound_address(
    grant_clients: tuple[TestClient, TestClient, str, str],
) -> None:
    """Even a verified target cannot seize a previously bound or retired address."""
    operator, _, _, target_id = grant_clients
    headers = {"X-CSRF-Token": operator.cookies[CSRF_COOKIE]}
    assert (
        operator.post(
            f"{API}/preview", json=_intent(target_id, "revoke"), headers=headers
        ).status_code
        == 422
    )
    assert operator.get(f"{API}/actions/short").status_code == 404
    billing = billing_routes._get_engine()._store
    bound = GrantAuthorityStore(billing)
    bound.apply(
        GrantAction(
            operation_id="grant-other-operation-0001",
            action="apply",
            target_user_id="other-account",
            email="target@example.test",
            tier="ENTERPRISE",
            reason="owner lifetime access",
            operator_user_id="independent-operator",
            preview_sha256="b" * 64,
        )
    )
    assert (
        operator.post(
            f"{API}/preview", json=_intent(target_id, "apply"), headers=headers
        ).status_code
        == 409
    )
    assert billing.transfer_grant("target@example.test", "moved@example.test", "identity-change-2")
    assert (
        operator.post(
            f"{API}/preview", json=_intent(target_id, "apply"), headers=headers
        ).status_code
        == 409
    )


def test_concurrent_identity_change_after_commit_has_recoverable_receipt(
    grant_clients: tuple[TestClient, TestClient, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cross-database identity race fails closed while retaining its billing receipt."""
    operator, _, _, target_id = grant_clients
    payload = _intent(target_id, "apply")
    preview = _preview(operator, payload)
    issued = get_user_store().request_email_change(target_id, "raced@example.test")
    assert issued is not None
    original = GrantAuthorityStore.apply

    def race(store: GrantAuthorityStore, action: GrantAction) -> tuple[dict[str, object], bool]:
        """Complete the valid identity transition immediately after billing commit."""
        receipt, replayed = original(store, action)
        assert get_user_store().confirm_email_change(target_id, issued.new_email, issued.token)
        return receipt, replayed

    monkeypatch.setattr(GrantAuthorityStore, "apply", race)
    applied = _apply(operator, payload, preview, "grant-race-operation-0001")
    assert applied.status_code == 409
    readback = operator.get(f"{API}/actions/grant-race-operation-0001")
    assert readback.status_code == 200
    assert readback.json()["grant_active"] is False
    assert billing_routes._get_engine()._store.get_bound_grant("target@example.test") is not None

    monkeypatch.setattr(GrantAuthorityStore, "apply", original)
    second_target = get_user_store().create_user(
        "revoke-race@example.test", "Revoke Race", "good-password"
    )
    apply_second = _intent(second_target.id, "apply")
    assert (
        _apply(
            operator, apply_second, _preview(operator, apply_second), "grant-race-operation-0002"
        ).status_code
        == 200
    )
    revoke_second = _intent(second_target.id, "revoke", tier=None)
    revoke_preview = _preview(operator, revoke_second)

    def revoke_then_reapply(
        store: GrantAuthorityStore, action: GrantAction
    ) -> tuple[dict[str, object], bool]:
        """Re-apply a concurrent grant immediately after revocation commits."""
        receipt, replayed = original(store, action)
        original(
            store,
            GrantAction(
                operation_id="grant-race-operation-0004",
                action="apply",
                target_user_id=second_target.id,
                email=second_target.email,
                tier="PRO",
                reason="concurrent reapply",
                operator_user_id=action.operator_user_id,
                preview_sha256="c" * 64,
            ),
        )
        return receipt, replayed

    monkeypatch.setattr(GrantAuthorityStore, "apply", revoke_then_reapply)
    raced_revoke = _apply(operator, revoke_second, revoke_preview, "grant-race-operation-0003")
    assert (raced_revoke.status_code, raced_revoke.json()) == (
        409,
        {"detail": "Revocation committed but grant remains; inspect receipt"},
    )


def test_readback_withholds_malformed_persisted_expiry(
    grant_clients: tuple[TestClient, TestClient, str, str],
) -> None:
    """A legacy-corrupt expiry cannot turn a receipt into active lifetime access."""
    operator, _, operator_id, target_id = grant_clients
    billing = billing_routes._get_engine()._store
    with billing._lock:
        billing._conn.execute(
            "INSERT INTO grants (email, tier, reason, expires_at, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                "target@example.test",
                "ENTERPRISE",
                "legacy import",
                sqlite3.Binary(b"invalid-expiry"),
                "2026-09-19T00:00:00Z",
            ),
        )
        billing._conn.execute(
            "INSERT INTO grant_bindings (email, user_id, created_at) VALUES (?, ?, ?)",
            ("target@example.test", target_id, "2026-09-19T00:00:00Z"),
        )
        billing._conn.execute(
            "INSERT INTO grant_actions (operation_id, action, target_user_id, email, "
            "tier, reason, operator_user_id, preview_sha256, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "grant-legacy-operation-0001",
                "apply",
                target_id,
                "target@example.test",
                "ENTERPRISE",
                "legacy import",
                operator_id,
                "a" * 64,
                "2026-09-19T00:00:00Z",
            ),
        )
        billing._conn.commit()
    readback = operator.get(f"{API}/actions/grant-legacy-operation-0001")
    assert readback.status_code == 200
    assert readback.json()["grant_active"] is False
    assert readback.json()["current_tier"] is None


def test_concurrent_grant_mutation_conflicts_after_preview(
    grant_clients: tuple[TestClient, TestClient, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second committed grant between preview and apply returns a conflict."""
    operator, target, _, target_id = grant_clients
    payload = _intent(target_id, "apply")
    preview = _preview(operator, payload)
    original = GrantAuthorityStore.apply

    def race(store: GrantAuthorityStore, action: GrantAction) -> tuple[dict[str, object], bool]:
        """Commit a different operator-approved tier before this request's transaction."""
        original(
            store,
            replace(action, operation_id="grant-concurrent-operation-0001", tier="PRO"),
        )
        return original(store, action)

    monkeypatch.setattr(GrantAuthorityStore, "apply", race)
    attempted = _apply(operator, payload, preview, "grant-concurrent-operation-0002")
    assert attempted.status_code == 409
    assert target.get("/api/v1/membership/access").json()["tier"] == "PRO"


def test_email_change_approval_requires_a_confirmed_transition(
    grant_clients: tuple[TestClient, TestClient, str, str],
) -> None:
    """A product-grant approval cannot be used as a general escalation endpoint."""
    operator, _, _, target_id = grant_clients
    attempted = operator.post(
        "/api/v1/auth/email/change/approve-grant-revoke",
        json={"target_user_id": target_id},
        headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
    )
    assert attempted.status_code == 409


def test_email_change_approval_refuses_preexisting_new_address_grant(
    grant_clients: tuple[TestClient, TestClient, str, str],
) -> None:
    """Independent approval cannot reveal a grant from an unrelated new-address source."""
    operator, _, _, target_id = grant_clients
    users = get_user_store()
    issued = users.request_email_change(target_id, "preseeded@example.test")
    assert issued is not None
    assert users.confirm_email_change(target_id, issued.new_email, issued.token) is not None
    billing_routes._get_engine()._store.upsert_grants(
        [
            {
                "email": issued.new_email,
                "tier": "ENTERPRISE",
                "reason": "unrelated pre-existing source",
                "expires_at": None,
                "created_at": "2026-09-19T00:00:00Z",
            }
        ]
    )
    attempted = operator.post(
        "/api/v1/auth/email/change/approve-grant",
        json={"target_user_id": target_id},
        headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
    )
    assert attempted.status_code == 409
    assert users.has_grant_suspension(target_id)
    assert billing_routes._get_engine().get_access_grant(target_id) is None
    attempted_revoke = operator.post(
        "/api/v1/auth/email/change/approve-grant-revoke",
        json={"target_user_id": target_id},
        headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
    )
    assert attempted_revoke.status_code == 409
    assert users.has_grant_suspension(target_id)


def test_independent_email_change_revocation_retires_old_grant(
    grant_clients: tuple[TestClient, TestClient, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Owner-chosen revocation clears only the product hold and survives restart."""
    operator, target, _, target_id = grant_clients
    payload = _intent(target_id, "apply")
    assert (
        _apply(
            operator, payload, _preview(operator, payload), "grant-owner-operation-0010"
        ).status_code
        == 200
    )
    users = get_user_store()
    issued = users.request_email_change(target_id, "no-grant@example.test")
    assert issued is not None
    assert users.confirm_email_change(target_id, issued.new_email, issued.token) is not None
    assert (
        target.post(
            "/api/v1/auth/login",
            json={"email": issued.new_email, "password": "good-password"},
        ).status_code
        == 200
    )
    self_attempt = target.post(
        "/api/v1/auth/email/change/approve-grant-revoke",
        json={"target_user_id": target_id},
        headers={"X-CSRF-Token": target.cookies[CSRF_COOKIE]},
    )
    assert self_attempt.status_code == 403
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "target@example.test")
    configured_attempt = operator.post(
        "/api/v1/auth/email/change/approve-grant-revoke",
        json={"target_user_id": target_id},
        headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
    )
    assert configured_attempt.status_code == 409
    assert users.has_grant_suspension(target_id)
    monkeypatch.delenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS")
    approval = operator.post(
        "/api/v1/auth/email/change/approve-grant-revoke",
        json={"target_user_id": target_id},
        headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
    )
    assert approval.status_code == 200, approval.text
    assert approval.json() == {"grant_approved": True, "grant_revoked": True}
    assert users.has_grant_suspension(target_id) is False
    assert users.has_operator_suspension(target_id) is True
    assert target.get("/api/v1/membership/access").json()["tier"] == "FREE"
    assert billing_routes._get_engine()._store.get_grant("target@example.test") is None
    assert (
        operator.post(
            "/api/v1/auth/email/change/approve-grant-revoke",
            json={"target_user_id": target_id},
            headers={"X-CSRF-Token": operator.cookies[CSRF_COOKIE]},
        ).status_code
        == 200
    )
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "target@example.test")
    billing_routes._get_engine()._store.close()
    billing_routes._engine = SubscriptionBilling()
    assert billing_routes._get_engine()._store.get_grant("target@example.test") is None
    assert target.get("/api/v1/membership/access").json()["tier"] == "FREE"
