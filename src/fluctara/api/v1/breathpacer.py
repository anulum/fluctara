# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Breath Pacer Compatibility
"""CCW Standalone breath-pacer compatibility routes."""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1._breath_choice import pacer_choice
from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import (
    get_rights_store,
    require_biometric_choice,
    require_processing_allowed,
)
from fluctara.db.deps import Session, get_db
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION, ProcessingAction, notice_version_for
from fluctara.privacy.rights import ProcessingGate, RightsJobStore
from fluctara.privacy.score_retention import score_write
from fluctara.protocols.breath_pacer_compat import (
    RESONANCE_FREQ_DEFAULT,
    RESONANCE_FREQ_MAX,
    RESONANCE_FREQ_MIN,
    get_breath_pacer_compat_service,
)

if TYPE_CHECKING:
    from fluctara.protocols.breath_persistence import BreathResonanceStore

router = APIRouter(prefix="/api/v2/breath-pacer", tags=["breath-pacer"])


def _resonance_store(db: Session = Depends(get_db)) -> BreathResonanceStore:
    """Return a durable per-user resonance-frequency store for this request.

    The persistence import is deferred so importing this route module does not pull
    in the database layer eagerly.
    """
    from fluctara.protocols.breath_persistence import BreathResonanceStore

    return BreathResonanceStore(db)


def _require_self(claimed: str, caller: str) -> None:
    """Bind a client-supplied ``user_id`` to the authenticated caller.

    The routes carry the target ``user_id`` in the path or query behind the global
    ``AuthMiddleware``; without this check any caller could name another account's id
    to read or overwrite its stored resonance frequency, or drive a resonance test
    that writes to it. A mismatch is refused; the named account is neither confirmed
    nor denied.
    """
    if claimed != caller:
        raise HTTPException(403, "Forbidden")


class HRVUpdate(BaseModel):
    """Finite heart-beat interval readings submitted to a pacer or resonance sweep."""

    model_config = ConfigDict(allow_inf_nan=False)
    rr_intervals: list[float] = Field(..., min_length=2, max_length=4096)
    heart_rate: float | None = None
    timestamp: float | None = None


class BreathSessionConfig(BaseModel):
    """Parameters for starting a guided breathing pacer session."""

    model_config = ConfigDict(allow_inf_nan=False)
    pattern_id: str = "coherence"
    duration_minutes: float = Field(5.0, gt=0.0, le=60.0)
    custom_inhale: float | None = Field(None, gt=0.0, le=30.0)
    custom_hold_in: float | None = Field(None, ge=0.0, le=30.0)
    custom_exhale: float | None = Field(None, gt=0.0, le=30.0)
    custom_hold_out: float | None = Field(None, ge=0.0, le=30.0)
    enable_audio_cues: bool = True
    enable_haptic_cues: bool = False
    target_coherence: float = Field(0.7, ge=0.0, le=1.0)


class ResonanceTestConfig(BaseModel):
    """Parameters for starting an HRV resonance-frequency sweep."""

    model_config = ConfigDict(allow_inf_nan=False)
    test_duration_per_frequency_seconds: float = Field(120.0, gt=0.0)
    frequencies_to_test: list[float] | None = Field(None, max_length=32)
    baseline_duration_seconds: float = Field(60.0, gt=0.0)


@router.get("/status")
def get_breath_pacer_status() -> dict[str, Any]:
    """Return service status and capabilities for the breath-pacer surface."""
    return get_breath_pacer_compat_service().status()


@router.get("/patterns")
def get_breath_patterns() -> dict[str, Any]:
    """List all documented breathing patterns and their citations."""
    return get_breath_pacer_compat_service().get_all_patterns()


@router.get("/patterns/{pattern_id}")
def get_breath_pattern(pattern_id: str) -> dict[str, Any]:
    """Return one breathing pattern by identifier, or 404 when absent."""
    pattern = get_breath_pacer_compat_service().get_pattern(pattern_id)
    if pattern is None:
        raise HTTPException(status_code=404, detail=f"Pattern '{pattern_id}' not found")
    return pattern


@router.post("/session/start")
def start_breath_session(
    config: BreathSessionConfig,
    user_id: str | None = Query(default=None),
    caller_id: str = Depends(get_current_user_id),
    store: BreathResonanceStore = Depends(_resonance_store),
) -> dict[str, Any]:
    """Start an owner-bound breathing pacer session, optionally using stored resonance."""
    if user_id is not None:
        _require_self(user_id, caller_id)
    return get_breath_pacer_compat_service().create_session(
        pattern_id=config.pattern_id,
        duration_minutes=config.duration_minutes,
        custom_inhale=config.custom_inhale,
        custom_hold_in=config.custom_hold_in,
        custom_exhale=config.custom_exhale,
        custom_hold_out=config.custom_hold_out,
        user_id=user_id,
        owner=caller_id,
        store=store,
    )


@router.get("/session/{session_id}")
def get_session_state(
    session_id: str, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Return live phase and coherence state for an owned pacer session, else 404."""
    service = get_breath_pacer_compat_service()
    with pacer_choice(caller_id, partial(service.align_session_choice, session_id, caller_id)):
        state = service.get_session_state(session_id, caller_id)
    if state is None:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
    return state


@router.post("/session/{session_id}/hrv")
def update_session_hrv(
    session_id: str, hrv_data: HRVUpdate, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Score the caller's beats in a pacer session; they need the biometric choice."""
    # Reject unconsented input before acquiring the shared service. The locked
    # window also checks for decisions made while waiting or scoring.
    require_biometric_choice(caller_id)
    service = get_breath_pacer_compat_service()
    with pacer_choice(
        caller_id, partial(service.align_session_choice, session_id, caller_id), scoring=True
    ):
        result = service.update_hrv(session_id, hrv_data.rr_intervals, caller_id)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.post("/session/{session_id}/pause")
def pause_session(session_id: str, caller_id: str = Depends(get_current_user_id)) -> dict[str, str]:
    """Pause an active pacer session owned by the caller, or return 400."""
    if not get_breath_pacer_compat_service().pause_session(session_id, caller_id):
        raise HTTPException(status_code=400, detail="Cannot pause session")
    return {"status": "paused", "session_id": session_id}


@router.post("/session/{session_id}/resume")
def resume_session(
    session_id: str, caller_id: str = Depends(get_current_user_id)
) -> dict[str, str]:
    """Resume a paused pacer session owned by the caller, or return 400."""
    if not get_breath_pacer_compat_service().resume_session(session_id, caller_id):
        raise HTTPException(status_code=400, detail="Cannot resume session")
    return {"status": "resumed", "session_id": session_id}


@router.post("/session/{session_id}/stop")
def stop_session(session_id: str, caller_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Stop an owned pacer session and return its summary, or 404 when absent."""
    service = get_breath_pacer_compat_service()
    with pacer_choice(caller_id, partial(service.align_session_choice, session_id, caller_id)):
        summary = service.stop_session(session_id, caller_id)
    if summary is None:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
    return summary


@router.post("/resonance/test/start")
def start_resonance_test(
    config: ResonanceTestConfig,
    user_id: str | None = Query(default=None),
    caller_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start an owner-bound HRV resonance-frequency sweep."""
    if user_id is not None:
        _require_self(user_id, caller_id)
    return get_breath_pacer_compat_service().start_resonance_test(
        duration_per_freq_seconds=config.test_duration_per_frequency_seconds,
        frequencies_to_test=config.frequencies_to_test,
        baseline_duration_seconds=config.baseline_duration_seconds,
        user_id=user_id,
        owner=caller_id,
    )


@router.get("/resonance/test/{test_id}")
def get_resonance_test_state(
    test_id: str, caller_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Return current phase and measured frequencies for an owned resonance test."""
    with score_write(caller_id, False):
        service = get_breath_pacer_compat_service()
        sequence = get_rights_store().latest_grant_sequence(caller_id, "PUR-BIOMETRIC")
        service.align_sweep_choice(test_id, caller_id, sequence)
        state = service.get_resonance_test_state(test_id, caller_id)
    if state is None:
        raise HTTPException(status_code=404, detail=f"Test '{test_id}' not found")
    return state


def _verify_sweep_choice(
    caller: str, test_id: str, rights: RightsJobStore, sequence: int | None
) -> None:
    """Discard the old window and refuse the result if consent changed during scoring."""
    purpose = "PUR-BIOMETRIC"
    current = rights.latest_grant_sequence(caller, purpose)
    if current != sequence:
        get_breath_pacer_compat_service().align_sweep_choice(test_id, caller, current)
    require_processing_allowed(caller, purpose, ProcessingAction.COLLECT, rights)
    if current != sequence:
        raise HTTPException(
            403,
            detail={
                "code": "privacy_choice_required",
                "purpose": purpose,
                "reason": "choice_changed",
                "notice_version": notice_version_for(purpose),
                "registry_version": PURPOSE_REGISTRY_VERSION,
            },
        )


def _may_personalise(caller: str, rights: RightsJobStore) -> bool:
    """Only an active personalisation grant permits keeping a biometric optimum."""
    purpose = "PUR-PERSONALISE"
    return (
        ProcessingGate(rights)
        .check(
            caller,
            purpose,
            notice_version_for(purpose),
            ProcessingAction.COLLECT,
            requested_subject_id=caller,
        )
        .allowed
    )


def _record_measured_resonance(caller_id: str, test_id: str, db: Session) -> None:
    """Put a fully measured sweep's optimum into the caller's calibration passport.

    Only a completed sweep in which every tested rate was measured counts as
    ``measured_hrv_sweep``; the caller's choices were checked before this call.
    """
    from datetime import UTC, datetime

    from fluctara.contracts.calibration_passport import (
        BreathResonanceComponent,
        BreathResonanceProvenance,
    )
    from fluctara.personalization.calibration_passport import CalibrationPassportService

    optimum = get_breath_pacer_compat_service().fully_measured_optimum(test_id, caller_id)
    if optimum is None:
        return
    CalibrationPassportService(db).record_measured(
        caller_id,
        breath_resonance=BreathResonanceComponent(
            frequency_hz=optimum,
            provenance=BreathResonanceProvenance.MEASURED_HRV_SWEEP,
            measured_at=datetime.now(UTC),
            source_record_id=f"breath.resonance-test:{test_id}",
        ),
    )


@router.post("/resonance/test/{test_id}/hrv")
def update_resonance_test_hrv(
    test_id: str,
    hrv_data: HRVUpdate,
    caller_id: str = Depends(get_current_user_id),
    store: BreathResonanceStore = Depends(_resonance_store),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Add heart-beat intervals to one step of the caller's resonance test.

    Heart beats are biometric, so the update needs the explicit ``PUR-BIOMETRIC`` choice
    (403 ``privacy_choice_required`` without it). The intervals are kept, and a completed test
    records the measured resonance rate, only while the personalisation choice is given too;
    otherwise the step is scored and forgotten. A refused update answers 400.
    """
    with score_write(caller_id, False):
        service = get_breath_pacer_compat_service()
        rights = get_rights_store()
        sequence = rights.latest_grant_sequence(caller_id, "PUR-BIOMETRIC")
        require_biometric_choice(caller_id)
        service.align_sweep_choice(test_id, caller_id, sequence)
        personalise = rights.latest_grant_sequence(caller_id, "PUR-PERSONALISE")
        result = service.update_resonance_test_hrv(
            test_id, hrv_data.rr_intervals, caller_id, remember=False
        )
        if "error" in result:
            raise HTTPException(status_code=400, detail=result["error"])
        if result["phase"] == "complete" and personalise is not None:
            with rights.hold_choices_for_write():
                _verify_sweep_choice(caller_id, test_id, rights, sequence)
                if rights.latest_grant_sequence(
                    caller_id, "PUR-PERSONALISE"
                ) == personalise and _may_personalise(caller_id, rights):
                    service.remember_sweep_rate(test_id, caller_id, store)
                    _record_measured_resonance(caller_id, test_id, db)
        else:
            _verify_sweep_choice(caller_id, test_id, rights, sequence)
        return result


@router.get("/resonance/user/{user_id}")
def get_user_resonance(
    user_id: str,
    caller_id: str = Depends(get_current_user_id),
    store: BreathResonanceStore = Depends(_resonance_store),
) -> dict[str, Any]:
    """Return the caller's stored or default breathing resonance frequency."""
    _require_self(user_id, caller_id)
    frequency = get_breath_pacer_compat_service().get_user_resonance_frequency(user_id, store)
    breaths_per_minute = frequency * 60.0
    inhale_seconds = round(30.0 / breaths_per_minute, 1)
    return {
        "user_id": user_id,
        "resonance_frequency_hz": frequency,
        "breaths_per_minute": round(breaths_per_minute, 1),
        "inhale_seconds": inhale_seconds,
        "exhale_seconds": inhale_seconds,
        "is_default": frequency == RESONANCE_FREQ_DEFAULT,
    }


@router.post("/resonance/user/{user_id}")
def set_user_resonance(
    user_id: str,
    frequency_hz: float = Query(..., ge=RESONANCE_FREQ_MIN, le=RESONANCE_FREQ_MAX),
    caller_id: str = Depends(get_current_user_id),
    store: BreathResonanceStore = Depends(_resonance_store),
) -> dict[str, Any]:
    """Persist a validated breathing resonance frequency for the caller."""
    _require_self(user_id, caller_id)
    get_breath_pacer_compat_service().set_user_resonance_frequency(user_id, frequency_hz, store)
    return {
        "user_id": user_id,
        "resonance_frequency_hz": frequency_hz,
        "breaths_per_minute": round(frequency_hz * 60.0, 1),
        "status": "saved",
    }


@router.get("/recommend")
def get_pattern_recommendation(
    goal: str = Query(...),
    user_id: str | None = Query(default=None),
    caller_id: str = Depends(get_current_user_id),
    store: BreathResonanceStore = Depends(_resonance_store),
) -> dict[str, Any]:
    """Recommend a cited breathing pattern for ``goal``, applying own resonance if requested."""
    if user_id is not None:
        _require_self(user_id, caller_id)
    return get_breath_pacer_compat_service().recommend_pattern(goal, user_id, store)
