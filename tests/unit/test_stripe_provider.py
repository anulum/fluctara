# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests for the Stripe checkout transport
"""Send the calls of the Stripe adapter through the installed client to a local server."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import stripe

from fluctara.billing.provider_contracts import BillingProviderError
from fluctara.billing.stripe_provider import StripeProvider
from fluctara.platform.membership import Tier
from tests.device_driver_installation import check_installation
from tests.unit.stripe_api_support import CHECKOUTS, StripeApi, stripe_api

KEY = "sk_test_local"


@pytest.fixture
def api() -> Iterator[StripeApi]:
    """A local server in the place of Stripe for one test."""
    with stripe_api() as server:
        yield server


def _open_checkout(interval: str = "monthly", success_url: str = "", cancel_url: str = "") -> str:
    """Open the checkout of one plan with the given interval and redirects."""
    return StripeProvider(secret_key=KEY).create_checkout(
        user_id="user1",
        tier=Tier.PRO,
        interval=interval,
        amount_minor=19999,
        local_session_id="checkout-pro",
        success_url=success_url,
        cancel_url=cancel_url,
    )


def test_reports_configured_only_with_a_secret_key() -> None:
    """Only a non-empty secret key configures the adapter."""
    assert StripeProvider(secret_key=KEY).configured is True
    assert StripeProvider(secret_key=None).configured is False
    assert StripeProvider(secret_key="").configured is False


def test_an_installation_without_the_client_refuses_both_calls(tmp_path: Path) -> None:
    """A missing client never leads to an invented checkout or cancellation."""
    script = str(Path(__file__).with_name("stripe_without_client.py"))
    assert check_installation(tmp_path, "absent", script, driver="stripe") == "both refused\n"


def test_the_checkout_carries_price_redirects_and_the_account(api: StripeApi) -> None:
    """The form names the plan, and the account on the session and on its subscription."""
    url = _open_checkout("yearly", "https://example.com/success", "https://example.com/cancel")

    assert url == "https://checkout.stripe.com/c/pay/cs_test_1"
    (call,) = api.calls
    assert (call.path, call.authorization) == (CHECKOUTS, f"Bearer {KEY}")
    assert call.version == stripe.api_version
    account = {
        "user_id": "user1",
        "tier": "PRO",
        "interval": "yearly",
        "fluctara_session_id": "checkout-pro",
    }
    price = "line_items[0][price_data]"
    assert call.form == {
        "allowed_payment_method_types[0]": "card",
        "mode": "subscription",
        f"{price}[currency]": "chf",
        f"{price}[unit_amount]": "19999",
        f"{price}[recurring][interval]": "year",
        f"{price}[product_data][name]": "Fluctara PRO",
        "line_items[0][quantity]": "1",
        "success_url": "https://example.com/success",
        "cancel_url": "https://example.com/cancel",
        "client_reference_id": "checkout-pro",
        **{f"metadata[{name}]": value for name, value in account.items()},
        # Later events of the subscription name the account through its own metadata.
        **{f"subscription_data[metadata][{name}]": value for name, value in account.items()},
    }


@pytest.mark.parametrize("url", [None, "", 123, True, {"url": "https://checkout.stripe.com"}])
def test_an_unusable_url_cannot_become_a_redirect(api: StripeApi, url: object) -> None:
    """An address that is empty or no text refuses the checkout."""
    api.checkout["url"] = url
    with pytest.raises(BillingProviderError, match="URL is unavailable"):
        _open_checkout()


def test_an_answer_without_a_url_refuses(api: StripeApi) -> None:
    """A document that lacks the field altogether refuses the same way."""
    del api.checkout["url"]
    with pytest.raises(BillingProviderError, match="URL is unavailable"):
        _open_checkout()


def test_a_refused_checkout_raises_the_provider_error(api: StripeApi) -> None:
    """The text of Stripe stays with the cause and out of the message for the caller."""
    api.refusal = "Invalid currency: chf"
    with pytest.raises(BillingProviderError, match="^Stripe checkout could not be opened$") as seen:
        _open_checkout()
    assert "Invalid currency: chf" in str(seen.value.__cause__)


def test_empty_redirects_fall_back_to_the_declared_defaults(api: StripeApi) -> None:
    """Without redirects of its own a checkout returns to the application."""
    _open_checkout()
    (call,) = api.calls
    assert (urlsplit(call.form["success_url"]).hostname or "").endswith(".fluctara.com")
    assert (urlsplit(call.form["cancel_url"]).hostname or "").endswith(".fluctara.com")


@pytest.mark.parametrize(
    ("interval", "expected"),
    [("monthly", "month"), ("yearly", "year"), ("anything-else", "year")],
)
def test_the_interval_maps_to_the_recurrence(api: StripeApi, interval: str, expected: str) -> None:
    """Monthly bills monthly; every other value bills yearly rather than guessing."""
    _open_checkout(interval)
    (call,) = api.calls
    assert call.form["line_items[0][price_data][recurring][interval]"] == expected


def test_a_cancellation_ends_the_subscription_with_its_period(api: StripeApi) -> None:
    """Stripe is asked to end the named subscription when the paid period ends."""
    StripeProvider(secret_key=KEY).schedule_cancellation("sub_123")
    (call,) = api.calls
    assert (call.path, call.authorization) == ("/v1/subscriptions/sub_123", f"Bearer {KEY}")
    assert call.form == {"cancel_at_period_end": "true"}


def test_a_refused_cancellation_raises_the_provider_error(api: StripeApi) -> None:
    """A refusal of Stripe becomes the error that the route answers with 503."""
    api.refusal = "No such subscription: 'sub_missing'"
    with pytest.raises(BillingProviderError, match="could not be cancelled"):
        StripeProvider(secret_key=KEY).schedule_cancellation("sub_missing")
