# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness AI Suite
"""Wellness suite: recorded ratings, trends, fixed-weight scores, recommendations, insights.

Nothing here is learned. Trends word a change by the metric's direction
(:mod:`fluctara.wellness.self_ratings`); a trajectory extrapolates the account's own recorded
ratings; predictions and burnout/relapse risk are hand-weighted rules over supplied values that
carry ``method`` and ``basis`` (:mod:`fluctara.wellness.fixed_weight_rules`); crisis risk is not
scored and is refused with crisis contacts.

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
py_risk_level (score → Low/Moderate/High/Critical classification).
"""

from __future__ import annotations

import statistics
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.wellness.fixed_weight_rules import (
    BASIS,
    CRISIS_RISK_TYPE,
    METHOD,
    UnknownScoreTypeError,
)
from fluctara.wellness.self_ratings import rating_extrapolation, rating_trend

if TYPE_CHECKING:
    from fluctara_engine import (
        py_risk_level as _rust_risk_level,
    )
    from fluctara_engine import (
        py_risk_score as _rust_risk_score,
    )
else:
    try:
        from fluctara_engine import (
            py_risk_level as _rust_risk_level,
        )
        from fluctara_engine import (
            py_risk_score as _rust_risk_score,
        )
    except ImportError:
        _rust_risk_level = None
        _rust_risk_score = None

_HAS_RUST = _rust_risk_level is not None

MAX_POINTS_PER_ACCOUNT = 10_000
"""Most recorded points kept per account; the oldest are dropped first."""


class CrisisRiskNotScoredError(Exception):
    """Crisis risk was requested; it is never scored."""


class PredictionType(StrEnum):
    """Fixed-weight score types."""

    MOOD = "mood"
    STRESS = "stress"
    SLEEP = "sleep"
    ENERGY = "energy"
    ANXIETY = "anxiety"
    FOCUS = "focus"
    BURNOUT = "burnout"
    RELAPSE = "relapse"


class RiskLevel(StrEnum):
    """Level of a fixed-weight risk score."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


class RecommendationType(StrEnum):
    """Kind of recommendation."""

    INTERVENTION = "intervention"
    ACTIVITY = "activity"
    LIFESTYLE = "lifestyle"
    CLINICAL = "clinical"
    PREVENTIVE = "preventive"
    MAINTENANCE = "maintenance"


@dataclass
class WellnessDataPoint:
    """One recorded value."""

    timestamp: str
    metric: str
    value: float
    source: str = "manual"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class PredictionResult:
    """One fixed-weight score and the factors that moved it most."""

    prediction_id: str
    prediction_type: str
    predicted_value: float
    factors: list[dict[str, Any]]
    method: str = METHOD
    basis: str = BASIS


@dataclass
class RiskAssessment:
    """One fixed-weight risk score, its level and suggestions."""

    assessment_id: str
    risk_type: str
    risk_level: str
    risk_score: float
    contributing_factors: list[dict[str, Any]]
    recommendations: list[str]
    method: str = METHOD
    basis: str = BASIS


@dataclass
class PersonalizedRecommendation:
    """One recommendation; ``priority`` is the share of the requested goals it serves."""

    recommendation_id: str
    rec_type: str
    title: str
    description: str
    priority: float
    actions: list[str]
    timing: str
    duration_minutes: int


def _normalize_timestamp(value: datetime | str | None) -> str:
    """Return ``value`` in UTC ISO-8601, or now when it is ``None``.

    A string is parsed as ISO-8601; a value without a zone is taken as UTC.

    Parameters
    ----------
    value : datetime | str | None
        Input value to validate or record.

    Returns
    -------
    str
        Timestamp in the canonical storage format.

    Notes
    -----
    ``ValueError`` — If a string is not ISO-8601.
    """
    if value is None:
        return datetime.now(UTC).isoformat()
    moment = datetime.fromisoformat(value) if isinstance(value, str) else value
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC).isoformat()
    return moment.astimezone(UTC).isoformat()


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
    """Return the least-squares slope, intercept and R² (0 slope and R² below two points)."""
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
    """Direction-aware trends and weekday averages of recorded values."""

    def analyze_trend(
        self,
        data: list[WellnessDataPoint],
        metric: str,
        window_days: int = 14,
    ) -> dict[str, Any]:
        """Return the trend of ``metric`` over the last ``window_days`` days.

        ``direction`` is the trend word of :func:`fluctara.wellness.self_ratings.rating_trend`
        (rising stress is ``declining``); ``metric_direction`` says which way the metric improves.
        """
        cutoff = datetime.now(UTC) - timedelta(days=window_days)
        pts = sorted(
            (
                p
                for p in data
                if p.metric == metric and datetime.fromisoformat(p.timestamp) >= cutoff
            ),
            key=lambda p: datetime.fromisoformat(p.timestamp),
        )
        values = [p.value for p in pts]
        summary = rating_trend(metric, values)
        slope, _, r2 = _linear_regression([float(i) for i in range(len(values))], values)
        return {
            "metric": metric,
            "direction": summary["trend"],
            "metric_direction": summary["direction"],
            "change_pct": summary["change_pct"],
            "slope": round(slope, 4),
            "r_squared": round(r2, 4),
            "n": len(values),
        }

    def detect_patterns(self, data: list[WellnessDataPoint], metric: str) -> dict[str, Any]:
        """Return the weekday averages of ``metric`` once it has seven values."""
        pts = [p for p in data if p.metric == metric]
        pts.sort(key=lambda p: p.timestamp)
        if len(pts) < 7:
            return {"metric": metric, "weekly_pattern": None, "circadian_pattern": None}
        dow_buckets: dict[int, list[float]] = {i: [] for i in range(7)}
        for p in pts:
            dow_buckets[datetime.fromisoformat(p.timestamp).weekday()].append(p.value)
        weekly = {str(k): round(statistics.mean(v), 3) for k, v in dow_buckets.items() if v}
        return {"metric": metric, "weekly_pattern": weekly, "circadian_pattern": None}


class PredictiveModel:
    """Fixed-weight scores over supplied feature values."""

    def predict(
        self,
        prediction_types: list[str],
        features: dict[str, float],
    ) -> list[PredictionResult]:
        """Score each type from ``features`` (5 for a missing feature).

        Parameters
        ----------
        prediction_types : list[str]
            Targets to estimate from the same measurements.
        features : dict[str, float]
            Named measurements used as predictors.

        Returns
        -------
        list[PredictionResult]
            Estimates for the requested prediction targets.

        Raises
        ------
        UnknownScoreTypeError
            The requested prediction type is unknown.

        Notes
        -----
        ``KeyError`` — If a type has no weights.
        """
        results = []
        for ptype in prediction_types:
            weights = _FEATURE_WEIGHTS.get(ptype)
            if weights is None:
                raise UnknownScoreTypeError(f"Unknown prediction type: {ptype}")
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
            results.append(
                PredictionResult(
                    prediction_id=uuid.uuid4().hex[:12],
                    prediction_type=ptype,
                    predicted_value=round(score, 2),
                    factors=sorted(factors, key=lambda f: abs(f["contribution"]), reverse=True)[:5],
                )
            )
        return results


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
}


class RiskAssessor:
    """Fixed-weight burnout and relapse scores.

    Rust path: py_risk_score for weighted scoring, py_risk_level for classification.
    """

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
        """Score ``risk_type`` from ``indicators`` (0-10 each; missing ones do not count).

        Parameters
        ----------
        risk_type : str
            Risk category to evaluate.
        indicators : dict[str, float]
            Named measurements used to estimate risk.

        Returns
        -------
        RiskAssessment
            Risk estimate derived from the supplied indicators.

        Raises
        ------
        CrisisRiskNotScoredError
            For crisis risk, which is never scored.
        UnknownScoreTypeError
            The requested risk type is unknown.

        Notes
        -----
        ``KeyError`` — For an unknown risk type.
        """
        if risk_type == CRISIS_RISK_TYPE:
            raise CrisisRiskNotScoredError(risk_type)
        cfg = _RISK_CONFIGS.get(risk_type)
        if cfg is None:
            raise UnknownScoreTypeError(f"Unknown risk type: {risk_type}")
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
            RiskLevel.CRITICAL: [
                "Consider talking to a health professional soon",
                "Reduce demands where you can",
            ],
            RiskLevel.HIGH: ["Consider talking to a health professional", "Plan recovery time"],
            RiskLevel.MODERATE: ["Review coping strategies", "Consider peer support"],
            RiskLevel.LOW: ["Keep your current routines"],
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
        "title": "Listening Session",
        "description": "A Fluctara audio session chosen for your goal.",
        "rec_type": RecommendationType.INTERVENTION,
        "duration_minutes": 20,
        "actions": ["Open Fluctara", "Choose a session for your goal", "Use headphones"],
        "timing": "morning or pre-sleep",
        "goals": ["focus", "sleep", "anxiety"],
    },
    {
        "id": "mindfulness",
        "title": "Mindfulness Meditation",
        "description": "Guided breathing and body scan.",
        "rec_type": RecommendationType.ACTIVITY,
        "duration_minutes": 15,
        "actions": ["Find quiet space", "Follow guided audio", "Journal afterward"],
        "timing": "morning",
        "goals": ["stress", "anxiety", "focus"],
    },
    {
        "id": "exercise",
        "title": "Aerobic Exercise",
        "description": "Moderate-intensity activity such as brisk walking or cycling.",
        "rec_type": RecommendationType.LIFESTYLE,
        "duration_minutes": 30,
        "actions": [
            "Choose an activity you enjoy",
            "Warm up",
            "Keep a pace where you can still talk",
        ],
        "timing": "daytime",
        "goals": ["mood", "energy", "stress", "burnout"],
    },
    {
        "id": "sleep_hygiene",
        "title": "Sleep Routine",
        "description": "Everyday habits that support sleep.",
        "rec_type": RecommendationType.PREVENTIVE,
        "duration_minutes": 0,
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
        "actions": ["Reach out to someone you trust", "Plan a shared activity"],
        "timing": "flexible",
        "goals": ["mood", "burnout", "relapse"],
    },
    {
        "id": "nutrition",
        "title": "Regular Meals",
        "description": "Regular, varied meals and enough water through the day.",
        "rec_type": RecommendationType.LIFESTYLE,
        "duration_minutes": 0,
        "actions": [
            "Eat at regular times",
            "Include vegetables, fruit and whole grains",
            "Drink water through the day",
        ],
        "timing": "ongoing",
        "goals": ["energy", "mood", "focus"],
    },
]


class RecommendationGenerator:
    """Recommendations whose goals overlap the requested ones."""

    def recommend(
        self,
        user_id: str,
        goals: list[str],
        available_time: int | None = None,
        features: dict[str, float] | None = None,
    ) -> list[PersonalizedRecommendation]:
        """Return up to six recommendations that fit the time, most goals served first."""
        recs: list[PersonalizedRecommendation] = []
        for item in _INTERVENTION_LIBRARY:
            goal_overlap = len(set(goals) & set(item["goals"]))
            if goal_overlap == 0:
                continue
            if available_time is not None and item["duration_minutes"] > available_time:
                continue
            priority = round(goal_overlap / max(len(goals), 1), 3)
            recs.append(
                PersonalizedRecommendation(
                    recommendation_id=uuid.uuid4().hex[:12],
                    rec_type=item["rec_type"],
                    title=item["title"],
                    description=item["description"],
                    priority=priority,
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
        "The stress you rated is 7 or more. A mindfulness session later today may help.",
    ),
    (
        "sleep_quality",
        4.0,
        "low",
        "The sleep quality you rated is 4 or less. Try your wind-down routine tonight.",
    ),
    (
        "exercise",
        3.0,
        "low",
        "The activity you rated is 3 or less. Even a 20-minute walk is a start.",
    ),
    (
        "previous_mood",
        3.0,
        "low",
        "The mood you rated is 3 or less. A call or a short listening session may help.",
    ),
    (
        "meditation_time",
        2.0,
        "low",
        "The meditation time you rated is 2 or less. A 10-minute session fits most days.",
    ),
]


class InsightGenerator:
    """Suggestions triggered by thresholds on supplied values."""

    def daily_insights(self, user_id: str, features: dict[str, float]) -> list[str]:
        """Return the suggestions whose thresholds the supplied values cross."""
        insights: list[str] = []
        for feat, threshold, direction, text in _INSIGHT_TEMPLATES:
            val = features.get(feat)
            if val is None:
                continue
            if direction == "high" and val >= threshold or direction == "low" and val <= threshold:
                insights.append(text)
        if not insights:
            insights.append("None of the values you rated crossed a suggestion threshold.")
        return insights


class WellnessAI(PersistentEngineMixin):
    """Per-account recorded values with the trend, score, recommendation and insight rules."""

    _engine_name = "wellnessai"

    _seal_at_rest = True

    """These rows describe a person's body or mind; they are sealed at rest."""

    def __init__(self, db: Session | None = None) -> None:
        """Bind to ``db``, or keep state in memory when no session is given."""
        self._init_persistent(db)
        self.analyzer = TrendAnalyzer()
        self.model = PredictiveModel()
        self.risk = RiskAssessor()
        self.recommender = RecommendationGenerator()
        self.insights = InsightGenerator()

    def _user_data(self, user_id: str) -> list[WellnessDataPoint]:
        """Reconstruct the user's append-ordered point list from the store.

        Timestamps are returned in UTC ISO-8601. Points stored by earlier versions with a
        timestamp that is not ISO-8601 are left out; one without a zone is read as UTC.
        """
        state = self._load("timeseries", user_id)
        if state is None:
            return []
        points: list[WellnessDataPoint] = []
        for stored in state["points"]:
            try:
                timestamp = _normalize_timestamp(stored["timestamp"])
            except ValueError:
                continue
            points.append(WellnessDataPoint(**{**stored, "timestamp": timestamp}))
        return points

    def _append_points(self, user_id: str, new_points: list[dict[str, Any]]) -> dict[str, Any]:
        """Atomically append points to the user's series, creating it if absent."""

        def _apply(state: dict[str, Any]) -> dict[str, Any]:
            state["points"].extend(new_points)
            del state["points"][:-MAX_POINTS_PER_ACCOUNT]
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
        """Record one value now and return it."""
        dp = WellnessDataPoint(
            timestamp=datetime.now(UTC).isoformat(), metric=metric, value=value, source=source
        )
        self._append_points(user_id, [asdict(dp)])
        return asdict(dp)

    def record_batch(self, user_id: str, data_points: list[dict[str, Any]]) -> dict[str, Any]:
        """Record several values, each at its own time or now, and return the counts."""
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
        """Return the latest ``limit`` recorded values, optionally of one metric."""
        pts = self._user_data(user_id)
        if metric:
            pts = [p for p in pts if p.metric == metric]
        return [asdict(p) for p in pts[-limit:]]

    def get_predictions(
        self, user_id: str, types: list[str], features: dict[str, float]
    ) -> list[dict[str, Any]]:
        """Return fixed-weight scores; ``KeyError`` for an unknown type."""
        return [asdict(r) for r in self.model.predict(types, features)]

    def get_trajectory(self, user_id: str, types: list[str], days_ahead: int = 7) -> dict[str, Any]:
        """Extrapolate each type from the account's own recorded values of that metric.

        ``trajectory`` lists each day with the extrapolated value of every type that has at
        least 3 values spanning a day; the others are listed in ``insufficient_history``.
        """
        points = [asdict(p) for p in self._user_data(user_id)]
        extrapolated: dict[str, list[float]] = {}
        insufficient: list[str] = []
        method = basis = ""
        for ptype in types:
            summary = rating_extrapolation(
                ptype, [p for p in points if p["metric"] == ptype], days_ahead
            )
            method, basis = summary["method"], summary["basis"]
            if summary["predicted_values"]:
                extrapolated[ptype] = summary["predicted_values"]
            else:
                insufficient.append(ptype)
        return {
            "trajectory": [
                {"day": day, "predictions": {t: v[day - 1] for t, v in extrapolated.items()}}
                for day in range(1, days_ahead + 1)
            ]
            if extrapolated
            else [],
            "insufficient_history": insufficient,
            "method": method,
            "basis": basis,
        }

    def get_risk(
        self, user_id: str, risk_type: str, indicators: dict[str, float]
    ) -> dict[str, Any]:
        """Return a fixed-weight risk score; crisis risk and unknown types raise."""
        return asdict(self.risk.assess_risk(risk_type, indicators))

    def get_recommendations(
        self,
        user_id: str,
        goals: list[str],
        available_time: int | None = None,
        features: dict[str, float] | None = None,
    ) -> list[dict[str, Any]]:
        """Return recommendations for the goals."""
        return [
            asdict(r) for r in self.recommender.recommend(user_id, goals, available_time, features)
        ]

    def get_trends(
        self, user_id: str, metrics: list[str], window_days: int = 14
    ) -> list[dict[str, Any]]:
        """Return the direction-aware trend of each metric."""
        pts = self._user_data(user_id)
        return [self.analyzer.analyze_trend(pts, m, window_days) for m in metrics]

    def get_patterns(self, user_id: str, metric: str) -> dict[str, Any]:
        """Return the weekday averages of one metric."""
        return self.analyzer.detect_patterns(self._user_data(user_id), metric)

    def get_daily_insights(self, user_id: str, features: dict[str, float]) -> list[str]:
        """Return threshold suggestions for supplied values."""
        return self.insights.daily_insights(user_id, features)

    def get_dashboard(self, user_id: str) -> dict[str, Any]:
        """Return the account's metrics, latest values and recorded span."""
        pts = self._user_data(user_id)
        metrics = list({p.metric for p in pts})
        recent: dict[str, float] = {}
        for m in metrics:
            recent[m] = round([p.value for p in pts if p.metric == m][-1], 3)
        return {
            "user_id": user_id,
            "total_data_points": len(pts),
            "tracked_metrics": metrics,
            "latest_values": recent,
            "data_span_days": (
                round(
                    (
                        datetime.fromisoformat(pts[-1].timestamp)
                        - datetime.fromisoformat(pts[0].timestamp)
                    ).days,
                    0,
                )
                if len(pts) >= 2
                else 0
            ),
        }
