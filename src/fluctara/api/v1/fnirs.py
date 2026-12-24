# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Fnirs
"""REST endpoints for fNIRS Deep Integration.

Authorisation
-------------
Connected devices, recording sessions and neurofeedback trainings are private,
per-user biometric records. Each is owned by the authenticated user who created
it (owner bound from the bearer token, never from the request body), and every
by-id read or mutation and every listing is confined to that owner: a device,
session or training belonging to another user is indistinguishable from a
missing one (constant 404, no existence oracle).

The analysis calculators (hemodynamics, signal quality, activation, laterality),
the multimodal fusion and brain-mapping helpers, and the static catalogues
(supported devices, protocols, brain regions, wavelengths, service status) are
stateless or reference-only and hold no per-user data, so they are served from
a single database-less suite shared across callers.

Persistence
-----------
Devices, sessions and trainings are ORM-backed (``GenericStore``, engine
``"fnirs"``): every stateful route resolves a request-scoped ``FNIRSSuite``
behind ``Depends(get_db)``, so per-user records survive restarts. The former
module-global in-memory suite is gone.
"""

from __future__ import annotations

import math
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.db.deps import get_db
from fluctara.fnirs.suite import (
    _DEVICE_CONFIGS,
    _PROTOCOL_CONFIGS,
    EXTINCTION_COEFFICIENTS,
    BrainRegion,
    FNIRSDevice,
    FNIRSSuite,
    NeurofeedbackProtocol,
)

router = APIRouter(prefix="/api/v1/fnirs", tags=["fnirs"])


# Stateless calculators, mapper, fusion and catalogues hold no per-user data;
# a single database-less suite serves them (and the GET ``*_for_frontend``
# aliases that call their POST handlers directly, which must stay Depends-free).
_STATELESS = FNIRSSuite()


def _suite(db: Session = Depends(get_db)) -> FNIRSSuite:
    """Request-scoped ORM-backed suite for the stateful device/session/training routes."""
    return FNIRSSuite(db=db)


class ConnectDeviceRequest(BaseModel):
    """Parameters for registering an owner-bound fNIRS device record."""

    device: str = FNIRSDevice.GENERIC
    port: str | None = None


class StartSessionRequest(BaseModel):
    """Parameters for starting a persisted fNIRS recording session."""

    device: str = FNIRSDevice.GENERIC
    protocol: str | None = None


class HemodynamicsRequest(BaseModel):
    """Raw and baseline optical intensities for MBLL hemodynamic conversion."""

    model_config = ConfigDict(allow_inf_nan=False)
    raw_intensities: list[float]
    baseline_intensities: list[float]
    wavelengths: list[int] | None = None
    separation_mm: int = Field(30, gt=0, le=200)


class SignalQualityRequest(BaseModel):
    """Raw optical intensity trace and positive sampling rate for quality grading."""

    model_config = ConfigDict(allow_inf_nan=False)
    raw_data: list[float]
    sampling_rate: float = Field(10.0, gt=0.0)


class ActivationRequest(BaseModel):
    """Baseline and current hemodynamic values for activation z-score testing."""

    model_config = ConfigDict(allow_inf_nan=False)
    baseline: float
    current: float
    threshold_sd: float = Field(2.0, ge=0.1, le=5.0)


class LateralityRequest(BaseModel):
    """Left and right hemispheric values for laterality index calculation."""

    model_config = ConfigDict(allow_inf_nan=False)
    left: float
    right: float


class StartTrainingRequest(BaseModel):
    """Parameters for starting a persisted fNIRS neurofeedback training."""

    session_id: str
    protocol: str = NeurofeedbackProtocol.FOCUS_TRAINING
    difficulty: int = Field(3, ge=1, le=6)


class FeedbackRequest(BaseModel):
    """Finite hemodynamic values submitted to an active neurofeedback training."""

    model_config = ConfigDict(allow_inf_nan=False)
    values: dict[str, float]


class FusionRequest(BaseModel):
    """Multimodal fNIRS, EEG, and HRV reading dictionaries."""

    fnirs: dict[str, Any]
    eeg: dict[str, Any] | None = None
    hrv: dict[str, Any] | None = None


class ActivationMapRequest(BaseModel):
    """Finite per-region cortical activation values."""

    model_config = ConfigDict(allow_inf_nan=False)
    channel_values: dict[str, float]


class HeatmapRequest(BaseModel):
    """Cortical activation map payload and square grid resolution."""

    activation_map: dict[str, Any]
    resolution: int = Field(50, ge=10, le=200)


def _coerce_dict_float(mapping: dict[str, Any], key: str, label: str) -> float:
    """Coerce ``mapping[key]`` to a finite float, refusing booleans and bad types with 400."""
    raw = mapping[key]
    if isinstance(raw, bool):
        raise HTTPException(400, f"{label}[{key!r}] must be numeric")
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, f"{label}[{key!r}] must be numeric") from exc
    if not math.isfinite(value):
        raise HTTPException(400, f"{label}[{key!r}] must be finite")
    return value


def _validate_numeric_keys(
    mapping: dict[str, Any], keys: tuple[str, ...], label: str
) -> dict[str, Any]:
    """Return a shallow copy of ``mapping`` with consumed numeric keys validated finite."""
    cleaned = dict(mapping)
    for key in keys:
        if key in cleaned:
            cleaned[key] = _coerce_dict_float(cleaned, key, label)
    return cleaned


def _require_biometric_choice(user_id: str) -> None:
    """Refuse fNIRS readings without the explicit biometric choice.

    fNIRS sessions, trainings and the intensities sent for analysis are brain readings (see
    :func:`require_biometric_choice`).
    """
    require_biometric_choice(user_id)


# --- Device ---


@router.post("/device/connect")
def connect_device(
    req: ConnectDeviceRequest,
    user_id: str = Depends(get_current_user_id),
    suite: FNIRSSuite = Depends(_suite),
) -> Any:
    """Register an owner-bound fNIRS device record in the persistent store."""
    return suite.connect_device(req.device, user_id, req.port)


@router.delete("/device/{device_id}/disconnect")
def disconnect_device(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: FNIRSSuite = Depends(_suite),
) -> Any:
    """Disconnect an owned fNIRS device record, or return 404 when absent."""
    try:
        return suite.disconnect_device(device_id, user_id=user_id)
    except KeyError:
        raise HTTPException(404, "Device not found") from None


@router.post("/device/{device_id}/disconnect")
def disconnect_device_post(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: FNIRSSuite = Depends(_suite),
) -> Any:
    """Standalone-compatible POST alias for disconnect."""
    try:
        return suite.disconnect_device(device_id, user_id=user_id)
    except KeyError:
        raise HTTPException(404, "Device not found") from None


@router.get("/device/{device_id}/status")
def device_status(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: FNIRSSuite = Depends(_suite),
) -> Any:
    """Return status for one owned fNIRS device record, or 404 when absent."""
    devices = {d["id"]: d for d in suite.list_devices(user_id=user_id)}
    if device_id not in devices:
        raise HTTPException(404, "Device not found")
    return devices[device_id]


@router.get("/device/list")
def list_connected_devices(
    user_id: str = Depends(get_current_user_id),
    suite: FNIRSSuite = Depends(_suite),
) -> Any:
    """List persisted fNIRS device records owned by the authenticated caller."""
    return {"devices": suite.list_devices(user_id=user_id)}


@router.get("/devices")
def list_connected_devices_alias(
    user_id: str = Depends(get_current_user_id),
    suite: FNIRSSuite = Depends(_suite),
) -> Any:
    """Standalone-compatible plural alias for /device/list."""
    return {"devices": suite.list_devices(user_id=user_id)}


@router.get("/device/supported")
def supported_devices() -> Any:
    """Return the reference catalogue of supported fNIRS device specifications."""
    return {
        "devices": [
            {"id": d.value, "name": d.name, "config": _DEVICE_CONFIGS.get(d.value, {})}
            for d in FNIRSDevice
        ]
    }


@router.get("/devices/supported")
def supported_devices_alias() -> Any:
    """Standalone-compatible plural alias for /device/supported."""
    return {
        "devices": [
            {"id": d.value, "name": d.name, "config": _DEVICE_CONFIGS.get(d.value, {})}
            for d in FNIRSDevice
        ]
    }


@router.get("/wavelengths")
def supported_wavelengths() -> Any:
    """Typical fNIRS wavelengths (760 and 850 nm) and every wavelength the conversion supports."""
    return {
        "wavelengths_nm": [760, 850],
        "supported_wavelengths_nm": sorted(EXTINCTION_COEFFICIENTS["hbo"]),
        "near_infrared_window_nm": [650, 950],
        "absorption_targets": ["HbO2", "HbR"],
    }


@router.get("/status")
def fnirs_status() -> Any:
    """Standalone-compatible service status."""
    return {
        "service": "fNIRS Deep Integration",
        "phase": 32,
        "available": True,
        "supported_devices": [d.value for d in FNIRSDevice],
        "supported_protocols": [p.value for p in NeurofeedbackProtocol],
    }


# --- Session ---


@router.post("/session/start")
def start_session(
    req: StartSessionRequest,
    user_id: str = Depends(get_current_user_id),
    suite: FNIRSSuite = Depends(_suite),
) -> Any:
    """Start a persisted fNIRS recording session after verifying biometric choice."""
    _require_biometric_choice(user_id)
    return suite.start_session(user_id, req.device, req.protocol)


@router.get("/session/active")
def list_active_sessions(
    user_id: str = Depends(get_current_user_id),
    suite: FNIRSSuite = Depends(_suite),
) -> Any:
    """List open fNIRS recording sessions owned by the authenticated caller."""
    active = [s for s in suite.list_sessions(user_id=user_id) if not s.get("ended_at")]
    return {"sessions": active}


@router.get("/sessions/active")
def list_active_sessions_alias(
    user_id: str = Depends(get_current_user_id),
    suite: FNIRSSuite = Depends(_suite),
) -> Any:
    """Standalone-compatible plural alias for /session/active."""
    active = [s for s in suite.list_sessions(user_id=user_id) if not s.get("ended_at")]
    return {"sessions": active}


@router.post("/session/{session_id}/stop")
def stop_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: FNIRSSuite = Depends(_suite),
) -> Any:
    """Stop an owned fNIRS recording session, or return 404 when absent."""
    try:
        return suite.stop_session(session_id, user_id=user_id)
    except KeyError:
        raise HTTPException(404, "Session not found") from None


@router.get("/session/{session_id}")
def get_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: FNIRSSuite = Depends(_suite),
) -> Any:
    """Return one owned fNIRS recording session, or 404 when absent."""
    try:
        return suite.get_session(session_id, user_id=user_id)
    except KeyError:
        raise HTTPException(404, "Session not found") from None


# --- Analysis ---


def _hemodynamics(req: HemodynamicsRequest) -> Any:
    """Convert light intensities to oxy- and deoxyhaemoglobin changes."""
    return _STATELESS.analyzer.calculate_hemodynamics(
        req.raw_intensities, req.baseline_intensities, req.wavelengths, req.separation_mm
    )


@router.post("/analyze/hemodynamics")
def analyze_hemodynamics(
    req: HemodynamicsRequest, user_id: str = Depends(get_current_user_id)
) -> Any:
    """Convert the caller's fNIRS intensities; brain readings need the biometric choice."""
    _require_biometric_choice(user_id)
    return _hemodynamics(req)


@router.get("/analyze/hemodynamics")
def analyze_hemodynamics_for_frontend() -> Any:
    """Return reference MBLL hemodynamic output for the frontend demo fixture."""
    req = HemodynamicsRequest(
        raw_intensities=[1.0, 1.1, 1.2, 1.0],
        baseline_intensities=[1.0, 1.0, 1.0, 1.0],
        wavelengths=[760, 850],
        separation_mm=30,
    )
    return _hemodynamics(req)


def _signal_quality(req: SignalQualityRequest) -> dict[str, Any]:
    """Assess how usable a raw fNIRS channel is."""
    return {"quality": _STATELESS.analyzer.assess_signal_quality(req.raw_data, req.sampling_rate)}


@router.post("/analyze/signal-quality")
def analyze_signal_quality(
    req: SignalQualityRequest, user_id: str = Depends(get_current_user_id)
) -> Any:
    """Assess the caller's raw fNIRS channel; brain readings need the biometric choice."""
    _require_biometric_choice(user_id)
    return _signal_quality(req)


@router.get("/analyze/signal-quality")
def analyze_signal_quality_for_frontend() -> Any:
    """Return reference signal-quality output for the frontend demo fixture."""
    return _signal_quality(SignalQualityRequest(raw_data=[1.0] * 100, sampling_rate=10.0))


def _activation(req: ActivationRequest) -> dict[str, Any]:
    """Evaluate cortical activation or deactivation relative to baseline."""
    return _STATELESS.analyzer.detect_activation(req.baseline, req.current, req.threshold_sd)


@router.post("/analyze/activation")
def analyze_activation(req: ActivationRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Compare the caller's cortical readings after checking biometric consent."""
    _require_biometric_choice(user_id)
    return _activation(req)


@router.get("/analyze/activation")
def analyze_activation_for_frontend() -> Any:
    """Return reference cortical activation output for the frontend demo fixture."""
    return _activation(ActivationRequest(baseline=1.0, current=1.5, threshold_sd=2.0))


def _laterality(req: LateralityRequest) -> dict[str, Any]:
    """Compute hemispheric laterality index and dominance label."""
    return _STATELESS.analyzer.calculate_laterality_index(req.left, req.right)


@router.post("/analyze/laterality")
def analyze_laterality(req: LateralityRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Compare the caller's hemispheric readings after checking biometric consent."""
    _require_biometric_choice(user_id)
    return _laterality(req)


@router.get("/analyze/laterality")
def analyze_laterality_for_frontend() -> Any:
    """Return reference hemispheric laterality output for the frontend demo fixture."""
    return _laterality(LateralityRequest(left=0.6, right=0.4))


# --- Training ---


@router.post("/training/start")
def start_training(
    req: StartTrainingRequest,
    user_id: str = Depends(get_current_user_id),
    suite: FNIRSSuite = Depends(_suite),
) -> Any:
    """Start a persisted fNIRS neurofeedback training after verifying biometric choice."""
    _require_biometric_choice(user_id)
    return suite.neurofeedback.start_training(req.session_id, req.protocol, user_id, req.difficulty)


@router.post("/training/{training_id}/feedback")
def process_feedback(
    training_id: str,
    req: FeedbackRequest,
    user_id: str = Depends(get_current_user_id),
    suite: FNIRSSuite = Depends(_suite),
) -> Any:
    """Submit a hemodynamic sample to an owned fNIRS training, or return 404."""
    _require_biometric_choice(user_id)
    try:
        return suite.neurofeedback.process_feedback(training_id, req.values, user_id=user_id)
    except KeyError:
        raise HTTPException(404, "Training not found") from None


@router.post("/training/{training_id}/end")
def end_training(
    training_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: FNIRSSuite = Depends(_suite),
) -> Any:
    """Finish an owned fNIRS training and return its summary, or 404 when absent."""
    try:
        return suite.neurofeedback.end_training(training_id, user_id=user_id)
    except KeyError:
        raise HTTPException(404, "Training not found") from None


# --- Protocols ---


@router.get("/protocols")
def list_protocols() -> Any:
    """List reference fNIRS neurofeedback protocol definitions."""
    return {"protocols": _STATELESS.list_protocols()}


@router.get("/protocols/{protocol_id}")
def get_protocol(protocol_id: str) -> Any:
    """Return one fNIRS neurofeedback protocol definition, or 404 when absent."""
    cfg = _PROTOCOL_CONFIGS.get(protocol_id)
    if not cfg:
        raise HTTPException(404, "Protocol not found")
    return {"id": protocol_id, **cfg}


# --- Multimodal Fusion ---


@router.post("/fusion/analyze")
def fuse_modalities(req: FusionRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Fuse the caller's fNIRS, EEG and HRV readings; needs the biometric choice."""
    _require_biometric_choice(user_id)
    fnirs_clean = _validate_numeric_keys(req.fnirs, ("hbo", "hbr", "hbt"), "fnirs")
    eeg_clean = (
        _validate_numeric_keys(req.eeg, ("alpha_power", "frontal_asymmetry"), "eeg")
        if req.eeg is not None
        else None
    )
    hrv_clean = _validate_numeric_keys(req.hrv, ("rmssd",), "hrv") if req.hrv is not None else None
    return _STATELESS.fuse_modalities(fnirs_clean, eeg_clean, hrv_clean)


@router.post("/fusion/validate")
def validate_fusion(req: FusionRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Say which modalities the caller's readings cover; needs the biometric choice."""
    _require_biometric_choice(user_id)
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


def _activation_map(req: ActivationMapRequest) -> Any:
    """Build a normalised cortical activation map from regional channel values."""
    return _STATELESS.mapper.create_activation_map(req.channel_values)


@router.post("/mapping/activation")
def create_activation_map(
    req: ActivationMapRequest, user_id: str = Depends(get_current_user_id)
) -> Any:
    """Build a normalised cortical activation map from regional channel values.

    The channel values may be readings, so the ``PUR-BIOMETRIC`` choice is checked first
    (owner decision 2026-12-16); nothing is stored.
    """
    require_biometric_choice(user_id)
    return _activation_map(req)


@router.get("/mapping/activation")
def create_activation_map_for_frontend() -> Any:
    """Return a reference cortical activation map for the frontend demo fixture."""
    return _activation_map(ActivationMapRequest(channel_values={"ch1": 0.5, "ch2": 0.7}))


def _heatmap(req: HeatmapRequest) -> Any:
    """Render a signed 2D cortical heatmap from a validated activation map."""
    regions = req.activation_map.get("regions", {})
    if not isinstance(regions, dict):
        raise HTTPException(400, "activation_map['regions'] must be a mapping")
    clean_regions: dict[str, dict[str, Any]] = {}
    for region, data in regions.items():
        if not isinstance(data, dict):
            raise HTTPException(400, f"activation_map['regions'][{region!r}] must be a mapping")
        clean_regions[region] = _validate_numeric_keys(
            data, ("normalized",), f"activation_map['regions'][{region!r}]"
        )
    activation_map = {**req.activation_map, "regions": clean_regions}
    return _STATELESS.mapper.create_heatmap(activation_map, req.resolution)


@router.post("/mapping/heatmap")
def create_heatmap(req: HeatmapRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Render a signed 2D cortical heatmap from a validated activation map.

    The activation values may be readings, so the ``PUR-BIOMETRIC`` choice is checked first
    (owner decision 2026-12-16); nothing is stored.
    """
    require_biometric_choice(user_id)
    return _heatmap(req)


@router.get("/mapping/heatmap")
def create_heatmap_for_frontend() -> Any:
    """Return a reference 50x50 cortical heatmap for the frontend demo fixture."""
    return _heatmap(HeatmapRequest(activation_map={"ch1": 0.5}, resolution=50))


# --- Info ---


@router.get("/regions")
def list_regions() -> Any:
    """List supported cortical region identifiers and display names."""
    return {"regions": [{"id": r.value, "name": r.name} for r in BrainRegion]}


@router.get("/info")
def fnirs_info() -> Any:
    """Return optical DPF tables, extinction coefficients, and catalogue counts."""
    return {
        "dpf_values": __import__("fluctara.fnirs.suite", fromlist=["DPF_VALUES"]).DPF_VALUES,
        "extinction_coefficients": __import__(
            "fluctara.fnirs.suite", fromlist=["EXTINCTION_COEFFICIENTS"]
        ).EXTINCTION_COEFFICIENTS,
        "supported_devices": len(list(FNIRSDevice)),
        "protocols": len(list(NeurofeedbackProtocol)),
        "brain_regions": len(list(BrainRegion)),
    }
