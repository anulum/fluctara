# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Coach Compat: Request Models
"""Pydantic request models for the v2 and v3 coach compat routers.

A ``user_id`` in a request body may only name the signed-in account; ``None`` means
the caller. Free-text fields that are stored with a record are length-bounded.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

#: Time-of-day label such as ``morning``; it keys a list of goals in the profile.
_TimeSlot = Annotated[str, Field(max_length=32)]
#: Goals preferred in one time slot.
_SlotGoals = Annotated[list[Annotated[str, Field(max_length=64)]], Field(max_length=32)]


class StateAssessment(BaseModel):
    """Self-reported energy, stress, focus and mood on a 1–10 scale."""

    energy_level: int = Field(..., ge=1, le=10)
    stress_level: int = Field(..., ge=1, le=10)
    focus_level: int = Field(..., ge=1, le=10)
    mood_level: int = Field(..., ge=1, le=10)
    sleep_quality: int | None = Field(None, ge=1, le=10)
    notes: str | None = Field(None, max_length=500)


class BiometricData(BaseModel):
    """Optional wearable readings; body battery and recovery score are 0–100."""

    model_config = ConfigDict(allow_inf_nan=False)
    hrv_rmssd: float | None = None
    hrv_sdnn: float | None = None
    heart_rate: float | None = None
    body_battery: float | None = Field(None, ge=0.0, le=100.0)
    recovery_score: float | None = Field(None, ge=0.0, le=100.0)


class RecommendationRequest(BaseModel):
    """State, readings and an optional goal for 1–5 ranked recommendations."""

    user_id: str | None = None
    state_assessment: StateAssessment | None = None
    biometrics: BiometricData | None = None
    requested_goal: str | None = None
    num_recommendations: int = Field(3, ge=1, le=5)


class SessionRecordRequest(BaseModel):
    """One completed or abandoned v2 session: goal, protocol, duration and frequency."""

    user_id: str | None = None
    goal: str
    protocol: str = Field(..., max_length=128)
    duration_minutes: int = Field(..., ge=1, le=180)
    frequency_hz: float = Field(..., ge=0.5, le=100.0)
    completed: bool = True
    notes: str | None = Field(None, max_length=500)


class EffectivenessRating(BaseModel):
    """A 1–5 rating of a goal or protocol with optional 1–10 outcome scores."""

    user_id: str | None = None
    goal_or_protocol: str = Field(..., max_length=128)
    rating: int = Field(..., ge=1, le=5)
    relaxation_achieved: int | None = Field(None, ge=1, le=10)
    focus_achieved: int | None = Field(None, ge=1, le=10)
    sleep_quality_after: int | None = Field(None, ge=1, le=10)
    would_use_again: bool | None = None
    feedback: str | None = Field(None, max_length=1000)


class PreferenceUpdate(BaseModel):
    """Fields to change in the caller's coach profile; ``None`` leaves a field as is."""

    user_id: str | None = None
    preferred_goals: list[str] | None = Field(None, max_length=32)
    preferred_duration: int | None = Field(None, ge=5, le=120)
    sensitivity_level: str | None = Field(None, pattern="^(low|medium|high)$")
    time_preferences: dict[_TimeSlot, _SlotGoals] | None = Field(None, max_length=32)


class V3RecordSessionRequest(BaseModel):
    """One v3 session with its EVS score (0–100) and grade."""

    frequency_hz: float = Field(..., ge=0.5, le=100.0)
    duration_min: int = Field(..., ge=1, le=120)
    attractor: str = Field("rossler", max_length=64)
    evs_score: float = Field(..., ge=0.0, le=100.0)
    evs_grade: str = Field("C", max_length=8)
    goal: str = Field("general", max_length=64)
    closed_loop_adaptations: int = Field(0, ge=0)
