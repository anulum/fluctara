# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Billing Provider Contracts
"""Shared vocabulary between the billing engine and its provider adapters.

Kept in its own module so an adapter can name a billing interval or raise the
provider error without importing the engine that drives it.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from fluctara.platform.membership import Tier

#: Backend that currently settles payments.
BillingProvider = Literal["demo", "polar", "stripe"]


class BillingProviderError(RuntimeError):
    """Raised when a live billing provider rejects or cannot complete a request.

    Carried by every provider-side failure: an unconfigured credential or
    product, a transport failure, a malformed or incomplete provider response,
    and a refusal to fall back to demo behaviour in production. The engine
    treats it as fail-closed and never downgrades an account because of it.
    """


class MembershipExistsError(RuntimeError):
    """Raised when a checkout would open a second membership beside a paid one.

    The plan of a running membership is changed at the provider, which shows the exact
    amount first. A second checkout would charge for both.
    """


class SubscriptionStatus(StrEnum):
    """Lifecycle state of a subscription as the engine records it."""

    ACTIVE = "active"
    PAST_DUE = "past_due"
    CANCELED = "canceled"
    TRIALING = "trialing"
    INCOMPLETE = "incomplete"


class BillingInterval(StrEnum):
    """Billing period a checkout and its subscription are quoted for."""

    MONTHLY = "monthly"
    YEARLY = "yearly"


#: Environment variable holding the Polar product id for each tier and interval.
POLAR_PRODUCT_ENV: dict[tuple[Tier, BillingInterval], str] = {
    (Tier.PREMIUM, BillingInterval.MONTHLY): "POLAR_PRODUCT_PREMIUM_MONTHLY",
    (Tier.PREMIUM, BillingInterval.YEARLY): "POLAR_PRODUCT_PREMIUM_YEARLY",
    (Tier.PRO, BillingInterval.MONTHLY): "POLAR_PRODUCT_PRO_MONTHLY",
    (Tier.PRO, BillingInterval.YEARLY): "POLAR_PRODUCT_PRO_YEARLY",
}

DEFAULT_POLAR_API_BASE = "https://api.polar.sh"
DEFAULT_POLAR_SUCCESS_URL = (
    "https://app.fluctara.com/membership?checkout=success&checkout_id={CHECKOUT_ID}"
)
DEFAULT_POLAR_RETURN_URL = "https://app.fluctara.com/membership?checkout=canceled"
