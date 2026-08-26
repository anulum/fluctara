# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Commerce Provider Boundary
"""Polar sandbox checkout and signed-webhook adapter for one-time commerce."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import urlparse

import httpx

from fluctara.contracts.checkout import ProviderEvent, ReceiptSummary

POLAR_SANDBOX_API_BASE = "https://sandbox-api.polar.sh"


class CommerceProviderError(RuntimeError):
    """A provider request or verified payload violated the checkout contract."""


class CommerceProvider(Protocol):
    """Minimal provider boundary used by one-time fulfilment."""

    def create_checkout(
        self,
        *,
        product_id: str,
        external_customer_id: str,
        order_id: str,
        attempt_id: str,
        customer_email: str | None = None,
    ) -> Mapping[str, object]:
        """Create a test-mode provider checkout."""

    def verify_event(self, payload: bytes, headers: Mapping[str, str]) -> ProviderEvent:
        """Verify and minimise one provider delivery."""

    def get_order(self, provider_order_id: str) -> ProviderEvent:
        """Load current provider order state for reconciliation."""


class PolarSandboxProvider:
    """Polar checkout adapter locked to the isolated sandbox API."""

    def __init__(
        self,
        *,
        access_token: str,
        webhook_secret: str,
        success_url: str,
        return_url: str,
        client: httpx.Client | None = None,
        api_base: str = POLAR_SANDBOX_API_BASE,
    ) -> None:
        if not access_token.strip() or not webhook_secret.strip():
            raise CommerceProviderError("Polar sandbox credentials are not configured")
        if api_base.rstrip("/") != POLAR_SANDBOX_API_BASE:
            raise CommerceProviderError("one-time checkout is restricted to the Polar sandbox")
        if not success_url.startswith("https://") or not return_url.startswith("https://"):
            raise CommerceProviderError("checkout return URLs must use HTTPS")
        self._token = access_token
        self._secret = webhook_secret
        self._success_url = success_url
        self._return_url = return_url
        self._client = client

    def create_checkout(
        self,
        *,
        product_id: str,
        external_customer_id: str,
        order_id: str,
        attempt_id: str,
        customer_email: str | None = None,
    ) -> Mapping[str, object]:
        """Create one Polar sandbox checkout without creating a product or price."""

        payload = {
            "products": [product_id],
            "external_customer_id": external_customer_id,
            "success_url": self._success_url,
            "return_url": self._return_url,
            "metadata": {
                "fluctara_order_id": order_id,
                "fluctara_attempt_id": attempt_id,
            },
            "allow_trial": False,
        }
        if customer_email is not None:
            payload["customer_email"] = customer_email
        try:
            request = self._client.post if self._client is not None else httpx.post
            response = request(
                f"{POLAR_SANDBOX_API_BASE}/v1/checkouts/",
                headers=self._headers(),
                json=payload,
                timeout=10.0,
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise CommerceProviderError("Polar sandbox checkout could not be created") from exc
        if not isinstance(body, dict):
            raise CommerceProviderError("Polar sandbox checkout response is invalid")
        required = ("id", "url", "expires_at", "product_id")
        if any(not isinstance(body.get(key), str) or not body[key] for key in required):
            raise CommerceProviderError("Polar sandbox checkout response is incomplete")
        try:
            checkout_url = urlparse(body["url"])
            checkout_port = checkout_url.port
        except ValueError as exc:
            raise CommerceProviderError("Polar sandbox checkout response URL is invalid") from exc
        if (
            checkout_url.scheme != "https"
            or checkout_url.hostname != "sandbox.polar.sh"
            or checkout_port not in {None, 443}
            or checkout_url.username is not None
            or checkout_url.password is not None
            or checkout_url.query
            or checkout_url.fragment
            or not checkout_url.path.startswith("/checkout/")
        ):
            raise CommerceProviderError("Polar sandbox checkout response URL is invalid")
        return body

    def verify_event(self, payload: bytes, headers: Mapping[str, str]) -> ProviderEvent:
        """Verify a standard-webhooks signature before parsing any event field."""

        from standardwebhooks import Webhook, WebhookVerificationError

        try:
            raw = Webhook(self._secret).verify(payload, dict(headers))
        except WebhookVerificationError as exc:
            raise CommerceProviderError("invalid Polar webhook signature") from exc
        if not isinstance(raw, dict):
            raise CommerceProviderError("Polar webhook payload is not an object")
        return _polar_event(raw, payload_sha256=hashlib.sha256(payload).hexdigest())

    def get_order(self, provider_order_id: str) -> ProviderEvent:
        """Fetch and normalise the current Polar sandbox order for reconciliation."""

        try:
            request = self._client.get if self._client is not None else httpx.get
            response = request(
                f"{POLAR_SANDBOX_API_BASE}/v1/orders/{provider_order_id}",
                headers=self._headers(),
                timeout=10.0,
            )
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise CommerceProviderError("Polar sandbox order could not be reconciled") from exc
        if not isinstance(data, dict):
            raise CommerceProviderError("Polar sandbox order response is invalid")
        event_type = "order.refunded" if data.get("status") == "refunded" else "order.paid"
        raw = {
            "type": event_type,
            "timestamp": data.get("modified_at") or data.get("created_at"),
            "data": data,
        }
        canonical = json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()
        return _polar_event(raw, payload_sha256=hashlib.sha256(canonical).hexdigest())

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }


def _polar_event(raw: Mapping[str, Any], *, payload_sha256: str) -> ProviderEvent:
    event_type = raw.get("type")
    if event_type not in {"order.created", "order.paid", "order.refunded"}:
        raise CommerceProviderError("unsupported Polar commerce event")
    data = raw.get("data")
    if not isinstance(data, Mapping):
        raise CommerceProviderError("Polar commerce event has no data object")
    metadata = data.get("metadata")
    if not isinstance(metadata, Mapping):
        raise CommerceProviderError("Polar commerce event has no Fluctara metadata")
    order_id = _required_string(metadata, "fluctara_order_id")
    attempt_id = _required_string(metadata, "fluctara_attempt_id")
    provider_order_id = _required_string(data, "id")
    provider_checkout_id = _required_string(data, "checkout_id")
    provider_product_id = _required_string(data, "product_id")
    customer = data.get("customer")
    customer_email = None
    customer_email_verified = False
    if isinstance(customer, Mapping):
        email = customer.get("email")
        customer_email = email if isinstance(email, str) and email else None
        customer_email_verified = customer.get("email_verified") is True
    timestamp = _datetime(raw.get("timestamp"))
    currency = _required_string(data, "currency").upper()
    receipt = ReceiptSummary(
        provider_order_id=provider_order_id,
        invoice_number=_optional_string(data, "invoice_number"),
        currency=currency,
        subtotal_amount_minor=_amount(data, "subtotal_amount"),
        tax_amount_minor=_amount(data, "tax_amount"),
        total_amount_minor=_amount(data, "total_amount"),
        refunded_amount_minor=_amount(data, "refunded_amount"),
        receipt_available=bool(data.get("paid")) and bool(data.get("is_invoice_generated")),
    )
    event_id = _optional_string(raw, "id") or f"polar-{payload_sha256}"
    return ProviderEvent(
        event_id=event_id,
        event_type=event_type,
        occurred_at=timestamp,
        order_id=order_id,
        attempt_id=attempt_id,
        provider_checkout_id=provider_checkout_id,
        provider_order_id=provider_order_id,
        provider_product_id=provider_product_id,
        customer_email=customer_email,
        customer_email_verified=customer_email_verified,
        paid=bool(data.get("paid")),
        receipt=receipt,
    )


def _required_string(value: Mapping[str, Any], key: str) -> str:
    item = value.get(key)
    if not isinstance(item, str) or not item:
        raise CommerceProviderError(f"Polar commerce event is missing {key}")
    return item


def _optional_string(value: Mapping[str, Any], key: str) -> str:
    item = value.get(key)
    return item if isinstance(item, str) else ""


def _amount(value: Mapping[str, Any], key: str) -> int:
    item = value.get(key, 0)
    if isinstance(item, bool) or not isinstance(item, int) or item < 0:
        raise CommerceProviderError(f"Polar commerce event has invalid {key}")
    return item


def _datetime(value: object) -> datetime:
    if not isinstance(value, str):
        raise CommerceProviderError("Polar commerce event has no timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CommerceProviderError("Polar commerce event timestamp is invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise CommerceProviderError("Polar commerce event timestamp has no UTC offset")
    return parsed.astimezone(UTC)
