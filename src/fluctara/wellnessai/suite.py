# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness AI Suite
"""Wellness AI suite: trend analysis, forecasting, risk assessment, recommendations.

Each user's wellness time series is persistent: the suite composes
:class:`~fluctara.db.persistent.PersistentEngineMixin` (engine ``"wellnessai"``)
and stores the whole append-ordered point list as a single ``timeseries``
entity keyed by the user id, so a restart no longer loses recorded metrics.
The list is kept as one entity (rather than one row per point) because the
history and dashboard reads depend on chronological order, which a
``created_at``-ordered listing would not preserve; appends run through the
mixin's atomic ``_mutate``. With ``db=None`` the in-memory fallback applies
(tests/CLI). Since a point's entity is keyed by its owner, the store is
inherently owner-scoped. The trend analyser, predictive model, risk assessor,
recommender and insight generator are stateless and hold no per-user data.

Rust path: py_risk_score (weighted dot product, clamped 0–1),
py_risk_level (score → Low/Moderate/High/Critical classification)."""

from __future__ import annotations

import statistics
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin

try:
    from fluctara_engine import (
        py_risk_level as _rust_risk_level,
    )
    from fluctara_engine import (
        py_risk_score as _rust_risk_score,
    )

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


class PredictionType(StrEnum):
    MOOD = "mood"
    STRESS = "stress"
    SLEEP = "sleep"
    ENERGY = "energy"
    ANXIETY = "anxiety"
    FOCUS = "focus"
    BURNOUT = "burnout"
    RELAPSE = "relapse"


class RiskLevel(StrEnum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


class RecommendationType(StrEnum):
    INTERVENTION = "intervention"
    ACTIVITY = "activity"
    LIFESTYLE = "lifestyle"
    CLINICAL = "clinical"
    PREVENTIVE = "preventive"
    MAINTENANCE = "maintenance"


@dataclass
class WellnessDataPoint:
    timestamp: str
    metric: str
    value: float
    source: str = "manual"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class PredictionResult:
    prediction_id: str
    prediction_type: str
    predicted_value: float
    confidence: float
    timeframe: str
    factors: list[dict[str, Any]]


@dataclass
class RiskAssessment:
    assessment_id: str
    risk_type: str
    risk_level: str
    risk_score: float
    contributing_factors: list[dict[str, Any]]
    recommendations: list[str]


@dataclass
class PersonalizedRecommendation:
    recommendation_id: str
    rec_type: str
    title: str
    description: str
    priority: float
    confidence: float
    expected_impact: float
    actions: list[str]
    timing: str
    duration_minutes: int


def _normalize_timestamp(value: Any) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC).isoformat()
        return value.astimezone(UTC).isoformat()
    if isinstance(value, str) and value.strip():
        return value
    return datetime.now(UTC).isoformat()


# Feature weight tables per prediction type
_FEATURE_WEIGHTS: dict[str, dict[str, float]] = {
    PredictionType.MOOD: {
        "sleep_quality": 0.25,
        "stress_level": -0.20,
        "exercise": 0.15,
        "social_interaction": 0.12,
        "previous_mood": 0.18,
        "meditation_time": 0.10,
    },
    PredictionType.STRESS: {
        "workload": 0.30,
        "sleep_quality": -0.20,
        "exercise": -0.15,
        "social_interaction": -0.10,
        "caffeine": 0.08,
        "screen_time": 0.12,
    },
    PredictionType.SLEEP: {
        "stress_level": -0.22,
        "exercise": 0.18,
        "screen_time": -0.15,
        "caffeine": -0.20,
        "meditation_time": 0.12,
        "previous_mood": 0.08,
    },
    PredictionType.ENERGY: {
        "sleep_quality": 0.30,
        "exercise": 0.20,
        "nutrition": 0.15,
        "stress_level": -0.18,
        "previous_mood": 0.10,
        "caffeine": 0.07,
    },
    PredictionType.FOCUS: {
        "sleep_quality": 0.28,
        "stress_level": -0.18,
        "exercise": 0.15,
        "meditation_time": 0.16,
        "screen_time": -0.12,
        "caffeine": 0.11,
    },
    PredictionType.ANXIETY: {
        "stress_level": 0.30,
        "sleep_quality": -0.20,
        "social_interaction": -0.12,
        "exercise": -0.15,
        "caffeine": 0.10,
        "previous_mood": -0.13,
    },
    PredictionType.BURNOUT: {
        "workload": 0.28,
        "stress_level": 0.22,
        "sleep_quality": -0.18,
        "exercise": -0.12,
        "social_interaction": -0.10,
        "meditation_time": -0.10,
    },
    PredictionType.RELAPSE: {
        "stress_level": 0.25,
        "social_isolation": 0.20,
        "sleep_quality": -0.15,
        "coping_skills_used": -0.20,
        "previous_mood": -0.10,
        "support_system": -0.10,
    },
}


def _linear_regression(x: list[float], y: list[float]) -> tuple[float, float, float]:
    """Returns (slope, intercept, r_squared)."""
    n = len(x)
    if n < 2:
        return 0.0, y[0] if y else 0.0, 0.0
    mx, my = statistics.mean(x), statistics.mean(y)
    ss_xy = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y, strict=False))
    ss_xx = sum((xi - mx) ** 2 for xi in x)
    slope = ss_xy / ss_xx if ss_xx else 0.0
    intercept = my - slope * mx
    y_pred = [slope * xi + intercept for xi in x]
    ss_res = sum((yi - yp) ** 2 for yi, yp in zip(y, y_pred, strict=False))
    ss_tot = sum((yi - my) ** 2 for yi in y)
    r2 = 1.0 - ss_res / ss_tot if ss_tot else 0.0
    return slope, intercept, max(0.0, r2)


class TrendAnalyzer:
    def analyze_trend(
        self,
        data: list[WellnessDataPoint],
        metric: str,
        window_days: int = 14,
    ) -> dict[str, Any]:
        cutoff = (datetime.now(UTC) - timedelta(days=window_days)).isoformat()
        pts = [p for p in data if p.metric == metric and p.timestamp >= cutoff]
        if len(pts) < 2:
            return {
                "metric": metric,
                "direction": "insufficient_data",
                "slope": 0.0,
                "r_squared": 0.0,
                "n": len(pts),
            }
        pts.sort(key=lambda p: p.timestamp)
        x = [float(i) for i in range(len(pts))]
        y = [p.value for p in pts]
        slope, _, r2 = _linear_regression(x, y)
        direction = "improving" if slope > 0.02 else "declining" if slope < -0.02 else "stable"
        return {
            "metric": metric,
            "direction": direction,
            "slope": round(slope, 4),
            "r_squared": round(r2, 4),
            "n": len(pts),
        }

    def detect_patterns(self, data: list[WellnessDataPoint], metric: str) -> dict[str, Any]:
        pts = [p for p in data if p.metric == metric]
        pts.sort(key=lambda p: p.timestamp)
        if len(pts) < 7:
            return {"metric": metric, "weekly_pattern": None, "circadian_pattern": None}
        dow_buckets: dict[int, list[float]] = {i: [] for i in range(7)}
        for p in pts:
            try:
                dt = datetime.fromisoformat(p.timestamp.replace("Z", "+00:00"))
                dow_buckets[dt.weekday()].append(p.value)
            except ValueError:
                continue
        weekly = {str(k): round(statistics.mean(v), 3) for k, v in dow_buckets.items() if v}
        return {"metric": metric, "weekly_pattern": weekly, "circadian_pattern": None}


class PredictiveModel:
    def predict(
        self,
        prediction_types: list[str],
        features: dict[str, float],
    ) -> list[PredictionResult]:
        results = []
        for ptype in prediction_types:
            weights = _FEATURE_WEIGHTS.get(ptype, {})
            score = 5.0  # baseline midpoint (0-10 scale)
            factors: list[dict[str, Any]] = []
            for feat, w in weights.items():
                val = features.get(feat, 5.0)
                contribution = w * (val - 5.0)
                score += contribution
                factors.append(
                    {
                        "feature": feat,
                        "value": val,
                        "weight": w,
                        "contribution": round(contribution, 3),
                    }
                )
            score = max(0.0, min(10.0, score))
            n_features = sum(1 for f in weights if f in features)
            confidence = min(0.95, 0.4 + 0.05 * n_features)
            results.append(
                PredictionResult(
                    prediction_id=uuid.uuid4().hex[:12],
                    prediction_type=ptype,
                    predicted_value=round(score, 2),
                    confidence=round(confidence, 3),
                    timeframe="24h",
                    factors=sorted(factors, key=lambda f: abs(f["contribution"]), reverse=True)[:5],
                )
            )
        return results

    def predict_trajectory(
        self,
        prediction_types: list[str],
        features: dict[str, float],
        days_ahead: int = 7,
    ) -> list[dict[str, Any]]:
        baseline = {
            r.prediction_type: r.predicted_value for r in self.predict(prediction_types, features)
        }
        trajectory = []
        for day in range(1, days_ahead + 1):
            day_preds = {}
            for ptype, base_val in baseline.items():
                # Mild regression to mean over time
                decay = 0.05 * day
                day_val = base_val + (5.0 - base_val) * decay
                day_preds[ptype] = round(max(0.0, min(10.0, day_val)), 2)
            trajectory.append({"day": day, "predictions": day_preds})
        return trajectory


_RISK_CONFIGS: dict[str, dict[str, Any]] = {
    "burnout": {
        "indicators": [
            "work_hours",
            "stress_level",
            "sleep_deficit",
            "recovery_time",
            "social_isolation",
            "cynicism",
        ],
        "weights": [0.20, 0.22, 0.18, -0.15, 0.15, 0.10],
        "thresholds": {RiskLevel.CRITICAL: 0.80, RiskLevel.HIGH: 0.60, RiskLevel.MODERATE: 0.35},
    },
    "relapse": {
        "indicators": ["trigger_exposure", "coping_skills_used", "support_system"],
        "weights": [0.45, -0.30, -0.25],
        "thresholds": {RiskLevel.CRITICAL: 0.75, RiskLevel.HIGH: 0.55, RiskLevel.MODERATE: 0.30},
    },
    "crisis": {
        "indicators": ["distress_level", "hopelessness"],
        "weights": [0.55, 0.45],
        "thresholds": {RiskLevel.CRITICAL: 0.70, RiskLevel.HIGH: 0.50, RiskLevel.MODERATE: 0.25},
    },
}


class RiskAssessor:
    """Rust path: py_risk_score for weighted scoring, py_risk_level for classification."""

    @staticmethod
    def quick_risk_score(features: list[float], weights: list[float]) -> float:
        """Weighted dot product risk score (0–1). Rust path: py_risk_score."""
        if _HAS_RUST:
            return float(_rust_risk_score(features, weights))
        n = min(len(features), len(weights))
        dot = sum(f * w for f, w in zip(features[:n], weights[:n], strict=True))
        return max(0.0, min(1.0, dot))

    @staticmethod
    def quick_risk_level(score: float) -> str:
        """Score → risk classification. Rust path: py_risk_level."""
        if _HAS_RUST:
            return str(_rust_risk_level(score))
        if score >= 0.8:
            return "critical"
        if score >= 0.6:
            return "high"
        if score >= 0.3:
            return "moderate"
        return "low"

    def assess_risk(self, risk_type: str, indicators: dict[str, float]) -> RiskAssessment:
        cfg = _RISK_CONFIGS.get(risk_type)
        if cfg is None:
            raise KeyError(f"Unknown risk type: {risk_type}")
        score = 0.5  # prior
        factors: list[dict[str, Any]] = []
        for ind, w in zip(cfg["indicators"], cfg["weights"], strict=False):
            val = indicators.get(ind)
            if val is None:
                continue
            norm_val = max(0.0, min(1.0, val / 10.0))
            contribution = w * (norm_val - 0.5)
            score += contribution
            factors.append(
                {
                    "indicator": ind,
                    "value": val,
                    "weight": w,
                    "contribution": round(contribution, 3),
                }
            )
        score = max(0.0, min(1.0, score))
        thresholds = cfg["thresholds"]
        if score >= thresholds[RiskLevel.CRITICAL]:
            level = RiskLevel.CRITICAL
        elif score >= thresholds[RiskLevel.HIGH]:
            level = RiskLevel.HIGH
        elif score >= thresholds[RiskLevel.MODERATE]:
            level = RiskLevel.MODERATE
        else:
            level = RiskLevel.LOW
        recs = {
            RiskLevel.CRITICAL: ["Seek immediate professional support", "Activate crisis plan"],
            RiskLevel.HIGH: ["Schedule clinical consultation", "Increase monitoring frequency"],
            RiskLevel.MODERATE: ["Review coping strategies", "Consider peer support"],
            RiskLevel.LOW: ["Maintain current wellness practices"],
        }[level]
        return RiskAssessment(
            assessment_id=uuid.uuid4().hex[:12],
            risk_type=risk_type,
            risk_level=level,
            risk_score=round(score, 4),
            contributing_factors=sorted(
                factors, key=lambda f: abs(f["contribution"]), reverse=True
            ),
            recommendations=recs,
        )


_INTERVENTION_LIBRARY: list[dict[str, Any]] = [
    {
        "id": "binaural",
        "title": "Binaural Beat Session",
        "description": "Audio entrainment targeting target brainwave state.",
        "rec_type": RecommendationType.INTERVENTION,
        "duration_minutes": 20,
        "expected_impact": 0.70,
        "actions": ["Open CCW app", "Select protocol", "Use headphones"],
        "timing": "morning or pre-sleep",
        "goals": ["focus", "sleep", "anxiety"],
    },
    {
        "id": "mindfulness",
        "title": "Mindfulness Meditation",
        "description": "Guided breathing and body scan.",
        "rec_type": RecommendationType.ACTIVITY,
        "duration_minutes": 15,
        "expected_impact": 0.65,
        "actions": ["Find quiet space", "Follow guided audio", "Journal afterward"],
        "timing": "morning",
        "goals": ["stress", "anxiety", "focus"],
    },
    {
        "id": "exercise",
        "title": "Aerobic Exercise",
        "description": "Moderate-intensity cardio.",
        "rec_type": RecommendationType.LIFESTYLE,
        "duration_minutes": 30,
        "expected_impact": 0.80,
        "actions": ["Choose activity", "Warm up", "Maintain target HR"],
        "timing": "daytime",
        "goals": ["mood", "energy", "stress", "burnout"],
    },
    {
        "id": "sleep_hygiene",
        "title": "Sleep Hygiene Protocol",
        "description": "Evidence-based sleep optimisation.",
        "rec_type": RecommendationType.PREVENTIVE,
        "duration_minutes": 0,
        "expected_impact": 0.75,
        "actions": ["Consistent wake time", "No screens 1h before bed", "Cool room temperature"],
        "timing": "evening",
        "goals": ["sleep", "energy", "mood"],
    },
    {
        "id": "social",
        "title": "Social Connection",
        "description": "Meaningful in-person or voice interaction.",
        "rec_type": RecommendationType.LIFESTYLE,
        "duration_minutes": 60,
        "expected_impact": 0.60,
        "actions": ["Reach out to support contact", "Plan shared activity"],
        "timing": "flexible",
        "goals": ["mood", "burnout", "relapse"],
    },
    {
        "id": "nutrition",
        "title": "Nutrition Optimisation",
        "description": "Anti-inflammatory diet adjustments.",
        "rec_type": RecommendationType.LIFESTYLE,
        "duration_minutes": 0,
        "expected_impact": 0.50,
        "actions": ["Reduce processed foods", "Increase omega-3s", "Hydrate consistently"],
        "timing": "ongoing",
        "goals": ["energy", "mood", "focus"],
    },
]


class RecommendationGenerator:
    def recommend(
        self,
        user_id: str,
        goals: list[str],
        available_time: int | None = None,
        features: dict[str, float] | None = None,
    ) -> list[PersonalizedRecommendation]:
        recs: list[PersonalizedRecommendation] = []
        for item in _INTERVENTION_LIBRARY:
            goal_overlap = len(set(goals) & set(item["goals"]))
            if goal_overlap == 0:
                continue
            if available_time is not None and item["duration_minutes"] > available_time:
                continue
            priority = round(goal_overlap / max(len(goals), 1) * item["expected_impact"], 3)
            recs.append(
                PersonalizedRecommendation(
                    recommendation_id=uuid.uuid4().hex[:12],
                    rec_type=item["rec_type"],
                    title=item["title"],
                    description=item["description"],
                    priority=priority,
                    confidence=round(0.6 + 0.1 * goal_overlap, 3),
                    expected_impact=item["expected_impact"],
                    actions=item["actions"],
                    timing=item["timing"],
                    duration_minutes=item["duration_minutes"],
                )
            )
        recs.sort(key=lambda r: r.priority, reverse=True)
        return recs[:6]


_INSIGHT_TEMPLATES: list[tuple[str, float, str, str]] = [
    (
        "stress_level",
        7.0,
        "high",
        "Your stress indicators are elevated. Consider a mindfulness session before end of day.",
    ),
    (
        "sleep_quality",
        4.0,
        "low",
        "Sleep quality is below your baseline. Prioritise your wind-down routine tonight.",
    ),
    (
        "exercise",
        3.0,
        "low",
        "Physical activity has been low this week. Even a 20-minute walk supports mood.",
    ),
    (
        "previous_mood",
        3.0,
        "low",
        "Mood trend is declining. Social connection or a brief binaural session may help.",
    ),
    (
        "meditation_time",
        2.0,
        "low",
        "Meditation time is down. A 10-minute session can recalibrate your focus.",
    ),
]


class InsightGenerator:
    def daily_insights(self, user_id: str, features: dict[str, float]) -> list[str]:
        insights: list[str] = []
        for feat, threshold, direction, text in _INSIGHT_TEMPLATES:
            val = features.get(feat)
            if val is None:
                continue
            if direction == "high" and val >= threshold or direction == "low" and val <= threshold:
                insights.append(text)
        if not insights:
            insights.append(
                "All wellness indicators are within normal range. Keep up your current routine."
            )
        return insights


class WellnessAI(PersistentEngineMixin):
    _engine_name = "wellnessai"

    def __init__(self, db: Session | None = None) -> None:
        self._init_persistent(db)
        self.analyzer = TrendAnalyzer()
        self.model = PredictiveModel()
        self.risk = RiskAssessor()
        self.recommender = RecommendationGenerator()
        self.insights = InsightGenerator()

    def _user_data(self, user_id: str) -> list[WellnessDataPoint]:
        """Reconstruct the user's append-ordered point list from the store."""
        state = self._load("timeseries", user_id)
        if state is None:
            return []
        return [WellnessDataPoint(**p) for p in state["points"]]

    def _append_points(self, user_id: str, new_points: list[dict[str, Any]]) -> dict[str, Any]:
        """Atomically append points to the user's series, creating it if absent."""

        def _apply(state: dict[str, Any]) -> dict[str, Any]:
            state["points"].extend(new_points)
            return state

        result = self._mutate(
            "timeseries",
            user_id,
            _apply,
            user_id=user_id,
            create_default=lambda: {"points": []},
        )
        assert result is not None  # create_default guarantees a persisted state
        return result

    def record_data(
        self, user_id: str, metric: str, value: float, source: str = "manual"
    ) -> dict[str, Any]:
        dp = WellnessDataPoint(
            timestamp=datetime.now(UTC).isoformat(), metric=metric, value=value, source=source
        )
        self._append_points(user_id, [asdict(dp)])
        return asdict(dp)

    def record_batch(self, user_id: str, data_points: list[dict[str, Any]]) -> dict[str, Any]:
        new_points = [
            asdict(
                WellnessDataPoint(
                    timestamp=_normalize_timestamp(item.get("timestamp")),
                    metric=item["metric"],
                    value=float(item["value"]),
                    source=item.get("source", "manual"),
                    metadata=item.get("metadata", {}),
                )
            )
            for item in data_points
        ]
        state = self._append_points(user_id, new_points)
        return {"added": len(new_points), "total": len(state["points"])}

    def get_history(
        self, user_id: str, metric: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        pts = self._user_data(user_id)
        if metric:
            pts = [p for p in pts if p.metric == metric]
        return [asdict(p) for p in pts[-limit:]]

    def get_predictions(
        self, user_id: str, types: list[str], features: dict[str, float]
    ) -> list[dict[str, Any]]:
        return [asdict(r) for r in self.model.predict(types, features)]

    def get_trajectory(
        self, user_id: str, types: list[str], features: dict[str, float], days_ahead: int = 7
    ) -> list[dict[str, Any]]:
        return self.model.predict_trajectory(types, features, days_ahead)

    def get_risk(
        self, user_id: str, risk_type: str, indicators: dict[str, float]
    ) -> dict[str, Any]:
        try:
            return asdict(self.risk.assess_risk(risk_type, indicators))
        except KeyError:
            raise

    def get_recommendations(
        self,
        user_id: str,
        goals: list[str],
        available_time: int | None = None,
        features: dict[str, float] | None = None,
    ) -> list[dict[str, Any]]:
        return [
            asdict(r) for r in self.recommender.recommend(user_id, goals, available_time, features)
        ]

    def get_trends(
        self, user_id: str, metrics: list[str], window_days: int = 14
    ) -> list[dict[str, Any]]:
        pts = self._user_data(user_id)
        return [self.analyzer.analyze_trend(pts, m, window_days) for m in metrics]

    def get_patterns(self, user_id: str, metric: str) -> dict[str, Any]:
        return self.analyzer.detect_patterns(self._user_data(user_id), metric)

    def get_daily_insights(self, user_id: str, features: dict[str, float]) -> list[str]:
        return self.insights.daily_insights(user_id, features)

    def get_dashboard(self, user_id: str) -> dict[str, Any]:
        pts = self._user_data(user_id)
        metrics = list({p.metric for p in pts})
        recent: dict[str, float] = {}
        for m in metrics:
            vals = [p.value for p in pts if p.metric == m]
            if vals:
                recent[m] = round(vals[-1], 3)
        return {
            "user_id": user_id,
            "total_data_points": len(pts),
            "tracked_metrics": metrics,
            "latest_values": recent,
            "data_span_days": (
                round(
                    (
                        datetime.fromisoformat(pts[-1].timestamp.replace("Z", "+00:00"))
                        - datetime.fromisoformat(pts[0].timestamp.replace("Z", "+00:00"))
                    ).days,
                    0,
                )
                if len(pts) >= 2
                else 0
            ),
        }
