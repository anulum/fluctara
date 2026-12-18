# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Autonomic nervous system routes
"""Autonomic-nervous-system protocol selection from HRV metrics, and the protocol list.

The selection reads biometric HRV metrics, so it needs the ``PUR-BIOMETRIC`` choice.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictStr,
)

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.api.v1.protocols.routing import StrictNumber, family_router

router = family_router()


class ANSSelectRequest(BaseModel):
    """Non-negative HRV metrics and target goal for ANS protocol selection."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    rmssd_ms: StrictNumber = Field(..., ge=0.0)
    sdnn_ms: StrictNumber = Field(..., ge=0.0)
    lf_power: StrictNumber = Field(..., ge=0.0)
    hf_power: StrictNumber = Field(..., ge=0.0)
    goal: StrictStr = Field("balance", min_length=1, max_length=64)


@router.post("/ans/select", summary="Select an ANS protocol")
def ans_select(req: ANSSelectRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Select an autonomic-nervous-system protocol from the caller's HRV metrics.

    RMSSD, SDNN and the LF/HF powers are biometric, so the selection needs the explicit
    ``PUR-BIOMETRIC`` choice (:func:`require_biometric_choice`); nothing is kept.
    """
    require_biometric_choice(user_id)
    from dataclasses import asdict

    from fluctara.protocols.ans import HRVMetrics, select_protocol

    metrics = HRVMetrics(
        rmssd_ms=float(req.rmssd_ms),
        sdnn_ms=float(req.sdnn_ms),
        lf_power=float(req.lf_power),
        hf_power=float(req.hf_power),
    )
    result = select_protocol(metrics, req.goal)
    return asdict(result)


@router.get("/ans/protocols", summary="List ANS protocols")
def ans_protocols() -> Any:
    """List the autonomic-nervous-system protocols."""
    from dataclasses import asdict

    from fluctara.protocols.ans import PROTOCOLS

    return {"protocols": {k.value: asdict(v) for k, v in PROTOCOLS.items()}}
