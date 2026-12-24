# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Commerce Provider Boundary
"""Polar checkout and signed-webhook adapter for one-time commerce.

The environment is a property of the *deployment*, not an argument a caller
may choose: which endpoints are used, and which checkout host is accepted in
the response, are decided together from one value. That is deliberate — the
dangerous configuration is not "production", it is a mismatched pair, such as
a sandbox token against a production endpoint, or a production checkout URL
accepted by a sandbox validator.

Every check here is **fail-closed**. If the endpoints for an environment are
wrong, checkout creation is refused; nothing is ever sent to an unexpected
host. A wrong constant therefore stops payments loudly rather than sending a
customer somewhere unintended.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import urlparse

import httpx

from fluctara.commerce.checkout_endpoints import ENDPOINTS as ENDPOINTS
from fluctara.commerce.checkout_endpoints import (
    POLAR_PRODUCTION_API_BASE as POLAR_PRODUCTION_API_BASE,
)
from fluctara.commerce.checkout_endpoints import (
    POLAR_SANDBOX_API_BASE as POLAR_SANDBOX_API_BASE,
)
from fluctara.commerce.checkout_endpoints import CheckoutEnvironment as CheckoutEnvironment
from fluctara.commerce.checkout_endpoints import ProviderEndpoints as ProviderEndpoints
from fluctara.contracts.checkout import ProviderEvent, ReceiptSummary
from fluctara.platform.polar_signatures import PolarSignatureError, verify_polar_signature


class CommerceProviderError(RuntimeError):
    """A provider request or verified payload violated the checkout contract."""


class CommerceProvider(Protocol):
    """Minimal provider boundary used by one-time fulfilment."""

    @property
    def environment(self) -> CheckoutEnvironment:
        """Return the immutable provider environment."""
        ...

    @property
    def checkout_origin(self) -> str:
        """Return the validated checkout origin for recovered records."""
        ...

    def create_checkout(
        self,
        *,
        product_id: str,
        currency: str,
        external_customer_id: str,
        order_id: str,
        attempt_id: str,
        customer_email: str | None = None,
    ) -> Mapping[str, object]:
        """Create a checkout in the provider environment bound at construction."""
        ...

    def verify_event(self, payload: bytes, headers: Mapping[str, str]) -> ProviderEvent:
        """Verify and minimise one provider delivery."""
        ...

    def get_order(self, provider_order_id: str) -> ProviderEvent:
        """Load current provider order state for reconciliation."""
        ...


class PolarProvider:
    """Polar checkout adapter, bound to exactly one environment for its life."""

    def __init__(
        self,
        *,
        access_token: str,
        webhook_secret: str,
        success_url: str,
        return_url: str,
        client: httpx.Client | None = None,
        environment: CheckoutEnvironment = CheckoutEnvironment.SANDBOX,
        api_base: str | None = None,
    ) -> None:
        """Bind the adapter to one checkout environment and its endpoints.

        Parameters
        ----------
        access_token : str
            Credential for requests to the checkout provider.
        webhook_secret : str
            Key used to authenticate provider notifications.
        success_url : str
            Destination after successful checkout.
        return_url : str
            Destination for customers returning from checkout.
        client : httpx.Client | None
            HTTP client for checkout requests.
        environment : CheckoutEnvironment
            Checkout environment that selects the provider endpoints.
        api_base : str | None
            Override for the checkout environment's API endpoint.

        Raises
        ------
        CommerceProviderError
            When the access token or webhook secret is blank, the environment is unknown,
            ``api_base`` belongs to another environment, or either return URL is not HTTPS.
        """
        if not access_token.strip() or not webhook_secret.strip():
            raise CommerceProviderError("Polar credentials are not configured")
        try:
            checkout_environment = CheckoutEnvironment(environment)
        except ValueError as exc:
            raise CommerceProviderError("unknown checkout environment") from exc
        endpoints = ENDPOINTS[checkout_environment]
        # An explicit base is accepted only when it is the one this environment
        # already implies, so a test may pass it and a deployment cannot use it to
        # cross a sandbox token with a production endpoint.
        if api_base is not None and api_base.rstrip("/") != endpoints.api_base:
            raise CommerceProviderError(
                "checkout API base does not belong to the configured environment"
            )
        if not success_url.startswith("https://") or not return_url.startswith("https://"):
            raise CommerceProviderError("checkout return URLs must use HTTPS")
        self._environment = checkout_environment
        self._endpoints = endpoints
        self._token = access_token
        self._secret = webhook_secret
        self._success_url = success_url
        self._return_url = return_url
        self._client = client

    @property
    def environment(self) -> CheckoutEnvironment:
        """Return the immutable Polar organisation environment."""
        return self._environment

    @property
    def checkout_origin(self) -> str:
        """Return the HTTPS origin accepted for checkout-session redirects."""
        return f"https://{self._endpoints.checkout_host}"

    def create_checkout(
        self,
        *,
        product_id: str,
        currency: str,
        external_customer_id: str,
        order_id: str,
        attempt_id: str,
        customer_email: str | None = None,
    ) -> Mapping[str, object]:
        """Create one checkout without creating a provider product or price."""
        requested_currency = currency.strip().lower()
        if len(requested_currency) != 3 or not requested_currency.isalpha():
            raise CommerceProviderError("checkout currency is invalid")
        payload = {
            "products": [product_id],
            "currency": requested_currency,
            "external_customer_id": external_customer_id,
            "success_url": self._success_url,
            "return_url": self._return_url,
            "metadata": {
                "fluctara_order_id": order_id,
                "fluctara_attempt_id": attempt_id,
            },
            "allow_trial": False,
            "allow_discount_codes": False,
        }
        if customer_email is not None:
            payload["customer_email"] = customer_email
        try:
            request = self._client.post if self._client is not None else httpx.post
            response = request(
                f"{self._endpoints.api_base}/v1/checkouts/",
                headers=self._headers(),
                json=payload,
                timeout=10.0,
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise CommerceProviderError(
                f"Polar {self._environment} checkout could not be created"
            ) from exc
        if not isinstance(body, dict):
            raise CommerceProviderError(f"Polar {self._environment} checkout response is invalid")
        required = ("id", "url", "expires_at", "product_id", "currency")
        if any(not isinstance(body.get(key), str) or not body[key] for key in required):
            raise CommerceProviderError(
                f"Polar {self._environment} checkout response is incomplete"
            )
        if body["currency"].lower() != requested_currency:
            raise CommerceProviderError(
                f"Polar {self._environment} checkout selected an unexpected currency"
            )
        try:
            checkout_url = urlparse(body["url"])
            checkout_port = checkout_url.port
        except ValueError as exc:
            raise CommerceProviderError(
                f"Polar {self._environment} checkout response URL is invalid"
            ) from exc
        if (
            checkout_url.scheme != "https"
            or checkout_url.hostname != self._endpoints.checkout_host
            or checkout_port not in {None, 443}
            or checkout_url.username is not None
            or checkout_url.password is not None
            or checkout_url.query
            or checkout_url.fragment
            or not checkout_url.path.startswith(self._endpoints.checkout_path_prefix)
        ):
            raise CommerceProviderError(
                f"Polar {self._environment} checkout response URL is invalid"
            )
        return body

    def verify_event(self, payload: bytes, headers: Mapping[str, str]) -> ProviderEvent:
        """Verify a Polar signature before parsing any event field."""
        try:
            raw = verify_polar_signature(payload, headers, self._secret)
        except PolarSignatureError as exc:
            raise CommerceProviderError("invalid Polar webhook signature") from exc
        if not isinstance(raw, dict):
            raise CommerceProviderError("Polar webhook payload is not an object")
        return _polar_event(raw, payload_sha256=hashlib.sha256(payload).hexdigest())

    def get_order(self, provider_order_id: str) -> ProviderEvent:
        """Fetch and normalise the current provider order for reconciliation."""
        try:
            request = self._client.get if self._client is not None else httpx.get
            response = request(
                f"{self._endpoints.api_base}/v1/orders/{provider_order_id}",
                headers=self._headers(),
                timeout=10.0,
            )
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise CommerceProviderError(
                f"Polar {self._environment} order could not be reconciled"
            ) from exc
        if not isinstance(data, dict):
            raise CommerceProviderError(f"Polar {self._environment} order response is invalid")
        event_type = "order.refunded" if data.get("status") == "refunded" else "order.paid"
        raw = {
            "type": event_type,
            "timestamp": data.get("modified_at") or data.get("created_at"),
            "data": data,
        }
        canonical = json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()
        return _polar_event(raw, payload_sha256=hashlib.sha256(canonical).hexdigest())

    def _headers(self) -> dict[str, str]:
        """Prepare bearer authentication and JSON request and response headers."""
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }


def _polar_event(raw: Mapping[str, Any], *, payload_sha256: str) -> ProviderEvent:
    """Validate a supported Polar order event and extract its payment and receipt details."""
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
        refunded_amount_minor=(
            _amount(data, "refunded_amount") + _amount(data, "refunded_tax_amount")
        ),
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
    """Require a nonempty string field in the provider event."""
    item = value.get(key)
    if not isinstance(item, str) or not item:
        raise CommerceProviderError(f"Polar commerce event is missing {key}")
    return item


def _optional_string(value: Mapping[str, Any], key: str) -> str:
    """Read an optional event string and return an empty string for other types."""
    item = value.get(key)
    return item if isinstance(item, str) else ""


def _amount(value: Mapping[str, Any], key: str) -> int:
    """Require a nonnegative integer amount and default an absent field to zero."""
    item = value.get(key, 0)
    if isinstance(item, bool) or not isinstance(item, int) or item < 0:
        raise CommerceProviderError(f"Polar commerce event has invalid {key}")
    return item


def _datetime(value: object) -> datetime:
    """Parse an offset-bearing Polar event time and convert it to UTC."""
    if not isinstance(value, str):
        raise CommerceProviderError("Polar commerce event has no timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CommerceProviderError("Polar commerce event timestamp is invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise CommerceProviderError("Polar commerce event timestamp has no UTC offset")
    return parsed.astimezone(UTC)


#: The former name, kept so existing imports and any deployment referring to it
#: keep working. It is the same class; the environment now decides the endpoints
#: rather than the class name asserting them.
PolarSandboxProvider = PolarProvider
