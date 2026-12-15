# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Predictive ORM Engine
"""Tests for the ORM-backed predictive health store.

Covers registered-metric recording, newest-first reading with the type filter applied before
the limit, direction-aware trends over every stored reading, the trend-based risk rule and
explicit profiles, cohorts, the intervention lifecycle with owner scoping, per-day forecasts
over recorded time and the population summary. Each test runs against a fresh in-memory
SQLite database.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import fluctara.predictive.orm_store as orm_module
from fluctara.db.models import Base
from fluctara.predictive.orm_store import ORMPredictiveHealthStore
from fluctara.predictive.trends import RISK_BASIS, TrendDirection
from tests.orm_session_support import owned_session
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget
from tests.unit._stepping_clock import stepping_datetime

START = datetime(2026, 9, 1, 8, 0, tzinfo=UTC)


def _db() -> Session:
    """Return a session on a fresh in-memory database."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return owned_session(engine)


def _engine() -> ORMPredictiveHealthStore:
    """Return a store on a fresh in-memory database."""
    return ORMPredictiveHealthStore(db=_db())


@pytest.fixture
def hourly(monkeypatch: pytest.MonkeyPatch) -> None:
    """Record each reading one hour after the previous one."""
    monkeypatch.setattr(orm_module, "datetime", stepping_datetime(START, timedelta(hours=1)))


@pytest.fixture
def daily(monkeypatch: pytest.MonkeyPatch) -> None:
    """Record each reading one day after the previous one."""
    monkeypatch.setattr(orm_module, "datetime", stepping_datetime(START, timedelta(days=1)))


class TestORMPredictiveMetrics:
    """Recording and reading registered metrics."""

    def test_record_takes_the_registered_unit_and_refuses_others(self) -> None:
        """A registered metric is stored with its unit; an unregistered one raises."""
        eng = _engine()
        assert eng.record_metric("u1", "hrv_rmssd", 50.0)["unit"] == "ms"
        with pytest.raises(ValueError, match="Unknown metric type: hrv"):
            eng.record_metric("u1", "hrv", 50.0)
        for bad in (float("nan"), float("inf"), True):
            with pytest.raises(ValueError, match="finite number"):
                eng.record_metric("u1", "hrv_rmssd", bad)
        assert len(eng.get_metrics("u1")) == 1

    def test_type_filter_applies_before_the_limit_newest_first(self, hourly: None) -> None:
        """Older readings of a type are not hidden by newer readings of other types."""
        eng = _engine()
        eng.record_metric("u1", "heart_rate", 70.0)
        eng.record_metric("u1", "heart_rate", 71.0)
        for _ in range(5):
            eng.record_metric("u1", "hrv_rmssd", 50.0)
        heart = eng.get_metrics("u1", metric_type="heart_rate", limit=5)
        assert [m["value"] for m in heart] == [71.0, 70.0]
        newest = eng.get_metrics("u1", limit=2)
        assert [m["metric_type"] for m in newest] == ["hrv_rmssd", "hrv_rmssd"]


class TestORMPredictiveTrends:
    """Direction-aware trends over the stored readings."""

    def test_one_reading_is_stable(self) -> None:
        """A single reading has a stable trend."""
        eng = _engine()
        eng.record_metric("u1", "hrv_rmssd", 50.0)
        trend = eng.compute_trend("u1", "hrv_rmssd")
        assert trend["trend"] == TrendDirection.STABLE.value
        assert trend["sample_size"] == 1

    def test_rising_hrv_improves_and_rising_stress_declines(self, hourly: None) -> None:
        """Rising HRV is improving; rising stress is declining."""
        eng = _engine()
        for i in range(8):
            eng.record_metric("u1", "hrv_rmssd", 30.0 + i * 5)
            eng.record_metric("u1", "stress_index", 40.0 + i * 5)
        assert eng.compute_trend("u1", "hrv_rmssd")["trend"] == TrendDirection.IMPROVING.value
        assert eng.compute_trend("u1", "stress_index")["trend"] == TrendDirection.DECLINING.value

    def test_falling_stress_improves(self, hourly: None) -> None:
        """Falling stress is improving."""
        eng = _engine()
        for i in range(8):
            eng.record_metric("u1", "stress_index", 90.0 - i * 5)
        assert eng.compute_trend("u1", "stress_index")["trend"] == TrendDirection.IMPROVING.value

    def test_trend_reads_beyond_one_hundred_stored_readings(self, hourly: None) -> None:
        """A window of 150 readings sees all 150, not a capped listing of 100."""
        eng = _engine()
        for i in range(150):
            eng.record_metric("u1", "sleep_score", 50.0 + i * 0.1)
        trend = eng.compute_trend("u1", "sleep_score", window=365)
        assert trend["sample_size"] == 150
        assert trend["trend"] == TrendDirection.IMPROVING.value

    def test_unregistered_metric_trend_is_refused(self) -> None:
        """An unregistered metric raises."""
        with pytest.raises(ValueError, match="Unknown metric type"):
            _engine().compute_trend("u1", "custom")


class TestORMPredictiveRisk:
    """The stored risk rule and explicit risk profiles."""

    def test_assess_stores_the_rule_result_with_its_basis(self, hourly: None) -> None:
        """Rising stress beside stable HRV is high, stored with the basis."""
        eng = _engine()
        for i in range(5):
            eng.record_metric("u1", "stress_index", 40.0 + i * 10)
            eng.record_metric("u1", "hrv_rmssd", 50.0)
        risk = eng.assess_risk("u1")
        assert risk["overall_risk"] == "high"
        assert risk["declining_share"] == 0.5
        assert risk["basis"] == RISK_BASIS
        assert must(eng.get_risk("u1"))["overall_risk"] == "high"

    def test_stable_and_improving_metrics_are_low(self, hourly: None) -> None:
        """Stable HRV and falling stress leave the level low."""
        eng = _engine()
        for i in range(5):
            eng.record_metric("u1", "hrv_rmssd", 50.0)
            eng.record_metric("u1", "stress_index", 80.0 - i * 10)
        assert eng.assess_risk("u1")["overall_risk"] == "low"

    def test_no_metrics_is_low(self) -> None:
        """An account without readings is low."""
        assert _engine().assess_risk("ghost")["overall_risk"] == "low"

    def test_explicit_risk_profile(self) -> None:
        """A profile given by the caller is stored and read back."""
        eng = _engine()
        eng.set_risk_profile("u1", "moderate", factors=[{"metric": "hrv_rmssd"}])
        assert must(eng.get_risk_profile("u1"))["overall_risk"] == "moderate"
        assert _engine().get_risk_profile("nobody") is None


class TestORMPredictiveCohorts:
    """Cohort membership."""

    def test_cohort_lifecycle(self) -> None:
        """A cohort is created, listed, joined once and left."""
        eng = _engine()
        cid = eng.create_cohort("Test", description="d")["cohort_id"]
        assert must(eng.get_cohort(cid))["name"] == "Test"
        assert len(eng.list_cohorts()) == 1
        assert must(eng.add_to_cohort(cid, "u1"))["member_ids"] == ["u1"]
        assert must(eng.add_to_cohort(cid, "u1"))["member_ids"].count("u1") == 1
        assert "u1" not in must(eng.remove_from_cohort(cid, "u1"))["member_ids"]
        assert eng.remove_from_cohort(cid, "stranger") is not None
        # Exceed the legacy 100-row cap to verify list_cohorts returns every stored cohort.
        for i in range(105):
            eng.create_cohort(f"Cohort {i}")
        assert len(eng.list_cohorts()) == 106

    def test_cohort_not_found(self) -> None:
        """Unknown cohorts give ``None``."""
        eng = _engine()
        assert eng.get_cohort("bad") is None
        assert eng.add_to_cohort("bad", "u") is None
        assert eng.remove_from_cohort("bad", "u") is None


class TestORMPredictiveInterventions:
    """The intervention lifecycle."""

    def test_intervention_lifecycle(self) -> None:
        """An intervention is started and completed; another is cancelled."""
        eng = _engine()
        iid = eng.create_intervention("u1", "Test")["intervention_id"]
        assert eng.get_intervention(iid) is not None
        assert all(i["user_id"] == "u1" for i in eng.list_interventions(user_id="u1"))
        assert must(eng.start_intervention(iid))["status"] == "active"
        for bad in (float("nan"), float("inf"), True):
            with pytest.raises(ValueError, match="finite number"):
                eng.complete_intervention(iid, bad)
        assert must(eng.complete_intervention(iid, 0.8))["effectiveness"] == 0.8
        iv2 = eng.create_intervention("u1", "Test2")
        assert must(eng.cancel_intervention(iv2["intervention_id"]))["status"] == "cancelled"
        for i in range(105):
            eng.create_intervention("u1", f"Bulk {i}")
        assert len(eng.get_interventions("u1")) == 107

    def test_list_interventions_by_status(self) -> None:
        """Listings filter by status across every intervention without a 100-row cap."""
        eng = _engine()
        iv = eng.create_intervention("u1", "A")
        eng.start_intervention(iv["intervention_id"])
        for i in range(105):
            eng.create_intervention("u1", f"Proposed {i}")
        assert [i["status"] for i in eng.list_interventions(status="active")] == ["active"]
        assert [i["status"] for i in eng.list_interventions(user_id="u1", status="active")] == [
            "active"
        ]

    def test_intervention_not_found(self) -> None:
        """Unknown interventions give ``None`` on every operation."""
        eng = _engine()
        assert eng.get_intervention("bad") is None
        assert eng.start_intervention("bad") is None
        assert eng.complete_intervention("bad", 0.5) is None
        assert eng.cancel_intervention("bad") is None

    def test_get_intervention_owner_scoped(self) -> None:
        """An owner-scoped read returns the owner's row and ``None`` for anyone else."""
        eng = _engine()
        iid = eng.create_intervention("u1", "Owned")["intervention_id"]
        assert eng.get_intervention(iid, user_id="u1") is not None
        assert eng.get_intervention(iid, user_id="stranger") is None


class TestORMPredictiveForecast:
    """Per-day forecasts over recorded time."""

    def test_daily_heart_rate_forecast(self, daily: None) -> None:
        """Heart rate rising one bpm a day predicts the next days and reads as declining."""
        eng = _engine()
        for i in range(6):
            eng.record_metric("u1", "heart_rate", 70.0 + i)
        forecast = eng.forecast("u1", "heart_rate", horizon_days=2)
        assert forecast["predicted_values"] == [76.0, 77.0]
        assert forecast["trend"] == TrendDirection.DECLINING.value
        assert forecast["span_days"] == 5.0
        assert forecast["forecast_from"] == (START + timedelta(days=5)).isoformat()

    def test_forecast_needs_a_day_of_readings(self, hourly: None) -> None:
        """Six hourly readings span five hours and predict nothing."""
        eng = _engine()
        for i in range(6):
            eng.record_metric("u1", "stress_index", 90.0 - i * 5)
        forecast = eng.forecast("u1", "stress_index")
        assert forecast["predicted_values"] == []
        assert forecast["span_days"] == pytest.approx(5 / 24, abs=0.001)

    def test_forecast_insufficient_data(self) -> None:
        """One reading predicts nothing."""
        eng = _engine()
        eng.record_metric("u1", "heart_rate", 70.0)
        assert eng.forecast("u1", "heart_rate")["predicted_values"] == []

    def test_population_summary_covers_every_reading(self) -> None:
        """The summary averages all readings, beyond a listing of one hundred."""
        eng = _engine()
        for i in range(120):
            eng.record_metric(f"u{i % 3}", "heart_rate", 60.0 + (i % 2) * 20)
        summary = eng.population_summary()
        assert summary["total_users"] == 3
        assert summary["avg_metrics"] == {"heart_rate": 70.0}


class TestORMPredictivePerformance:
    """Metric recording and risk assessment persist on the population-health path."""

    def test_record_and_assess_budget(self) -> None:
        """Three hundred readings and a trend stay within budget."""
        eng = _engine()
        start = time.perf_counter()
        for i in range(300):
            eng.record_metric("u1", "hrv_rmssd", 40.0 + i % 20)
        eng.compute_trend("u1", "hrv_rmssd")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"predictive orm too slow: {elapsed:.3f}s"
