# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for integration hub (partners, webhooks, templates)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from fluctara.db.deps import Session, get_db
from fluctara.hub.engine import HubEngine
from fluctara.hub.orm_engine import ORMHubEngine

router = APIRouter(prefix="/api/v1/hub", tags=["hub"])


_inmem: HubEngine | None = None


def _get_inmem() -> HubEngine:
    global _inmem
    if _inmem is None:
        _inmem = HubEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMHubEngine:
    return ORMHubEngine(db=db)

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
def register_partner(req: RegisterPartnerRequest) -> Any:
    p = _get_inmem().register_partner(req.name, req.tier, req.contact_email)
    return asdict(p)


@router.get("/partners")
def list_partners() -> Any:
    return {"partners": _get_inmem().list_partners()}


@router.get("/partners/{partner_id}")
def get_partner(partner_id: str) -> Any:
    p = _get_inmem().get_partner(partner_id)
    if not p:
        raise HTTPException(404, "Partner not found")
    return p


@router.patch("/partners/{partner_id}/tier")
def update_tier(partner_id: str, tier: str) -> Any:
    p = _get_inmem().update_partner_tier(partner_id, tier)
    if not p:
        raise HTTPException(404, "Partner not found")
    return asdict(p)


@router.post("/webhooks")
def create_webhook(req: WebhookRequest) -> Any:
    wh = _get_inmem().create_webhook(req.partner_id, req.url, req.events)
    if not wh:
        raise HTTPException(404, "Partner not found")
    return asdict(wh)


@router.get("/webhooks/{partner_id}")
def list_webhooks(partner_id: str) -> Any:
    return {"webhooks": _get_inmem().list_webhooks(partner_id)}


@router.delete("/webhooks/{webhook_id}")
def delete_webhook(webhook_id: str) -> Any:
    ok = _get_inmem().delete_webhook(webhook_id)
    if not ok:
        raise HTTPException(404, "Webhook not found")
    return {"deleted": True}


@router.get("/templates")
def list_templates(category: str | None = None) -> Any:
    return {"templates": _get_inmem().list_templates(category)}


@router.get("/templates/{template_id}")
def get_template(template_id: str) -> Any:
    t = _get_inmem().get_template(template_id)
    if not t:
        raise HTTPException(404, "Template not found")
    return t
