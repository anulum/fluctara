# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Coach Compat: Request Models
"""Pydantic request models for the v2 and v3 coach compat routers."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class StateAssessment(BaseModel):
    energy_level: int = Field(..., ge=1, le=10)
    stress_level: int = Field(..., ge=1, le=10)
    focus_level: int = Field(..., ge=1, le=10)
    mood_level: int = Field(..., ge=1, le=10)
    sleep_quality: int | None = Field(None, ge=1, le=10)
    notes: str | None = Field(None, max_length=500)


class BiometricData(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    hrv_rmssd: float | None = None
    hrv_sdnn: float | None = None
    heart_rate: float | None = None
    body_battery: float | None = Field(None, ge=0.0, le=100.0)
    recovery_score: float | None = Field(None, ge=0.0, le=100.0)


class RecommendationRequest(BaseModel):
    user_id: str = "default"
    state_assessment: StateAssessment | None = None
    biometrics: BiometricData | None = None
    requested_goal: str | None = None
    num_recommendations: int = Field(3, ge=1, le=5)


class SessionRecordRequest(BaseModel):
    user_id: str = "default"
    goal: str
    protocol: str
    duration_minutes: int = Field(..., ge=1, le=180)
    frequency_hz: float = Field(..., ge=0.5, le=100.0)
    completed: bool = True
    notes: str | None = None


class EffectivenessRating(BaseModel):
    user_id: str = "default"
    goal_or_protocol: str
    rating: int = Field(..., ge=1, le=5)
    relaxation_achieved: int | None = Field(None, ge=1, le=10)
    focus_achieved: int | None = Field(None, ge=1, le=10)
    sleep_quality_after: int | None = Field(None, ge=1, le=10)
    would_use_again: bool | None = None
    feedback: str | None = Field(None, max_length=1000)


class PreferenceUpdate(BaseModel):
    user_id: str = "default"
    preferred_goals: list[str] | None = None
    preferred_duration: int | None = Field(None, ge=5, le=120)
    sensitivity_level: str | None = Field(None, pattern="^(low|medium|high)$")
    time_preferences: dict[str, list[str]] | None = None


class V3RecordSessionRequest(BaseModel):
    frequency_hz: float = Field(..., ge=0.5, le=100.0)
    duration_min: int = Field(..., ge=1, le=120)
    attractor: str = "rossler"
    evs_score: float = Field(..., ge=0.0, le=100.0)
    evs_grade: str = "C"
    goal: str = "general"
    closed_loop_adaptations: int = 0
