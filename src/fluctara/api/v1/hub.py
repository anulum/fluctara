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


Validation
----------
Request payloads enforce strict JSON types and forbid unknown fields. Partner
names require non-blank, control-character-free text; path identifiers, tiers,
webhook event names, and explicit template category filters require non-blank
tokens without spaces or control characters. Optional contact addresses must be
empty or ``local@domain`` without spaces, and webhook URLs must use ``http`` or
``https`` with an explicit hostname.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import require_operator
from fluctara.db.deps import get_db
from fluctara.hub.integrations import IntegrationHub

router = APIRouter(prefix="/api/v1/hub", tags=["hub"])

_NonBlankStr = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[^\x00-\x1f\x7f]+$"),
]
_TokenStr = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[^\s\x00-\x1f\x7f]+$"),
]
_OptionalContactEmail = Annotated[
    str,
    StringConstraints(pattern=r"^(?:|[^@\s\x00-\x1f\x7f]+@[^@\s\x00-\x1f\x7f]+)$"),
]


def _validate_webhook_url(value: str) -> str:
    """Require an HTTP or HTTPS callback URL with an explicit hostname."""
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Webhook URL must use http or https and include a hostname")
    return value


_WebhookUrl = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[^\s\x00-\x1f\x7f]+$"),
    AfterValidator(_validate_webhook_url),
]


def _hub(db: Session = Depends(get_db)) -> IntegrationHub:
    """Build a request-scoped persistent integration hub bound to ``db``."""
    return IntegrationHub(db=db)


class RegisterPartnerRequest(BaseModel):
    """Operator payload for registering an integration partner and issuing its API key."""

    model_config = ConfigDict(extra="forbid", strict=True)

    name: _NonBlankStr
    tier: _TokenStr = "sandbox"
    contact_email: _OptionalContactEmail = ""


class WebhookRequest(BaseModel):
    """Operator payload for registering a partner webhook subscription."""

    model_config = ConfigDict(extra="forbid", strict=True)

    partner_id: _TokenStr
    url: _WebhookUrl
    events: list[_TokenStr]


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
def rotate_partner_key(partner_id: _TokenStr, hub: IntegrationHub = Depends(_hub)) -> Any:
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
def revoke_partner_key(partner_id: _TokenStr, hub: IntegrationHub = Depends(_hub)) -> Any:
    """Revoke the partner's API key without issuing a new one."""
    if not hub.revoke_api_key(partner_id):
        raise HTTPException(404, "Partner not found")
    return {"partner_id": partner_id, "revoked": True}


@router.get("/partners/{partner_id}", dependencies=[Depends(require_operator)])
def get_partner(partner_id: _TokenStr, hub: IntegrationHub = Depends(_hub)) -> Any:
    """Read a partner record after deployment operator authorisation."""
    p = hub.get_partner(partner_id)
    if not p:
        raise HTTPException(404, "Partner not found")
    return p


@router.patch("/partners/{partner_id}/tier", dependencies=[Depends(require_operator)])
def update_tier(partner_id: _TokenStr, tier: _TokenStr, hub: IntegrationHub = Depends(_hub)) -> Any:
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
def list_webhooks(partner_id: _TokenStr, hub: IntegrationHub = Depends(_hub)) -> Any:
    """List operator-managed webhooks for the requested partner."""
    return {"webhooks": hub.list_webhooks(partner_id)}


@router.delete("/webhooks/{webhook_id}", dependencies=[Depends(require_operator)])
def delete_webhook(webhook_id: _TokenStr, hub: IntegrationHub = Depends(_hub)) -> Any:
    """Delete an operator-managed webhook and update its partner roster."""
    ok = hub.delete_webhook(webhook_id)
    if not ok:
        raise HTTPException(404, "Webhook not found")
    return {"deleted": True}


@router.get("/templates")
def list_templates(category: _TokenStr | None = None, hub: IntegrationHub = Depends(_hub)) -> Any:
    """List built-in integration templates, optionally filtered by category."""
    return {"templates": hub.list_templates(category)}


@router.get("/templates/{template_id}")
def get_template(template_id: _TokenStr, hub: IntegrationHub = Depends(_hub)) -> Any:
    """Return a single integration template snapshot by identifier, or raise 404."""
    t = hub.get_template(template_id)
    if not t:
        raise HTTPException(404, "Template not found")
    return t
