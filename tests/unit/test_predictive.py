# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Predictive
"""Tests for the in-memory predictive health store.

Covers registered-metric recording and reading, direction-aware trends, the trend-based risk
rule, cohorts, the intervention lifecycle, per-day forecasts over recorded time and the
population summary.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest

import fluctara.predictive.health as health_module
from fluctara.predictive.health import PredictiveHealth, TrendDirection
from fluctara.predictive.trends import RISK_BASIS
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget
from tests.unit._stepping_clock import stepping_datetime

START = datetime(2026, 9, 1, 8, 0, tzinfo=UTC)


@pytest.fixture
def daily(monkeypatch: pytest.MonkeyPatch) -> None:
    """Record each reading one day after the previous one."""
    monkeypatch.setattr(health_module, "datetime", stepping_datetime(START, timedelta(days=1)))


class TestMetrics:
    """Recording and reading registered metrics."""

    def test_record_metric_takes_the_registered_unit(self) -> None:
        """A heart-rate reading is stored in bpm."""
        m = PredictiveHealth().record_metric("u1", "heart_rate", 72.0, source="strap")
        assert m.metric_id
        assert m.unit == "bpm"
        assert m.value == 72.0
        assert m.source == "strap"

    @pytest.mark.parametrize("metric_type", ["hrv", "evs", "custom"])
    def test_unregistered_metric_is_refused(self, metric_type: str) -> None:
        """An unregistered metric type raises and stores nothing."""
        eng = PredictiveHealth()
        with pytest.raises(ValueError, match="Unknown metric type"):
            eng.record_metric("u1", metric_type, 1.0)
        assert eng.get_metrics("u1") == []

    def test_get_metrics_filters_and_limits_newest_first(self, daily: None) -> None:
        """Readings come newest first, filtered by type before the limit."""
        eng = PredictiveHealth()
        eng.record_metric("u1", "heart_rate", 72.0)
        eng.record_metric("u1", "hrv_rmssd", 45.0)
        eng.record_metric("u1", "heart_rate", 74.0)
        assert len(eng.get_metrics("u1")) == 3
        heart = eng.get_metrics("u1", metric_type="heart_rate", limit=1)
        assert [m["value"] for m in heart] == [74.0]


class TestTrends:
    """Trends worded by each metric's direction."""

    def test_one_reading_is_stable(self) -> None:
        """A single reading has a stable trend and a sample size of one."""
        eng = PredictiveHealth()
        eng.record_metric("u1", "hrv_rmssd", 40.0)
        trend = eng.compute_trend("u1", "hrv_rmssd")
        assert trend["trend"] == TrendDirection.STABLE.value
        assert trend["sample_size"] == 1
        assert trend["change_pct"] is None

    def test_rising_hrv_is_improving(self) -> None:
        """HRV rising by far more than 5 % is improving."""
        eng = PredictiveHealth()
        for i in range(10):
            eng.record_metric("u1", "hrv_rmssd", 30.0 + i * 5)
        trend = eng.compute_trend("u1", "hrv_rmssd")
        assert trend["trend"] == TrendDirection.IMPROVING.value
        assert trend["direction"] == "higher_is_better"
        assert trend["slope"] == 5.0

    def test_falling_stress_is_improving_and_rising_stress_is_declining(self) -> None:
        """Stress is lower-is-better, so its fall improves and its rise declines."""
        eng = PredictiveHealth()
        for i in range(10):
            eng.record_metric("u1", "stress_index", 80.0 - i * 5)
            eng.record_metric("u2", "stress_index", 30.0 + i * 5)
        assert eng.compute_trend("u1", "stress_index")["trend"] == TrendDirection.IMPROVING.value
        assert eng.compute_trend("u2", "stress_index")["trend"] == TrendDirection.DECLINING.value

    def test_constant_readings_are_stable(self) -> None:
        """Unchanging readings are stable."""
        eng = PredictiveHealth()
        for _ in range(10):
            eng.record_metric("u1", "hrv_rmssd", 50.0)
        assert eng.compute_trend("u1", "hrv_rmssd")["trend"] == TrendDirection.STABLE.value

    def test_window_limits_the_readings_analysed(self) -> None:
        """Only the last ``window`` readings are fitted."""
        eng = PredictiveHealth()
        for value in (10.0, 90.0, 50.0, 50.0, 50.0):
            eng.record_metric("u1", "mood_score", value)
        trend = eng.compute_trend("u1", "mood_score", window=3)
        assert trend["sample_size"] == 3
        assert trend["trend"] == TrendDirection.STABLE.value

    def test_neutral_metric_rises(self) -> None:
        """A neutral metric's increase is rising, not improving."""
        eng = PredictiveHealth()
        for i in range(4):
            eng.record_metric("u1", "session_duration", 600.0 + i * 120)
        assert eng.compute_trend("u1", "session_duration")["trend"] == TrendDirection.RISING.value

    def test_unregistered_metric_trend_is_refused(self) -> None:
        """Asking for the trend of an unregistered metric raises."""
        with pytest.raises(ValueError, match="Unknown metric type: hrv"):
            PredictiveHealth().compute_trend("u1", "hrv")


class TestRisk:
    """The trend-based risk rule applied to one account."""

    def test_no_data_is_low(self) -> None:
        """Without readings the level is low and the basis is recorded."""
        profile = PredictiveHealth().assess_risk("u1")
        assert profile.overall_risk == "low"
        assert profile.metrics_assessed == 0
        assert profile.basis == RISK_BASIS

    def test_stable_metrics_are_low(self) -> None:
        """Stable readings are not a risk factor."""
        eng = PredictiveHealth()
        for _ in range(5):
            eng.record_metric("u1", "heart_rate", 70.0)
            eng.record_metric("u1", "hrv_rmssd", 50.0)
        profile = eng.assess_risk("u1")
        assert profile.overall_risk == "low"
        assert profile.metrics_assessed == 2

    def test_falling_stress_and_pain_are_not_risks(self) -> None:
        """Improving lower-is-better metrics leave the level low."""
        eng = PredictiveHealth()
        for i in range(5):
            eng.record_metric("u1", "stress_index", 80.0 - i * 10)
            eng.record_metric("u1", "pain_level", 8.0 - i)
        assert eng.assess_risk("u1").overall_risk == "low"

    def test_one_of_two_metrics_declining_is_high(self) -> None:
        """Rising heart rate beside stable HRV declines in half the metrics: high."""
        eng = PredictiveHealth()
        for i in range(5):
            eng.record_metric("u1", "heart_rate", 60.0 + i * 10)
            eng.record_metric("u1", "hrv_rmssd", 50.0)
        profile = eng.assess_risk("u1")
        assert profile.overall_risk == "high"
        assert profile.declining_share == 0.5
        assert [f["metric"] for f in profile.factors] == ["heart_rate"]

    def test_get_risk_and_missing(self) -> None:
        """The stored result is returned; an unassessed account has none."""
        eng = PredictiveHealth()
        eng.record_metric("u1", "heart_rate", 72)
        eng.assess_risk("u1")
        stored = must(eng.get_risk("u1"))
        assert stored["user_id"] == "u1"
        assert stored["basis"] == RISK_BASIS
        assert eng.get_risk("nope") is None


class TestCohorts:
    """Cohort membership."""

    def test_create_and_list_cohorts(self) -> None:
        """Created cohorts carry their criteria and are listed."""
        eng = PredictiveHealth()
        c = eng.create_cohort("Stress Study", criteria={"min_stress": 50})
        eng.create_cohort("B")
        assert c.cohort_id
        assert c.criteria == {"min_stress": 50}
        assert len(eng.list_cohorts()) == 2

    def test_add_once_remove_and_not_found(self) -> None:
        """An account is added once, removed, and unknown cohorts give ``None``."""
        eng = PredictiveHealth()
        c = eng.create_cohort("c1")
        eng.add_to_cohort(c.cohort_id, "u1")
        assert must(eng.add_to_cohort(c.cohort_id, "u1"))["member_ids"] == ["u1"]
        assert "u1" not in must(eng.remove_from_cohort(c.cohort_id, "u1"))["member_ids"]
        assert "stranger" not in must(eng.remove_from_cohort(c.cohort_id, "stranger"))["member_ids"]
        assert must(eng.get_cohort(c.cohort_id))["name"] == "c1"
        assert eng.get_cohort("nope") is None
        assert eng.add_to_cohort("ghost", "u1") is None
        assert eng.remove_from_cohort("ghost", "u1") is None


class TestInterventions:
    """The intervention lifecycle."""

    def test_lifecycle(self) -> None:
        """An intervention is proposed, started and completed with its effectiveness."""
        eng = PredictiveHealth()
        iv = eng.create_intervention("u1", "Relaxation Protocol")
        assert iv.status == "proposed"
        assert must(eng.start_intervention(iv.intervention_id))["status"] == "active"
        completed = must(eng.complete_intervention(iv.intervention_id, 0.85))
        assert completed["status"] == "completed"
        assert completed["effectiveness"] == 0.85
        assert eng.get_intervention(iv.intervention_id) is not None

    def test_cancel_and_clamp(self) -> None:
        """Cancelling works and effectiveness above 1 is clamped."""
        eng = PredictiveHealth()
        cancelled = eng.create_intervention("u1", "Cancelled")
        assert must(eng.cancel_intervention(cancelled.intervention_id))["status"] == "cancelled"
        clamped = eng.create_intervention("u1", "Clamped")
        assert must(eng.complete_intervention(clamped.intervention_id, 5.0))["effectiveness"] == 1.0

    def test_not_found(self) -> None:
        """Unknown interventions give ``None`` on every operation."""
        eng = PredictiveHealth()
        assert eng.start_intervention("nope") is None
        assert eng.complete_intervention("nope", 0.5) is None
        assert eng.cancel_intervention("nope") is None
        assert eng.get_intervention("nope") is None

    def test_list_by_user_and_status(self) -> None:
        """Listings filter by account and status."""
        eng = PredictiveHealth()
        iv1 = eng.create_intervention("u1", "A")
        eng.create_intervention("u2", "B")
        eng.start_intervention(iv1.intervention_id)
        assert len(eng.list_interventions()) == 2
        assert [i["user_id"] for i in eng.list_interventions(user_id="u1")] == ["u1"]
        assert [i["status"] for i in eng.list_interventions(status="active")] == ["active"]


class TestForecast:
    """Per-day forecasts over recorded time."""

    def test_daily_readings_extrapolate(self, daily: None) -> None:
        """Mood rising one point a day predicts the next days on the same line."""
        eng = PredictiveHealth()
        for i in range(10):
            eng.record_metric("u1", "mood_score", 60.0 + i)
        forecast = eng.forecast("u1", "mood_score", horizon_days=3)
        assert forecast["user_id"] == "u1"
        assert forecast["predicted_values"] == [70.0, 71.0, 72.0]
        assert forecast["slope_per_day"] == 1.0
        assert forecast["trend"] == TrendDirection.IMPROVING.value
        assert "confidence" not in forecast

    def test_falling_stress_forecast_is_improving(self, daily: None) -> None:
        """A forecast words the trend by the metric's direction."""
        eng = PredictiveHealth()
        for i in range(10):
            eng.record_metric("u1", "stress_index", 90.0 - i * 5)
        assert eng.forecast("u1", "stress_index")["trend"] == TrendDirection.IMPROVING.value

    def test_readings_within_one_day_predict_nothing(self) -> None:
        """Readings recorded moments apart span less than a day and predict nothing."""
        eng = PredictiveHealth()
        for i in range(5):
            eng.record_metric("u1", "hrv_rmssd", 50.0 + i)
        forecast = eng.forecast("u1", "hrv_rmssd")
        assert forecast["predicted_values"] == []
        assert forecast["span_days"] < 1.0

    def test_unregistered_metric_forecast_is_refused(self) -> None:
        """Asking for the forecast of an unregistered metric raises."""
        with pytest.raises(ValueError, match="Unknown metric type"):
            PredictiveHealth().forecast("u1", "evs")


def test_population_summary() -> None:
    """The summary counts accounts, averages registered metrics and counts active interventions."""
    eng = PredictiveHealth()
    eng.record_metric("u1", "heart_rate", 72.0)
    eng.record_metric("u2", "heart_rate", 80.0)
    iv = eng.create_intervention("u1", "Protocol A")
    eng.start_intervention(iv.intervention_id)
    eng.assess_risk("u2")
    summary = eng.population_summary()
    assert summary["total_users"] == 2
    assert summary["avg_metrics"] == {"heart_rate": 76.0}
    assert summary["risk_distribution"] == {"low": 2, "moderate": 0, "high": 0, "critical": 0}
    assert summary["active_interventions"] == 1


class TestPredictivePerformance:
    """Metric ingest and risk assessment run on the population-health path."""

    def test_ingest_and_assess_budget(self) -> None:
        """Five thousand readings with a trend, risk and forecast stay within budget."""
        eng = PredictiveHealth()
        start = time.perf_counter()
        for i in range(5_000):
            eng.record_metric("u1", "hrv_rmssd", 40.0 + (i % 20))
        eng.compute_trend("u1", "hrv_rmssd")
        eng.assess_risk("u1")
        eng.forecast("u1", "hrv_rmssd")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"ingest+assess too slow: {elapsed:.3f}s"
