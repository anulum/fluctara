# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stripe Provider Transport
"""Stripe checkout transport, retained as the fallback when only Stripe is configured.

Owns the secret key and the one call the engine needs. The Stripe SDK is
imported at call time so an installation without it still starts and simply
refuses Stripe checkout.
"""

from __future__ import annotations

from fluctara.billing.provider_contracts import BillingProviderError
from fluctara.platform.membership import PRICING_CURRENCY, Tier

DEFAULT_STRIPE_SUCCESS_URL = "https://fluctara.com/app/billing?success=true"
DEFAULT_STRIPE_CANCEL_URL = "https://fluctara.com/app/billing?canceled=true"


class StripeProvider:
    """Create Stripe checkout sessions for a configured secret key.

    Parameters
    ----------
    secret_key:
        Stripe secret key, or None when unconfigured.
    """

    def __init__(self, *, secret_key: str | None) -> None:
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
        success_url, cancel_url : str
            Redirect destinations, or empty strings for the defaults.

        Returns
        -------
        str
            The hosted checkout URL.

        Raises
        ------
        BillingProviderError
            The Stripe dependency is unavailable or the response carries no URL.
        """
        try:
            import stripe

            stripe.api_key = self._secret_key
            session = stripe.checkout.Session.create(
                payment_method_types=["card"],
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
                metadata={"user_id": user_id, "tier": tier.name},
            )
            url = session.url
            if not isinstance(url, str) or not url:
                raise BillingProviderError("Stripe checkout URL is unavailable")
            return url
        except ImportError as exc:
            raise BillingProviderError("Stripe checkout dependency is unavailable") from exc
