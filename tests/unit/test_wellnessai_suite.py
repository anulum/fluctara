# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test WellnessAI Engine
"""Tests for the predictive wellness engine.

Covers the engine facade (record/history/dashboard), the trend analyser
(linear-regression direction and weekly pattern detection), the feature-
weighted predictive model and its trajectory regression-to-mean, the risk
assessor including the Rust/Python parity of the weighted-dot-product score
and threshold classification, the recommendation library filtering, the
daily-insight templates, the timestamp normaliser, and a record+predict
timing budget.

Rust path: py_risk_score (weighted dot product, clamped 0–1) and
py_risk_level (score → low/moderate/high/critical).
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any

import pytest

from fluctara.wellness.fixed_weight_rules import UnknownScoreTypeError
from fluctara.wellnessai import suite as wellness_engine
from fluctara.wellnessai.suite import (
    InsightGenerator,
    PredictiveModel,
    RecommendationGenerator,
    RiskAssessor,
    TrendAnalyzer,
    WellnessAI,
    WellnessDataPoint,
    _linear_regression,
    _normalize_timestamp,
)
from tests.unit._perf_budget import perf_budget


class TestWellnessAI:
    """The engine facade: recording, history, scores, trends and the dashboard."""

    def setup_method(self) -> Any:
        """Create an in-memory engine."""
        self.engine = WellnessAI()

    def test_record_data(self) -> None:
        """One value is recorded."""
        result = self.engine.record_data("u1", "stress", 7.0)
        assert result["metric"] == "stress"
        assert result["value"] == 7.0

    def test_record_data_with_source(self) -> None:
        """The source is kept."""
        result = self.engine.record_data("u1", "stress", 7.0, source="oura")
        assert result["source"] == "oura"

    def test_record_batch(self) -> None:
        """A batch reports added and total counts."""
        batch = [
            {"metric": "stress", "value": 5},
            {"metric": "sleep", "value": 7, "source": "oura"},
        ]
        result = self.engine.record_batch("u1", batch)
        assert result["added"] == 2
        assert result["total"] == 2

    def test_record_batch_with_timestamp(self) -> None:
        """A batch value keeps its own timestamp."""
        batch = [
            {"metric": "stress", "value": 5, "timestamp": "2025-01-01T00:00:00+00:00"},
        ]
        result = self.engine.record_batch("u1", batch)
        assert result["added"] == 1

    def test_record_batch_with_null_timestamp_defaults_to_isoformat(self) -> None:
        """A value without a timestamp is recorded now."""
        result = self.engine.record_batch(
            "u1",
            [{"metric": "stress", "value": 5, "timestamp": None}],
        )
        assert result["added"] == 1
        history = self.engine.get_history("u1")
        assert isinstance(history[0]["timestamp"], str)
        assert history[0]["timestamp"]

    def test_get_history(self) -> None:
        """History filters by metric."""
        self.engine.record_data("u1", "stress", 5.0)
        self.engine.record_data("u1", "mood", 7.0)
        all_history = self.engine.get_history("u1")
        assert len(all_history) == 2
        stress_only = self.engine.get_history("u1", metric="stress")
        assert len(stress_only) == 1

    def test_get_history_limit(self) -> None:
        """History returns the latest values up to the limit."""
        for i in range(10):
            self.engine.record_data("u1", "mood", float(i))
        history = self.engine.get_history("u1", limit=5)
        assert len(history) == 5

    def test_get_predictions(self) -> None:
        """A fixed-weight score is returned per type."""
        results = self.engine.get_predictions("u1", ["mood"], {"sleep_quality": 7.0})
        assert len(results) == 1
        assert results[0]["prediction_type"] == "mood"

    def test_get_trajectory(self) -> None:
        """A type with history is extrapolated; one without is listed as insufficient."""
        self.engine.record_batch(
            "u1",
            [
                {"metric": "mood", "value": v, "timestamp": f"2025-01-0{d}T08:00:00+00:00"}
                for d, v in ((1, 4.0), (2, 5.0), (3, 6.0))
            ],
        )
        result = self.engine.get_trajectory("u1", ["mood", "stress"], days_ahead=3)
        assert [day["predictions"]["mood"] for day in result["trajectory"]] == [7.0, 8.0, 9.0]
        assert result["insufficient_history"] == ["stress"]
        assert "your own recorded ratings" in result["basis"]
        empty = self.engine.get_trajectory("u2", ["mood"], days_ahead=3)
        assert empty["trajectory"] == [] and empty["insufficient_history"] == ["mood"]

    def test_get_risk(self) -> None:
        """A known risk type is scored."""
        result = self.engine.get_risk("u1", "burnout", {"work_hours": 8, "stress_level": 7})
        assert "risk_level" in result

    def test_get_risk_unknown_type_raises(self) -> None:
        """An unknown risk type raises KeyError."""
        with pytest.raises(KeyError):
            self.engine.get_risk("u1", "nonexistent", {})

    def test_get_recommendations(self) -> None:
        """Recommendations are returned for goals."""
        recs = self.engine.get_recommendations("u1", ["focus", "sleep"])
        assert isinstance(recs, list)

    def test_get_recommendations_with_time(self) -> None:
        """The time budget filters recommendations."""
        recs = self.engine.get_recommendations("u1", ["mood"], available_time=15)
        for r in recs:
            assert r["duration_minutes"] <= 15

    def test_get_trends(self) -> None:
        """A trend is returned for a metric."""
        for i in range(5):
            self.engine.record_data("u1", "mood", 5 + i * 0.1)
        trends = self.engine.get_trends("u1", ["mood"])
        assert len(trends) == 1

    def test_get_trends_multiple_metrics(self) -> None:
        """A trend is returned for each metric."""
        for _i in range(5):
            self.engine.record_data("u1", "mood", 5.0)
            self.engine.record_data("u1", "stress", 3.0)
        trends = self.engine.get_trends("u1", ["mood", "stress"])
        assert len(trends) == 2

    def test_get_trends_with_null_batch_timestamp(self) -> None:
        """Values recorded now enter the trend window."""
        self.engine.record_batch(
            "u1",
            [
                {"metric": "mood", "value": 5, "timestamp": None},
                {"metric": "mood", "value": 6, "timestamp": None},
            ],
        )
        trends = self.engine.get_trends("u1", ["mood"])
        assert len(trends) == 1
        assert trends[0]["metric"] == "mood"

    def test_get_patterns(self) -> None:
        """Patterns are returned for a metric."""
        result = self.engine.get_patterns("u1", "mood")
        assert result["metric"] == "mood"

    def test_get_daily_insights(self) -> None:
        """Insights are returned for supplied values."""
        insights = self.engine.get_daily_insights("u1", {"stress_level": 8.0})
        assert len(insights) > 0

    def test_get_dashboard_empty(self) -> None:
        """An account without data has an empty dashboard."""
        dash = self.engine.get_dashboard("u1")
        assert dash["total_data_points"] == 0

    def test_get_dashboard_with_data(self) -> None:
        """The dashboard lists metrics and latest values."""
        self.engine.record_data("u1", "mood", 7.0)
        self.engine.record_data("u1", "stress", 3.0)
        dash = self.engine.get_dashboard("u1")
        assert dash["total_data_points"] == 2
        assert len(dash["tracked_metrics"]) == 2
        assert "mood" in dash["latest_values"]

    def test_get_dashboard_data_span(self) -> None:
        """The dashboard reports the days between the first and last value."""
        self.engine.record_batch(
            "u1",
            [
                {"metric": "mood", "value": 5, "timestamp": "2025-01-01T00:00:00+00:00"},
                {"metric": "mood", "value": 6, "timestamp": "2025-01-10T00:00:00+00:00"},
            ],
        )
        dash = self.engine.get_dashboard("u1")
        assert dash["data_span_days"] == 9

    def test_get_dashboard_with_null_batch_timestamp(self) -> None:
        """Values recorded now are counted on the dashboard."""
        self.engine.record_batch(
            "u1",
            [
                {"metric": "mood", "value": 5, "timestamp": None},
                {"metric": "stress", "value": 3, "timestamp": None},
            ],
        )
        dash = self.engine.get_dashboard("u1")
        assert dash["total_data_points"] == 2


class TestTrendAnalyzer:
    """Linear-regression direction classification and weekly pattern buckets."""

    @staticmethod
    def _series(metric: str, values: list[float]) -> list[WellnessDataPoint]:
        # Distinct ascending ISO timestamps keep the regression x-axis ordered.
        """Return values of ``metric`` on consecutive days."""
        return [
            WellnessDataPoint(
                timestamp=f"2025-06-{i + 1:02d}T08:00:00+00:00", metric=metric, value=v
            )
            for i, v in enumerate(values)
        ]

    def test_insufficient_data(self) -> None:
        """No values give insufficient data."""
        result = TrendAnalyzer().analyze_trend([], "mood")
        assert result["direction"] == "insufficient_data"
        assert result["n"] == 0

    def test_improving_direction(self) -> None:
        """Rising mood is improving."""
        data = self._series("mood", [5.0, 6.0, 7.0, 8.0])
        result = TrendAnalyzer().analyze_trend(data, "mood", window_days=3650)
        assert result["direction"] == "improving"
        assert result["slope"] > 0

    def test_declining_direction(self) -> None:
        """Falling mood is declining."""
        data = self._series("mood", [8.0, 7.0, 6.0, 5.0])
        result = TrendAnalyzer().analyze_trend(data, "mood", window_days=3650)
        assert result["direction"] == "declining"

    def test_stable_direction(self) -> None:
        """Constant mood is stable."""
        data = self._series("mood", [5.0, 5.0, 5.0, 5.0])
        result = TrendAnalyzer().analyze_trend(data, "mood", window_days=3650)
        assert result["direction"] == "stable"
        assert result["r_squared"] == 0.0

    def test_detect_patterns_too_few(self) -> None:
        """Fewer than seven values give no weekly pattern."""
        data = self._series("mood", [5.0, 6.0])
        result = TrendAnalyzer().detect_patterns(data, "mood")
        assert result["weekly_pattern"] is None

    def test_detect_patterns_weekly_buckets(self) -> None:
        """Seven or more values give weekday averages."""
        data = self._series("mood", [5.0, 6.0, 7.0, 8.0, 6.0, 5.0, 7.0, 8.0])
        result = TrendAnalyzer().detect_patterns(data, "mood")
        assert result["weekly_pattern"] is not None
        assert all(isinstance(v, float) for v in result["weekly_pattern"].values())

    def test_stored_points_with_bad_timestamps_are_left_out(self) -> None:
        """Points stored earlier without an ISO-8601 timestamp are skipped; naive ones are UTC."""
        engine = WellnessAI()
        engine._store(
            "timeseries",
            "old",
            {
                "points": [
                    {"timestamp": "not-a-date", "metric": "mood", "value": 9.0},
                    {"timestamp": "2025-01-01T08:00:00", "metric": "mood", "value": 5.0},
                ]
            },
            user_id="old",
        )
        history = engine.get_history("old")
        assert [p["timestamp"] for p in history] == ["2025-01-01T08:00:00+00:00"]
        assert engine.get_dashboard("old")["total_data_points"] == 1

    def test_rising_stress_is_declining(self) -> None:
        """Rising stress is worded declining; an unknown metric rises."""
        stress = TrendAnalyzer().analyze_trend(
            self._series("stress", [2.0, 4.0, 6.0, 8.0]), "stress", window_days=3650
        )
        assert (stress["direction"], stress["metric_direction"]) == ("declining", "lower_is_better")
        other = TrendAnalyzer().analyze_trend(
            self._series("steps", [2.0, 4.0, 6.0, 8.0]), "steps", window_days=3650
        )
        assert other["direction"] == "rising"
        assert other["change_pct"] == 120.0


class TestPredictiveModel:
    """Feature-weighted scoring across every prediction type and trajectory decay."""

    def test_predict_all_types_bounded(self) -> None:
        """Every type scores within 0-10, states its method and claims no confidence."""
        types = ["mood", "stress", "sleep", "energy", "focus", "anxiety", "burnout", "relapse"]
        results = PredictiveModel().predict(types, {"sleep_quality": 8.0, "stress_level": 2.0})
        assert len(results) == len(types)
        for r in results:
            assert 0.0 <= r.predicted_value <= 10.0
            assert len(r.factors) <= 5
            assert r.method == "fixed_weight_rule"
            assert not hasattr(r, "confidence")

    def test_predict_unknown_type_raises(self) -> None:
        """An unknown type raises KeyError instead of inventing a neutral score."""
        with pytest.raises(UnknownScoreTypeError) as refused:
            PredictiveModel().predict(["unmapped"], {"x": 1.0})
        # Still a KeyError for existing callers, but its text has no KeyError quotes.
        assert isinstance(refused.value, KeyError)
        assert str(refused.value) == "Unknown prediction type: unmapped"
        assert str(UnknownScoreTypeError()) == "unknown score type"


class TestRiskAssessor:
    """Weighted-dot-product score plus threshold classification, with Rust parity."""

    @pytest.mark.skipif(not wellness_engine._HAS_RUST, reason="requires the Rust extension")
    def test_quick_risk_score_rust_active_and_bounded(self) -> None:
        """The engine score stays within 0-1."""
        assert wellness_engine._HAS_RUST is True
        score = RiskAssessor.quick_risk_score([0.8, 0.6, 0.4], [0.3, 0.3, 0.4])
        assert 0.0 <= score <= 1.0

    def test_quick_risk_score_python_exact(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The Python score is the clamped dot product."""
        monkeypatch.setattr(wellness_engine, "_HAS_RUST", False)
        score = RiskAssessor.quick_risk_score([0.5, 0.5], [0.4, 0.4])
        assert score == pytest.approx(0.4)

    def test_quick_risk_score_clamps(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The Python score is clamped to 0-1."""
        monkeypatch.setattr(wellness_engine, "_HAS_RUST", False)
        assert RiskAssessor.quick_risk_score([1.0, 1.0], [0.9, 0.9]) == 1.0
        assert RiskAssessor.quick_risk_score([-1.0], [1.0]) == 0.0

    def test_quick_risk_score_rust_python_parity(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Engine and Python scores agree."""
        cases = [([0.2, 0.7], [0.5, 0.4]), ([0.9], [0.5]), ([0.1, 0.1, 0.1], [0.3, 0.3, 0.3])]
        rust = [RiskAssessor.quick_risk_score(f, w) for f, w in cases]
        monkeypatch.setattr(wellness_engine, "_HAS_RUST", False)
        py = [RiskAssessor.quick_risk_score(f, w) for f, w in cases]
        for r, p in zip(rust, py, strict=True):
            assert r == pytest.approx(p, abs=1e-6)

    @pytest.mark.parametrize(
        ("score", "level"),
        [(0.85, "critical"), (0.65, "high"), (0.4, "moderate"), (0.1, "low")],
    )
    def test_quick_risk_level_rust(self, score: Any, level: Any) -> None:
        """The engine level matches its threshold."""
        assert RiskAssessor.quick_risk_level(score) == level

    @pytest.mark.parametrize(
        ("score", "level"),
        [(0.85, "critical"), (0.65, "high"), (0.4, "moderate"), (0.1, "low")],
    )
    def test_quick_risk_level_python(self, monkeypatch: Any, score: Any, level: Any) -> None:
        """The Python level matches its threshold."""
        monkeypatch.setattr(wellness_engine, "_HAS_RUST", False)
        assert RiskAssessor.quick_risk_level(score) == level

    def test_assess_risk_critical_extreme(self) -> None:
        """Extreme indicators reach the critical level."""
        ind: dict[str, float] = {
            "work_hours": 10,
            "stress_level": 10,
            "sleep_deficit": 10,
            "recovery_time": 0,
            "social_isolation": 10,
            "cynicism": 10,
        }
        result = RiskAssessor().assess_risk("burnout", ind)
        assert result.risk_level == "critical"
        assert result.risk_score >= 0.8
        assert result.recommendations

    def test_assess_risk_low_extreme(self) -> None:
        """Favourable indicators stay low."""
        ind: dict[str, float] = {
            "work_hours": 0,
            "stress_level": 0,
            "sleep_deficit": 0,
            "recovery_time": 10,
            "social_isolation": 0,
            "cynicism": 0,
        }
        result = RiskAssessor().assess_risk("burnout", ind)
        assert result.risk_level == "low"

    def test_assess_risk_moderate_level(self) -> None:
        # A single mildly elevated indicator lands the score in the moderate
        # band (>= 0.35 and < 0.60 for the burnout thresholds).
        """One elevated indicator is moderate."""
        result = RiskAssessor().assess_risk("burnout", {"stress_level": 8})
        assert result.risk_level == "moderate"

    def test_assess_risk_skips_missing_indicators(self) -> None:
        """Missing indicators are skipped."""
        result = RiskAssessor().assess_risk("relapse", {"trigger_exposure": 9})
        assert len(result.contributing_factors) == 1
        assert "not a clinical assessment" in result.basis

    def test_crisis_risk_is_never_scored(self) -> None:
        """Crisis risk raises instead of producing a number."""
        with pytest.raises(wellness_engine.CrisisRiskNotScoredError):
            RiskAssessor().assess_risk("crisis", {"distress_level": 9})

    def test_assess_risk_unknown_raises(self) -> None:
        """An unknown risk type raises KeyError."""
        with pytest.raises(UnknownScoreTypeError) as refused:
            RiskAssessor().assess_risk("nope", {})
        assert str(refused.value) == "Unknown risk type: nope"

    def test_assess_risk_relapse_levels(self) -> None:
        """Worse relapse indicators score higher."""
        high = RiskAssessor().assess_risk(
            "relapse", {"trigger_exposure": 10, "coping_skills_used": 0, "support_system": 0}
        )
        low = RiskAssessor().assess_risk(
            "relapse", {"trigger_exposure": 0, "coping_skills_used": 10, "support_system": 10}
        )
        assert high.risk_score > low.risk_score


class TestRecommendationGenerator:
    """Goal-overlap filtering, time gating, priority sort, and capacity cap."""

    def test_recommend_filters_by_goal_overlap(self) -> None:
        """Only recommendations serving a requested goal are returned, without invented impact."""
        recs = RecommendationGenerator().recommend("u", ["sleep"])
        assert {r.title for r in recs} == {"Listening Session", "Sleep Routine"}
        assert all(r.priority == 1.0 for r in recs)
        assert all(not hasattr(r, "expected_impact") and not hasattr(r, "confidence") for r in recs)

    def test_recommend_empty_when_no_goal_match(self) -> None:
        """No matching goal gives no recommendation."""
        recs = RecommendationGenerator().recommend("u", ["nonexistent_goal"])
        assert recs == []

    def test_recommend_time_gate_excludes_long_items(self) -> None:
        """Items longer than the budget are left out."""
        recs = RecommendationGenerator().recommend("u", ["mood"], available_time=10)
        assert all(r.duration_minutes <= 10 for r in recs)

    def test_recommend_sorted_by_priority_desc(self) -> None:
        """Recommendations are sorted by priority, at most six."""
        recs = RecommendationGenerator().recommend("u", ["mood", "stress", "anxiety", "focus"])
        priorities = [r.priority for r in recs]
        assert priorities == sorted(priorities, reverse=True)
        assert len(recs) <= 6


class TestInsightGenerator:
    """Threshold-triggered templates and the all-normal fallback."""

    def test_high_stress_triggers_insight(self) -> None:
        """A high stress value triggers its suggestion."""
        out = InsightGenerator().daily_insights("u", {"stress_level": 8.0})
        assert any("stress" in t.lower() for t in out)

    def test_low_sleep_triggers_insight(self) -> None:
        """A low sleep value triggers its suggestion."""
        out = InsightGenerator().daily_insights("u", {"sleep_quality": 3.0})
        assert len(out) >= 1

    def test_all_normal_fallback(self) -> None:
        """No crossed threshold says so."""
        out = InsightGenerator().daily_insights("u", {"stress_level": 5.0, "sleep_quality": 7.0})
        assert out == ["None of the values you rated crossed a suggestion threshold."]

    def test_missing_features_skipped(self) -> None:
        """No values give the no-threshold message."""
        out = InsightGenerator().daily_insights("u", {})
        assert len(out) == 1


class TestWellnessHelpers:
    """Timestamp normalisation and the linear-regression primitive."""

    def test_normalize_naive_datetime_gets_utc(self) -> None:
        """A naive datetime is taken as UTC."""
        out = _normalize_timestamp(datetime(2025, 1, 1, 12, 0))
        assert out.endswith("+00:00")

    def test_normalize_aware_datetime_converts_utc(self) -> None:
        """An aware datetime is converted to UTC."""
        from datetime import timedelta, timezone

        aware = datetime(2025, 1, 1, 12, 0, tzinfo=timezone(timedelta(hours=2)))
        out = _normalize_timestamp(aware)
        assert "+00:00" in out

    def test_normalize_string(self) -> None:
        """An ISO-8601 string is normalised to UTC; another string raises."""
        assert _normalize_timestamp("2025-01-01T02:00:00+02:00") == "2025-01-01T00:00:00+00:00"
        with pytest.raises(ValueError):
            _normalize_timestamp("   ")

    def test_normalize_none_defaults_to_now(self) -> None:
        """No timestamp means now."""
        assert _normalize_timestamp(None).endswith("+00:00")

    def test_linear_regression_single_point(self) -> None:
        """One point has no slope."""
        slope, intercept, r2 = _linear_regression([0.0], [4.0])
        assert slope == 0.0
        assert intercept == 4.0
        assert r2 == 0.0

    def test_linear_regression_perfect_fit(self) -> None:
        """A perfect line has R² of 1."""
        slope, intercept, r2 = _linear_regression([0.0, 1.0, 2.0], [0.0, 2.0, 4.0])
        assert slope == pytest.approx(2.0)
        assert r2 == pytest.approx(1.0)

    def test_linear_regression_flat_x(self) -> None:
        """Identical x values give no slope."""
        slope, _intercept, _r2 = _linear_regression([3.0, 3.0, 3.0], [1.0, 2.0, 3.0])
        assert slope == 0.0


class TestWellnessAIPerformance:
    """Recording and prediction sit on the request path; keep them cheap."""

    def test_record_and_predict_budget(self) -> None:
        """Recording and scoring stay within the timing budget."""
        engine = WellnessAI()
        start = time.perf_counter()
        for i in range(2_000):
            engine.record_data("perf", "mood", float(i % 10))
            engine.get_predictions("perf", ["mood"], {"sleep_quality": 7.0})
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(4.5), f"record+predict too slow: {elapsed:.3f}s for 2k cycles"
