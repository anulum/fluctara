# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol Package API
"""Authenticated pure protocol-package compilation and migration routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.protocol_packages_myography import router as myography_router
from fluctara.contracts.protocol_package import (
    LegacyProtocolPackageV0,
    ProtocolCompilationRequest,
    ProtocolCompilationResult,
    ProtocolPackageV1,
    migrate_protocol_package_v0,
    rollback_protocol_package_v1,
)
from fluctara.protocol_compiler import (
    ProtocolCompilationError,
    compile_protocol_package,
)

router = APIRouter(prefix="/api/v1/protocol-packages", tags=["protocol-packages"])
UserId = Annotated[str, Depends(get_current_user_id)]


@router.post("/compile", response_model=ProtocolCompilationResult)
def compile_package(
    request: ProtocolCompilationRequest,
    user_id: UserId,
) -> ProtocolCompilationResult:
    """Compile one complete request without persistence or physical output."""

    del user_id
    try:
        return compile_protocol_package(request)
    except ProtocolCompilationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("/migrate/v0-to-v1", response_model=ProtocolPackageV1)
def migrate_package(
    package: LegacyProtocolPackageV0,
    user_id: UserId,
) -> ProtocolPackageV1:
    """Content-address one validated unsigned legacy package."""

    del user_id
    return migrate_protocol_package_v0(package)


@router.post("/rollback/v1-to-v0", response_model=LegacyProtocolPackageV0)
def rollback_package(
    package: ProtocolPackageV1,
    user_id: UserId,
) -> LegacyProtocolPackageV0:
    """Project v1 to its semantically equivalent unsigned legacy body."""

    del user_id
    return rollback_protocol_package_v1(package)


router.include_router(myography_router)
