# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar Provider Transport
"""Polar HTTP transport and the validation of what Polar sends back.

Owns the credential, the API base, the product map and the three calls the
engine needs. Every response is validated here, so the engine only ever sees a
provider record it can trust or a :class:`BillingProviderError`. No lifecycle,
entitlement or grant decision is taken in this module.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from fluctara.billing.provider_contracts import (
    DEFAULT_POLAR_RETURN_URL,
    DEFAULT_POLAR_SUCCESS_URL,
    POLAR_PRODUCT_ENV,
    BillingInterval,
    BillingProviderError,
)
from fluctara.platform.membership import Tier

#: Seconds any single Polar call may take before it is treated as unavailable.
POLAR_TIMEOUT_S = 10.0


@dataclass(frozen=True)
class PolarQuote:
    """A checkout URL with the exact price Polar quoted for it.

    Attributes
    ----------
    url : str
        Hosted checkout the customer is sent to.
    amount_minor : int
        Price in the currency's minor units, exactly as Polar stated it.
    currency : str
        Lower-case three-letter currency code Polar quoted.
    """

    url: str
    amount_minor: int
    currency: str


def load_polar_products(
    environ: dict[str, str] | None = None,
) -> dict[tuple[Tier, BillingInterval], str]:
    """Read the configured Polar product id for each tier and interval.

    An unset variable leaves that combination unconfigured rather than mapping
    it to a placeholder, so a checkout for it refuses instead of charging
    against the wrong product.

    Parameters
    ----------
    environ : dict[str, str] | None
        Environment to read; defaults to the process environment.
        Optional.

    Returns
    -------
    dict[tuple[Tier, BillingInterval], str]
        The configured product ids, keyed by tier and interval.
    """
    source = os.environ if environ is None else environ
    products: dict[tuple[Tier, BillingInterval], str] = {}
    for key, env_name in POLAR_PRODUCT_ENV.items():
        product_id = source.get(env_name)
        if product_id:
            products[key] = product_id
    return products


def _error_code(response: httpx.Response) -> str:
    """Return the name Polar gives a refusal, or an empty string when it names none."""
    try:
        body = response.json()
    except ValueError:
        return ""
    return str(body.get("error", "")) if isinstance(body, dict) else ""


def _names_unknown_customer(response: httpx.Response) -> bool:
    """Whether a refused request was refused only for its unknown customer."""
    try:
        body = response.json()
    except ValueError:
        return False
    faults = body.get("detail") if isinstance(body, dict) else None
    if not isinstance(faults, list) or not faults:
        return False
    return all(
        isinstance(fault, dict) and fault.get("loc") == ["body", "external_customer_id"]
        for fault in faults
    )


class PolarProvider:
    """Talk to Polar and validate everything it returns."""

    def __init__(
        self,
        *,
        token: str | None,
        api_base: str,
        products: dict[tuple[Tier, BillingInterval], str],
    ) -> None:
        """Hold the token, the API root without its trailing slash, and the product map.

        Parameters
        ----------
        token : str | None
            Polar organisation access token, or None when unconfigured.
        api_base : str
            API root; the trailing slash is stripped.
        products : dict[tuple[Tier, BillingInterval], str]
            Product id per tier and interval, from :func:`load_polar_products`.
        """
        self._token = token
        self._api_base = api_base.rstrip("/")
        self._products = products

    @property
    def configured(self) -> bool:
        """Whether both a token and at least one product are configured."""
        return bool(self._token and self._products)

    @property
    def products(self) -> dict[tuple[Tier, BillingInterval], str]:
        """The configured product map, as read at construction."""
        return self._products

    def _headers(self) -> dict[str, str]:
        if not self._token:
            raise BillingProviderError("Polar access token is not configured")
        return {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}

    def create_checkout(
        self,
        *,
        user_id: str,
        tier: Tier,
        interval: BillingInterval,
        local_session_id: str,
        success_url: str,
        cancel_url: str,
    ) -> PolarQuote:
        """Open a hosted checkout and return the price Polar quoted for it.

        The quote is taken from the provider rather than from the local
        catalogue, and is rejected unless the amount is an actual non-negative
        integer and the currency an explicit three-letter ASCII code. A missing
        or malformed quote refuses the checkout rather than persisting a guess.

        Parameters
        ----------
        user_id : str
            Account the checkout belongs to, sent as the external customer id.
        tier : Tier
            Membership tier being purchased.
        interval : BillingInterval
            Billing interval being purchased.
        local_session_id : str
            Local checkout id, carried in provider metadata.
        success_url : str
            Redirect destinations, or empty strings for the provider defaults.
        cancel_url : str
            Redirect destinations, or empty strings for the provider defaults.

        Returns
        -------
        PolarQuote
            The hosted checkout URL and its exact quoted price.

        Raises
        ------
        BillingProviderError
            The product is unconfigured, the call fails, or the response
            carries no usable URL and price.
        """
        product_id = self._products.get((tier, interval))
        if not product_id:
            raise BillingProviderError(
                f"Polar product is not configured for {tier.name} {interval}"
            )
        payload: dict[str, Any] = {
            "products": [product_id],
            "external_customer_id": user_id,
            "success_url": success_url or DEFAULT_POLAR_SUCCESS_URL,
            "return_url": cancel_url or DEFAULT_POLAR_RETURN_URL,
            "allow_discount_codes": False,
            "metadata": {
                "fluctara_session_id": local_session_id,
                "user_id": user_id,
                "tier": tier.name,
                "interval": interval.value,
            },
        }
        try:
            response = httpx.post(
                f"{self._api_base}/v1/checkouts/",
                headers=self._headers(),
                json=payload,
                timeout=POLAR_TIMEOUT_S,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise BillingProviderError("Polar checkout session could not be created") from exc
        try:
            body = response.json()
        except ValueError as exc:
            raise BillingProviderError("Polar checkout response is invalid") from exc
        if not isinstance(body, dict):
            raise BillingProviderError("Polar checkout response is invalid")
        url = body.get("url")
        if not isinstance(url, str) or not url:
            raise BillingProviderError("Polar checkout response did not include a URL")
        amount = body.get("amount")
        currency = body.get("currency")
        if (
            type(amount) is not int
            or amount < 0
            or not isinstance(currency, str)
            or len(currency) != 3
            or not currency.isascii()
            or not currency.isalpha()
        ):
            raise BillingProviderError(
                "Polar checkout response did not include a valid price quote"
            )
        return PolarQuote(url=url, amount_minor=amount, currency=currency.lower())

    def customer_subscription(self, user_id: str) -> dict[str, Any] | None:
        """Resolve the account's best active subscription from Polar customer state.

        A customer Polar does not know is absence, not failure. A response that
        is not an object, or whose ``active_subscriptions`` is not a list, is a
        contract failure and refuses rather than reading as "no membership" —
        that distinction is what stops an outage presenting a paying account as
        Free. Subscriptions on unrecognised products are ignored, and the
        highest tier wins when several match.

        Parameters
        ----------
        user_id : str
            Account whose external customer state is read.

        Returns
        -------
        dict[str, Any] | None
            A subscription record, or None when the customer or a recognised
            subscription is absent.

        Raises
        ------
        BillingProviderError
            The call fails or the response is malformed.
        """
        try:
            response = httpx.get(
                f"{self._api_base}/v1/customers/external/{quote(user_id, safe='')}/state",
                headers=self._headers(),
                timeout=POLAR_TIMEOUT_S,
            )
        except httpx.HTTPError as exc:
            raise BillingProviderError("Polar customer state could not be loaded") from exc
        if response.status_code == 404:
            return None
        try:
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise BillingProviderError("Polar customer state could not be loaded") from exc
        try:
            body = response.json()
        except ValueError as exc:
            raise BillingProviderError("Polar returned invalid customer state") from exc
        if not isinstance(body, dict):
            raise BillingProviderError("Polar returned invalid customer state")
        subscriptions = body.get("active_subscriptions")
        if not isinstance(subscriptions, list):
            raise BillingProviderError("Polar returned invalid customer subscriptions")

        product_tiers = {
            product_id: (tier, interval) for (tier, interval), product_id in self._products.items()
        }
        best: tuple[Tier, BillingInterval, dict[str, Any]] | None = None
        for raw_sub in subscriptions:
            if not isinstance(raw_sub, dict):
                continue
            product_id = raw_sub.get("product_id")
            if not isinstance(product_id, str):
                continue
            mapping = product_tiers.get(product_id)
            if mapping is None:
                continue
            tier, interval = mapping
            if best is None or tier > best[0]:
                best = (tier, interval, raw_sub)
        if best is None:
            return None
        tier, interval, raw_sub = best
        return {
            "subscription_id": raw_sub.get("id", ""),
            "user_id": user_id,
            "tier": tier.name,
            "status": raw_sub.get("status", "active"),
            "interval": "monthly" if interval == BillingInterval.MONTHLY else "yearly",
            "current_period_start": raw_sub.get("current_period_start", ""),
            "current_period_end": raw_sub.get("current_period_end", ""),
            "stripe_subscription_id": None,
            "stripe_customer_id": body.get("id"),
            "created_at": raw_sub.get("created_at", ""),
            "canceled_at": raw_sub.get("canceled_at"),
            "renews": raw_sub.get("status") == "active"
            and raw_sub.get("cancel_at_period_end") is False,
        }

    def customer_portal(self, user_id: str, return_url: str) -> str | None:
        """Open a short session on the customer's own page at Polar.

        There a member changes the plan and reads the exact amount before confirming it.

        Parameters
        ----------
        user_id : str
            Account whose external customer id opens the page.
        return_url : str
            Address of the button that leads back to the application.

        Returns
        -------
        str | None
            Address of the page, or None when Polar knows no such customer.

        Raises
        ------
        BillingProviderError
            The call fails or the answer carries no usable address.
        """
        try:
            response = httpx.post(
                f"{self._api_base}/v1/customer-sessions/",
                headers=self._headers(),
                json={"external_customer_id": user_id, "return_url": return_url},
                timeout=POLAR_TIMEOUT_S,
            )
        except httpx.HTTPError as exc:
            raise BillingProviderError("Polar customer page could not be opened") from exc
        if response.status_code == 422 and _names_unknown_customer(response):
            return None
        try:
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise BillingProviderError("Polar customer page could not be opened") from exc
        url = body.get("customer_portal_url") if isinstance(body, dict) else None
        if not isinstance(url, str) or not url:
            raise BillingProviderError("Polar customer page has no address")
        return url

    def schedule_cancellation(self, subscription_id: str) -> bool:
        """End one subscription when its paid period ends.

        Polar refuses to schedule an end twice. That answer means the wanted state is
        already there, so it is reported as success; every other refusal is a failure.

        Parameters
        ----------
        subscription_id : str
            Provider subscription identifier.

        Returns
        -------
        bool
            True when the subscription will end with its period, False when it was unknown.

        Raises
        ------
        BillingProviderError
            The call fails or Polar rejects it.
        """
        try:
            response = httpx.patch(
                f"{self._api_base}/v1/subscriptions/{quote(subscription_id, safe='')}",
                headers=self._headers(),
                json={"cancel_at_period_end": True},
                timeout=POLAR_TIMEOUT_S,
            )
        except httpx.HTTPError as exc:
            raise BillingProviderError("Polar subscription could not be canceled") from exc
        if response.status_code == 404:
            return False
        if response.status_code == 403 and _error_code(response) == "AlreadyCanceledSubscription":
            return True
        try:
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise BillingProviderError("Polar subscription could not be canceled") from exc
        return True

    def revoke_subscription(self, subscription_id: str) -> bool:
        """End one subscription at Polar at once.

        A subscription Polar does not know is reported as not revoked rather
        than as success, so an end is never claimed for a record the provider
        never had. Polar refuses to end a subscription twice; that answer means it
        has ended, also when it was only scheduled before, and is success.

        Parameters
        ----------
        subscription_id : str
            Provider subscription identifier.

        Returns
        -------
        bool
            True when the subscription has ended, False when it was unknown.

        Raises
        ------
        BillingProviderError
            The call fails or Polar rejects it.
        """
        try:
            response = httpx.delete(
                f"{self._api_base}/v1/subscriptions/{quote(subscription_id, safe='')}",
                headers=self._headers(),
                timeout=POLAR_TIMEOUT_S,
            )
        except httpx.HTTPError as exc:
            raise BillingProviderError("Polar subscription could not be canceled") from exc
        if response.status_code == 404:
            return False
        if response.status_code == 403 and _error_code(response) == "AlreadyCanceledSubscription":
            return True
        try:
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise BillingProviderError("Polar subscription could not be canceled") from exc
        return True
