# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal calibration passport routes
"""Authenticated routes for the account's own calibration passport.

``GET /api/v1/calibration/passport`` returns the current revision (or ``null``);
``POST`` appends a complete new revision against the revision the client read and
needs an active ``PUR-PERSONALISE`` choice; ``DELETE`` removes the passport. Reading
and deleting one's own passport need no choice. Measured provenance
(``measured_eeg``, ``measured_hrv_sweep``) is written only by the server; a client
may carry such a component forward unchanged.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import get_rights_store, require_processing_allowed
from fluctara.contracts.calibration_passport import (
    CalibrationPassport,
    CalibrationPassportInput,
    CalibrationPassportView,
    IafComponent,
    IafProvenance,
)
from fluctara.db.deps import Session, get_db
from fluctara.devices.visual_dose import VisualCalibrationNotFoundError, VisualCalibrationService
from fluctara.personalization.calibration_passport import (
    CalibrationPassportConflictError,
    CalibrationPassportService,
    CalibrationReferenceNotFoundError,
)
from fluctara.privacy.registry import ProcessingAction
from fluctara.privacy.rights import RightsJobStore
from fluctara.privacy.score_retention import score_write

router = APIRouter(prefix="/api/v1/calibration", tags=["calibration"])

UserId = Annotated[str, Depends(get_current_user_id)]


def _service(db: Session = Depends(get_db)) -> CalibrationPassportService:
    return CalibrationPassportService(db)


Store = Annotated[CalibrationPassportService, Depends(_service)]
RightsStore = Annotated[RightsJobStore, Depends(get_rights_store)]


@router.get("/passport", response_model=CalibrationPassportView)
def read_calibration_passport(user_id: UserId, service: Store) -> CalibrationPassportView:
    """Return the caller's current calibration passport, or ``null`` before the first."""

    return CalibrationPassportView(passport=service.current(user_id))


@router.post("/passport", response_model=CalibrationPassport)
def record_calibration_passport(
    request: CalibrationPassportInput,
    user_id: UserId,
    service: Store,
    rights: RightsStore,
    db: Session = Depends(get_db),
) -> CalibrationPassport:
    """Append a complete passport revision for the caller (needs ``PUR-PERSONALISE``)."""

    require_processing_allowed(user_id, "PUR-PERSONALISE", ProcessingAction.COLLECT, rights)
    displays = VisualCalibrationService(db)

    def owns_display(profile_id: str) -> bool:
        try:
            displays.get_profile(user_id, profile_id)
        except VisualCalibrationNotFoundError:
            return False
        return True

    try:
        with score_write(user_id, request.components.iaf is not None):
            return service.record(user_id, request, display_profile_exists=owns_display)
    except CalibrationReferenceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except CalibrationPassportConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.delete("/passport")
def delete_calibration_passport(user_id: UserId, service: Store) -> dict[str, bool]:
    """Delete the caller's passport; ``deleted`` is ``False`` when there was none."""

    return {"deleted": service.delete(user_id)}


class EegIafRequest(BaseModel):
    """One eyes-closed resting EEG channel for an alpha-frequency measurement."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    signal: list[float] = Field(min_length=512, max_length=262_144)
    sample_rate: float = Field(ge=64.0, le=2048.0)


def _signal_record_id(request: EegIafRequest) -> str:
    """Content address of the analysed recording, kept as the component's source."""

    import numpy as np

    digest = hashlib.sha256(repr(request.sample_rate).encode())
    digest.update(np.asarray(request.signal, dtype="<f8").tobytes())
    return f"eeg.sha256:{digest.hexdigest()}"


@router.post("/passport/iaf-from-eeg", response_model=CalibrationPassport)
def measure_iaf_from_eeg(
    request: EegIafRequest,
    user_id: UserId,
    service: Store,
    rights: RightsStore,
) -> CalibrationPassport:
    """Measure the alpha frequency from the caller's EEG and record it as ``measured_eeg``.

    Needs ``PUR-BIOMETRIC`` (the recording is biometric) and ``PUR-PERSONALISE``. The
    peak must rise above the 1/f background (``fluctara.protocols.iaf``); otherwise
    nothing is written and the answer is ``422``. The detector's prominence score is
    not stored as a confidence.
    """

    import numpy as np

    from fluctara.protocols.iaf import detect_iaf_from_eeg

    require_processing_allowed(user_id, "PUR-BIOMETRIC", ProcessingAction.COLLECT, rights)
    require_processing_allowed(user_id, "PUR-PERSONALISE", ProcessingAction.COLLECT, rights)
    profile = detect_iaf_from_eeg(np.asarray(request.signal, dtype=float), request.sample_rate)
    if profile.source != "eeg_measured":
        raise HTTPException(
            status_code=422,
            detail="no alpha peak rises above the 1/f background in this recording",
        )
    component = IafComponent(
        iaf_hz=profile.iaf_hz,
        provenance=IafProvenance.MEASURED_EEG,
        measured_at=datetime.now(UTC),
        source_record_id=_signal_record_id(request),
    )
    return service.record_measured(user_id, iaf=component)
