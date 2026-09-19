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
    """Tone of the template coach replies."""

    ENCOURAGING = "encouraging"
    ANALYTICAL = "analytical"
    MEDITATIVE = "meditative"
    SCIENTIFIC = "scientific"
    HOLISTIC = "holistic"


class AIModelProvider(StrEnum):
    """AI provider an operator can select; no provider is called."""

    OPENAI = "openai"
    ANTHROPIC = "anthropic"


class BirthDateRequest(BaseModel):
    """The caller's birth date in ISO format."""

    user_id: str = Field(..., min_length=1)
    birth_date: str = Field(..., description="Birth date in ISO format YYYY-MM-DD")


class BiometricContext(BaseModel):
    """Current biometric readings used to adjust recommendations and protocols."""

    model_config = ConfigDict(allow_inf_nan=False)
    heart_rate: float | None = 70.0
    hrv_rmssd: float | None = 40.0
    stress_index: float | None = 50.0
    focus_score: float | None = 50.0
    relaxation_score: float | None = 50.0


class RecommendationRequest(BaseModel):
    """Recommendation inputs for the caller: biometrics and preferred goals."""

    user_id: str = Field(..., min_length=1)
    current_biometrics: BiometricContext | None = None
    preferred_goals: list[str] | None = None


class ProtocolGenerationRequest(BaseModel):
    """Goal and current state for a template protocol."""

    goal: str = Field(..., min_length=1)
    user_id: str | None = None
    user_profile: dict[str, Any] | None = None
    current_state: BiometricContext | None = None


class SessionOutcomeRequest(BaseModel):
    """Outcome of one session: goal, protocol, effectiveness 0–100 and duration."""

    user_id: str = Field(..., min_length=1)
    goal: str
    protocol: str
    effectiveness: float = Field(..., ge=0.0, le=100.0)
    duration: int = Field(..., gt=0)
    biometrics: dict[str, Any] | None = None


class ChatRequest(BaseModel):
    """One chat message from the caller, at most 4 000 characters."""

    user_id: str = Field(..., min_length=1)
    message: str = Field(..., min_length=1, max_length=4000)
    style: str = "encouraging"
    context: dict[str, Any] | None = None


class APIKeyRequest(BaseModel):
    """Provider selection by an operator; the key is validated for length and not stored."""

    provider: str = Field(..., description="openai or anthropic")
    api_key: str = Field(..., min_length=10)


class ScheduleRecommendationRequest(BaseModel):
    """Days ahead (1–30) and fallback goals for the caller's schedule."""

    user_id: str
    days_ahead: int = Field(7, ge=1, le=30)
    goals: list[str] = Field(default_factory=lambda: ["focus", "relaxation", "meditation"])


class RealTimeAdjustRequest(BaseModel):
    """A running protocol, current biometrics and elapsed seconds."""

    session_id: str
    current_protocol: dict[str, Any]
    current_biometrics: BiometricContext
    elapsed_seconds: int = Field(..., ge=0)
