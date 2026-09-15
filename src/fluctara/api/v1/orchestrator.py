# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Orchestrator
"""REST endpoints for autonomous session orchestrator."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from fluctara.sessions.models import SessionGoal, StartSessionRequest, known_device_type
from fluctara.sessions.orchestrator import SessionOrchestrator

router = APIRouter(prefix="/api/v1/orchestrator", tags=["orchestrator"])

_orchestrator: SessionOrchestrator | None = None


def _lazy_orchestrator() -> SessionOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = SessionOrchestrator()
        _wire_subsystems(_orchestrator)
    return _orchestrator


def _wire_subsystems(orch: SessionOrchestrator) -> None:
    """Inject all available subsystems into the orchestrator."""
    kwargs: dict[str, Any] = {}

    # Core pipeline engines
    try:
        from fluctara.evs.scorer import EVSScorer

        kwargs["evs"] = EVSScorer()
    except Exception:
        pass

    try:
        from fluctara.biometrics.processing import BiometricsAnalyzer

        kwargs["bio"] = BiometricsAnalyzer()
    except Exception:
        pass

    try:
        from fluctara.closedloop.provider import get_coordinator

        # Share the process-wide coordinator so REST /closedloop/status reflects
        # the orchestrated session's adaptations.
        kwargs["coordinator"] = get_coordinator()
    except Exception:
        pass

    try:
        from fluctara.intelligence.recommender import ProtocolRecommender

        kwargs["recommender"] = ProtocolRecommender()
    except Exception:
        pass

    try:
        from fluctara.devices.orchestrator import DeviceOrchestrator

        kwargs["device_manager"] = DeviceOrchestrator()
    except Exception:
        pass

    # Healing + visualization subsystems
    try:
        from fluctara.coherencehealing.simulator import CoherenceHealingSimulator

        kwargs["lazarus"] = CoherenceHealingSimulator()
    except Exception:
        pass

    try:
        from fluctara.sacredgeometry.visualizer import SacredGeometryVisualizer

        kwargs["vibrana"] = SacredGeometryVisualizer()
    except Exception:
        pass

    try:
        from fluctara.atlas.body_atlas import BodyAtlas

        kwargs["atlas"] = BodyAtlas()
    except Exception:
        pass

    try:
        from fluctara.temporal.analyzer import TemporalAnalyzer

        kwargs["temporal"] = TemporalAnalyzer()
    except Exception:
        pass

    try:
        from fluctara.sleep.suite import SleepSuite

        kwargs["sleep"] = SleepSuite()
    except Exception:
        pass

    try:
        from fluctara.wellnessai.suite import WellnessAI

        kwargs["wellnessai"] = WellnessAI()
    except Exception:
        pass

    try:
        from fluctara.predictive.health import PredictiveHealth

        kwargs["predictive"] = PredictiveHealth()
    except Exception:
        pass

    try:
        from fluctara.voiceai.suite import VoiceAI

        kwargs["voiceai"] = VoiceAI()
    except Exception:
        pass

    try:
        from fluctara.gamification.suite import GamificationSuite

        kwargs["gamification"] = GamificationSuite()
    except Exception:
        pass

    try:
        from fluctara.spaceweather.provider import SpaceWeatherProvider

        kwargs["spaceweather"] = SpaceWeatherProvider()
    except Exception:
        pass

    try:
        from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder

        kwargs["cgm"] = CGMReportBuilder()
    except Exception:
        pass

    orch.configure(**kwargs)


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


@router.post("/start")
def start_session(req: StartRequest) -> Any:
    """Start a session and name its signal source.

    422 for a device type the catalogue does not list, 400 for an unknown goal, 409 while a
    session runs or when this server cannot connect the device. This router has no tick
    route, so a session started here stays in baseline until it is aborted.
    """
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
    """Abort the running session."""
    return _lazy_orchestrator().abort()


@router.get("/status")
def get_status() -> Any:
    """Return the session status."""
    return _lazy_orchestrator().status()


@router.get("/telemetry")
def get_telemetry(n: int = 50) -> Any:
    """Return the last ``n`` telemetry events."""
    return {"events": _lazy_orchestrator().telemetry(n)}
