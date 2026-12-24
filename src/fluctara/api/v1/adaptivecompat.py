# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive Compatibility
"""Standalone-compatible adaptive entrainment routes.

The default EEG source is a deterministic simulation. EEG supplied by the client is a
person's reading, so a baseline with ``eeg_samples`` and a sample with ``eeg_data`` need
the explicit ``PUR-BIOMETRIC`` choice and otherwise answer 403 ``privacy_choice_required``;
the simulated path does not. Withdrawing the choice drops the caller's sessions
(:func:`fluctara.intelligence.adaptive_session_compat.forget_adaptive_sessions`).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.intelligence.adaptive_session_compat import (
    AdaptationMode,
    AdaptiveSessionCompatibilityService,
    AdaptiveSessionNotFoundError,
    AdaptiveSessionRefusal,
    AdaptiveSessionStopped,
    get_adaptive_session_service,
)

router = APIRouter(prefix="/api/v2/adaptive", tags=["adaptive"])


class CreateSessionRequest(BaseModel):
    """Identify a session and set its target band, frequency, mode and starting intensity."""

    model_config = ConfigDict(allow_inf_nan=False)
    session_id: str = Field(min_length=1, pattern=r"^[^/\x00-\x1f\x7f]+$")
    target_frequency: float = Field(gt=0)
    target_band: str
    adaptation_mode: AdaptationMode = AdaptationMode.MODERATE
    initial_intensity: float = Field(default=0.5, ge=0.0, le=1.0)

    @field_validator("session_id")
    @classmethod
    def reject_dot_segments(cls, value: str) -> str:
        """Keep URL resolution from changing the session path before dispatch."""
        if value in {".", ".."}:
            raise ValueError("Session identifier cannot be a URL dot segment")
        return value


class BaselineRequest(BaseModel):
    """Supply EEG snapshots or request one to 300 seconds of simulated readings."""

    session_id: str | None = None
    duration_seconds: int = Field(default=30, gt=0, le=300)
    eeg_samples: list[dict[str, Any]] | None = None


class SampleRequest(BaseModel):
    """Supply one EEG reading or leave it empty for a simulated snapshot."""

    session_id: str | None = None
    eeg_data: dict[str, Any] | None = None


class ResponsivenessRequest(BaseModel):
    """Set simulator responsiveness from zero to one for the session in the URL."""

    session_id: str | None = None
    level: float = Field(ge=0.0, le=1.0)


def _service() -> AdaptiveSessionCompatibilityService:
    """Resolve the process-local service shared by these routes."""
    return get_adaptive_session_service()


def _as_http_error(exc: AdaptiveSessionNotFoundError | AdaptiveSessionRefusal) -> HTTPException:
    """Map session and input refusals to their HTTP responses.

    Parameters
    ----------
    exc : AdaptiveSessionNotFoundError | AdaptiveSessionRefusal
        The service's caller-safe refusal.

    Returns
    -------
    HTTPException
        404 with a fixed sentence for a missing session (the same for a foreign one),
        409 for a stopped session or 400 for invalid input.
    """
    if isinstance(exc, AdaptiveSessionNotFoundError):
        return HTTPException(status_code=404, detail="Adaptive session not found.")
    if isinstance(exc, AdaptiveSessionStopped):
        return HTTPException(status_code=409, detail=AdaptiveSessionStopped.detail)
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/status")
def get_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """List modes and features and count only the caller's unfinished sessions."""
    return _service().status_payload(owner=user_id)


@router.post("/session/create")
def create_session(
    request: CreateSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a session or replace the caller's previous session with the same identifier."""
    try:
        session = _service().create_session(**request.model_dump(), owner=user_id)
    except (AdaptiveSessionNotFoundError, AdaptiveSessionRefusal) as exc:
        raise _as_http_error(exc) from exc
    return session.to_dict()


@router.post("/session/{session_id}/start")
def start_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Begin ramping up at the current frequency and responsiveness."""
    try:
        return _service().start_session(session_id, owner=user_id)
    except (AdaptiveSessionNotFoundError, AdaptiveSessionRefusal) as exc:
        raise _as_http_error(exc) from exc


@router.post("/session/{session_id}/baseline")
def collect_baseline(
    session_id: str,
    request: BaselineRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Set the baseline from supplied EEG (needs the biometric choice) or the simulation."""
    if request.eeg_samples:
        require_biometric_choice(user_id)
    try:
        return _service().collect_baseline(
            session_id=session_id,
            duration_seconds=request.duration_seconds,
            eeg_samples=request.eeg_samples,
            owner=user_id,
        )
    except (AdaptiveSessionNotFoundError, AdaptiveSessionRefusal) as exc:
        raise _as_http_error(exc) from exc


@router.post("/session/{session_id}/sample")
def process_sample(
    session_id: str,
    request: SampleRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Process supplied EEG (needs the biometric choice) or a simulated snapshot."""
    if request.eeg_data:
        require_biometric_choice(user_id)
    try:
        return _service().process_eeg_sample(
            session_id=session_id,
            eeg_data=request.eeg_data,
            owner=user_id,
        )
    except (AdaptiveSessionNotFoundError, AdaptiveSessionRefusal) as exc:
        raise _as_http_error(exc) from exc


@router.get("/session/{session_id}/state")
def get_session_state(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's session settings and progress without raw EEG history."""
    try:
        return _service().get_session_state(session_id, owner=user_id)
    except (AdaptiveSessionNotFoundError, AdaptiveSessionRefusal) as exc:
        raise _as_http_error(exc) from exc


@router.put("/session/{session_id}/responsiveness")
def set_responsiveness(
    session_id: str,
    request: ResponsivenessRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update simulator responsiveness for the caller's session."""
    try:
        return _service().set_responsiveness(session_id, request.level, owner=user_id)
    except (AdaptiveSessionNotFoundError, AdaptiveSessionRefusal) as exc:
        raise _as_http_error(exc) from exc


@router.post("/session/{session_id}/stop")
def stop_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Mark the session complete and return its summary and up to ten recent decisions."""
    try:
        return _service().stop_session(session_id, owner=user_id)
    except (AdaptiveSessionNotFoundError, AdaptiveSessionRefusal) as exc:
        raise _as_http_error(exc) from exc


@router.get("/frequency-bands")
def get_frequency_bands() -> dict[str, Any]:
    """List supported frequency ranges and their associated targets."""
    return _service().frequency_bands_payload()
