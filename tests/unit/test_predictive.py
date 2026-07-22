# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Predictive

from __future__ import annotations

import time

from fluctara.predictive.health import PredictiveHealth, TrendDirection
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def test_record_metric() -> None:
    eng = PredictiveHealth()
    m = eng.record_metric("u1", "heart_rate", 72.0)
    assert m.metric_id
    assert m.unit == "bpm"
    assert m.value == 72.0


def test_get_metrics() -> None:
    eng = PredictiveHealth()
    eng.record_metric("u1", "heart_rate", 72.0)
    eng.record_metric("u1", "hrv", 45.0)
    eng.record_metric("u1", "heart_rate", 74.0)
    all_m = eng.get_metrics("u1")
    assert len(all_m) == 3
    hr_m = eng.get_metrics("u1", metric_type="heart_rate")
    assert len(hr_m) == 2


def test_compute_trend_insufficient_data() -> None:
    eng = PredictiveHealth()
    eng.record_metric("u1", "hrv", 40.0)
    trend = eng.compute_trend("u1", "hrv")
    assert trend["trend"] == "stable"
    assert trend["sample_size"] == 1


def test_compute_trend_improving() -> None:
    eng = PredictiveHealth()
    for i in range(10):
        eng.record_metric("u1", "sleep_score", 50.0 + i * 5)
    trend = eng.compute_trend("u1", "sleep_score")
    assert trend["slope"] > 0
    assert trend["sample_size"] == 10


def test_assess_risk_no_data() -> None:
    eng = PredictiveHealth()
    profile = eng.assess_risk("u1")
    assert profile.overall_risk == "low"


def test_assess_risk_with_metrics() -> None:
    eng = PredictiveHealth()
    for i in range(5):
        eng.record_metric("u1", "stress_index", 80.0 - i)
    profile = eng.assess_risk("u1")
    assert profile.user_id == "u1"
    assert profile.overall_risk in ("low", "moderate", "high", "critical")


def test_get_risk() -> None:
    eng = PredictiveHealth()
    eng.assess_risk("u1")
    result = eng.get_risk("u1")
    assert result is not None
    assert result["user_id"] == "u1"
    assert eng.get_risk("nonexistent") is None


def test_create_cohort() -> None:
    eng = PredictiveHealth()
    c = eng.create_cohort("Stress Study", criteria={"min_stress": 50})
    assert c.cohort_id
    assert c.name == "Stress Study"


def test_add_to_cohort() -> None:
    eng = PredictiveHealth()
    c = eng.create_cohort("Group A")
    result = eng.add_to_cohort(c.cohort_id, "u1")
    assert result is not None
    assert "u1" in result["member_ids"]


def test_list_cohorts() -> None:
    eng = PredictiveHealth()
    eng.create_cohort("A")
    eng.create_cohort("B")
    assert len(eng.list_cohorts()) == 2


def test_create_and_start_intervention() -> None:
    eng = PredictiveHealth()
    iv = eng.create_intervention("u1", "Relaxation Protocol")
    assert iv.status == "proposed"
    started = eng.start_intervention(iv.intervention_id)
    assert must(started)["status"] == "active"


def test_complete_intervention() -> None:
    eng = PredictiveHealth()
    iv = eng.create_intervention("u1", "Test Protocol")
    eng.start_intervention(iv.intervention_id)
    completed = eng.complete_intervention(iv.intervention_id, 0.85)
    assert must(completed)["status"] == "completed"
    assert must(completed)["effectiveness"] == 0.85


def test_cancel_intervention() -> None:
    eng = PredictiveHealth()
    iv = eng.create_intervention("u1", "Cancelled")
    cancelled = eng.cancel_intervention(iv.intervention_id)
    assert must(cancelled)["status"] == "cancelled"


def test_list_interventions() -> None:
    eng = PredictiveHealth()
    eng.create_intervention("u1", "A")
    eng.create_intervention("u2", "B")
    all_iv = eng.list_interventions()
    assert len(all_iv) == 2
    u1_iv = eng.list_interventions(user_id="u1")
    assert len(u1_iv) == 1


def test_forecast_insufficient_data() -> None:
    eng = PredictiveHealth()
    eng.record_metric("u1", "heart_rate", 72.0)
    fc = eng.forecast("u1", "heart_rate")
    assert fc.confidence == 0.0
    assert len(fc.predicted_values) == 0


def test_forecast_with_data() -> None:
    eng = PredictiveHealth()
    for i in range(10):
        eng.record_metric("u1", "mood_score", 60.0 + i)
    fc = eng.forecast("u1", "mood_score", horizon_days=5)
    assert len(fc.predicted_values) == 5
    assert fc.confidence > 0


def test_population_summary() -> None:
    eng = PredictiveHealth()
    eng.record_metric("u1", "heart_rate", 72.0)
    eng.record_metric("u2", "heart_rate", 80.0)
    eng.create_intervention("u1", "Protocol A")
    summary = eng.population_summary()
    assert summary["total_users"] == 2
    assert "heart_rate" in summary["avg_metrics"]


class TestPredictiveHealth:
    """Trend, risk, cohort, intervention and forecast behaviour."""

    def test_compute_trend_declining(self) -> None:
        eng = PredictiveHealth()
        for i in range(10):
            eng.record_metric("u1", "stress_index", 80.0 - i * 5)
        assert eng.compute_trend("u1", "stress_index")["trend"] == TrendDirection.DECLINING.value

    def test_compute_trend_improving(self) -> None:
        eng = PredictiveHealth()
        for i in range(10):
            eng.record_metric("u1", "hrv", 30.0 + i * 5)
        assert eng.compute_trend("u1", "hrv")["trend"] == TrendDirection.IMPROVING.value

    def test_compute_trend_stable(self) -> None:
        eng = PredictiveHealth()
        for _i in range(10):
            eng.record_metric("u1", "hrv", 50.0)
        assert eng.compute_trend("u1", "hrv")["trend"] == TrendDirection.STABLE.value

    def test_assess_risk_declining_metrics(self) -> None:
        eng = PredictiveHealth()
        for i in range(5):
            eng.record_metric("u1", "heart_rate", 100.0 - i * 10)
            eng.record_metric("u1", "hrv", 50.0 - i * 8)
            eng.record_metric("u1", "stress_index", 80.0 - i * 10)
        assert eng.assess_risk("u1").overall_risk in ("low", "moderate", "high", "critical")

    def test_assess_risk_stable_metrics(self) -> None:
        eng = PredictiveHealth()
        for _i in range(5):
            eng.record_metric("u1", "heart_rate", 70.0)
        assert eng.assess_risk("u1").overall_risk in ("low", "moderate", "high", "critical")

    def test_get_risk_and_missing(self) -> None:
        eng = PredictiveHealth()
        eng.record_metric("u1", "heart_rate", 72)
        eng.assess_risk("u1")
        assert eng.get_risk("u1") is not None
        assert eng.get_risk("nope") is None

    def test_add_to_cohort_dedup(self) -> None:
        eng = PredictiveHealth()
        c = eng.create_cohort("c1")
        eng.add_to_cohort(c.cohort_id, "u1")
        eng.add_to_cohort(c.cohort_id, "u1")
        assert must(eng.get_cohort(c.cohort_id))["member_ids"].count("u1") == 1

    def test_remove_from_cohort_and_not_found(self) -> None:
        eng = PredictiveHealth()
        c = eng.create_cohort("c1")
        eng.add_to_cohort(c.cohort_id, "u1")
        assert "u1" not in must(eng.remove_from_cohort(c.cohort_id, "u1"))["member_ids"]
        assert eng.remove_from_cohort("nonexistent", "u1") is None

    def test_get_cohort_and_list(self) -> None:
        eng = PredictiveHealth()
        c = eng.create_cohort("c1")
        assert must(eng.get_cohort(c.cohort_id))["name"] == "c1"
        assert eng.get_cohort("nope") is None
        eng.create_cohort("c2")
        assert len(eng.list_cohorts()) >= 2

    def test_intervention_lifecycle(self) -> None:
        eng = PredictiveHealth()
        iv = eng.create_intervention("u1", "Test")
        assert must(eng.start_intervention(iv.intervention_id))["status"] == "active"
        completed = eng.complete_intervention(iv.intervention_id, 0.85)
        assert must(completed)["status"] == "completed"
        assert must(completed)["effectiveness"] == 0.85

    def test_cancel_intervention(self) -> None:
        eng = PredictiveHealth()
        iv = eng.create_intervention("u1", "Test")
        assert must(eng.cancel_intervention(iv.intervention_id))["status"] == "cancelled"

    def test_intervention_not_found_returns(self) -> None:
        eng = PredictiveHealth()
        assert eng.start_intervention("nope") is None
        assert eng.complete_intervention("nope", 0.5) is None
        assert eng.cancel_intervention("nope") is None
        assert eng.get_intervention("nope") is None

    def test_get_intervention_found(self) -> None:
        eng = PredictiveHealth()
        iv = eng.create_intervention("u1", "Test")
        assert eng.get_intervention(iv.intervention_id) is not None

    def test_list_interventions_by_user_and_status(self) -> None:
        eng = PredictiveHealth()
        iv1 = eng.create_intervention("u1", "A")
        eng.create_intervention("u2", "B")
        eng.start_intervention(iv1.intervention_id)
        assert all(i["user_id"] == "u1" for i in eng.list_interventions(user_id="u1"))
        assert all(i["status"] == "active" for i in eng.list_interventions(status="active"))

    def test_forecast_improving(self) -> None:
        eng = PredictiveHealth()
        for i in range(10):
            eng.record_metric("u1", "hrv", 30.0 + i * 5)
        fc = eng.forecast("u1", "hrv")
        assert fc.trend == TrendDirection.IMPROVING.value
        assert len(fc.predicted_values) > 0

    def test_forecast_declining(self) -> None:
        eng = PredictiveHealth()
        for i in range(10):
            eng.record_metric("u1", "stress_index", 90.0 - i * 5)
        assert eng.forecast("u1", "stress_index").trend == TrendDirection.DECLINING.value

    def test_forecast_stable(self) -> None:
        eng = PredictiveHealth()
        for _i in range(10):
            eng.record_metric("u1", "hrv", 50.0)
        assert eng.forecast("u1", "hrv").trend == TrendDirection.STABLE.value

    def test_forecast_insufficient_data(self) -> None:
        eng = PredictiveHealth()
        eng.record_metric("u1", "hrv", 50.0)
        fc = eng.forecast("u1", "hrv")
        assert fc.predicted_values == []
        assert fc.confidence == 0.0


class TestPredictiveEdgeCases:
    """Cohort not-found and effectiveness clamping."""

    def test_add_to_cohort_not_found(self) -> None:
        assert PredictiveHealth().add_to_cohort("ghost", "u1") is None

    def test_complete_intervention_clamps_effectiveness(self) -> None:
        eng = PredictiveHealth()
        iv = eng.create_intervention("u1", "Test")
        result = eng.complete_intervention(iv.intervention_id, 5.0)
        assert must(result)["effectiveness"] == 1.0

    def test_compute_trend_too_few_samples(self) -> None:
        eng = PredictiveHealth()
        eng.record_metric("u1", "hrv", 50.0)
        trend = eng.compute_trend("u1", "hrv")
        assert trend["trend"] == TrendDirection.STABLE.value
        assert trend["sample_size"] == 1

    def test_assess_risk_high_level(self) -> None:
        # One declining metric (+1.0) and one stable (+0.3) → mean 0.65 → high.
        eng = PredictiveHealth()
        for i in range(5):
            eng.record_metric("u1", "heart_rate", 100.0 - i * 10)
        for _i in range(5):
            eng.record_metric("u1", "hrv", 50.0)
        assert eng.assess_risk("u1").overall_risk == "high"

    def test_remove_from_cohort_non_member(self) -> None:
        eng = PredictiveHealth()
        c = eng.create_cohort("c1")
        result = eng.remove_from_cohort(c.cohort_id, "stranger")
        assert result is not None
        assert "stranger" not in result["member_ids"]


class TestPredictivePerformance:
    """Metric ingest and risk assessment run on the population-health path."""

    def test_ingest_and_assess_budget(self) -> None:
        eng = PredictiveHealth()
        start = time.perf_counter()
        for i in range(5_000):
            eng.record_metric("u1", "hrv", 40.0 + (i % 20))
        eng.compute_trend("u1", "hrv")
        eng.assess_risk("u1")
        eng.forecast("u1", "hrv")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"ingest+assess too slow: {elapsed:.3f}s"
