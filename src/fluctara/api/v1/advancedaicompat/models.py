# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced AI Compat: Pydantic Request Models
"""Enums and Pydantic request models for the advanced-ai compat router."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class CoachingStyle(StrEnum):
    ENCOURAGING = "encouraging"
    ANALYTICAL = "analytical"
    MEDITATIVE = "meditative"
    SCIENTIFIC = "scientific"
    HOLISTIC = "holistic"


class AIModelProvider(StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"


class BirthDateRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    birth_date: str = Field(..., description="Birth date in ISO format YYYY-MM-DD")


class BiometricContext(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    heart_rate: float | None = 70.0
    hrv_rmssd: float | None = 40.0
    stress_index: float | None = 50.0
    focus_score: float | None = 50.0
    relaxation_score: float | None = 50.0


class RecommendationRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    current_biometrics: BiometricContext | None = None
    preferred_goals: list[str] | None = None


class ProtocolGenerationRequest(BaseModel):
    goal: str = Field(..., min_length=1)
    user_id: str | None = None
    user_profile: dict[str, Any] | None = None
    current_state: BiometricContext | None = None


class SessionOutcomeRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    goal: str
    protocol: str
    effectiveness: float = Field(..., ge=0.0, le=100.0)
    duration: int = Field(..., gt=0)
    biometrics: dict[str, Any] | None = None


class ChatRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    message: str = Field(..., min_length=1)
    style: str = "encouraging"
    context: dict[str, Any] | None = None


class APIKeyRequest(BaseModel):
    provider: str = Field(..., description="openai or anthropic")
    api_key: str = Field(..., min_length=10)


class ScheduleRecommendationRequest(BaseModel):
    user_id: str
    days_ahead: int = Field(7, ge=1, le=30)
    goals: list[str] = Field(default_factory=lambda: ["focus", "relaxation", "meditation"])


class RealTimeAdjustRequest(BaseModel):
    session_id: str
    current_protocol: dict[str, Any]
    current_biometrics: BiometricContext
    elapsed_seconds: int = Field(..., ge=0)
