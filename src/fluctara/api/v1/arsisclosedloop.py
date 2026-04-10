# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS Closed-Loop Compatibility
"""Standalone-compatible ARSIS closed-loop bridge routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.intelligence.arsis_closedloop_compat import get_arsis_closedloop_bridge

router = APIRouter(prefix="/api/v2/arsis-closedloop", tags=["ARSIS-ClosedLoop Integration"])


class SetModeRequest(BaseModel):
    mode: str = Field(..., description="Integration mode: manual, semi_auto, full_auto")


class ManualApplyRequest(BaseModel):
    goal: str
    protocol_name: str
    frequency_hz: float
    duration_minutes: int = 20
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class EffectivenessRequest(BaseModel):
    score: float = Field(..., ge=0.0, le=1.0)


@router.get("/status")
def get_status() -> dict[str, Any]:
    return get_arsis_closedloop_bridge().get_status()


@router.post("/start")
def start_bridge(session_id: str | None = None) -> dict[str, Any]:
    return get_arsis_closedloop_bridge().start(session_id=session_id)


@router.post("/stop")
def stop_bridge() -> dict[str, Any]:
    return get_arsis_closedloop_bridge().stop()


@router.post("/mode")
def set_mode(request: SetModeRequest) -> dict[str, Any]:
    bridge = get_arsis_closedloop_bridge()
    try:
        mode = bridge.set_mode(request.mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok", "mode": mode.value}


@router.post("/apply")
def manual_apply(request: ManualApplyRequest) -> dict[str, Any]:
    result = get_arsis_closedloop_bridge().manual_apply(request.model_dump())
    return {
        "success": result.success,
        "parameters": result.parameters_after,
        "applied_updates": result.applied_updates,
        "decisions": result.applied_decisions,
        "error": result.error_message,
    }


@router.post("/effectiveness")
def record_effectiveness(request: EffectivenessRequest) -> dict[str, Any]:
    return get_arsis_closedloop_bridge().record_effectiveness(request.score)
