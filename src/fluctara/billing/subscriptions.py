# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Subscription Billing
"""Subscription billing: subscription management, checkout sessions, invoices.

Selects one configured provider for subscription lifecycle operations:
- Demo mode (default): generates test checkout URLs
- Polar mode: creates real Polar checkout sessions and reconciles entitlement
  from Polar Customer State by external customer ID
- Stripe mode: preparatory secondary lifecycle when only Stripe is configured;
  new checkouts are refused until the fallback is qualified
"""

from __future__ import annotations

import hashlib
import hmac
import math
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from fluctara.billing.access_grants import (
    GRANTED_ACCESS_EMAILS_ENV,
    GRANTED_ACCESS_JSON_ENV,
    GRANTED_ACCESS_TIER_ENV,
    GrantedAccess,
    grant_from_record,
    grant_is_expired,
    load_configured_grants,
    normalise_email,
)
from fluctara.billing.grant_authority_store import GrantAction, GrantAuthorityStore, GrantConflict
from fluctara.billing.polar_provider import PolarProvider, load_polar_products
from fluctara.billing.provider_contracts import (
    DEFAULT_POLAR_API_BASE,
    DEFAULT_POLAR_RETURN_URL,
    DEFAULT_POLAR_SUCCESS_URL,
    POLAR_PRODUCT_ENV,
    BillingInterval,
    BillingProvider,
    BillingProviderError,
    MembershipExistsError,
    SubscriptionStatus,
)
from fluctara.billing.sqlite_store import SQLiteBillingStore
from fluctara.billing.stripe_lifecycle import (
    SUBSCRIPTION_EVENTS,
    iso_timestamp,
    state_from_event,
    stripe_id,
)
from fluctara.billing.stripe_provider import StripeProvider
from fluctara.config import billing_db_path, is_production
from fluctara.platform.membership import PRICING, PRICING_CURRENCY, Tier
from fluctara.webhooks.replay_store import signatures_match

# Reject webhook events whose signature timestamp is older than this (replay
# protection), matching Stripe's default tolerance.
WEBHOOK_TOLERANCE_S = 300

#: How long one Polar answer naming an account's subscription is reused, in seconds.
#: Within it, admission and quota checks read the cached answer instead of calling Polar
#: (whose timeout is 10 s) on every request. An answer that names no subscription is not
#: cached, so a new or renewed subscription counts at once. A Polar webhook about the
#: account, or a cancellation made here, drops the cached answer at once.
SUBSCRIPTION_CACHE_TTL_S = 60.0

__all__ = [
    "DEFAULT_POLAR_API_BASE",
    "DEFAULT_POLAR_RETURN_URL",
    "DEFAULT_POLAR_SUCCESS_URL",
    "GRANTED_ACCESS_EMAILS_ENV",
    "GRANTED_ACCESS_JSON_ENV",
    "GRANTED_ACCESS_TIER_ENV",
    "POLAR_PRODUCT_ENV",
    "SUBSCRIPTION_CACHE_TTL_S",
    "WEBHOOK_TOLERANCE_S",
    "BillingInterval",
    "BillingProvider",
    "BillingProviderError",
    "CheckoutSession",
    "GrantedAccess",
    "Invoice",
    "Subscription",
    "SubscriptionBilling",
    "SubscriptionStatus",
]


@dataclass
class Subscription:
    """A subscription as the billing store holds it: tier, interval, status and paid period.

    The ``stripe_*`` ids are set only for subscriptions managed through Stripe.
    """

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
    """A checkout started for one tier and interval; ``url`` is where the payer completes it."""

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
    """A charge against a subscription for one billing period, in the smallest currency unit."""

    invoice_id: str
    user_id: str
    subscription_id: str
    amount_cents: int
    currency: str = "usd"
    status: str = "paid"
    period_start: str = ""
    period_end: str = ""
    created_at: str = ""


def _paid_period_lasts(subscription: dict[str, Any]) -> bool:
    """Return whether a cached Polar subscription's paid period has not yet ended.

    Only a readable, timezone-aware ``current_period_end`` in the future qualifies;
    anything else fails closed.
    """
    end = subscription.get("current_period_end")
    if not isinstance(end, str) or not end:
        return False
    try:
        period_end = datetime.fromisoformat(end)
    except ValueError:
        return False
    if period_end.tzinfo is None:
        return False
    return period_end > datetime.now(UTC)


class SubscriptionBilling:
    """Manages subscriptions, checkout sessions, and invoice history.

    Polar answers naming an account's subscription are cached per account for
    ``subscription_cache_ttl_s`` seconds (:data:`SUBSCRIPTION_CACHE_TTL_S` by default) and
    kept through a Polar outage while the cached subscription's paid period lasts; see
    :meth:`get_subscription`. The cache lives in this process: in a deployment with
    several workers, a webhook reaches one of them, and the others notice the change
    within one TTL.
    """

    def __init__(self, *, subscription_cache_ttl_s: float = SUBSCRIPTION_CACHE_TTL_S) -> None:
        """Open the billing store and read the provider configuration.

        Parameters
        ----------
        subscription_cache_ttl_s : float
            Lifetime of a cached subscription in seconds.

        Raises
        ------
        ValueError
            If ``subscription_cache_ttl_s`` is a boolean, or not a positive, finite number of
            seconds.
        """
        if isinstance(subscription_cache_ttl_s, bool) or not (
            math.isfinite(subscription_cache_ttl_s) and subscription_cache_ttl_s > 0
        ):
            raise ValueError(
                "subscription_cache_ttl_s must be a positive, finite number of seconds"
            )
        self._subscription_cache_ttl_s = subscription_cache_ttl_s
        # Per account: when the answer was asked for, and the subscription Polar named.
        self._subscription_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        # Per account: bumped by every invalidation and by every answer that names no
        # subscription, so an answer that was in flight meanwhile is not stored over them.
        self._subscription_generation: dict[str, int] = {}
        self._subscription_cache_lock = threading.Lock()
        self._store = SQLiteBillingStore(billing_db_path())
        self._stripe_key: str | None = os.environ.get("STRIPE_SECRET_KEY")
        self._webhook_secret: str | None = os.environ.get("STRIPE_WEBHOOK_SECRET")
        self._polar_token: str | None = os.environ.get("POLAR_ACCESS_TOKEN")
        self._polar_webhook_secret: str | None = os.environ.get("POLAR_WEBHOOK_SECRET")
        self._polar_api_base = os.environ.get("POLAR_API_BASE", DEFAULT_POLAR_API_BASE)
        self._polar_products = load_polar_products()
        configured_grants = load_configured_grants()
        if configured_grants:
            now = datetime.now(UTC).isoformat()
            self._store.upsert_grants(
                {**asdict(grant), "created_at": now} for grant in configured_grants.values()
            )

    def _polar(self) -> PolarProvider:
        """Build a Polar adapter from the credentials currently configured.

        Built per call rather than held, so a credential changed after
        construction takes effect. The adapter performs no work until asked.

        Returns
        -------
        PolarProvider
            Adapter bound to the current token, API base and product map.
        """
        return PolarProvider(
            token=self._polar_token,
            api_base=self._polar_api_base,
            products=self._polar_products,
        )

    def _stripe(self) -> StripeProvider:
        """Build a Stripe adapter from the secret key currently configured.

        Returns
        -------
        StripeProvider
            Adapter bound to the current secret key.
        """
        return StripeProvider(secret_key=self._stripe_key)

    @property
    def is_live(self) -> bool:
        """Whether this engine talks to a real provider rather than the demo store."""
        return self.provider != "demo"

    @property
    def provider(self) -> BillingProvider:
        """The active billing backend."""
        if self._polar().configured:
            return "polar"
        if self._stripe().configured:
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
        """Number of persisted email grants, reflecting committed revocations."""
        return len(self._store.list_grants())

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
        timestamp: str | None = None
        signatures: list[str] = []
        for part in sig_header.split(","):
            if "=" not in part:
                continue
            key, value = part.split("=", 1)
            key = key.strip()
            value = value.strip()
            if key == "t" and timestamp is None:
                timestamp = value
            elif key == "v1" and value:
                signatures.append(value)
        if not timestamp or not signatures:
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
        matched = False
        for signature in signatures:
            matched = matched or signatures_match(signature, expected)
        return matched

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
        success_url : str
            Redirect destinations, or empty strings for provider defaults.
        cancel_url : str
            Redirect destinations, or empty strings for provider defaults.

        Returns
        -------
        CheckoutSession
            Pending checkout with integer minor-unit amount and currency.
            Polar supplies its checkout quote; non-production demo uses the catalogue.

        Raises
        ------
        ValueError
            Tier or billing interval is not a supported self-service option.
        BillingProviderError
            Live payment configuration is unavailable; production never falls back to demo.
        MembershipExistsError
            Polar holds a paid membership of the account; its plan is changed there.
        """
        try:
            parsed = Tier[tier.upper()]
        except (KeyError, AttributeError) as exc:
            raise ValueError("Unknown membership tier") from exc
        if parsed not in {Tier.PREMIUM, Tier.PRO}:
            raise ValueError("Only Premium and Pro support self-service checkout")
        if self.provider == "stripe":
            raise BillingProviderError(
                "New checkout requires Polar; Stripe fallback is unavailable"
            )
        if self.provider == "demo" and is_production():
            raise BillingProviderError("Payment provider is unavailable; demo checkout is disabled")
        prices = PRICING[parsed]
        amount = round(prices[0] * 100) if interval == "monthly" else round(prices[1] * 100)
        parsed_interval = BillingInterval(interval)

        sid = uuid.uuid4().hex[:16]
        now = datetime.now(UTC).isoformat()

        currency = PRICING_CURRENCY
        if self.provider == "polar":
            if self._polar().customer_subscription(user_id) is not None:
                raise MembershipExistsError("The account already has a paid membership")
            quote = self._polar().create_checkout(
                user_id=user_id,
                tier=parsed,
                interval=parsed_interval,
                local_session_id=sid,
                success_url=success_url,
                cancel_url=cancel_url,
            )
            url, amount, currency = quote.url, quote.amount_minor, quote.currency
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

    def complete_checkout(
        self,
        session_id: str,
        owner: str | None = None,
        *,
        stripe_subscription_id: str | None = None,
        stripe_customer_id: str | None = None,
    ) -> Subscription | None:
        """Complete a pending checkout once, preserving its quoted currency.

        Parameters
        ----------
        session_id : str
            Persisted checkout identifier.
        owner : str | None
            Required account owner for customer calls; None for internal calls.
        stripe_subscription_id : str | None
            Provider ids from a verified Stripe ``checkout.session.completed`` event. When a
            provider state for the subscription was recorded earlier, it applies at once, so
            a subscription Stripe already ended does not start active.
        stripe_customer_id : str | None
            Provider ids from a verified Stripe ``checkout.session.completed`` event. When a
            provider state for the subscription was recorded earlier, it applies at once, so
            a subscription Stripe already ended does not start active.

        Returns
        -------
        Subscription | None
            Subscription as stored after completion, or None when missing, already
            completed or not owned by the requested account. Invoice creation is atomic.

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
            stripe_subscription_id=stripe_subscription_id or None,
            stripe_customer_id=stripe_customer_id or None,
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
        if sub.stripe_subscription_id:
            stored = self._store.get_subscription_by_stripe_id(sub.stripe_subscription_id)
            # Invariant: complete_checkout has just committed this row, and no billing code
            # deletes subscription rows, so the bound row is always found.
            if stored is not None:  # pragma: no branch - the committed row cannot be absent
                return _subscription_from_record(stored)
        return sub

    def get_subscription(self, user_id: str) -> dict[str, Any] | None:
        """Resolve current provider rights without reviving historical local subscriptions.

        A confirmed Polar absence permits only an independent access grant.
        Retained local records remain available as history, not entitlement.

        An answer naming a subscription is reused for one cache TTL; an answer naming none
        is not cached, so a new or renewed subscription counts at once. When Polar cannot
        be reached after the TTL, a cached subscription whose paid period has not ended is
        still served, so an outage does not stop a paying account's playback. Without such
        an entry the provider error propagates: nothing is granted that Polar did not
        confirm.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.

        Returns
        -------
        dict[str, Any] | None
            Current provider subscription, or ``None`` when unavailable.

        Notes
        -----
        ``BillingProviderError`` — Polar fails and no cached subscription is still
        within its paid period.
        """
        if self.provider == "polar":
            polar_subscription = self._polar_subscription(user_id)
            if polar_subscription is not None:
                return polar_subscription
            return self.get_access_grant(user_id)
        sub = self._store.get_latest_subscription_for_user(user_id)
        if sub is None:
            return self.get_access_grant(user_id)
        return sub

    def invalidate_subscription(self, user_id: str) -> None:
        """Drop the cached Polar answer for ``user_id``, so the next read asks Polar.

        Called for every verified Polar webhook about the account and after a
        cancellation made here.
        """
        with self._subscription_cache_lock:
            self._forget_subscription(user_id)

    def _forget_subscription(self, user_id: str) -> None:
        """Drop the cached answer and refuse those under way; the caller holds the lock."""
        self._subscription_cache.pop(user_id, None)
        self._subscription_generation[user_id] = self._subscription_generation.get(user_id, 0) + 1

    def _polar_subscription(self, user_id: str) -> dict[str, Any] | None:
        """Return Polar's answer for ``user_id``: cached, fresh, or kept through an outage."""
        now = time.monotonic()
        with self._subscription_cache_lock:
            cached = self._subscription_cache.get(user_id)
            generation = self._subscription_generation.get(user_id, 0)
        if cached is not None and now - cached[0] < self._subscription_cache_ttl_s:
            return cached[1]
        try:
            answer = self._polar().customer_subscription(user_id)
        except BillingProviderError:
            # A webhook, a cancellation or another request that Polar answered meanwhile wins:
            # only the entry that is kept now is served, never the one read before the call.
            with self._subscription_cache_lock:
                still_current = self._subscription_generation.get(user_id, 0) == generation
                kept = self._subscription_cache.get(user_id)
                if still_current and kept is not None and _paid_period_lasts(kept[1]):
                    # Keep it for the usual time, so that not every read waits for the outage.
                    self._subscription_cache[user_id] = (time.monotonic(), kept[1])
                    return kept[1]
            raise
        with self._subscription_cache_lock:
            if answer is None:
                # Polar names no subscription: forget any older one, also one that a slower
                # question still brings, so a later outage cannot serve it.
                self._forget_subscription(user_id)
            elif self._subscription_generation.get(user_id, 0) == generation:
                self._subscription_cache[user_id] = (now, answer)
        return answer

    def stripe_subscription(self, stripe_subscription_id: str) -> Subscription | None:
        """Return the local subscription bound to a Stripe subscription, if any."""
        record = self._store.get_subscription_by_stripe_id(stripe_subscription_id)
        return None if record is None else _subscription_from_record(record)

    def cancel_subscription(self, user_id: str) -> bool:
        """Cancel the account's subscription at the active provider.

        Access lasts until the paid period ends, whichever provider holds the subscription.
        Polar keeps the only record of its subscriptions. Stripe schedules the end before
        the local row is marked, so a refused provider call leaves both unchanged. Demo and
        rows without a Stripe id are scheduled locally.
        """
        if self.provider == "polar":
            sub = self._polar().customer_subscription(user_id)
            if not sub or not sub.get("subscription_id"):
                # Polar names nothing to cancel, so a cached subscription is stale.
                self.invalidate_subscription(user_id)
                return False
            try:
                return self._polar().schedule_cancellation(cast(str, sub["subscription_id"]))
            finally:
                # Scheduled, refused or unknown: the cached answer is stale either way.
                self.invalidate_subscription(user_id)
        latest = self._store.get_latest_subscription_for_user(user_id)
        if latest is None or latest.get("status") != "active":
            return False
        stripe_subscription_id = latest.get("stripe_subscription_id")
        if self.provider == "stripe" and isinstance(stripe_subscription_id, str):
            self._stripe().schedule_cancellation(stripe_subscription_id)
        return self._store.cancel_latest_subscription_for_user(
            user_id,
            datetime.now(UTC).isoformat(),
        )

    def membership_portal(self, user_id: str, return_url: str) -> str | None:
        """Return the address where a member changes the plan of a Polar membership.

        Parameters
        ----------
        user_id : str
            Account that owns the membership.
        return_url : str
            Address of the button that leads back to the application.

        Returns
        -------
        str | None
            Address of the member's page at Polar, or None when there is none: another
            provider is active, or Polar does not know the account.

        Notes
        -----
        ``BillingProviderError`` — Polar could not be asked.
        """
        if self.provider != "polar":
            return None
        return self._polar().customer_portal(user_id, return_url)

    def end_refunded_subscription(self, subscription_id: str) -> bool:
        """End a Polar subscription whose running period was refunded in full.

        Parameters
        ----------
        subscription_id : str
            Polar subscription named by the verified refund event.

        Returns
        -------
        bool
            True when the subscription has ended, False when Polar does not know it.

        Notes
        -----
        ``BillingProviderError`` — Polar could not be asked, so the event has to be sent again.
        """
        return self._polar().revoke_subscription(subscription_id)

    def get_invoices(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """Return the subject's newest ``limit`` invoices from the billing store."""
        return self._store.list_invoices(user_id, limit)

    def get_checkout_session(self, session_id: str) -> dict[str, Any] | None:
        """Return the stored checkout session, or ``None`` when the id is unknown."""
        return self._store.get_checkout_session(session_id)

    def user_tier(self, user_id: str) -> str:
        """Use the same expiry and independent-grant resolution as listening admission."""
        from fluctara.billing.listening_policy import listening_policy

        return listening_policy(self, user_id).tier

    def get_access_grant(self, user_id: str) -> dict[str, Any] | None:
        """Read the account's unexpired operator grant independently of payment.

        The stored row is read on every call so a committed revocation is visible
        without rebuilding the billing engine.

        Parameters
        ----------
        user_id : str
            Registered account whose normalised email binds the stored grant.

        Returns
        -------
        dict[str, Any] | None
            Subscription-shaped grant, or None when missing or expired.
        """
        from fluctara.platform.user_store_provider import get_user_store

        user_store = get_user_store()
        user = user_store.get_user(user_id)
        if user is None or not user.email_verified_at or user_store.has_grant_suspension(user_id):
            return None
        email = normalise_email(user.email)
        if email is None:
            return None
        record = self._store.get_bound_grant(email)
        if record is None:
            return None
        if record["bound_user_id"] not in (None, user_id):
            return None
        try:
            grant = grant_from_record(record)
        except ValueError:
            return None
        if grant_is_expired(grant.expires_at):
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

    def transfer_access_grant(
        self,
        old_email: str,
        new_email: str,
        change_id: str,
        *,
        user_id: str | None = None,
    ) -> bool:
        """Move an old direct grant only after its config source is retired."""
        if old_email in load_configured_grants():
            return False
        if not self._store.transfer_grant(old_email, new_email, change_id, user_id=user_id):
            return False
        return (
            self._store.get_grant(old_email) is None
            and self._store.get_grant(new_email) is not None
        )

    def approve_access_grant_transition(
        self,
        old_email: str,
        new_email: str,
        change_id: str,
        *,
        user_id: str | None = None,
    ) -> tuple[bool, bool]:
        """Approve an identity transition, transferring a direct grant only if present."""
        if old_email in load_configured_grants():
            return False, False
        if self._store.get_grant(old_email) is None:
            if self._store.get_grant(new_email) is not None:
                transferred = self._store.transfer_grant(
                    old_email, new_email, change_id, user_id=user_id
                )
                return transferred, transferred
            return True, False
        transferred = self.transfer_access_grant(old_email, new_email, change_id, user_id=user_id)
        return transferred, transferred

    def revoke_access_grant_transition(
        self,
        old_email: str,
        new_email: str,
        change_id: str,
        target_user_id: str,
        operator_user_id: str,
    ) -> bool:
        """Retire an old-address grant instead of transferring it after identity proof."""
        if old_email in load_configured_grants() or self._store.get_grant(new_email) is not None:
            return False
        authority = GrantAuthorityStore(self._store)
        operation_id = f"email_change_revoke_{change_id}"
        prior = authority.read_action(operation_id)
        if prior is not None:
            return (
                prior["action"] == "revoke"
                and prior["target_user_id"] == target_user_id
                and prior["email"] == old_email
                and self._store.get_grant(old_email) is None
            )
        action = GrantAction(
            operation_id=operation_id,
            action="revoke",
            target_user_id=target_user_id,
            email=old_email,
            tier="FREE",
            reason="verified email change: retire old grant",
            operator_user_id=operator_user_id,
            preview_sha256=hashlib.sha256(
                f"email-change-revoke:{change_id}:{old_email}".encode()
            ).hexdigest(),
        )
        try:
            authority.apply(action)
        except GrantConflict:
            return False
        return self._store.get_grant(old_email) is None

    def handle_webhook(
        self,
        event_type: str,
        data: dict[str, Any],
        *,
        event_id: str = "",
        event_created: int = 0,
    ) -> dict[str, Any]:
        """Process a verified Stripe event in provider order and return the action taken.

        Parameters
        ----------
        event_type : str
            Stripe event type.
        data : dict[str, Any]
            The event's ``data.object``.
        event_id : str
            Stripe event id (``evt_…``), kept with the applied state.
        event_created : int
            The event's ``created`` Unix time; subscription states older than the one
            already applied are ignored.

        Returns
        -------
        dict[str, Any]
            ``action`` and ``ok``; subscription events also report ``transition`` —
            ``ended``, ``scheduled``, ``resumed`` or None — the Stripe subscription id, and the
            cancellation, end and observation times that key their notices.
        """
        if event_type == "checkout.session.completed":
            metadata = data.get("metadata")
            fallback = metadata.get("fluctara_session_id", "") if isinstance(metadata, dict) else ""
            session_id = data.get("client_reference_id") or fallback
            sub = self.complete_checkout(
                str(session_id),
                stripe_subscription_id=stripe_id(data.get("subscription")) or None,
                stripe_customer_id=stripe_id(data.get("customer")) or None,
            )
            result: dict[str, Any] = {"action": "subscription_created", "ok": sub is not None}
            if sub is not None:
                result["status"] = sub.status
                if sub.status == "ended":
                    result["ended_at"] = sub.current_period_end
            self._record_webhook(event_type, data, result)
            return result

        if event_type in SUBSCRIPTION_EVENTS:
            state = state_from_event(
                event_type, data, event_id=event_id, event_created=event_created
            )
            if state is None:
                result = {"action": "ignored_no_subscription", "ok": False}
            else:
                previous, applied = self._store.apply_stripe_subscription_state(state)
                result = {
                    "action": "subscription_state_applied" if applied else "ignored_stale",
                    "ok": True,
                    "stripe_subscription_id": state.stripe_subscription_id,
                    "transition": state.transition_from(previous) if applied else None,
                    "canceled_at": state.canceled_at,
                    "ended_at": state.ended_at,
                    "observed_at": iso_timestamp(event_created),
                }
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


def _subscription_from_record(record: dict[str, Any]) -> Subscription:
    """Rebuild a subscription from its stored row."""
    return Subscription(
        subscription_id=str(record["subscription_id"]),
        user_id=str(record["user_id"]),
        tier=str(record["tier"]),
        status=str(record["status"]),
        interval=str(record["interval"]),
        current_period_start=str(record["current_period_start"]),
        current_period_end=str(record["current_period_end"]),
        stripe_subscription_id=record.get("stripe_subscription_id"),
        stripe_customer_id=record.get("stripe_customer_id"),
        created_at=str(record["created_at"]),
        canceled_at=record.get("canceled_at"),
    )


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
