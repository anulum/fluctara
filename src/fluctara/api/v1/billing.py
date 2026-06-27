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
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.billing.engine import BillingEngine, BillingProviderError
from fluctara.billing.notification_service import BillingNotificationFlow
from fluctara.mail.provider import get_mail_service, get_mail_store
from fluctara.platform.user_store_provider import get_user_store

router = APIRouter(prefix="/api/v1/billing", tags=["billing"])

_engine: BillingEngine | None = None


def _get_engine() -> BillingEngine:
    global _engine
    if _engine is None:
        _engine = BillingEngine()
    return _engine


def _billing_notification_flow() -> BillingNotificationFlow:
    """Build the process-wide billing notification flow from provider stores."""
    return BillingNotificationFlow(
        mail_store=get_mail_store(),
        mail_service=get_mail_service(),
    )


class CheckoutRequest(BaseModel):
    tier: str = Field(..., pattern="^(PREMIUM|PRO|ENTERPRISE)$")
    interval: str = Field("monthly", pattern="^(monthly|yearly)$")
    success_url: str = ""
    cancel_url: str = ""


# --- Checkout ---


@router.post("/checkout/session", summary="Start a checkout session")
async def create_checkout(
    req: CheckoutRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Create a payment checkout session for a subscription tier."""
    engine = _get_engine()
    try:
        session = engine.create_checkout_session(
            user_id=user_id,
            tier=req.tier,
            interval=req.interval,
            success_url=req.success_url,
            cancel_url=req.cancel_url,
        )
    except BillingProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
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
async def complete_checkout(session_id: str) -> Any:
    """Finalise a checkout session and activate the subscription."""
    engine = _get_engine()
    sub = engine.complete_checkout(session_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Invalid or already-completed checkout session")
    user = get_user_store().get_user(sub.user_id)
    if user is not None:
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
        sub = engine.get_subscription(user_id)
    except BillingProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not sub:
        return {"tier": "FREE", "status": "none"}
    return sub


@router.post("/subscription/cancel", summary="Cancel the subscription")
async def cancel_subscription(user_id: str = Depends(get_current_user_id)) -> Any:
    """Cancel the caller's active subscription."""
    engine = _get_engine()
    try:
        ok = engine.cancel_subscription(user_id)
    except BillingProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"ok": ok}


@router.get("/tier", summary="Get the caller's tier")
async def get_user_tier(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the caller's current entitlement tier."""
    engine = _get_engine()
    try:
        return {"tier": engine.user_tier(user_id)}
    except BillingProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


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


@router.post("/webhook", summary="Stripe webhook")
async def stripe_webhook(request: Request) -> Any:
    """Process a Stripe webhook event.

    The endpoint is reachable without a bearer token (Stripe sends none), so the
    `Stripe-Signature` header is the only proof the event came from Stripe. The
    signed body is verified before the event is trusted, so forged
    `customer.subscription.*` events cannot grant or cancel tiers. With no
    signing secret configured the request cannot be authenticated at all, so it
    is refused rather than processed (a demo deployment activates plans through
    the checkout-complete route, not webhooks).
    """
    engine = _get_engine()
    raw = await request.body()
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
    event_type = body.get("type", "")
    data = body.get("data", {}).get("object", {})
    return engine.handle_webhook(event_type, data)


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
