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


Authorisation
-------------
Shared registry reads and writes require the existing deployment operator role,
resolved from verified JWT identity and ``FLUCTARA_OPERATOR_USERS``. The default
is fail-closed; ordinary authenticated callers receive 403. Template catalogue
reads remain available to authenticated callers.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import require_operator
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


@router.post("/partners", dependencies=[Depends(require_operator)])
def register_partner(req: RegisterPartnerRequest, hub: IntegrationHub = Depends(_hub)) -> Any:
    """Register an integration partner and return its API key.

    This response is the only place the key appears: the store keeps its id and a
    keyed digest, and no later read returns it.
    """
    issued = hub.register_partner(req.name, req.tier, req.contact_email)
    return {**asdict(issued.partner), "api_key": issued.api_key}


@router.get("/partners", dependencies=[Depends(require_operator)])
def list_partners(hub: IntegrationHub = Depends(_hub)) -> Any:
    """Return operator-managed partner records; no record carries an API key."""
    return {"partners": hub.list_partners()}


@router.post("/partners/{partner_id}/api-key/rotate", dependencies=[Depends(require_operator)])
def rotate_partner_key(partner_id: str, hub: IntegrationHub = Depends(_hub)) -> Any:
    """Issue a new API key for the partner, invalidate the old one, and return the new key once."""
    issued = hub.rotate_api_key(partner_id)
    if issued is None:
        raise HTTPException(404, "Partner not found")
    return {
        "partner_id": partner_id,
        "api_key_id": issued.partner.api_key_id,
        "api_key": issued.api_key,
    }


@router.delete("/partners/{partner_id}/api-key", dependencies=[Depends(require_operator)])
def revoke_partner_key(partner_id: str, hub: IntegrationHub = Depends(_hub)) -> Any:
    """Revoke the partner's API key without issuing a new one."""
    if not hub.revoke_api_key(partner_id):
        raise HTTPException(404, "Partner not found")
    return {"partner_id": partner_id, "revoked": True}


@router.get("/partners/{partner_id}", dependencies=[Depends(require_operator)])
def get_partner(partner_id: str, hub: IntegrationHub = Depends(_hub)) -> Any:
    """Read a partner record after deployment operator authorisation."""
    p = hub.get_partner(partner_id)
    if not p:
        raise HTTPException(404, "Partner not found")
    return p


@router.patch("/partners/{partner_id}/tier", dependencies=[Depends(require_operator)])
def update_tier(partner_id: str, tier: str, hub: IntegrationHub = Depends(_hub)) -> Any:
    """Change the partner tier after deployment operator authorisation."""
    p = hub.update_partner_tier(partner_id, tier)
    if not p:
        raise HTTPException(404, "Partner not found")
    return asdict(p)


@router.post("/webhooks", dependencies=[Depends(require_operator)])
def create_webhook(req: WebhookRequest, hub: IntegrationHub = Depends(_hub)) -> Any:
    """Create an operator-managed webhook and return its generated secret."""
    wh = hub.create_webhook(req.partner_id, req.url, req.events)
    if not wh:
        raise HTTPException(404, "Partner not found")
    return asdict(wh)


@router.get("/webhooks/{partner_id}", dependencies=[Depends(require_operator)])
def list_webhooks(partner_id: str, hub: IntegrationHub = Depends(_hub)) -> Any:
    """List operator-managed webhooks for the requested partner."""
    return {"webhooks": hub.list_webhooks(partner_id)}


@router.delete("/webhooks/{webhook_id}", dependencies=[Depends(require_operator)])
def delete_webhook(webhook_id: str, hub: IntegrationHub = Depends(_hub)) -> Any:
    """Delete an operator-managed webhook and update its partner roster."""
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
