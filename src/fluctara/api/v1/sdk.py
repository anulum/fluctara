# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sdk
"""REST endpoints for the white-label SDK.

Authorisation (lead first)
--------------------------
Every ``/api/v1/sdk/*`` route sits behind the global authentication
middleware, so ``request.state.user_id`` — the platform account driving the
white-label programme — is always populated. The **organisation is the tenant
root**: the account that registers it owns it, recorded in the module-level
``_org_owner`` side map (kept out of the ``Organization`` record so the wire
shape is unchanged — the record is serialised wholesale by several routes).
Every child resource (licence, clinician, patient, usage event, widget) already
carries an ``org_id``, so ownership is resolved transitively through it; a
clinician / patient / widget addressed only by its own id is resolved back to
its organisation before any action. A resource the caller does not own returns
an indistinguishable 404, so the surface never confirms the existence of
another tenant's organisation or children. ``GET /organizations`` lists only
the caller's own organisations; ``/validate-key`` stays a pure capability check
(possession of the raw ``sdk_`` secret is the credential); ``/widget-types``
and ``/protocols`` are static reference data.

The store is the in-memory ``SDKEngine`` singleton (:func:`_get_inmem`); the
surface is a closed-form stub with no persistence, per the module caveats.
Persistent ORM backing (via ``fluctara.sdk.orm_engine``) is a pending
architectural task and is not wired here.
"""

from __future__ import annotations

from typing import Any, cast

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from fluctara.sdk.engine import Clinician, Patient, SDKEngine, SDKLicense, WidgetConfig

router = APIRouter(prefix="/api/v1/sdk", tags=["sdk"])

_inmem: SDKEngine | None = None

# org_id -> owning platform account (request.state.user_id). Held beside the
# engine so the serialised Organization record stays wire-identical.
_org_owner: dict[str, str] = {}


def _get_inmem() -> SDKEngine:
    global _inmem
    if _inmem is None:
        _inmem = SDKEngine()
    return _inmem


def _owns(org_id: str | None, owner: str) -> bool:
    """True when ``owner`` registered organisation ``org_id`` (None ⇒ False)."""
    return org_id is not None and _org_owner.get(org_id) == owner


def _require_org(org_id: str, owner: str) -> None:
    """Raise an indistinguishable 404 unless ``owner`` owns ``org_id``."""
    if not _owns(org_id, owner):
        raise HTTPException(404, "Organization not found")


class OrgRequest(BaseModel):
    name: str
    contact_email: str
    tier: str = "trial"
    branding: dict[str, Any] | None = None


class BrandingRequest(BaseModel):
    branding: dict[str, Any]


class ClinicianRequest(BaseModel):
    name: str
    email: str
    specialty: str = ""


class PatientRequest(BaseModel):
    clinician_id: str
    identifier: str
    protocol_ids: list[str] = []


class ProtocolAssignRequest(BaseModel):
    protocol_id: str


class WidgetRequest(BaseModel):
    widget_type: str
    title: str = ""
    config: dict[str, Any] | None = None


class UsageRequest(BaseModel):
    event_type: str
    metadata: dict[str, Any] | None = None


class ApiKeyRequest(BaseModel):
    api_key: str


@router.post("/organizations")
def register_org(req: OrgRequest, http_request: Request) -> Any:
    from dataclasses import asdict

    owner: str = http_request.state.user_id
    org = _get_inmem().register_organization(req.name, req.contact_email, req.tier, req.branding)
    _org_owner[org.org_id] = owner
    return asdict(org)


@router.get("/organizations")
def list_orgs(http_request: Request) -> Any:
    owner: str = http_request.state.user_id
    return {
        "organizations": [o for o in _get_inmem().list_organizations() if _owns(o["org_id"], owner)]
    }


@router.get("/organizations/{org_id}")
def get_org(org_id: str, http_request: Request) -> Any:
    o = _get_inmem().get_organization(org_id)
    if o is None or not _owns(org_id, http_request.state.user_id):
        raise HTTPException(404, "Organization not found")
    return o


@router.patch("/organizations/{org_id}/branding")
def update_branding(org_id: str, req: BrandingRequest, http_request: Request) -> Any:
    _require_org(org_id, http_request.state.user_id)
    return {"branding": _get_inmem().update_branding(org_id, req.branding)}


@router.get("/organizations/{org_id}/license")
def get_license(org_id: str, http_request: Request) -> Any:
    lic = _get_inmem().get_license(org_id)
    if lic is None or not _owns(org_id, http_request.state.user_id):
        raise HTTPException(404, "Organization not found")
    return lic


@router.post("/organizations/{org_id}/license/upgrade")
def upgrade_license(org_id: str, tier: str, http_request: Request) -> Any:
    from dataclasses import asdict

    _require_org(org_id, http_request.state.user_id)
    lic = _get_inmem().upgrade_license(org_id, tier)
    return asdict(cast(SDKLicense, lic))


@router.post("/validate-key")
def validate_key(req: ApiKeyRequest) -> Any:
    return _get_inmem().validate_api_key(req.api_key)


@router.post("/organizations/{org_id}/clinicians")
def add_clinician(org_id: str, req: ClinicianRequest, http_request: Request) -> Any:
    from dataclasses import asdict

    _require_org(org_id, http_request.state.user_id)
    c = _get_inmem().add_clinician(org_id, req.name, req.email, req.specialty)
    if not c:
        raise HTTPException(400, "Organization not found or clinician limit reached")
    return asdict(c)


@router.get("/organizations/{org_id}/clinicians")
def list_clinicians(org_id: str, http_request: Request) -> Any:
    _require_org(org_id, http_request.state.user_id)
    return {"clinicians": _get_inmem().list_clinicians(org_id)}


@router.post("/clinicians/{clinician_id}/deactivate")
def deactivate_clinician(clinician_id: str, http_request: Request) -> Any:
    from dataclasses import asdict

    owner: str = http_request.state.user_id
    if not _owns(_get_inmem().get_clinician_org(clinician_id), owner):
        raise HTTPException(404, "Clinician not found")
    c = _get_inmem().deactivate_clinician(clinician_id)
    return asdict(cast(Clinician, c))


@router.post("/organizations/{org_id}/patients")
def add_patient(org_id: str, req: PatientRequest, http_request: Request) -> Any:
    from dataclasses import asdict

    _require_org(org_id, http_request.state.user_id)
    p = _get_inmem().add_patient(org_id, req.clinician_id, req.identifier, req.protocol_ids)
    if not p:
        raise HTTPException(400, "Organization/clinician not found or patient limit reached")
    return asdict(p)


@router.get("/organizations/{org_id}/patients")
def list_patients(org_id: str, http_request: Request, clinician_id: str | None = None) -> Any:
    _require_org(org_id, http_request.state.user_id)
    return {"patients": _get_inmem().list_patients(org_id, clinician_id)}


@router.post("/patients/{patient_id}/assign-protocol")
def assign_protocol(patient_id: str, req: ProtocolAssignRequest, http_request: Request) -> Any:
    from dataclasses import asdict

    owner: str = http_request.state.user_id
    if not _owns(_get_inmem().get_patient_org(patient_id), owner):
        raise HTTPException(404, "Patient not found")
    p = _get_inmem().assign_protocol(patient_id, req.protocol_id)
    return asdict(cast(Patient, p))


@router.post("/organizations/{org_id}/usage")
def record_usage(org_id: str, req: UsageRequest, http_request: Request) -> Any:
    from dataclasses import asdict

    _require_org(org_id, http_request.state.user_id)
    return asdict(_get_inmem().record_usage(org_id, req.event_type, req.metadata))


@router.get("/organizations/{org_id}/usage")
def usage_summary(org_id: str, http_request: Request) -> Any:
    _require_org(org_id, http_request.state.user_id)
    return _get_inmem().get_usage_summary(org_id)


@router.post("/organizations/{org_id}/widgets")
def create_widget(org_id: str, req: WidgetRequest, http_request: Request) -> Any:
    from dataclasses import asdict

    _require_org(org_id, http_request.state.user_id)
    w = _get_inmem().create_widget(org_id, req.widget_type, req.title, req.config)
    return asdict(cast(WidgetConfig, w))


@router.get("/organizations/{org_id}/widgets")
def list_widgets(org_id: str, http_request: Request) -> Any:
    _require_org(org_id, http_request.state.user_id)
    return {"widgets": _get_inmem().list_widgets(org_id)}


@router.get("/widget-types")
def widget_types() -> Any:
    return {"types": _get_inmem().get_widget_types()}


@router.get("/widgets/{widget_id}/embed")
def embed_code(widget_id: str, http_request: Request) -> Any:
    owner: str = http_request.state.user_id
    if not _owns(_get_inmem().get_widget_org(widget_id), owner):
        raise HTTPException(404, "Widget not found")
    return _get_inmem().generate_embed_code(widget_id)


@router.get("/protocols")
def list_protocols() -> Any:
    return {"protocols": _get_inmem().list_protocols()}


@router.get("/protocols/{protocol_id}")
def get_protocol(protocol_id: str) -> Any:
    p = _get_inmem().get_protocol(protocol_id)
    if not p:
        raise HTTPException(404, "Protocol not found")
    return p
