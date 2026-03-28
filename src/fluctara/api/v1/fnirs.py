# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for fNIRS Deep Integration (Phase 32)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.db.deps import Session, get_db
from fluctara.fnirs.engine import (
    _DEVICE_CONFIGS,
    _PROTOCOL_CONFIGS,
    BrainRegion,
    FNIRSDevice,
    FNIRSEngine,
    NeurofeedbackProtocol,
)
from fluctara.fnirs.orm_engine import ORMFNIRSEngine

router = APIRouter(prefix="/api/v1/fnirs", tags=["fnirs"])


_inmem: FNIRSEngine | None = None


def _get_inmem() -> FNIRSEngine:
    global _inmem
    if _inmem is None:
        _inmem = FNIRSEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMFNIRSEngine:
    return ORMFNIRSEngine(db=db)

    return _engine


class ConnectDeviceRequest(BaseModel):
    device: str = FNIRSDevice.GENERIC
    user_id: str = "default"
    port: str | None = None


class StartSessionRequest(BaseModel):
    user_id: str = "default"
    device: str = FNIRSDevice.GENERIC
    protocol: str | None = None


class HemodynamicsRequest(BaseModel):
    raw_intensities: list[float]
    baseline_intensities: list[float]
    wavelengths: list[int] | None = None
    separation_mm: int = 30


class SignalQualityRequest(BaseModel):
    raw_data: list[float]
    sampling_rate: float = 10.0


class ActivationRequest(BaseModel):
    baseline: float
    current: float
    threshold_sd: float = Field(2.0, ge=0.1, le=5.0)


class LateralityRequest(BaseModel):
    left: float
    right: float


class StartTrainingRequest(BaseModel):
    session_id: str
    protocol: str = NeurofeedbackProtocol.FOCUS_TRAINING
    user_id: str = "default"
    difficulty: int = Field(3, ge=1, le=6)


class FeedbackRequest(BaseModel):
    values: dict[str, float]


class FusionRequest(BaseModel):
    fnirs: dict[str, Any]
    eeg: dict[str, Any] | None = None
    hrv: dict[str, Any] | None = None


class ActivationMapRequest(BaseModel):
    channel_values: dict[str, float]


class HeatmapRequest(BaseModel):
    activation_map: dict[str, Any]
    resolution: int = Field(50, ge=10, le=200)


# --- Device ---


@router.post("/device/connect")
def connect_device(req: ConnectDeviceRequest) -> dict[str, Any]:
    return _get_inmem().connect_device(req.device, req.user_id, req.port)


@router.delete("/device/{device_id}/disconnect")
def disconnect_device(device_id: str) -> dict[str, Any]:
    try:
        return _get_inmem().disconnect_device(device_id)
    except KeyError:
        raise HTTPException(404, "Device not found") from None


@router.get("/device/{device_id}/status")
def device_status(device_id: str) -> dict[str, Any]:
    devices = {d["id"]: d for d in _get_inmem().list_devices()}
    if device_id not in devices:
        raise HTTPException(404, "Device not found")
    return devices[device_id]


@router.get("/device/list")
def list_connected_devices() -> dict[str, Any]:
    return {"devices": _get_inmem().list_devices()}


@router.get("/device/supported")
def supported_devices() -> dict[str, Any]:
    return {
        "devices": [
            {"id": d.value, "name": d.name, "config": _DEVICE_CONFIGS.get(d.value, {})}
            for d in FNIRSDevice
        ]
    }


# --- Session ---


@router.post("/session/start")
def start_session(req: StartSessionRequest) -> dict[str, Any]:
    return _get_inmem().start_session(req.user_id, req.device, req.protocol)


@router.post("/session/{session_id}/stop")
def stop_session(session_id: str) -> dict[str, Any]:
    try:
        return _get_inmem().stop_session(session_id)
    except KeyError:
        raise HTTPException(404, "Session not found") from None


@router.get("/session/{session_id}")
def get_session(session_id: str) -> dict[str, Any]:
    try:
        return _get_inmem().get_session(session_id)
    except KeyError:
        raise HTTPException(404, "Session not found") from None


@router.get("/session/active")
def list_active_sessions() -> dict[str, Any]:
    sessions = [_get_inmem().get_session(sid) for sid in list(_get_inmem()._sessions.keys())]
    active = [s for s in sessions if not s.get("ended_at")]
    return {"sessions": active}


# --- Analysis ---


@router.post("/analyze/hemodynamics")
def analyze_hemodynamics(req: HemodynamicsRequest) -> dict[str, Any]:
    return _get_inmem().analyzer.calculate_hemodynamics(
        req.raw_intensities, req.baseline_intensities, req.wavelengths, req.separation_mm
    )


@router.post("/analyze/signal-quality")
def analyze_signal_quality(req: SignalQualityRequest) -> dict[str, Any]:
    quality = _get_inmem().analyzer.assess_signal_quality(req.raw_data, req.sampling_rate)
    return {"quality": quality}


@router.post("/analyze/activation")
def analyze_activation(req: ActivationRequest) -> dict[str, Any]:
    return _get_inmem().analyzer.detect_activation(req.baseline, req.current, req.threshold_sd)


@router.post("/analyze/laterality")
def analyze_laterality(req: LateralityRequest) -> dict[str, Any]:
    return _get_inmem().analyzer.calculate_laterality_index(req.left, req.right)


# --- Training ---


@router.post("/training/start")
def start_training(req: StartTrainingRequest) -> dict[str, Any]:
    return _get_inmem().neurofeedback.start_training(
        req.session_id, req.protocol, req.user_id, req.difficulty
    )


@router.post("/training/{training_id}/feedback")
def process_feedback(training_id: str, req: FeedbackRequest) -> dict[str, Any]:
    try:
        return _get_inmem().neurofeedback.process_feedback(training_id, req.values)
    except KeyError:
        raise HTTPException(404, "Training not found") from None


@router.post("/training/{training_id}/end")
def end_training(training_id: str) -> dict[str, Any]:
    try:
        return _get_inmem().neurofeedback.end_training(training_id)
    except KeyError:
        raise HTTPException(404, "Training not found") from None


# --- Protocols ---


@router.get("/protocols")
def list_protocols() -> dict[str, Any]:
    return {"protocols": _get_inmem().list_protocols()}


@router.get("/protocols/{protocol_id}")
def get_protocol(protocol_id: str) -> dict[str, Any]:
    cfg = _PROTOCOL_CONFIGS.get(protocol_id)
    if not cfg:
        raise HTTPException(404, "Protocol not found")
    return {"id": protocol_id, **cfg}


# --- Multimodal Fusion ---


@router.post("/fusion/analyze")
def fuse_modalities(req: FusionRequest) -> dict[str, Any]:
    return _get_inmem().fuse_modalities(req.fnirs, req.eeg, req.hrv)


@router.post("/fusion/validate")
def validate_fusion(req: FusionRequest) -> dict[str, Any]:
    has_fnirs = bool(req.fnirs)
    has_eeg = bool(req.eeg)
    has_hrv = bool(req.hrv)
    modalities = sum([has_fnirs, has_eeg, has_hrv])
    return {
        "valid": has_fnirs,
        "modalities_present": modalities,
        "fnirs": has_fnirs,
        "eeg": has_eeg,
        "hrv": has_hrv,
        "fusion_quality": "high" if modalities >= 3 else "medium" if modalities == 2 else "single",
    }


# --- Mapping ---


@router.post("/mapping/activation")
def create_activation_map(req: ActivationMapRequest) -> dict[str, Any]:
    return _get_inmem().mapper.create_activation_map(req.channel_values)


@router.post("/mapping/heatmap")
def create_heatmap(req: HeatmapRequest) -> dict[str, Any]:
    return _get_inmem().mapper.create_heatmap(req.activation_map, req.resolution)


# --- Info ---


@router.get("/regions")
def list_regions() -> dict[str, Any]:
    return {"regions": [{"id": r.value, "name": r.name} for r in BrainRegion]}


@router.get("/info")
def fnirs_info() -> dict[str, Any]:
    return {
        "dpf_values": __import__("fluctara.fnirs.engine", fromlist=["DPF_VALUES"]).DPF_VALUES,
        "extinction_coefficients": __import__(
            "fluctara.fnirs.engine", fromlist=["EXTINCTION_COEFFICIENTS"]
        ).EXTINCTION_COEFFICIENTS,
        "supported_devices": len(list(FNIRSDevice)),
        "protocols": len(list(NeurofeedbackProtocol)),
        "brain_regions": len(list(BrainRegion)),
    }
