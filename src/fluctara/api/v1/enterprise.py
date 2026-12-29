# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Enterprise
"""REST endpoints for the Enterprise & Telehealth suite — ORM-backed.

The whole stateful surface — organisations, providers, telehealth sessions, EHR
connections and org analytics — is served by one persistent, owner-scoped engine
(:class:`~fluctara.enterprise.orm_suite_store.ORMEnterpriseSuiteStore`), so an
organisation created through the API is reachable by its own provider / session /
EHR / analytics operations, the HIPAA-BAA ``403`` gate fires, and each object is
confined to the account that created its organisation. The stateless catalogues
(EHR systems, HIPAA checklist) and the synthetic PHI-export bundle remain on the
in-memory suite.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from fluctara.api.v1.auth import _extract_user_id
from fluctara.db.deps import Session, get_db
from fluctara.enterprise.orm_suite_store import ORMEnterpriseSuiteStore
from fluctara.enterprise.suite import EnterpriseSuite
from fluctara.first_use import made_once
from fluctara.refusals import refusal_detail


def _require_auth(request: Request) -> str:
    return _extract_user_id(request)


router = APIRouter(
    prefix="/api/v1/enterprise",
    tags=["enterprise"],
    dependencies=[Depends(_require_auth)],
)

_inmem: EnterpriseSuite | None = None


@made_once
def _get_inmem() -> EnterpriseSuite:
    # Stateless catalogues + synthetic export only; no per-org state lives here.
    global _inmem
    if _inmem is None:
        _inmem = EnterpriseSuite()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMEnterpriseSuiteStore:
    return ORMEnterpriseSuiteStore(db=db)


class CreateOrgRequest(BaseModel):
    """Payload for registering an enterprise organisation owned by the caller."""

    name: str
    org_type: str = "clinic"
    admin_email: str
    hipaa_baa_signed: bool = False
    seats: int = Field(10, gt=0)


class CreateProviderRequest(BaseModel):
    """Payload for registering a provider under an organisation owned by the caller."""

    org_id: str
    name: str
    email: str
    credentials: list[str] = Field(default_factory=list)
    npi_number: str | None = None
    specialties: list[str] = Field(default_factory=list)


class TelehealthSessionRequest(BaseModel):
    """Payload for scheduling a telehealth session with an owned provider."""

    provider_id: str
    patient_id: str
    session_type: str = "therapy"
    scheduled_time: str | None = None
    duration_minutes: int = Field(50, gt=0)


class EHRConnectRequest(BaseModel):
    """Payload for connecting a supported EHR system to a BAA-signed organisation."""

    org_id: str
    ehr_system: str
    client_id: str
    client_secret: str
    fhir_endpoint: str


class EHRExportRequest(BaseModel):
    """Payload for requesting a labelled synthetic patient-export bundle."""

    patient_id: str
    date_start: str
    date_end: str
    format: str = "fhir"


@router.post("/organization")
def create_organization(
    req: CreateOrgRequest,
    user_id: str = Depends(_require_auth),
    eng: ORMEnterpriseSuiteStore = Depends(_engine),
) -> Any:
    """Create a persistent organisation owned by the authenticated caller."""
    # The owner is the authenticated caller; admin_email is attribution metadata.
    return eng.create_organization(
        user_id,
        req.name,
        req.org_type,
        req.admin_email,
        req.hipaa_baa_signed,
        req.seats,
    )


@router.get("/organization/{org_id}")
def get_organization(
    org_id: str,
    user_id: str = Depends(_require_auth),
    eng: ORMEnterpriseSuiteStore = Depends(_engine),
) -> Any:
    """Return one organisation owned by the caller, or HTTP 404."""
    org = eng.get_organization(user_id, org_id)
    if org is None:
        raise HTTPException(404, "Organization not found")
    return org


@router.post("/provider")
def create_provider(
    req: CreateProviderRequest,
    user_id: str = Depends(_require_auth),
    eng: ORMEnterpriseSuiteStore = Depends(_engine),
) -> Any:
    """Register a provider under an organisation owned by the caller, or HTTP 404."""
    try:
        return eng.create_provider(
            user_id,
            req.org_id,
            req.name,
            req.email,
            req.credentials,
            req.npi_number,
            req.specialties,
        )
    except ValueError as e:
        raise HTTPException(404, refusal_detail(e, "Organization not found")) from None


@router.get("/provider/{provider_id}")
def get_provider(
    provider_id: str,
    user_id: str = Depends(_require_auth),
    eng: ORMEnterpriseSuiteStore = Depends(_engine),
) -> Any:
    """Return one provider owned by the caller, or HTTP 404."""
    p = eng.get_provider(user_id, provider_id)
    if p is None:
        raise HTTPException(404, "Provider not found")
    return p


@router.post("/telehealth/session")
def create_telehealth_session(
    req: TelehealthSessionRequest,
    user_id: str = Depends(_require_auth),
    eng: ORMEnterpriseSuiteStore = Depends(_engine),
) -> Any:
    """Schedule a telehealth session with a CSPRNG room URL for an owned provider."""
    try:
        return eng.create_telehealth_session(
            user_id,
            req.provider_id,
            req.patient_id,
            req.session_type,
            req.scheduled_time,
            req.duration_minutes,
        )
    except ValueError as e:
        raise HTTPException(404, refusal_detail(e, "Provider not found")) from None


@router.get("/telehealth/session/{session_id}")
def get_telehealth_session(
    session_id: str,
    user_id: str = Depends(_require_auth),
    eng: ORMEnterpriseSuiteStore = Depends(_engine),
) -> Any:
    """Return one telehealth session owned by the caller, or HTTP 404."""
    s = eng.get_telehealth_session(user_id, session_id)
    if s is None:
        raise HTTPException(404, "Session not found")
    return s


@router.post("/telehealth/session/{session_id}/start")
def start_telehealth(
    session_id: str,
    user_id: str = Depends(_require_auth),
    eng: ORMEnterpriseSuiteStore = Depends(_engine),
) -> Any:
    """Activate an owned telehealth session atomically, or return HTTP 404."""
    try:
        return eng.start_telehealth(user_id, session_id)
    except ValueError as e:
        raise HTTPException(404, refusal_detail(e, "Session not found")) from None


@router.post("/ehr/connect")
def connect_ehr(
    req: EHRConnectRequest,
    user_id: str = Depends(_require_auth),
    eng: ORMEnterpriseSuiteStore = Depends(_engine),
) -> Any:
    """Connect an EHR system for a HIPAA-BAA-signed organisation owned by the caller."""
    try:
        return eng.connect_ehr(
            user_id,
            req.org_id,
            req.ehr_system,
            req.client_id,
            req.client_secret,
            req.fhir_endpoint,
        )
    except ValueError as e:
        raise HTTPException(400, refusal_detail(e, "Invalid enterprise request")) from None
    except PermissionError:
        raise HTTPException(403, "HIPAA BAA required for EHR integration") from None


@router.get("/ehr/systems")
def list_ehr_systems() -> Any:
    """Return the static catalogue of supported EHR systems and FHIR capabilities."""
    return {"systems": _get_inmem().list_ehr_systems()}


@router.post("/ehr/export")
def export_patient_data(req: EHRExportRequest) -> Any:
    """Return a labelled synthetic export bundle descriptor for the requested format."""
    try:
        return _get_inmem().export_patient_data(
            req.patient_id, req.date_start, req.date_end, req.format
        )
    except ValueError as e:
        raise HTTPException(400, refusal_detail(e, "Invalid enterprise request")) from None


@router.get("/hipaa/compliance-checklist")
def hipaa_checklist() -> Any:
    """Return the reference HIPAA compliance checklist grouped by safeguard category."""
    return _get_inmem().get_hipaa_checklist()


@router.get("/analytics/dashboard/{org_id}")
def org_analytics(
    org_id: str,
    user_id: str = Depends(_require_auth),
    eng: ORMEnterpriseSuiteStore = Depends(_engine),
) -> Any:
    """Return provider, session, seat and EHR summary counts for an owned organisation."""
    try:
        return eng.get_org_analytics(user_id, org_id)
    except ValueError as e:
        raise HTTPException(404, refusal_detail(e, "Organization not found")) from None
