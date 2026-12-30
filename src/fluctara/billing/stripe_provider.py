# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stripe Provider Transport
"""Stripe transport reserved for future fallback qualification.

Owns the secret key and the calls the engine needs: open a checkout whose
session and subscription both carry the account and the local checkout id, and
schedule a cancellation at the provider. The Stripe SDK is imported at call time
so an installation without it still starts and simply refuses Stripe calls.
New checkout admission is currently disabled in SubscriptionBilling until the
secondary provider completes end-to-end qualification.
"""

from __future__ import annotations

from fluctara.billing.provider_contracts import BillingProviderError
from fluctara.platform.membership import PRICING_CURRENCY, Tier

DEFAULT_STRIPE_SUCCESS_URL = "https://app.fluctara.com/membership?checkout=success"
DEFAULT_STRIPE_CANCEL_URL = "https://app.fluctara.com/membership?checkout=canceled"


class StripeProvider:
    """Create Stripe checkout sessions for a configured secret key."""

    def __init__(self, *, secret_key: str | None) -> None:
        """Keep the secret key; no request is made until a checkout is created.

        Parameters
        ----------
        secret_key : str | None
            Stripe secret key, or None when unconfigured.
        """
        self._secret_key = secret_key

    @property
    def configured(self) -> bool:
        """Whether a secret key is configured."""
        return bool(self._secret_key)

    def create_checkout(
        self,
        *,
        user_id: str,
        tier: Tier,
        interval: str,
        amount_minor: int,
        local_session_id: str,
        success_url: str,
        cancel_url: str,
    ) -> str:
        """Open a hosted Stripe checkout and return its URL.

        A response without a usable URL refuses rather than returning a
        success-shaped empty value, and a missing SDK refuses rather than
        falling through to demo behaviour.

        Parameters
        ----------
        user_id : str
            Account the checkout belongs to, carried in provider metadata.
        tier : Tier
            Membership tier being purchased.
        interval : str
            ``monthly`` or ``yearly``; anything else is billed yearly.
        amount_minor : int
            Price in the currency's minor units, from the local catalogue.
        local_session_id : str
            Local checkout id. Sent as ``client_reference_id`` and in the metadata of both
            the session and the subscription it creates, so ``checkout.session.completed``
            completes exactly this checkout and later ``customer.subscription.*`` events
            name the account.
        success_url : str
            Redirect destinations, or empty strings for the defaults.
        cancel_url : str
            Redirect destinations, or empty strings for the defaults.

        Returns
        -------
        str
            The hosted checkout URL.

        Raises
        ------
        BillingProviderError
            The Stripe dependency is unavailable, Stripe refuses the checkout, or its
            answer carries no URL.
        """
        try:
            import stripe
        except ImportError as exc:
            raise BillingProviderError("Stripe checkout dependency is unavailable") from exc
        stripe.api_key = self._secret_key
        metadata = {
            "user_id": user_id,
            "tier": tier.name,
            "interval": interval,
            "fluctara_session_id": local_session_id,
        }
        try:
            session = stripe.checkout.Session.create(
                allowed_payment_method_types=["card"],
                mode="subscription",
                line_items=[
                    {
                        "price_data": {
                            "currency": PRICING_CURRENCY,
                            "unit_amount": amount_minor,
                            "recurring": {"interval": "month" if interval == "monthly" else "year"},
                            "product_data": {"name": f"Fluctara {tier.name}"},
                        },
                        "quantity": 1,
                    }
                ],
                success_url=success_url or DEFAULT_STRIPE_SUCCESS_URL,
                cancel_url=cancel_url or DEFAULT_STRIPE_CANCEL_URL,
                client_reference_id=local_session_id,
                metadata=metadata,
                subscription_data={"metadata": metadata},
            )
        except stripe.StripeError as exc:
            raise BillingProviderError("Stripe checkout could not be opened") from exc
        # An answer without the field has no attribute of that name.
        url: object = getattr(session, "url", None)
        if not isinstance(url, str) or not url:
            raise BillingProviderError("Stripe checkout URL is unavailable")
        return url

    def schedule_cancellation(self, stripe_subscription_id: str) -> None:
        """Ask Stripe to end a subscription at its current period end.

        Paid access continues until the period end; Stripe then sends
        ``customer.subscription.deleted``, which ends it locally.

        Parameters
        ----------
        stripe_subscription_id : str
            Stripe subscription id (``sub_…``).

        Raises
        ------
        BillingProviderError
            The Stripe dependency is unavailable or Stripe refuses the change.
        """
        try:
            import stripe
        except ImportError as exc:
            raise BillingProviderError("Stripe cancellation dependency is unavailable") from exc
        stripe.api_key = self._secret_key
        try:
            stripe.Subscription.modify(stripe_subscription_id, cancel_at_period_end=True)
        except stripe.StripeError as exc:
            raise BillingProviderError("Stripe subscription could not be cancelled") from exc
