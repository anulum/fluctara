# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Billing
"""Billing API: checkout sessions, subscriptions, invoices, webhooks."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool

from fluctara.api.v1.commerce_unavailable import (
    ACTIVATION_BY_PROVIDER,
    CHECKOUT_UNAVAILABLE,
    MEMBERSHIP_EXISTS,
    MEMBERSHIP_UNAVAILABLE,
    unavailable,
)
from fluctara.api.v1.deps import get_current_user_id
from fluctara.billing.notification_service import BillingNotificationFlow
from fluctara.billing.polar_webhook import (
    PolarWebhookError,
    PolarWebhookOutcome,
    PolarWebhookProcessor,
    verify_polar_event,
)
from fluctara.billing.provider_contracts import MembershipExistsError
from fluctara.billing.stripe_lifecycle import stripe_id
from fluctara.billing.subscriptions import BillingProviderError, Subscription, SubscriptionBilling
from fluctara.config import app_base_url
from fluctara.mail.provider import get_mail_service, get_mail_store
from fluctara.platform.user_store_provider import get_user_store
from fluctara.webhooks.replay_store import (
    POLAR_PROCESSED_RETENTION_S,
    REPLAY_ACQUIRED,
    REPLAY_IN_FLIGHT,
    REPLAY_PROCESSED,
    WEBHOOK_IN_FLIGHT_LEASE_S,
    claim_webhook_replay,
    finish_webhook_delivery,
    release_webhook_delivery,
)

router = APIRouter(prefix="/api/v1/billing", tags=["billing"])

_engine: SubscriptionBilling | None = None
_engine_lock = threading.Lock()


@dataclass(frozen=True)
class _PaymentFailedNoticeContext:
    """Bounded data extracted from a verified payment-failure webhook."""

    user_id: str
    invoice_id: str
    subscription_id: str
    amount_due_cents: int
    currency: str


@dataclass(frozen=True)
class _InvoiceAvailableNoticeContext:
    """Bounded data extracted from a verified paid-invoice webhook."""

    user_id: str
    invoice_id: str
    subscription_id: str
    amount_paid_cents: int
    currency: str


def _get_engine() -> SubscriptionBilling:
    global _engine
    # Threads ask for the plan at the same time. Two that open a new database together
    # fail with "database is locked", so the first one opens it and the others wait.
    with _engine_lock:
        if _engine is None:
            _engine = SubscriptionBilling()
        return _engine


def billing_engine() -> SubscriptionBilling:
    """Return the process-wide billing engine the billing routes use.

    Returns
    -------
    SubscriptionBilling
        The shared engine, created on first use.
    """
    return _get_engine()


def _billing_notification_flow() -> BillingNotificationFlow:
    """Build the process-wide billing notification flow from provider stores."""
    return BillingNotificationFlow(
        mail_store=get_mail_store(),
        mail_service=get_mail_service(),
    )


def _subscription_snapshot(record: dict[str, Any]) -> Subscription | None:
    """Normalize a billing subscription record to the bounded mail snapshot."""
    subscription_id = _string_field(record, "subscription_id")
    if not subscription_id:
        return None
    return Subscription(
        subscription_id=subscription_id,
        user_id=_string_field(record, "user_id"),
        tier=_string_field(record, "tier"),
        status=_string_field(record, "status", "active"),
        interval=_string_field(record, "interval", "monthly"),
        current_period_start=_string_field(record, "current_period_start"),
        current_period_end=_string_field(record, "current_period_end"),
        stripe_subscription_id=_optional_string_field(record, "stripe_subscription_id"),
        stripe_customer_id=_optional_string_field(record, "stripe_customer_id"),
        created_at=_string_field(record, "created_at"),
        canceled_at=_optional_string_field(record, "canceled_at"),
    )


def _string_field(record: dict[str, Any], key: str, default: str = "") -> str:
    """Return a string field from a provider/local record or a safe default."""
    value = record.get(key, default)
    return value if isinstance(value, str) else default


def _optional_string_field(record: dict[str, Any], key: str) -> str | None:
    """Return an optional string field from a provider/local record."""
    value = record.get(key)
    return value if isinstance(value, str) else None


def _mapping_field(record: dict[str, Any], key: str) -> dict[str, Any]:
    """Return a mapping field from a provider/local record or an empty mapping."""
    value = record.get(key)
    return value if isinstance(value, dict) else {}


def _int_field(record: dict[str, Any], key: str, default: int = 0) -> int:
    """Return an integer field from a provider/local record or a safe default."""
    value = record.get(key, default)
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def _payment_failed_notice_context(data: dict[str, Any]) -> _PaymentFailedNoticeContext | None:
    """Extract bounded mail context from a verified payment-failure webhook."""
    metadata = _mapping_field(data, "metadata")
    user_id = _string_field(metadata, "user_id")
    invoice_id = _string_field(data, "id")
    if not user_id or not invoice_id:
        return None
    return _PaymentFailedNoticeContext(
        user_id=user_id,
        invoice_id=invoice_id,
        subscription_id=_string_field(data, "subscription"),
        amount_due_cents=_int_field(data, "amount_due"),
        currency=_string_field(data, "currency").lower(),
    )


def _invoice_available_notice_context(
    data: dict[str, Any],
) -> _InvoiceAvailableNoticeContext | None:
    """Extract bounded mail context from a verified paid-invoice webhook."""
    metadata = _mapping_field(data, "metadata")
    user_id = _string_field(metadata, "user_id")
    invoice_id = _string_field(data, "id")
    if not user_id or not invoice_id:
        return None
    return _InvoiceAvailableNoticeContext(
        user_id=user_id,
        invoice_id=invoice_id,
        subscription_id=_string_field(data, "subscription"),
        amount_paid_cents=_int_field(data, "amount_paid"),
        currency=_string_field(data, "currency").lower(),
    )


def _queue_payment_failed_notice(data: dict[str, Any]) -> None:
    """Queue a payment-failure notice when verified webhook context is usable."""
    context = _payment_failed_notice_context(data)
    if context is None:
        return
    user = get_user_store().get_user(context.user_id)
    if user is None:
        return
    _billing_notification_flow().queue_payment_failed(
        user=user,
        provider="stripe",
        invoice_id=context.invoice_id,
        subscription_id=context.subscription_id,
        amount_due_cents=context.amount_due_cents,
        currency=context.currency,
    )


def _queue_invoice_available_notice(data: dict[str, Any]) -> None:
    """Queue an invoice-available notice when verified webhook context is usable."""
    context = _invoice_available_notice_context(data)
    if context is None:
        return
    user = get_user_store().get_user(context.user_id)
    if user is None:
        return
    _billing_notification_flow().queue_invoice_available(
        user=user,
        provider="stripe",
        invoice_id=context.invoice_id,
        subscription_id=context.subscription_id,
        amount_paid_cents=context.amount_paid_cents,
        currency=context.currency,
    )


def _on_app_origin(url: str) -> bool:
    """Return whether ``url`` has exactly the app's scheme and host, with no user information."""
    app = urlsplit(app_base_url())
    target = urlsplit(url)
    return (target.scheme, target.netloc) == (app.scheme, app.netloc)


class CheckoutRequest(BaseModel):
    """Subscription checkout request; the provider may only send the payer back to the app."""

    tier: str = Field(..., pattern="^(PREMIUM|PRO)$")
    interval: str = Field("monthly", pattern="^(monthly|yearly)$")
    success_url: str = Field("", max_length=2048)
    cancel_url: str = Field("", max_length=2048)

    @field_validator("success_url", "cancel_url")
    @classmethod
    def _return_to_app(cls, value: str) -> str:
        """Refuse a return URL off the app origin, so a checkout link cannot redirect elsewhere."""
        if value and not _on_app_origin(value):
            raise ValueError("checkout return URLs must be on the app origin")
        return value


# --- Checkout ---


@router.post("/checkout/session", summary="Start a checkout session")
async def create_checkout(
    req: CheckoutRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Create a payment checkout session for a subscription tier."""
    engine = _get_engine()
    try:
        session = await run_in_threadpool(
            engine.create_checkout_session,
            user_id=user_id,
            tier=req.tier,
            interval=req.interval,
            success_url=req.success_url,
            cancel_url=req.cancel_url,
        )
    except MembershipExistsError as exc:
        raise HTTPException(status_code=409, detail=MEMBERSHIP_EXISTS) from exc
    except BillingProviderError as exc:
        raise unavailable(CHECKOUT_UNAVAILABLE, exc, surface="membership checkout") from exc
    user = get_user_store().get_user(user_id)
    if user is not None:
        _billing_notification_flow().queue_checkout_created(user=user, session=session)
    return {
        "session_id": session.session_id,
        "url": session.url,
        "amount_cents": session.amount_cents,
        "currency": session.currency,
        "tier": session.tier,
        "interval": session.interval,
    }


@router.post("/checkout/complete/{session_id}", summary="Complete a checkout")
async def complete_checkout(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Finalise a checkout session and activate the subscription.

    The completion is bound to the caller: a checkout session belonging to another
    account is indistinguishable from a missing or already-completed one (same 404),
    so a foreign token can neither activate another user's subscription nor read its
    tier/status back. Customer completion is available only in non-production demo
    mode. Live payment activation belongs to verified provider webhooks.
    """
    engine = _get_engine()
    try:
        sub = engine.complete_checkout(session_id, owner=user_id)
    except BillingProviderError as exc:
        raise unavailable(ACTIVATION_BY_PROVIDER, exc, surface="membership activation") from exc
    if not sub:
        raise HTTPException(status_code=404, detail="Invalid or already-completed checkout session")
    user = get_user_store().get_user(sub.user_id)
    # Polar drives the active notice from its webhook (verified, redelivery-safe);
    # queueing here too would double-send the same confirmation, so skip it.
    if user is not None and engine.provider != "polar":
        _billing_notification_flow().queue_subscription_active(
            user=user,
            subscription=sub,
            session_id=session_id,
        )
    return {
        "subscription_id": sub.subscription_id,
        "tier": sub.tier,
        "status": sub.status,
        "current_period_end": sub.current_period_end,
    }


# --- Subscriptions ---


@router.get("/subscription", summary="Get the caller's subscription")
async def get_subscription(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the caller's current subscription record."""
    engine = _get_engine()
    try:
        sub = await run_in_threadpool(engine.get_subscription, user_id)
    except BillingProviderError as exc:
        raise unavailable(MEMBERSHIP_UNAVAILABLE, exc, surface="membership status") from exc
    if not sub:
        return {"tier": "FREE", "status": "none"}
    return sub


@router.post("/subscription/cancel", summary="Cancel the subscription")
async def cancel_subscription(user_id: str = Depends(get_current_user_id)) -> Any:
    """Cancel the caller's active subscription at the end of the paid period.

    Access lasts until that end. Polar and Stripe schedule it themselves, and their own
    ``subscription.canceled`` or ``customer.subscription.updated`` event announces it with
    the provider's cancellation time, so the route adds no second notice. Demo and legacy
    rows without a Stripe id are announced here.
    """
    engine = _get_engine()
    try:
        existing_subscription = await run_in_threadpool(engine.get_subscription, user_id)
        ok = await run_in_threadpool(engine.cancel_subscription, user_id)
    except BillingProviderError as exc:
        raise unavailable(MEMBERSHIP_UNAVAILABLE, exc, surface="membership cancellation") from exc
    if ok and existing_subscription is not None:
        user = get_user_store().get_user(user_id)
        snapshot = _subscription_snapshot(existing_subscription)
        if user is not None and snapshot is not None:
            announced_by_provider = engine.provider == "polar" or (
                engine.provider == "stripe" and bool(snapshot.stripe_subscription_id)
            )
            if not announced_by_provider:
                _billing_notification_flow().queue_subscription_cancelled(
                    user=user,
                    subscription=snapshot,
                )
    return {"ok": ok}


@router.post("/portal", summary="Open the member's page at the payment provider")
async def open_membership_portal(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the address where the caller changes the plan of a paid membership.

    The provider shows the exact amount there before the member confirms the change, and
    it replaces the present plan. The address opens the account of the caller and lives
    briefly, so it is requested on every visit and never stored.
    """
    engine = _get_engine()
    try:
        url = await run_in_threadpool(
            engine.membership_portal, user_id, f"{app_base_url()}/membership"
        )
    except BillingProviderError as exc:
        raise unavailable(MEMBERSHIP_UNAVAILABLE, exc, surface="membership page") from exc
    if url is None:
        raise HTTPException(status_code=404, detail="There is no paid membership to change")
    return JSONResponse({"url": url}, headers={"Cache-Control": "private, no-store"})


@router.get("/tier", summary="Get the caller's tier")
async def get_user_tier(request: Request, user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the same effective tier used for listening admission."""
    if getattr(request.state, "tier", None) == "enterprise":
        return {"tier": "ENTERPRISE"}
    engine = _get_engine()
    try:
        return {"tier": await run_in_threadpool(engine.user_tier, user_id)}
    except BillingProviderError as exc:
        raise unavailable(MEMBERSHIP_UNAVAILABLE, exc, surface="membership tier") from exc


# --- Invoices ---


@router.get("/invoices", summary="List invoices")
async def get_invoices(
    limit: int = Query(20, ge=1, le=500),
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Return the caller's billing invoices."""
    engine = _get_engine()
    return {"invoices": engine.get_invoices(user_id, limit)}


# --- Webhooks ---


@router.post("/webhook", summary="Billing provider webhook")
async def billing_webhook(request: Request) -> Any:
    """Process a billing provider webhook, dispatched by the active provider.

    The endpoint is reachable without a bearer token (providers send none), so
    the signed body is the only proof of authenticity and is verified before any
    event is trusted. Polar events are verified with the standard-webhooks
    signature; Stripe events with the `Stripe-Signature` HMAC. With no signing
    secret configured the request is refused rather than processed.
    """
    engine = _get_engine()
    raw = await request.body()
    # Both handlers wait for the database, and a refund waits for Polar: they run beside the
    # event loop, so every other request and socket goes on meanwhile.
    handler = _handle_polar_webhook if engine.provider == "polar" else _handle_stripe_webhook
    return await run_in_threadpool(handler, engine, raw, request)


def _apply_polar_event(
    engine: SubscriptionBilling, event: Any, webhook_id: str
) -> PolarWebhookOutcome:
    """Carry out one verified event that no other delivery holds, and record it."""
    outcome = PolarWebhookProcessor(_billing_notification_flow(), get_user_store()).process(event)
    # Polar returns the money of a refunded order and leaves the subscription running.
    if outcome.refunded_subscription_id:
        engine.end_refunded_subscription(outcome.refunded_subscription_id)
    # Any verified event about an account may change its membership: drop the cached
    # answer so the next admission asks Polar.
    if outcome.user_id:
        engine.invalidate_subscription(outcome.user_id)
    # Record each provider event under its own audit key: the Standard Webhooks
    # message id identifies one event, so a redelivery keeps one row while repeated
    # updates of the same object each keep theirs. The Polar object id is kept for
    # tracing. No customer PII is persisted here.
    audit_payload = {
        key: value
        for key, value in (
            ("id", webhook_id),
            ("object_id", outcome.entity_id),
        )
        if value
    }
    engine.record_webhook(
        outcome.event_type, audit_payload, {"action": outcome.action, "ok": outcome.ok}
    )
    return outcome


def _handle_polar_webhook(engine: SubscriptionBilling, raw: bytes, request: Request) -> Any:
    secret = engine.polar_webhook_secret
    if not secret:
        raise HTTPException(status_code=503, detail="Polar webhook secret not configured")
    try:
        event = verify_polar_event(raw, request.headers, secret)
    except PolarWebhookError as exc:
        raise HTTPException(status_code=400, detail="Invalid webhook signature") from exc
    webhook_id = request.headers.get("webhook-id", "").strip()
    try:
        int(request.headers.get("webhook-timestamp", "").strip())
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid webhook signature") from None
    if not webhook_id:
        raise HTTPException(status_code=400, detail="Invalid webhook signature")
    # standardwebhooks.Webhook.verify already refused a timestamp outside five minutes.
    observed_at = time.time()
    claim = claim_webhook_replay(
        "polar",
        webhook_id,
        expires_at=observed_at + WEBHOOK_IN_FLIGHT_LEASE_S,
        now=observed_at,
    )
    if claim.state == REPLAY_PROCESSED:
        return {"detail": "already processed", "ok": True, "provider": "polar"}
    if claim.state == REPLAY_IN_FLIGHT:
        raise HTTPException(
            status_code=503,
            detail="webhook is already being processed",
            headers={"Retry-After": "2"},
        )
    if claim.state != REPLAY_ACQUIRED:
        # ReplayClaim.state is a plain string from the store: anything other than the
        # three known states fails closed, so the event is never processed unleased.
        raise HTTPException(status_code=400, detail="Invalid webhook signature")
    try:
        outcome = _apply_polar_event(engine, event, webhook_id)
    except BillingProviderError as exc:
        # The refusal makes Polar send the event again.
        release_webhook_delivery("polar", webhook_id, claim.token)
        raise unavailable(MEMBERSHIP_UNAVAILABLE, exc, surface="membership refund") from exc
    except Exception:
        release_webhook_delivery("polar", webhook_id, claim.token)
        raise
    finished_at = time.time()
    finish_webhook_delivery(
        "polar",
        webhook_id,
        expires_at=finished_at + POLAR_PROCESSED_RETENTION_S,
        now=finished_at,
    )
    return {"action": outcome.action, "ok": outcome.ok, "provider": "polar"}


def _handle_stripe_webhook(engine: SubscriptionBilling, raw: bytes, request: Request) -> Any:
    if engine.webhook_secret is None:
        raise HTTPException(status_code=503, detail="Webhook signing secret not configured")
    signature = request.headers.get("Stripe-Signature")
    if not engine.verify_webhook_signature(raw, signature):
        raise HTTPException(status_code=400, detail="Invalid webhook signature")
    try:
        body = json.loads(raw)
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON body") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Invalid event payload")
    event_type = _string_field(body, "type")
    event_data = _mapping_field(body, "data")
    data = _mapping_field(event_data, "object")
    created = body.get("created")
    result = engine.handle_webhook(
        event_type,
        data,
        event_id=_string_field(body, "id"),
        event_created=created if isinstance(created, int) and not isinstance(created, bool) else 0,
    )
    if event_type == "invoice.payment_failed" and result.get("ok") is True:
        _queue_payment_failed_notice(data)
    if event_type == "invoice.paid" and result.get("ok") is True:
        _queue_invoice_available_notice(data)
    if event_type == "checkout.session.completed" and result.get("status") in {"active", "ended"}:
        # A subscription Stripe ended before its checkout completed is announced as ended.
        subscription_id = stripe_id(data.get("subscription"))
        _queue_stripe_lifecycle_notice(engine, subscription_id, str(result["status"]), result)
    transition = result.get("transition")
    if isinstance(transition, str):
        _queue_stripe_lifecycle_notice(
            engine, str(result["stripe_subscription_id"]), transition, result
        )
    return result


def _queue_stripe_lifecycle_notice(
    engine: SubscriptionBilling,
    stripe_subscription_id: str,
    transition: str,
    result: dict[str, Any],
) -> None:
    """Queue the notice for one Stripe subscription transition once its account is known.

    A state that arrives before its checkout completes has no local subscription or
    account yet and queues nothing; the completion then stores the provider's state and
    announces it.
    """
    subscription = engine.stripe_subscription(stripe_subscription_id)
    user = None if subscription is None else get_user_store().get_user(subscription.user_id)
    if subscription is None or user is None:
        return
    flow = _billing_notification_flow()
    if transition == "active":
        flow.queue_subscription_active(
            user=user, subscription=subscription, session_id=stripe_subscription_id
        )
    elif transition == "ended":
        flow.queue_subscription_ended(
            user=user, subscription=subscription, ended_at=str(result["ended_at"])
        )
    elif transition == "scheduled":
        flow.queue_subscription_cancelled(
            user=user, subscription=subscription, cancellation_id=str(result["canceled_at"])
        )
    else:
        flow.queue_subscription_resumed(
            user=user, subscription=subscription, resumed_at=str(result["observed_at"])
        )


# --- Mode ---


@router.get("/mode", summary="Billing mode")
async def billing_mode() -> Any:
    """Report whether billing runs in live or test/disabled mode."""
    engine = _get_engine()
    return {
        "live": engine.is_live,
        "mode": "live" if engine.is_live else "demo",
        "provider": engine.provider,
        "granted_access_enabled": bool(engine.granted_access_count),
    }
