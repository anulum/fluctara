# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Commerce Checkout Unit Tests
"""Polar sandbox parsing, fail-closed configuration, and contract guards."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from standardwebhooks import Webhook

from fluctara.api.v1 import order_checkout as checkout_api
from fluctara.commerce.fulfilment import CommerceFulfilment
from fluctara.commerce.provider import (
    CheckoutEnvironment,
    CommerceProviderError,
    PolarProvider,
    PolarSandboxProvider,
    _polar_event,
)
from fluctara.commerce.store import (
    CommerceConflictError,
    CommerceNotFoundError,
    CommerceTransitionError,
)
from fluctara.config import commerce_polar_product_map
from fluctara.contracts.checkout import (
    CheckoutSession,
    CheckoutState,
    EventJournalEntry,
    JournalState,
)

NOW = datetime(2026, 8, 9, tzinfo=UTC)
SECRET = "whsec_" + base64.b64encode(b"unit-checkout-secret-material!!!").decode()


def _order_data(**updates: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "provider-order",
        "paid": True,
        "currency": "chf",
        "subtotal_amount": 4900,
        "tax_amount": 350,
        "total_amount": 4900,
        "refunded_amount": 0,
        "invoice_number": "INV-1",
        "is_invoice_generated": True,
        "checkout_id": "provider-checkout",
        "product_id": "provider-product",
        "customer": {
            "email": "buyer@example.com",
            "email_verified": True,
        },
        "created_at": NOW.isoformat(),
        "modified_at": NOW.isoformat(),
        "metadata": {
            "fluctara_order_id": "order-1",
            "fluctara_attempt_id": "attempt-1",
        },
    }
    data.update(updates)
    return data


def _provider(transport: httpx.BaseTransport | None = None) -> PolarSandboxProvider:
    return PolarSandboxProvider(
        access_token="token",
        webhook_secret=SECRET,
        success_url="https://fluctara.com/success",
        return_url="https://fluctara.com/return",
        client=httpx.Client(transport=transport) if transport else None,
    )


def configured_provider(**overrides: object) -> object:
    settings: dict[str, object] = {
        "access_token": "token",
        "webhook_secret": SECRET,
        "success_url": "https://fluctara.com/success",
        "return_url": "https://fluctara.com/return",
    }
    settings.update(overrides)
    return PolarSandboxProvider(**settings)  # type: ignore[arg-type]


def test_provider_refuses_incomplete_or_unsafe_configuration() -> None:
    with pytest.raises(CommerceProviderError, match="credentials"):
        configured_provider(access_token="")
    with pytest.raises(CommerceProviderError, match="HTTPS"):
        configured_provider(success_url="http://fluctara.com/success")


def test_provider_exposes_environment_bound_checkout_origin() -> None:
    sandbox = _provider()
    production = PolarProvider(
        access_token="token",
        webhook_secret=SECRET,
        success_url="https://fluctara.com/success",
        return_url="https://fluctara.com/return",
        environment=CheckoutEnvironment.PRODUCTION,
    )

    assert sandbox.environment is CheckoutEnvironment.SANDBOX
    assert sandbox.checkout_origin == "https://sandbox.polar.sh"
    assert production.environment is CheckoutEnvironment.PRODUCTION
    assert production.checkout_origin == "https://polar.sh"


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(503), "could not be created"),
        (httpx.Response(201, json=[]), "response is invalid"),
        (httpx.Response(201, json={"id": "only-id"}), "response is incomplete"),
    ],
)
def test_create_checkout_rejects_provider_failures(response: httpx.Response, message: str) -> None:
    provider = _provider(httpx.MockTransport(lambda request: response))
    with pytest.raises(CommerceProviderError, match=message):
        provider.create_checkout(
            product_id="provider-product",
            currency="CHF",
            external_customer_id="alice",
            order_id="order-1",
            attempt_id="attempt-1",
        )


def test_create_checkout_uses_exact_sandbox_contract() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "sandbox-api.polar.sh"
        assert request.headers["authorization"] == "Bearer token"
        body = json.loads(request.content)
        assert body["metadata"] == {
            "fluctara_order_id": "order-1",
            "fluctara_attempt_id": "attempt-1",
        }
        assert body["currency"] == "chf"
        return httpx.Response(
            201,
            json={
                "id": "provider-checkout",
                "url": "https://sandbox.polar.sh/checkout/polar_c_1",
                "expires_at": NOW.isoformat(),
                "product_id": "provider-product",
                "currency": "chf",
            },
        )

    result = _provider(httpx.MockTransport(handler)).create_checkout(
        product_id="provider-product",
        currency="CHF",
        external_customer_id="alice",
        order_id="order-1",
        attempt_id="attempt-1",
    )
    assert result["id"] == "provider-checkout"


def test_guest_checkout_prefills_verified_purchase_email() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["external_customer_id"] == "purchase-opaque"
        assert body["customer_email"] == "buyer@example.com"
        return httpx.Response(
            201,
            json={
                "id": "provider-checkout",
                "url": "https://sandbox.polar.sh/checkout/polar_c_1",
                "expires_at": NOW.isoformat(),
                "product_id": "provider-product",
                "currency": "chf",
            },
        )

    result = _provider(httpx.MockTransport(handler)).create_checkout(
        product_id="provider-product",
        currency="CHF",
        external_customer_id="purchase-opaque",
        customer_email="buyer@example.com",
        order_id="order-1",
        attempt_id="attempt-1",
    )
    assert result["id"] == "provider-checkout"


@pytest.mark.parametrize(
    "checkout_url",
    [
        "http://sandbox.polar.sh/checkout/polar_c_one",
        "https://polar.sh/checkout/polar_c_one",
        "https://sandbox.polar.sh:444/checkout/one",
        "https://user@sandbox.polar.sh/checkout/polar_c_one",
        "https://user:pass@sandbox.polar.sh/checkout/polar_c_one",
        "https://sandbox.polar.sh/checkout/polar_c_one?next=bad",
        "https://sandbox.polar.sh/checkout/polar_c_one#bad",
        "https://sandbox.polar.sh/not-checkout/one",
        "https://sandbox.polar.sh:invalid/checkout/one",
    ],
)
def test_create_checkout_rejects_unsafe_redirect_url(checkout_url: str) -> None:
    response = httpx.Response(
        201,
        json={
            "id": "provider-checkout",
            "url": checkout_url,
            "expires_at": NOW.isoformat(),
            "product_id": "provider-product",
            "currency": "chf",
        },
    )
    provider = _provider(httpx.MockTransport(lambda request: response))
    with pytest.raises(CommerceProviderError, match="response URL is invalid"):
        provider.create_checkout(
            product_id="provider-product",
            currency="CHF",
            external_customer_id="alice",
            order_id="order-1",
            attempt_id="attempt-1",
        )


def test_create_checkout_rejects_invalid_or_mismatched_currency() -> None:
    provider = _provider(
        httpx.MockTransport(
            lambda request: httpx.Response(
                201,
                json={
                    "id": "provider-checkout",
                    "url": "https://sandbox.polar.sh/checkout/polar_c_1",
                    "expires_at": NOW.isoformat(),
                    "product_id": "provider-product",
                    "currency": "usd",
                },
            )
        )
    )
    with pytest.raises(CommerceProviderError, match="currency is invalid"):
        provider.create_checkout(
            product_id="provider-product",
            currency="EU",
            external_customer_id="alice",
            order_id="order-1",
            attempt_id="attempt-1",
        )
    with pytest.raises(CommerceProviderError, match="unexpected currency"):
        provider.create_checkout(
            product_id="provider-product",
            currency="EUR",
            external_customer_id="alice",
            order_id="order-1",
            attempt_id="attempt-1",
        )


def test_verified_event_uses_real_standard_webhooks_signature() -> None:
    provider = _provider()
    event = {
        "id": "evt-1",
        "type": "order.paid",
        "timestamp": NOW.isoformat(),
        "data": _order_data(),
    }
    body = json.dumps(event).encode()
    signed_at = datetime.now(UTC)
    signature = Webhook(SECRET).sign("msg-1", signed_at, body.decode())
    parsed = provider.verify_event(
        body,
        {
            "webhook-id": "msg-1",
            "webhook-timestamp": str(int(signed_at.timestamp())),
            "webhook-signature": signature,
        },
    )
    assert parsed.event_id == "evt-1"
    assert parsed.receipt.tax_amount_minor == 350
    assert parsed.receipt.currency == "CHF"
    assert parsed.customer_email == "buyer@example.com"
    assert parsed.customer_email_verified is True
    with pytest.raises(CommerceProviderError, match="signature"):
        provider.verify_event(body, {})

    legacy_secret = "polar_whs_unit_checkout_legacy_secret"
    legacy_provider = PolarSandboxProvider(
        access_token="token",
        webhook_secret=legacy_secret,
        success_url="https://fluctara.com/success",
        return_url="https://fluctara.com/return",
    )
    legacy_signature = Webhook(base64.b64encode(legacy_secret.encode()).decode()).sign(
        "msg-legacy", signed_at, body.decode()
    )
    legacy = legacy_provider.verify_event(
        body,
        {
            "webhook-id": "msg-legacy",
            "webhook-timestamp": str(int(signed_at.timestamp())),
            "webhook-signature": legacy_signature,
        },
    )
    assert legacy.event_id == "evt-1"

    list_body = b"[]"
    list_signed_at = datetime.now(UTC)
    list_signature = Webhook(SECRET).sign("msg-list", list_signed_at, list_body.decode())
    with pytest.raises(CommerceProviderError, match="not an object"):
        provider.verify_event(
            list_body,
            {
                "webhook-id": "msg-list",
                "webhook-timestamp": str(int(list_signed_at.timestamp())),
                "webhook-signature": list_signature,
            },
        )


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"type": "unknown", "data": {}}, "unsupported"),
        ({"type": "order.paid"}, "data object"),
        ({"type": "order.paid", "data": {}}, "metadata"),
        (
            {"type": "order.paid", "timestamp": NOW.isoformat(), "data": _order_data(metadata={})},
            "fluctara_order_id",
        ),
        (
            {"type": "order.paid", "timestamp": "bad", "data": _order_data()},
            "timestamp is invalid",
        ),
        (
            {"type": "order.paid", "timestamp": None, "data": _order_data()},
            "no timestamp",
        ),
        (
            {"type": "order.paid", "timestamp": "2026-08-09T00:00:00", "data": _order_data()},
            "UTC offset",
        ),
        (
            {
                "type": "order.paid",
                "timestamp": NOW.isoformat(),
                "data": _order_data(total_amount=-1),
            },
            "total_amount",
        ),
    ],
)
def test_polar_event_rejects_unsafe_shapes(raw: dict[str, Any], message: str) -> None:
    with pytest.raises(CommerceProviderError, match=message):
        _polar_event(raw, payload_sha256="0" * 64)


def test_polar_event_fallback_id_and_optional_receipt_fields() -> None:
    raw = {
        "type": "order.created",
        "timestamp": NOW.isoformat(),
        "data": _order_data(
            invoice_number=None,
            is_invoice_generated=False,
            paid=False,
            customer=None,
        ),
    }
    event = _polar_event(raw, payload_sha256="a" * 64)
    assert event.event_id == f"polar-{'a' * 64}"
    assert event.receipt.invoice_number == ""
    assert event.receipt.receipt_available is False
    assert event.customer_email is None
    assert event.customer_email_verified is False


def test_get_order_maps_paid_refunded_and_provider_errors() -> None:
    responses = iter(
        [
            httpx.Response(200, json=_order_data(status="paid")),
            httpx.Response(200, json=_order_data(status="refunded", refunded_amount=4900)),
            httpx.Response(200, json=[]),
            httpx.Response(503),
        ]
    )
    provider = _provider(httpx.MockTransport(lambda request: next(responses)))
    assert provider.get_order("one").event_type == "order.paid"
    assert provider.get_order("two").event_type == "order.refunded"
    with pytest.raises(CommerceProviderError, match="response is invalid"):
        provider.get_order("three")
    with pytest.raises(CommerceProviderError, match="could not be reconciled"):
        provider.get_order("four")


def test_contracts_require_absolute_times() -> None:
    with pytest.raises(ValidationError, match="UTC offset"):
        CheckoutSession(
            checkout_id="checkout-1",
            order_id="order-1",
            attempt_id="attempt-1",
            provider_checkout_id="provider-checkout",
            provider_product_id="provider-product",
            redirect_url="https://sandbox.polar.sh/checkout/polar_c_1",
            state=CheckoutState.OPEN,
            expires_at=datetime(2026, 8, 9),
            created_at=NOW,
            updated_at=NOW,
        )
    with pytest.raises(ValidationError, match="UTC offset"):
        EventJournalEntry(
            event_id="event-1",
            event_type="order.paid",
            order_id="order-1",
            attempt_id="attempt-1",
            payload_sha256="a" * 64,
            state=JournalState.RECEIVED,
            retry_count=0,
            received_at=NOW,
            processed_at=datetime(2026, 8, 9),
        )


def test_product_map_is_strict_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON", raising=False)
    assert commerce_polar_product_map() == {}
    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON", "{")
    with pytest.raises(RuntimeError, match="valid JSON"):
        commerce_polar_product_map()
    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON", "[]")
    with pytest.raises(RuntimeError, match="non-empty object"):
        commerce_polar_product_map()
    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON", '{"": "product"}')
    with pytest.raises(RuntimeError, match="SKU"):
        commerce_polar_product_map()
    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON", '{"sku": 1}')
    with pytest.raises(RuntimeError, match="product ID"):
        commerce_polar_product_map()
    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON", '{"sku": "product"}')
    assert commerce_polar_product_map() == {"sku": "product"}


def test_route_configuration_and_error_mapping_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FLUCTARA_COMMERCE_OWNER_ID", raising=False)
    with pytest.raises(HTTPException) as missing_owner:
        checkout_api._merchant_id()
    assert missing_owner.value.status_code == 503

    monkeypatch.delenv("FLUCTARA_COMMERCE_POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("FLUCTARA_COMMERCE_POLAR_WEBHOOK_SECRET", raising=False)
    with pytest.raises(HTTPException) as missing_provider:
        checkout_api._provider()
    assert missing_provider.value.status_code == 503

    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_ACCESS_TOKEN", "token")
    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("FLUCTARA_COMMERCE_CHECKOUT_SUCCESS_URL", "http://unsafe.test")
    with pytest.raises(HTTPException) as unsafe_url:
        checkout_api._provider()
    assert unsafe_url.value.status_code == 503
    monkeypatch.setenv("FLUCTARA_COMMERCE_CHECKOUT_SUCCESS_URL", "https://fluctara.com/success")
    assert isinstance(checkout_api._provider(), PolarSandboxProvider)

    monkeypatch.delenv("FLUCTARA_COMMERCE_TOKEN_SECRET", raising=False)
    with pytest.raises(HTTPException) as missing_token:
        checkout_api._fulfilment(None, _provider())  # type: ignore[arg-type]
    assert missing_token.value.status_code == 503

    for exc, status in (
        (CommerceNotFoundError("missing"), 404),
        (CommerceConflictError("conflict"), 409),
        (CommerceTransitionError("invalid"), 422),
    ):
        with pytest.raises(HTTPException) as mapped:
            checkout_api._raise_domain_error(exc)
        assert mapped.value.status_code == status


def test_fulfilment_scalar_helpers_fail_closed() -> None:
    assert CommerceFulfilment._utc(datetime(2026, 8, 9)).tzinfo is UTC
    with pytest.raises(CommerceProviderError, match="no expiry"):
        CommerceFulfilment._timestamp(None)
    with pytest.raises(CommerceProviderError, match="expiry is invalid"):
        CommerceFulfilment._timestamp("bad")
    with pytest.raises(CommerceProviderError, match="expiry has no UTC offset"):
        CommerceFulfilment._timestamp("2026-08-09T00:00:00")
    with pytest.raises(CommerceProviderError, match="has no id"):
        CommerceFulfilment._string({}, "id")
