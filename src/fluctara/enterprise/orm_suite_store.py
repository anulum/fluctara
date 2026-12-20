# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Enterprise Suite Store
"""Persistent, sealed store for the enterprise & telehealth suite surface.

The ``/api/v1/enterprise`` routes had a split brain: organisations were created
through one (persistent) engine while providers, telehealth sessions, EHR
connections and org analytics ran on a *separate* in-memory engine whose org
registry the API never populated — so every provider/session/EHR/analytics
operation for an API-created org was unreachable, the HIPAA-BAA ``403`` gate could
never fire, and the org create dropped ``hipaa_baa_signed`` / ``seats``. This
store unifies the whole stateful suite onto one persistent, owner-scoped engine.

Four entity types are persisted, each owned by the account that created its
organisation (the ``GenericStore.user_id`` column):

``organization``
    A clinic/lab registration with its HIPAA-BAA flag, seat count and derived
    feature set. The owner is the authenticated caller; ``admin_email`` is
    attribution metadata carried in the payload, never the owner.

``provider`` / ``telehealth_session`` / ``ehr_connection``
    Reached only through an organisation the caller owns; a telehealth session
    carries the patient id (PHI).

Because a telehealth session holds a patient id and providers hold NPI / contact
details, ``_seal_at_rest`` is enabled — every row is AES-GCM sealed at rest when
a PHI key is configured. PHI-relevant writes append an
:class:`~fluctara.db.models.AuditEntry` (metadata only). The ``db=None``
in-memory fallback (tests/CLI) keeps plain dicts and skips the audit write.

The dataclasses and the EHR / feature catalogues are reused verbatim from
:mod:`fluctara.enterprise.suite`, so the wire shape is byte-identical to the
original in-memory routes and the catalogue has a single source of truth.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import AuditEntry
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.enterprise.suite import (
    _BAA_FEATURES,
    _BASE_FEATURES,
    _EHR_SYSTEMS,
    EHRConnection,
    Organization,
    Provider,
    TelehealthSession,
    unsupported_ehr_system_message,
)
from fluctara.refusals import RequestRefusal

# Generous ceiling for the per-org analytics scan; sealed rows cannot be SQL
# filtered on their JSON payload, so provider/session lists are unsealed and
# scanned in memory. A compat suite never approaches this many rows per owner.
_SCAN_LIMIT = 100_000


class ORMEnterpriseSuiteStore(PersistentEngineMixin):
    """Sealed, owner-scoped persistence for the enterprise & telehealth suite."""

    _engine_name = "enterprise_suite"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Select the database session for enterprise and telehealth records."""
        self._init_persistent(db)

    # -- organisations --------------------------------------------------------

    def create_organization(
        self,
        owner: str,
        name: str,
        org_type: str,
        admin_email: str,
        hipaa_baa_signed: bool,
        seats: int = 10,
    ) -> dict[str, Any]:
        """Create an organisation owned by ``owner`` (the authenticated caller).

        Features are derived from the BAA flag; ``admin_email`` is attribution
        metadata, not the owner.
        """
        features = list(_BASE_FEATURES)
        if hipaa_baa_signed:
            features.extend(_BAA_FEATURES)
        org = Organization(
            org_id=uuid.uuid4().hex[:16],
            name=name,
            org_type=org_type,
            admin_email=admin_email,
            hipaa_baa_signed=hipaa_baa_signed,
            seats=seats,
            active=True,
            created_at=datetime.now(UTC).isoformat(),
            features=features,
        )
        data = asdict(org)
        self._store("organization", org.org_id, data, user_id=owner)
        self.record_audit("enterprise.org.create", owner, "enterprise_org", org.org_id)
        return data

    def get_organization(self, owner: str, org_id: str) -> dict[str, Any] | None:
        """Return the caller's own organisation, or ``None`` (foreign == missing)."""
        return self._load_owned("organization", org_id, owner)

    # -- providers ------------------------------------------------------------

    def create_provider(
        self,
        owner: str,
        org_id: str,
        name: str,
        email: str,
        credentials: list[str],
        npi_number: str | None = None,
        specialties: list[str] | None = None,
    ) -> dict[str, Any]:
        """Create a provider under an organisation the caller owns.

        Raises ``ValueError`` when the caller does not own (or there is no) such
        organisation — folded to a ``404`` at the route, so a foreign org id is
        indistinguishable from a missing one.
        """
        if self.get_organization(owner, org_id) is None:
            raise RequestRefusal(f"Organization {org_id} not found")
        provider = Provider(
            provider_id=uuid.uuid4().hex[:16],
            org_id=org_id,
            name=name,
            email=email,
            credentials=list(credentials),
            npi_number=npi_number,
            specialties=list(specialties or []),
        )
        data = asdict(provider)
        self._store("provider", provider.provider_id, data, user_id=owner)
        self.record_audit(
            "enterprise.provider.create", owner, "enterprise_provider", provider.provider_id
        )
        return data

    def get_provider(self, owner: str, provider_id: str) -> dict[str, Any] | None:
        """Return the caller's own provider, or ``None``."""
        return self._load_owned("provider", provider_id, owner)

    # -- telehealth sessions --------------------------------------------------

    def create_telehealth_session(
        self,
        owner: str,
        provider_id: str,
        patient_id: str,
        session_type: str = "therapy",
        scheduled_time: str | None = None,
        duration_minutes: int = 50,
    ) -> dict[str, Any]:
        """Schedule a telehealth session for a provider the caller owns.

        Raises ``ValueError`` when the caller does not own the provider.
        """
        if self.get_provider(owner, provider_id) is None:
            raise RequestRefusal(f"Provider {provider_id} not found")
        sched = scheduled_time or (datetime.now(UTC) + timedelta(hours=1)).isoformat()
        token = secrets.token_hex(16)
        session = TelehealthSession(
            session_id=uuid.uuid4().hex[:16],
            provider_id=provider_id,
            patient_id=patient_id,
            session_type=session_type,
            scheduled_time=sched,
            duration_minutes=duration_minutes,
            status="scheduled",
            video_room_url=f"https://telehealth.fluctara.io/room/{token}",
        )
        data = asdict(session)
        self._store("telehealth_session", session.session_id, data, user_id=owner)
        self.record_audit(
            "enterprise.telehealth.create", owner, "telehealth_session", session.session_id
        )
        return data

    def get_telehealth_session(self, owner: str, session_id: str) -> dict[str, Any] | None:
        """Return the caller's own telehealth session, or ``None``."""
        return self._load_owned("telehealth_session", session_id, owner)

    def start_telehealth(self, owner: str, session_id: str) -> dict[str, Any]:
        """Mark the caller's own session active atomically; ``ValueError`` if not found."""

        def _activate(session: dict[str, Any]) -> dict[str, Any]:
            session["status"] = "active"
            session["started_at"] = datetime.now(UTC).isoformat()
            return session

        updated = (
            self._mutate("telehealth_session", session_id, _activate)
            if self.get_telehealth_session(owner, session_id) is not None
            else None
        )
        if updated is None:
            raise RequestRefusal(f"Session {session_id} not found")
        self.record_audit("enterprise.telehealth.start", owner, "telehealth_session", session_id)
        return updated

    # -- EHR connections ------------------------------------------------------

    def connect_ehr(
        self,
        owner: str,
        org_id: str,
        ehr_system: str,
        client_id: str,
        client_secret: str,
        fhir_endpoint: str,
    ) -> dict[str, Any]:
        """Connect an EHR system for an organisation the caller owns.

        Raises ``ValueError`` when the org is unknown/foreign (``400``),
        ``PermissionError`` when the org has not signed a HIPAA BAA (``403`` — now
        reachable), or ``ValueError`` for an unsupported EHR system.
        """
        org = self.get_organization(owner, org_id)
        if org is None:
            raise RequestRefusal(f"Organization {org_id} not found")
        if not org["hipaa_baa_signed"]:
            raise PermissionError("HIPAA BAA required for EHR integration")
        if ehr_system not in _EHR_SYSTEMS:
            raise RequestRefusal(unsupported_ehr_system_message())
        conn = EHRConnection(
            connection_id=uuid.uuid4().hex[:16],
            org_id=org_id,
            ehr_system=ehr_system,
            fhir_endpoint=fhir_endpoint,
            status="connected",
            capabilities=list(_EHR_SYSTEMS[ehr_system]["capabilities"]),
        )
        data = asdict(conn)
        self._store("ehr_connection", conn.connection_id, data, user_id=owner)
        self.record_audit("enterprise.ehr.connect", owner, "enterprise_org", org_id)
        return data

    # -- analytics ------------------------------------------------------------

    def get_org_analytics(self, owner: str, org_id: str) -> dict[str, Any]:
        """Aggregate the caller's own org: providers, sessions, seats, EHR, BAA.

        Raises ``ValueError`` when the org is unknown/foreign (``404``).
        """
        org = self.get_organization(owner, org_id)
        if org is None:
            raise RequestRefusal(f"Organization {org_id} not found")
        providers = [
            p
            for p in self._list_entities("provider", user_id=owner, limit=_SCAN_LIMIT)
            if p["org_id"] == org_id
        ]
        provider_ids = {p["provider_id"] for p in providers}
        sessions = [
            s
            for s in self._list_entities("telehealth_session", user_id=owner, limit=_SCAN_LIMIT)
            if s["provider_id"] in provider_ids
        ]
        ehr = [
            c
            for c in self._list_entities("ehr_connection", user_id=owner, limit=_SCAN_LIMIT)
            if c["org_id"] == org_id
        ]
        return {
            "org_id": org_id,
            "total_providers": len(providers),
            "total_sessions": len(sessions),
            "active_sessions": sum(1 for s in sessions if s["status"] == "active"),
            "completed_sessions": sum(1 for s in sessions if s["status"] == "completed"),
            "seats_used": len(providers),
            "seats_total": org["seats"],
            "ehr_connections": len(ehr),
            "hipaa_compliant": org["hipaa_baa_signed"],
        }

    # -- audit ----------------------------------------------------------------

    def record_audit(
        self,
        action: str,
        user_id: str,
        resource_type: str,
        resource_id: str,
    ) -> None:
        """Append an enterprise audit entry (metadata only). No-op without a DB."""
        if self._db is None:
            return
        entry = AuditEntry(
            action=action,
            user_id=user_id,
            resource_type=resource_type,
            resource_id=resource_id,
        )
        self._db.add(entry)
        self._commit()
