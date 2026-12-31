# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Orchestrator
"""REST routes for the session orchestrator, one session per account.

Every route acts on the caller's own orchestrator (:mod:`fluctara.sessions.registry`), so a
session, its telemetry and its abort belong to the account that started it. A session started
here is the same session the WebSocket handler sees for that account.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.api.v1.loop_plan import end_rules_with_plan
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.closedloop.raw_packet import RawPacketRejected, refuse_unusable_packet
from fluctara.devices.errors import DeviceNotIntegratedError
from fluctara.sessions.models import SessionGoal, StartSessionRequest, known_device_type
from fluctara.sessions.orchestrator import (
    CGM_READING_REFUSED,
    SESSION_START_UNAVAILABLE,
    CgmReadingRejected,
    SessionSafetyUnavailable,
    SessionStateConflict,
)
from fluctara.sessions.registry import orchestrator_for

router = APIRouter(prefix="/api/v1/orchestrator", tags=["orchestrator"])
logger = logging.getLogger(__name__)


class StartRequest(BaseModel):
    """Session goal or protocol, device and phase durations."""

    goal: str = "relax"
    protocol_id: str | None = None
    device_type: str = "synthetic_eeg"
    baseline_duration_s: float = Field(30.0, ge=10.0, le=120.0)
    target_duration_s: float = Field(600.0, ge=60.0, le=7200.0)
    cooldown_s: float = Field(30.0, ge=5.0, le=120.0)

    @field_validator("device_type")
    @classmethod
    def _device_type_in_catalogue(cls, value: str) -> str:
        return known_device_type(value)


class TickRequest(BaseModel):
    """One sample of the caller's own signal, as the WebSocket ``tick`` action carries it."""

    data: dict[str, Any] = Field(default_factory=dict)


@router.post("/start")
def start_session(req: StartRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Start a session for the caller and name its signal source.

    422 for a device type the catalogue does not list, 400 for an unknown goal, 409 while the
    caller's own session runs or when this server cannot connect the device, 503 when EVS,
    biometrics, or the closed-loop coordinator did not initialise.
    """
    orch = orchestrator_for(user_id)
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
    except SessionSafetyUnavailable as exc:
        logger.warning(
            "session start refused: safety subsystem unavailable: %s",
            ", ".join(exc.subsystems),
        )
        raise HTTPException(503, SESSION_START_UNAVAILABLE) from None
    except (SessionStateConflict, DeviceNotIntegratedError) as exc:
        raise HTTPException(409, str(exc)) from None
    except RuntimeError as exc:
        # Other start faults (a missing device driver, a board error) name server setup.
        logger.warning("session start unavailable: %s", exc)
        raise HTTPException(503, SESSION_START_UNAVAILABLE) from None


@router.post("/tick")
def tick_session(req: TickRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Advance the caller's session with one sample and return what the tick produced.

    A tick outside a running session returns the current state and nothing else. A sample
    carries the caller's EEG voltages or heart intervals, so a tick with data needs the
    explicit ``PUR-BIOMETRIC`` choice (:func:`require_biometric_choice`); an empty tick only
    advances the session clock.
    """
    if req.data:
        require_biometric_choice(user_id)
    orch = orchestrator_for(user_id)
    end_rules_with_plan(user_id, orch.coordinator)
    try:
        refuse_unusable_packet(req.data)
        event = orch.tick(req.data)
    except CgmReadingRejected:
        raise HTTPException(422, CGM_READING_REFUSED) from None
    except RawPacketRejected as exc:
        raise HTTPException(422, exc.detail) from None
    if event:
        return event
    return {"state": orch.state.value}


@router.post("/abort")
def abort_session(user_id: str = Depends(get_current_user_id)) -> Any:
    """Abort the caller's running session."""
    return orchestrator_for(user_id).abort()


@router.get("/status")
def get_status(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the status of the caller's session."""
    return orchestrator_for(user_id).status()


@router.get("/telemetry")
def get_telemetry(n: ListLimit = 50, user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the last ``n`` telemetry events of the caller's session."""
    return {"events": orchestrator_for(user_id).telemetry(n)}
