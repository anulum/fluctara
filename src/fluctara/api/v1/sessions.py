# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sessions
"""REST routes for session persistence."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.api.v1.plan_access import visible_since
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.db.deps import Session as DBSession
from fluctara.db.deps import get_db
from fluctara.first_use import made_once

if TYPE_CHECKING:
    from fluctara.db.sessions import RecordingSample, SessionStore

router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])

_NonBlankStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
_EVSGrade = Literal["A", "B", "C", "D", "F"]

_store: SessionStore | None = None


@made_once
def get_store() -> SessionStore:
    """Return the process-wide SQLite session store, opening it on first use."""
    global _store
    if _store is None:
        from fluctara.config import sibling_db_path
        from fluctara.db.sessions import SessionStore

        _store = SessionStore(db_path=sibling_db_path("sessions.db"))
    return _store


def set_store(store: SessionStore) -> None:
    """Replace the process-wide SQLite session store with ``store``."""
    global _store
    _store = store


def _owned_session_or_404(s: SessionStore, session_id: str, user_id: str) -> Any:
    """Return a session the caller may access, else raise 404.

    A caller reaches their own sessions and legacy unattributed ones
    (``user_id is None``, which are claimable); another account's session is
    hidden behind a 404 so the endpoint never confirms it exists. Recording
    telemetry carries biometrics (HRV, heart rate, EEG), so this gate guards
    every read, delete and append — not just updates.
    """
    session = s.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")
    if session.user_id is not None and session.user_id != user_id:
        raise HTTPException(status_code=404, detail="session not found")
    return session


class CreateSessionRequest(BaseModel):
    """Request body for opening a persisted session record."""

    model_config = ConfigDict(strict=True)
    protocol_id: _NonBlankStr | None = None
    state: dict[str, Any] | None = None


class UpdateSessionRequest(BaseModel):
    """Request body for patching session progress, state, or final EVS summary."""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    duration_s: float | None = Field(default=None, ge=0.0)
    evs_grade: _EVSGrade | None = None
    evs_avg: float | None = Field(default=None, ge=0.0, le=100.0)
    evs_peak: float | None = Field(default=None, ge=0.0, le=100.0)
    state: dict[str, Any] | None = None


class RecordingSampleRequest(BaseModel):
    """Single timestamped telemetry sample from the frontend."""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    t_s: float = Field(ge=0.0)
    evs_score: float | None = Field(default=None, ge=0.0, le=100.0)
    evs_verified: bool = False
    phase_name: _NonBlankStr | None = None
    target_hz: float | None = Field(default=None, ge=0.0)
    carrier_hz: float | None = Field(default=None, ge=0.0)
    intensity: float | None = Field(default=None, ge=0.0, le=1.0)
    hrv_rmssd: float | None = Field(default=None, ge=0.0)
    hrv_coherence: float | None = Field(default=None, ge=0.0)
    heart_rate: float | None = Field(default=None, ge=0.0)
    eeg_delta: float | None = Field(default=None, ge=0.0)
    eeg_theta: float | None = Field(default=None, ge=0.0)
    eeg_alpha: float | None = Field(default=None, ge=0.0)
    eeg_beta: float | None = Field(default=None, ge=0.0)
    eeg_gamma: float | None = Field(default=None, ge=0.0)
    extra: dict[str, Any] | None = None


_READING_FIELDS = (
    "evs_score",
    "hrv_rmssd",
    "hrv_coherence",
    "heart_rate",
    "eeg_delta",
    "eeg_theta",
    "eeg_alpha",
    "eeg_beta",
    "eeg_gamma",
)
"""Recording sample fields that carry a reading or a score computed from one."""


def forget_session_recordings(user_id: str, db: DBSession) -> int:
    """Clear the owner's samples, session scores and downstream learning."""
    from fluctara.privacy.session_evs import forget_session_learning

    removed = get_store().forget_recordings(user_id)
    return removed + forget_session_learning(user_id, db)


class RecordingBatchRequest(BaseModel):
    """Non-empty batch of timestamped telemetry samples."""

    model_config = ConfigDict(strict=True)
    samples: list[RecordingSampleRequest] = Field(min_length=1)


@router.post("", summary="Create a session")
async def create_session(
    body: CreateSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Open a new session attributed to the caller, optionally tied to a protocol."""
    s = get_store()
    session = s.create(protocol_id=body.protocol_id, state=body.state, user_id=user_id)
    return s.to_dict(session)


@router.get("", summary="List recent sessions")
async def list_sessions(
    limit: ListLimit = 20,
    user_id: str = Depends(get_current_user_id),
    since: Annotated[datetime | None, Depends(visible_since)] = None,
) -> Any:
    """Return the caller's own most recent sessions within the window of the plan."""
    s = get_store()
    return [s.to_dict(sess) for sess in s.list_recent_for_user(user_id, limit, since)]


@router.get("/{session_id}", summary="Get a session")
async def get_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Fetch one of the caller's sessions by id (404 if missing or not theirs)."""
    s = get_store()
    return s.to_dict(_owned_session_or_404(s, session_id, user_id))


@router.patch("/{session_id}", summary="Update a session")
def update_session(
    session_id: str,
    body: UpdateSessionRequest,
    user_id: str = Depends(get_current_user_id),
    db: DBSession = Depends(get_db),
) -> Any:
    """Update session progress and score.

    Update a session's progress/score. When a final ``evs_avg`` arrives, the outcome
    is fed once into the recommender, optimiser and predictor. Only the owner may
    update a session.
    """
    s = get_store()
    scored = any(value is not None for value in (body.evs_avg, body.evs_peak, body.evs_grade))
    with s.score_transaction() if scored else nullcontext():
        existing = _owned_session_or_404(s, session_id, user_id)

        if scored:
            if existing.user_id is None:
                raise HTTPException(status_code=404, detail="session not found")
            require_biometric_choice(user_id)
        session = s.update(
            session_id,
            duration_s=body.duration_s,
            evs_grade=body.evs_grade,
            evs_avg=body.evs_avg,
            evs_peak=body.evs_peak,
            state=body.state,
        )
        assert session is not None  # existence checked above

        # On completion (a final score arrives) feed the intelligence engines once.
        already_fed = existing.state.get("intelligence_fed") or session.state.get(
            "intelligence_fed"
        )
        if body.evs_avg is not None and not already_fed:
            from fluctara.intelligence.session_feed import feed_completed_session

            feed_completed_session(db, s, session)
            s.update(session_id, state={**session.state, "intelligence_fed": True})
            session = s.get(session_id)
            assert session is not None

        return s.to_dict(session)


@router.delete("/{session_id}", summary="Delete a session")
async def delete_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Delete one of the caller's sessions and its recording."""
    s = get_store()
    _owned_session_or_404(s, session_id, user_id)
    s.delete(session_id)
    return {"status": "deleted"}


# ── Recording endpoints ──────────────────────────────────────────


def _to_recording_sample(r: RecordingSampleRequest) -> RecordingSample:
    """Convert a validated ``RecordingSampleRequest`` into a store ``RecordingSample``."""
    from fluctara.db.sessions import RecordingSample as RS

    return RS(
        t_s=r.t_s,
        evs_score=r.evs_score,
        evs_verified=r.evs_verified,
        phase_name=r.phase_name,
        target_hz=r.target_hz,
        carrier_hz=r.carrier_hz,
        intensity=r.intensity,
        hrv_rmssd=r.hrv_rmssd,
        hrv_coherence=r.hrv_coherence,
        heart_rate=r.heart_rate,
        eeg_delta=r.eeg_delta,
        eeg_theta=r.eeg_theta,
        eeg_alpha=r.eeg_alpha,
        eeg_beta=r.eeg_beta,
        eeg_gamma=r.eeg_gamma,
        extra=r.extra or {},
    )


@router.post("/{session_id}/recording", summary="Append recording telemetry")
def add_recording_batch(
    session_id: str,
    body: RecordingBatchRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Append a batch of telemetry samples to the caller's session recording.

    Samples with readings or non-empty metadata require an attributed session.
    Reserve the writer before checking consent so withdrawal cannot purge
    ahead of this batch.
    """
    # Extension keys and nested values have no protocol schema. Treat the
    # entire batch as sensitive when even one sample carries such data.
    measured = any(
        sample.extra or any(getattr(sample, name) is not None for name in _READING_FIELDS)
        for sample in body.samples
    )
    s = get_store()
    with s.score_transaction():
        if measured:
            require_biometric_choice(user_id)
        session = _owned_session_or_404(s, session_id, user_id)
        if measured and session.user_id is None:
            raise HTTPException(status_code=404, detail="session not found")
        samples = [_to_recording_sample(r) for r in body.samples]
        count = s.add_recording_batch(session_id, samples)
    return {"session_id": session_id, "samples_added": count}


@router.get("/{session_id}/recording", summary="Get the recording timeline")
async def get_recording(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Retrieve the full recording timeline for replay (caller's session only)."""
    s = get_store()
    _owned_session_or_404(s, session_id, user_id)
    samples = s.get_recording(session_id)
    return {
        "session_id": session_id,
        "sample_count": len(samples),
        "duration_s": samples[-1].t_s if samples else 0.0,
        "samples": [s.recording_sample_to_dict(sample) for sample in samples],
    }


@router.get("/{session_id}/recording/summary", summary="Get recording metadata")
async def recording_summary(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Get recording metadata (no sample data) for the caller's session."""
    s = get_store()
    _owned_session_or_404(s, session_id, user_id)
    count = s.recording_sample_count(session_id)
    recording = s.get_recording(session_id) if count > 0 else []
    return {
        "session_id": session_id,
        "sample_count": count,
        "duration_s": recording[-1].t_s if recording else 0.0,
        "has_recording": count > 0,
    }


@router.delete("/{session_id}/recording", summary="Delete the recording")
async def delete_recording(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Delete all recording samples for the caller's session."""
    s = get_store()
    _owned_session_or_404(s, session_id, user_id)
    deleted = s.delete_recording(session_id)
    return {"session_id": session_id, "samples_deleted": deleted}
