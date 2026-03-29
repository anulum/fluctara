# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Globalexp
"""REST endpoints for global expansion.

Regions, compliance, residency, partners, docs, deployments.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.db.deps import Session, get_db
from fluctara.globalexp.engine import GlobalExpEngine
from fluctara.globalexp.orm_engine import ORMGlobalExpEngine

router = APIRouter(prefix="/api/v1/globalexp", tags=["globalexp"])


_inmem: GlobalExpEngine | None = None


def _get_inmem() -> GlobalExpEngine:
    global _inmem
    if _inmem is None:
        _inmem = GlobalExpEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMGlobalExpEngine:
    return ORMGlobalExpEngine(db=db)

    return _engine


class ResidencyPolicyBody(BaseModel):
    region: str
    tier: str = "local"
    storage_location: str = ""
    replication_allowed: bool = False
    allowed_transfer_regions: list[str] = Field(default_factory=list)


class PartnerBody(BaseModel):
    region: str
    name: str
    contact_email: str = ""
    certified: bool = False
    services: list[str] = Field(default_factory=list)


class DocumentBody(BaseModel):
    region: str
    doc_type: str
    title: str
    version: str = "1.0"
    content_hash: str = ""
    effective_date: str = ""


class DeploymentBody(BaseModel):
    region: str
    version: str
    environment: str = "production"
    endpoint: str = ""


@router.get("/regions")
def list_regions() -> Any:
    return {"regions": _get_inmem().list_regions()}


@router.get("/regions/{region}")
def get_region(region: str) -> Any:
    r = _get_inmem().get_region(region)
    if not r:
        raise HTTPException(404, "Region not found")
    return r


@router.get("/regions/{region}/frameworks")
def region_frameworks(region: str) -> Any:
    return {"frameworks": _get_inmem().get_region_frameworks(region)}


@router.get("/frameworks")
def list_frameworks() -> Any:
    return {"frameworks": _get_inmem().list_frameworks()}


@router.get("/frameworks/{framework}")
def get_framework(framework: str) -> Any:
    f = _get_inmem().get_framework(framework)
    if not f:
        raise HTTPException(404, "Framework not found")
    return f


@router.post("/residency")
def create_residency_policy(req: ResidencyPolicyBody) -> Any:
    p = _get_inmem().create_residency_policy(
        req.region,
        req.tier,
        req.storage_location,
        req.replication_allowed,
        req.allowed_transfer_regions,
    )
    return asdict(p)


@router.get("/residency")
def list_residency_policies(region: str | None = None) -> Any:
    return {"policies": _get_inmem().list_residency_policies(region)}


@router.get("/residency/{policy_id}")
def get_residency_policy(policy_id: str) -> Any:
    p = _get_inmem().get_residency_policy(policy_id)
    if not p:
        raise HTTPException(404, "Policy not found")
    return p


@router.post("/partners")
def add_partner(req: PartnerBody) -> Any:
    p = _get_inmem().add_partner(
        req.region,
        req.name,
        req.contact_email,
        req.certified,
        req.services,
    )
    return asdict(p)


@router.get("/partners")
def list_partners(region: str | None = None) -> Any:
    return {"partners": _get_inmem().list_partners(region)}


@router.get("/partners/{partner_id}")
def get_partner(partner_id: str) -> Any:
    p = _get_inmem().get_partner(partner_id)
    if not p:
        raise HTTPException(404, "Partner not found")
    return p


@router.post("/partners/{partner_id}/certify")
def certify_partner(partner_id: str) -> Any:
    p = _get_inmem().certify_partner(partner_id)
    if not p:
        raise HTTPException(404, "Partner not found")
    return asdict(p)


@router.post("/documents")
def create_document(req: DocumentBody) -> Any:
    d = _get_inmem().create_document(
        req.region, req.doc_type, req.title, req.version, req.content_hash, req.effective_date
    )
    return asdict(d)


@router.get("/documents")
def list_documents(region: str | None = None, doc_type: str | None = None) -> Any:
    return {"documents": _get_inmem().list_documents(region, doc_type)}


@router.get("/documents/{doc_id}")
def get_document(doc_id: str) -> Any:
    d = _get_inmem().get_document(doc_id)
    if not d:
        raise HTTPException(404, "Document not found")
    return d


@router.post("/deployments")
def create_deployment(req: DeploymentBody) -> Any:
    d = _get_inmem().create_deployment(req.region, req.version, req.environment, req.endpoint)
    return asdict(d)


@router.get("/deployments")
def list_deployments(region: str | None = None) -> Any:
    return {"deployments": _get_inmem().list_deployments(region)}


@router.get("/deployments/{deployment_id}")
def get_deployment(deployment_id: str) -> Any:
    d = _get_inmem().get_deployment(deployment_id)
    if not d:
        raise HTTPException(404, "Deployment not found")
    return d


@router.post("/deployments/{deployment_id}/activate")
def activate_deployment(deployment_id: str) -> Any:
    d = _get_inmem().activate_deployment(deployment_id)
    if not d:
        raise HTTPException(404, "Deployment not found")
    return asdict(d)
