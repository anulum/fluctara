# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Subscription Billing
"""Subscription billing: subscription management, checkout sessions, invoices.

Operates in two modes:
- Demo mode (default): generates test checkout URLs
- Polar mode: creates real Polar checkout sessions and reconciles entitlement
  from Polar Customer State by external customer ID
- Stripe mode: legacy fallback when only Stripe is configured
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Literal, cast
from urllib.parse import quote

import httpx

from fluctara.billing.sqlite_store import SQLiteBillingStore
from fluctara.config import billing_db_path, is_production
from fluctara.platform.membership import PRICING, PRICING_CURRENCY, Tier, parse_tier

# Reject webhook events whose signature timestamp is older than this (replay
# protection), matching Stripe's default tolerance.
WEBHOOK_TOLERANCE_S = 300
DEFAULT_POLAR_API_BASE = "https://api.polar.sh"
DEFAULT_POLAR_SUCCESS_URL = (
    "https://app.fluctara.com/membership?checkout=success&checkout_id={CHECKOUT_ID}"
)
DEFAULT_POLAR_RETURN_URL = "https://app.fluctara.com/membership?checkout=canceled"

BillingProvider = Literal["demo", "polar", "stripe"]
GRANTED_ACCESS_EMAILS_ENV = "FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS"
GRANTED_ACCESS_JSON_ENV = "FLUCTARA_BILLING_GRANTED_ACCESS"
GRANTED_ACCESS_TIER_ENV = "FLUCTARA_BILLING_GRANTED_ACCESS_TIER"


class SubscriptionStatus(StrEnum):
    ACTIVE = "active"
    PAST_DUE = "past_due"
    CANCELED = "canceled"
    TRIALING = "trialing"
    INCOMPLETE = "incomplete"


class BillingInterval(StrEnum):
    MONTHLY = "monthly"
    YEARLY = "yearly"


POLAR_PRODUCT_ENV: dict[tuple[Tier, BillingInterval], str] = {
    (Tier.PREMIUM, BillingInterval.MONTHLY): "POLAR_PRODUCT_PREMIUM_MONTHLY",
    (Tier.PREMIUM, BillingInterval.YEARLY): "POLAR_PRODUCT_PREMIUM_YEARLY",
    (Tier.PRO, BillingInterval.MONTHLY): "POLAR_PRODUCT_PRO_MONTHLY",
    (Tier.PRO, BillingInterval.YEARLY): "POLAR_PRODUCT_PRO_YEARLY",
}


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


@dataclass(frozen=True)
class GrantedAccess:
    email: str
    tier: str
    reason: str = "grandfathered"
    expires_at: str | None = None


class BillingProviderError(RuntimeError):
    """Raised when a live billing provider rejects or cannot complete a request."""


class SubscriptionBilling:
    """Manages subscriptions, checkout sessions, and invoice history."""

    def __init__(self) -> None:
        self._store = SQLiteBillingStore(billing_db_path())
        self._stripe_key: str | None = os.environ.get("STRIPE_SECRET_KEY")
        self._webhook_secret: str | None = os.environ.get("STRIPE_WEBHOOK_SECRET")
        self._polar_token: str | None = os.environ.get("POLAR_ACCESS_TOKEN")
        self._polar_webhook_secret: str | None = os.environ.get("POLAR_WEBHOOK_SECRET")
        self._polar_api_base = os.environ.get("POLAR_API_BASE", DEFAULT_POLAR_API_BASE).rstrip("/")
        self._polar_products = self._load_polar_products()
        configured_grants = self._load_granted_access()
        if configured_grants:
            now = datetime.now(UTC).isoformat()
            self._store.upsert_grants(
                {**asdict(grant), "created_at": now} for grant in configured_grants.values()
            )
        self._granted_access = {
            email: _grant_from_record(record) for email, record in self._store.list_grants().items()
        }

    @property
    def is_live(self) -> bool:
        return self.provider != "demo"

    @property
    def provider(self) -> BillingProvider:
        """The active billing backend."""
        if self._polar_token and self._polar_products:
            return "polar"
        if self._stripe_key:
            return "stripe"
        return "demo"

    @property
    def webhook_secret(self) -> str | None:
        """The Stripe webhook signing secret, or None in demo/unconfigured mode."""
        return self._webhook_secret

    @property
    def polar_webhook_secret(self) -> str | None:
        """The Polar webhook signing secret, or None when not configured."""
        return self._polar_webhook_secret

    def record_webhook(self, event_type: str, data: dict[str, Any], result: dict[str, Any]) -> None:
        """Persist a processed webhook event for auditing (public wrapper)."""
        self._record_webhook(event_type, data, result)

    @property
    def granted_access_count(self) -> int:
        """Number of configured email grants, without exposing the addresses."""
        return len(self._granted_access)

    def _load_polar_products(self) -> dict[tuple[Tier, BillingInterval], str]:
        products: dict[tuple[Tier, BillingInterval], str] = {}
        for key, env_name in POLAR_PRODUCT_ENV.items():
            product_id = os.environ.get(env_name)
            if product_id:
                products[key] = product_id
        return products

    def _load_granted_access(self) -> dict[str, GrantedAccess]:
        """Load email-based access grants from environment-backed vault config.

        `FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS` is the operationally simple
        comma/semicolon/newline separated allowlist. `FLUCTARA_BILLING_GRANTED_ACCESS`
        accepts JSON for per-address tier/reason/expiry metadata, so future
        grants can be added without changing billing code.
        """
        default_tier = parse_tier(os.environ.get(GRANTED_ACCESS_TIER_ENV, "ENTERPRISE")).name
        grants: dict[str, GrantedAccess] = {}

        raw_emails = os.environ.get(GRANTED_ACCESS_EMAILS_ENV, "")
        for email in _split_email_list(raw_emails):
            grants[email] = GrantedAccess(email=email, tier=default_tier)

        raw_json = os.environ.get(GRANTED_ACCESS_JSON_ENV, "")
        if not raw_json.strip():
            return grants
        try:
            configured = json.loads(raw_json)
        except json.JSONDecodeError:
            return grants

        def add_grant(email: object, value: object) -> None:
            normalized = _normalize_email(email)
            if normalized is None:
                return
            tier = default_tier
            reason = "grandfathered"
            expires_at: str | None = None
            if isinstance(value, str):
                tier = parse_tier(value).name
            elif isinstance(value, dict):
                tier = parse_tier(str(value.get("tier", default_tier))).name
                reason = str(value.get("reason", reason))
                raw_expires_at = value.get("expires_at")
                expires_at = raw_expires_at if isinstance(raw_expires_at, str) else None
            grants[normalized] = GrantedAccess(
                email=normalized,
                tier=tier,
                reason=reason,
                expires_at=expires_at,
            )

        if isinstance(configured, dict):
            for email, value in configured.items():
                add_grant(email, value)
        elif isinstance(configured, list):
            for value in configured:
                if isinstance(value, str):
                    add_grant(value, default_tier)
                elif isinstance(value, dict):
                    add_grant(value.get("email"), value)
        return grants

    def verify_webhook_signature(
        self, raw_body: bytes, sig_header: str | None, *, now: float | None = None
    ) -> bool:
        """Verify a Stripe `Stripe-Signature` header against the signing secret.

        Implements Stripe's `t=<ts>,v1=<hexdigest>` scheme: the signed payload is
        ``"{ts}.{raw_body}"`` HMAC-SHA256'd with the secret. Returns False for any
        missing/malformed/expired/mismatched input (fail-closed). Comparison is
        timing-safe. Only meaningful when a webhook secret is configured.
        """
        secret = self._webhook_secret
        if not secret or not sig_header:
            return False
        parts = dict(p.split("=", 1) for p in sig_header.split(",") if "=" in p)
        timestamp, signature = parts.get("t"), parts.get("v1")
        if not timestamp or not signature:
            return False
        try:
            ts = int(timestamp)
        except ValueError:
            return False
        current = time.time() if now is None else now
        if abs(current - ts) > WEBHOOK_TOLERANCE_S:
            return False
        signed = timestamp.encode() + b"." + raw_body
        expected = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature)

    def create_checkout_session(
        self,
        user_id: str,
        tier: str,
        interval: str = "monthly",
        success_url: str = "",
        cancel_url: str = "",
    ) -> CheckoutSession:
        """Create and persist a checkout without changing existing subscriptions.

        Parameters
        ----------
        user_id : str
            Account that owns the checkout.
        tier : str
            Premium or Pro; Free needs no checkout and Enterprise is individually agreed.
        interval : str
            ``monthly`` or ``yearly`` billing interval.
        success_url, cancel_url : str
            Redirect destinations, or empty strings for provider defaults.

        Returns
        -------
        CheckoutSession
            Pending checkout with integer minor-unit amount and currency.
            Polar supplies its checkout quote; demo and Stripe use the catalogue.

        Raises
        ------
        ValueError
            Tier or billing interval is not a supported self-service option.
        BillingProviderError
            Live payment configuration is unavailable; production never falls back to demo.
        """
        try:
            parsed = Tier[tier.upper()]
        except (KeyError, AttributeError) as exc:
            raise ValueError("Unknown membership tier") from exc
        if parsed not in {Tier.PREMIUM, Tier.PRO}:
            raise ValueError("Only Premium and Pro support self-service checkout")
        if self.provider == "demo" and is_production():
            raise BillingProviderError("Payment provider is unavailable; demo checkout is disabled")
        prices = PRICING[parsed]
        amount = round(prices[0] * 100) if interval == "monthly" else round(prices[1] * 100)
        parsed_interval = BillingInterval(interval)

        sid = uuid.uuid4().hex[:16]
        now = datetime.now(UTC).isoformat()

        currency = PRICING_CURRENCY
        if self.provider == "polar":
            url, amount, currency = self._polar_checkout(
                user_id=user_id,
                tier=parsed,
                interval=parsed_interval,
                local_session_id=sid,
                success_url=success_url,
                cancel_url=cancel_url,
            )
        elif self.provider == "stripe":
            url = self._stripe_checkout(user_id, parsed, interval, amount, success_url, cancel_url)
        else:
            url = f"/billing/success?session_id={sid}&tier={tier}&demo=true"

        session = CheckoutSession(
            session_id=sid,
            user_id=user_id,
            tier=tier.upper(),
            interval=interval,
            amount_cents=amount,
            currency=currency,
            url=url,
            status="pending",
            created_at=now,
        )
        self._store.upsert_checkout_session(asdict(session))
        return session

    def complete_checkout(self, session_id: str, owner: str | None = None) -> Subscription | None:
        """Complete a pending checkout once, preserving its quoted currency.

        Parameters
        ----------
        session_id : str
            Persisted checkout identifier.
        owner : str or None
            Required account owner for customer calls; None for internal calls.

        Returns
        -------
        Subscription or None
            Activated subscription, or None when missing, already completed or
            not owned by the requested account. Invoice creation is atomic.

        Raises
        ------
        BillingProviderError
            A customer attempts live activation without provider verification, or
            demo activation is attempted in production.
        """
        session_record = self._store.get_checkout_session(session_id)
        if session_record is None:
            return None
        cs = _checkout_session_from_record(session_record)
        if owner is not None and cs.user_id != owner:
            # A foreign caller's completion folds into the same not-found a missing
            # session returns: no cross-user activation, read-back or existence oracle.
            # ``owner=None`` is the unscoped provider-webhook / internal path.
            return None
        if cs.status != "pending":
            return None
        if owner is not None and self.is_live:
            raise BillingProviderError("Live membership requires verified provider payment")
        if self.provider == "demo" and is_production():
            raise BillingProviderError("Demo checkout completion is disabled in production")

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

        inv = Invoice(
            invoice_id=uuid.uuid4().hex[:16],
            user_id=cs.user_id,
            subscription_id=sub.subscription_id,
            amount_cents=cs.amount_cents,
            currency=cs.currency,
            period_start=sub.current_period_start,
            period_end=sub.current_period_end,
            created_at=now.isoformat(),
        )
        if not self._store.complete_checkout(session_id, asdict(sub), asdict(inv)):
            return None

        return sub

    def get_subscription(self, user_id: str) -> dict[str, Any] | None:
        if self.provider == "polar":
            polar_subscription = self._polar_subscription(user_id)
            if polar_subscription is not None:
                return polar_subscription
        sub = self._store.get_latest_subscription_for_user(user_id)
        if sub is None:
            return self.get_access_grant(user_id)
        return sub

    def cancel_subscription(self, user_id: str) -> bool:
        if self.provider == "polar":
            sub = self._polar_subscription(user_id)
            if not sub or not sub.get("subscription_id"):
                return False
            return self._polar_revoke_subscription(cast(str, sub["subscription_id"]))
        return self._store.cancel_latest_subscription_for_user(
            user_id,
            datetime.now(UTC).isoformat(),
        )

    def get_invoices(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        return self._store.list_invoices(user_id, limit)

    def get_checkout_session(self, session_id: str) -> dict[str, Any] | None:
        return self._store.get_checkout_session(session_id)

    def user_tier(self, user_id: str) -> str:
        """Use the same expiry and independent-grant resolution as listening admission."""
        from fluctara.billing.listening_policy import listening_policy

        return listening_policy(self, user_id).tier

    def get_access_grant(self, user_id: str) -> dict[str, Any] | None:
        """Return the account's unexpired operator grant, independently of payment.

        Parameters
        ----------
        user_id : str
            Registered account whose normalised email binds the stored grant.

        Returns
        -------
        dict or None
            Subscription-shaped grant, or None when missing or expired.
        """
        if not self._granted_access:
            return None
        from fluctara.platform.user_store_provider import get_user_store

        user = get_user_store().get_user(user_id)
        if user is None:
            return None
        email = _normalize_email(user.email)
        if email is None:
            return None
        grant = self._granted_access.get(email)
        if grant is None or _grant_is_expired(grant.expires_at):
            return None
        now = datetime.now(UTC).isoformat()
        grant_id = hashlib.sha256(email.encode()).hexdigest()[:16]
        return {
            "subscription_id": f"grant_{grant_id}",
            "user_id": user_id,
            "tier": grant.tier,
            "status": "active",
            "interval": "granted",
            "current_period_start": user.created_at,
            "current_period_end": grant.expires_at,
            "stripe_subscription_id": None,
            "stripe_customer_id": None,
            "created_at": user.created_at or now,
            "canceled_at": None,
            "source": "granted_access",
            "metadata": {"email": email, "reason": grant.reason},
        }

    def _polar_headers(self) -> dict[str, str]:
        token = self._polar_token
        if not token:
            raise BillingProviderError("Polar access token is not configured")
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def _polar_checkout(
        self,
        *,
        user_id: str,
        tier: Tier,
        interval: BillingInterval,
        local_session_id: str,
        success_url: str,
        cancel_url: str,
    ) -> tuple[str, int, str]:
        product_id = self._polar_products.get((tier, interval))
        if not product_id:
            raise BillingProviderError(
                f"Polar product is not configured for {tier.name} {interval}"
            )
        payload: dict[str, Any] = {
            "products": [product_id],
            "external_customer_id": user_id,
            "success_url": success_url or DEFAULT_POLAR_SUCCESS_URL,
            "return_url": cancel_url or DEFAULT_POLAR_RETURN_URL,
            "allow_discount_codes": True,
            "metadata": {
                "fluctara_session_id": local_session_id,
                "user_id": user_id,
                "tier": tier.name,
                "interval": interval.value,
            },
        }
        try:
            response = httpx.post(
                f"{self._polar_api_base}/v1/checkouts/",
                headers=self._polar_headers(),
                json=payload,
                timeout=10.0,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise BillingProviderError("Polar checkout session could not be created") from exc
        try:
            body = response.json()
        except ValueError as exc:
            raise BillingProviderError("Polar checkout response is invalid") from exc
        if not isinstance(body, dict):
            raise BillingProviderError("Polar checkout response is invalid")
        url = body.get("url")
        if not isinstance(url, str) or not url:
            raise BillingProviderError("Polar checkout response did not include a URL")
        amount = body.get("amount")
        currency = body.get("currency")
        if (
            type(amount) is not int
            or amount < 0
            or not isinstance(currency, str)
            or len(currency) != 3
            or not currency.isascii()
            or not currency.isalpha()
        ):
            raise BillingProviderError(
                "Polar checkout response did not include a valid price quote"
            )
        return url, amount, currency.lower()

    def _polar_subscription(self, user_id: str) -> dict[str, Any] | None:
        try:
            response = httpx.get(
                f"{self._polar_api_base}/v1/customers/external/{quote(user_id, safe='')}/state",
                headers=self._polar_headers(),
                timeout=10.0,
            )
        except httpx.HTTPError as exc:
            raise BillingProviderError("Polar customer state could not be loaded") from exc
        if response.status_code == 404:
            return None
        try:
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise BillingProviderError("Polar customer state could not be loaded") from exc
        try:
            body = response.json()
        except ValueError as exc:
            raise BillingProviderError("Polar returned invalid customer state") from exc
        if not isinstance(body, dict):
            raise BillingProviderError("Polar returned invalid customer state")
        subscriptions = body.get("active_subscriptions")
        if not isinstance(subscriptions, list):
            raise BillingProviderError("Polar returned invalid customer subscriptions")

        product_tiers = {
            product_id: (tier, interval)
            for (tier, interval), product_id in self._polar_products.items()
        }
        best: tuple[Tier, BillingInterval, dict[str, Any]] | None = None
        for raw_sub in subscriptions:
            if not isinstance(raw_sub, dict):
                continue
            product_id = raw_sub.get("product_id")
            if not isinstance(product_id, str):
                continue
            mapping = product_tiers.get(product_id)
            if mapping is None:
                continue
            tier, interval = mapping
            if best is None or tier > best[0]:
                best = (tier, interval, raw_sub)
        if best is None:
            return None
        tier, interval, raw_sub = best
        return {
            "subscription_id": raw_sub.get("id", ""),
            "user_id": user_id,
            "tier": tier.name,
            "status": raw_sub.get("status", "active"),
            "interval": "monthly" if interval == BillingInterval.MONTHLY else "yearly",
            "current_period_start": raw_sub.get("current_period_start", ""),
            "current_period_end": raw_sub.get("current_period_end", ""),
            "stripe_subscription_id": None,
            "stripe_customer_id": body.get("id"),
            "created_at": raw_sub.get("created_at", ""),
            "canceled_at": raw_sub.get("canceled_at"),
        }

    def _polar_revoke_subscription(self, subscription_id: str) -> bool:
        try:
            response = httpx.delete(
                f"{self._polar_api_base}/v1/subscriptions/{quote(subscription_id, safe='')}",
                headers=self._polar_headers(),
                timeout=10.0,
            )
        except httpx.HTTPError as exc:
            raise BillingProviderError("Polar subscription could not be canceled") from exc
        if response.status_code == 404:
            return False
        try:
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise BillingProviderError("Polar subscription could not be canceled") from exc
        return True

    def handle_webhook(self, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        """Process Stripe webhook events. Returns action taken."""
        if event_type == "checkout.session.completed":
            session_id = data.get("metadata", {}).get("fluctara_session_id", "")
            sub = self.complete_checkout(session_id)
            result = {"action": "subscription_created", "ok": sub is not None}
            self._record_webhook(event_type, data, result)
            return result

        if event_type == "customer.subscription.deleted":
            user_id = data.get("metadata", {}).get("user_id", "")
            ok = self.cancel_subscription(user_id)
            result = {"action": "subscription_canceled", "ok": ok}
            self._record_webhook(event_type, data, result)
            return result

        if event_type == "invoice.paid":
            result = {"action": "invoice_recorded", "ok": True}
            self._record_webhook(event_type, data, result)
            return result

        if event_type == "invoice.payment_failed":
            result = {"action": "payment_failed_recorded", "ok": True}
            self._record_webhook(event_type, data, result)
            return result

        result = {"action": "ignored", "event_type": event_type}
        self._record_webhook(event_type, data, result)
        return result

    def _record_webhook(
        self,
        event_type: str,
        data: dict[str, Any],
        result: dict[str, Any],
    ) -> None:
        self._store.record_webhook_event(
            provider=self.provider,
            event_type=event_type,
            payload=data,
            action=str(result["action"]),
            ok=bool(result.get("ok", True)),
        )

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
                            "currency": PRICING_CURRENCY,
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
            url = session.url
            if not isinstance(url, str) or not url:
                raise BillingProviderError("Stripe checkout URL is unavailable")
            return url
        except ImportError as exc:
            raise BillingProviderError("Stripe checkout dependency is unavailable") from exc


def _normalize_email(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    email = value.strip().lower()
    return email or None


def _split_email_list(raw: str) -> list[str]:
    emails: list[str] = []
    for item in raw.replace(";", ",").replace("\n", ",").split(","):
        email = _normalize_email(item)
        if email is not None:
            emails.append(email)
    return emails


def _checkout_session_from_record(record: dict[str, Any]) -> CheckoutSession:
    return CheckoutSession(
        session_id=str(record["session_id"]),
        user_id=str(record["user_id"]),
        tier=str(record["tier"]),
        interval=str(record["interval"]),
        amount_cents=int(record["amount_cents"]),
        currency=str(record["currency"]),
        url=str(record["url"]),
        status=str(record["status"]),
        created_at=str(record["created_at"]),
    )


def _grant_from_record(record: dict[str, Any]) -> GrantedAccess:
    expires_at = record.get("expires_at")
    return GrantedAccess(
        email=str(record["email"]),
        tier=str(record["tier"]),
        reason=str(record["reason"]),
        expires_at=expires_at if isinstance(expires_at, str) else None,
    )


def _grant_is_expired(expires_at: str | None) -> bool:
    if not expires_at:
        return False
    try:
        value = expires_at.replace("Z", "+00:00")
        expires = datetime.fromisoformat(value)
    except ValueError:
        return True
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    return expires <= datetime.now(UTC)
