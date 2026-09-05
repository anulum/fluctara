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
import sqlite3
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest

from fluctara.billing.sqlite_store import SQLiteBillingStore
from fluctara.billing.subscriptions import (
    WEBHOOK_TOLERANCE_S,
    BillingProviderError,
    SubscriptionBilling,
)
from fluctara.platform import user_store_provider
from fluctara.platform.store import UserStore


@pytest.fixture
def isolated_user_store(monkeypatch: pytest.MonkeyPatch) -> Iterator[UserStore]:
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

    def _engine(self, monkeypatch: pytest.MonkeyPatch) -> SubscriptionBilling:
        monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", self.SECRET)
        return SubscriptionBilling()

    def test_valid_signature_accepted(self, monkeypatch: pytest.MonkeyPatch) -> None:
        eng = self._engine(monkeypatch)
        header = _sign(self.SECRET, self.BODY, int(self.NOW))
        assert eng.verify_webhook_signature(self.BODY, header, now=self.NOW) is True

    def test_tampered_body_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        eng = self._engine(monkeypatch)
        header = _sign(self.SECRET, self.BODY, int(self.NOW))
        assert eng.verify_webhook_signature(b'{"type":"forged"}', header, now=self.NOW) is False

    def test_wrong_secret_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        eng = self._engine(monkeypatch)
        header = _sign("whsec_attacker", self.BODY, int(self.NOW))
        assert eng.verify_webhook_signature(self.BODY, header, now=self.NOW) is False

    def test_expired_timestamp_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        eng = self._engine(monkeypatch)
        old = int(self.NOW - WEBHOOK_TOLERANCE_S - 1)
        header = _sign(self.SECRET, self.BODY, old)
        assert eng.verify_webhook_signature(self.BODY, header, now=self.NOW) is False

    def test_missing_or_malformed_header_rejected(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        eng = self._engine(monkeypatch)
        assert eng.verify_webhook_signature(self.BODY, None, now=self.NOW) is False
        assert eng.verify_webhook_signature(self.BODY, "", now=self.NOW) is False
        assert eng.verify_webhook_signature(self.BODY, "v1=deadbeef", now=self.NOW) is False
        assert eng.verify_webhook_signature(self.BODY, "t=notanint,v1=x", now=self.NOW) is False

    def test_unconfigured_secret_rejects_everything(self) -> None:
        eng = SubscriptionBilling()  # no STRIPE_WEBHOOK_SECRET
        assert eng.webhook_secret is None
        header = _sign(self.SECRET, self.BODY, int(self.NOW))
        assert eng.verify_webhook_signature(self.BODY, header, now=self.NOW) is False


def test_demo_mode_by_default() -> None:
    engine = SubscriptionBilling()
    assert not engine.is_live


def test_create_checkout_session() -> None:
    engine = SubscriptionBilling()
    session = engine.create_checkout_session("u1", "PREMIUM", "monthly")
    assert session.user_id == "u1"
    assert session.tier == "PREMIUM"
    assert session.interval == "monthly"
    assert session.amount_cents == 999
    assert session.currency == "chf"
    assert session.status == "pending"
    assert "demo=true" in session.url


def test_create_checkout_yearly() -> None:
    engine = SubscriptionBilling()
    session = engine.create_checkout_session("u1", "PREMIUM", "yearly")
    assert session.amount_cents == 9999
    assert session.currency == "chf"


def test_create_checkout_pro() -> None:
    engine = SubscriptionBilling()
    session = engine.create_checkout_session("u1", "PRO", "monthly")
    assert session.amount_cents == 1999
    assert session.currency == "chf"


def test_complete_checkout() -> None:
    engine = SubscriptionBilling()
    session = engine.create_checkout_session("u1", "PREMIUM")
    sub = engine.complete_checkout(session.session_id)
    assert sub is not None
    assert sub.user_id == "u1"
    assert sub.tier == "PREMIUM"
    assert sub.status == "active"
    assert sub.current_period_start != ""
    assert sub.current_period_end != ""
    assert engine.get_invoices("u1")[0]["currency"] == session.currency


@pytest.mark.parametrize("currency", ["usd", "eur", "chf"])
def test_completed_invoice_preserves_persisted_checkout_currency(
    currency: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reopening a legacy checkout must not re-denominate the customer's invoice."""
    db_path = str(tmp_path / "billing.db")
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", db_path)
    store = SQLiteBillingStore(db_path)
    store.upsert_checkout_session(
        {
            "session_id": "legacy-checkout",
            "user_id": "legacy-user",
            "tier": "PREMIUM",
            "interval": "monthly",
            "amount_cents": 999,
            "currency": currency,
            "url": "/billing/success",
            "status": "pending",
            "created_at": "2026-08-01T00:00:00+00:00",
        }
    )
    store.close()
    engine = SubscriptionBilling()
    assert engine.complete_checkout("legacy-checkout", owner="legacy-user") is not None
    invoice = engine.get_invoices("legacy-user")[0]
    assert invoice["currency"] == currency
    assert invoice["amount_cents"] == 999
    assert engine.complete_checkout("legacy-checkout", owner="legacy-user") is None
    assert len(engine.get_invoices("legacy-user")) == 1


def test_complete_checkout_invalid_session() -> None:
    engine = SubscriptionBilling()
    assert engine.complete_checkout("nonexistent") is None


def test_complete_checkout_already_completed() -> None:
    engine = SubscriptionBilling()
    session = engine.create_checkout_session("u1", "PRO")
    engine.complete_checkout(session.session_id)
    assert engine.complete_checkout(session.session_id) is None


def test_get_subscription() -> None:
    engine = SubscriptionBilling()
    assert engine.get_subscription("u1") is None

    session = engine.create_checkout_session("u1", "PREMIUM")
    engine.complete_checkout(session.session_id)

    sub = engine.get_subscription("u1")
    assert sub is not None
    assert sub["tier"] == "PREMIUM"
    assert sub["status"] == "active"


def test_cancel_subscription() -> None:
    engine = SubscriptionBilling()
    session = engine.create_checkout_session("u1", "PRO")
    engine.complete_checkout(session.session_id)

    assert engine.cancel_subscription("u1") is True
    sub = engine.get_subscription("u1")
    assert sub is not None
    assert sub["status"] == "canceled"
    assert sub["canceled_at"] is not None


def test_cancel_nonexistent() -> None:
    engine = SubscriptionBilling()
    assert engine.cancel_subscription("nobody") is False


def test_cancel_already_canceled() -> None:
    engine = SubscriptionBilling()
    session = engine.create_checkout_session("u1", "PREMIUM")
    engine.complete_checkout(session.session_id)
    engine.cancel_subscription("u1")
    assert engine.cancel_subscription("u1") is False


def test_get_invoices() -> None:
    engine = SubscriptionBilling()
    assert engine.get_invoices("u1") == []

    session = engine.create_checkout_session("u1", "PREMIUM")
    engine.complete_checkout(session.session_id)

    invoices = engine.get_invoices("u1")
    assert len(invoices) == 1
    assert invoices[0]["amount_cents"] == 999
    assert invoices[0]["status"] == "paid"


def test_checkout_subscription_invoice_survive_engine_restart(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)

    session = SubscriptionBilling().create_checkout_session("u1", "PREMIUM", "monthly")
    subscription = SubscriptionBilling().complete_checkout(session.session_id)

    assert subscription is not None

    restarted = SubscriptionBilling()
    persisted_session = restarted.get_checkout_session(session.session_id)
    assert persisted_session is not None
    assert persisted_session["status"] == "completed"

    persisted_subscription = restarted.get_subscription("u1")
    assert persisted_subscription is not None
    assert persisted_subscription["tier"] == "PREMIUM"
    assert persisted_subscription["status"] == "active"

    invoices = restarted.get_invoices("u1")
    assert len(invoices) == 1
    assert invoices[0]["subscription_id"] == subscription.subscription_id
    assert invoices[0]["amount_cents"] == 999


def test_user_tier_default() -> None:
    engine = SubscriptionBilling()
    assert engine.user_tier("u1") == "FREE"


def test_granted_access_email_gets_enterprise_without_paid_subscription(
    monkeypatch: pytest.MonkeyPatch,
    isolated_user_store: UserStore,
) -> None:
    user = isolated_user_store.create_user("founder@example.test", "Founder", "password")
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "founder@example.test")

    engine = SubscriptionBilling()
    sub = engine.get_subscription(user.id)

    assert sub is not None
    assert sub["user_id"] == user.id
    assert sub["tier"] == "ENTERPRISE"
    assert sub["status"] == "active"
    assert sub["interval"] == "granted"
    assert sub["source"] == "granted_access"
    assert engine.user_tier(user.id) == "ENTERPRISE"


def test_granted_access_survives_env_removal_through_billing_database(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_user_store: UserStore,
) -> None:
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    user = isolated_user_store.create_user("founder@example.test", "Founder", "password")
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "founder@example.test")

    seeded = SubscriptionBilling()
    assert seeded.user_tier(user.id) == "ENTERPRISE"

    monkeypatch.delenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", raising=False)
    restarted = SubscriptionBilling()
    sub = restarted.get_subscription(user.id)

    assert sub is not None
    assert sub["tier"] == "ENTERPRISE"
    assert sub["source"] == "granted_access"
    assert restarted.granted_access_count == 1


def test_pending_granted_access_email_does_not_grant_other_registered_users(
    monkeypatch: pytest.MonkeyPatch,
    isolated_user_store: UserStore,
) -> None:
    user = isolated_user_store.create_user("other@example.test", "Other", "password")
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "future@example.test")

    engine = SubscriptionBilling()

    assert engine.get_subscription(user.id) is None
    assert engine.user_tier(user.id) == "FREE"


def test_json_granted_access_can_set_a_lower_tier(
    monkeypatch: pytest.MonkeyPatch,
    isolated_user_store: UserStore,
) -> None:
    user = isolated_user_store.create_user("advisor@example.test", "Advisor", "password")
    monkeypatch.setenv(
        "FLUCTARA_BILLING_GRANTED_ACCESS",
        '[{"email":"advisor@example.test","tier":"PRO","reason":"advisor"}]',
    )

    engine = SubscriptionBilling()
    sub = engine.get_subscription(user.id)

    assert sub is not None
    assert sub["tier"] == "PRO"
    assert sub["metadata"]["reason"] == "advisor"


def test_user_tier_after_subscription() -> None:
    engine = SubscriptionBilling()
    session = engine.create_checkout_session("u1", "PRO")
    engine.complete_checkout(session.session_id)
    assert engine.user_tier("u1") == "PRO"


def test_user_tier_after_cancel() -> None:
    engine = SubscriptionBilling()
    session = engine.create_checkout_session("u1", "PREMIUM")
    engine.complete_checkout(session.session_id)
    engine.cancel_subscription("u1")
    assert engine.user_tier("u1") == "PREMIUM"


def test_handle_webhook_checkout_completed() -> None:
    engine = SubscriptionBilling()
    session = engine.create_checkout_session("u1", "PREMIUM")
    result = engine.handle_webhook(
        "checkout.session.completed",
        {"metadata": {"fluctara_session_id": session.session_id}},
    )
    assert result["action"] == "subscription_created"
    assert result["ok"] is True


def test_handle_webhook_subscription_deleted() -> None:
    engine = SubscriptionBilling()
    session = engine.create_checkout_session("u1", "PRO")
    engine.complete_checkout(session.session_id)
    result = engine.handle_webhook(
        "customer.subscription.deleted",
        {"metadata": {"user_id": "u1"}},
    )
    assert result["action"] == "subscription_canceled"
    assert result["ok"] is True


def test_handle_webhook_unknown_event() -> None:
    engine = SubscriptionBilling()
    result = engine.handle_webhook("charge.refunded", {})
    assert result["action"] == "ignored"


def test_handle_webhook_invoice_payment_failed() -> None:
    engine = SubscriptionBilling()
    result = engine.handle_webhook(
        "invoice.payment_failed",
        {"id": "in_failed_123", "metadata": {"user_id": "u1"}},
    )
    assert result["action"] == "payment_failed_recorded"
    assert result["ok"] is True


def test_webhook_events_are_persisted_idempotently(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    billing_db = tmp_path / "billing.db"
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_db))
    engine = SubscriptionBilling()
    event = {"id": "evt_invoice_1", "metadata": {"user_id": "u1"}}

    first = engine.handle_webhook("invoice.paid", event)
    second = SubscriptionBilling().handle_webhook("invoice.paid", event)

    assert first["action"] == "invoice_recorded"
    assert first["ok"] is True
    assert second["action"] == "invoice_recorded"
    assert second["ok"] is True

    with sqlite3.connect(billing_db) as conn:
        row = conn.execute("SELECT COUNT(*) FROM webhook_events").fetchone()
    assert row is not None
    count = row[0]
    assert count == 1


def test_get_checkout_session() -> None:
    engine = SubscriptionBilling()
    session = engine.create_checkout_session("u1", "PREMIUM")
    retrieved = engine.get_checkout_session(session.session_id)
    assert retrieved is not None
    assert retrieved["tier"] == "PREMIUM"


def test_get_checkout_session_not_found() -> None:
    engine = SubscriptionBilling()
    assert engine.get_checkout_session("fake") is None


@pytest.mark.parametrize("tier", ["FREE", "ENTERPRISE", "STARTER", "UNKNOWN"])
def test_non_self_service_tiers_do_not_create_checkout(tier: str) -> None:
    engine = SubscriptionBilling()
    with pytest.raises(ValueError):
        engine.create_checkout_session("u1", tier)
    assert engine.get_subscription("u1") is None


def test_polar_checkout_session_posts_user_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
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
    engine = SubscriptionBilling()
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


def test_polar_customer_state_maps_active_subscription_to_tier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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
    engine = SubscriptionBilling()
    sub = engine.get_subscription("user-1")

    assert sub is not None
    assert sub["subscription_id"] == "sub_pro"
    assert sub["tier"] == "PRO"
    assert sub["interval"] == "yearly"
    assert engine.user_tier("user-1") == "PRO"


def test_polar_without_paid_subscription_falls_back_to_granted_access(
    monkeypatch: pytest.MonkeyPatch,
    isolated_user_store: UserStore,
) -> None:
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

    engine = SubscriptionBilling()
    sub = engine.get_subscription(user.id)

    assert engine.provider == "polar"
    assert sub is not None
    assert sub["tier"] == "ENTERPRISE"
    assert sub["source"] == "granted_access"


def test_polar_cancel_revokes_active_subscription(monkeypatch: pytest.MonkeyPatch) -> None:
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

    assert SubscriptionBilling().cancel_subscription("user-1") is True
    assert revoked == ["https://polar.test/v1/subscriptions/sub_premium"]


# ---------------------------------------------------------------------------
# _stripe_checkout — live-mode Stripe SDK path + no-stripe (ImportError) fallback.
# Relocated from the dissolved test_coverage_push.py bucket: the SOLE cover of the
# live checkout path (every other billing test runs in demo mode, is_live False),
# exercising the Stripe SDK at its import boundary.
# ---------------------------------------------------------------------------


class TestBillingStripeCheckoutFallback:
    """Exercise the _stripe_checkout method when stripe-python is not installed."""

    def test_stripe_checkout_import_error_is_unavailable(self) -> None:
        """A missing live dependency must never fabricate a demo checkout."""
        from fluctara.billing.subscriptions import SubscriptionBilling
        from fluctara.platform.membership import Tier

        engine = SubscriptionBilling()
        # Force live mode by setting a key
        engine._stripe_key = "sk_test_fake"

        # Patch builtins.__import__ to raise ImportError for stripe
        original_import: Any = (
            __builtins__.__import__ if hasattr(__builtins__, "__import__") else __import__
        )

        def mock_import(name: Any, *args: object, **kwargs: object) -> Any:
            if name == "stripe":
                raise ImportError("No module named 'stripe'")
            return original_import(name, *args, **kwargs)

        with (
            patch("builtins.__import__", side_effect=mock_import),
            pytest.raises(BillingProviderError, match="dependency is unavailable"),
        ):
            engine._stripe_checkout("user1", Tier.PREMIUM, "monthly", 999, "", "")

    def test_stripe_checkout_live_mode_creates_real_session(self) -> None:
        """When stripe is importable, _stripe_checkout calls stripe.checkout.Session.create."""
        from fluctara.billing.subscriptions import SubscriptionBilling
        from fluctara.platform.membership import Tier

        engine = SubscriptionBilling()
        engine._stripe_key = "sk_test_fake"

        mock_stripe = MagicMock()
        mock_session = MagicMock()
        mock_session.url = "https://checkout.stripe.com/test123"
        mock_stripe.checkout.Session.create.return_value = mock_session

        with patch.dict(sys.modules, {"stripe": mock_stripe}):
            url = engine._stripe_checkout(
                "user1",
                Tier.PRO,
                "yearly",
                19999,
                "https://example.com/success",
                "https://example.com/cancel",
            )

        assert url == "https://checkout.stripe.com/test123"
        mock_stripe.checkout.Session.create.assert_called_once()
        call_kwargs = mock_stripe.checkout.Session.create.call_args
        assert call_kwargs.kwargs["mode"] == "subscription"
        assert call_kwargs.kwargs["line_items"][0]["price_data"]["currency"] == "chf"
        assert call_kwargs.kwargs["success_url"] == "https://example.com/success"
        assert call_kwargs.kwargs["cancel_url"] == "https://example.com/cancel"

    @pytest.mark.parametrize("url", [None, "", 123, True, {"url": "https://checkout.stripe.com"}])
    def test_stripe_checkout_session_url_invalid_is_unavailable(self, url: object) -> None:
        """Missing or non-string provider URLs cannot become checkout redirects."""
        from fluctara.billing.subscriptions import SubscriptionBilling
        from fluctara.platform.membership import Tier

        engine = SubscriptionBilling()
        engine._stripe_key = "sk_test_fake"

        mock_stripe = MagicMock()
        mock_session = MagicMock()
        mock_session.url = url
        mock_stripe.checkout.Session.create.return_value = mock_session

        with (
            patch.dict(sys.modules, {"stripe": mock_stripe}),
            pytest.raises(BillingProviderError, match="URL is unavailable"),
        ):
            engine._stripe_checkout("u1", Tier.PREMIUM, "monthly", 999, "", "")

    def test_stripe_checkout_default_urls(self) -> None:
        """When success/cancel URLs are empty, defaults are used."""
        from fluctara.billing.subscriptions import SubscriptionBilling
        from fluctara.platform.membership import Tier

        engine = SubscriptionBilling()
        engine._stripe_key = "sk_test_fake"

        mock_stripe = MagicMock()
        mock_session = MagicMock()
        mock_session.url = "https://checkout.stripe.com/test"
        mock_stripe.checkout.Session.create.return_value = mock_session

        with patch.dict(sys.modules, {"stripe": mock_stripe}):
            engine._stripe_checkout("u1", Tier.PRO, "monthly", 1999, "", "")

        call_kwargs = mock_stripe.checkout.Session.create.call_args.kwargs
        assert "fluctara.com" in call_kwargs["success_url"]
        assert "fluctara.com" in call_kwargs["cancel_url"]

    def test_stripe_checkout_interval_mapping(self) -> None:
        """Monthly interval maps to 'month', yearly to 'year'."""
        from fluctara.billing.subscriptions import SubscriptionBilling
        from fluctara.platform.membership import Tier

        engine = SubscriptionBilling()
        engine._stripe_key = "sk_test_fake"

        mock_stripe = MagicMock()
        mock_session = MagicMock()
        mock_session.url = "https://stripe.com/test"
        mock_stripe.checkout.Session.create.return_value = mock_session

        with patch.dict(sys.modules, {"stripe": mock_stripe}):
            engine._stripe_checkout("u1", Tier.PREMIUM, "monthly", 999, "", "")
        line_items = mock_stripe.checkout.Session.create.call_args.kwargs["line_items"]
        assert line_items[0]["price_data"]["recurring"]["interval"] == "month"

        mock_stripe.reset_mock()
        mock_stripe.checkout.Session.create.return_value = mock_session

        with patch.dict(sys.modules, {"stripe": mock_stripe}):
            engine._stripe_checkout("u1", Tier.PREMIUM, "yearly", 9999, "", "")
        line_items = mock_stripe.checkout.Session.create.call_args.kwargs["line_items"]
        assert line_items[0]["price_data"]["recurring"]["interval"] == "year"

    def test_live_mode_checkout_uses_stripe_checkout(self) -> None:
        """create_checkout_session delegates to _stripe_checkout when is_live is True."""
        from fluctara.billing.subscriptions import SubscriptionBilling

        engine = SubscriptionBilling()
        engine._stripe_key = "sk_test_fake"
        assert engine.is_live

        with patch.object(
            engine, "_stripe_checkout", return_value="https://checkout.stripe.com/sess"
        ) as mock_sc:
            session = engine.create_checkout_session(
                "u1",
                "PRO",
                "monthly",
                success_url="https://app.fluctara.com/ok",
                cancel_url="https://app.fluctara.com/no",
            )

        mock_sc.assert_called_once()
        assert session.url == "https://checkout.stripe.com/sess"
