# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session Predictor
"""Session outcome predictor: learns from historical sessions to predict EVS grade/score.

Uses online logistic regression (no sklearn dependency). Features are extracted from
user profile, protocol parameters, time-of-day, and recent session history.

Rust path: predict → py_predict_linear (1.9µs/100 features), update → py_gradient_update.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fluctara_engine import py_gradient_update as _rust_grad
    from fluctara_engine import py_predict_linear as _rust_predict
else:
    try:
        from fluctara_engine import py_gradient_update as _rust_grad
        from fluctara_engine import py_predict_linear as _rust_predict
    except ImportError:
        _rust_grad = None
        _rust_predict = None

_HAS_RUST = _rust_grad is not None


@dataclass
class SessionFeatures:
    """Feature vector for session prediction."""

    user_session_count: int = 0
    protocol_session_count: int = 0
    avg_prior_evs: float = 50.0
    best_prior_evs: float = 50.0
    trend_slope: float = 0.0  # EVS improvement rate over recent sessions
    hour_of_day: int = 12
    is_morning: bool = False
    is_evening: bool = False
    duration_min: float = 30.0
    has_biometric_device: bool = False
    experience_sessions: int = 0
    days_since_last_session: float = 7.0


@dataclass
class PredictionResult:
    """Predicted EVS (0–100) and grade, a confidence, feature contributions and reasoning."""

    predicted_evs: float
    predicted_grade: str
    confidence: float
    feature_importances: dict[str, float]
    rationale: list[str]


# EVS grade boundaries (same as EVS engine)
_GRADE_THRESHOLDS = [("A", 80), ("B", 60), ("C", 40), ("D", 20)]

# Feature weights — initialized from domain knowledge, updated via online learning
_DEFAULT_WEIGHTS: dict[str, float] = {
    "intercept": 45.0,
    "user_session_count": 0.3,
    "protocol_session_count": 0.5,
    "avg_prior_evs": 0.35,
    "best_prior_evs": 0.1,
    "trend_slope": 2.0,
    "is_morning": 3.0,
    "is_evening": -2.0,
    "duration_min": 0.15,
    "has_biometric_device": 5.0,
    "experience_sessions": 0.2,
    "days_since_last_session": -0.5,
}


def _grade_from_evs(evs: float) -> str:
    for grade, threshold in _GRADE_THRESHOLDS:
        if evs >= threshold:
            return grade
    return "F"


def _elapsed_days(now: datetime, past: datetime) -> float:
    """Fractional days between two datetimes, tolerating a naive/aware mismatch.

    ``created_at`` is persisted timezone-aware (UTC), whereas ``datetime.now()``
    is naive local time; subtracting the two directly raises ``TypeError``. When
    their awareness differs, attach the system-local zone to whichever value is
    naive (``astimezone`` reads a bare datetime as local wall-clock) so the
    elapsed span is the true one rather than an exception.
    """
    if (now.tzinfo is None) != (past.tzinfo is None):
        if now.tzinfo is None:
            now = now.astimezone()
        if past.tzinfo is None:
            past = past.astimezone()
    return (now - past).total_seconds() / 86400.0


class SessionPredictor:
    """Predicts session EVS outcome from user/protocol/temporal features.

    Uses weighted linear model with online gradient descent updates.
    No external ML library required.
    """

    def __init__(self, learning_rate: float = 0.01):
        """Start from the default weights, updated at ``learning_rate``."""
        self._weights: dict[str, float] = dict(_DEFAULT_WEIGHTS)
        self._lr = learning_rate
        self._n_updates = 0

    def predict(self, features: SessionFeatures) -> PredictionResult:
        """Predict a session's EVS, clamped to 0–100; confidence grows with the updates seen."""
        fv = self._featurize(features)
        names = list(fv.keys())
        vals = [fv[n] for n in names]
        weights = [self._weights.get(n, 0.0) for n in names]
        intercept = self._weights.get("intercept", 45.0)

        if _HAS_RUST:
            predicted_evs = float(_rust_predict(vals, weights, intercept))
        else:
            predicted_evs = max(
                0.0, min(100.0, intercept + sum(v * w for v, w in zip(vals, weights, strict=False)))
            )

        importances: dict[str, float] = {}
        for name, val in zip(names, vals, strict=False):
            w = self._weights.get(name, 0.0)
            contrib = w * val
            if abs(contrib) > 0.01:
                importances[name] = round(contrib, 2)
        grade = _grade_from_evs(predicted_evs)

        # Confidence increases with training data and decreases with extreme predictions
        base_conf = min(0.9, 0.3 + 0.01 * self._n_updates)
        edge_penalty = 1.0 - abs(predicted_evs - 50.0) / 100.0
        confidence = round(base_conf * edge_penalty, 2)

        rationale = self._build_rationale(importances, features)

        return PredictionResult(
            predicted_evs=round(predicted_evs, 1),
            predicted_grade=grade,
            confidence=confidence,
            feature_importances=importances,
            rationale=rationale,
        )

    def update(self, features: SessionFeatures, actual_evs: float) -> None:
        """Online gradient descent update from observed outcome."""
        fv = self._featurize(features)
        names = list(fv.keys())
        vals = [fv[n] for n in names]
        old_weights = [self._weights.get(n, 0.0) for n in names]
        intercept = self._weights.get("intercept", 45.0)

        predicted = intercept + sum(v * w for v, w in zip(vals, old_weights, strict=False))
        error = actual_evs - predicted

        if _HAS_RUST:
            new_weights = _rust_grad(old_weights, vals, error, self._lr)
            for n, nw in zip(names, new_weights, strict=False):
                self._weights[n] = nw
        else:
            for name, val in zip(names, vals, strict=False):
                self._weights[name] = self._weights.get(name, 0.0) + self._lr * error * val

        self._weights["intercept"] = intercept + self._lr * error
        self._n_updates += 1

    def get_weights(self) -> dict[str, float]:
        """Return a copy of the current weights, the intercept included."""
        return dict(self._weights)

    @staticmethod
    def extract_features(
        user_history: list[dict[str, Any]],
        protocol_id: str,
        session_time: datetime | None = None,
        duration_min: float = 30.0,
        has_biometric: bool = False,
    ) -> SessionFeatures:
        """Extract features from session history records.

        Each history dict should have: protocol_id, evs_avg, created_at (ISO string or datetime).
        """
        now = session_time or datetime.now()
        protocol_sessions = [h for h in user_history if h.get("protocol_id") == protocol_id]
        evs_values = [h["evs_avg"] for h in user_history if h.get("evs_avg") is not None]

        avg_evs = sum(evs_values) / len(evs_values) if evs_values else 50.0
        best_evs = max(evs_values) if evs_values else 50.0

        # Trend: slope of last 10 EVS values
        recent = evs_values[-10:]
        slope = 0.0
        if len(recent) >= 3:
            n = len(recent)
            x_mean = (n - 1) / 2.0
            y_mean = sum(recent) / n
            num = sum((i - x_mean) * (y - y_mean) for i, y in enumerate(recent))
            den = sum((i - x_mean) ** 2 for i in range(n))
            slope = num / den if den > 0 else 0.0

        # Days since last session
        days_gap = 7.0
        if user_history:
            last = user_history[-1]
            last_time = last.get("created_at")
            if isinstance(last_time, str):
                try:
                    last_time = datetime.fromisoformat(last_time)
                except ValueError:
                    last_time = None
            if isinstance(last_time, datetime):
                days_gap = max(0.0, _elapsed_days(now, last_time))

        hour = now.hour

        return SessionFeatures(
            user_session_count=len(user_history),
            protocol_session_count=len(protocol_sessions),
            avg_prior_evs=avg_evs,
            best_prior_evs=best_evs,
            trend_slope=slope,
            hour_of_day=hour,
            is_morning=5 <= hour < 12,
            is_evening=hour >= 20,
            duration_min=duration_min,
            has_biometric_device=has_biometric,
            experience_sessions=len(user_history),
            days_since_last_session=days_gap,
        )

    @staticmethod
    def _featurize(f: SessionFeatures) -> dict[str, float]:
        return {
            "user_session_count": min(f.user_session_count, 100) / 100.0,
            "protocol_session_count": min(f.protocol_session_count, 50) / 50.0,
            "avg_prior_evs": f.avg_prior_evs / 100.0,
            "best_prior_evs": f.best_prior_evs / 100.0,
            "trend_slope": max(-5.0, min(5.0, f.trend_slope)),
            "is_morning": 1.0 if f.is_morning else 0.0,
            "is_evening": 1.0 if f.is_evening else 0.0,
            "duration_min": f.duration_min / 60.0,
            "has_biometric_device": 1.0 if f.has_biometric_device else 0.0,
            "experience_sessions": min(f.experience_sessions, 100) / 100.0,
            "days_since_last_session": min(f.days_since_last_session, 30) / 30.0,
        }

    @staticmethod
    def _build_rationale(importances: dict[str, float], features: SessionFeatures) -> list[str]:
        rationale: list[str] = []
        top = sorted(importances.items(), key=lambda x: -abs(x[1]))[:3]
        for name, contrib in top:
            direction = "positive" if contrib > 0 else "negative"
            rationale.append(f"{name}: {direction} impact ({contrib:+.1f})")
        if features.user_session_count < 5:
            rationale.append("Limited history — prediction confidence is low")
        return rationale
