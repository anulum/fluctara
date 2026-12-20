# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Provider-ordered Stripe subscription state
"""Turn Stripe subscription events into ordered local subscription state.

Stripe delivers events at least once and in no guaranteed order. Rights in the legacy
Stripe mode come from the local subscription row, so that row must follow the provider's
own sequence: each ``customer.subscription.*`` event carries the whole subscription object
and the event's ``created`` time, and a state is applied only when it is not older than the
state already applied. A subscription the provider has ended stays ended — a late checkout
completion or an older update cannot revive it — and an ended subscription ends access at
once rather than at the period end.

Field names follow the Stripe API objects as typed by the installed ``stripe`` SDK
(API version ``2026-08-26.dahlia``): the billing period lives on subscription items
(``items.data[].current_period_end``); ``status``, ``cancel_at_period_end``,
``canceled_at`` and ``ended_at`` live on the subscription.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, TypeGuard

#: Provider statuses under which paid access continues.
ENTITLED_STATUSES = frozenset({"active", "trialing", "past_due"})
#: Provider statuses from which a subscription never returns to paid access.
ENDED_STATUSES = frozenset({"canceled", "incomplete_expired", "unpaid"})
SUBSCRIPTION_EVENTS = frozenset(
    {
        "customer.subscription.created",
        "customer.subscription.updated",
        "customer.subscription.deleted",
    }
)

Transition = Literal["ended", "scheduled", "resumed"]


@dataclass(frozen=True)
class StripeSubscriptionState:
    """One provider observation of a Stripe subscription.

    Attributes
    ----------
    stripe_subscription_id : str
        Stripe subscription id (``sub_…``).
    user_id : str
        Account from the subscription metadata, or empty when the event did not carry it.
    status : str
        Provider status as sent.
    ended : bool
        Whether the provider has ended the subscription.
    cancel_at_period_end : bool
        Whether the provider will end the subscription at the period end.
    current_period_end : str
        ISO 8601 end of the latest billing period, or empty when the event has none.
    ended_at : str
        ISO 8601 moment the provider ended access, or empty.
    canceled_at : str
        ISO 8601 moment of the latest cancellation request, or empty.
    event_created : int
        The event's ``created`` time in Unix seconds; the ordering key.
    event_id : str
        The event id (``evt_…``); breaks no ties, kept for audit.
    """

    stripe_subscription_id: str
    user_id: str
    status: str
    ended: bool
    cancel_at_period_end: bool
    current_period_end: str
    ended_at: str
    canceled_at: str
    event_created: int
    event_id: str

    @property
    def local_status(self) -> str:
        """Status of the local subscription row this state implies.

        ``ended`` and ``inactive`` grant nothing; ``canceled`` keeps access until the period
        end because the provider has only scheduled the cancellation; ``active`` grants access.
        """
        if self.ended:
            return "ended"
        if self.status not in ENTITLED_STATUSES:
            return "inactive"
        return "canceled" if self.cancel_at_period_end else "active"

    @property
    def access_until(self) -> str:
        """End of paid access: the provider's end time once ended, else the period end."""
        return self.ended_at if self.ended else self.current_period_end

    def supersedes(self, applied: StripeSubscriptionState | None) -> bool:
        """Whether this observation may replace the state already applied.

        An older event never replaces a newer one. An ended subscription is replaced only by
        another ended observation, so a delayed update with the same or a later timestamp
        cannot revive it.
        """
        if applied is None:
            return True
        if self.event_created < applied.event_created:
            return False
        return self.ended or not applied.ended

    def transition_from(self, applied: StripeSubscriptionState | None) -> Transition | None:
        """Return the customer-visible change this observation makes, if any."""
        if self.ended:
            return None if applied is not None and applied.ended else "ended"
        previously_scheduled = applied is not None and applied.cancel_at_period_end
        if self.cancel_at_period_end and not previously_scheduled:
            return "scheduled"
        if previously_scheduled and not self.cancel_at_period_end:
            return "resumed"
        return None


def stripe_id(value: object) -> str:
    """Return the id of an expandable Stripe field, whether sent as an id or an object."""
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        identifier = value.get("id")
        return identifier if isinstance(identifier, str) else ""
    return ""


def state_from_event(
    event_type: str, data: Mapping[str, Any], *, event_id: str, event_created: int
) -> StripeSubscriptionState | None:
    """Read a subscription event into a state, or None when it carries no subscription id."""
    subscription_id = stripe_id(data.get("id"))
    if event_type not in SUBSCRIPTION_EVENTS or not subscription_id.startswith("sub_"):
        return None
    status = data.get("status")
    status = status if isinstance(status, str) else ""
    ended = event_type == "customer.subscription.deleted" or status in ENDED_STATUSES
    metadata = data.get("metadata")
    user_id = metadata.get("user_id") if isinstance(metadata, Mapping) else None
    return StripeSubscriptionState(
        stripe_subscription_id=subscription_id,
        user_id=user_id if isinstance(user_id, str) else "",
        status=status,
        ended=ended,
        cancel_at_period_end=data.get("cancel_at_period_end") is True,
        current_period_end=iso_timestamp(_period_end(data)),
        ended_at=iso_timestamp(data.get("ended_at"))
        or (iso_timestamp(event_created) if ended else ""),
        canceled_at=iso_timestamp(data.get("canceled_at")),
        event_created=event_created,
        event_id=event_id,
    )


def _period_end(data: Mapping[str, Any]) -> object:
    """Latest item period end; the pre-2025 top-level field when an account still sends it."""
    items = data.get("items")
    entries = items.get("data") if isinstance(items, Mapping) else None
    ends = [
        entry["current_period_end"]
        for entry in entries or ()
        if isinstance(entry, Mapping) and _is_timestamp(entry.get("current_period_end"))
    ]
    if ends:
        return max(ends)
    return data.get("current_period_end")


def _is_timestamp(value: object) -> TypeGuard[int]:
    """Whether a value is a positive Unix timestamp (booleans are not)."""
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def iso_timestamp(value: object) -> str:
    """Render a Stripe Unix timestamp as ISO 8601 UTC; anything else is empty."""
    if not _is_timestamp(value):
        return ""
    return datetime.fromtimestamp(value, UTC).isoformat()
