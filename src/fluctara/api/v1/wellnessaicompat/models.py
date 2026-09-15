# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness AI Compat: Pydantic Request Models
"""Pydantic request models for the wellness-ai compat router."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class DataRecordRequest(BaseModel):
    """One wellness value 0–10 for a supported metric; ``user_id`` may only name the caller."""

    user_id: str | None = None
    metric: str
    value: float = Field(..., ge=0.0, le=10.0)
    source: str = "user_input"
    metadata: dict[str, Any] | None = None


class BatchDataRequest(BaseModel):
    """Up to 500 data points for the caller."""

    user_id: str | None = None
    data_points: list[dict[str, Any]] = Field(..., max_length=500)


class PredictionRequest(BaseModel):
    """Prediction types and the features they are scored from."""

    user_id: str | None = None
    prediction_types: list[str]
    features: dict[str, float]


class TrajectoryRequest(BaseModel):
    """One prediction type, its features and 1–30 days ahead."""

    user_id: str | None = None
    prediction_type: str
    features: dict[str, float]
    days_ahead: int = Field(7, ge=1, le=30)


class RiskAssessmentRequest(BaseModel):
    """One risk type and its indicators."""

    user_id: str | None = None
    risk_type: str
    indicators: dict[str, float]


class RiskMonitorRequest(BaseModel):
    """Risk types to score together and their indicators."""

    user_id: str | None = None
    risk_types: list[str] = Field(default_factory=lambda: ["burnout", "relapse"])
    indicators: dict[str, float]


class RecommendationRequest(BaseModel):
    """Current state, goals and 5–120 minutes of available time."""

    user_id: str | None = None
    current_state: dict[str, float]
    goals: list[str]
    available_time: int = Field(30, ge=5, le=120)
    preferences: dict[str, Any] | None = None


class TrendAnalysisRequest(BaseModel):
    """Metrics to compare and a 7–90 day window label."""

    user_id: str | None = None
    metrics: list[str]
    window_days: int = Field(14, ge=7, le=90)


class InsightRequest(BaseModel):
    """Features for rule-based daily insights."""

    user_id: str | None = None
    features: dict[str, float]
