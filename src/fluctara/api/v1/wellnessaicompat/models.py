# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness AI Compat: Pydantic Request Models
"""Pydantic request models for the wellness-ai compat router."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

ShortText = Annotated[str, StringConstraints(max_length=64)]
Features = Annotated[dict[ShortText, float], Field(max_length=64)]


class _Body(BaseModel):
    """Request body refusing non-finite numbers."""

    model_config = ConfigDict(allow_inf_nan=False)


class DataRecordRequest(_Body):
    """One wellness value 0–10 for a supported metric; ``user_id`` may only name the caller."""

    user_id: str | None = None
    metric: str = Field(max_length=64)
    value: float = Field(..., ge=0.0, le=10.0)
    source: str = Field("user_input", max_length=64)
    metadata: dict[ShortText, Any] | None = Field(None, max_length=32)


class BatchDataRequest(_Body):
    """Up to 500 data points for the caller."""

    user_id: str | None = None
    data_points: list[dict[str, Any]] = Field(..., max_length=500)


class PredictionRequest(_Body):
    """Prediction types and the features the fixed-weight rules score."""

    user_id: str | None = None
    prediction_types: list[ShortText] = Field(max_length=16)
    features: Features


class TrajectoryRequest(_Body):
    """A rating to extrapolate from recorded history over 1–30 days; ``features`` are not used."""

    user_id: str | None = None
    prediction_type: str = Field(max_length=64)
    features: Features = Field(default_factory=dict)
    days_ahead: int = Field(7, ge=1, le=30)


class RiskAssessmentRequest(_Body):
    """One risk type and its indicators."""

    user_id: str | None = None
    risk_type: str = Field(max_length=64)
    indicators: Features


class RiskMonitorRequest(_Body):
    """Risk types to score together and their indicators."""

    user_id: str | None = None
    risk_types: list[ShortText] = Field(
        default_factory=lambda: ["burnout", "relapse"], max_length=8
    )
    indicators: Features


class RecommendationRequest(_Body):
    """Current state, goals and 5–120 minutes of available time."""

    user_id: str | None = None
    current_state: Features
    goals: list[ShortText] = Field(max_length=16)
    available_time: int = Field(30, ge=5, le=120)
    preferences: dict[ShortText, Any] | None = Field(None, max_length=32)


class TrendAnalysisRequest(_Body):
    """Metrics to analyse over the last 7–90 days."""

    user_id: str | None = None
    metrics: list[ShortText] = Field(max_length=16)
    window_days: int = Field(14, ge=7, le=90)


class InsightRequest(_Body):
    """Features for rule-based daily insights."""

    user_id: str | None = None
    features: Features
