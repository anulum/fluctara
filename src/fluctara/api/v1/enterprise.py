# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Enterprise
"""REST endpoints for Enterprise & Telehealth � ORM-backed."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from fluctara.api.v1.auth import _extract_user_id
from fluctara.db.deps import Session, get_db
from fluctara.enterprise.engine import EnterpriseEngine
from fluctara.enterprise.orm_engine import ORMEnterpriseEngine


def _require_auth(request: Request) -> str:
    return _extract_user_id(request)


router = APIRouter(
    prefix="/api/v1/enterprise",
    tags=["enterprise"],
    dependencies=[Depends(_require_auth)],
)

_inmem: EnterpriseEngine | None = None


def _get_inmem() -> EnterpriseEngine:
    global _inmem
    if _inmem is None:
        _inmem = EnterpriseEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMEnterpriseEngine:
    return ORMEnterpriseEngine(db=db)


class CreateOrgRequest(BaseModel):
    name: str
    org_type: str = "clinic"
    admin_email: str
    hipaa_baa_signed: bool = False
    seats: int = Field(10, gt=0)


class CreateProviderRequest(BaseModel):
    org_id: str
    name: str
    email: str
    credentials: list[str] = Field(default_factory=list)
    npi_number: str | None = None
    specialties: list[str] = Field(default_factory=list)


class TelehealthSessionRequest(BaseModel):
    provider_id: str
    patient_id: str
    session_type: str = "therapy"
    scheduled_time: str | None = None
    duration_minutes: int = Field(50, gt=0)


class EHRConnectRequest(BaseModel):
    org_id: str
    ehr_system: str
    client_id: str
    client_secret: str
    fhir_endpoint: str


class EHRExportRequest(BaseModel):
    patient_id: str
    date_start: str
    date_end: str
    format: str = "fhir"


@router.post("/organization")
def create_organization(req: CreateOrgRequest, eng: ORMEnterpriseEngine = Depends(_engine)) -> Any:
    return eng.create_organization(req.name, req.admin_email, req.org_type)


@router.get("/organization/{org_id}")
def get_organization(org_id: str, eng: ORMEnterpriseEngine = Depends(_engine)) -> Any:
    org = eng.get_organization(org_id)
    if org is None:
        raise HTTPException(404, "Organization not found")
    return org


@router.post("/provider")
def create_provider(req: CreateProviderRequest) -> Any:
    from dataclasses import asdict

    try:
        p = _get_inmem().create_provider(
            req.org_id,
            req.name,
            req.email,
            req.credentials,
            req.npi_number,
            req.specialties,
        )
    except ValueError as e:
        raise HTTPException(404, str(e)) from None
    return asdict(p)


@router.get("/provider/{provider_id}")
def get_provider(provider_id: str) -> Any:
    from dataclasses import asdict

    p = _get_inmem().get_provider(provider_id)
    if p is None:
        raise HTTPException(404, "Provider not found")
    return asdict(p)


@router.post("/telehealth/session")
def create_telehealth_session(req: TelehealthSessionRequest) -> Any:
    from dataclasses import asdict

    try:
        s = _get_inmem().create_telehealth_session(
            req.provider_id,
            req.patient_id,
            req.session_type,
            req.scheduled_time,
            req.duration_minutes,
        )
    except ValueError as e:
        raise HTTPException(404, str(e)) from None
    return asdict(s)


@router.get("/telehealth/session/{session_id}")
def get_telehealth_session(session_id: str) -> Any:
    from dataclasses import asdict

    s = _get_inmem()._sessions.get(session_id)
    if s is None:
        raise HTTPException(404, "Session not found")
    return asdict(s)


@router.post("/telehealth/session/{session_id}/start")
def start_telehealth(session_id: str) -> Any:
    from dataclasses import asdict

    try:
        s = _get_inmem().start_telehealth(session_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from None
    return asdict(s)


@router.post("/ehr/connect")
def connect_ehr(req: EHRConnectRequest) -> Any:
    from dataclasses import asdict

    try:
        conn = _get_inmem().connect_ehr(
            req.org_id,
            req.ehr_system,
            req.client_id,
            req.client_secret,
            req.fhir_endpoint,
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except PermissionError as e:
        raise HTTPException(403, str(e)) from None
    return asdict(conn)


@router.get("/ehr/systems")
def list_ehr_systems() -> Any:
    return {"systems": _get_inmem().list_ehr_systems()}


@router.post("/ehr/export")
def export_patient_data(req: EHRExportRequest) -> Any:
    try:
        return _get_inmem().export_patient_data(
            req.patient_id, req.date_start, req.date_end, req.format
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@router.get("/hipaa/compliance-checklist")
def hipaa_checklist() -> Any:
    return _get_inmem().get_hipaa_checklist()


@router.get("/analytics/dashboard/{org_id}")
def org_analytics(org_id: str) -> Any:
    try:
        return _get_inmem().get_org_analytics(org_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from None
