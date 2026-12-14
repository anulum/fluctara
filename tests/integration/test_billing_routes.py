# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Billing Routes
"""Integration tests for /api/v1/billing endpoints."""

from __future__ import annotations

import base64
import json
import sqlite3
import threading
from collections.abc import Iterator, Mapping
from contextlib import closing
from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response

from fluctara.api.v1 import billing as billing_mod
from fluctara.api.v1.commerce_unavailable import CHECKOUT_UNAVAILABLE, MEMBERSHIP_UNAVAILABLE
from fluctara.billing.subscriptions import BillingProviderError, SubscriptionBilling
from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.auth import create_token
from fluctara.platform.user_store_provider import get_user_store, reset_user_store
from fluctara.server import _AUTH_SECRET, create_app

_app: FastAPI | None = None


def _fresh_client() -> TestClient:
    global _app
    if _app is None:
        _app = create_app()
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token('test', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def _reset_billing_engine() -> Iterator[None]:
    """Give each test a clean SubscriptionBilling so state doesn't leak."""
    billing_mod._engine = SubscriptionBilling()
    yield
    billing_mod._engine = None


# ── helpers ──────────────────────────────────────────────────────────


def _create_checkout(
    client: TestClient,
    *,
    tier: str = "PREMIUM",
    interval: str = "monthly",
) -> Response:
    return client.post(
        "/api/v1/billing/checkout/session",
        json={"tier": tier, "interval": interval},
    )


def _complete(client: TestClient, session_id: str) -> Response:
    return client.post(f"/api/v1/billing/checkout/complete/{session_id}")


def _signed_webhook_post(
    client: TestClient,
    secret: str,
    event: Mapping[str, object],
) -> Response:
    """POST a webhook event with a valid Stripe-Signature for `secret`."""
    return _signed_raw_webhook_post(client, secret, json.dumps(event).encode())


def _signed_raw_webhook_post(
    client: TestClient,
    secret: str,
    body: bytes,
) -> Response:
    """POST a raw webhook body with a valid Stripe-Signature for `secret`."""
    import hashlib
    import hmac
    import time

    ts = int(time.time())
    digest = hmac.new(secret.encode(), f"{ts}".encode() + b"." + body, hashlib.sha256).hexdigest()
    return client.post(
        "/api/v1/billing/webhook",
        content=body,
        headers={
            "Stripe-Signature": f"t={ts},v1={digest}",
            "Content-Type": "application/json",
        },
    )


# ── 1. Create checkout session (PREMIUM monthly) ────────────────────


def test_checkout_premium_monthly() -> None:
    c = _fresh_client()
    r = _create_checkout(c, tier="PREMIUM", interval="monthly")
    assert r.status_code == 200
    d = r.json()
    assert d["tier"] == "PREMIUM"
    assert d["interval"] == "monthly"
    assert d["amount_cents"] == 999  # $9.99
    assert d["session_id"]
    assert "demo=true" in d["url"]


def test_stripe_only_configuration_refuses_new_checkout_but_keeps_signed_webhook(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A configured but unqualified provider does not become a new-checkout fallback."""
    billing_db = tmp_path / "billing.db"
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_db))
    monkeypatch.setenv("STRIPE_SECRET_KEY", "synthetic-stripe-key")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "synthetic-webhook-secret")
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    billing_mod._engine = SubscriptionBilling()
    client = _fresh_client()

    checkout = _create_checkout(client)

    assert checkout.status_code == 503
    # The caller sees the fixed sentence; the provider diagnostic stays in the server log.
    assert checkout.json()["detail"] == CHECKOUT_UNAVAILABLE
    assert "Stripe" not in checkout.text
    assert "New checkout requires Polar; Stripe fallback is unavailable" in caplog.text
    with closing(sqlite3.connect(billing_db)) as db, db:
        assert db.execute("SELECT count(*) FROM checkout_sessions").fetchone() == (0,)
    event = {"id": "evt_signed", "type": "unhandled.future", "data": {"object": {}}}
    webhook = _signed_webhook_post(client, "synthetic-webhook-secret", event)
    assert webhook.status_code == 200
    assert webhook.json()["action"] == "ignored"


def test_checkout_creation_queues_billing_notice(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Checkout creation queues billing mail through real auth/API/mail stores."""
    auth_db = tmp_path / "auth" / "auth.db"
    billing_db = tmp_path / "billing" / "billing.db"
    mail_db = tmp_path / "mail" / "mail.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    monkeypatch.delenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", raising=False)
    mail_db.parent.mkdir(parents=True)
    reset_user_store()
    reset_mail_provider(close_store=True)
    billing_mod._engine = SubscriptionBilling()

    user = get_user_store().create_user("billing-user@test.io", "Billing User", "supersecret1")
    client = TestClient(create_app(), base_url="https://testserver")
    client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"

    response = _create_checkout(client, tier="PREMIUM", interval="monthly")

    assert response.status_code == 200
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        row = conn.execute(
            """
            SELECT to_email, template_key, class, status, metadata_json
            FROM mail_outbox
            WHERE to_email = ?
            """,
            ("billing-user@test.io",),
        ).fetchone()
    assert row is not None
    assert row[0] == "billing-user@test.io"
    assert row[1] == "billing.checkout_created"
    assert row[2] == "billing"
    assert row[3] == "queued"
    metadata = json.loads(cast(str, row[4]))
    assert metadata["flow"] == "billing"
    assert metadata["event"] == "checkout_created"
    assert metadata["tier"] == "PREMIUM"
    assert metadata["interval"] == "monthly"
    assert metadata["contains_marketing"] is False
    assert "url" not in metadata
    reset_user_store()
    reset_mail_provider(close_store=True)


def test_checkout_completion_queues_subscription_active_notice(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Checkout completion queues billing subscription mail through real routes."""
    auth_db = tmp_path / "auth" / "auth.db"
    billing_db = tmp_path / "billing" / "billing.db"
    mail_db = tmp_path / "mail" / "mail.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    monkeypatch.delenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", raising=False)
    mail_db.parent.mkdir(parents=True)
    reset_user_store()
    reset_mail_provider(close_store=True)
    billing_mod._engine = SubscriptionBilling()

    user = get_user_store().create_user("active-billing@test.io", "Billing User", "supersecret1")
    client = TestClient(create_app(), base_url="https://testserver")
    client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"

    session_id = _create_checkout(client, tier="PRO", interval="yearly").json()["session_id"]
    completed = _complete(client, session_id)

    assert completed.status_code == 200
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        rows = conn.execute(
            """
            SELECT template_key, class, status, metadata_json
            FROM mail_outbox
            WHERE to_email = ?
            ORDER BY rowid
            """,
            ("active-billing@test.io",),
        ).fetchall()
    assert [row[0] for row in rows] == [
        "billing.checkout_created",
        "billing.subscription_active",
    ]
    metadata = json.loads(cast(str, rows[1][3]))
    assert rows[1][1] == "billing"
    assert rows[1][2] == "queued"
    assert metadata["flow"] == "billing"
    assert metadata["event"] == "subscription_active"
    assert metadata["tier"] == "PRO"
    assert metadata["interval"] == "yearly"
    assert metadata["contains_marketing"] is False
    assert metadata["session_id"] == session_id
    assert metadata["subscription_id"] == completed.json()["subscription_id"]
    assert "url" not in metadata
    reset_user_store()
    reset_mail_provider(close_store=True)


def test_subscription_cancel_queues_subscription_cancelled_notice(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Subscription cancellation queues billing mail through real routes."""
    auth_db = tmp_path / "auth" / "auth.db"
    billing_db = tmp_path / "billing" / "billing.db"
    mail_db = tmp_path / "mail" / "mail.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    monkeypatch.delenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", raising=False)
    mail_db.parent.mkdir(parents=True)
    reset_user_store()
    reset_mail_provider(close_store=True)
    billing_mod._engine = SubscriptionBilling()

    user = get_user_store().create_user("cancel-billing@test.io", "Billing User", "supersecret1")
    client = TestClient(create_app(), base_url="https://testserver")
    client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"

    session_id = _create_checkout(client, tier="PREMIUM", interval="monthly").json()["session_id"]
    completed = _complete(client, session_id)
    canceled = client.post("/api/v1/billing/subscription/cancel")

    assert completed.status_code == 200
    assert canceled.status_code == 200
    assert canceled.json()["ok"] is True
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        rows = conn.execute(
            """
            SELECT template_key, class, status, metadata_json
            FROM mail_outbox
            WHERE to_email = ?
            ORDER BY rowid
            """,
            ("cancel-billing@test.io",),
        ).fetchall()
    assert [row[0] for row in rows] == [
        "billing.checkout_created",
        "billing.subscription_active",
        "billing.subscription_cancelled",
    ]
    metadata = json.loads(cast(str, rows[2][3]))
    assert rows[2][1] == "billing"
    assert rows[2][2] == "queued"
    assert metadata["flow"] == "billing"
    assert metadata["event"] == "subscription_cancelled"
    assert metadata["tier"] == "PREMIUM"
    assert metadata["interval"] == "monthly"
    assert metadata["contains_marketing"] is False
    assert metadata["subscription_id"] == completed.json()["subscription_id"]
    assert "url" not in metadata
    assert "invoice" not in metadata
    reset_user_store()
    reset_mail_provider(close_store=True)


class _MalformedCancelSubscriptionBilling:
    """SubscriptionBilling stand-in for malformed pre-cancel subscription context."""

    def get_subscription(self, user_id: str) -> dict[str, object]:
        """Return a subscription-like record without a usable subscription ID."""
        return {
            "user_id": user_id,
            "tier": "PRO",
            "status": "active",
            "interval": "monthly",
        }

    def cancel_subscription(self, _: str) -> bool:
        """Simulate a successful provider cancellation."""
        return True


def test_subscription_cancel_skips_notice_for_unusable_subscription_snapshot(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Cancellation never queues mail when the pre-cancel snapshot is unusable."""
    auth_db = tmp_path / "auth" / "auth.db"
    mail_db = tmp_path / "mail" / "mail.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    reset_user_store()
    reset_mail_provider(close_store=True)

    user = get_user_store().create_user(
        "malformed-cancel@test.io",
        "Billing User",
        "supersecret1",
    )
    billing_mod._engine = cast(SubscriptionBilling, _MalformedCancelSubscriptionBilling())
    client = TestClient(create_app(), base_url="https://testserver")
    client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"

    canceled = client.post("/api/v1/billing/subscription/cancel")

    assert canceled.status_code == 200
    assert canceled.json()["ok"] is True
    assert not mail_db.exists()
    reset_user_store()
    reset_mail_provider(close_store=True)


class _ProviderFailureSubscriptionBilling:
    """SubscriptionBilling stand-in for route-level provider failure mapping."""

    def create_checkout_session(self, **_: object) -> object:
        """Raise the same domain error a live provider adapter raises."""
        raise BillingProviderError("provider unavailable")

    def get_subscription(self, _: str) -> object:
        """Raise the same domain error a live provider adapter raises."""
        raise BillingProviderError("provider unavailable")

    def cancel_subscription(self, _: str) -> bool:
        """Raise the same domain error a live provider adapter raises."""
        raise BillingProviderError("provider unavailable")

    def user_tier(self, _: str) -> str:
        """Raise the same domain error a live provider adapter raises."""
        raise BillingProviderError("provider unavailable")


def test_provider_checkout_failure_returns_503(caplog: pytest.LogCaptureFixture) -> None:
    """A provider fault on checkout is a fixed 503 sentence; the cause is logged."""
    billing_mod._engine = cast(SubscriptionBilling, _ProviderFailureSubscriptionBilling())
    c = _fresh_client()
    r = _create_checkout(c)
    assert r.status_code == 503
    assert r.json()["detail"] == CHECKOUT_UNAVAILABLE
    assert "membership checkout unavailable: provider unavailable" in caplog.text


def test_provider_subscription_failure_returns_503(caplog: pytest.LogCaptureFixture) -> None:
    """A provider fault on the subscription read is a fixed 503 sentence; the cause is logged."""
    billing_mod._engine = cast(SubscriptionBilling, _ProviderFailureSubscriptionBilling())
    c = _fresh_client()
    r = c.get("/api/v1/billing/subscription")
    assert r.status_code == 503
    assert r.json()["detail"] == MEMBERSHIP_UNAVAILABLE
    assert "membership status unavailable: provider unavailable" in caplog.text


def test_provider_cancel_failure_returns_503(caplog: pytest.LogCaptureFixture) -> None:
    """A provider fault on cancellation is a fixed 503 sentence; the cause is logged."""
    billing_mod._engine = cast(SubscriptionBilling, _ProviderFailureSubscriptionBilling())
    c = _fresh_client()
    r = c.post("/api/v1/billing/subscription/cancel")
    assert r.status_code == 503
    assert r.json()["detail"] == MEMBERSHIP_UNAVAILABLE
    assert "membership cancellation unavailable: provider unavailable" in caplog.text


def test_provider_tier_failure_returns_503(caplog: pytest.LogCaptureFixture) -> None:
    """A provider fault on the tier read is a fixed 503 sentence; the cause is logged."""
    billing_mod._engine = cast(SubscriptionBilling, _ProviderFailureSubscriptionBilling())
    c = _fresh_client()
    r = c.get("/api/v1/billing/tier")
    assert r.status_code == 503
    assert r.json()["detail"] == MEMBERSHIP_UNAVAILABLE
    assert "membership tier unavailable: provider unavailable" in caplog.text


# ── 2. Create checkout session (PRO yearly) ─────────────────────────


def test_checkout_pro_yearly() -> None:
    c = _fresh_client()
    r = _create_checkout(c, tier="PRO", interval="yearly")
    assert r.status_code == 200
    d = r.json()
    assert d["tier"] == "PRO"
    assert d["interval"] == "yearly"
    assert d["amount_cents"] == 19999  # $199.99


# ── 3. Complete checkout and get subscription ────────────────────────


def test_complete_checkout_creates_subscription() -> None:
    c = _fresh_client()
    sid = _create_checkout(c).json()["session_id"]

    r = _complete(c, sid)
    assert r.status_code == 200
    d = r.json()
    assert d["tier"] == "PREMIUM"
    assert d["status"] == "active"
    assert d["subscription_id"]
    assert d["current_period_end"]


# ── 4. Subscription before and after checkout ────────────────────────


def test_subscription_before_checkout() -> None:
    c = _fresh_client()
    r = c.get("/api/v1/billing/subscription")
    assert r.status_code == 200
    d = r.json()
    assert d["tier"] == "FREE"
    assert d["status"] == "none"


def test_subscription_after_checkout() -> None:
    c = _fresh_client()
    sid = _create_checkout(c).json()["session_id"]
    _complete(c, sid)

    r = c.get("/api/v1/billing/subscription")
    assert r.status_code == 200
    d = r.json()
    assert d["tier"] == "PREMIUM"
    assert d["status"] == "active"
    assert d["interval"] == "monthly"
    assert d["user_id"] == "test"


def test_subscription_survives_billing_engine_restart(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    billing_mod._engine = SubscriptionBilling()
    c = _fresh_client()
    sid = _create_checkout(c, tier="PRO").json()["session_id"]
    completed = _complete(c, sid)
    assert completed.status_code == 200

    billing_mod._engine = SubscriptionBilling()
    subscription = c.get("/api/v1/billing/subscription")
    invoices = c.get("/api/v1/billing/invoices")

    assert subscription.status_code == 200
    assert subscription.json()["tier"] == "PRO"
    assert subscription.json()["status"] == "active"
    assert invoices.status_code == 200
    assert len(invoices.json()["invoices"]) == 1


# ── 5. User tier (default FREE, after upgrade) ──────────────────────


def test_tier_default_free() -> None:
    c = _fresh_client()
    r = c.get("/api/v1/billing/tier")
    assert r.status_code == 200
    assert r.json()["tier"] == "FREE"


def test_tier_after_upgrade() -> None:
    c = _fresh_client()
    sid = _create_checkout(c, tier="PRO").json()["session_id"]
    _complete(c, sid)

    r = c.get("/api/v1/billing/tier")
    assert r.status_code == 200
    assert r.json()["tier"] == "PRO"


# ── 6. Cancel subscription ──────────────────────────────────────────


def test_cancel_subscription() -> None:
    c = _fresh_client()
    sid = _create_checkout(c).json()["session_id"]
    _complete(c, sid)

    r = c.post("/api/v1/billing/subscription/cancel")
    assert r.status_code == 200
    assert r.json()["ok"] is True

    # Cancellation retains access until the verified paid period ends.
    r2 = c.get("/api/v1/billing/tier")
    assert r2.json()["tier"] == "PREMIUM"


def test_cancel_nonexistent_subscription() -> None:
    c = _fresh_client()
    r = c.post("/api/v1/billing/subscription/cancel")
    assert r.status_code == 200
    assert r.json()["ok"] is False


# ── 7. Invoices (empty, after checkout) ──────────────────────────────


def test_invoices_empty() -> None:
    c = _fresh_client()
    r = c.get("/api/v1/billing/invoices")
    assert r.status_code == 200
    assert r.json()["invoices"] == []


def test_invoices_after_checkout() -> None:
    c = _fresh_client()
    sid = _create_checkout(c).json()["session_id"]
    _complete(c, sid)

    r = c.get("/api/v1/billing/invoices")
    assert r.status_code == 200
    invs = r.json()["invoices"]
    assert len(invs) == 1
    assert invs[0]["amount_cents"] == 999
    assert invs[0]["user_id"] == "test"
    assert invs[0]["status"] == "paid"


# ── 8. Webhook checkout.session.completed ────────────────────────────


def test_webhook_checkout_completed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_route_test")
    billing_mod._engine = SubscriptionBilling()
    c = _fresh_client()
    sid = _create_checkout(c).json()["session_id"]

    r = _signed_webhook_post(
        c,
        "whsec_route_test",
        {
            "type": "checkout.session.completed",
            "data": {"object": {"metadata": {"fluctara_session_id": sid}}},
        },
    )
    assert r.status_code == 200
    d = r.json()
    assert d["action"] == "subscription_created"
    assert d["ok"] is True

    # subscription should now exist
    r2 = c.get("/api/v1/billing/tier")
    assert r2.json()["tier"] == "PREMIUM"


# ── 9. Webhook unknown event ────────────────────────────────────────


def test_webhook_unknown_event(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_route_test")
    billing_mod._engine = SubscriptionBilling()
    c = _fresh_client()
    r = _signed_webhook_post(
        c, "whsec_route_test", {"type": "some.unknown.event", "data": {"object": {}}}
    )
    assert r.status_code == 200
    d = r.json()
    assert d["action"] == "ignored"
    assert d["event_type"] == "some.unknown.event"


def test_webhook_refused_without_signing_secret() -> None:
    """With no secret configured the webhook cannot be authenticated → 503,
    so a forged event can never reach the handler in a demo deployment."""
    c = _fresh_client()
    r = c.post(
        "/api/v1/billing/webhook",
        json={"type": "customer.subscription.deleted", "data": {"object": {}}},
    )
    assert r.status_code == 503


def test_webhook_rejects_unsigned_when_secret_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With a signing secret set, an unsigned (forged) event is rejected 400."""
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_route_test")
    billing_mod._engine = SubscriptionBilling()
    c = _fresh_client()
    r = c.post(
        "/api/v1/billing/webhook",
        json={"type": "customer.subscription.deleted", "data": {"object": {}}},
    )
    assert r.status_code == 400


def test_webhook_accepts_valid_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    """A correctly signed event is accepted and processed."""
    secret = "whsec_route_test"
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", secret)
    billing_mod._engine = SubscriptionBilling()
    c = _fresh_client()
    r = _signed_raw_webhook_post(
        c,
        secret,
        json.dumps({"type": "invoice.paid", "data": {"object": {}}}).encode(),
    )
    assert r.status_code == 200
    assert r.json()["action"] == "invoice_recorded"


def test_signed_payment_failed_webhook_queues_billing_notice(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Signed invoice.payment_failed webhooks queue billing mail through real stores."""
    secret = "whsec_route_test"
    auth_db = tmp_path / "auth" / "auth.db"
    billing_db = tmp_path / "billing" / "billing.db"
    mail_db = tmp_path / "mail" / "mail.db"
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    monkeypatch.delenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", raising=False)
    reset_user_store()
    reset_mail_provider(close_store=True)
    billing_mod._engine = SubscriptionBilling()

    user = get_user_store().create_user(
        "failed-payment@test.io",
        "Billing User",
        "supersecret1",
    )
    client = TestClient(create_app(), base_url="https://testserver")

    response = _signed_webhook_post(
        client,
        secret,
        {
            "type": "invoice.payment_failed",
            "data": {
                "object": {
                    "id": "in_failed_123",
                    "subscription": "sub_failed_123",
                    "amount_due": 1999,
                    "currency": "usd",
                    "hosted_invoice_url": "https://provider.invalid/invoices/secret",
                    "invoice_pdf": "https://provider.invalid/invoices/secret.pdf",
                    "customer_email": "provider-copy@test.io",
                    "metadata": {"user_id": user.id},
                }
            },
        },
    )

    assert response.status_code == 200
    assert response.json()["action"] == "payment_failed_recorded"
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        row = conn.execute(
            """
            SELECT to_email, template_key, class, status, metadata_json
            FROM mail_outbox
            WHERE to_email = ?
            """,
            ("failed-payment@test.io",),
        ).fetchone()
    assert row is not None
    assert row[0] == "failed-payment@test.io"
    assert row[1] == "billing.payment_failed"
    assert row[2] == "billing"
    assert row[3] == "queued"
    metadata = json.loads(cast(str, row[4]))
    assert metadata["flow"] == "billing"
    assert metadata["event"] == "payment_failed"
    assert metadata["invoice_id"] == "in_failed_123"
    assert metadata["subscription_id"] == "sub_failed_123"
    assert metadata["amount_due_cents"] == 1999
    assert metadata["currency"] == "usd"
    assert metadata["provider"] == "stripe"
    assert metadata["contains_marketing"] is False
    assert "url" not in metadata
    assert "link" not in metadata
    assert "customer_email" not in metadata
    reset_user_store()
    reset_mail_provider(close_store=True)


def test_signed_payment_failed_webhook_skips_notice_without_invoice_id(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Payment-failure webhooks without invoice IDs never queue mail."""
    secret = "whsec_route_test"
    mail_db = tmp_path / "mail" / "mail.db"
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    reset_mail_provider(close_store=True)
    billing_mod._engine = SubscriptionBilling()
    client = TestClient(create_app(), base_url="https://testserver")

    response = _signed_webhook_post(
        client,
        secret,
        {
            "type": "invoice.payment_failed",
            "data": {"object": {"metadata": {"user_id": "missing-invoice-user"}}},
        },
    )

    assert response.status_code == 200
    assert response.json()["action"] == "payment_failed_recorded"
    assert not mail_db.exists()
    reset_mail_provider(close_store=True)


def test_signed_payment_failed_webhook_skips_notice_for_unknown_user(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Payment-failure webhooks for unknown users never queue mail."""
    secret = "whsec_route_test"
    auth_db = tmp_path / "auth" / "auth.db"
    mail_db = tmp_path / "mail" / "mail.db"
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    reset_user_store()
    reset_mail_provider(close_store=True)
    billing_mod._engine = SubscriptionBilling()
    client = TestClient(create_app(), base_url="https://testserver")

    response = _signed_webhook_post(
        client,
        secret,
        {
            "type": "invoice.payment_failed",
            "data": {
                "object": {
                    "id": "in_failed_unknown",
                    "metadata": {"user_id": "unknown-user"},
                }
            },
        },
    )

    assert response.status_code == 200
    assert response.json()["action"] == "payment_failed_recorded"
    assert not mail_db.exists()
    reset_user_store()
    reset_mail_provider(close_store=True)


def test_signed_invoice_paid_webhook_queues_invoice_available_notice(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Signed invoice.paid webhooks queue invoice mail through real stores."""
    secret = "whsec_route_test"
    auth_db = tmp_path / "auth" / "auth.db"
    billing_db = tmp_path / "billing" / "billing.db"
    mail_db = tmp_path / "mail" / "mail.db"
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    monkeypatch.delenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", raising=False)
    reset_user_store()
    reset_mail_provider(close_store=True)
    billing_mod._engine = SubscriptionBilling()

    user = get_user_store().create_user(
        "invoice-paid@test.io",
        "Billing User",
        "supersecret1",
    )
    client = TestClient(create_app(), base_url="https://testserver")

    response = _signed_webhook_post(
        client,
        secret,
        {
            "type": "invoice.paid",
            "data": {
                "object": {
                    "id": "in_paid_123",
                    "subscription": "sub_paid_123",
                    "amount_paid": 1999,
                    "currency": "usd",
                    "hosted_invoice_url": "https://provider.invalid/invoices/secret",
                    "invoice_pdf": "https://provider.invalid/invoices/secret.pdf",
                    "customer_email": "provider-copy@test.io",
                    "metadata": {"user_id": user.id},
                }
            },
        },
    )

    assert response.status_code == 200
    assert response.json()["action"] == "invoice_recorded"
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        row = conn.execute(
            """
            SELECT to_email, template_key, class, status, metadata_json
            FROM mail_outbox
            WHERE to_email = ?
            """,
            ("invoice-paid@test.io",),
        ).fetchone()
    assert row is not None
    assert row[0] == "invoice-paid@test.io"
    assert row[1] == "billing.invoice_available"
    assert row[2] == "billing"
    assert row[3] == "queued"
    metadata = json.loads(cast(str, row[4]))
    assert metadata["flow"] == "billing"
    assert metadata["event"] == "invoice_available"
    assert metadata["invoice_id"] == "in_paid_123"
    assert metadata["subscription_id"] == "sub_paid_123"
    assert metadata["amount_paid_cents"] == 1999
    assert metadata["currency"] == "usd"
    assert metadata["provider"] == "stripe"
    assert metadata["contains_marketing"] is False
    assert "url" not in metadata
    assert "link" not in metadata
    assert "customer_email" not in metadata
    assert "invoice_pdf" not in metadata
    reset_user_store()
    reset_mail_provider(close_store=True)


def test_signed_invoice_paid_webhook_skips_notice_without_invoice_id(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Paid-invoice webhooks without invoice IDs never queue mail."""
    secret = "whsec_route_test"
    mail_db = tmp_path / "mail" / "mail.db"
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    reset_mail_provider(close_store=True)
    billing_mod._engine = SubscriptionBilling()
    client = TestClient(create_app(), base_url="https://testserver")

    response = _signed_webhook_post(
        client,
        secret,
        {
            "type": "invoice.paid",
            "data": {"object": {"metadata": {"user_id": "missing-invoice-user"}}},
        },
    )

    assert response.status_code == 200
    assert response.json()["action"] == "invoice_recorded"
    assert not mail_db.exists()
    reset_mail_provider(close_store=True)


def test_signed_invoice_paid_webhook_skips_notice_for_unknown_user(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Paid-invoice webhooks for unknown users never queue mail."""
    secret = "whsec_route_test"
    auth_db = tmp_path / "auth" / "auth.db"
    mail_db = tmp_path / "mail" / "mail.db"
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    reset_user_store()
    reset_mail_provider(close_store=True)
    billing_mod._engine = SubscriptionBilling()
    client = TestClient(create_app(), base_url="https://testserver")

    response = _signed_webhook_post(
        client,
        secret,
        {
            "type": "invoice.paid",
            "data": {
                "object": {
                    "id": "in_paid_unknown",
                    "metadata": {"user_id": "unknown-user"},
                }
            },
        },
    )

    assert response.status_code == 200
    assert response.json()["action"] == "invoice_recorded"
    assert not mail_db.exists()
    reset_user_store()
    reset_mail_provider(close_store=True)


def test_webhook_rejects_signed_invalid_json(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "whsec_route_test"
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", secret)
    billing_mod._engine = SubscriptionBilling()
    c = _fresh_client()
    r = _signed_raw_webhook_post(c, secret, b"{")
    assert r.status_code == 400
    assert r.json()["detail"] == "Invalid JSON body"


def test_webhook_rejects_signed_non_object_json(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "whsec_route_test"
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", secret)
    billing_mod._engine = SubscriptionBilling()
    c = _fresh_client()
    r = _signed_raw_webhook_post(c, secret, json.dumps(["not", "an", "object"]).encode())
    assert r.status_code == 400
    assert r.json()["detail"] == "Invalid event payload"


# ── 9b. Polar webhook audit trail ───────────────────────────────────


def _polar_signed_post(
    client: TestClient,
    secret: str,
    event: Mapping[str, object],
    msg_id: str = "",
) -> Response:
    """POST a Polar event with a valid standard-webhooks signature for `secret`."""
    from datetime import UTC, datetime

    from standardwebhooks import Webhook

    body = json.dumps(event).encode()
    data = cast(Mapping[str, object], event["data"])
    msg_id = msg_id or f"msg_{data['id']}"
    ts = datetime.now(UTC)
    signature = Webhook(secret).sign(msg_id, ts, body.decode())
    return client.post(
        "/api/v1/billing/webhook",
        content=body,
        headers={
            "webhook-id": msg_id,
            "webhook-timestamp": str(int(ts.timestamp())),
            "webhook-signature": signature,
            "Content-Type": "application/json",
        },
    )


def test_polar_webhook_events_audit_distinctly(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Each verified Polar event is recorded under its own audit key.

    Regressions: the route once passed an empty audit payload, so every Polar event of
    a type shared one ``webhook_events`` key; it then keyed on the object id, so
    repeated updates of one subscription (seen in the sandbox: six checkout updates,
    one row) still collapsed. The Standard Webhooks message id is the key: distinct
    events land distinct rows and a redelivery of one event keeps one.
    """
    secret = "whsec_" + base64.b64encode(b"0123456789abcdef0123456789abcdef").decode()
    billing_db = tmp_path / "billing" / "billing.db"
    monkeypatch.setenv("POLAR_ACCESS_TOKEN", "polar_test_token")
    monkeypatch.setenv("POLAR_PRODUCT_PRO_MONTHLY", "prod_pro_monthly")
    monkeypatch.setenv("POLAR_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    reset_user_store()
    reset_mail_provider(close_store=True)
    billing_mod._engine = SubscriptionBilling()
    assert billing_mod._engine.provider == "polar"

    client = TestClient(create_app(), base_url="https://testserver")

    # Unknown user → no notice is queued, but the event is still audited. This
    # isolates the audit-key behaviour without depending on the mail contract.
    for sub_id in ("polar-sub-A", "polar-sub-B"):
        response = _polar_signed_post(
            client,
            secret,
            {
                "type": "subscription.active",
                "data": {"id": sub_id, "metadata": {"user_id": "ghost-user"}},
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["provider"] == "polar"
        assert body["action"] == "ignored_unknown_user"

    update = {
        "type": "subscription.updated",
        "data": {"id": "polar-sub-A", "metadata": {"user_id": "ghost-user"}},
    }
    assert _polar_signed_post(client, secret, update, "msg-update-1").status_code == 200
    assert _polar_signed_post(client, secret, update, "msg-update-2").status_code == 200
    replay = _polar_signed_post(client, secret, update, "msg-update-2")
    assert replay.status_code == 200
    assert replay.json()["detail"] == "already processed"

    with closing(sqlite3.connect(billing_db)) as conn, conn:
        rows = conn.execute(
            "SELECT event_key, payload_json FROM webhook_events WHERE provider = 'polar'"
        ).fetchall()
    assert {row[0] for row in rows} == {
        "polar:subscription.active:msg_polar-sub-A",
        "polar:subscription.active:msg_polar-sub-B",
        "polar:subscription.updated:msg-update-1",
        "polar:subscription.updated:msg-update-2",
    }
    assert json.loads(dict(rows)["polar:subscription.updated:msg-update-1"]) == {
        "id": "msg-update-1",
        "object_id": "polar-sub-A",
    }
    reset_user_store()
    reset_mail_provider(close_store=True)


def _polar_ready(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, secret: str) -> TestClient:
    billing_db = tmp_path / "billing" / "billing.db"
    monkeypatch.setenv("POLAR_ACCESS_TOKEN", "polar_test_token")
    monkeypatch.setenv("POLAR_PRODUCT_PRO_MONTHLY", "prod_pro_monthly")
    monkeypatch.setenv("POLAR_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    reset_user_store()
    reset_mail_provider(close_store=True)
    billing_mod._engine = SubscriptionBilling()
    return TestClient(create_app(), base_url="https://testserver", raise_server_exceptions=False)


def test_polar_retry_after_a_failed_process_succeeds_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A failed process releases the id, and the retry processes it once."""
    from fluctara.billing.polar_webhook import PolarWebhookProcessor

    secret = "whsec_" + base64.b64encode(b"0123456789abcdef0123456789abcdef").decode()
    client = _polar_ready(monkeypatch, tmp_path, secret)
    event = {
        "type": "subscription.active",
        "data": {"id": "polar-retry", "metadata": {"user_id": "ghost-user"}},
    }
    calls = {"n": 0}
    real = PolarWebhookProcessor.process

    def flaky(self: PolarWebhookProcessor, item: object) -> object:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("store down")
        return real(self, item)

    monkeypatch.setattr(PolarWebhookProcessor, "process", flaky)
    failed = _polar_signed_post(client, secret, event, "msg-retry")
    assert failed.status_code == 500
    recovered = _polar_signed_post(client, secret, event, "msg-retry")
    assert recovered.status_code == 200
    assert recovered.json()["provider"] == "polar"
    again = _polar_signed_post(client, secret, event, "msg-retry")
    assert again.status_code == 200
    assert again.json()["detail"] == "already processed"
    assert calls["n"] == 2
    reset_user_store()
    reset_mail_provider(close_store=True)


# The holder starts a TestClient. Its lifespan runs before process(), and a loaded
# CI shard (many pytest processes) can spend longer than a few seconds there. A
# short wait then reports a missed rendezvous. Sixty seconds stays under the
# 300 s per-test ceiling.
_POLAR_IN_FLIGHT_SYNC_S = 60


def test_polar_in_flight_duplicate_is_retryable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A second worker that arrives during processing is told to retry."""
    from fluctara.billing.polar_webhook import PolarWebhookProcessor

    secret = "whsec_" + base64.b64encode(b"fedcba9876543210fedcba9876543210").decode()
    client = _polar_ready(monkeypatch, tmp_path, secret)
    event = {
        "type": "subscription.active",
        "data": {"id": "polar-flight", "metadata": {"user_id": "ghost-user"}},
    }
    entered = threading.Event()
    release = threading.Event()
    real = PolarWebhookProcessor.process

    def slow(self: PolarWebhookProcessor, item: object) -> object:
        entered.set()
        assert release.wait(_POLAR_IN_FLIGHT_SYNC_S), "in-flight holder was not released"
        return real(self, item)

    monkeypatch.setattr(PolarWebhookProcessor, "process", slow)
    holder: list[Response] = []
    first = TestClient(client.app, base_url="https://testserver", raise_server_exceptions=False)

    def run_first() -> None:
        holder.append(_polar_signed_post(first, secret, event, "msg-flight"))

    worker = threading.Thread(target=run_first)
    worker.start()
    assert entered.wait(_POLAR_IN_FLIGHT_SYNC_S), "in-flight holder did not enter process()"
    duplicate = _polar_signed_post(client, secret, event, "msg-flight")
    release.set()
    worker.join(_POLAR_IN_FLIGHT_SYNC_S)
    assert not worker.is_alive(), "in-flight holder was still running after join"
    assert len(holder) == 1, "in-flight holder did not record exactly one response"
    assert duplicate.status_code == 503, "in-flight duplicate status"
    assert duplicate.headers["retry-after"] == "2", "in-flight duplicate Retry-After"
    assert duplicate.json()["detail"] == "webhook is already being processed", (
        "in-flight duplicate detail"
    )
    assert holder[0].status_code == 200, "in-flight holder status"
    reset_user_store()
    reset_mail_provider(close_store=True)


def _enable_polar_mode(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Configure the engine into Polar mode with isolated databases."""
    monkeypatch.setenv("POLAR_ACCESS_TOKEN", "polar_test_token")
    monkeypatch.setenv("POLAR_PRODUCT_PRO_MONTHLY", "prod_pro_monthly")
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")


def test_polar_webhook_refused_without_signing_secret(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """In Polar mode with no signing secret the webhook is refused, not processed."""
    monkeypatch.delenv("POLAR_WEBHOOK_SECRET", raising=False)
    _enable_polar_mode(monkeypatch, tmp_path)
    billing_mod._engine = SubscriptionBilling()
    assert billing_mod._engine.provider == "polar"

    client = TestClient(create_app(), base_url="https://testserver")
    response = client.post(
        "/api/v1/billing/webhook",
        content=b'{"type":"subscription.active","data":{"id":"s1"}}',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 503
    assert response.json()["detail"] == "Polar webhook secret not configured"


def test_polar_webhook_rejects_invalid_signature(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A Polar event with a forged/absent signature is rejected at the boundary."""
    secret = "whsec_" + base64.b64encode(b"0123456789abcdef0123456789abcdef").decode()
    monkeypatch.setenv("POLAR_WEBHOOK_SECRET", secret)
    _enable_polar_mode(monkeypatch, tmp_path)
    billing_mod._engine = SubscriptionBilling()
    assert billing_mod._engine.provider == "polar"

    client = TestClient(create_app(), base_url="https://testserver")
    response = client.post(
        "/api/v1/billing/webhook",
        content=b'{"type":"subscription.active","data":{"id":"s1"}}',
        headers={
            "webhook-id": "msg_forged",
            "webhook-timestamp": "1700000000",
            "webhook-signature": "v1,Zm9yZ2VkLXNpZ25hdHVyZQ==",
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid webhook signature"


def _polar_signed_headers(secret: str, body: bytes, msg_id: str) -> dict[str, str]:
    """Sign ``body`` for ``msg_id`` now and return the standard-webhooks headers."""
    from datetime import UTC, datetime

    from standardwebhooks import Webhook

    ts = datetime.now(UTC)
    return {
        "webhook-id": msg_id,
        "webhook-timestamp": str(int(ts.timestamp())),
        "webhook-signature": Webhook(secret).sign(msg_id, ts, body.decode()),
        "Content-Type": "application/json",
    }


def test_polar_webhook_refuses_a_signed_fractional_timestamp(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A correctly signed event whose timestamp is not whole seconds is refused.

    The signature library reads the timestamp as a float and signs its whole
    seconds, so ``<seconds>.0`` verifies; the endpoint still requires integer
    seconds before it records the delivery.
    """
    secret = "whsec_" + base64.b64encode(b"0123456789abcdef0123456789abcdef").decode()
    monkeypatch.setenv("POLAR_WEBHOOK_SECRET", secret)
    _enable_polar_mode(monkeypatch, tmp_path)
    billing_mod._engine = SubscriptionBilling()
    body = b'{"type":"subscription.active","data":{"id":"s-frac"}}'
    headers = _polar_signed_headers(secret, body, "msg_frac")
    headers["webhook-timestamp"] += ".0"

    client = TestClient(create_app(), base_url="https://testserver")
    response = client.post("/api/v1/billing/webhook", content=body, headers=headers)

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid webhook signature"


def test_polar_webhook_refuses_a_signed_blank_delivery_id(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A correctly signed event whose delivery id is only whitespace is refused.

    The signature covers the id as sent, so a blank id verifies; without a real
    id the delivery cannot be deduplicated, so it is never processed.
    """
    secret = "whsec_" + base64.b64encode(b"0123456789abcdef0123456789abcdef").decode()
    monkeypatch.setenv("POLAR_WEBHOOK_SECRET", secret)
    _enable_polar_mode(monkeypatch, tmp_path)
    billing_mod._engine = SubscriptionBilling()
    body = b'{"type":"subscription.active","data":{"id":"s-blank"}}'

    client = TestClient(create_app(), base_url="https://testserver")
    response = client.post(
        "/api/v1/billing/webhook", content=body, headers=_polar_signed_headers(secret, body, " ")
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid webhook signature"


def test_polar_webhook_fails_closed_on_an_unknown_replay_state(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A replay claim in any state but the three known ones refuses the event.

    Fault injection at the store boundary: the claim answers a state no store
    should return, as a corrupted or future store could. The signed event must
    not be processed without a lease or deduplication.
    """
    from fluctara.billing.polar_webhook import PolarWebhookProcessor
    from fluctara.webhooks.replay_store import ReplayClaim

    secret = "whsec_" + base64.b64encode(b"0123456789abcdef0123456789abcdef").decode()
    monkeypatch.setenv("POLAR_WEBHOOK_SECRET", secret)
    _enable_polar_mode(monkeypatch, tmp_path)
    billing_mod._engine = SubscriptionBilling()
    monkeypatch.setattr(
        billing_mod, "claim_webhook_replay", lambda *_args, **_kwargs: ReplayClaim("expired", "")
    )
    processed: list[object] = []
    monkeypatch.setattr(
        PolarWebhookProcessor, "process", lambda _self, event: processed.append(event)
    )
    body = b'{"type":"subscription.active","data":{"id":"s-unknown-state"}}'

    client = TestClient(create_app(), base_url="https://testserver")
    response = client.post(
        "/api/v1/billing/webhook",
        content=body,
        headers=_polar_signed_headers(secret, body, "msg_x"),
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid webhook signature"
    assert processed == []


# ── 10. Billing mode (demo) ─────────────────────────────────────────


def test_billing_mode_demo() -> None:
    c = _fresh_client()
    r = c.get("/api/v1/billing/mode")
    assert r.status_code == 200
    d = r.json()
    assert d["live"] is False
    assert d["mode"] == "demo"


def test_billing_mode_builds_engine_lazily() -> None:
    billing_mod._engine = None
    c = _fresh_client()
    r = c.get("/api/v1/billing/mode")
    assert r.status_code == 200
    assert r.json()["provider"] == "demo"


# ── 11. Invalid tier rejection ───────────────────────────────────────


def test_invalid_tier_rejected() -> None:
    c = _fresh_client()
    r = c.post(
        "/api/v1/billing/checkout/session",
        json={"tier": "INVALID", "interval": "monthly"},
    )
    assert r.status_code == 422  # Pydantic validation


def test_invalid_interval_rejected() -> None:
    c = _fresh_client()
    r = c.post(
        "/api/v1/billing/checkout/session",
        json={"tier": "PREMIUM", "interval": "weekly"},
    )
    assert r.status_code == 422


# ── edge cases ───────────────────────────────────────────────────────


def test_complete_invalid_session() -> None:
    c = _fresh_client()
    r = _complete(c, "nonexistent_session_id")
    assert r.status_code == 404
    assert "detail" in r.json()


def test_complete_already_completed() -> None:
    c = _fresh_client()
    sid = _create_checkout(c).json()["session_id"]
    _complete(c, sid)

    r = _complete(c, sid)
    assert r.status_code == 404
    assert "detail" in r.json()


class _RevokingPolarBilling:
    """Polar-mode engine stand-in: revokes at once and records audited webhook events."""

    provider = "polar"
    polar_webhook_secret = "whsec_" + base64.b64encode(b"fedcba9876543210fedcba9876543210").decode()

    def __init__(self) -> None:
        self.audited: list[tuple[str, dict[str, object]]] = []
        self.invalidated: list[str] = []

    def get_subscription(self, user_id: str) -> dict[str, object]:
        """Return the live provider subscription captured before revocation."""
        return {
            "subscription_id": "polar-sub-revoke",
            "user_id": user_id,
            "tier": "PREMIUM",
            "status": "active",
            "interval": "monthly",
            "current_period_start": "2026-09-13T00:00:00+00:00",
            "current_period_end": "2026-10-13T00:00:00+00:00",
            "created_at": "2026-09-13T00:00:00+00:00",
        }

    def cancel_subscription(self, _: str) -> bool:
        """Report that the provider accepted the revocation."""
        return True

    def record_webhook(
        self, event_type: str, data: dict[str, object], result: dict[str, object]
    ) -> None:
        """Keep the audit payload the route produced."""
        self.audited.append((event_type, data))

    def invalidate_subscription(self, user_id: str) -> None:
        """Record that the route dropped the account's cached membership answer."""
        self.invalidated.append(user_id)


def test_polar_cancel_announces_the_end_of_access_once_with_the_provider_events(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Polar revokes immediately, so the notice must not promise access until the period end.

    Found in the Polar sandbox: the route queued "access remains available until" the
    period end for an immediate revocation. The customer's cancel and the provider's
    ``subscription.canceled`` and ``subscription.revoked`` events now yield one ended notice.
    """
    _enable_polar_mode(monkeypatch, tmp_path)
    reset_user_store()
    reset_mail_provider(close_store=True)
    engine = _RevokingPolarBilling()
    billing_mod._engine = cast(SubscriptionBilling, engine)
    user = get_user_store().create_user("polar-revoke@test.io", "Billing User", "supersecret1")
    client = TestClient(create_app(), base_url="https://testserver")
    client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"

    assert client.post("/api/v1/billing/subscription/cancel").json() == {"ok": True}
    ended = {
        "id": "polar-sub-revoke",
        "status": "canceled",
        "ended_at": "2026-09-13T16:29:21Z",
        "current_period_end": "2026-10-13T00:00:00+00:00",
        "metadata": {"user_id": user.id, "tier": "PREMIUM", "interval": "monthly"},
    }
    for event_type, msg_id in (
        ("subscription.canceled", "msg-c"),
        ("subscription.revoked", "msg-r"),
    ):
        response = _polar_signed_post(
            client, engine.polar_webhook_secret, {"type": event_type, "data": ended}, msg_id
        )
        assert response.json()["action"] == "subscription_ended_notified"
    # Each verified event naming the account drops its cached membership answer; an event
    # naming no account drops nothing.
    assert engine.invalidated == [user.id, user.id]
    anonymous = {"id": "polar-sub-anon", "status": "canceled", "metadata": {}}
    response = _polar_signed_post(
        client,
        engine.polar_webhook_secret,
        {"type": "subscription.updated", "data": anonymous},
        "msg-a",
    )
    assert response.json()["action"] == "ignored_no_user_reference"
    assert engine.invalidated == [user.id, user.id]

    with closing(sqlite3.connect(tmp_path / "mail.db")) as conn, conn:
        rows = conn.execute(
            "SELECT template_key, text_body FROM mail_outbox WHERE to_email = ?",
            ("polar-revoke@test.io",),
        ).fetchall()
    assert [row[0] for row in rows] == ["billing.subscription_ended"]
    assert "no longer available" in rows[0][1]
    assert engine.audited == [
        ("subscription.canceled", {"id": "msg-c", "object_id": "polar-sub-revoke"}),
        ("subscription.revoked", {"id": "msg-r", "object_id": "polar-sub-revoke"}),
        ("subscription.updated", {"id": "msg-a", "object_id": "polar-sub-anon"}),
    ]
    reset_user_store()
    reset_mail_provider(close_store=True)
