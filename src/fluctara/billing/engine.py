# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Billing engine: subscription management, checkout sessions, invoices.

Operates in two modes:
- Demo mode (default): no Stripe SDK, generates test checkout URLs
- Live mode: delegates to Stripe API via stripe-python (not bundled)
"""

from __future__ import annotations

import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from fluctara.platform.membership import PRICING, Tier, parse_tier


class SubscriptionStatus(StrEnum):
    ACTIVE = "active"
    PAST_DUE = "past_due"
    CANCELED = "canceled"
    TRIALING = "trialing"
    INCOMPLETE = "incomplete"


class BillingInterval(StrEnum):
    MONTHLY = "monthly"
    YEARLY = "yearly"


@dataclass
class Subscription:
    subscription_id: str
    user_id: str
    tier: str
    status: str = "active"
    interval: str = "monthly"
    current_period_start: str = ""
    current_period_end: str = ""
    stripe_subscription_id: str | None = None
    stripe_customer_id: str | None = None
    created_at: str = ""
    canceled_at: str | None = None


@dataclass
class CheckoutSession:
    session_id: str
    user_id: str
    tier: str
    interval: str
    amount_cents: int
    currency: str = "usd"
    url: str = ""
    status: str = "pending"
    created_at: str = ""


@dataclass
class Invoice:
    invoice_id: str
    user_id: str
    subscription_id: str
    amount_cents: int
    currency: str = "usd"
    status: str = "paid"
    period_start: str = ""
    period_end: str = ""
    created_at: str = ""


class BillingEngine:
    """Manages subscriptions, checkout sessions, and invoice history."""

    def __init__(self) -> None:
        self._subscriptions: dict[str, Subscription] = {}
        self._user_subs: dict[str, str] = {}  # user_id -> subscription_id
        self._sessions: dict[str, CheckoutSession] = {}
        self._invoices: dict[str, Invoice] = {}
        self._stripe_key: str | None = os.environ.get("STRIPE_SECRET_KEY")

    @property
    def is_live(self) -> bool:
        return self._stripe_key is not None

    def create_checkout_session(
        self,
        user_id: str,
        tier: str,
        interval: str = "monthly",
        success_url: str = "",
        cancel_url: str = "",
    ) -> CheckoutSession:
        parsed = parse_tier(tier)
        prices = PRICING.get(parsed, (0, 0))
        amount = round(prices[0] * 100) if interval == "monthly" else round(prices[1] * 100)

        sid = uuid.uuid4().hex[:16]
        now = datetime.now(UTC).isoformat()

        if self.is_live:
            url = self._stripe_checkout(user_id, parsed, interval, amount, success_url, cancel_url)
        else:
            url = f"/billing/success?session_id={sid}&tier={tier}&demo=true"

        session = CheckoutSession(
            session_id=sid,
            user_id=user_id,
            tier=tier.upper(),
            interval=interval,
            amount_cents=amount,
            url=url,
            status="pending",
            created_at=now,
        )
        self._sessions[sid] = session
        return session

    def complete_checkout(self, session_id: str) -> Subscription | None:
        cs = self._sessions.get(session_id)
        if not cs or cs.status != "pending":
            return None
        cs.status = "completed"

        now = datetime.now(UTC)
        delta = timedelta(days=30) if cs.interval == "monthly" else timedelta(days=365)

        sub = Subscription(
            subscription_id=uuid.uuid4().hex[:16],
            user_id=cs.user_id,
            tier=cs.tier,
            status="active",
            interval=cs.interval,
            current_period_start=now.isoformat(),
            current_period_end=(now + delta).isoformat(),
            created_at=now.isoformat(),
        )
        self._subscriptions[sub.subscription_id] = sub
        self._user_subs[cs.user_id] = sub.subscription_id

        inv = Invoice(
            invoice_id=uuid.uuid4().hex[:16],
            user_id=cs.user_id,
            subscription_id=sub.subscription_id,
            amount_cents=cs.amount_cents,
            period_start=sub.current_period_start,
            period_end=sub.current_period_end,
            created_at=now.isoformat(),
        )
        self._invoices[inv.invoice_id] = inv

        return sub

    def get_subscription(self, user_id: str) -> dict[str, Any] | None:
        sid = self._user_subs.get(user_id)
        if not sid:
            return None
        sub = self._subscriptions.get(sid)
        return asdict(sub) if sub else None

    def cancel_subscription(self, user_id: str) -> bool:
        sid = self._user_subs.get(user_id)
        if not sid:
            return False
        sub = self._subscriptions.get(sid)
        if not sub or sub.status == "canceled":
            return False
        sub.status = "canceled"
        sub.canceled_at = datetime.now(UTC).isoformat()
        return True

    def get_invoices(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        user_invs = [i for i in self._invoices.values() if i.user_id == user_id]
        user_invs.sort(key=lambda i: i.created_at, reverse=True)
        return [asdict(i) for i in user_invs[:limit]]

    def get_checkout_session(self, session_id: str) -> dict[str, Any] | None:
        cs = self._sessions.get(session_id)
        return asdict(cs) if cs else None

    def user_tier(self, user_id: str) -> str:
        sub = self.get_subscription(user_id)
        if sub and sub["status"] == "active":
            return sub["tier"]
        return "FREE"

    def handle_webhook(self, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        """Process Stripe webhook events. Returns action taken."""
        if event_type == "checkout.session.completed":
            session_id = data.get("metadata", {}).get("fluctara_session_id", "")
            sub = self.complete_checkout(session_id)
            return {"action": "subscription_created", "ok": sub is not None}

        if event_type == "customer.subscription.deleted":
            user_id = data.get("metadata", {}).get("user_id", "")
            ok = self.cancel_subscription(user_id)
            return {"action": "subscription_canceled", "ok": ok}

        if event_type == "invoice.paid":
            return {"action": "invoice_recorded", "ok": True}

        return {"action": "ignored", "event_type": event_type}

    def _stripe_checkout(
        self,
        user_id: str,
        tier: Tier,
        interval: str,
        amount_cents: int,
        success_url: str,
        cancel_url: str,
    ) -> str:
        """Create a real Stripe checkout session. Requires stripe-python."""
        try:
            import stripe

            stripe.api_key = self._stripe_key
            session = stripe.checkout.Session.create(
                payment_method_types=["card"],
                mode="subscription",
                line_items=[
                    {
                        "price_data": {
                            "currency": "usd",
                            "unit_amount": amount_cents,
                            "recurring": {"interval": "month" if interval == "monthly" else "year"},
                            "product_data": {"name": f"Fluctara {tier.name}"},
                        },
                        "quantity": 1,
                    }
                ],
                success_url=success_url or "https://fluctara.com/app/billing?success=true",
                cancel_url=cancel_url or "https://fluctara.com/app/billing?canceled=true",
                metadata={"user_id": user_id, "tier": tier.name},
            )
            return session.url or ""
        except ImportError:
            return f"/billing/success?demo=true&tier={tier.name}"
