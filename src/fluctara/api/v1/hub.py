# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for integration hub (partners, webhooks, templates)."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.hub.engine import HubEngine

router = APIRouter(prefix="/api/v1/hub", tags=["hub"])

_engine: HubEngine | None = None


def _lazy() -> HubEngine:
    global _engine
    if _engine is None:
        _engine = HubEngine()
    return _engine


class RegisterPartnerRequest(BaseModel):
    name: str
    tier: str = "sandbox"
    contact_email: str = ""


class WebhookRequest(BaseModel):
    partner_id: str
    url: str
    events: list[str]


@router.post("/partners")
def register_partner(req: RegisterPartnerRequest):
    p = _lazy().register_partner(req.name, req.tier, req.contact_email)
    return asdict(p)


@router.get("/partners")
def list_partners():
    return {"partners": _lazy().list_partners()}


@router.get("/partners/{partner_id}")
def get_partner(partner_id: str):
    p = _lazy().get_partner(partner_id)
    if not p:
        raise HTTPException(404, "Partner not found")
    return p


@router.patch("/partners/{partner_id}/tier")
def update_tier(partner_id: str, tier: str):
    p = _lazy().update_partner_tier(partner_id, tier)
    if not p:
        raise HTTPException(404, "Partner not found")
    return asdict(p)


@router.post("/webhooks")
def create_webhook(req: WebhookRequest):
    wh = _lazy().create_webhook(req.partner_id, req.url, req.events)
    if not wh:
        raise HTTPException(404, "Partner not found")
    return asdict(wh)


@router.get("/webhooks/{partner_id}")
def list_webhooks(partner_id: str):
    return {"webhooks": _lazy().list_webhooks(partner_id)}


@router.delete("/webhooks/{webhook_id}")
def delete_webhook(webhook_id: str):
    ok = _lazy().delete_webhook(webhook_id)
    if not ok:
        raise HTTPException(404, "Webhook not found")
    return {"deleted": True}


@router.get("/templates")
def list_templates(category: str | None = None):
    return {"templates": _lazy().list_templates(category)}


@router.get("/templates/{template_id}")
def get_template(template_id: str):
    t = _lazy().get_template(template_id)
    if not t:
        raise HTTPException(404, "Template not found")
    return t
