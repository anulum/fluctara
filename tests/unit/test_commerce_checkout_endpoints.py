# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar Checkout Session Endpoint Tests
"""Polar Checkout Session environment and redirect-boundary contracts."""

from __future__ import annotations

import base64
from collections.abc import Mapping
from typing import cast

import httpx
import pytest

from fluctara.commerce.checkout_endpoints import ENDPOINTS, CheckoutEnvironment
from fluctara.commerce.provider import CommerceProviderError, PolarProvider

SECRET = "whsec_" + base64.b64encode(b"endpoint-test-secret-material!!!").decode()


def _provider(
    environment: CheckoutEnvironment = CheckoutEnvironment.SANDBOX,
    *,
    checkout_url: str | None = None,
    api_base: str | None = None,
) -> PolarProvider:
    client = None
    if checkout_url is not None:
        response = httpx.Response(
            201,
            json={
                "id": "checkout-1",
                "url": checkout_url,
                "expires_at": "2026-09-01T00:00:00Z",
                "product_id": "product-1",
                "currency": "eur",
            },
        )
        client = httpx.Client(transport=httpx.MockTransport(lambda request: response))
    return PolarProvider(
        access_token="token",
        webhook_secret=SECRET,
        success_url="https://fluctara.com/success",
        return_url="https://fluctara.com/return",
        client=client,
        environment=environment,
        api_base=api_base,
    )


def _create_checkout(provider: PolarProvider) -> Mapping[str, object]:
    return provider.create_checkout(
        product_id="product-1",
        currency="EUR",
        external_customer_id="customer-1",
        order_id="order-1",
        attempt_id="attempt-1",
    )


def test_a_deployment_defaults_to_the_sandbox() -> None:
    """Repository defaults must never select the real-money environment."""

    sandbox_url = "https://sandbox.polar.sh/checkout/polar_c_default"
    result = _create_checkout(_provider(checkout_url=sandbox_url))
    assert result["url"] == sandbox_url
    with pytest.raises(CommerceProviderError, match="URL is invalid"):
        _create_checkout(_provider(checkout_url="https://polar.sh/checkout/polar_c_default"))


def test_each_environment_binds_the_official_session_api_and_redirect() -> None:
    """Session endpoints must not be confused with Checkout Link endpoints."""

    sandbox = ENDPOINTS[CheckoutEnvironment.SANDBOX]
    production = ENDPOINTS[CheckoutEnvironment.PRODUCTION]
    assert sandbox.api_base == "https://sandbox-api.polar.sh"
    assert sandbox.checkout_host == "sandbox.polar.sh"
    assert sandbox.checkout_path_prefix == "/checkout/polar_c_"
    assert production.api_base == "https://api.polar.sh"
    assert production.checkout_host == "polar.sh"
    assert production.checkout_path_prefix == "/checkout/polar_c_"


def test_an_environment_and_api_base_cannot_be_crossed() -> None:
    """A deployment cannot pair credentials with the other organisation API."""

    with pytest.raises(CommerceProviderError, match="does not belong"):
        _provider(CheckoutEnvironment.SANDBOX, api_base="https://api.polar.sh")
    with pytest.raises(CommerceProviderError, match="does not belong"):
        _provider(
            CheckoutEnvironment.PRODUCTION,
            api_base="https://sandbox-api.polar.sh",
        )
    _provider(
        CheckoutEnvironment.PRODUCTION,
        api_base="https://api.polar.sh/",
    )


def test_unknown_checkout_environment_is_refused() -> None:
    """An invalid deployment value must fail instead of selecting a fallback."""

    with pytest.raises(CommerceProviderError, match="unknown checkout environment"):
        PolarProvider(
            access_token="token",
            webhook_secret=SECRET,
            success_url="https://fluctara.com/success",
            return_url="https://fluctara.com/return",
            environment=cast(CheckoutEnvironment, "unknown"),
        )


def test_official_production_checkout_session_url_is_accepted() -> None:
    """Polar sessions use the production frontend and ``polar_c_`` secret."""

    url = "https://polar.sh/checkout/polar_c_123"
    result = _create_checkout(_provider(CheckoutEnvironment.PRODUCTION, checkout_url=url))
    assert result["url"] == url


def test_checkout_link_url_is_refused_as_a_checkout_session() -> None:
    """The ``buy.polar.sh/polar_cl_`` Checkout Link shape is a different object."""

    with pytest.raises(CommerceProviderError, match="URL is invalid"):
        _create_checkout(
            _provider(
                CheckoutEnvironment.PRODUCTION,
                checkout_url="https://buy.polar.sh/polar_cl_123",
            )
        )


def test_other_environment_checkout_session_url_is_refused_both_ways() -> None:
    """A redirect must belong to the API environment that created it."""

    with pytest.raises(CommerceProviderError, match="URL is invalid"):
        _create_checkout(
            _provider(
                CheckoutEnvironment.PRODUCTION,
                checkout_url="https://sandbox.polar.sh/checkout/polar_c_123",
            )
        )
    with pytest.raises(CommerceProviderError, match="URL is invalid"):
        _create_checkout(
            _provider(
                CheckoutEnvironment.SANDBOX,
                checkout_url="https://polar.sh/checkout/polar_c_123",
            )
        )


def test_official_sandbox_checkout_session_url_is_accepted() -> None:
    """The existing sandbox deployment keeps its provider-defined URL shape."""

    url = "https://sandbox.polar.sh/checkout/polar_c_123"
    result = _create_checkout(_provider(checkout_url=url))
    assert result["url"] == url
