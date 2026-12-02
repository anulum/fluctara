# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM SDK Store
"""ORM-backed SDK stores.

:class:`ORMSDKStore` keeps developer API keys and usage logs.

:class:`ORMSDKSuiteStore` is the white-label suite behind ``/api/v1/sdk``:
organisations, licences, clinicians, patients, usage events and widgets. Every row
is owned by the account that registered its organisation (the
``GenericStore.user_id`` column), so every worker reads the same state, it survives
a restart, and the rights coordinator's generic component exports and erases it with
the account. Patients and clinicians are personal health data, so the suite seals
its rows at rest when a PHI key is configured.
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import AuditEntry
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.sdk.suite import (
    BrandingConfig,
    Clinician,
    Organization,
    Patient,
    UsageEvent,
    WidgetConfig,
    build_embed_code,
    new_license,
)

_SCAN_LIMIT = 100_000
"""Upper bound on rows read when listing one account's records of a kind."""


class ORMSDKStore(PersistentEngineMixin):
    """Persistent SDK store: API keys and usage logs."""

    _engine_name = "sdk"

    def __init__(self, db: Session | None = None):
        """Use the supplied ORM session, with an in-memory store when it is absent."""
        self._init_persistent(db)

    def create_api_key(
        self, user_id: str, label: str = "", scopes: list[str] | None = None
    ) -> dict[str, Any]:
        """Store key metadata for the account and return the issued secret once."""
        kid = uuid.uuid4().hex[:16]
        secret = uuid.uuid4().hex
        data = {
            "key_id": kid,
            "user_id": user_id,
            "label": label,
            "secret_prefix": secret[:8],
            "scopes": scopes or ["read"],
            "active": True,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("api_key", kid, data, user_id=user_id)
        return {**data, "secret": secret}

    def get_api_key(self, key_id: str) -> dict[str, Any] | None:
        """Look up stored metadata by key identifier, returning ``None`` if absent."""
        return self._load("api_key", key_id)

    def revoke_api_key(self, key_id: str) -> dict[str, Any] | None:
        """Mark an existing key inactive and return its metadata, or return ``None``."""
        k = self._load("api_key", key_id)
        if not k:
            return None
        k["active"] = False
        k["revoked_at"] = datetime.now(UTC).isoformat()
        self._store("api_key", key_id, k)
        return k

    def list_api_keys(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Return up to ``limit`` key records belonging to the specified account."""
        return self._list_entities("api_key", user_id=user_id, limit=limit)

    def log_usage(self, key_id: str, endpoint: str, status_code: int = 200) -> dict[str, Any]:
        """Store and return a timestamped request outcome for the given key."""
        lid = uuid.uuid4().hex[:16]
        data = {
            "log_id": lid,
            "key_id": key_id,
            "endpoint": endpoint,
            "status_code": status_code,
            "logged_at": datetime.now(UTC).isoformat(),
        }
        self._store("usage_log", lid, data)
        return data

    def list_usage_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return up to ``limit`` usage entries from this store."""
        return self._list_entities("usage_log", limit=limit)


def _key_index_id(api_key: str) -> str:
    """Entity id of the index row that resolves a licence API key to its licence."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


class ORMSDKSuiteStore(PersistentEngineMixin):
    """Sealed, owner-scoped persistence for the white-label SDK suite.

    Entity types, all owned by the organisation's registering account:

    ``organization``, ``license``, ``clinician``, ``patient``, ``usage_event``, ``widget``
        The :mod:`fluctara.sdk.suite` records, stored as their ``asdict`` shape, so the
        wire shape is unchanged.
    ``license_key``
        Index from the SHA-256 of a licence API key to its licence, for
        :meth:`validate_api_key`.
    ``org_seats``
        Active clinicians and patients per organisation. The licence caps are taken
        through :meth:`_mutate` on this row, so concurrent requests cannot exceed them.

    Every method takes the caller's account first and treats another account's
    records exactly like missing ones.
    """

    _engine_name = "sdk_suite"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Bind an ORM session; ``None`` keeps the rows in process memory (tests)."""
        self._init_persistent(db)

    # -- organisations -------------------------------------------------------

    def register_organization(
        self,
        owner: str,
        name: str,
        contact_email: str,
        tier: str = "trial",
        branding: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Register an organisation owned by ``owner`` with a licence at ``tier``."""
        org_id = uuid.uuid4().hex[:12]
        lic = self._issue_license(owner, org_id, tier)
        org = Organization(
            org_id=org_id,
            name=name,
            contact_email=contact_email,
            license_id=lic["license_id"],
            branding=branding or asdict(BrandingConfig()),
            created_at=datetime.now(UTC).isoformat(),
        )
        data = asdict(org)
        self._store("organization", org_id, data, user_id=owner)
        self.record_audit("sdk.org.create", owner, "sdk_organization", org_id)
        return data

    def list_organizations(self, owner: str) -> list[dict[str, Any]]:
        """Return the organisations ``owner`` registered."""
        return self._list_entities("organization", user_id=owner, limit=_SCAN_LIMIT)

    def get_organization(self, owner: str, org_id: str) -> dict[str, Any] | None:
        """Return ``owner``'s organisation, or ``None`` (a foreign one reads as missing)."""
        return self._load_owned("organization", org_id, owner)

    def update_branding(
        self, owner: str, org_id: str, branding: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Merge ``branding`` into ``owner``'s organisation; return the result or ``None``."""
        if self.get_organization(owner, org_id) is None:
            return None

        def _merge(org: dict[str, Any]) -> dict[str, Any]:
            org["branding"] = {**org.get("branding", {}), **branding}
            return org

        updated = self._mutate("organization", org_id, _merge)
        return None if updated is None else dict(updated["branding"])

    # -- licences ------------------------------------------------------------

    def _issue_license(self, owner: str, org_id: str, tier: str) -> dict[str, Any]:
        """Store a new licence and its key index row; return the licence record."""
        data = asdict(new_license(org_id, tier))
        self._store("license", data["license_id"], data, user_id=owner)
        self._store(
            "license_key",
            _key_index_id(data["api_key"]),
            {"license_id": data["license_id"], "org_id": org_id},
            user_id=owner,
        )
        return data

    def get_license(self, owner: str, org_id: str) -> dict[str, Any] | None:
        """Return the current licence of ``owner``'s organisation, or ``None``."""
        org = self.get_organization(owner, org_id)
        if org is None:
            return None
        return self._load_owned("license", org["license_id"], owner)

    def upgrade_license(self, owner: str, org_id: str, new_tier: str) -> dict[str, Any] | None:
        """Replace the organisation's licence with one at ``new_tier``.

        The replaced licence is deactivated and its key stops validating; with
        concurrent upgrades each retires exactly the licence it replaced. Returns the
        new licence, or ``None`` for a missing or foreign organisation.
        """
        if self.get_organization(owner, org_id) is None:
            return None
        lic = self._issue_license(owner, org_id, new_tier)
        replaced: list[str] = []

        def _point(org: dict[str, Any]) -> dict[str, Any]:
            replaced[:] = [org["license_id"]]
            org["license_id"] = lic["license_id"]
            return org

        self._mutate("organization", org_id, _point)
        for license_id in replaced:
            self._retire_license(license_id)
        self.record_audit("sdk.license.upgrade", owner, "sdk_organization", org_id)
        return lic

    def _retire_license(self, license_id: str) -> None:
        """Deactivate a replaced licence and drop its key index row."""

        def _off(lic: dict[str, Any]) -> dict[str, Any]:
            lic["active"] = False
            return lic

        retired = self._mutate("license", license_id, _off)
        if retired is not None:
            self._delete("license_key", _key_index_id(retired["api_key"]))

    def validate_api_key(self, api_key: str) -> dict[str, Any]:
        """Resolve a licence API key; only an organisation's current, active licence is valid."""
        ref = self._load("license_key", _key_index_id(api_key))
        lic = self._load("license", ref["license_id"]) if ref else None
        org = self._load("organization", lic["org_id"]) if lic else None
        if (
            lic is None
            or org is None
            or not lic["active"]
            or org["license_id"] != lic["license_id"]
            or not hmac.compare_digest(lic["api_key"].encode("utf-8"), api_key.encode("utf-8"))
        ):
            return {"valid": False}
        return {
            "valid": True,
            "org_id": lic["org_id"],
            "tier": lic["tier"],
            "org_name": org["name"],
        }

    # -- seats ---------------------------------------------------------------

    def _seat_counts(self, owner: str, org_id: str) -> dict[str, Any]:
        """Count an organisation's active clinicians and patients from their rows."""
        clinicians = self.list_clinicians(owner, org_id)
        return {
            "org_id": org_id,
            "active_clinicians": sum(1 for c in clinicians if c["active"]),
            "patients": len(self.list_patients(owner, org_id)),
        }

    def _take_seat(self, owner: str, org_id: str, kind: str, cap: int) -> bool:
        """Atomically take one ``kind`` seat if fewer than ``cap`` are in use."""

        def _take(seats: dict[str, Any]) -> dict[str, Any] | None:
            if seats[kind] >= cap:
                return None
            seats[kind] += 1
            return seats

        taken = self._mutate(
            "org_seats",
            org_id,
            _take,
            user_id=owner,
            create_default=lambda: self._seat_counts(owner, org_id),
        )
        return taken is not None

    def _release_seat(self, org_id: str, kind: str) -> None:
        """Give one ``kind`` seat back; a missing counter row is rebuilt from rows later."""

        def _release(seats: dict[str, Any]) -> dict[str, Any]:
            seats[kind] = max(0, seats[kind] - 1)
            return seats

        self._mutate("org_seats", org_id, _release)

    def _cap(self, org: dict[str, Any], feature: str) -> int | None:
        """Read the current licence's cap for ``feature``, or return ``None``."""
        lic = self._load("license", org["license_id"])
        return None if lic is None else int(lic["features"][feature])

    def _store_with_seat(
        self, owner: str, org: dict[str, Any], kind: str, feature: str, write: Callable[[], None]
    ) -> bool:
        """Take a seat (when the licence caps ``feature``) and run ``write``; undo on failure."""
        cap = self._cap(org, feature)
        if cap is not None and not self._take_seat(owner, org["org_id"], kind, cap):
            return False
        try:
            write()
        except Exception:
            if cap is not None:
                self._release_seat(org["org_id"], kind)
            raise
        return True

    # -- clinicians ----------------------------------------------------------

    def add_clinician(
        self, owner: str, org_id: str, name: str, email: str, specialty: str = ""
    ) -> dict[str, Any] | None:
        """Add a clinician within the licence cap; ``None`` if no such org or the cap is reached."""
        org = self.get_organization(owner, org_id)
        if org is None:
            return None
        data = asdict(
            Clinician(
                clinician_id=uuid.uuid4().hex[:12],
                org_id=org_id,
                name=name,
                email=email,
                specialty=specialty,
                created_at=datetime.now(UTC).isoformat(),
            )
        )

        def _write() -> None:
            self._store("clinician", data["clinician_id"], data, user_id=owner)

        if not self._store_with_seat(owner, org, "active_clinicians", "max_clinicians", _write):
            return None
        self.record_audit("sdk.clinician.create", owner, "sdk_clinician", data["clinician_id"])
        return data

    def list_clinicians(self, owner: str, org_id: str) -> list[dict[str, Any]]:
        """Return the organisation's clinicians (an empty list for a foreign org)."""
        rows = self._list_entities("clinician", user_id=owner, limit=_SCAN_LIMIT)
        return [c for c in rows if c["org_id"] == org_id]

    def deactivate_clinician(self, owner: str, clinician_id: str) -> dict[str, Any] | None:
        """Deactivate ``owner``'s clinician and free its seat; ``None`` if missing or foreign."""
        if self._load_owned("clinician", clinician_id, owner) is None:
            return None

        def _off(clinician: dict[str, Any]) -> dict[str, Any] | None:
            if not clinician["active"]:
                return None
            clinician["active"] = False
            return clinician

        updated = self._mutate("clinician", clinician_id, _off)
        if updated is None:
            return self._load("clinician", clinician_id)
        self._release_seat(updated["org_id"], "active_clinicians")
        self.record_audit("sdk.clinician.deactivate", owner, "sdk_clinician", clinician_id)
        return updated

    # -- patients ------------------------------------------------------------

    def add_patient(
        self,
        owner: str,
        org_id: str,
        clinician_id: str,
        identifier: str,
        protocol_ids: list[str] | None = None,
    ) -> dict[str, Any] | None:
        """Enrol a patient under an active clinician of the org, within the licence cap.

        Returns ``None`` if the organisation is missing or foreign, the clinician is
        unknown, belongs to another organisation or is deactivated, or the cap is reached.
        """
        org = self.get_organization(owner, org_id)
        if org is None:
            return None
        clinician = self._load_owned("clinician", clinician_id, owner)
        if clinician is None or clinician["org_id"] != org_id or not clinician["active"]:
            return None
        data = asdict(
            Patient(
                patient_id=uuid.uuid4().hex[:12],
                org_id=org_id,
                clinician_id=clinician_id,
                identifier=identifier,
                protocol_ids=list(protocol_ids) if protocol_ids else [],
                created_at=datetime.now(UTC).isoformat(),
            )
        )

        def _write() -> None:
            self._store("patient", data["patient_id"], data, user_id=owner)

        if not self._store_with_seat(owner, org, "patients", "max_patients", _write):
            return None
        self.record_audit("sdk.patient.create", owner, "sdk_patient", data["patient_id"])
        return data

    def list_patients(
        self, owner: str, org_id: str, clinician_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Return the organisation's patients, optionally only one clinician's."""
        rows = self._list_entities("patient", user_id=owner, limit=_SCAN_LIMIT)
        return [
            p
            for p in rows
            if p["org_id"] == org_id and (not clinician_id or p["clinician_id"] == clinician_id)
        ]

    def assign_protocol(
        self, owner: str, patient_id: str, protocol_id: str
    ) -> dict[str, Any] | None:
        """Add ``protocol_id`` to ``owner``'s patient once; ``None`` if missing or foreign."""
        if self._load_owned("patient", patient_id, owner) is None:
            return None

        def _assign(patient: dict[str, Any]) -> dict[str, Any]:
            if protocol_id not in patient["protocol_ids"]:
                patient["protocol_ids"] = [*patient["protocol_ids"], protocol_id]
            return patient

        updated = self._mutate("patient", patient_id, _assign)
        if updated is not None:
            self.record_audit("sdk.patient.protocol", owner, "sdk_patient", patient_id)
        return updated

    # -- usage ---------------------------------------------------------------

    def record_usage(
        self, owner: str, org_id: str, event_type: str, metadata: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        """Record a usage event for ``owner``'s organisation; ``None`` if missing or foreign."""
        if self.get_organization(owner, org_id) is None:
            return None
        data = asdict(
            UsageEvent(
                event_id=uuid.uuid4().hex[:12],
                org_id=org_id,
                event_type=event_type,
                timestamp=datetime.now(UTC).isoformat(),
                metadata=metadata or {},
            )
        )
        self._store("usage_event", data["event_id"], data, user_id=owner)
        return data

    def usage_summary(self, owner: str, org_id: str) -> dict[str, Any] | None:
        """Summarise the organisation's events, active clinicians and patients."""
        if self.get_organization(owner, org_id) is None:
            return None
        events = [
            e
            for e in self._list_entities("usage_event", user_id=owner, limit=_SCAN_LIMIT)
            if e["org_id"] == org_id
        ]
        by_type: dict[str, int] = {}
        for e in events:
            by_type[e["event_type"]] = by_type.get(e["event_type"], 0) + 1
        counts = self._seat_counts(owner, org_id)
        return {
            "org_id": org_id,
            "total_events": len(events),
            "by_type": by_type,
            "clinician_count": counts["active_clinicians"],
            "patient_count": counts["patients"],
        }

    # -- widgets -------------------------------------------------------------

    def create_widget(
        self,
        owner: str,
        org_id: str,
        widget_type: str,
        title: str = "",
        config: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Create a widget for ``owner``'s organisation; ``None`` if missing or foreign."""
        if self.get_organization(owner, org_id) is None:
            return None
        data = asdict(
            WidgetConfig(
                widget_id=uuid.uuid4().hex[:12],
                org_id=org_id,
                widget_type=widget_type,
                title=title or widget_type.replace("_", " ").title(),
                config=config or {},
                created_at=datetime.now(UTC).isoformat(),
            )
        )
        self._store("widget", data["widget_id"], data, user_id=owner)
        return data

    def list_widgets(self, owner: str, org_id: str) -> list[dict[str, Any]]:
        """Return the organisation's widgets (an empty list for a foreign org)."""
        rows = self._list_entities("widget", user_id=owner, limit=_SCAN_LIMIT)
        return [w for w in rows if w["org_id"] == org_id]

    def embed_code(self, owner: str, widget_id: str) -> dict[str, Any] | None:
        """Embed snippets for ``owner``'s widget, carrying the current licence key."""
        widget = self._load_owned("widget", widget_id, owner)
        if widget is None:
            return None
        org = self._load("organization", widget["org_id"])
        lic = self._load("license", org["license_id"]) if org else None
        api_key = lic["api_key"] if lic else ""
        return build_embed_code(widget_id, widget["widget_type"], api_key)

    # -- audit ---------------------------------------------------------------

    def record_audit(self, action: str, user_id: str, resource_type: str, resource_id: str) -> None:
        """Append an audit entry (metadata only). No-op without a DB."""
        if self._db is None:
            return
        self._db.add(
            AuditEntry(
                action=action,
                user_id=user_id,
                resource_type=resource_type,
                resource_id=resource_id,
            )
        )
        self._commit()
