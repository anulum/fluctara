# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Billing

from __future__ import annotations

import hashlib
import hmac

import httpx
import pytest

from fluctara.billing.engine import WEBHOOK_TOLERANCE_S, BillingEngine
from fluctara.platform import user_store_provider
from fluctara.platform.store import UserStore


@pytest.fixture
def isolated_user_store(monkeypatch: pytest.MonkeyPatch) -> UserStore:
    monkeypatch.setenv("FLUCTARA_DB_PATH", ":memory:")
    user_store_provider.reset_user_store()
    store = user_store_provider.get_user_store()
    yield store
    user_store_provider.reset_user_store()


def _sign(secret: str, body: bytes, ts: int) -> str:
    digest = hmac.new(secret.encode(), f"{ts}".encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}"


class TestWebhookSignature:
    SECRET = "whsec_test_abc123"
    BODY = b'{"type":"customer.subscription.deleted"}'
    NOW = 1_700_000_000.0

    def _engine(self, monkeypatch: pytest.MonkeyPatch) -> BillingEngine:
        monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", self.SECRET)
        return BillingEngine()

    def test_valid_signature_accepted(self, monkeypatch):
        eng = self._engine(monkeypatch)
        header = _sign(self.SECRET, self.BODY, int(self.NOW))
        assert eng.verify_webhook_signature(self.BODY, header, now=self.NOW) is True

    def test_tampered_body_rejected(self, monkeypatch):
        eng = self._engine(monkeypatch)
        header = _sign(self.SECRET, self.BODY, int(self.NOW))
        assert eng.verify_webhook_signature(b'{"type":"forged"}', header, now=self.NOW) is False

    def test_wrong_secret_rejected(self, monkeypatch):
        eng = self._engine(monkeypatch)
        header = _sign("whsec_attacker", self.BODY, int(self.NOW))
        assert eng.verify_webhook_signature(self.BODY, header, now=self.NOW) is False

    def test_expired_timestamp_rejected(self, monkeypatch):
        eng = self._engine(monkeypatch)
        old = int(self.NOW - WEBHOOK_TOLERANCE_S - 1)
        header = _sign(self.SECRET, self.BODY, old)
        assert eng.verify_webhook_signature(self.BODY, header, now=self.NOW) is False

    def test_missing_or_malformed_header_rejected(self, monkeypatch):
        eng = self._engine(monkeypatch)
        assert eng.verify_webhook_signature(self.BODY, None, now=self.NOW) is False
        assert eng.verify_webhook_signature(self.BODY, "", now=self.NOW) is False
        assert eng.verify_webhook_signature(self.BODY, "v1=deadbeef", now=self.NOW) is False
        assert eng.verify_webhook_signature(self.BODY, "t=notanint,v1=x", now=self.NOW) is False

    def test_unconfigured_secret_rejects_everything(self):
        eng = BillingEngine()  # no STRIPE_WEBHOOK_SECRET
        assert eng.webhook_secret is None
        header = _sign(self.SECRET, self.BODY, int(self.NOW))
        assert eng.verify_webhook_signature(self.BODY, header, now=self.NOW) is False


def test_demo_mode_by_default():
    engine = BillingEngine()
    assert not engine.is_live


def test_create_checkout_session():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PREMIUM", "monthly")
    assert session.user_id == "u1"
    assert session.tier == "PREMIUM"
    assert session.interval == "monthly"
    assert session.amount_cents == 999  # $9.99
    assert session.status == "pending"
    assert "demo=true" in session.url


def test_create_checkout_yearly():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PREMIUM", "yearly")
    assert session.amount_cents == 9999  # $99.99


def test_create_checkout_pro():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PRO", "monthly")
    assert session.amount_cents == 1999  # $19.99


def test_complete_checkout():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PREMIUM")
    sub = engine.complete_checkout(session.session_id)
    assert sub is not None
    assert sub.user_id == "u1"
    assert sub.tier == "PREMIUM"
    assert sub.status == "active"
    assert sub.current_period_start != ""
    assert sub.current_period_end != ""


def test_complete_checkout_invalid_session():
    engine = BillingEngine()
    assert engine.complete_checkout("nonexistent") is None


def test_complete_checkout_already_completed():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PRO")
    engine.complete_checkout(session.session_id)
    assert engine.complete_checkout(session.session_id) is None


def test_get_subscription():
    engine = BillingEngine()
    assert engine.get_subscription("u1") is None

    session = engine.create_checkout_session("u1", "PREMIUM")
    engine.complete_checkout(session.session_id)

    sub = engine.get_subscription("u1")
    assert sub is not None
    assert sub["tier"] == "PREMIUM"
    assert sub["status"] == "active"


def test_cancel_subscription():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PRO")
    engine.complete_checkout(session.session_id)

    assert engine.cancel_subscription("u1") is True
    sub = engine.get_subscription("u1")
    assert sub["status"] == "canceled"
    assert sub["canceled_at"] is not None


def test_cancel_nonexistent():
    engine = BillingEngine()
    assert engine.cancel_subscription("nobody") is False


def test_cancel_already_canceled():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PREMIUM")
    engine.complete_checkout(session.session_id)
    engine.cancel_subscription("u1")
    assert engine.cancel_subscription("u1") is False


def test_get_invoices():
    engine = BillingEngine()
    assert engine.get_invoices("u1") == []

    session = engine.create_checkout_session("u1", "PREMIUM")
    engine.complete_checkout(session.session_id)

    invoices = engine.get_invoices("u1")
    assert len(invoices) == 1
    assert invoices[0]["amount_cents"] == 999
    assert invoices[0]["status"] == "paid"


def test_user_tier_default():
    engine = BillingEngine()
    assert engine.user_tier("u1") == "FREE"


def test_granted_access_email_gets_enterprise_without_paid_subscription(
    monkeypatch: pytest.MonkeyPatch,
    isolated_user_store: UserStore,
):
    user = isolated_user_store.create_user("founder@example.test", "Founder", "password")
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "founder@example.test")

    engine = BillingEngine()
    sub = engine.get_subscription(user.id)

    assert sub is not None
    assert sub["user_id"] == user.id
    assert sub["tier"] == "ENTERPRISE"
    assert sub["status"] == "active"
    assert sub["interval"] == "granted"
    assert sub["source"] == "granted_access"
    assert engine.user_tier(user.id) == "ENTERPRISE"


def test_pending_granted_access_email_does_not_grant_other_registered_users(
    monkeypatch: pytest.MonkeyPatch,
    isolated_user_store: UserStore,
):
    user = isolated_user_store.create_user("other@example.test", "Other", "password")
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "future@example.test")

    engine = BillingEngine()

    assert engine.get_subscription(user.id) is None
    assert engine.user_tier(user.id) == "FREE"


def test_json_granted_access_can_set_a_lower_tier(
    monkeypatch: pytest.MonkeyPatch,
    isolated_user_store: UserStore,
):
    user = isolated_user_store.create_user("advisor@example.test", "Advisor", "password")
    monkeypatch.setenv(
        "FLUCTARA_BILLING_GRANTED_ACCESS",
        '[{"email":"advisor@example.test","tier":"PRO","reason":"advisor"}]',
    )

    engine = BillingEngine()
    sub = engine.get_subscription(user.id)

    assert sub is not None
    assert sub["tier"] == "PRO"
    assert sub["metadata"]["reason"] == "advisor"


def test_user_tier_after_subscription():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PRO")
    engine.complete_checkout(session.session_id)
    assert engine.user_tier("u1") == "PRO"


def test_user_tier_after_cancel():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PREMIUM")
    engine.complete_checkout(session.session_id)
    engine.cancel_subscription("u1")
    assert engine.user_tier("u1") == "FREE"


def test_handle_webhook_checkout_completed():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PREMIUM")
    result = engine.handle_webhook(
        "checkout.session.completed",
        {"metadata": {"fluctara_session_id": session.session_id}},
    )
    assert result["action"] == "subscription_created"
    assert result["ok"] is True


def test_handle_webhook_subscription_deleted():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PRO")
    engine.complete_checkout(session.session_id)
    result = engine.handle_webhook(
        "customer.subscription.deleted",
        {"metadata": {"user_id": "u1"}},
    )
    assert result["action"] == "subscription_canceled"
    assert result["ok"] is True


def test_handle_webhook_unknown_event():
    engine = BillingEngine()
    result = engine.handle_webhook("charge.refunded", {})
    assert result["action"] == "ignored"


def test_get_checkout_session():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PREMIUM")
    retrieved = engine.get_checkout_session(session.session_id)
    assert retrieved is not None
    assert retrieved["tier"] == "PREMIUM"


def test_get_checkout_session_not_found():
    engine = BillingEngine()
    assert engine.get_checkout_session("fake") is None


def test_free_tier_zero_amount():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "FREE")
    assert session.amount_cents == 0


def test_polar_checkout_session_posts_user_metadata(monkeypatch):
    monkeypatch.setenv("POLAR_ACCESS_TOKEN", "polar_test_token")
    monkeypatch.setenv("POLAR_PRODUCT_PREMIUM_MONTHLY", "prod_premium_monthly")
    monkeypatch.setenv("POLAR_API_BASE", "https://polar.test")

    captured: dict[str, object] = {}

    def fake_post(
        url: str,
        *,
        headers: dict[str, str],
        json: dict[str, object],
        timeout: float,
    ) -> httpx.Response:
        captured.update({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return httpx.Response(
            201,
            json={"url": "https://buy.polar.sh/session", "amount": 999, "currency": "chf"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    engine = BillingEngine()
    session = engine.create_checkout_session("user-1", "PREMIUM", "monthly")

    assert engine.provider == "polar"
    assert session.url == "https://buy.polar.sh/session"
    assert session.amount_cents == 999
    assert session.currency == "chf"
    assert captured["url"] == "https://polar.test/v1/checkouts/"
    payload = captured["json"]
    assert isinstance(payload, dict)
    assert payload["products"] == ["prod_premium_monthly"]
    assert payload["external_customer_id"] == "user-1"
    assert payload["success_url"] == (
        "https://app.fluctara.com/membership?checkout=success&checkout_id={CHECKOUT_ID}"
    )
    metadata = payload["metadata"]
    assert isinstance(metadata, dict)
    assert metadata["user_id"] == "user-1"
    assert metadata["tier"] == "PREMIUM"
    assert metadata["interval"] == "monthly"
    assert metadata["fluctara_session_id"] == session.session_id


def test_polar_customer_state_maps_active_subscription_to_tier(monkeypatch):
    monkeypatch.setenv("POLAR_ACCESS_TOKEN", "polar_test_token")
    monkeypatch.setenv("POLAR_PRODUCT_PREMIUM_MONTHLY", "prod_premium_monthly")
    monkeypatch.setenv("POLAR_PRODUCT_PRO_YEARLY", "prod_pro_yearly")
    monkeypatch.setenv("POLAR_API_BASE", "https://polar.test")

    def fake_get(
        url: str,
        *,
        headers: dict[str, str],
        timeout: float,
    ) -> httpx.Response:
        assert url == "https://polar.test/v1/customers/external/user-1/state"
        assert headers["Authorization"].startswith("Bearer ")
        assert timeout == 10.0
        return httpx.Response(
            200,
            json={
                "id": "cust_1",
                "active_subscriptions": [
                    {
                        "id": "sub_premium",
                        "product_id": "prod_premium_monthly",
                        "status": "active",
                        "current_period_start": "2026-06-01T00:00:00Z",
                        "current_period_end": "2026-07-01T00:00:00Z",
                        "created_at": "2026-06-01T00:00:00Z",
                        "canceled_at": None,
                    },
                    {
                        "id": "sub_pro",
                        "product_id": "prod_pro_yearly",
                        "status": "active",
                        "current_period_start": "2026-06-01T00:00:00Z",
                        "current_period_end": "2027-06-01T00:00:00Z",
                        "created_at": "2026-06-01T00:00:00Z",
                        "canceled_at": None,
                    },
                ],
            },
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx, "get", fake_get)
    engine = BillingEngine()
    sub = engine.get_subscription("user-1")

    assert sub is not None
    assert sub["subscription_id"] == "sub_pro"
    assert sub["tier"] == "PRO"
    assert sub["interval"] == "yearly"
    assert engine.user_tier("user-1") == "PRO"


def test_polar_without_paid_subscription_falls_back_to_granted_access(
    monkeypatch: pytest.MonkeyPatch,
    isolated_user_store: UserStore,
):
    user = isolated_user_store.create_user("founder@example.test", "Founder", "password")
    monkeypatch.setenv("POLAR_ACCESS_TOKEN", "polar_test_token")
    monkeypatch.setenv("POLAR_PRODUCT_PREMIUM_MONTHLY", "prod_premium_monthly")
    monkeypatch.setenv("POLAR_API_BASE", "https://polar.test")
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "founder@example.test")

    def fake_get(
        url: str,
        *,
        headers: dict[str, str],
        timeout: float,
    ) -> httpx.Response:
        assert url == f"https://polar.test/v1/customers/external/{user.id}/state"
        return httpx.Response(
            200,
            json={"id": "cust_1", "active_subscriptions": []},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx, "get", fake_get)

    engine = BillingEngine()
    sub = engine.get_subscription(user.id)

    assert engine.provider == "polar"
    assert sub is not None
    assert sub["tier"] == "ENTERPRISE"
    assert sub["source"] == "granted_access"


def test_polar_cancel_revokes_active_subscription(monkeypatch):
    monkeypatch.setenv("POLAR_ACCESS_TOKEN", "polar_test_token")
    monkeypatch.setenv("POLAR_PRODUCT_PREMIUM_MONTHLY", "prod_premium_monthly")
    monkeypatch.setenv("POLAR_API_BASE", "https://polar.test")

    def fake_get(
        url: str,
        *,
        headers: dict[str, str],
        timeout: float,
    ) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "cust_1",
                "active_subscriptions": [
                    {
                        "id": "sub_premium",
                        "product_id": "prod_premium_monthly",
                        "status": "active",
                        "current_period_start": "2026-06-01T00:00:00Z",
                        "current_period_end": "2026-07-01T00:00:00Z",
                        "created_at": "2026-06-01T00:00:00Z",
                        "canceled_at": None,
                    }
                ],
            },
            request=httpx.Request("GET", url),
        )

    revoked: list[str] = []

    def fake_delete(
        url: str,
        *,
        headers: dict[str, str],
        timeout: float,
    ) -> httpx.Response:
        revoked.append(url)
        return httpx.Response(200, json={"id": "sub_premium"}, request=httpx.Request("DELETE", url))

    monkeypatch.setattr(httpx, "get", fake_get)
    monkeypatch.setattr(httpx, "delete", fake_delete)

    assert BillingEngine().cancel_subscription("user-1") is True
    assert revoked == ["https://polar.test/v1/subscriptions/sub_premium"]
