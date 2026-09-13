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
lifecycle events — subscription activation, cancellation, past-due, and paid
orders — onto the existing billing notification flow, reusing the same templates
and per-event idempotency keys.

Entitlement for Polar is reconciled by pulling the live subscription from Polar
(`SubscriptionBilling.get_subscription`); this handler only drives the durable mail
notices, so the checkout-complete route skips the active notice for Polar to
avoid double-sending the same confirmation.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from fluctara.billing.subscriptions import Subscription
from fluctara.platform.models import User

PROVIDER = "polar"
SUBSCRIPTION_ACTIVE_EVENTS = frozenset({"subscription.active", "subscription.created"})
SUBSCRIPTION_CANCELLED_EVENTS = frozenset({"subscription.canceled", "subscription.revoked"})
SUBSCRIPTION_PAST_DUE_EVENTS = frozenset({"subscription.past_due"})
ORDER_PAID_EVENTS = frozenset({"order.paid"})


class PolarWebhookError(RuntimeError):
    """Raised when a Polar webhook signature cannot be verified."""


class PolarNotificationFlow(Protocol):
    """Durable notice boundary the processor drives; ``BillingNotificationFlow`` satisfies it."""

    def queue_subscription_active(
        self, *, user: User, subscription: Subscription, session_id: str
    ) -> dict[str, Any]:
        """Queue the notice for an activated subscription."""

    def queue_subscription_cancelled(
        self, *, user: User, subscription: Subscription
    ) -> dict[str, Any]:
        """Queue the notice for a cancelled or revoked subscription."""

    def queue_payment_failed(
        self,
        *,
        user: User,
        provider: str,
        invoice_id: str,
        subscription_id: str,
        amount_due_cents: int,
        currency: str,
    ) -> dict[str, Any]:
        """Queue the notice for a past-due subscription."""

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
    onto one webhook-audit row.
    """

    event_type: str
    action: str
    ok: bool = True
    entity_id: str = ""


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
    from standardwebhooks import Webhook, WebhookVerificationError

    try:
        verified = Webhook(secret).verify(payload, dict(headers))
    except WebhookVerificationError as exc:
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


def _subscription_from(data: Any, user_id: str) -> Subscription:
    meta = _metadata(data)
    return Subscription(
        subscription_id=str(_attr(data, "id", "")),
        user_id=user_id,
        tier=str(meta.get("tier", "")).upper(),
        status=str(_attr(data, "status", "active")),
        interval=str(meta.get("interval", "monthly")),
        current_period_start=_iso(_attr(data, "current_period_start", "")),
        current_period_end=_iso(_attr(data, "current_period_end", "")),
        created_at=_iso(_attr(data, "created_at", "")),
    )


class PolarWebhookProcessor:
    """Map verified Polar events onto the durable billing notification flow."""

    def __init__(self, notification_flow: PolarNotificationFlow, users: UserLookup) -> None:
        self._flow = notification_flow
        self._users = users

    def process(self, event: Any) -> PolarWebhookOutcome:
        """Queue the notice for a supported event; unknown events are ignored."""
        event_type = str(_attr(event, "type", ""))
        data = _attr(event, "data", None)
        entity_id = str(_attr(data, "id", ""))

        def outcome(action: str) -> PolarWebhookOutcome:
            return PolarWebhookOutcome(event_type, action, entity_id=entity_id)

        user_id = _resolve_user_id(data)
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
        if event_type in SUBSCRIPTION_CANCELLED_EVENTS:
            self._flow.queue_subscription_cancelled(
                user=user,
                subscription=_subscription_from(data, user_id),
            )
            return outcome("subscription_cancelled_notified")
        if event_type in SUBSCRIPTION_PAST_DUE_EVENTS:
            self._flow.queue_payment_failed(
                user=user,
                provider=PROVIDER,
                invoice_id=entity_id,
                subscription_id=entity_id,
                amount_due_cents=int(_attr(data, "amount", 0) or 0),
                currency=str(_attr(data, "currency", "usd") or "usd"),
            )
            return outcome("payment_failed_notified")
        if event_type in ORDER_PAID_EVENTS:
            self._flow.queue_invoice_available(
                user=user,
                provider=PROVIDER,
                invoice_id=entity_id,
                subscription_id=str(_attr(data, "subscription_id", "") or ""),
                amount_paid_cents=int(_attr(data, "total_amount", 0) or 0),
                currency=str(_attr(data, "currency", "usd") or "usd"),
            )
            return outcome("invoice_available_notified")
        return outcome("ignored")
