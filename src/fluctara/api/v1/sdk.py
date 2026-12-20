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
root**: the account that registers it owns it and every child resource
(licence, clinician, patient, usage event, widget). Ownership is the
``GenericStore.user_id`` column of each row, so a clinician / patient / widget
addressed only by its own id is checked against the caller before any action.
A resource the caller does not own returns an indistinguishable 404, so the
surface never confirms the existence of another tenant's organisation or
children. ``GET /organizations`` lists only the caller's own organisations;
``/validate-key`` stays a pure capability check (possession of the raw ``sdk_``
secret is the credential); ``/widget-types`` and ``/protocols`` are static
reference data.

Storage
-------
The routes use the persistent, sealed :class:`fluctara.sdk.orm_store.ORMSDKSuiteStore`
on the request's database session: every worker sees the same organisations and
keys, they survive a restart, and account export and erasure cover them through the
rights coordinator's generic component. The routes hold no state of their own.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

from fluctara.db.deps import Session, get_db
from fluctara.sdk.orm_store import ORMSDKSuiteStore
from fluctara.sdk.suite import LicenseTier, protocol, protocols
from fluctara.sdk.suite import widget_types as _widget_types

router = APIRouter(prefix="/api/v1/sdk", tags=["sdk"])


def _store(db: Session = Depends(get_db)) -> ORMSDKSuiteStore:
    """Return the SDK suite store on this request's database session."""
    return ORMSDKSuiteStore(db=db)


def _require_org(store: ORMSDKSuiteStore, org_id: str, owner: str) -> dict[str, Any]:
    """Return ``owner``'s organisation, or raise an indistinguishable 404."""
    org = store.get_organization(owner, org_id)
    if org is None:
        raise HTTPException(404, "Organization not found")
    return org


_Required = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
_Contact = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^@\s]+@[^@\s]+$")]


class OrgRequest(BaseModel):
    """Register a named organisation with a contact and a catalogue licence."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    name: _Required
    contact_email: _Contact
    tier: LicenseTier = LicenseTier.TRIAL
    branding: dict[str, JsonValue] | None = None


class BrandingRequest(BaseModel):
    """Merge finite JSON settings into the existing brand."""

    model_config = ConfigDict(allow_inf_nan=False)
    branding: dict[str, JsonValue]


class ClinicianRequest(BaseModel):
    """Identify the clinician who will occupy a licence seat."""

    name: _Required
    email: _Contact
    specialty: str = ""


class PatientRequest(BaseModel):
    """Enrol a patient with an active clinician and optional protocol references."""

    clinician_id: _Required
    identifier: _Required
    protocol_ids: list[_Required] = Field(default_factory=list)


class ProtocolAssignRequest(BaseModel):
    """Add one nonblank protocol identifier to the patient's assignments."""

    protocol_id: _Required


class WidgetRequest(BaseModel):
    """Describe a widget by type, optional title and finite JSON configuration."""

    model_config = ConfigDict(allow_inf_nan=False)
    widget_type: _Required
    title: str = ""
    config: dict[str, JsonValue] | None = None


class UsageRequest(BaseModel):
    """Record a named event with optional finite JSON metadata."""

    model_config = ConfigDict(allow_inf_nan=False)
    event_type: _Required
    metadata: dict[str, JsonValue] | None = None


class ApiKeyRequest(BaseModel):
    """Supply a licence key verbatim for validation without normalisation."""

    api_key: str


@router.post("/organizations")
def register_org(
    req: OrgRequest, http_request: Request, store: ORMSDKSuiteStore = Depends(_store)
) -> Any:
    """Register an organisation owned by the caller, with its licence."""
    owner: str = http_request.state.user_id
    return store.register_organization(
        owner, req.name, req.contact_email, req.tier.value, req.branding
    )


@router.get("/organizations")
def list_orgs(http_request: Request, store: ORMSDKSuiteStore = Depends(_store)) -> Any:
    """List the caller's own organisations."""
    return {"organizations": store.list_organizations(http_request.state.user_id)}


@router.get("/organizations/{org_id}")
def get_org(org_id: str, http_request: Request, store: ORMSDKSuiteStore = Depends(_store)) -> Any:
    """Return one of the caller's organisations; 404 for a missing or foreign one."""
    return _require_org(store, org_id, http_request.state.user_id)


@router.patch("/organizations/{org_id}/branding")
def update_branding(
    org_id: str,
    req: BrandingRequest,
    http_request: Request,
    store: ORMSDKSuiteStore = Depends(_store),
) -> Any:
    """Merge branding settings into the caller's organisation."""
    owner: str = http_request.state.user_id
    _require_org(store, org_id, owner)
    return {"branding": store.update_branding(owner, org_id, req.branding)}


@router.get("/organizations/{org_id}/license")
def get_license(
    org_id: str, http_request: Request, store: ORMSDKSuiteStore = Depends(_store)
) -> Any:
    """Return the current licence of the caller's organisation."""
    lic = store.get_license(http_request.state.user_id, org_id)
    if lic is None:
        raise HTTPException(404, "Organization not found")
    return lic


@router.post("/organizations/{org_id}/license/upgrade")
def upgrade_license(
    org_id: str, tier: LicenseTier, http_request: Request, store: ORMSDKSuiteStore = Depends(_store)
) -> Any:
    """Replace the organisation's licence with one at ``tier``; the old key stops working."""
    lic = store.upgrade_license(http_request.state.user_id, org_id, tier.value)
    if lic is None:
        raise HTTPException(404, "Organization not found")
    return lic


@router.post("/validate-key")
def validate_key(req: ApiKeyRequest, store: ORMSDKSuiteStore = Depends(_store)) -> Any:
    """Check a licence API key; possession of the key is the credential."""
    return store.validate_api_key(req.api_key)


@router.post("/organizations/{org_id}/clinicians")
def add_clinician(
    org_id: str,
    req: ClinicianRequest,
    http_request: Request,
    store: ORMSDKSuiteStore = Depends(_store),
) -> Any:
    """Add a clinician within the licence cap (400 when the cap is reached)."""
    owner: str = http_request.state.user_id
    _require_org(store, org_id, owner)
    c = store.add_clinician(owner, org_id, req.name, req.email, req.specialty)
    if not c:
        raise HTTPException(400, "Organization not found or clinician limit reached")
    return c


@router.get("/organizations/{org_id}/clinicians")
def list_clinicians(
    org_id: str, http_request: Request, store: ORMSDKSuiteStore = Depends(_store)
) -> Any:
    """List the clinicians of the caller's organisation."""
    owner: str = http_request.state.user_id
    _require_org(store, org_id, owner)
    return {"clinicians": store.list_clinicians(owner, org_id)}


@router.post("/clinicians/{clinician_id}/deactivate")
def deactivate_clinician(
    clinician_id: str, http_request: Request, store: ORMSDKSuiteStore = Depends(_store)
) -> Any:
    """Deactivate one of the caller's clinicians and free its seat."""
    c = store.deactivate_clinician(http_request.state.user_id, clinician_id)
    if c is None:
        raise HTTPException(404, "Clinician not found")
    return c


@router.post("/organizations/{org_id}/patients")
def add_patient(
    org_id: str,
    req: PatientRequest,
    http_request: Request,
    store: ORMSDKSuiteStore = Depends(_store),
) -> Any:
    """Enrol a patient under an active clinician, within the licence cap."""
    owner: str = http_request.state.user_id
    _require_org(store, org_id, owner)
    p = store.add_patient(owner, org_id, req.clinician_id, req.identifier, req.protocol_ids)
    if not p:
        raise HTTPException(400, "Organization/clinician not found or patient limit reached")
    return p


@router.get("/organizations/{org_id}/patients")
def list_patients(
    org_id: str,
    http_request: Request,
    clinician_id: str | None = None,
    store: ORMSDKSuiteStore = Depends(_store),
) -> Any:
    """List the organisation's patients, optionally one clinician's."""
    owner: str = http_request.state.user_id
    _require_org(store, org_id, owner)
    return {"patients": store.list_patients(owner, org_id, clinician_id)}


@router.post("/patients/{patient_id}/assign-protocol")
def assign_protocol(
    patient_id: str,
    req: ProtocolAssignRequest,
    http_request: Request,
    store: ORMSDKSuiteStore = Depends(_store),
) -> Any:
    """Assign a protocol to one of the caller's patients."""
    p = store.assign_protocol(http_request.state.user_id, patient_id, req.protocol_id)
    if p is None:
        raise HTTPException(404, "Patient not found")
    return p


@router.post("/organizations/{org_id}/usage")
def record_usage(
    org_id: str,
    req: UsageRequest,
    http_request: Request,
    store: ORMSDKSuiteStore = Depends(_store),
) -> Any:
    """Record a usage event for the caller's organisation."""
    event = store.record_usage(http_request.state.user_id, org_id, req.event_type, req.metadata)
    if event is None:
        raise HTTPException(404, "Organization not found")
    return event


@router.get("/organizations/{org_id}/usage")
def usage_summary(
    org_id: str, http_request: Request, store: ORMSDKSuiteStore = Depends(_store)
) -> Any:
    """Summarise the organisation's usage events, clinicians and patients."""
    summary = store.usage_summary(http_request.state.user_id, org_id)
    if summary is None:
        raise HTTPException(404, "Organization not found")
    return summary


@router.post("/organizations/{org_id}/widgets")
def create_widget(
    org_id: str,
    req: WidgetRequest,
    http_request: Request,
    store: ORMSDKSuiteStore = Depends(_store),
) -> Any:
    """Create an embeddable widget for the caller's organisation."""
    w = store.create_widget(
        http_request.state.user_id, org_id, req.widget_type, req.title, req.config
    )
    if w is None:
        raise HTTPException(404, "Organization not found")
    return w


@router.get("/organizations/{org_id}/widgets")
def list_widgets(
    org_id: str, http_request: Request, store: ORMSDKSuiteStore = Depends(_store)
) -> Any:
    """List the widgets of the caller's organisation."""
    owner: str = http_request.state.user_id
    _require_org(store, org_id, owner)
    return {"widgets": store.list_widgets(owner, org_id)}


@router.get("/widget-types")
def widget_types() -> Any:
    """List the embeddable widget types (static reference data)."""
    return {"types": _widget_types()}


@router.get("/widgets/{widget_id}/embed")
def embed_code(
    widget_id: str, http_request: Request, store: ORMSDKSuiteStore = Depends(_store)
) -> Any:
    """Return embed snippets for one of the caller's widgets."""
    code = store.embed_code(http_request.state.user_id, widget_id)
    if code is None:
        raise HTTPException(404, "Widget not found")
    return code


@router.get("/protocols")
def list_protocols() -> Any:
    """List the built-in SDK protocols (static reference data)."""
    return {"protocols": protocols()}


@router.get("/protocols/{protocol_id}")
def get_protocol(protocol_id: str) -> Any:
    """Return one built-in SDK protocol; 404 when unknown."""
    p = protocol(protocol_id)
    if not p:
        raise HTTPException(404, "Protocol not found")
    return p
