# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integration Hub
"""Integration hub: partner registry, webhooks, sandbox tiers, integration templates.

Partner and webhook state is persistent: the suite composes
:class:`~fluctara.db.persistent.PersistentEngineMixin`, so records live in the
``GenericStore`` table (engine ``"hub"``) and survive a process restart. With
``db=None`` the mixin's in-memory fallback applies (tests/CLI). API keys get an
O(1) lookup through an index entity keyed by the SHA-256 digest of the key, so
the indexed column never carries the secret itself. The integration-template
catalogue is code-defined and immutable, so it stays in memory.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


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


def _api_key_ref(api_key: str) -> str:
    """Return the index entity id for an API key — its SHA-256 hex digest."""
    return hashlib.sha256(api_key.encode()).hexdigest()


class IntegrationHub(PersistentEngineMixin):
    """Persistent integration hub: partners, API keys, webhooks, templates.

    Partners and webhooks are stored as ``GenericStore`` entities
    (``partner``/``webhook``), plus an ``api_key`` index entity mapping the
    key's SHA-256 digest to its partner for O(1) validation. Shared-record
    mutations (tier changes, webhook-roster updates) run through the mixin's
    atomic ``_mutate``, so concurrent requests cannot lose one another's
    writes. Templates are code constants and never touch the store.
    """

    _engine_name = "hub"

    def __init__(self, db: Session | None = None) -> None:
        self._init_persistent(db)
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
        self._store("partner", pid, asdict(partner))
        self._store("api_key", _api_key_ref(api_key), {"partner_id": pid})
        return partner

    def get_partner(self, partner_id: str) -> dict[str, Any] | None:
        return self._load("partner", partner_id)

    def list_partners(self, limit: int = 100) -> list[dict[str, Any]]:
        """List registered partners (most recent first on the DB backend)."""
        return self._list_entities("partner", limit=limit)

    def update_partner_tier(self, partner_id: str, tier: str) -> Partner | None:
        def _apply(record: dict[str, Any]) -> dict[str, Any]:
            record["tier"] = tier
            record["rate_limit"] = TIER_LIMITS.get(tier, 100)
            return record

        updated = self._mutate("partner", partner_id, _apply)
        return Partner(**updated) if updated is not None else None

    def validate_api_key(self, api_key: str) -> Partner | None:
        """Resolve an API key to its active partner, or ``None``.

        Looks up the key's digest in the ``api_key`` index (no partner scan,
        and an unknown key is indistinguishable from a revoked one). An
        inactive partner or a dangling index both fold to ``None``.
        """
        ref = self._load("api_key", _api_key_ref(api_key))
        if ref is None:
            return None
        record = self._load("partner", ref["partner_id"])
        if record is None or not record["active"]:
            return None
        return Partner(**record)

    # --- Webhooks ---

    def create_webhook(self, partner_id: str, url: str, events: list[str]) -> Webhook | None:
        wid = uuid.uuid4().hex[:12]

        def _append(record: dict[str, Any]) -> dict[str, Any]:
            record["webhooks"].append(wid)
            return record

        # The atomic roster append doubles as the existence check: a missing
        # partner returns None without writing anything.
        if self._mutate("partner", partner_id, _append) is None:
            return None
        webhook = Webhook(
            webhook_id=wid,
            partner_id=partner_id,
            url=url,
            events=events,
            secret=hashlib.sha256(uuid.uuid4().bytes).hexdigest()[:32],
            created_at=datetime.now(UTC).isoformat(),
        )
        self._store("webhook", wid, asdict(webhook))
        return webhook

    def list_webhooks(self, partner_id: str) -> list[dict[str, Any]]:
        """List a partner's webhooks in creation (roster) order.

        A missing partner folds to an empty list — the route contract. A
        roster id whose webhook entity is absent (the crash window between
        the roster append and the webhook write) is skipped.
        """
        partner = self._load("partner", partner_id)
        if partner is None:
            return []
        hooks = (self._load("webhook", wid) for wid in partner["webhooks"])
        return [h for h in hooks if h is not None]

    def delete_webhook(self, webhook_id: str) -> bool:
        webhook = self._load("webhook", webhook_id)
        if webhook is None or not self._delete("webhook", webhook_id):
            return False

        def _remove(record: dict[str, Any]) -> dict[str, Any]:
            if webhook_id in record["webhooks"]:
                record["webhooks"].remove(webhook_id)
            return record

        self._mutate("partner", webhook["partner_id"], _remove)
        return True

    # --- Templates ---

    def list_templates(self, category: str | None = None) -> list[dict[str, Any]]:
        tpls = list(self._templates.values())
        if category:
            tpls = [t for t in tpls if t.category == category]
        return [asdict(t) for t in tpls]

    def get_template(self, template_id: str) -> dict[str, Any] | None:
        t = self._templates.get(template_id)
        return asdict(t) if t else None
