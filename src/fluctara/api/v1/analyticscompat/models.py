# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Analytics Compat: Enums & Request Models
"""Enums and Pydantic request models for the analytics compat router."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class TimeRange(StrEnum):
    TODAY = "today"
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"
    ALL_TIME = "all_time"


class MetricType(StrEnum):
    SESSION_COUNT = "session_count"
    TOTAL_DURATION = "total_duration"
    EFFECTIVENESS = "effectiveness"
    ENGAGEMENT = "engagement"
    CONSISTENCY = "consistency"
    IMPROVEMENT_RATE = "improvement_rate"


class ChartType(StrEnum):
    LINE = "line"
    BAR = "bar"
    AREA = "area"
    HEATMAP = "heatmap"


class GoalType(StrEnum):
    SESSIONS_PER_WEEK = "sessions_per_week"
    MINUTES_PER_WEEK = "minutes_per_week"
    STREAK = "streak"
    EFFECTIVENESS = "effectiveness"


class InsightType(StrEnum):
    STREAK_MILESTONE = "streak_milestone"
    CONSISTENCY_ALERT = "consistency_alert"
    EFFECTIVENESS_TREND = "effectiveness_trend"
    PROTOCOL_DISCOVERY = "protocol_discovery"


class InsightPriority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RecordSessionRequest(BaseModel):
    user_id: str
    protocol_type: str
    scpn_layers: list[int] = Field(default_factory=list)
    started_at: datetime
    ended_at: datetime
    duration_seconds: int = Field(..., ge=0)
    completed: bool = True
    pre_rating: int | None = Field(None, ge=1, le=10)
    post_rating: int | None = Field(None, ge=1, le=10)
    biometrics: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    notes: str | None = None


class CreateGoalRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    user_id: str
    goal_type: str
    target_value: float = Field(..., ge=0.0)
    unit: str
    target_date: datetime


class UpdateGoalProgressRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    current_value: float = Field(..., ge=0.0)


class ChartDataRequest(BaseModel):
    user_id: str
    chart_type: str = "line"
    metric: str = "session_count"
    time_range: str = "month"
