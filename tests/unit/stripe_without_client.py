# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The Stripe adapter in an installation without the Stripe client
"""Run by the tests as a program of its own: both calls refuse when the client is absent."""

from __future__ import annotations

import pytest

from fluctara.billing.provider_contracts import BillingProviderError
from fluctara.billing.stripe_provider import StripeProvider
from fluctara.platform.membership import Tier
from tests.device_driver_installation import absent_package_folder

if __name__ == "__main__":
    absent_package_folder("stripe")
    provider = StripeProvider(secret_key="sk_test_local")
    with pytest.raises(BillingProviderError, match="checkout dependency is unavailable"):
        provider.create_checkout(
            user_id="user1",
            tier=Tier.PREMIUM,
            interval="monthly",
            amount_minor=999,
            local_session_id="checkout-1",
            success_url="",
            cancel_url="",
        )
    with pytest.raises(BillingProviderError, match="cancellation dependency is unavailable"):
        provider.schedule_cancellation("sub_123")
    print("both refused")
