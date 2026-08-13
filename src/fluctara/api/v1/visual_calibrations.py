# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Visual calibration API
"""Authenticated custody routes for instrument-derived display profiles."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from fluctara.api.v1.deps import get_current_user_id
from fluctara.contracts.visual_dose import VisualCalibrationInput, VisualCalibrationProfile
from fluctara.db.deps import Session, get_db
from fluctara.devices.capability import CapabilityDiscoveryService, CapabilityNotFoundError
from fluctara.devices.visual_dose import (
    VisualCalibrationConflictError,
    VisualCalibrationNotFoundError,
    VisualCalibrationService,
)
from fluctara.qualification.registry import QualificationNotFoundError, QualificationRegistry

router = APIRouter(prefix="/api/v1/capabilities", tags=["capabilities"])

UserId = Annotated[str, Depends(get_current_user_id)]


def _service(db: Session = Depends(get_db)) -> VisualCalibrationService:
    return VisualCalibrationService(db)


Store = Annotated[VisualCalibrationService, Depends(_service)]


@router.post("/visual-calibrations", response_model=VisualCalibrationProfile)
def record_visual_calibration(
    request: VisualCalibrationInput,
    user_id: UserId,
    service: Store,
    db: Session = Depends(get_db),
) -> VisualCalibrationProfile:
    """Append instrument metrology for one exact qualified display tuple."""

    try:
        capability = CapabilityDiscoveryService(db).get_descriptor(user_id, request.display_id)
        qualification = QualificationRegistry(db).get_claim(user_id, request.qualification_id)
        return service.record(user_id, request, capability, qualification)
    except (CapabilityNotFoundError, QualificationNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except VisualCalibrationConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.get("/visual-calibrations", response_model=list[VisualCalibrationProfile])
def list_visual_calibrations(
    user_id: UserId,
    service: Store,
) -> list[VisualCalibrationProfile]:
    """List current instrument-derived display profiles owned by the account."""

    return list(service.list_profiles(user_id))


@router.get(
    "/visual-calibrations/{profile_id}",
    response_model=VisualCalibrationProfile,
)
def get_visual_calibration(
    profile_id: str,
    user_id: UserId,
    service: Store,
) -> VisualCalibrationProfile:
    """Read one current owner-scoped display profile."""

    try:
        return service.get_profile(user_id, profile_id)
    except VisualCalibrationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
