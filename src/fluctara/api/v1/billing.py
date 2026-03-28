# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Billing API: checkout sessions, subscriptions, invoices, webhooks."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from fluctara.billing.engine import BillingEngine

router = APIRouter(prefix="/api/v1/billing", tags=["billing"])

_engine: BillingEngine | None = None


def _get_engine() -> BillingEngine:
    global _engine
    if _engine is None:
        _engine = BillingEngine()
    return _engine


class CheckoutRequest(BaseModel):
    user_id: str
    tier: str = Field(..., pattern="^(PREMIUM|PRO|ENTERPRISE)$")
    interval: str = Field("monthly", pattern="^(monthly|yearly)$")
    success_url: str = ""
    cancel_url: str = ""


class CancelRequest(BaseModel):
    user_id: str


# --- Checkout ---


@router.post("/checkout/session")
async def create_checkout(req: CheckoutRequest) -> Any:
    engine = _get_engine()
    session = engine.create_checkout_session(
        user_id=req.user_id,
        tier=req.tier,
        interval=req.interval,
        success_url=req.success_url,
        cancel_url=req.cancel_url,
    )
    return {
        "session_id": session.session_id,
        "url": session.url,
        "amount_cents": session.amount_cents,
        "tier": session.tier,
        "interval": session.interval,
    }


@router.post("/checkout/complete/{session_id}")
async def complete_checkout(session_id: str) -> Any:
    engine = _get_engine()
    sub = engine.complete_checkout(session_id)
    if not sub:
        return {"error": "Invalid or already completed session"}
    return {
        "subscription_id": sub.subscription_id,
        "tier": sub.tier,
        "status": sub.status,
        "current_period_end": sub.current_period_end,
    }


# --- Subscriptions ---


@router.get("/subscription/{user_id}")
async def get_subscription(user_id: str) -> Any:
    engine = _get_engine()
    sub = engine.get_subscription(user_id)
    if not sub:
        return {"tier": "FREE", "status": "none"}
    return sub


@router.post("/subscription/cancel")
async def cancel_subscription(req: CancelRequest) -> Any:
    engine = _get_engine()
    ok = engine.cancel_subscription(req.user_id)
    return {"ok": ok}


@router.get("/tier/{user_id}")
async def get_user_tier(user_id: str) -> Any:
    engine = _get_engine()
    return {"tier": engine.user_tier(user_id)}


# --- Invoices ---


@router.get("/invoices/{user_id}")
async def get_invoices(user_id: str, limit: int = 20) -> Any:
    engine = _get_engine()
    return {"invoices": engine.get_invoices(user_id, limit)}


# --- Webhooks ---


@router.post("/webhook")
async def stripe_webhook(request: Request) -> Any:
    engine = _get_engine()
    body = await request.json()
    event_type = body.get("type", "")
    data = body.get("data", {}).get("object", {})
    result = engine.handle_webhook(event_type, data)
    return result


# --- Mode ---


@router.get("/mode")
async def billing_mode() -> Any:
    engine = _get_engine()
    return {"live": engine.is_live, "mode": "live" if engine.is_live else "demo"}
