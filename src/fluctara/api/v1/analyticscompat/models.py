# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Analytics Compat: Enums & Request Models
"""Enums and Pydantic request models for the analytics compat router."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TimeRange(StrEnum):
    """Rolling reporting windows and the complete retained history."""

    TODAY = "today"
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"
    ALL_TIME = "all_time"


class MetricType(StrEnum):
    """Quantities shared by charts, trends and the leaderboard."""

    SESSION_COUNT = "session_count"
    TOTAL_DURATION = "total_duration"
    EFFECTIVENESS = "effectiveness"
    ENGAGEMENT = "engagement"
    CONSISTENCY = "consistency"
    IMPROVEMENT_RATE = "improvement_rate"


class ChartType(StrEnum):
    """Supported chart presentation styles."""

    LINE = "line"
    BAR = "bar"
    AREA = "area"
    HEATMAP = "heatmap"


class GoalType(StrEnum):
    """Personal targets offered by the compatibility service."""

    SESSIONS_PER_WEEK = "sessions_per_week"
    MINUTES_PER_WEEK = "minutes_per_week"
    STREAK = "streak"
    EFFECTIVENESS = "effectiveness"


class InsightType(StrEnum):
    """Categories of account-level observations."""

    STREAK_MILESTONE = "streak_milestone"
    CONSISTENCY_ALERT = "consistency_alert"
    EFFECTIVENESS_TREND = "effectiveness_trend"
    PROTOCOL_DISCOVERY = "protocol_discovery"


class InsightPriority(StrEnum):
    """Display urgency for generated observations."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RecordSessionRequest(BaseModel):
    """A session interval with independently measured active time and optional readings."""

    user_id: str
    protocol_type: str
    scpn_layers: list[int] = Field(default_factory=list)
    started_at: datetime
    ended_at: datetime
    # Largest whole-second span representable by two Python datetimes.
    duration_seconds: int = Field(..., strict=True, ge=0, le=315_537_897_599)
    completed: bool = True
    pre_rating: int | None = Field(None, strict=True, ge=1, le=10)
    post_rating: int | None = Field(None, strict=True, ge=1, le=10)
    biometrics: dict[str, Annotated[float, Field(strict=True, allow_inf_nan=False)]] = Field(
        default_factory=dict
    )
    tags: list[str] = Field(default_factory=list)
    notes: str | None = None

    @model_validator(mode="after")
    def normalise_interval(self) -> RecordSessionRequest:
        """Store both endpoints in UTC and reject unrepresentable or reversed intervals."""
        try:
            self.started_at = _utc(self.started_at)
            self.ended_at = _utc(self.ended_at)
        except OverflowError as exc:
            raise ValueError("Session timestamp outside the UTC calendar") from exc
        if self.ended_at < self.started_at:
            raise ValueError("Session end precedes start")
        return self


def _utc(value: datetime) -> datetime:
    """Interpret a timestamp without an offset as UTC."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class CreateGoalRequest(BaseModel):
    """A dated personal target in the supplied units."""

    model_config = ConfigDict(allow_inf_nan=False)
    user_id: str
    goal_type: str
    target_value: float = Field(..., ge=0.0)
    unit: str
    target_date: datetime


class UpdateGoalProgressRequest(BaseModel):
    """The latest absolute progress value for one goal."""

    model_config = ConfigDict(allow_inf_nan=False)
    current_value: float = Field(..., ge=0.0)


class ChartDataRequest(BaseModel):
    """Select a daily metric, reporting window and presentation style."""

    user_id: str
    chart_type: str = "line"
    metric: str = "session_count"
    time_range: str = "month"
