# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Versioned service integration contracts
"""Tenant-owned service keys and a read-only, version-negotiated contract boundary.

No connector, customer data, clinical operation or remote command is exposed by
this router. The service-only resolver authenticates its own header because the
account middleware exempts that exact POST path; management routes do not.
"""

from __future__ import annotations

from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.platform.service_keys import (
    CONTRACT_READ_SCOPE,
    ServiceKeyRefusal,
    authorise_service_key,
    issue_service_key,
    list_service_keys,
    revoke_service_key,
)
from fluctara.refusals import refusal_detail

router = APIRouter(prefix="/api/v1/integration-contracts", tags=["integration-contracts"])
_PROVIDER_VERSIONS = ("1", "2")
_RESOLVE_PATH = "/api/v1/integration-contracts/resolve"


class IssueServiceKeyRequest(BaseModel):
    """Owner-selected non-clinical contract access and bounded request rate."""

    label: str = Field(min_length=1, max_length=80)
    scopes: list[str] = Field(default_factory=lambda: [CONTRACT_READ_SCOPE], max_length=1)
    rate_limit_per_minute: int = Field(default=60, ge=1, le=120)


class ResolveContractRequest(BaseModel):
    """Versions a consumer understands and the tenant/capability it asks about."""

    tenant_id: str = Field(min_length=1, max_length=64)
    consumer_versions: list[str] = Field(min_length=1, max_length=8)
    required_capability: str = Field(default=CONTRACT_READ_SCOPE, min_length=1, max_length=128)


def _raise_refusal(exc: ServiceKeyRefusal) -> NoReturn:
    """Turn an expected authority refusal into an explicit HTTP result."""
    headers = {"Retry-After": "60"} if exc.status_code == 429 else None
    raise HTTPException(exc.status_code, exc.detail, headers=headers) from exc


@router.post("/tenants/{tenant_id}/keys", status_code=201)
def create_service_key(
    tenant_id: str,
    body: IssueServiceKeyRequest,
    owner_id: Annotated[str, Depends(get_current_user_id)],
    db: Annotated[Session, Depends(get_db)],
) -> JSONResponse:
    """Issue one key to the tenant's current owner and return its secret once."""
    try:
        issued = issue_service_key(
            db,
            tenant_id=tenant_id,
            owner_id=owner_id,
            label=body.label,
            scopes=body.scopes,
            rate_limit_per_minute=body.rate_limit_per_minute,
        )
    except ServiceKeyRefusal as exc:
        _raise_refusal(exc)
    except ValueError as exc:
        raise HTTPException(422, refusal_detail(exc, "Invalid service-key request")) from exc
    return JSONResponse(issued, status_code=201, headers={"Cache-Control": "no-store"})


@router.get("/tenants/{tenant_id}/keys")
def get_service_keys(
    tenant_id: str,
    owner_id: Annotated[str, Depends(get_current_user_id)],
    db: Annotated[Session, Depends(get_db)],
    before: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> dict[str, object]:
    """Page key metadata for the tenant owner, never key material."""
    try:
        keys, next_cursor = list_service_keys(
            db, tenant_id=tenant_id, owner_id=owner_id, before=before, limit=limit
        )
        return {"keys": keys, "next_cursor": next_cursor}
    except ServiceKeyRefusal as exc:
        _raise_refusal(exc)


@router.post("/tenants/{tenant_id}/keys/{key_id}/revoke")
def withdraw_service_key(
    tenant_id: str,
    key_id: str,
    owner_id: Annotated[str, Depends(get_current_user_id)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    """Revoke a tenant key; repeated owner calls return the same withdrawn state."""
    try:
        return revoke_service_key(db, tenant_id=tenant_id, owner_id=owner_id, key_id=key_id)
    except ServiceKeyRefusal as exc:
        _raise_refusal(exc)


@router.post("/resolve")
def resolve_integration_contract(
    body: ResolveContractRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    """Negotiate a read-only schema for a verified service principal.

    A service key permits only this contract-discovery operation. An unknown
    capability is explicitly unavailable, not an invitation to call a stub
    connector. Account cookies and bearer JWTs are not accepted here.
    """
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("ServiceKey "):
        raise HTTPException(401, "Service credential required")
    try:
        principal = authorise_service_key(
            db, raw_key=authorization[len("ServiceKey ") :], tenant_id=body.tenant_id
        )
    except ServiceKeyRefusal as exc:
        _raise_refusal(exc)
    common = [version for version in _PROVIDER_VERSIONS if version in body.consumer_versions]
    if not common:
        raise HTTPException(406, "No compatible integration contract version")
    version = common[-1]
    available = body.required_capability == CONTRACT_READ_SCOPE
    contract: dict[str, object] = {
        "schema": f"fluctara.integration-contract.v{version}",
        "negotiated_version": version,
        "provider_versions": list(_PROVIDER_VERSIONS),
        "tenant_id": principal.tenant_id,
        "service_key_id": principal.key_id,
        "capability": body.required_capability,
        "state": "available" if available else "unavailable",
        "operations": [f"POST {_RESOLVE_PATH}"] if available else [],
        "rate_limit_per_minute": principal.rate_limit_per_minute,
        "data_ownership": "tenant_scoped_contract_metadata_only",
        "qualification": "not_clinically_qualified",
        "external_connector_state": "unavailable",
    }
    if version == "2":
        contract["scope"] = CONTRACT_READ_SCOPE
        contract["deprecation"] = "v1_supported_no_retirement_date"
    return contract
