# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Objective Effectiveness Compatibility
"""In-process objective-effectiveness compatibility service backing
``/api/v2/effectiveness``.

Stores per-user biometric baselines and per-session effectiveness scores (keyed
by ``(owner, session_id)`` so a client-supplied session_id cannot cross tenants)
and derives user statistics/trends.

Withdrawing ``PUR-BIOMETRIC`` drops an account's baseline and session scores
(:func:`forget_effectiveness`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import RLock
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.intelligence.effectiveness import (
    DEFAULT_WEIGHTS,
    GOAL_WEIGHTS,
    LEVELS,
    SessionMeasurements,
    score_session,
)
from fluctara.intelligence.effectiveness import (
    BiometricBaseline as EffectivenessBaseline,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from fluctara.intelligence.effectiveness import EffectivenessScore as CoreEffectivenessScore


def _now() -> datetime:
    return datetime.now(UTC)


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _client_float(value: Any, label: str) -> float:
    """Coerce a client-supplied value to float, answering 400 on a bad value.

    ``measurements``/``session_data`` are ``dict[str, Any]`` so their values are
    not coerced by Pydantic; a non-numeric value used to reach ``float(...)``
    unguarded and surface as a 500. ``float()`` accepts JSON ``NaN``/``Infinity``
    (and ``"nan"``/``"inf"`` strings) without raising, so the except guard alone
    fails open — a non-finite value would poison every mean/std aggregate it
    reaches.
    """
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, f"{label} must be numeric") from exc
    if not math.isfinite(result):
        raise HTTPException(400, f"{label} must be finite")
    return result


def _client_int(value: Any, label: str) -> int:
    """Coerce a client-supplied value to int, answering 400 on a bad value.

    ``int(float("inf"))`` raises ``OverflowError``, not ``ValueError`` — a JSON
    ``Infinity`` used to escape the guard and surface as a 500.
    """
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(400, f"{label} must be an integer") from exc


@dataclass
class StoredBaseline:
    heart_rate_avg: float = 70.0
    heart_rate_std: float = 10.0
    hrv_rmssd: float = 40.0
    hrv_sdnn: float = 50.0
    stress_index: float = 50.0
    coherence_ratio: float = 0.3
    alpha_power: float = 0.0
    theta_power: float = 0.0
    beta_power: float = 0.0
    gamma_power: float = 0.0
    dominant_band: str | None = None
    timestamp: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "heart_rate_avg": self.heart_rate_avg,
            "heart_rate_std": self.heart_rate_std,
            "hrv_rmssd": self.hrv_rmssd,
            "hrv_sdnn": self.hrv_sdnn,
            "stress_index": self.stress_index,
            "coherence_ratio": self.coherence_ratio,
            "alpha_power": self.alpha_power,
            "theta_power": self.theta_power,
            "beta_power": self.beta_power,
            "gamma_power": self.gamma_power,
            "dominant_band": self.dominant_band,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }


@dataclass
class StoredMetricScore:
    metric_type: str
    score: float
    confidence: float
    baseline_value: float | None = None
    current_value: float | None = None
    change_percent: float | None = None
    interpretation: str = ""
    data_points: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "metric_type": self.metric_type,
            "score": round(self.score, 1),
            "confidence": round(self.confidence, 2),
            "baseline_value": self.baseline_value,
            "current_value": self.current_value,
            "change_percent": round(self.change_percent, 1)
            if self.change_percent is not None
            else None,
            "interpretation": self.interpretation,
            "data_points": self.data_points,
        }


@dataclass
class StoredEffectivenessScore:
    session_id: str
    user_id: str
    overall_score: float
    level: str
    confidence: float
    metrics: dict[str, StoredMetricScore]
    weights_used: dict[str, float]
    calculation_time: datetime
    data_quality: str
    recommendations: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "overall_score": round(self.overall_score, 1),
            "level": self.level,
            "confidence": round(self.confidence, 2),
            "metrics": {key: value.to_dict() for key, value in self.metrics.items()},
            "weights_used": self.weights_used,
            "calculation_time": self.calculation_time.isoformat(),
            "data_quality": self.data_quality,
            "recommendations": self.recommendations,
        }


class EffectivenessCompatibilityService:
    def __init__(self) -> None:
        self._lock = RLock()
        self._user_baselines: dict[str, StoredBaseline] = {}
        # Keyed by (owner, session_id): session_id is client-supplied, so a flat
        # session_id key let one tenant read or overwrite another user's score by
        # reusing their session_id.
        self._session_scores: dict[tuple[str, str], StoredEffectivenessScore] = {}
        self._user_sessions: dict[str, list[str]] = {}

    def set_baseline(self, user_id: str, baseline: StoredBaseline) -> None:
        with self._lock:
            if baseline.timestamp is None:
                baseline.timestamp = _now()
            self._user_baselines[user_id] = baseline

    def forget(self, user_id: str) -> int:
        """Drop ``user_id``'s baseline and session scores; returns how many records went."""
        with self._lock:
            forgotten = int(self._user_baselines.pop(user_id, None) is not None)
            for key in [key for key in self._session_scores if key[0] == user_id]:
                del self._session_scores[key]
                forgotten += 1
            self._user_sessions.pop(user_id, None)
            return forgotten

    def get_baseline(self, user_id: str) -> StoredBaseline | None:
        return self._user_baselines.get(user_id)

    def calculate_session_effectiveness(
        self,
        session_id: str,
        user_id: str,
        measurements: list[dict[str, Any]],
        session_data: dict[str, Any],
        goal: str | None = None,
    ) -> StoredEffectivenessScore:
        with self._lock:
            baseline = self._user_baselines.get(user_id, StoredBaseline())
            goal_key = self._goal_key(goal)
            aggregated = self._aggregate_measurements(measurements, session_data)
            score = score_session(
                EffectivenessBaseline(
                    hrv_rmssd=baseline.hrv_rmssd,
                    hrv_sdnn=baseline.hrv_sdnn,
                    stress_index=baseline.stress_index,
                    coherence_ratio=baseline.coherence_ratio,
                    alpha_power=baseline.alpha_power,
                    theta_power=baseline.theta_power,
                ),
                aggregated,
                goal_key,
            )
            confidence = min(1.0, max(0.2, len(measurements) / 10.0))
            data_quality = self._data_quality(len(measurements))
            stored = StoredEffectivenessScore(
                session_id=session_id,
                user_id=user_id,
                overall_score=score.total,
                level=score.level,
                confidence=confidence,
                metrics=self._build_metric_scores(score, baseline, aggregated, len(measurements)),
                weights_used=dict(GOAL_WEIGHTS.get(goal_key or "", DEFAULT_WEIGHTS)),
                calculation_time=_now(),
                data_quality=data_quality,
                recommendations=list(score.recommendations),
            )
            self._session_scores[(user_id, session_id)] = stored
            self._user_sessions.setdefault(user_id, []).append(session_id)
            return stored

    def get_session_score(self, user_id: str, session_id: str) -> StoredEffectivenessScore | None:
        return self._session_scores.get((user_id, session_id))

    def get_user_statistics(self, user_id: str, limit: int = 10) -> dict[str, Any]:
        session_ids = self._user_sessions.get(user_id, [])[-limit:]
        scores = [
            self._session_scores[(user_id, sid)]
            for sid in session_ids
            if (user_id, sid) in self._session_scores
        ]
        if not scores:
            return {
                "user_id": user_id,
                "session_count": 0,
                "average_score": 0,
                "trend": "unknown",
            }
        values = [score.overall_score for score in scores]
        if len(values) >= 3:
            recent = _mean(values[-3:])
            older = _mean(values[:-3]) if len(values) > 3 else values[0]
            if recent > older + 5:
                trend = "improving"
            elif recent < older - 5:
                trend = "declining"
            else:
                trend = "stable"
        else:
            trend = "insufficient_data"
        distribution = {name: 0 for _, name in LEVELS}
        for score in scores:
            distribution[score.level] = distribution.get(score.level, 0) + 1
        return {
            "user_id": user_id,
            "session_count": len(scores),
            "average_score": round(_mean(values), 1),
            "best_score": round(max(values), 1),
            "trend": trend,
            "level_distribution": distribution,
        }

    @staticmethod
    def get_metric_definitions() -> list[dict[str, Any]]:
        return [
            {
                "id": "hrv_improvement",
                "name": "HRV Improvement",
                "description": (
                    "Heart rate variability improvement indicating parasympathetic activation"
                ),
                "unit": "RMSSD (ms)",
                "better": "higher",
            },
            {
                "id": "stress_reduction",
                "name": "Stress Reduction",
                "description": "Reduction in physiological stress indicators",
                "unit": "Stress Index (0-100)",
                "better": "lower",
            },
            {
                "id": "coherence_increase",
                "name": "Coherence",
                "description": "Heart-brain coherence ratio (HeartMath method)",
                "unit": "Ratio (0-1)",
                "better": "higher",
            },
            {
                "id": "entrainment_quality",
                "name": "Entrainment Quality",
                "description": "How well brainwaves synchronized to target frequency",
                "unit": "Percentage",
                "better": "higher",
            },
            {
                "id": "session_engagement",
                "name": "Session Engagement",
                "description": "Level of engagement throughout the session",
                "unit": "Score (0-100)",
                "better": "higher",
            },
            {
                "id": "relaxation_depth",
                "name": "Relaxation Depth",
                "description": "Depth of relaxation based on alpha/theta activity",
                "unit": "Score (0-100)",
                "better": "higher",
            },
        ]

    @staticmethod
    def get_effectiveness_levels() -> list[dict[str, Any]]:
        return [
            {"id": "exceptional", "name": "Exceptional", "range": "90-100", "color": "#22c55e"},
            {"id": "excellent", "name": "Excellent", "range": "80-89", "color": "#84cc16"},
            {"id": "good", "name": "Good", "range": "70-79", "color": "#eab308"},
            {"id": "moderate", "name": "Moderate", "range": "50-69", "color": "#f97316"},
            {"id": "minimal", "name": "Minimal", "range": "25-49", "color": "#ef4444"},
            {"id": "none", "name": "None", "range": "0-24", "color": "#6b7280"},
        ]

    @staticmethod
    def get_goal_options() -> list[dict[str, str]]:
        return [
            {"id": "relaxation", "name": "Relaxation", "description": "Stress relief and calm"},
            {"id": "focus", "name": "Focus", "description": "Concentration and attention"},
            {"id": "sleep", "name": "Sleep", "description": "Sleep preparation"},
            {"id": "meditation", "name": "Meditation", "description": "Mindfulness and presence"},
            {"id": "gamma", "name": "Gamma/GENUS", "description": "40Hz cognitive enhancement"},
        ]

    @staticmethod
    def _goal_key(goal: str | None) -> str | None:
        if goal == "gamma":
            return "focus"
        return goal

    @staticmethod
    def _data_quality(measurement_count: int) -> str:
        if measurement_count >= 10:
            return "excellent"
        if measurement_count >= 5:
            return "good"
        if measurement_count >= 3:
            return "fair"
        return "poor"

    @staticmethod
    def _aggregate_measurements(
        measurements: list[dict[str, Any]], session_data: dict[str, Any]
    ) -> SessionMeasurements:
        def values(key: str) -> list[float]:
            return [
                _client_float(item[key], f"measurements[].{key}")
                for item in measurements
                if item.get(key) is not None
            ]

        entrainment_ratios = values("entrainment_ratio")
        coherence_values = values("coherence_ratio")
        entrained_count = sum(1 for item in measurements if item.get("is_entrained"))
        measurement_count = len(measurements) or 1
        raw_seconds = session_data.get("duration_s")
        raw_minutes = session_data.get("duration_minutes")
        seconds = _client_float(raw_seconds, "session_data['duration_s']") if raw_seconds else 0.0
        minutes = (
            _client_float(raw_minutes, "session_data['duration_minutes']") if raw_minutes else 0.0
        )
        duration_s = seconds or (minutes * 60) or float(measurement_count * 5)
        raw_target = session_data.get("target_duration_s")
        target = (
            _client_float(raw_target, "session_data['target_duration_s']") if raw_target else 0.0
        )
        target_duration_s = target or duration_s or 1.0
        completed = bool(session_data.get("completed", True))
        completion_pct = min(1.0, duration_s / target_duration_s) if target_duration_s else 1.0
        if not completed:
            completion_pct *= 0.8
        pause_count = _client_int(session_data.get("pause_count", 0), "session_data['pause_count']")
        return SessionMeasurements(
            hrv_rmssd_avg=_mean(values("hrv_rmssd")),
            hrv_sdnn_avg=_mean(values("hrv_sdnn")),
            stress_index_avg=_mean(values("stress_index")),
            coherence_ratio_avg=_mean(coherence_values),
            coherence_peak=max(coherence_values) if coherence_values else 0.0,
            alpha_power_avg=_mean(values("alpha_power")),
            theta_power_avg=_mean(values("theta_power")),
            entrainment_ratio_avg=_mean(entrainment_ratios),
            entrained_pct=(entrained_count / measurement_count) * 100.0,
            completion_pct=completion_pct,
            pause_count=pause_count,
            duration_s=duration_s,
            target_duration_s=target_duration_s,
        )

    @staticmethod
    def _build_metric_scores(
        score: CoreEffectivenessScore,
        baseline: StoredBaseline,
        aggregated: SessionMeasurements,
        measurement_count: int,
    ) -> dict[str, StoredMetricScore]:
        confidence = min(1.0, max(0.2, measurement_count / 10.0))
        metric_map = {
            "hrv_improvement": (
                baseline.hrv_rmssd,
                aggregated.hrv_rmssd_avg,
                "Higher post-session RMSSD indicates stronger parasympathetic recovery.",
            ),
            "stress_reduction": (
                baseline.stress_index,
                aggregated.stress_index_avg,
                "Lower stress index after the session indicates better down-regulation.",
            ),
            "coherence_increase": (
                baseline.coherence_ratio,
                aggregated.coherence_ratio_avg,
                "Higher coherence reflects stronger heart-brain synchrony.",
            ),
            "entrainment_quality": (
                baseline.gamma_power,
                aggregated.entrainment_ratio_avg * 100.0,
                "Higher entrainment ratio indicates tighter synchronization to the target.",
            ),
            "relaxation_depth": (
                baseline.alpha_power,
                aggregated.alpha_power_avg,
                "Alpha and theta support depth of relaxation and meditative absorption.",
            ),
            "session_engagement": (
                100.0,
                aggregated.completion_pct * 100.0,
                "Completion and low interruption improve engagement quality.",
            ),
        }
        built: dict[str, StoredMetricScore] = {}
        for metric_name, metric_score in score.metrics.items():
            baseline_value, current_value, interpretation = metric_map.get(
                metric_name,
                (None, None, "Objective session metric."),
            )
            change_percent = None
            if baseline_value is not None and baseline_value != 0 and current_value is not None:
                change_percent = ((current_value - baseline_value) / baseline_value) * 100.0
            built[metric_name] = StoredMetricScore(
                metric_type=metric_name,
                score=metric_score,
                confidence=confidence,
                baseline_value=baseline_value,
                current_value=current_value,
                change_percent=change_percent,
                interpretation=interpretation,
                data_points=measurement_count,
            )
        return built


class BaselineRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    user_id: str
    heart_rate_avg: float = 70.0
    heart_rate_std: float = 10.0
    hrv_rmssd: float = 40.0
    hrv_sdnn: float = 50.0
    stress_index: float = 50.0
    coherence_ratio: float = 0.3
    alpha_power: float = 0.0
    theta_power: float = 0.0
    beta_power: float = 0.0
    gamma_power: float = 0.0
    dominant_band: str | None = None


class EffectivenessCalculateRequest(BaseModel):
    session_id: str
    user_id: str
    measurements: list[dict[str, Any]] = Field(default_factory=list)
    session_data: dict[str, Any] = Field(default_factory=dict)
    goal: str | None = Field(default=None, description="Session goal")


_effectiveness_service: EffectivenessCompatibilityService | None = None


def _get_effectiveness_service() -> EffectivenessCompatibilityService:
    global _effectiveness_service
    if _effectiveness_service is None:
        _effectiveness_service = EffectivenessCompatibilityService()
    return _effectiveness_service


def forget_effectiveness(user_id: str, db: Session) -> int:
    """Drop ``user_id``'s biometric baseline and the session scores computed from readings.

    Returns how many records went. They live in process memory, so ``db`` is not needed, and
    the service is not created when it was never used.
    """
    del db
    if _effectiveness_service is None:
        return 0
    return _effectiveness_service.forget(user_id)
