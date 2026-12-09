# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Billing
# License: GNU AGPL v3 | Commercial licensing available
"""Subscription billing, grants and listening admission.

``SubscriptionBilling`` resolves lazily, so workers that only touch the ledger skip the HTTP billing
imports.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fluctara.billing.subscriptions import SubscriptionBilling

__all__ = ["SubscriptionBilling"]


def __getattr__(name: str) -> Any:
    """Resolve ``SubscriptionBilling`` lazily so ledger workers skip HTTP billing imports."""
    if name == "SubscriptionBilling":
        from fluctara.billing.subscriptions import SubscriptionBilling

        globals()[name] = SubscriptionBilling
        return SubscriptionBilling
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
