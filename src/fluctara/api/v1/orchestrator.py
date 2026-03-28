# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for autonomous session orchestrator."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.sessions.models import SessionGoal, StartSessionRequest
from fluctara.sessions.orchestrator import SessionOrchestrator

router = APIRouter(prefix="/api/v1/orchestrator", tags=["orchestrator"])

_orchestrator: SessionOrchestrator | None = None


def _lazy_orchestrator() -> SessionOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = SessionOrchestrator()
    return _orchestrator


class StartRequest(BaseModel):
    goal: str = "relax"
    protocol_id: str | None = None
    device_type: str = "synthetic_eeg"
    baseline_duration_s: float = Field(30.0, ge=10.0, le=120.0)
    target_duration_s: float = Field(600.0, ge=60.0, le=7200.0)
    cooldown_s: float = Field(30.0, ge=5.0, le=120.0)


@router.post("/start")
def start_session(req: StartRequest) -> Any:
    orch = _lazy_orchestrator()
    try:
        goal = SessionGoal(req.goal)
    except ValueError:
        raise HTTPException(400, f"Unknown goal: {req.goal}") from None
    config = StartSessionRequest(
        goal=goal,
        protocol_id=req.protocol_id,
        device_type=req.device_type,
        baseline_duration_s=req.baseline_duration_s,
        target_duration_s=req.target_duration_s,
        cooldown_s=req.cooldown_s,
    )
    try:
        return orch.start(config)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/abort")
def abort_session() -> Any:
    return _lazy_orchestrator().abort()


@router.get("/status")
def get_status() -> Any:
    return _lazy_orchestrator().status()


@router.get("/telemetry")
def get_telemetry(n: int = 50) -> Any:
    return {"events": _lazy_orchestrator().telemetry(n)}
