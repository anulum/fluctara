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
    user_id: str = Field("default_user")
    metric: str
    value: float = Field(..., ge=0.0, le=10.0)
    source: str = "user_input"
    metadata: dict[str, Any] | None = None


class BatchDataRequest(BaseModel):
    user_id: str = "default_user"
    data_points: list[dict[str, Any]]


class PredictionRequest(BaseModel):
    user_id: str = "default_user"
    prediction_types: list[str]
    features: dict[str, float]


class TrajectoryRequest(BaseModel):
    user_id: str = "default_user"
    prediction_type: str
    features: dict[str, float]
    days_ahead: int = Field(7, ge=1, le=30)


class RiskAssessmentRequest(BaseModel):
    user_id: str = "default_user"
    risk_type: str
    indicators: dict[str, float]


class RiskMonitorRequest(BaseModel):
    user_id: str = "default_user"
    risk_types: list[str] = Field(default_factory=lambda: ["burnout", "relapse"])
    indicators: dict[str, float]


class RecommendationRequest(BaseModel):
    user_id: str = "default_user"
    current_state: dict[str, float]
    goals: list[str]
    available_time: int = Field(30, ge=5, le=120)
    preferences: dict[str, Any] | None = None


class TrendAnalysisRequest(BaseModel):
    user_id: str = "default_user"
    metrics: list[str]
    window_days: int = Field(14, ge=7, le=90)


class InsightRequest(BaseModel):
    user_id: str = "default_user"
    features: dict[str, float]
