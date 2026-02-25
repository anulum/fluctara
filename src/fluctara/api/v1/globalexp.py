# SPDX-License-Identifier: Proprietary
# Copyright (c) 2025 Anulum / Fluctara. All rights reserved.
"""REST endpoints for global expansion: regions, compliance, residency, partners, docs, deployments."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.globalexp.engine import GlobalExpEngine

router = APIRouter(prefix="/api/v1/globalexp", tags=["globalexp"])

_engine: GlobalExpEngine | None = None


def _lazy() -> GlobalExpEngine:
    global _engine
    if _engine is None:
        _engine = GlobalExpEngine()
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
def list_regions():
    return {"regions": _lazy().list_regions()}


@router.get("/regions/{region}")
def get_region(region: str):
    r = _lazy().get_region(region)
    if not r:
        raise HTTPException(404, "Region not found")
    return r


@router.get("/regions/{region}/frameworks")
def region_frameworks(region: str):
    return {"frameworks": _lazy().get_region_frameworks(region)}


@router.get("/frameworks")
def list_frameworks():
    return {"frameworks": _lazy().list_frameworks()}


@router.get("/frameworks/{framework}")
def get_framework(framework: str):
    f = _lazy().get_framework(framework)
    if not f:
        raise HTTPException(404, "Framework not found")
    return f


@router.post("/residency")
def create_residency_policy(req: ResidencyPolicyBody):
    p = _lazy().create_residency_policy(
        req.region, req.tier, req.storage_location,
        req.replication_allowed, req.allowed_transfer_regions)
    return asdict(p)


@router.get("/residency")
def list_residency_policies(region: str | None = None):
    return {"policies": _lazy().list_residency_policies(region)}


@router.get("/residency/{policy_id}")
def get_residency_policy(policy_id: str):
    p = _lazy().get_residency_policy(policy_id)
    if not p:
        raise HTTPException(404, "Policy not found")
    return p


@router.post("/partners")
def add_partner(req: PartnerBody):
    p = _lazy().add_partner(req.region, req.name, req.contact_email,
                            req.certified, req.services)
    return asdict(p)


@router.get("/partners")
def list_partners(region: str | None = None):
    return {"partners": _lazy().list_partners(region)}


@router.get("/partners/{partner_id}")
def get_partner(partner_id: str):
    p = _lazy().get_partner(partner_id)
    if not p:
        raise HTTPException(404, "Partner not found")
    return p


@router.post("/partners/{partner_id}/certify")
def certify_partner(partner_id: str):
    p = _lazy().certify_partner(partner_id)
    if not p:
        raise HTTPException(404, "Partner not found")
    return asdict(p)


@router.post("/documents")
def create_document(req: DocumentBody):
    d = _lazy().create_document(req.region, req.doc_type, req.title,
                                req.version, req.content_hash, req.effective_date)
    return asdict(d)


@router.get("/documents")
def list_documents(region: str | None = None, doc_type: str | None = None):
    return {"documents": _lazy().list_documents(region, doc_type)}


@router.get("/documents/{doc_id}")
def get_document(doc_id: str):
    d = _lazy().get_document(doc_id)
    if not d:
        raise HTTPException(404, "Document not found")
    return d


@router.post("/deployments")
def create_deployment(req: DeploymentBody):
    d = _lazy().create_deployment(req.region, req.version,
                                  req.environment, req.endpoint)
    return asdict(d)


@router.get("/deployments")
def list_deployments(region: str | None = None):
    return {"deployments": _lazy().list_deployments(region)}


@router.get("/deployments/{deployment_id}")
def get_deployment(deployment_id: str):
    d = _lazy().get_deployment(deployment_id)
    if not d:
        raise HTTPException(404, "Deployment not found")
    return d


@router.post("/deployments/{deployment_id}/activate")
def activate_deployment(deployment_id: str):
    d = _lazy().activate_deployment(deployment_id)
    if not d:
        raise HTTPException(404, "Deployment not found")
    return asdict(d)
