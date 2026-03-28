# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for white-label SDK � ORM-backed."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from fluctara.db.deps import Session, get_db
from fluctara.sdk.engine import SDKEngine
from fluctara.sdk.orm_engine import ORMSDKEngine

router = APIRouter(prefix="/api/v1/sdk", tags=["sdk"])

_inmem: SDKEngine | None = None


def _get_inmem() -> SDKEngine:
    global _inmem
    if _inmem is None:
        _inmem = SDKEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMSDKEngine:
    return ORMSDKEngine(db=db)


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
def register_org(req: OrgRequest) -> dict[str, Any]:
    from dataclasses import asdict

    return asdict(
        _get_inmem().register_organization(req.name, req.contact_email, req.tier, req.branding)
    )


@router.get("/organizations")
def list_orgs() -> dict[str, Any]:
    return {"organizations": _get_inmem().list_organizations()}


@router.get("/organizations/{org_id}")
def get_org(org_id: str) -> dict[str, Any]:
    o = _get_inmem().get_organization(org_id)
    if not o:
        raise HTTPException(404, "Organization not found")
    return o


@router.patch("/organizations/{org_id}/branding")
def update_branding(org_id: str, req: BrandingRequest) -> dict[str, Any]:
    b = _get_inmem().update_branding(org_id, req.branding)
    if not b:
        raise HTTPException(404, "Organization not found")
    return {"branding": b}


@router.get("/organizations/{org_id}/license")
def get_license(org_id: str) -> dict[str, Any]:
    lic = _get_inmem().get_license(org_id)
    if not lic:
        raise HTTPException(404, "Organization not found")
    return lic


@router.post("/organizations/{org_id}/license/upgrade")
def upgrade_license(org_id: str, tier: str) -> dict[str, Any]:
    from dataclasses import asdict

    lic = _get_inmem().upgrade_license(org_id, tier)
    if not lic:
        raise HTTPException(404, "Organization not found")
    return asdict(lic)


@router.post("/validate-key")
def validate_key(req: ApiKeyRequest) -> dict[str, Any]:
    return _get_inmem().validate_api_key(req.api_key)


@router.post("/organizations/{org_id}/clinicians")
def add_clinician(org_id: str, req: ClinicianRequest) -> dict[str, Any]:
    from dataclasses import asdict

    c = _get_inmem().add_clinician(org_id, req.name, req.email, req.specialty)
    if not c:
        raise HTTPException(400, "Organization not found or clinician limit reached")
    return asdict(c)


@router.get("/organizations/{org_id}/clinicians")
def list_clinicians(org_id: str) -> dict[str, Any]:
    return {"clinicians": _get_inmem().list_clinicians(org_id)}


@router.post("/clinicians/{clinician_id}/deactivate")
def deactivate_clinician(clinician_id: str) -> dict[str, Any]:
    from dataclasses import asdict

    c = _get_inmem().deactivate_clinician(clinician_id)
    if not c:
        raise HTTPException(404, "Clinician not found")
    return asdict(c)


@router.post("/organizations/{org_id}/patients")
def add_patient(org_id: str, req: PatientRequest) -> dict[str, Any]:
    from dataclasses import asdict

    p = _get_inmem().add_patient(org_id, req.clinician_id, req.identifier, req.protocol_ids)
    if not p:
        raise HTTPException(400, "Organization/clinician not found or patient limit reached")
    return asdict(p)


@router.get("/organizations/{org_id}/patients")
def list_patients(org_id: str, clinician_id: str | None = None) -> dict[str, Any]:
    return {"patients": _get_inmem().list_patients(org_id, clinician_id)}


@router.post("/patients/{patient_id}/assign-protocol")
def assign_protocol(patient_id: str, req: ProtocolAssignRequest) -> dict[str, Any]:
    from dataclasses import asdict

    p = _get_inmem().assign_protocol(patient_id, req.protocol_id)
    if not p:
        raise HTTPException(404, "Patient not found")
    return asdict(p)


@router.post("/organizations/{org_id}/usage")
def record_usage(org_id: str, req: UsageRequest) -> dict[str, Any]:
    from dataclasses import asdict

    return asdict(_get_inmem().record_usage(org_id, req.event_type, req.metadata))


@router.get("/organizations/{org_id}/usage")
def usage_summary(org_id: str) -> dict[str, Any]:
    return _get_inmem().get_usage_summary(org_id)


@router.post("/organizations/{org_id}/widgets")
def create_widget(org_id: str, req: WidgetRequest) -> dict[str, Any]:
    from dataclasses import asdict

    w = _get_inmem().create_widget(org_id, req.widget_type, req.title, req.config)
    if not w:
        raise HTTPException(404, "Organization not found")
    return asdict(w)


@router.get("/organizations/{org_id}/widgets")
def list_widgets(org_id: str) -> dict[str, Any]:
    return {"widgets": _get_inmem().list_widgets(org_id)}


@router.get("/widget-types")
def widget_types() -> dict[str, Any]:
    return {"types": _get_inmem().get_widget_types()}


@router.get("/widgets/{widget_id}/embed")
def embed_code(widget_id: str) -> dict[str, Any]:
    e = _get_inmem().generate_embed_code(widget_id)
    if not e:
        raise HTTPException(404, "Widget not found")
    return e


@router.get("/protocols")
def list_protocols() -> dict[str, Any]:
    return {"protocols": _get_inmem().list_protocols()}


@router.get("/protocols/{protocol_id}")
def get_protocol(protocol_id: str) -> dict[str, Any]:
    p = _get_inmem().get_protocol(protocol_id)
    if not p:
        raise HTTPException(404, "Protocol not found")
    return p
