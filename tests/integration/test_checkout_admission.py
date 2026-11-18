# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Checkout activation boundaries
"""Real billing routes must not turn missing payment configuration into access."""

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing
from fluctara.api.v1.commerce_unavailable import ACTIVATION_BY_PROVIDER, CHECKOUT_UNAVAILABLE
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

BASE = "/api/v1/billing"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    with TestClient(create_app()) as client:
        client.headers["Authorization"] = f"Bearer {create_token('checkout-test', _AUTH_SECRET)}"
        yield client


def test_enterprise_is_not_self_service(client: TestClient) -> None:
    result = client.post(BASE + "/checkout/session", json={"tier": "ENTERPRISE"})
    assert result.status_code == 422
    assert client.get(BASE + "/tier").json() == {"tier": "FREE"}


@pytest.mark.parametrize("provider", ["stripe", "polar"])
def test_live_checkout_cannot_be_completed_by_customer(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    pending = client.post(BASE + "/checkout/session", json={"tier": "PREMIUM"}).json()
    # Persisted checkout and engine restart simulate a switch out of demo mode.
    if provider == "stripe":
        monkeypatch.setenv("STRIPE_SECRET_KEY", "test-key")
    else:
        monkeypatch.setenv("POLAR_ACCESS_TOKEN", "test-key")
        monkeypatch.setenv("POLAR_PRODUCT_PREMIUM_MONTHLY", "test-product")
    engine = SubscriptionBilling()
    monkeypatch.setattr(billing, "_engine", engine)
    response = client.post(BASE + "/checkout/complete/" + pending["session_id"])
    assert response.status_code == 503
    assert response.json()["detail"] == ACTIVATION_BY_PROVIDER
    stored = engine.get_checkout_session(pending["session_id"])
    assert stored is not None
    assert stored["status"] == "pending"
    assert engine.get_invoices("checkout-test") == []
    # Reading raw persisted subscription state avoids any provider network call.
    from fluctara.billing.sqlite_store import SQLiteBillingStore
    from fluctara.config import billing_db_path

    store = SQLiteBillingStore(billing_db_path())
    try:
        assert store.get_latest_subscription_for_user("checkout-test") is None
    finally:
        store.close()


def test_production_cannot_create_or_complete_demo_checkout(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    pending = client.post(BASE + "/checkout/session", json={"tier": "PREMIUM"}).json()
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    create = client.post(BASE + "/checkout/session", json={"tier": "PRO"})
    complete = client.post(BASE + "/checkout/complete/" + pending["session_id"])
    assert (create.status_code, create.json()["detail"]) == (503, CHECKOUT_UNAVAILABLE)
    assert (complete.status_code, complete.json()["detail"]) == (503, ACTIVATION_BY_PROVIDER)
    engine = billing._engine
    assert engine is not None
    stored = engine.get_checkout_session(pending["session_id"])
    assert stored is not None
    assert stored["status"] == "pending"
    assert engine.get_invoices("checkout-test") == []


def test_missing_stripe_sdk_cannot_fabricate_checkout(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STRIPE_SECRET_KEY", "test-key")
    monkeypatch.setitem(sys.modules, "stripe", None)
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    response = client.post(BASE + "/checkout/session", json={"tier": "PREMIUM"})
    assert response.status_code == 503
    assert "session_id" not in response.json()
    assert client.get(BASE + "/tier").json() == {"tier": "FREE"}


def test_verified_live_webhook_activates_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib
    import hmac
    import json
    import time

    pending = client.post(BASE + "/checkout/session", json={"tier": "PREMIUM"}).json()
    monkeypatch.setenv("STRIPE_SECRET_KEY", "test-key")
    secret = "local-webhook-test"
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", secret)
    engine = SubscriptionBilling()
    monkeypatch.setattr(billing, "_engine", engine)
    body = json.dumps(
        {
            "type": "checkout.session.completed",
            "data": {"object": {"metadata": {"fluctara_session_id": pending["session_id"]}}},
        }
    ).encode()
    timestamp = str(int(time.time()))
    signature = hmac.new(
        secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256
    ).hexdigest()
    for _ in range(2):
        response = client.post(
            BASE + "/webhook",
            content=body,
            headers={
                "Stripe-Signature": f"t={timestamp},v1={signature}",
                "Content-Type": "application/json",
            },
        )
        assert response.status_code == 200
    assert engine.user_tier("checkout-test") == "PREMIUM"
    assert len(engine.get_invoices("checkout-test")) == 1
    stored = engine.get_checkout_session(pending["session_id"])
    assert stored is not None
    assert stored["status"] == "completed"
