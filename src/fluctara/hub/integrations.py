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
``db=None`` the mixin's in-memory fallback applies (tests/CLI). The
integration-template catalogue is code-defined and immutable, so it stays in memory.

Partner API keys are never stored. A key ``fluc_<key id>_<secret>`` is drawn from
:mod:`secrets` and returned once, when it is issued or rotated. The store keeps only
the public key id and an HMAC-SHA256 digest of the secret, keyed with a key derived
from ``FLUCTARA_AUTH_SECRET`` (domain-separated, so it cannot stand in for any other
use of that secret). During an auth-secret rotation, digests made under a secret
listed in ``FLUCTARA_AUTH_SECRET_PREVIOUS`` still validate and are re-keyed under the
current secret on first use. Keys issued before this scheme (``fluc_`` + 32 hex) keep
working: :meth:`IntegrationHub.migrate_plaintext_api_keys` (``fluctara ops
partner-keys-migrate``) replaces each stored plaintext key with a keyed digest, and
until a row is migrated its key is checked against the row in constant time.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import uuid
from copy import deepcopy
from dataclasses import asdict, dataclass, field, fields
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from fluctara.config import previous_auth_secrets
from fluctara.db.models import GenericStore
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.platform.auth import get_auth_secret


class PartnerTier(StrEnum):
    """Service levels used to assign hourly request limits."""

    SANDBOX = "sandbox"
    BASIC = "basic"
    PROFESSIONAL = "professional"
    ENTERPRISE = "enterprise"
    STRATEGIC = "strategic"


class WebhookEvent(StrEnum):
    """Event names understood by integration subscribers."""

    SESSION_START = "session.start"
    SESSION_END = "session.end"
    EVS_THRESHOLD = "evs.threshold"
    BIOMETRIC_ALERT = "biometric.alert"
    USER_MILESTONE = "user.milestone"


@dataclass
class Partner:
    """A registered integration partner. It never carries the API key itself."""

    partner_id: str
    name: str
    tier: str
    contact_email: str
    rate_limit: int = 1000  # req/hour
    active: bool = True
    created_at: str = ""
    webhooks: list[str] = field(default_factory=list)
    api_key_id: str | None = None
    api_key_issued_at: str | None = None


@dataclass(frozen=True)
class IssuedPartnerKey:
    """A partner together with the API key issued to it, shown exactly once."""

    partner: Partner
    api_key: str


@dataclass(frozen=True)
class PartnerKeyMigrationReport:
    """Counts from one pass of :meth:`IntegrationHub.migrate_plaintext_api_keys`.

    Attributes
    ----------
    applied : bool
        Whether rows were rewritten (``False`` for a dry run).
    partners_scanned : int
        Partner rows read.
    plaintext_rows : int
        Rows that still held a plaintext key when the pass started.
    converted : int
        Rows rewritten in this pass (always ``0`` for a dry run).
    remaining : int
        Rows still holding a plaintext key after the pass.
    """

    applied: bool
    partners_scanned: int
    plaintext_rows: int
    converted: int
    remaining: int

    def to_json(self) -> dict[str, Any]:
        """Return the report as a JSON-ready mapping (counts only, never a key)."""
        return asdict(self)


@dataclass
class Webhook:
    """A partner subscription with its signing secret and delivery status."""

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
    """A catalogue entry describing a supported integration."""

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


API_KEY_PREFIX = "fluc"
"""Prefix of every partner API key."""

_NEW_KEY = re.compile(r"fluc_([0-9a-f]{12})_([A-Za-z0-9_-]{43})")
_LEGACY_KEY = re.compile(r"fluc_[0-9a-f]{32}")
_DIGEST_DOMAIN = b"fluctara-partner-api-key-digest-v1"
_KEY_ENTITY = "partner_key"
_LEGACY_INDEX_ENTITY = "api_key"
_LEGACY_SECRET_FIELD = "api_key"


def _digest_keys() -> tuple[bytes, ...]:
    """Return the HMAC keys for API-key digests: current auth secret first, then previous ones."""
    return tuple(
        hmac.new(secret.encode("utf-8"), _DIGEST_DOMAIN, hashlib.sha256).digest()
        for secret in (get_auth_secret(), *previous_auth_secrets())
    )


def _keyed_digest(key: bytes, material: str) -> str:
    """Return the hex HMAC-SHA256 of ``material`` under ``key``."""
    return hmac.new(key, material.encode("utf-8"), hashlib.sha256).hexdigest()


def _legacy_entity_id(digest: str) -> str:
    """Return the key-entity id of a migrated pre-scheme key (from its keyed digest)."""
    return f"legacy-{digest[:32]}"


def _legacy_index_id(api_key: str) -> str:
    """Return the id of the pre-migration index entity: the unkeyed SHA-256 of the key."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def _new_api_key() -> tuple[str, str, str]:
    """Draw a new key from :mod:`secrets`; return ``(api_key, key_id, secret)``."""
    key_id = secrets.token_hex(6)
    secret = secrets.token_urlsafe(32)
    return f"{API_KEY_PREFIX}_{key_id}_{secret}", key_id, secret


_PARTNER_FIELDS = frozenset(f.name for f in fields(Partner))


def _partner_from_record(record: dict[str, Any]) -> Partner:
    """Build a :class:`Partner` from a stored row, dropping any legacy plaintext key."""
    return Partner(**_public_record(record))


def _public_record(record: dict[str, Any]) -> dict[str, Any]:
    """Return a stored partner row without a legacy plaintext key."""
    return deepcopy({k: v for k, v in record.items() if k in _PARTNER_FIELDS})


class IntegrationHub(PersistentEngineMixin):
    """Persistent integration hub: partners, API keys, webhooks, templates.

    Partners and webhooks are stored as ``GenericStore`` entities
    (``partner``/``webhook``). A partner's API key is stored only as a
    domain-separated HMAC-SHA256 digest in a ``partner_key`` entity keyed by the
    key id, for O(1) validation; the ``api_key`` entity is the index of keys
    issued before keys were hashed, until they are migrated. Shared-record
    mutations (tier changes, webhook-roster updates) run through the mixin's
    atomic ``_mutate``, so concurrent requests cannot lose one another's
    writes. Templates are code constants and never touch the store.
    """

    _engine_name = "hub"

    def __init__(self, db: Session | None = None) -> None:
        """Bind a partner store and index the built-in templates."""
        self._init_persistent(db)
        self._templates: dict[str, IntegrationTemplate] = {
            t.template_id: t for t in _DEFAULT_TEMPLATES
        }

    def register_partner(
        self, name: str, tier: str = "sandbox", contact_email: str = ""
    ) -> IssuedPartnerKey:
        """Register a partner and issue its API key.

        Parameters
        ----------
        name : str
            Name used to identify the requested resource.
        tier : str
            Access level requested or granted.
        contact_email : str
            Address for correspondence with the partner.

        Returns
        -------
        IssuedPartnerKey
            The stored partner and the plaintext key. The key is not stored and
            cannot be read back; only its id and keyed digest are kept.
        """
        pid = uuid.uuid4().hex[:12]
        api_key, key_id, issued_at = self._issue_key(pid)
        partner = Partner(
            partner_id=pid,
            name=name,
            tier=tier,
            contact_email=contact_email,
            rate_limit=TIER_LIMITS.get(tier, 100),
            created_at=issued_at,
            api_key_id=key_id,
            api_key_issued_at=issued_at,
        )
        self._store("partner", pid, asdict(partner))
        return IssuedPartnerKey(partner=partner, api_key=api_key)

    def get_partner(self, partner_id: str) -> dict[str, Any] | None:
        """Return a partner row without any key material, or ``None``."""
        record = self._load("partner", partner_id)
        return _public_record(record) if record is not None else None

    def list_partners(self, limit: int = 100) -> list[dict[str, Any]]:
        """List registered partners without key material (most recent first on the DB backend)."""
        return [_public_record(r) for r in self._list_entities("partner", limit=limit)]

    def update_partner_tier(self, partner_id: str, tier: str) -> Partner | None:
        """Update the tier and its rate limit together for an existing partner."""

        def _apply(record: dict[str, Any]) -> dict[str, Any]:
            """Assign the limit associated with the new tier."""
            record["tier"] = tier
            record["rate_limit"] = TIER_LIMITS.get(tier, 100)
            return record

        updated = self._mutate("partner", partner_id, _apply)
        return _partner_from_record(updated) if updated is not None else None

    def validate_api_key(self, api_key: str) -> Partner | None:
        """Resolve an API key to its active partner, or ``None``.

        The key id (or, for a pre-scheme key, its keyed digest) selects one key
        entity, and the secret is compared with the stored digest in constant time;
        no partner scan happens. An unknown, malformed, rotated or revoked key, an
        inactive partner, and a dangling entity all fold to ``None``.
        """
        resolved = self._resolve_key(api_key)
        if resolved is None:
            return None
        partner_id, entity_id = resolved
        record = self._load("partner", partner_id)
        if record is None or not record["active"]:
            return None
        # A key entity the partner no longer points at (rotated, revoked) never validates.
        # The one exception is a migration interrupted after writing the entity: the row
        # still holds the same plaintext key, so the key stays valid until the rerun.
        if entity_id is not None and record.get("api_key_id") != entity_id:
            stored = record.get(_LEGACY_SECRET_FIELD)
            if not (isinstance(stored, str) and hmac.compare_digest(stored, api_key)):
                return None
        return _partner_from_record(record)

    def rotate_api_key(self, partner_id: str) -> IssuedPartnerKey | None:
        """Issue a new API key for ``partner_id`` and invalidate the previous one.

        Parameters
        ----------
        partner_id : str
            Partner whose API key is being replaced.

        Returns
        -------
        IssuedPartnerKey | None
            The updated partner and the new plaintext key (shown once), or ``None``
            for an unknown partner.
        """
        loaded = self._load("partner", partner_id)
        if loaded is None:
            return None
        before: dict[str, Any] = {}
        api_key, key_id, issued_at = self._issue_key(partner_id)

        def _apply(record: dict[str, Any]) -> dict[str, Any]:
            """Retire the key actually displaced by the successful write."""
            before.clear()
            before.update(record)
            record.pop(_LEGACY_SECRET_FIELD, None)
            record["api_key_id"] = key_id
            record["api_key_issued_at"] = issued_at
            return record

        updated = self._mutate("partner", partner_id, _apply)
        if updated is None:
            self._delete(_KEY_ENTITY, key_id)
            return None
        self._retire_keys(before)
        return IssuedPartnerKey(partner=_partner_from_record(updated), api_key=api_key)

    def revoke_api_key(self, partner_id: str) -> bool:
        """Revoke the partner's API key without issuing a new one.

        Parameters
        ----------
        partner_id : str
            Partner whose API key is being replaced.

        Returns
        -------
        bool
            ``True`` when the partner exists (its key no longer validates).
        """
        before: dict[str, Any] = {}

        def _apply(record: dict[str, Any]) -> dict[str, Any]:
            """Capture the key from the winning revision before clearing it."""
            before.clear()
            before.update(record)
            record.pop(_LEGACY_SECRET_FIELD, None)
            record["api_key_id"] = None
            record["api_key_issued_at"] = None
            return record

        if self._mutate("partner", partner_id, _apply) is None:
            return False
        self._retire_keys(before)
        return True

    def migrate_plaintext_api_keys(
        self, *, apply: bool = False, batch_size: int = 100
    ) -> PartnerKeyMigrationReport:
        """Replace plaintext keys stored by the earlier scheme with keyed digests.

        A dry run (the default) only counts. With ``apply``, at most ``batch_size``
        rows are converted per call; run it again until ``remaining`` is 0. Every
        converted key keeps validating. The report holds counts only, never a key.

        Parameters
        ----------
        apply : bool
            Write changes when enabled, otherwise inspect migration candidates.
        batch_size : int
            Maximum number of keys processed together.

        Returns
        -------
        PartnerKeyMigrationReport
            Summary of keys considered and migrated.

        Raises
        ------
        ValueError
            If ``batch_size`` is below 1.
        """
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")
        partners = self._list_entities("partner", limit=None)
        plaintext = [dict(r) for r in partners if isinstance(r.get(_LEGACY_SECRET_FIELD), str)]
        converted = 0
        if apply:
            current = _digest_keys()[0]
            for row in plaintext[:batch_size]:
                converted += self._convert_legacy_row(row, current)
        remaining = len(plaintext) - converted
        if apply and converted < min(len(plaintext), batch_size):
            remaining = sum(
                isinstance(r.get(_LEGACY_SECRET_FIELD), str)
                for r in self._list_entities("partner", limit=None)
            )
        return PartnerKeyMigrationReport(
            applied=apply,
            partners_scanned=len(partners),
            plaintext_rows=len(plaintext),
            converted=converted,
            remaining=remaining,
        )

    # --- API key internals ---

    def _issue_key(self, partner_id: str) -> tuple[str, str, str]:
        """Store a new key entity for ``partner_id``; return ``(api_key, key_id, issued_at)``."""
        api_key, key_id, secret = _new_api_key()
        issued_at = datetime.now(UTC).isoformat()
        self._store(
            _KEY_ENTITY,
            key_id,
            {
                "partner_id": partner_id,
                "digest": _keyed_digest(_digest_keys()[0], secret),
                "issued_at": issued_at,
            },
        )
        return api_key, key_id, issued_at

    def _resolve_key(self, api_key: str) -> tuple[str, str | None] | None:
        """Return ``(partner_id, key entity id)`` for a valid key, else ``None``.

        The entity id is ``None`` only for a pre-scheme key whose row has not been
        migrated yet.
        """
        match = _NEW_KEY.fullmatch(api_key)
        if match is not None:
            key_id, secret = match.groups()
            entry = self._load(_KEY_ENTITY, key_id)
            if entry is None or not self._digest_matches(key_id, entry, secret):
                return None
            return str(entry["partner_id"]), key_id
        if _LEGACY_KEY.fullmatch(api_key) is not None:
            return self._resolve_legacy_key(api_key)
        return None

    def _digest_matches(self, entity_id: str, entry: dict[str, Any], material: str) -> bool:
        """Check ``material`` against the entity digest; re-key a match under a previous secret."""
        keys = _digest_keys()
        stored = str(entry["digest"])
        for index, key in enumerate(keys):
            if hmac.compare_digest(_keyed_digest(key, material), stored):
                if index > 0:
                    self._replace_digest(entity_id, _keyed_digest(keys[0], material))
                return True
        return False

    def _replace_digest(self, entity_id: str, digest: str) -> None:
        """Store ``digest`` on a key entity (re-keying it under the current secret)."""

        def _apply(record: dict[str, Any]) -> dict[str, Any]:
            """Refresh the digest without changing the partner reference."""
            record["digest"] = digest
            return record

        self._mutate(_KEY_ENTITY, entity_id, _apply)

    def _resolve_legacy_key(self, api_key: str) -> tuple[str, str | None] | None:
        """Resolve a pre-scheme key: through its migrated entity, else its unmigrated row."""
        keys = _digest_keys()
        for index, key in enumerate(keys):
            digest = _keyed_digest(key, api_key)
            entity_id = _legacy_entity_id(digest)
            entry = self._load(_KEY_ENTITY, entity_id)
            if entry is None or not hmac.compare_digest(digest, str(entry["digest"])):
                continue
            partner_id = str(entry["partner_id"])
            if index == 0:
                return partner_id, entity_id
            return partner_id, self._rekey_legacy_entity(partner_id, entity_id, entry, api_key)
        ref = self._load(_LEGACY_INDEX_ENTITY, _legacy_index_id(api_key))
        if ref is None:
            return None
        record = self._load("partner", str(ref["partner_id"]))
        stored = record.get(_LEGACY_SECRET_FIELD) if record is not None else None
        if isinstance(stored, str) and hmac.compare_digest(stored, api_key):
            return str(ref["partner_id"]), None
        return None

    def _rekey_legacy_entity(
        self, partner_id: str, old_id: str, entry: dict[str, Any], api_key: str
    ) -> str:
        """Move a migrated pre-scheme key to an entity keyed under the current secret."""
        digest = _keyed_digest(_digest_keys()[0], api_key)
        new_id = _legacy_entity_id(digest)
        self._store(_KEY_ENTITY, new_id, {**entry, "digest": digest})

        def _apply(record: dict[str, Any]) -> dict[str, Any]:
            """Preserve any replacement installed since validation."""
            if record.get("api_key_id") == old_id:
                record["api_key_id"] = new_id
            return record

        self._mutate("partner", partner_id, _apply)
        self._delete(_KEY_ENTITY, old_id)
        return new_id

    def _convert_legacy_row(self, row: dict[str, Any], current: bytes) -> bool:
        """Replace one row's plaintext key with a keyed-digest entity."""
        legacy_key = str(row[_LEGACY_SECRET_FIELD])
        partner_id = str(row["partner_id"])
        digest = _keyed_digest(current, legacy_key)
        entity_id = _legacy_entity_id(digest)
        issued_at = row.get("created_at") or None
        self._store(
            _KEY_ENTITY,
            entity_id,
            {"partner_id": partner_id, "digest": digest, "issued_at": issued_at, "legacy": True},
        )

        def _apply(record: dict[str, Any]) -> dict[str, Any] | None:
            """Only migrate the exact plaintext value seen during the scan."""
            if record.get(_LEGACY_SECRET_FIELD) != legacy_key:
                return None
            record.pop(_LEGACY_SECRET_FIELD)
            record["api_key_id"] = entity_id
            record["api_key_issued_at"] = issued_at
            return record

        updated = self._mutate("partner", partner_id, _apply)
        self._delete(_LEGACY_INDEX_ENTITY, _legacy_index_id(legacy_key))
        if updated is None:
            # Another migration can adopt the very same digest before our write.
            live = self._authoritative_load("partner", partner_id) or {}
            if live.get("api_key_id") != entity_id:
                self._delete(_KEY_ENTITY, entity_id)
            return False
        return True

    def _retire_keys(self, before: dict[str, Any]) -> None:
        """Delete the key entity and any pre-migration index a partner row pointed at."""
        old_id = before.get("api_key_id")
        if isinstance(old_id, str):
            self._delete(_KEY_ENTITY, old_id)
        legacy_key = before.get(_LEGACY_SECRET_FIELD)
        if isinstance(legacy_key, str):
            self._delete(_LEGACY_INDEX_ENTITY, _legacy_index_id(legacy_key))

    # --- Webhooks ---

    def create_webhook(self, partner_id: str, url: str, events: list[str]) -> Webhook | None:
        """Register an independent event subscription for an existing partner."""
        wid = uuid.uuid4().hex[:12]

        def _append(record: dict[str, Any]) -> dict[str, Any]:
            """Append the assigned ID to the current roster."""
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
            events=list(events),
            secret=hashlib.sha256(uuid.uuid4().bytes).hexdigest()[:32],
            created_at=datetime.now(UTC).isoformat(),
        )
        self._store("webhook", wid, asdict(webhook))
        return webhook

    def list_webhooks(self, partner_id: str) -> list[dict[str, Any]]:
        """List a partner's webhooks in creation (roster) order.

        Skip missing and mismatched records. Resolve at most 500 IDs per
        database query and restore roster order independently of SQL row order.
        """
        partner = self._load("partner", partner_id)
        if partner is None:
            return []
        ids = list(partner["webhooks"])
        result = []
        for start in range(0, len(ids), 500):
            batch = ids[start : start + 500]
            hooks = self._webhook_batch(batch)
            for wid in batch:
                hook = hooks.get(wid)
                if (
                    hook is not None
                    and hook.get("partner_id") == partner_id
                    and hook.get("webhook_id") == wid
                ):
                    result.append(hook)
        return result

    def _webhook_batch(self, ids: list[str]) -> dict[str, dict[str, Any]]:
        """Index detached webhook snapshots by their storage key."""
        if self._db is None:
            return {
                wid: deepcopy(hook)
                for wid in ids
                if (hook := self._load("webhook", wid)) is not None
            }
        rows = self._db.query(GenericStore.entity_id, GenericStore.data_json).filter(
            GenericStore.engine == self._engine_name,
            GenericStore.entity_type == "webhook",
            GenericStore.entity_id.in_(ids),
        )
        return {wid: self._decode_payload(payload) for wid, payload in rows}

    def delete_webhook(self, webhook_id: str) -> bool:
        """Remove a webhook and its partner roster entry if it exists."""
        webhook = self._load("webhook", webhook_id)
        if webhook is None or not self._delete("webhook", webhook_id):
            return False

        def _remove(record: dict[str, Any]) -> dict[str, Any]:
            """Tolerate a roster already reconciled by another writer."""
            if webhook_id in record["webhooks"]:
                record["webhooks"].remove(webhook_id)
            return record

        self._mutate("partner", webhook["partner_id"], _remove)
        return True

    # --- Templates ---

    def list_templates(self, category: str | None = None) -> list[dict[str, Any]]:
        """Return copies of templates matching the optional category."""
        tpls = list(self._templates.values())
        if category:
            tpls = [t for t in tpls if t.category == category]
        return [asdict(t) for t in tpls]

    def get_template(self, template_id: str) -> dict[str, Any] | None:
        """Return a single template snapshot or None for an unknown ID."""
        t = self._templates.get(template_id)
        return asdict(t) if t else None
