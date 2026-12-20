# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Enterprise Suite
"""Enterprise & telehealth suite: organizations, providers, EHR, HIPAA."""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from fluctara.refusals import RequestRefusal


@dataclass
class Organization:
    """Registered clinical or research organisation and its enabled features."""

    org_id: str
    name: str
    org_type: str
    admin_email: str
    hipaa_baa_signed: bool
    seats: int
    active: bool
    created_at: str
    features: list[str] = field(default_factory=list)


@dataclass
class Provider:
    """Clinician or practitioner registered under an enterprise organisation."""

    provider_id: str
    org_id: str
    name: str
    email: str
    credentials: list[str]
    npi_number: str | None = None
    specialties: list[str] = field(default_factory=list)


@dataclass
class TelehealthSession:
    """Scheduled or active telehealth session with an unguessable room URL."""

    session_id: str
    provider_id: str
    patient_id: str
    session_type: str
    scheduled_time: str
    duration_minutes: int
    status: str
    video_room_url: str
    started_at: str | None = None


@dataclass
class EHRConnection:
    """Configured electronic health record (EHR) integration metadata."""

    connection_id: str
    org_id: str
    ehr_system: str
    fhir_endpoint: str
    status: str
    capabilities: list[str] = field(default_factory=list)


_EHR_SYSTEMS = {
    "epic": {
        "fhir_version": "R4",
        "capabilities": ["patient", "observation", "condition", "medication_request"],
    },
    "cerner": {
        "fhir_version": "R4",
        "capabilities": ["patient", "observation", "encounter", "diagnostic_report"],
    },
    "allscripts": {"fhir_version": "STU3", "capabilities": ["patient", "observation", "condition"]},
    "athenahealth": {
        "fhir_version": "R4",
        "capabilities": ["patient", "observation", "appointment", "care_plan"],
    },
}

#: Export formats the synthetic bundle accepts, in the order a refusal names them.
_EXPORT_FORMATS = ("ccda", "fhir", "hl7")


def unsupported_ehr_system_message() -> str:
    """Return the fixed refusal for an EHR system outside the catalogue.

    The supported systems are named in catalogue order as plain words, so the sentence
    is identical in every process (no ``list`` or ``set`` representation).

    Returns
    -------
    str
        For example ``"Unsupported EHR system; supported: epic, cerner, ..."``.
    """
    return "Unsupported EHR system; supported: " + ", ".join(_EHR_SYSTEMS)


_BASE_FEATURES = ["telehealth", "provider_dashboard", "patient_management", "session_analytics"]
_BAA_FEATURES = ["ehr_integration", "hipaa_audit_log", "phi_export", "clinical_notes"]


class EnterpriseSuite:
    """In-memory enterprise suite: organizations, providers, telehealth, EHR, HIPAA."""

    def __init__(self) -> None:
        """Initialise organisation, provider and telehealth state."""
        self._orgs: dict[str, Organization] = {}
        self._providers: dict[str, Provider] = {}
        self._sessions: dict[str, TelehealthSession] = {}
        self._ehr_connections: dict[str, EHRConnection] = {}

    def create_organization(
        self,
        name: str,
        org_type: str,
        admin_email: str,
        hipaa_baa_signed: bool,
        seats: int = 10,
    ) -> Organization:
        """Create and store an in-memory organisation with BAA-derived features."""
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
        self._orgs[org.org_id] = org
        return org

    def get_organization(self, org_id: str) -> Organization | None:
        """Return one organisation by ID, or ``None`` if absent."""
        return self._orgs.get(org_id)

    def create_provider(
        self,
        org_id: str,
        name: str,
        email: str,
        credentials: list[str],
        npi_number: str | None = None,
        specialties: list[str] | None = None,
    ) -> Provider:
        """Register a provider under an existing organisation, or raise ``ValueError``."""
        if org_id not in self._orgs:
            raise RequestRefusal(f"Organization {org_id} not found")
        p = Provider(
            provider_id=uuid.uuid4().hex[:16],
            org_id=org_id,
            name=name,
            email=email,
            credentials=credentials,
            npi_number=npi_number,
            specialties=specialties or [],
        )
        self._providers[p.provider_id] = p
        return p

    def get_provider(self, provider_id: str) -> Provider | None:
        """Return one provider by ID, or ``None`` if absent."""
        return self._providers.get(provider_id)

    def create_telehealth_session(
        self,
        provider_id: str,
        patient_id: str,
        session_type: str,
        scheduled_time: str | None = None,
        duration_minutes: int = 50,
    ) -> TelehealthSession:
        """Schedule a telehealth session with an unguessable CSPRNG room URL."""
        if provider_id not in self._providers:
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
        self._sessions[session.session_id] = session
        return session

    def get_session(self, session_id: str) -> TelehealthSession | None:
        """Return one telehealth session by ID, or ``None`` if absent."""
        return self._sessions.get(session_id)

    def start_telehealth(self, session_id: str) -> TelehealthSession:
        """Mark a telehealth session active and record its UTC start timestamp."""
        s = self._sessions.get(session_id)
        if s is None:
            raise RequestRefusal(f"Session {session_id} not found")
        s.status = "active"
        s.started_at = datetime.now(UTC).isoformat()
        return s

    def connect_ehr(
        self,
        org_id: str,
        ehr_system: str,
        client_id: str,
        client_secret: str,
        fhir_endpoint: str,
    ) -> EHRConnection:
        """Connect a supported EHR system for a HIPAA-BAA-signed organisation."""
        org = self._orgs.get(org_id)
        if org is None:
            raise RequestRefusal(f"Organization {org_id} not found")
        if not org.hipaa_baa_signed:
            raise PermissionError("HIPAA BAA required for EHR integration")
        if ehr_system not in _EHR_SYSTEMS:
            raise RequestRefusal(unsupported_ehr_system_message())
        caps = _EHR_SYSTEMS[ehr_system]["capabilities"]
        conn = EHRConnection(
            connection_id=uuid.uuid4().hex[:16],
            org_id=org_id,
            ehr_system=ehr_system,
            fhir_endpoint=fhir_endpoint,
            status="connected",
            capabilities=list(caps),
        )
        self._ehr_connections[conn.connection_id] = conn
        return conn

    def list_ehr_systems(self) -> list[dict[str, Any]]:
        """Return the catalogue of supported EHR systems and FHIR capabilities."""
        return [{"system": k, **v} for k, v in _EHR_SYSTEMS.items()]

    def export_patient_data(
        self,
        patient_id: str,
        date_start: str,
        date_end: str,
        fmt: str = "fhir",
    ) -> dict[str, Any]:
        """Return a labelled synthetic export bundle descriptor in ``fmt``."""
        if fmt not in _EXPORT_FORMATS:
            raise RequestRefusal("Format must be one of: " + ", ".join(_EXPORT_FORMATS))
        # Honestly-labelled synthetic bundle: no real PHI store exists yet, so
        # the payload says so and carries no fabricated download endpoint.
        return {
            "patient_id": patient_id,
            "format": fmt,
            "date_range": {"start": date_start, "end": date_end},
            "bundle_id": uuid.uuid4().hex[:16],
            "resource_count": 42,
            "exported_at": datetime.now(UTC).isoformat(),
            "data_source": "synthetic",
            "download_url": None,
            "note": "Synthetic export bundle - no real patient data store is connected.",
        }

    def get_hipaa_checklist(self) -> dict[str, Any]:
        """Return the reference HIPAA administrative, physical, technical and org safeguards."""
        return {
            "administrative": [
                "Assign Security Officer",
                "Conduct Risk Analysis",
                "Implement Sanction Policies",
                "Workforce Training Program",
                "Access Management Procedures",
                "Contingency Plan",
            ],
            "physical": [
                "Facility Access Controls",
                "Workstation Security",
                "Device & Media Controls",
                "Data Backup & Disposal",
            ],
            "technical": [
                "Unique User Identification",
                "Emergency Access Procedure",
                "Automatic Logoff",
                "Encryption & Decryption",
                "Audit Controls",
            ],
            "organizational": [
                "Business Associate Agreements",
                "Group Health Plan Provisions",
                "Policies & Procedures Documentation",
            ],
        }

    def get_org_analytics(self, org_id: str) -> dict[str, Any]:
        """Aggregate provider, session, seat and EHR counts for an organisation."""
        org = self._orgs.get(org_id)
        if org is None:
            raise RequestRefusal(f"Organization {org_id} not found")
        org_sessions = [
            s
            for s in self._sessions.values()
            if s.provider_id
            in {p.provider_id for p in self._providers.values() if p.org_id == org_id}
        ]
        return {
            "org_id": org_id,
            "total_providers": sum(1 for p in self._providers.values() if p.org_id == org_id),
            "total_sessions": len(org_sessions),
            "active_sessions": sum(1 for s in org_sessions if s.status == "active"),
            "completed_sessions": sum(1 for s in org_sessions if s.status == "completed"),
            "seats_used": sum(1 for p in self._providers.values() if p.org_id == org_id),
            "seats_total": org.seats,
            "ehr_connections": sum(1 for c in self._ehr_connections.values() if c.org_id == org_id),
            "hipaa_compliant": org.hipaa_baa_signed,
        }
