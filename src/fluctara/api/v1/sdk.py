# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for white-label SDK (organizations, licenses, clinicians, patients, widgets)."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from fluctara.sdk.engine import SDKEngine

router = APIRouter(prefix="/api/v1/sdk", tags=["sdk"])

_engine: SDKEngine | None = None


def _lazy() -> SDKEngine:
    global _engine
    if _engine is None:
        _engine = SDKEngine()
    return _engine


class OrgRequest(BaseModel):
    name: str
    contact_email: str
    tier: str = "trial"
    branding: dict | None = None


class BrandingRequest(BaseModel):
    branding: dict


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
    config: dict | None = None


class UsageRequest(BaseModel):
    event_type: str
    metadata: dict | None = None


class ApiKeyRequest(BaseModel):
    api_key: str


@router.post("/organizations")
def register_org(req: OrgRequest):
    o = _lazy().register_organization(req.name, req.contact_email, req.tier, req.branding)
    return asdict(o)


@router.get("/organizations")
def list_orgs():
    return {"organizations": _lazy().list_organizations()}


@router.get("/organizations/{org_id}")
def get_org(org_id: str):
    o = _lazy().get_organization(org_id)
    if not o:
        raise HTTPException(404, "Organization not found")
    return o


@router.patch("/organizations/{org_id}/branding")
def update_branding(org_id: str, req: BrandingRequest):
    b = _lazy().update_branding(org_id, req.branding)
    if not b:
        raise HTTPException(404, "Organization not found")
    return {"branding": b}


@router.get("/organizations/{org_id}/license")
def get_license(org_id: str):
    lic = _lazy().get_license(org_id)
    if not lic:
        raise HTTPException(404, "Organization not found")
    return lic


@router.post("/organizations/{org_id}/license/upgrade")
def upgrade_license(org_id: str, tier: str):
    lic = _lazy().upgrade_license(org_id, tier)
    if not lic:
        raise HTTPException(404, "Organization not found")
    return asdict(lic)


@router.post("/validate-key")
def validate_key(req: ApiKeyRequest):
    return _lazy().validate_api_key(req.api_key)


@router.post("/organizations/{org_id}/clinicians")
def add_clinician(org_id: str, req: ClinicianRequest):
    c = _lazy().add_clinician(org_id, req.name, req.email, req.specialty)
    if not c:
        raise HTTPException(400, "Organization not found or clinician limit reached")
    return asdict(c)


@router.get("/organizations/{org_id}/clinicians")
def list_clinicians(org_id: str):
    return {"clinicians": _lazy().list_clinicians(org_id)}


@router.post("/clinicians/{clinician_id}/deactivate")
def deactivate_clinician(clinician_id: str):
    c = _lazy().deactivate_clinician(clinician_id)
    if not c:
        raise HTTPException(404, "Clinician not found")
    return asdict(c)


@router.post("/organizations/{org_id}/patients")
def add_patient(org_id: str, req: PatientRequest):
    p = _lazy().add_patient(org_id, req.clinician_id, req.identifier, req.protocol_ids)
    if not p:
        raise HTTPException(400, "Organization/clinician not found or patient limit reached")
    return asdict(p)


@router.get("/organizations/{org_id}/patients")
def list_patients(org_id: str, clinician_id: str | None = None):
    return {"patients": _lazy().list_patients(org_id, clinician_id)}


@router.post("/patients/{patient_id}/assign-protocol")
def assign_protocol(patient_id: str, req: ProtocolAssignRequest):
    p = _lazy().assign_protocol(patient_id, req.protocol_id)
    if not p:
        raise HTTPException(404, "Patient not found")
    return asdict(p)


@router.post("/organizations/{org_id}/usage")
def record_usage(org_id: str, req: UsageRequest):
    return asdict(_lazy().record_usage(org_id, req.event_type, req.metadata))


@router.get("/organizations/{org_id}/usage")
def usage_summary(org_id: str):
    return _lazy().get_usage_summary(org_id)


@router.post("/organizations/{org_id}/widgets")
def create_widget(org_id: str, req: WidgetRequest):
    w = _lazy().create_widget(org_id, req.widget_type, req.title, req.config)
    if not w:
        raise HTTPException(404, "Organization not found")
    return asdict(w)


@router.get("/organizations/{org_id}/widgets")
def list_widgets(org_id: str):
    return {"widgets": _lazy().list_widgets(org_id)}


@router.get("/widget-types")
def widget_types():
    return {"types": _lazy().get_widget_types()}


@router.get("/widgets/{widget_id}/embed")
def embed_code(widget_id: str):
    e = _lazy().generate_embed_code(widget_id)
    if not e:
        raise HTTPException(404, "Widget not found")
    return e


@router.get("/protocols")
def list_protocols():
    return {"protocols": _lazy().list_protocols()}


@router.get("/protocols/{protocol_id}")
def get_protocol(protocol_id: str):
    p = _lazy().get_protocol(protocol_id)
    if not p:
        raise HTTPException(404, "Protocol not found")
    return p
