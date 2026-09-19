# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stripe event payloads for ordered-state tests
"""Build Stripe subscription and checkout objects with the installed SDK's field names.

Shapes follow the Stripe objects typed by ``stripe`` 15.6.1 (API ``2026-08-26.dahlia``): the
billing period is on ``items.data[].current_period_end``; ``status``,
``cancel_at_period_end``, ``canceled_at`` and ``ended_at`` are on the subscription; the
event envelope carries ``id``, ``type``, ``created`` and ``data.object``. These are not
Stripe test-mode receipts — no Stripe test account is configured.
"""

from __future__ import annotations

import time
from typing import Any

#: Periods are relative to the test run, so access checks never expire with the calendar.
PERIOD_START = int(time.time()) - 86_400
PERIOD_END = PERIOD_START + 30 * 86_400
NEXT_PERIOD_END = PERIOD_END + 30 * 86_400


def subscription_object(
    subscription_id: str = "sub_ordered",
    *,
    user_id: str = "stripe-user",
    status: str = "active",
    cancel_at_period_end: bool = False,
    canceled_at: int | None = None,
    ended_at: int | None = None,
    period_end: int = PERIOD_END,
) -> dict[str, Any]:
    """A ``subscription`` object as Stripe sends it in ``customer.subscription.*`` events."""
    return {
        "id": subscription_id,
        "object": "subscription",
        "customer": "cus_ordered",
        "status": status,
        "cancel_at_period_end": cancel_at_period_end,
        "cancel_at": period_end if cancel_at_period_end else None,
        "canceled_at": canceled_at,
        "ended_at": ended_at,
        "items": {
            "object": "list",
            "data": [
                {
                    "id": "si_ordered",
                    "object": "subscription_item",
                    "current_period_start": PERIOD_START,
                    "current_period_end": period_end,
                }
            ],
        },
        "metadata": {
            "user_id": user_id,
            "tier": "PREMIUM",
            "interval": "monthly",
            "fluctara_session_id": "checkout-ordered",
        },
    }


def checkout_session_object(
    session_id: str, subscription_id: str = "sub_ordered", *, user_id: str = "stripe-user"
) -> dict[str, Any]:
    """A completed subscription-mode ``checkout.session`` object."""
    return {
        "id": "cs_test_ordered",
        "object": "checkout.session",
        "mode": "subscription",
        "status": "complete",
        "payment_status": "paid",
        "client_reference_id": session_id,
        "customer": "cus_ordered",
        "subscription": subscription_id,
        "metadata": {
            "user_id": user_id,
            "tier": "PREMIUM",
            "interval": "monthly",
            "fluctara_session_id": session_id,
        },
    }


def event(
    event_type: str, data_object: dict[str, Any], *, created: int, event_id: str
) -> dict[str, Any]:
    """A Stripe event envelope."""
    return {
        "id": event_id,
        "object": "event",
        "type": event_type,
        "created": created,
        "data": {"object": data_object},
    }
