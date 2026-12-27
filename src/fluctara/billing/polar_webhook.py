# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar Webhook Handler
"""Polar webhook verification and lifecycle-notification dispatch.

Polar is the active checkout provider, but the durable billing webhook route was
Stripe-only (`POLAR_WEBHOOK_SECRET` was read yet never used). This module adds
Polar support: it verifies the standard-webhooks signature and maps Polar
lifecycle events — subscription activation, scheduled cancellation, withdrawal of
a cancellation, the actual end of paid access, past-due, and paid orders — onto the
durable billing notification flow. Notice idempotency follows lifecycle transitions,
so a redelivered or out-of-order event repeats no notice while a new transition of
the same subscription is still announced.

Entitlement for Polar is reconciled by pulling the live subscription from Polar
(`SubscriptionBilling.get_subscription`); this handler only drives the durable mail
notices, so the checkout-complete route skips the active notice for Polar to
avoid double-sending the same confirmation.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Protocol

from fluctara.billing.subscriptions import Subscription
from fluctara.platform.models import User
from fluctara.platform.polar_signatures import PolarSignatureError, verify_polar_signature

PROVIDER = "polar"
SUBSCRIPTION_ACTIVE_EVENTS = frozenset({"subscription.active", "subscription.created"})
SUBSCRIPTION_CANCELLED_EVENTS = frozenset({"subscription.canceled", "subscription.revoked"})
SUBSCRIPTION_RESUMED_EVENTS = frozenset({"subscription.uncanceled"})
SUBSCRIPTION_PAST_DUE_EVENTS = frozenset({"subscription.past_due"})
ORDER_PAID_EVENTS = frozenset({"order.paid"})
ORDER_REFUNDED_EVENTS = frozenset({"order.refunded"})
#: Orders that pay for a whole period. A metered order pays for less.
PERIOD_BILLING_REASONS = frozenset({"subscription_create", "subscription_cycle"})
#: A change of the plan pays the difference for the rest of the period, except when another
#: billing interval starts a new period with it.
PLAN_CHANGE_REASON = "subscription_update"
#: An order is written in one step with the start of the period it pays for, not exactly at
#: it. Two periods can begin on the same day, so the difference is minutes.
PERIOD_START_TOLERANCE = timedelta(minutes=5)
#: Billing intervals of a product and of a subscription, from the shortest to the longest.
BILLING_INTERVALS = ("day", "week", "month", "year")


class PolarWebhookError(RuntimeError):
    """Raised when a Polar webhook signature cannot be verified."""


class PolarNotificationFlow(Protocol):
    """Durable notice boundary the processor drives; ``BillingNotificationFlow`` satisfies it."""

    def queue_subscription_active(
        self, *, user: User, subscription: Subscription, session_id: str
    ) -> dict[str, Any]:
        """Queue the notice for an activated subscription."""
        ...

    def queue_subscription_cancelled(
        self, *, user: User, subscription: Subscription, cancellation_id: str = ""
    ) -> dict[str, Any] | None:
        """Queue the notice for a cancellation that keeps access until the period end."""

    def queue_subscription_ended(
        self, *, user: User, subscription: Subscription, ended_at: str
    ) -> dict[str, Any]:
        """Queue the notice for a subscription whose paid access has ended."""
        ...

    def queue_subscription_resumed(
        self, *, user: User, subscription: Subscription, resumed_at: str
    ) -> dict[str, Any] | None:
        """Queue the notice for a withdrawn cancellation."""

    def queue_payment_failed(
        self,
        *,
        user: User,
        provider: str,
        invoice_id: str,
        subscription_id: str,
        amount_due_cents: int,
        currency: str,
        occurrence: str = "",
    ) -> dict[str, Any]:
        """Queue the notice for a past-due subscription."""
        ...

    def queue_invoice_available(
        self,
        *,
        user: User,
        provider: str,
        invoice_id: str,
        subscription_id: str,
        amount_paid_cents: int,
        currency: str,
    ) -> dict[str, Any]:
        """Queue the notice for a paid order."""
        ...


class UserLookup(Protocol):
    """Minimal user-store boundary used to resolve the notice recipient."""

    def get_user(self, user_id: str) -> User | None:
        """Return the account for ``user_id`` or ``None`` when unknown."""


@dataclass(frozen=True)
class PolarWebhookOutcome:
    """Result of dispatching one verified Polar event.

    ``entity_id`` is the Polar object identifier (subscription or order id) the
    event was about. It is carried out so the caller can record each event under
    a distinct audit key: without it, every event of a given type would collapse
    onto one webhook-audit row. ``user_id`` is the account the event names, empty
    when it names none; the caller drops that account's cached membership answer.
    ``refunded_subscription_id`` names the subscription whose running period was refunded in
    full; the caller ends it, because Polar returns the money and keeps the subscription.
    """

    event_type: str
    action: str
    ok: bool = True
    entity_id: str = ""
    user_id: str = ""
    refunded_subscription_id: str = ""


def verify_polar_event(payload: bytes, headers: Mapping[str, str], secret: str) -> dict[str, Any]:
    """Verify the standard-webhooks signature and return the parsed event dict.

    Polar signs webhooks with the standard-webhooks scheme
    (``webhook-id``/``webhook-timestamp``/``webhook-signature`` against the
    base64 secret). Verifying with the reference implementation — which the Polar
    SDK itself is built on — keeps the security-critical check exact while
    staying decoupled from the SDK's versioned event models: a payment webhook
    must not drop a legitimately signed event because the installed SDK schema
    lags Polar's API. The handler reads fields defensively, so the plain parsed
    dict is sufficient and resilient.
    """
    try:
        verified = verify_polar_signature(payload, headers, secret)
    except PolarSignatureError as exc:
        raise PolarWebhookError("invalid polar webhook signature") from exc
    return verified if isinstance(verified, dict) else {}


def _attr(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _metadata(data: Any) -> Mapping[str, Any]:
    meta = _attr(data, "metadata", {}) or {}
    return meta if isinstance(meta, Mapping) else {}


def _iso(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    return str(value)


def _resolve_user_id(data: Any) -> str | None:
    """Resolve the Fluctara user from the checkout metadata, then the customer.

    `_polar_checkout` stamps ``metadata.user_id`` and ``external_customer_id`` on
    the Polar checkout, so both the subscription and the order carry it back.
    """
    candidate = _metadata(data).get("user_id")
    if not candidate:
        candidate = _attr(_attr(data, "customer", None), "external_id", None)
    return str(candidate) if candidate else None


def _subscription_from(data: Any, user_id: str, *, access_until: str = "") -> Subscription:
    meta = _metadata(data)
    return Subscription(
        subscription_id=str(_attr(data, "id", "")),
        user_id=user_id,
        tier=str(meta.get("tier", "")).upper(),
        status=str(_attr(data, "status", "active")),
        interval=str(meta.get("interval", "monthly")),
        current_period_start=_iso(_attr(data, "current_period_start", "")),
        current_period_end=access_until or _iso(_attr(data, "current_period_end", "")),
        created_at=_iso(_attr(data, "created_at", "")),
    )


def _has_ended(event_type: str, data: Any) -> bool:
    """Whether paid access has ended, rather than being scheduled to end.

    Polar sends ``subscription.canceled`` both when a customer schedules cancellation
    (status still ``active``, ``cancel_at_period_end`` true, ``ends_at`` in the future)
    and when a subscription is revoked (status ``canceled`` with ``ended_at``);
    ``subscription.revoked`` always means access ended.
    """
    if event_type == "subscription.revoked":
        return True
    return _attr(data, "status", "") == "canceled" or bool(_attr(data, "ended_at", None))


def _paid_a_shorter_interval(data: Any) -> bool:
    """Whether the order paid for a shorter interval than the subscription has now.

    A change from monthly to yearly payment starts a new period, and an order of its own pays
    for it. When both follow within minutes, only the interval tells the two orders apart. The
    other way round the longer order also pays for what follows, so its refund still counts.
    """
    order = _attr(_attr(data, "product", None), "recurring_interval", None)
    running = _attr(_attr(data, "subscription", None), "recurring_interval", None)
    if order not in BILLING_INTERVALS or running not in BILLING_INTERVALS:
        return False
    return BILLING_INTERVALS.index(order) < BILLING_INTERVALS.index(running)


def _refunds_the_running_period(data: Any) -> bool:
    """Whether a refunded order paid for the period the subscription is in now.

    A refund of an earlier period leaves the running one paid. When the event gives no
    readable time for the order or for the period, an order for a whole period counts as the
    running one: the money for the only known period went back. An order for a change of the
    plan counts only when the running period verifiably began with it, as a change from
    monthly to yearly payment does.
    """
    reason = _attr(data, "billing_reason", "")
    if reason not in PERIOD_BILLING_REASONS | {PLAN_CHANGE_REASON}:
        return False
    if _paid_a_shorter_interval(data):
        return False
    changed = reason == PLAN_CHANGE_REASON
    period = _attr(data, "subscription", None)
    try:
        written = datetime.fromisoformat(_iso(_attr(data, "created_at", None)))
        started = datetime.fromisoformat(_iso(_attr(period, "current_period_start", None)))
        if changed:
            return abs(written - started) <= PERIOD_START_TOLERANCE
        return written + PERIOD_START_TOLERANCE >= started
    except TypeError, ValueError:
        return not changed


def _refund_outcome(kept: PolarWebhookOutcome, data: Any) -> PolarWebhookOutcome:
    """Name the subscription to end when its running period was refunded in full."""
    subscription_id = str(_attr(data, "subscription_id", "") or "")
    if (
        subscription_id
        and _attr(data, "status", "") == "refunded"
        and _refunds_the_running_period(data)
    ):
        return replace(
            kept, action="refunded_membership_ended", refunded_subscription_id=subscription_id
        )
    return kept


class PolarWebhookProcessor:
    """Map verified Polar events onto the durable billing notification flow."""

    def __init__(self, notification_flow: PolarNotificationFlow, users: UserLookup) -> None:
        """Queue notices through ``notification_flow`` and resolve users through ``users``."""
        self._flow = notification_flow
        self._users = users

    def process(self, event: Any) -> PolarWebhookOutcome:
        """Queue the notice for a supported event; unknown events are ignored."""
        event_type = str(_attr(event, "type", ""))
        data = _attr(event, "data", None)
        entity_id = str(_attr(data, "id", ""))

        user_id = _resolve_user_id(data)

        def outcome(action: str) -> PolarWebhookOutcome:
            return PolarWebhookOutcome(
                event_type, action, entity_id=entity_id, user_id=user_id or ""
            )

        if user_id is None:
            return outcome("ignored_no_user_reference")
        user = self._users.get_user(user_id)
        if user is None:
            return outcome("ignored_unknown_user")
        if event_type in SUBSCRIPTION_ACTIVE_EVENTS:
            self._flow.queue_subscription_active(
                user=user,
                subscription=_subscription_from(data, user_id),
                session_id=str(_metadata(data).get("fluctara_session_id", "")),
            )
            return outcome("subscription_active_notified")
        if event_type in SUBSCRIPTION_CANCELLED_EVENTS and _has_ended(event_type, data):
            ended_at = _iso(
                _attr(data, "ended_at", None)
                or _attr(data, "ends_at", None)
                or _attr(data, "canceled_at", None)
            )
            self._flow.queue_subscription_ended(
                user=user, subscription=_subscription_from(data, user_id), ended_at=ended_at
            )
            return outcome("subscription_ended_notified")
        if event_type in SUBSCRIPTION_CANCELLED_EVENTS:
            queued = self._flow.queue_subscription_cancelled(
                user=user,
                subscription=_subscription_from(
                    data, user_id, access_until=_iso(_attr(data, "ends_at", None))
                ),
                cancellation_id=_iso(_attr(data, "canceled_at", None)),
            )
            return outcome(
                "subscription_cancelled_notified" if queued is not None else "ignored_after_end"
            )
        if event_type in SUBSCRIPTION_RESUMED_EVENTS:
            queued = self._flow.queue_subscription_resumed(
                user=user,
                subscription=_subscription_from(data, user_id),
                resumed_at=_iso(_attr(data, "modified_at", None)),
            )
            return outcome(
                "subscription_resumed_notified" if queued is not None else "ignored_after_end"
            )
        if event_type in SUBSCRIPTION_PAST_DUE_EVENTS:
            self._flow.queue_payment_failed(
                user=user,
                provider=PROVIDER,
                invoice_id=entity_id,
                subscription_id=entity_id,
                amount_due_cents=int(_attr(data, "amount", 0) or 0),
                currency=str(_attr(data, "currency", "usd") or "usd"),
                occurrence=_iso(_attr(data, "past_due_at", None)),
            )
            return outcome("payment_failed_notified")
        if event_type in ORDER_REFUNDED_EVENTS | ORDER_PAID_EVENTS:
            return self._order(user, outcome("refund_kept_access"), data)
        return outcome("ignored")

    def _order(self, user: User, kept: PolarWebhookOutcome, data: Any) -> PolarWebhookOutcome:
        """Announce a paid order, or name the membership that a refunded one ends."""
        if kept.event_type in ORDER_REFUNDED_EVENTS:
            return _refund_outcome(kept, data)
        self._flow.queue_invoice_available(
            user=user,
            provider=PROVIDER,
            invoice_id=kept.entity_id,
            subscription_id=str(_attr(data, "subscription_id", "") or ""),
            amount_paid_cents=int(_attr(data, "total_amount", 0) or 0),
            currency=str(_attr(data, "currency", "usd") or "usd"),
        )
        return replace(kept, action="invoice_available_notified")
