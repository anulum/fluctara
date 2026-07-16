# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hub
"""REST endpoints for integration hub (partners, webhooks, templates).

The hub suite is ORM-backed (``GenericStore``, engine ``"hub"``): every
stateful route resolves a request-scoped :class:`IntegrationHub` behind
``Depends(get_db)``, so partners and webhooks survive restarts. The former
module-global in-memory instance is gone.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.hub.integrations import IntegrationHub

router = APIRouter(prefix="/api/v1/hub", tags=["hub"])


def _hub(db: Session = Depends(get_db)) -> IntegrationHub:
    return IntegrationHub(db=db)


class RegisterPartnerRequest(BaseModel):
    name: str
    tier: str = "sandbox"
    contact_email: str = ""


class WebhookRequest(BaseModel):
    partner_id: str
    url: str
    events: list[str]


@router.post("/partners")
def register_partner(req: RegisterPartnerRequest, hub: IntegrationHub = Depends(_hub)) -> Any:
    p = hub.register_partner(req.name, req.tier, req.contact_email)
    return asdict(p)


@router.get("/partners")
def list_partners(hub: IntegrationHub = Depends(_hub)) -> Any:
    return {"partners": hub.list_partners()}


@router.get("/partners/{partner_id}")
def get_partner(partner_id: str, hub: IntegrationHub = Depends(_hub)) -> Any:
    p = hub.get_partner(partner_id)
    if not p:
        raise HTTPException(404, "Partner not found")
    return p


@router.patch("/partners/{partner_id}/tier")
def update_tier(partner_id: str, tier: str, hub: IntegrationHub = Depends(_hub)) -> Any:
    p = hub.update_partner_tier(partner_id, tier)
    if not p:
        raise HTTPException(404, "Partner not found")
    return asdict(p)


@router.post("/webhooks")
def create_webhook(req: WebhookRequest, hub: IntegrationHub = Depends(_hub)) -> Any:
    wh = hub.create_webhook(req.partner_id, req.url, req.events)
    if not wh:
        raise HTTPException(404, "Partner not found")
    return asdict(wh)


@router.get("/webhooks/{partner_id}")
def list_webhooks(partner_id: str, hub: IntegrationHub = Depends(_hub)) -> Any:
    return {"webhooks": hub.list_webhooks(partner_id)}


@router.delete("/webhooks/{webhook_id}")
def delete_webhook(webhook_id: str, hub: IntegrationHub = Depends(_hub)) -> Any:
    ok = hub.delete_webhook(webhook_id)
    if not ok:
        raise HTTPException(404, "Webhook not found")
    return {"deleted": True}


@router.get("/templates")
def list_templates(category: str | None = None, hub: IntegrationHub = Depends(_hub)) -> Any:
    return {"templates": hub.list_templates(category)}


@router.get("/templates/{template_id}")
def get_template(template_id: str, hub: IntegrationHub = Depends(_hub)) -> Any:
    t = hub.get_template(template_id)
    if not t:
        raise HTTPException(404, "Template not found")
    return t
