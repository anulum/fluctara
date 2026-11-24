# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Globalexp
"""REST endpoints for global expansion.

Regions, compliance, residency, partners, docs, deployments. Operational records
(residency policies, partners, documents, deployments) are persisted through the
ORM ``GenericStore`` behind a request-scoped :class:`GlobalExpansionSuite`, so a
process restart no longer discards them; the region and compliance-framework
catalogues are static metadata.

**Authorisation (lead first):**
- The region and compliance-framework catalogues are static reference metadata
  (which frameworks apply where) and stay readable by any authenticated
  caller.
- The operational records — residency policies, regional partners, regulatory
  documents and deployment records — are tenant-global OPERATOR configuration
  shared across all callers (``GenericStore.user_id`` is ``None``), not
  per-user resources. Reading or mutating them is an operator action, so each
  carries a ``require_operator`` dependency: an authenticated non-operator
  caller is refused with ``403`` (anonymous is ``401`` at the middleware).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from typing import Any, TypeVar

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import require_operator
from fluctara.db.deps import get_db
from fluctara.globalexp.suite import GlobalExpansionSuite, GlobalExpansionValidationError

router = APIRouter(prefix="/api/v1/globalexp", tags=["globalexp"])
_T = TypeVar("_T")


def _suite(db: Session = Depends(get_db)) -> GlobalExpansionSuite:
    """Resolve a request-scoped global-expansion suite bound to the DB session."""
    return GlobalExpansionSuite(db=db)


def _guard(call: Callable[[], _T]) -> _T:
    """Run a domain operation and translate authorised validation refusals to HTTP 400."""
    try:
        return call()
    except GlobalExpansionValidationError as exc:
        raise HTTPException(400, exc.detail) from exc


class ResidencyPolicyBody(BaseModel):
    """Request payload for creating a regional data-residency policy."""

    region: str
    tier: str = "local"
    storage_location: str = ""
    replication_allowed: bool = False
    allowed_transfer_regions: list[str] = Field(default_factory=list)


class PartnerBody(BaseModel):
    """Request payload for registering a regional partner organisation."""

    region: str
    name: str
    contact_email: str = ""
    certified: bool = False
    services: list[str] = Field(default_factory=list)


class DocumentBody(BaseModel):
    """Request payload for storing a regional regulatory document record."""

    region: str
    doc_type: str
    title: str
    version: str = "1.0"
    content_hash: str = ""
    effective_date: str = ""


class DeploymentBody(BaseModel):
    """Request payload for creating a pending regional deployment record."""

    region: str
    version: str
    environment: str = "production"
    endpoint: str = ""


@router.get("/regions")
def list_regions(suite: GlobalExpansionSuite = Depends(_suite)) -> Any:
    """Return the static catalogue of supported global-expansion regions."""
    return {"regions": suite.list_regions()}


@router.get("/regions/{region}")
def get_region(region: str, suite: GlobalExpansionSuite = Depends(_suite)) -> Any:
    """Return static configuration metadata for a single supported region."""
    r = suite.get_region(region)
    if not r:
        raise HTTPException(404, "Region not found")
    return r


@router.get("/regions/{region}/frameworks")
def region_frameworks(region: str, suite: GlobalExpansionSuite = Depends(_suite)) -> Any:
    """Return compliance frameworks applicable to a known region."""
    if suite.get_region(region) is None:
        raise HTTPException(404, "Region not found")
    return {"frameworks": suite.get_region_frameworks(region)}


@router.get("/frameworks")
def list_frameworks(suite: GlobalExpansionSuite = Depends(_suite)) -> Any:
    """Return the static catalogue of supported compliance frameworks."""
    return {"frameworks": suite.list_frameworks()}


@router.get("/frameworks/{framework}")
def get_framework(framework: str, suite: GlobalExpansionSuite = Depends(_suite)) -> Any:
    """Return static metadata and requirements for a single compliance framework."""
    f = suite.get_framework(framework)
    if not f:
        raise HTTPException(404, "Framework not found")
    return f


@router.post("/residency")
def create_residency_policy(
    req: ResidencyPolicyBody,
    suite: GlobalExpansionSuite = Depends(_suite),
    _operator: str = Depends(require_operator),
) -> Any:
    """Create and persist a regional data-residency policy (operator-only)."""
    p = _guard(
        lambda: suite.create_residency_policy(
            req.region,
            req.tier,
            req.storage_location,
            req.replication_allowed,
            req.allowed_transfer_regions,
        )
    )
    return asdict(p)


@router.get("/residency")
def list_residency_policies(
    region: str | None = None,
    suite: GlobalExpansionSuite = Depends(_suite),
    _operator: str = Depends(require_operator),
) -> Any:
    """List persisted data-residency policies, optionally filtered by region (operator-only)."""
    return {"policies": _guard(lambda: suite.list_residency_policies(region))}


@router.get("/residency/{policy_id}")
def get_residency_policy(
    policy_id: str,
    suite: GlobalExpansionSuite = Depends(_suite),
    _operator: str = Depends(require_operator),
) -> Any:
    """Return a single persisted data-residency policy by identifier (operator-only)."""
    p = suite.get_residency_policy(policy_id)
    if not p:
        raise HTTPException(404, "Policy not found")
    return p


@router.post("/partners")
def add_partner(
    req: PartnerBody,
    suite: GlobalExpansionSuite = Depends(_suite),
    _operator: str = Depends(require_operator),
) -> Any:
    """Register and persist a regional partner organisation (operator-only)."""
    p = _guard(
        lambda: suite.add_partner(
            req.region,
            req.name,
            req.contact_email,
            req.certified,
            req.services,
        )
    )
    return asdict(p)


@router.get("/partners")
def list_partners(
    region: str | None = None,
    suite: GlobalExpansionSuite = Depends(_suite),
    _operator: str = Depends(require_operator),
) -> Any:
    """List persisted regional partners, optionally filtered by region (operator-only)."""
    return {"partners": _guard(lambda: suite.list_partners(region))}


@router.get("/partners/{partner_id}")
def get_partner(
    partner_id: str,
    suite: GlobalExpansionSuite = Depends(_suite),
    _operator: str = Depends(require_operator),
) -> Any:
    """Return a single persisted regional partner by identifier (operator-only)."""
    p = suite.get_partner(partner_id)
    if not p:
        raise HTTPException(404, "Partner not found")
    return p


@router.post("/partners/{partner_id}/certify")
def certify_partner(
    partner_id: str,
    suite: GlobalExpansionSuite = Depends(_suite),
    _operator: str = Depends(require_operator),
) -> Any:
    """Mark a regional partner as certified, preserving its original date (operator-only)."""
    p = suite.certify_partner(partner_id)
    if not p:
        raise HTTPException(404, "Partner not found")
    return asdict(p)


@router.post("/documents")
def create_document(
    req: DocumentBody,
    suite: GlobalExpansionSuite = Depends(_suite),
    _operator: str = Depends(require_operator),
) -> Any:
    """Create and persist a regional regulatory document record (operator-only)."""
    d = _guard(
        lambda: suite.create_document(
            req.region,
            req.doc_type,
            req.title,
            req.version,
            req.content_hash,
            req.effective_date,
        )
    )
    return asdict(d)


@router.get("/documents")
def list_documents(
    region: str | None = None,
    doc_type: str | None = None,
    suite: GlobalExpansionSuite = Depends(_suite),
    _operator: str = Depends(require_operator),
) -> Any:
    """List persisted regulatory documents with optional region and type filters (operator-only)."""
    return {"documents": _guard(lambda: suite.list_documents(region, doc_type))}


@router.get("/documents/{doc_id}")
def get_document(
    doc_id: str,
    suite: GlobalExpansionSuite = Depends(_suite),
    _operator: str = Depends(require_operator),
) -> Any:
    """Return a single persisted regulatory document by identifier (operator-only)."""
    d = suite.get_document(doc_id)
    if not d:
        raise HTTPException(404, "Document not found")
    return d


@router.post("/deployments")
def create_deployment(
    req: DeploymentBody,
    suite: GlobalExpansionSuite = Depends(_suite),
    _operator: str = Depends(require_operator),
) -> Any:
    """Create and persist a pending regional deployment record (operator-only)."""
    d = _guard(
        lambda: suite.create_deployment(req.region, req.version, req.environment, req.endpoint)
    )
    return asdict(d)


@router.get("/deployments")
def list_deployments(
    region: str | None = None,
    suite: GlobalExpansionSuite = Depends(_suite),
    _operator: str = Depends(require_operator),
) -> Any:
    """List persisted regional deployments, optionally filtered by region (operator-only)."""
    return {"deployments": _guard(lambda: suite.list_deployments(region))}


@router.get("/deployments/{deployment_id}")
def get_deployment(
    deployment_id: str,
    suite: GlobalExpansionSuite = Depends(_suite),
    _operator: str = Depends(require_operator),
) -> Any:
    """Return a single persisted regional deployment by identifier (operator-only)."""
    d = suite.get_deployment(deployment_id)
    if not d:
        raise HTTPException(404, "Deployment not found")
    return d


@router.post("/deployments/{deployment_id}/activate")
def activate_deployment(
    deployment_id: str,
    suite: GlobalExpansionSuite = Depends(_suite),
    _operator: str = Depends(require_operator),
) -> Any:
    """Activate a regional deployment while preserving its original timestamp (operator-only)."""
    d = suite.activate_deployment(deployment_id)
    if not d:
        raise HTTPException(404, "Deployment not found")
    return asdict(d)
