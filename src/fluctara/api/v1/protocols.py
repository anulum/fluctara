# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocols
"""REST endpoints for clinical protocols (gamma, vagus, HRV, tinnitus) — ORM-backed."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db

if TYPE_CHECKING:
    from fluctara.protocols.engine import ClinicalProtocolEngine
    from fluctara.protocols.orm_engine import ORMClinicalProtocolEngine

router = APIRouter(prefix="/api/v1/protocols", tags=["protocols"])

_audio_engine: ClinicalProtocolEngine | None = None


def _lazy_audio() -> ClinicalProtocolEngine:
    global _audio_engine
    if _audio_engine is None:
        from fluctara.protocols.engine import ClinicalProtocolEngine

        _audio_engine = ClinicalProtocolEngine()
    return _audio_engine


def _engine(db: Session = Depends(get_db)) -> ORMClinicalProtocolEngine:
    from fluctara.protocols.orm_engine import ORMClinicalProtocolEngine

    return ORMClinicalProtocolEngine(db=db)


class GammaRequest(BaseModel):
    duration_s: float = Field(30.0, gt=0)
    carrier_frequency: float = 250.0
    modulation_depth: float = 0.8
    include_binaural: bool = True


class VagusRequest(BaseModel):
    duration_s: float = Field(30.0, gt=0)
    mode: str = "ssp_inspired"
    intensity: float = 0.7


class HRVRequest(BaseModel):
    duration_s: float = Field(30.0, gt=0)
    breathing_rate: float = 6.0


class TinnitusRequest(BaseModel):
    duration_s: float = Field(30.0, gt=0)
    protocol: str = "notched_music"
    tinnitus_frequency: float = 4000.0
    notch_width: float = 500.0


class SessionStartRequest(BaseModel):
    protocol_type: str
    config: dict[str, Any] | None = None


class TemplateAudioRequest(BaseModel):
    duration_s: float | None = Field(default=None, gt=0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16
    amplitude_scale: float = Field(1.0, ge=0.0, le=1.0)


# --- Audio generation (delegates to original numpy engine) ---


@router.post("/gamma/generate")
def generate_gamma(req: GammaRequest) -> Any:
    from fluctara.protocols.engine import GammaConfig

    cfg = GammaConfig(
        carrier_frequency=req.carrier_frequency,
        modulation_depth=req.modulation_depth,
        include_binaural=req.include_binaural,
    )
    return _lazy_audio().generate_gamma(req.duration_s, cfg)


@router.post("/vagus/generate")
def generate_vagus(req: VagusRequest) -> Any:
    from fluctara.protocols.engine import VagusConfig, VagusMode

    cfg = VagusConfig(mode=VagusMode(req.mode), intensity=req.intensity)
    return _lazy_audio().generate_vagus(req.duration_s, cfg)


@router.post("/hrv/generate")
def generate_hrv(req: HRVRequest) -> Any:
    from fluctara.protocols.engine import HRVConfig

    cfg = HRVConfig(breathing_rate=req.breathing_rate)
    return _lazy_audio().generate_hrv_guide(req.duration_s, cfg)


@router.post("/tinnitus/generate")
def generate_tinnitus(req: TinnitusRequest) -> Any:
    from fluctara.protocols.engine import TinnitusConfig, TinnitusProtocol

    cfg = TinnitusConfig(
        protocol=TinnitusProtocol(req.protocol),
        tinnitus_frequency=req.tinnitus_frequency,
        notch_width=req.notch_width,
    )
    return _lazy_audio().generate_tinnitus(req.duration_s, cfg)


# --- Protocol info & types (ORM engine has the same data) ---


@router.get("/info/{protocol_type}")
def protocol_info(
    protocol_type: str,
    eng: ORMClinicalProtocolEngine = Depends(_engine),
) -> Any:
    return eng.get_protocol_info(protocol_type)


@router.get("/types")
def list_protocol_types() -> Any:
    return {
        "types": [
            "gamma",
            "vagus",
            "hrv",
            "tinnitus",
            "iaf",
            "theta_gamma",
            "ans",
            "breath_pacer",
        ]
    }


# --- Pre-built phase-scheduled audio templates ---


@router.get("/templates")
def list_templates() -> Any:
    from fluctara.protocols.templates import list_protocol_templates

    protocols = list_protocol_templates()
    return {"protocols": protocols, "total": len(protocols)}


@router.get("/templates/categories")
def list_template_categories() -> Any:
    from fluctara.protocols.templates import list_protocol_categories

    return {"categories": list_protocol_categories()}


@router.get("/templates/popular")
def list_popular_templates(limit: int = 10) -> Any:
    from fluctara.protocols.templates import list_popular_protocol_templates

    bounded_limit = min(max(limit, 1), 50)
    protocols = list_popular_protocol_templates(bounded_limit)
    return {"protocols": protocols, "total": len(protocols)}


@router.get("/templates/search")
def search_templates(q: str) -> Any:
    from fluctara.protocols.templates import search_protocol_templates

    results = search_protocol_templates(q)
    return {"query": q, "results": results, "total": len(results)}


@router.get("/templates/category/{category}")
def list_templates_by_category(category: str) -> Any:
    from fluctara.protocols.templates import (
        list_protocol_categories,
        list_protocol_templates_by_category,
    )

    protocols = list_protocol_templates_by_category(category)
    known_categories = {item["id"] for item in list_protocol_categories()}
    if category not in known_categories:
        raise HTTPException(404, "Protocol template category not found")
    return {"category": category, "protocols": protocols, "total": len(protocols)}


@router.get("/templates/{protocol_id}")
def get_template(protocol_id: str) -> Any:
    from fluctara.protocols.templates import get_protocol_template

    protocol = get_protocol_template(protocol_id)
    if protocol is None:
        raise HTTPException(404, "Protocol template not found")
    return protocol


@router.post("/templates/{protocol_id}/session/start")
def start_template_session(
    protocol_id: str,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    from fluctara.protocols.templates import start_protocol_template_session

    try:
        return start_protocol_template_session(protocol_id, user_id)
    except KeyError as exc:
        raise HTTPException(404, "Protocol template not found") from exc


@router.post("/session/start/{protocol_id}")
def start_template_session_standalone_shape(
    protocol_id: str,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    return start_template_session(protocol_id, user_id)


@router.get("/templates/session/{session_id}")
@router.get("/session/{session_id}")
def get_template_session(session_id: str) -> Any:
    from fluctara.protocols.templates import get_protocol_template_session

    try:
        return get_protocol_template_session(session_id)
    except KeyError as exc:
        raise HTTPException(404, "Protocol template session not found") from exc


@router.post("/templates/session/{session_id}/next")
@router.post("/session/{session_id}/next")
def advance_template_session(session_id: str) -> Any:
    from fluctara.protocols.templates import advance_protocol_template_session

    try:
        return advance_protocol_template_session(session_id)
    except KeyError as exc:
        raise HTTPException(404, "Protocol template session not found") from exc


@router.post("/templates/session/{session_id}/stop")
@router.post("/session/{session_id}/stop")
def stop_template_session(session_id: str) -> Any:
    from fluctara.protocols.templates import stop_protocol_template_session

    try:
        return stop_protocol_template_session(session_id)
    except KeyError as exc:
        raise HTTPException(404, "Protocol template session not found") from exc


@router.post("/templates/{protocol_id}/audio")
def generate_template_audio(protocol_id: str, req: TemplateAudioRequest) -> Response:
    from fluctara.protocols.templates import render_protocol_template_wav

    if req.bit_depth not in (16, 24, 32):
        raise HTTPException(422, "bit_depth must be 16, 24, or 32")
    try:
        wav = render_protocol_template_wav(
            protocol_id,
            duration_s=req.duration_s,
            sample_rate=req.sample_rate,
            bit_depth=req.bit_depth,
            amplitude_scale=req.amplitude_scale,
        )
    except KeyError as exc:
        raise HTTPException(404, "Protocol template not found") from exc
    return Response(content=wav, media_type="audio/wav")


# --- IAF ---


class IAFEstimateRequest(BaseModel):
    age: int = Field(ge=5, le=100)
    meditation_experience: bool = False
    cognitive_state: str = "resting"


class IAFFromEEGRequest(BaseModel):
    signal: list[float]
    sample_rate: float = 256.0


@router.post("/iaf/estimate")
def iaf_estimate(req: IAFEstimateRequest) -> Any:
    from dataclasses import asdict

    from fluctara.protocols.iaf import (
        CognitiveState,
        estimate_iaf,
        recommend,
    )

    traits = ["meditation_experienced"] if req.meditation_experience else None
    profile = estimate_iaf(req.age, traits)
    try:
        state = CognitiveState(req.cognitive_state)
        rec = asdict(recommend(profile, state))
    except ValueError:
        rec = None
    return {
        "iaf_hz": profile.iaf_hz,
        "bands": profile.bands,
        "recommendation": rec,
    }


@router.post("/iaf/from-eeg")
def iaf_from_eeg(req: IAFFromEEGRequest) -> Any:
    import numpy as np

    from fluctara.protocols.iaf import detect_iaf_from_eeg

    profile = detect_iaf_from_eeg(np.array(req.signal), req.sample_rate)
    return {
        "iaf_hz": profile.iaf_hz,
        "bands": profile.bands,
        "confidence": profile.confidence,
    }


# --- Theta-Gamma Coupling ---


class PACRequest(BaseModel):
    signal: list[float]
    sample_rate: float = 256.0
    theta_hz: float = 6.0
    gamma_hz: float = 40.0
    bandwidth: float = 2.0


@router.post("/theta-gamma/pac")
def measure_pac(req: PACRequest) -> Any:
    from dataclasses import asdict

    import numpy as np

    from fluctara.protocols.theta_gamma import measure_pac

    result = measure_pac(
        np.array(req.signal),
        req.sample_rate,
        (req.theta_hz - req.bandwidth, req.theta_hz + req.bandwidth),
        (req.gamma_hz - req.bandwidth, req.gamma_hz + req.bandwidth),
    )
    return asdict(result)


@router.get("/theta-gamma/modes")
def theta_gamma_modes() -> Any:
    from fluctara.protocols.theta_gamma import CONFIGS, CouplingMode

    return {"modes": {m.value: CONFIGS[m] for m in CouplingMode}}


# --- ANS ---


class ANSSelectRequest(BaseModel):
    rmssd_ms: float
    sdnn_ms: float
    lf_power: float
    hf_power: float
    goal: str = "balance"


@router.post("/ans/select")
def ans_select(req: ANSSelectRequest) -> Any:
    from dataclasses import asdict

    from fluctara.protocols.ans import HRVMetrics, select_protocol

    metrics = HRVMetrics(
        rmssd_ms=req.rmssd_ms,
        sdnn_ms=req.sdnn_ms,
        lf_power=req.lf_power,
        hf_power=req.hf_power,
    )
    result = select_protocol(metrics, req.goal)
    return asdict(result)


@router.get("/ans/protocols")
def ans_protocols() -> Any:
    from dataclasses import asdict

    from fluctara.protocols.ans import PROTOCOLS

    return {"protocols": {k.value: asdict(v) for k, v in PROTOCOLS.items()}}


# --- Breath Pacer ---


class BreathStartRequest(BaseModel):
    pattern: str = "coherence"


class BreathHRVRequest(BaseModel):
    ibi_ms: float


@router.post("/breath/start")
def breath_start(
    req: BreathStartRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    from dataclasses import asdict

    from fluctara.protocols.breath_pacer import BreathPacerEngine

    bp = BreathPacerEngine()
    session = bp.create_session(req.pattern, user_id=user_id)
    return asdict(session)


@router.get("/breath/patterns")
def breath_patterns() -> Any:
    from fluctara.protocols.breath_pacer import PATTERNS

    return {"patterns": PATTERNS}


# --- Session management (ORM-backed) ---


@router.post("/sessions/start")
def start_session(
    req: SessionStartRequest,
    eng: ORMClinicalProtocolEngine = Depends(_engine),
) -> Any:
    return eng.start_session(req.protocol_type, req.config)


@router.post("/sessions/{session_id}/stop")
def stop_session(
    session_id: str,
    eng: ORMClinicalProtocolEngine = Depends(_engine),
) -> Any:
    s = eng.stop_session(session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return s


@router.get("/sessions")
def list_sessions(
    limit: int = 20,
    eng: ORMClinicalProtocolEngine = Depends(_engine),
) -> Any:
    return {"sessions": eng.list_sessions(limit)}
