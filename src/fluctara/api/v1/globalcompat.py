# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Global Expansion Standalone Compatibility (Batch E Phase 3)
"""Standalone-compatible /api/v3/global/* routes (Phase 54).

Mirrors the contract surface of CCW Standalone `add_phase54_endpoints.py`
— regions, compliance frameworks, residency policies, regional
partners, regulatory documents, and per-region deployment records.

**Authorisation (lead first):**
- Records here are tenant-global OPERATOR configuration — regions,
  compliance requirements and evidence, residency policies, regional
  partners, regulatory documents and deployment records — shared across
  all callers, NOT per-user resources. Reading or mutating them is an
  operator action, so the whole router is gated by ``require_operator``:
  an anonymous request is ``401`` (this prefix is not in
  ``EXEMPT_PREFIXES``) and an authenticated non-operator caller is
  ``403``. The per-handler ``Depends(get_current_user_id)`` on each route
  remains for the operator's user_id and to keep the auth requirement
  explicit in the public OpenAPI schema.

**Caveats (lead first):**
- Closed-form stub only — there is NO real region orchestration, NO
  cloud provider integration, NO real compliance audit trail, NO real
  partner contract storage. State lives in module-level dicts guarded
  by `threading.RLock` and resets on restart.
- "Compliance check" returns a deterministic snapshot of stored
  requirements; it does NOT call any compliance scanner.
- Tests cover validation and record changes, without evaluating legal compliance.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.ops.service_health import service_health

#: What a compliance answer here rests on; no scanner and no auditor is involved.
COMPLIANCE_BASIS = (
    "operator-recorded requirements and the evidence an operator attached to them; "
    "nothing here audits the deployment or certifies a framework"
)

router = APIRouter(
    prefix="/api/v3/global",
    tags=["global-expansion"],
    dependencies=[Depends(require_operator)],
)


# -----------------------------------------------------------------------------
# Enums — match standalone phase54_global_expansion.py
# -----------------------------------------------------------------------------


class Region(StrEnum):
    """Deployment region codes accepted when registering an operator record."""

    NA_EAST = "na-east"
    NA_WEST = "na-west"
    EU_WEST = "eu-west"
    EU_CENTRAL = "eu-central"
    EU_NORTH = "eu-north"
    UK = "uk"
    ASIA_EAST = "asia-east"
    ASIA_SOUTH = "asia-south"
    ASIA_SOUTHEAST = "asia-southeast"
    OCEANIA = "oceania"
    LATAM = "latam"
    MIDDLE_EAST = "middle-east"


class ComplianceFramework(StrEnum):
    """Framework labels for requirements and partner declarations."""

    GDPR = "gdpr"
    HIPAA = "hipaa"
    PIPEDA = "pipeda"
    LGPD = "lgpd"
    PIPA = "pipa"
    PDPA = "pdpa"


class ResidencyTier(StrEnum):
    """Geographic scope recorded on a residency policy."""

    LOCAL = "local"
    REGIONAL = "regional"
    GLOBAL = "global"


class DocumentType(StrEnum):
    """Categories available for storing and filtering regional documents."""

    DPA = "dpa"
    CONSENT_FORM = "consent_form"
    BAA = "baa"
    PRIVACY_NOTICE = "privacy_notice"
    TERMS = "terms"


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
_regions: dict[str, dict[str, Any]] = {}
_compliance: dict[str, dict[str, Any]] = {}
_residency: dict[str, dict[str, Any]] = {}
_partners: dict[str, dict[str, Any]] = {}
_documents: dict[str, dict[str, Any]] = {}
_deployments: dict[str, dict[str, Any]] = {}


def _now_iso() -> str:
    """Timestamp an operator record in UTC using ISO 8601."""
    return datetime.now(UTC).isoformat()


def _parse_enum(value: str, enum_cls: type[StrEnum], field_name: str) -> Any:
    """Resolve a supported label or report the invalid field as a bad request."""
    try:
        return enum_cls(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid {field_name}: {value}") from exc


def _require_region(region_id: str) -> dict[str, Any]:
    """Look up a region while holding the registry lock or return a 404."""
    region = _regions.get(region_id)
    if region is None:
        raise HTTPException(404, "Region not found")
    return region


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


_RegionName = Annotated[str, Field(min_length=1, max_length=200)]


class RegisterRegionRequest(BaseModel):
    """Register an active region with language, currency, time zone and feature defaults."""

    region: str
    display_name: _RegionName
    default_language: str = "en"
    default_currency: str = "USD"
    default_timezone: str = "UTC"
    supported_languages: list[str] = Field(default_factory=lambda: ["en"])
    feature_flags: dict[str, bool] = Field(default_factory=dict)


class UpdateRegionRequest(BaseModel):
    """Change selected settings. Omitted and null fields keep their current values."""

    display_name: _RegionName | None = None
    default_language: str | None = None
    default_currency: str | None = None
    default_timezone: str | None = None
    active: bool | None = None
    feature_flags: dict[str, bool] | None = None


class AddComplianceRequest(BaseModel):
    """Record a regional requirement, mandatory unless the operator opts out."""

    region_id: str
    framework: str
    description: str = Field(..., min_length=1)
    mandatory: bool = True


class SatisfyComplianceRequest(BaseModel):
    """Attach the operator's evidence text without independently checking it."""

    evidence: str = ""


class SetResidencyRequest(BaseModel):
    """Record intended storage, retention and transfer settings without moving data."""

    region_id: str
    tier: str
    storage_location: str = Field(..., min_length=1)
    retention_days: int = Field(365, ge=1)
    encryption_required: bool = True
    cross_border_allowed: bool = False
    allowed_destinations: list[str] = Field(default_factory=list)


class RegisterPartnerRequest(BaseModel):
    """Add a partner contact to an existing region pending operator certification."""

    region_id: str
    name: str = Field(..., min_length=1, max_length=200)
    contact_email: str = Field(..., min_length=3)
    partner_type: str = "distributor"


class CertifyPartnerRequest(BaseModel):
    """Replace the partner's declared frameworks with the supplied list."""

    frameworks: list[str] = Field(default_factory=list)


class CreateDocumentRequest(BaseModel):
    """Store the text, version and locale of a regional document in this process."""

    region_id: str
    doc_type: str
    title: str = Field(..., min_length=1)
    content: str = Field(..., min_length=1)
    version: str = "1.0"
    locale: str = "en"


class CreateDeploymentRequest(BaseModel):
    """Record an endpoint and its reported settings without deploying infrastructure."""

    region_id: str
    environment: str = "production"
    endpoint_url: str = ""
    cdn_enabled: bool = False
    waf_enabled: bool = False


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


@router.get("/status")
def expansion_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return aggregate counts and supported enums for the global-expansion surface."""
    with _LOCK:
        return {
            "service": "global-expansion",
            **service_health(),
            "total_regions": len(_regions),
            "active_regions": sum(1 for r in _regions.values() if r["active"]),
            "total_compliance_requirements": len(_compliance),
            "total_residency_policies": len(_residency),
            "total_partners": len(_partners),
            "total_documents": len(_documents),
            "total_deployments": len(_deployments),
            "supported_regions": [r.value for r in Region],
            "supported_frameworks": [f.value for f in ComplianceFramework],
        }


# -----------------------------------------------------------------------------
# Regions
# -----------------------------------------------------------------------------


@router.post("/regions")
def register_region(
    request: RegisterRegionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Register a deployment region and return the stored record."""
    region_enum = _parse_enum(request.region, Region, "region")
    region_id = f"reg_{uuid.uuid4().hex[:12]}"
    record = {
        "id": region_id,
        "region": region_enum.value,
        "display_name": request.display_name,
        "default_language": request.default_language,
        "default_currency": request.default_currency,
        "default_timezone": request.default_timezone,
        "supported_languages": list(request.supported_languages),
        "feature_flags": dict(request.feature_flags),
        "active": True,
        "created_at": _now_iso(),
    }
    with _LOCK:
        _regions[region_id] = record
    return dict(record)


@router.get("/regions")
def list_regions(
    active_only: bool = Query(False),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List registered regions, optionally only the active ones."""
    with _LOCK:
        items = [dict(r) for r in _regions.values() if not active_only or r["active"]]
    return {"regions": items, "count": len(items)}


@router.get("/regions/{region_id}")
def get_region(region_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return one region record or 404."""
    with _LOCK:
        return dict(_require_region(region_id))


@router.put("/regions/{region_id}")
def update_region(
    region_id: str,
    request: UpdateRegionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Apply non-null settings. A supplied feature map replaces the previous map."""
    updates = request.model_dump(exclude_none=True)
    with _LOCK:
        region = _require_region(region_id)
        region.update(updates)
    return {"region_id": region_id, "updated": True}


# -----------------------------------------------------------------------------
# Compliance
# -----------------------------------------------------------------------------


@router.post("/compliance")
def add_compliance(
    request: AddComplianceRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Attach a compliance requirement to a region."""
    framework = _parse_enum(request.framework, ComplianceFramework, "framework")
    with _LOCK:
        _require_region(request.region_id)
        req_id = f"cmp_{uuid.uuid4().hex[:12]}"
        record = {
            "id": req_id,
            "region_id": request.region_id,
            "framework": framework.value,
            "description": request.description,
            "mandatory": request.mandatory,
            "satisfied": False,
            "evidence": "",
            "created_at": _now_iso(),
        }
        _compliance[req_id] = record
    return dict(record)


@router.get("/compliance")
def list_compliance(
    region_id: str | None = Query(None),
    framework: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List compliance requirements, filterable by region and framework."""
    fw = _parse_enum(framework, ComplianceFramework, "framework").value if framework else None
    with _LOCK:
        items = [
            dict(c)
            for c in _compliance.values()
            if (region_id is None or c["region_id"] == region_id)
            and (fw is None or c["framework"] == fw)
        ]
    return {"requirements": items, "count": len(items)}


@router.post("/compliance/{req_id}/satisfy")
def satisfy_compliance(
    req_id: str,
    request: SatisfyComplianceRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Mark a requirement satisfied and store its evidence."""
    with _LOCK:
        req = _compliance.get(req_id)
        if req is None:
            raise HTTPException(404, "Requirement not found")
        req["satisfied"] = True
        req["evidence"] = request.evidence
        req["satisfied_at"] = _now_iso()
    return {"requirement_id": req_id, "satisfied": True}


@router.get("/compliance/{region_id}/check")
def check_compliance(region_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Summarise the recorded requirements of a region and the mandatory ones still open.

    The answer covers only what an operator recorded here and marked satisfied; nothing audits
    the deployment. A region with no recorded requirement is answered as unknown, never as
    compliant.
    """
    with _LOCK:
        items = [c for c in _compliance.values() if c["region_id"] == region_id]
        total = len(items)
        satisfied = sum(1 for c in items if c["satisfied"])
        mandatory_unsatisfied = [c["id"] for c in items if c["mandatory"] and not c["satisfied"]]
    return {
        "region_id": region_id,
        "basis": COMPLIANCE_BASIS,
        "total_requirements": total,
        "satisfied": satisfied,
        "satisfied_percent": round(satisfied / total * 100.0, 2) if total else None,
        "mandatory_unsatisfied": mandatory_unsatisfied,
        "mandatory_requirements_met": (not mandatory_unsatisfied) if total else None,
    }


# -----------------------------------------------------------------------------
# Residency
# -----------------------------------------------------------------------------


@router.post("/residency")
def set_residency(
    request: SetResidencyRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a data-residency policy for a region."""
    tier = _parse_enum(request.tier, ResidencyTier, "tier")
    with _LOCK:
        _require_region(request.region_id)
        policy_id = f"res_{uuid.uuid4().hex[:12]}"
        record = {
            "id": policy_id,
            "region_id": request.region_id,
            "tier": tier.value,
            "storage_location": request.storage_location,
            "retention_days": request.retention_days,
            "encryption_required": request.encryption_required,
            "cross_border_allowed": request.cross_border_allowed,
            "allowed_destinations": list(request.allowed_destinations),
            "created_at": _now_iso(),
        }
        _residency[policy_id] = record
    return dict(record)


@router.get("/residency")
def list_residency(
    region_id: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List residency policies, filterable by region."""
    with _LOCK:
        items = [
            dict(p) for p in _residency.values() if region_id is None or p["region_id"] == region_id
        ]
    return {"policies": items, "count": len(items)}


# -----------------------------------------------------------------------------
# Partners
# -----------------------------------------------------------------------------


@router.post("/partners/regional")
def register_partner(
    request: RegisterPartnerRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Register a regional partner (uncertified until certified)."""
    with _LOCK:
        _require_region(request.region_id)
        partner_id = f"prt_{uuid.uuid4().hex[:12]}"
        record = {
            "id": partner_id,
            "region_id": request.region_id,
            "name": request.name,
            "contact_email": request.contact_email,
            "partner_type": request.partner_type,
            "certified": False,
            "certification_date": None,
            "compliance_frameworks": [],
            "created_at": _now_iso(),
        }
        _partners[partner_id] = record
    return dict(record)


@router.get("/partners/regional")
def list_partners(
    region_id: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List regional partners, filterable by region."""
    with _LOCK:
        items = [
            dict(p) for p in _partners.values() if region_id is None or p["region_id"] == region_id
        ]
    return {"partners": items, "count": len(items)}


@router.post("/partners/{partner_id}/certify")
def certify_partner(
    partner_id: str,
    request: CertifyPartnerRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record that an operator certified a partner against the named frameworks.

    The record says who declared it and when; nothing here verifies a certificate.
    """
    # Validate framework names
    frameworks = [
        _parse_enum(f, ComplianceFramework, "framework").value for f in request.frameworks
    ]
    with _LOCK:
        partner = _partners.get(partner_id)
        if partner is None:
            raise HTTPException(404, "Partner not found")
        partner["certified"] = True
        partner["certification_date"] = _now_iso()
        partner["certified_by"] = user_id
        partner["compliance_frameworks"] = frameworks
    return {"partner_id": partner_id, "certified": True, "certified_by": user_id}


# -----------------------------------------------------------------------------
# Documents
# -----------------------------------------------------------------------------


@router.post("/documents")
def create_document(
    request: CreateDocumentRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Store a localised regulatory document for a region."""
    doc_type = _parse_enum(request.doc_type, DocumentType, "doc_type")
    with _LOCK:
        _require_region(request.region_id)
        doc_id = f"doc_{uuid.uuid4().hex[:12]}"
        record = {
            "id": doc_id,
            "region_id": request.region_id,
            "doc_type": doc_type.value,
            "title": request.title,
            "content": request.content,
            "version": request.version,
            "locale": request.locale,
            "created_at": _now_iso(),
        }
        _documents[doc_id] = record
    return dict(record)


@router.get("/documents")
def list_documents(
    region_id: str | None = Query(None),
    doc_type: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List regulatory documents, filterable by region and type."""
    dt = _parse_enum(doc_type, DocumentType, "doc_type").value if doc_type else None
    with _LOCK:
        items = [
            dict(d)
            for d in _documents.values()
            if (region_id is None or d["region_id"] == region_id)
            and (dt is None or d["doc_type"] == dt)
        ]
    return {"documents": items, "count": len(items)}


@router.get("/documents/{doc_id}")
def get_document(doc_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return one regulatory document or 404."""
    with _LOCK:
        doc = _documents.get(doc_id)
    if doc is None:
        raise HTTPException(404, "Document not found")
    return dict(doc)


# -----------------------------------------------------------------------------
# Deployments
# -----------------------------------------------------------------------------


@router.post("/deployments")
def create_deployment(
    request: CreateDeploymentRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record a per-region deployment (endpoint, CDN/WAF flags)."""
    with _LOCK:
        _require_region(request.region_id)
        dep_id = f"dep_{uuid.uuid4().hex[:12]}"
        record = {
            "id": dep_id,
            "region_id": request.region_id,
            "environment": request.environment,
            "endpoint_url": request.endpoint_url,
            "cdn_enabled": request.cdn_enabled,
            "waf_enabled": request.waf_enabled,
            "status": "active",
            "created_at": _now_iso(),
        }
        _deployments[dep_id] = record
    return dict(record)


@router.get("/deployments")
def list_deployments(
    region_id: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List deployment records, filterable by region."""
    with _LOCK:
        items = [
            dict(d)
            for d in _deployments.values()
            if region_id is None or d["region_id"] == region_id
        ]
    return {"deployments": items, "count": len(items)}
