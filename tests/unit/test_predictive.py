# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.predictive.engine import PredictiveEngine


def test_record_metric():
    eng = PredictiveEngine()
    m = eng.record_metric("u1", "heart_rate", 72.0)
    assert m.metric_id
    assert m.unit == "bpm"
    assert m.value == 72.0


def test_get_metrics():
    eng = PredictiveEngine()
    eng.record_metric("u1", "heart_rate", 72.0)
    eng.record_metric("u1", "hrv", 45.0)
    eng.record_metric("u1", "heart_rate", 74.0)
    all_m = eng.get_metrics("u1")
    assert len(all_m) == 3
    hr_m = eng.get_metrics("u1", metric_type="heart_rate")
    assert len(hr_m) == 2


def test_compute_trend_insufficient_data():
    eng = PredictiveEngine()
    eng.record_metric("u1", "hrv", 40.0)
    trend = eng.compute_trend("u1", "hrv")
    assert trend["trend"] == "stable"
    assert trend["sample_size"] == 1


def test_compute_trend_improving():
    eng = PredictiveEngine()
    for i in range(10):
        eng.record_metric("u1", "sleep_score", 50.0 + i * 5)
    trend = eng.compute_trend("u1", "sleep_score")
    assert trend["slope"] > 0
    assert trend["sample_size"] == 10


def test_assess_risk_no_data():
    eng = PredictiveEngine()
    profile = eng.assess_risk("u1")
    assert profile.overall_risk == "low"


def test_assess_risk_with_metrics():
    eng = PredictiveEngine()
    for i in range(5):
        eng.record_metric("u1", "stress_index", 80.0 - i)
    profile = eng.assess_risk("u1")
    assert profile.user_id == "u1"
    assert profile.overall_risk in ("low", "moderate", "high", "critical")


def test_get_risk():
    eng = PredictiveEngine()
    eng.assess_risk("u1")
    result = eng.get_risk("u1")
    assert result is not None
    assert result["user_id"] == "u1"
    assert eng.get_risk("nonexistent") is None


def test_create_cohort():
    eng = PredictiveEngine()
    c = eng.create_cohort("Stress Study", criteria={"min_stress": 50})
    assert c.cohort_id
    assert c.name == "Stress Study"


def test_add_to_cohort():
    eng = PredictiveEngine()
    c = eng.create_cohort("Group A")
    result = eng.add_to_cohort(c.cohort_id, "u1")
    assert result is not None
    assert "u1" in result["member_ids"]


def test_list_cohorts():
    eng = PredictiveEngine()
    eng.create_cohort("A")
    eng.create_cohort("B")
    assert len(eng.list_cohorts()) == 2


def test_create_and_start_intervention():
    eng = PredictiveEngine()
    iv = eng.create_intervention("u1", "Relaxation Protocol")
    assert iv.status == "proposed"
    started = eng.start_intervention(iv.intervention_id)
    assert started["status"] == "active"


def test_complete_intervention():
    eng = PredictiveEngine()
    iv = eng.create_intervention("u1", "Test Protocol")
    eng.start_intervention(iv.intervention_id)
    completed = eng.complete_intervention(iv.intervention_id, 0.85)
    assert completed["status"] == "completed"
    assert completed["effectiveness"] == 0.85


def test_cancel_intervention():
    eng = PredictiveEngine()
    iv = eng.create_intervention("u1", "Cancelled")
    cancelled = eng.cancel_intervention(iv.intervention_id)
    assert cancelled["status"] == "cancelled"


def test_list_interventions():
    eng = PredictiveEngine()
    eng.create_intervention("u1", "A")
    eng.create_intervention("u2", "B")
    all_iv = eng.list_interventions()
    assert len(all_iv) == 2
    u1_iv = eng.list_interventions(user_id="u1")
    assert len(u1_iv) == 1


def test_forecast_insufficient_data():
    eng = PredictiveEngine()
    eng.record_metric("u1", "heart_rate", 72.0)
    fc = eng.forecast("u1", "heart_rate")
    assert fc.confidence == 0.0
    assert len(fc.predicted_values) == 0


def test_forecast_with_data():
    eng = PredictiveEngine()
    for i in range(10):
        eng.record_metric("u1", "mood_score", 60.0 + i)
    fc = eng.forecast("u1", "mood_score", horizon_days=5)
    assert len(fc.predicted_values) == 5
    assert fc.confidence > 0


def test_population_summary():
    eng = PredictiveEngine()
    eng.record_metric("u1", "heart_rate", 72.0)
    eng.record_metric("u2", "heart_rate", 80.0)
    eng.create_intervention("u1", "Protocol A")
    summary = eng.population_summary()
    assert summary["total_users"] == 2
    assert "heart_rate" in summary["avg_metrics"]
