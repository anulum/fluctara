# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integration Hub
"""Integration hub: partner registry, webhooks, sandbox tiers, integration templates."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class PartnerTier(StrEnum):
    SANDBOX = "sandbox"
    BASIC = "basic"
    PROFESSIONAL = "professional"
    ENTERPRISE = "enterprise"
    STRATEGIC = "strategic"


class WebhookEvent(StrEnum):
    SESSION_START = "session.start"
    SESSION_END = "session.end"
    EVS_THRESHOLD = "evs.threshold"
    BIOMETRIC_ALERT = "biometric.alert"
    USER_MILESTONE = "user.milestone"


@dataclass
class Partner:
    partner_id: str
    name: str
    tier: str
    api_key: str
    contact_email: str
    rate_limit: int = 1000  # req/hour
    active: bool = True
    created_at: str = ""
    webhooks: list[str] = field(default_factory=list)


@dataclass
class Webhook:
    webhook_id: str
    partner_id: str
    url: str
    events: list[str]
    secret: str
    active: bool = True
    created_at: str = ""
    last_triggered: str | None = None
    failure_count: int = 0


@dataclass
class IntegrationTemplate:
    template_id: str
    name: str
    description: str
    category: str
    config_schema: dict[str, Any] = field(default_factory=dict)
    example_code: str = ""


TIER_LIMITS = {
    "sandbox": 100,
    "basic": 1000,
    "professional": 10000,
    "enterprise": 100000,
    "strategic": 1000000,
}

_DEFAULT_TEMPLATES = [
    IntegrationTemplate(
        template_id="tpl-sleep-tracker",
        name="Sleep Tracker Integration",
        description="Connect sleep data from wearables to Fluctara sessions",
        category="health",
        example_code="POST /api/v1/hub/sync {sleep_data: {...}}",
    ),
    IntegrationTemplate(
        template_id="tpl-ehr-bridge",
        name="EHR/FHIR Bridge",
        description="Export session outcomes as FHIR Observations",
        category="clinical",
        example_code="GET /api/v1/clinical/fhir/{session_id}",
    ),
    IntegrationTemplate(
        template_id="tpl-research-export",
        name="Research Data Export",
        description="Batch export anonymized session data for research",
        category="research",
        example_code="POST /api/v1/hub/export/research",
    ),
    IntegrationTemplate(
        template_id="tpl-webhook-alerts",
        name="Webhook Alert System",
        description="Real-time notifications for EVS thresholds and milestones",
        category="integration",
        example_code="POST /api/v1/hub/webhooks",
    ),
]


class IntegrationHub:
    """In-memory integration hub: partners, API keys, webhooks, integration templates."""

    def __init__(self) -> None:
        self._partners: dict[str, Partner] = {}
        self._webhooks: dict[str, Webhook] = {}
        self._templates: dict[str, IntegrationTemplate] = {
            t.template_id: t for t in _DEFAULT_TEMPLATES
        }

    def register_partner(
        self, name: str, tier: str = "sandbox", contact_email: str = ""
    ) -> Partner:
        pid = uuid.uuid4().hex[:12]
        api_key = f"fluc_{uuid.uuid4().hex}"
        partner = Partner(
            partner_id=pid,
            name=name,
            tier=tier,
            api_key=api_key,
            contact_email=contact_email,
            rate_limit=TIER_LIMITS.get(tier, 100),
            created_at=datetime.now(UTC).isoformat(),
        )
        self._partners[pid] = partner
        return partner

    def get_partner(self, partner_id: str) -> dict[str, Any] | None:
        p = self._partners.get(partner_id)
        return asdict(p) if p else None

    def list_partners(self) -> list[dict[str, Any]]:
        return [asdict(p) for p in self._partners.values()]

    def update_partner_tier(self, partner_id: str, tier: str) -> Partner | None:
        p = self._partners.get(partner_id)
        if not p:
            return None
        p.tier = tier
        p.rate_limit = TIER_LIMITS.get(tier, 100)
        return p

    def validate_api_key(self, api_key: str) -> Partner | None:
        for p in self._partners.values():
            if p.api_key == api_key and p.active:
                return p
        return None

    # --- Webhooks ---

    def create_webhook(self, partner_id: str, url: str, events: list[str]) -> Webhook | None:
        if partner_id not in self._partners:
            return None
        wid = uuid.uuid4().hex[:12]
        secret = hashlib.sha256(uuid.uuid4().bytes).hexdigest()[:32]
        wh = Webhook(
            webhook_id=wid,
            partner_id=partner_id,
            url=url,
            events=events,
            secret=secret,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._webhooks[wid] = wh
        self._partners[partner_id].webhooks.append(wid)
        return wh

    def list_webhooks(self, partner_id: str) -> list[dict[str, Any]]:
        return [asdict(w) for w in self._webhooks.values() if w.partner_id == partner_id]

    def delete_webhook(self, webhook_id: str) -> bool:
        wh = self._webhooks.pop(webhook_id, None)
        if wh:
            p = self._partners.get(wh.partner_id)
            if p and webhook_id in p.webhooks:
                p.webhooks.remove(webhook_id)
            return True
        return False

    # --- Templates ---

    def list_templates(self, category: str | None = None) -> list[dict[str, Any]]:
        tpls = list(self._templates.values())
        if category:
            tpls = [t for t in tpls if t.category == category]
        return [asdict(t) for t in tpls]

    def get_template(self, template_id: str) -> dict[str, Any] | None:
        t = self._templates.get(template_id)
        return asdict(t) if t else None
