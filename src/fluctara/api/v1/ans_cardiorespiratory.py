# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ANS Cardiorespiratory Sensorics API
"""Cardiorespiratory sensorics routes mounted under ``/api/v1/ans/cardiorespiratory``.

Exposes hardware transport status descriptors alongside ``PUR-BIOMETRIC``-gated
endpoints for Konno–Mead dual-band RIP thoracoabdominal phase analysis, nasal
capnography ``EtCO2`` extraction with an advisory ``< 30 mmHg`` hypocapnia cadence
ceiling, and sternal SCG ``R–AO`` interval (PEP surrogate), PPG Pulse Arrival
Time (``PAT``), and joint true vascular Pulse Transit Time (``PTT = t_PPG_foot − t_AO``).
"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice

if TYPE_CHECKING:
    from fluctara.devices.cardiorespiratory.capnography import CapnographySummary
    from fluctara.devices.cardiorespiratory.scg_ptt import PatResult, ScgRAoResult, TruePttResult

router = APIRouter(prefix="/cardiorespiratory")

# Pure-Python request schema defaults kept in lock-step with
# fluctara.devices.cardiorespiratory.capnography (pinned by unit tests) so
# importing this router never triggers the heavy device/SciPy stack.
_DEFAULT_HYPOCAPNIA_ETCO2_THRESHOLD_MMHG = 30.0
_DEFAULT_HYPOCAPNIA_MAX_BPM = 6.0
_MIN_SAFE_PACING_BPM = 4.0


class DualRipRequest(BaseModel):
    """Request body for Konno–Mead dual-band thoracic/abdominal RIP analysis."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    thoracic: list[float] = Field(..., min_length=8, max_length=65_536)
    abdominal: list[float] = Field(..., min_length=8, max_length=65_536)
    sampling_rate_hz: float = Field(..., gt=0.0, le=10_000.0)
    ribcage_weight: float = Field(0.5, gt=0.0, le=10.0)
    abdomen_weight: float = Field(0.5, gt=0.0, le=10.0)


class CapnographyGuardRequest(BaseModel):
    """Request body for nasal capnography extraction and advisory hypocapnia cadence ceiling."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    requested_bpm: float = Field(..., gt=0.0, le=60.0)
    etco2_mmhg: float | None = Field(default=None, ge=0.0, le=120.0)
    co2_mmhg: list[float] | None = Field(default=None, min_length=8, max_length=65_536)
    sampling_rate_hz: float | None = Field(default=None, gt=0.0, le=10_000.0)
    threshold_mmhg: float = Field(
        default=_DEFAULT_HYPOCAPNIA_ETCO2_THRESHOLD_MMHG, gt=0.0, le=120.0
    )
    slowdown_cap_bpm: float = Field(
        default=_DEFAULT_HYPOCAPNIA_MAX_BPM, ge=_MIN_SAFE_PACING_BPM, le=30.0
    )
    slowdown_factor: float = Field(default=0.75, gt=0.0, lt=1.0)


class ScgPttRequest(BaseModel):
    """Request body for sternal SCG ``R–AO`` interval, PPG ``PAT``, and true vascular ``PTT``."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    ecg_r_peak_times_s: list[float] = Field(..., min_length=1, max_length=4096)
    sampling_rate_hz: float = Field(..., gt=0.0, le=10_000.0)
    scg_z_g: list[float] | None = Field(default=None, min_length=4, max_length=65_536)
    ppg_signal: list[float] | None = Field(default=None, min_length=4, max_length=65_536)


@router.get("/profiles")
def cardiorespiratory_profiles() -> dict[str, Any]:
    """Return cardiorespiratory hardware reference profiles with honest transport status."""
    from fluctara.devices.cardiorespiratory.capnography import CAPNOGRAPHY_DEVICE_PROFILES
    from fluctara.devices.cardiorespiratory.dual_rip import RIP_DEVICE_PROFILES
    from fluctara.devices.cardiorespiratory.local_bcg import BCG_DEVICE_PROFILES

    return {
        "rip_profiles": [asdict(profile) for profile in RIP_DEVICE_PROFILES],
        "capnography_profiles": [asdict(profile) for profile in CAPNOGRAPHY_DEVICE_PROFILES],
        "bcg_profiles": [asdict(profile) for profile in BCG_DEVICE_PROFILES],
    }


@router.post("/rip")
def analyse_rip_route(
    req: DualRipRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Analyse dual-band thoracic and abdominal RIP thoracoabdominal phase synchrony."""
    require_biometric_choice(user_id)
    from fluctara.devices.cardiorespiratory.dual_rip import analyse_dual_rip

    try:
        result = analyse_dual_rip(
            req.thoracic,
            req.abdominal,
            sampling_rate_hz=req.sampling_rate_hz,
            ribcage_weight=req.ribcage_weight,
            abdomen_weight=req.abdomen_weight,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid dual-band RIP waveforms or parameters.",
        ) from exc
    return asdict(result)


@router.post("/capnography-guard")
def capnography_guard_route(
    req: CapnographyGuardRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Evaluate nasal capnography EtCO2 and return the advisory hypocapnia cadence ceiling."""
    require_biometric_choice(user_id)
    from fluctara.devices.cardiorespiratory.capnography import (
        analyse_capnogram,
        evaluate_hypocapnia_guard,
    )

    summary: CapnographySummary | None = None
    if req.co2_mmhg is not None:
        if req.sampling_rate_hz is None:
            raise HTTPException(
                status_code=400,
                detail="sampling_rate_hz is required when co2_mmhg waveform is supplied.",
            )
        try:
            summary = analyse_capnogram(req.co2_mmhg, sampling_rate_hz=req.sampling_rate_hz)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid capnography waveform samples or sampling rate.",
            ) from exc
        measured_etco2 = summary.etco2_mmhg
    else:
        if req.etco2_mmhg is None:
            raise HTTPException(
                status_code=400,
                detail="Supply either a co2_mmhg waveform or a scalar etco2_mmhg value.",
            )
        measured_etco2 = req.etco2_mmhg

    decision = evaluate_hypocapnia_guard(
        measured_etco2,
        req.requested_bpm,
        threshold_mmhg=req.threshold_mmhg,
        slowdown_cap_bpm=req.slowdown_cap_bpm,
        slowdown_factor=req.slowdown_factor,
    )
    return {
        "capnography": asdict(summary) if summary is not None else None,
        "guard": asdict(decision),
    }


@router.post("/scg-ptt")
def scg_ptt_route(
    req: ScgPttRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Extract sternal SCG ``R–AO`` interval, PPG ``PAT``, and joint true vascular ``PTT``."""
    require_biometric_choice(user_id)
    if req.scg_z_g is None and req.ppg_signal is None:
        raise HTTPException(
            status_code=400,
            detail="Supply at least one of scg_z_g or ppg_signal.",
        )
    from fluctara.devices.cardiorespiratory.scg_ptt import (
        extract_pulse_arrival_time,
        extract_scg_ppg_pulse_transit_time,
        extract_scg_r_ao_interval,
    )

    r_ao_result: ScgRAoResult | None = None
    pat_result: PatResult | None = None
    ptt_result: TruePttResult | None = None
    try:
        if req.scg_z_g is not None:
            r_ao_result = extract_scg_r_ao_interval(
                req.ecg_r_peak_times_s,
                req.scg_z_g,
                sampling_rate_hz=req.sampling_rate_hz,
            )
        if req.ppg_signal is not None:
            pat_result = extract_pulse_arrival_time(
                req.ecg_r_peak_times_s,
                req.ppg_signal,
                sampling_rate_hz=req.sampling_rate_hz,
            )
        if req.scg_z_g is not None and req.ppg_signal is not None:
            ptt_result = extract_scg_ppg_pulse_transit_time(
                req.ecg_r_peak_times_s,
                req.scg_z_g,
                req.ppg_signal,
                sampling_rate_hz=req.sampling_rate_hz,
            )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid SCG/PPG waveform or unpaired ECG R-peaks.",
        ) from exc
    return {
        "scg_r_ao": asdict(r_ao_result) if r_ao_result is not None else None,
        "pat": asdict(pat_result) if pat_result is not None else None,
        "ptt": asdict(ptt_result) if ptt_result is not None else None,
    }
