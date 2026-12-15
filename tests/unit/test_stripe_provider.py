# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests for the Stripe checkout transport
"""Exercise the Stripe adapter directly, without the billing engine around it."""

from __future__ import annotations

import sys
from typing import Any
from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit

import pytest

from fluctara.billing.provider_contracts import BillingProviderError
from fluctara.billing.stripe_provider import StripeProvider
from fluctara.platform.membership import Tier


def _provider() -> StripeProvider:
    return StripeProvider(secret_key="sk_test_fake")


def _stripe_module(url: object) -> MagicMock:
    module = MagicMock()
    session = MagicMock()
    session.url = url
    module.checkout.Session.create.return_value = session
    return module


class TestStripeProviderConfiguration:
    """Whether the adapter counts as configured."""

    def test_reports_configured_only_with_a_secret_key(self) -> None:
        """Only a non-empty secret key configures the adapter."""
        assert _provider().configured is True
        assert StripeProvider(secret_key=None).configured is False
        assert StripeProvider(secret_key="").configured is False


class TestStripeProviderCheckout:
    """Hosted checkout creation."""

    def test_missing_dependency_cannot_fabricate_a_checkout(self) -> None:
        """A missing live dependency must never fabricate a demo checkout."""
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
            _provider().create_checkout(
                user_id="user1",
                tier=Tier.PREMIUM,
                interval="monthly",
                amount_minor=999,
                local_session_id="checkout-1",
                success_url="",
                cancel_url="",
            )

    def test_creates_a_real_session_and_returns_its_url(self) -> None:
        """The session carries price, redirects and correlation ids on session and subscription."""
        stripe_module = _stripe_module("https://checkout.stripe.com/test123")
        with patch.dict(sys.modules, {"stripe": stripe_module}):
            url = _provider().create_checkout(
                user_id="user1",
                tier=Tier.PRO,
                interval="yearly",
                amount_minor=19999,
                local_session_id="checkout-pro",
                success_url="https://example.com/success",
                cancel_url="https://example.com/cancel",
            )

        assert url == "https://checkout.stripe.com/test123"
        stripe_module.checkout.Session.create.assert_called_once()
        kwargs = stripe_module.checkout.Session.create.call_args.kwargs
        assert kwargs["mode"] == "subscription"
        assert kwargs["line_items"][0]["price_data"]["currency"] == "chf"
        assert kwargs["line_items"][0]["price_data"]["unit_amount"] == 19999
        assert kwargs["success_url"] == "https://example.com/success"
        assert kwargs["cancel_url"] == "https://example.com/cancel"
        expected_metadata = {
            "user_id": "user1",
            "tier": "PRO",
            "interval": "yearly",
            "fluctara_session_id": "checkout-pro",
        }
        assert kwargs["client_reference_id"] == "checkout-pro"
        assert kwargs["metadata"] == expected_metadata
        # The subscription's own metadata names the account, so later subscription events can.
        assert kwargs["subscription_data"] == {"metadata": expected_metadata}

    @pytest.mark.parametrize("url", [None, "", 123, True, {"url": "https://checkout.stripe.com"}])
    def test_invalid_provider_url_cannot_become_a_redirect(self, url: object) -> None:
        """Missing or non-string provider URLs cannot become checkout redirects."""
        with (
            patch.dict(sys.modules, {"stripe": _stripe_module(url)}),
            pytest.raises(BillingProviderError, match="URL is unavailable"),
        ):
            _provider().create_checkout(
                user_id="u1",
                tier=Tier.PREMIUM,
                interval="monthly",
                amount_minor=999,
                local_session_id="checkout-1",
                success_url="",
                cancel_url="",
            )

    def test_empty_redirects_fall_back_to_the_declared_defaults(self) -> None:
        """Empty redirect URLs use the declared FLUCTARA defaults."""
        stripe_module = _stripe_module("https://checkout.stripe.com/test")
        with patch.dict(sys.modules, {"stripe": stripe_module}):
            _provider().create_checkout(
                user_id="u1",
                tier=Tier.PRO,
                interval="monthly",
                amount_minor=1999,
                local_session_id="checkout-1",
                success_url="",
                cancel_url="",
            )

        kwargs = stripe_module.checkout.Session.create.call_args.kwargs
        assert (urlsplit(kwargs["success_url"]).hostname or "").endswith(".fluctara.com")
        assert (urlsplit(kwargs["cancel_url"]).hostname or "").endswith(".fluctara.com")

    @pytest.mark.parametrize(
        ("interval", "expected"),
        [("monthly", "month"), ("yearly", "year"), ("anything-else", "year")],
    )
    def test_interval_maps_to_the_provider_recurrence(self, interval: str, expected: str) -> None:
        """Monthly bills monthly; every other value bills yearly rather than guessing."""
        stripe_module = _stripe_module("https://stripe.com/test")
        with patch.dict(sys.modules, {"stripe": stripe_module}):
            _provider().create_checkout(
                user_id="u1",
                tier=Tier.PREMIUM,
                interval=interval,
                amount_minor=999,
                local_session_id="checkout-1",
                success_url="",
                cancel_url="",
            )
        line_items = stripe_module.checkout.Session.create.call_args.kwargs["line_items"]
        assert line_items[0]["price_data"]["recurring"]["interval"] == expected


class StripeRefusal(Exception):
    """Stands in for ``stripe.StripeError`` on the fake module."""


class TestStripeProviderCancellation:
    """Scheduling the end of a subscription at Stripe."""

    def test_schedules_the_end_at_the_period_end(self) -> None:
        """Cancellation asks Stripe to end the subscription at the period end."""
        stripe_module = MagicMock()
        stripe_module.StripeError = StripeRefusal
        with patch.dict(sys.modules, {"stripe": stripe_module}):
            _provider().schedule_cancellation("sub_123")
        stripe_module.Subscription.modify.assert_called_once_with(
            "sub_123", cancel_at_period_end=True
        )
        assert stripe_module.api_key == "sk_test_fake"

    def test_a_refused_change_raises_the_provider_error(self) -> None:
        """A Stripe refusal becomes the provider error the route maps to 503."""
        stripe_module = MagicMock()
        stripe_module.StripeError = StripeRefusal
        stripe_module.Subscription.modify.side_effect = StripeRefusal("No such subscription")
        with (
            patch.dict(sys.modules, {"stripe": stripe_module}),
            pytest.raises(BillingProviderError, match="could not be cancelled"),
        ):
            _provider().schedule_cancellation("sub_missing")

    def test_missing_dependency_refuses(self) -> None:
        """Without the Stripe SDK the cancellation refuses instead of pretending."""
        with (
            patch.dict(sys.modules, {"stripe": None}),
            pytest.raises(BillingProviderError, match="cancellation dependency is unavailable"),
        ):
            _provider().schedule_cancellation("sub_123")
