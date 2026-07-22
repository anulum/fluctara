# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Predictive ORM Engine
"""Tests for the ORM-backed predictive health engine.

Covers metric recording and filtered retrieval, trend classification
(improving/declining/stable and the too-few-samples guard), risk assessment
across declining and stable metrics including the high-risk band, the stored
and explicit risk profiles, cohorts with idempotent add, non-member remove
and not-found, the intervention lifecycle with user and status filters and
not-found returns, forecasting with the insufficient-data guard, and the
population summary. Each test runs against a fresh in-memory SQLite database.
"""

from __future__ import annotations

import time

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base
from fluctara.predictive.health import TrendDirection
from fluctara.predictive.orm_store import ORMPredictiveHealthStore
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _engine() -> ORMPredictiveHealthStore:
    return ORMPredictiveHealthStore(db=_db())


class TestORMPredictiveMetrics:
    def test_record_and_filter(self) -> None:
        eng = _engine()
        eng.record_metric("u1", "heart_rate", 72.0)
        eng.record_metric("u1", "hrv", 50.0)
        assert len(eng.get_metrics("u1")) == 2
        hr = eng.get_metrics("u1", metric_type="heart_rate")
        assert all(m["metric_type"] == "heart_rate" for m in hr)

    def test_trend_too_few_samples(self) -> None:
        eng = _engine()
        eng.record_metric("u1", "hrv", 50.0)
        t = eng.compute_trend("u1", "hrv")
        assert t["trend"] == TrendDirection.STABLE.value
        assert t["sample_size"] == 1

    def test_trend_improving(self) -> None:
        eng = _engine()
        for i in range(8):
            eng.record_metric("u1", "hrv", 30.0 + i * 5)
        assert eng.compute_trend("u1", "hrv")["trend"] == TrendDirection.IMPROVING.value

    def test_trend_declining(self) -> None:
        eng = _engine()
        for i in range(8):
            eng.record_metric("u1", "stress_index", 90.0 - i * 5)
        assert eng.compute_trend("u1", "stress_index")["trend"] == TrendDirection.DECLINING.value

    def test_trend_stable(self) -> None:
        eng = _engine()
        for _i in range(8):
            eng.record_metric("u1", "hrv", 50.0)
        assert eng.compute_trend("u1", "hrv")["trend"] == TrendDirection.STABLE.value


class TestORMPredictiveRisk:
    def test_assess_and_get_risk(self) -> None:
        eng = _engine()
        for i in range(5):
            eng.record_metric("u1", "stress_index", 90.0 - i * 10)
        risk = eng.assess_risk("u1")
        assert risk["overall_risk"] in ("low", "moderate", "high", "critical")
        assert eng.get_risk("u1") is not None

    def test_assess_risk_high_band(self) -> None:
        eng = _engine()
        for i in range(5):
            eng.record_metric("u1", "heart_rate", 100.0 - i * 10)  # declining → +1.0
        for _i in range(5):
            eng.record_metric("u1", "hrv", 50.0)  # stable → +0.3
        assert eng.assess_risk("u1")["overall_risk"] == "high"

    def test_explicit_risk_profile(self) -> None:
        eng = _engine()
        eng.set_risk_profile("u1", "moderate", factors=[{"metric": "hrv"}])
        assert must(eng.get_risk_profile("u1"))["overall_risk"] == "moderate"

    def test_assess_risk_no_metrics_is_low(self) -> None:
        # No metrics → count 0 → low risk.
        assert _engine().assess_risk("ghost")["overall_risk"] == "low"

    def test_assess_risk_improving_is_low(self) -> None:
        # Improving metrics add to the count but not the score → mean 0 → low.
        eng = _engine()
        for i in range(5):
            eng.record_metric("u1", "hrv", 30.0 + i * 10)
        assert eng.assess_risk("u1")["overall_risk"] == "low"

    def test_assess_risk_moderate_band(self) -> None:
        # A single stable metric scores 0.3 → mean 0.3 → moderate.
        eng = _engine()
        for _i in range(5):
            eng.record_metric("u1", "hrv", 50.0)
        assert eng.assess_risk("u1")["overall_risk"] == "moderate"


class TestORMPredictiveCohorts:
    def test_cohort_lifecycle(self) -> None:
        eng = _engine()
        c = eng.create_cohort("Test", description="d")
        cid = c["cohort_id"]
        assert must(eng.get_cohort(cid))["name"] == "Test"
        assert len(eng.list_cohorts()) == 1
        assert must(eng.add_to_cohort(cid, "u1"))["member_ids"] == ["u1"]
        assert must(eng.add_to_cohort(cid, "u1"))["member_ids"].count("u1") == 1
        assert "u1" not in must(eng.remove_from_cohort(cid, "u1"))["member_ids"]
        assert eng.remove_from_cohort(cid, "stranger") is not None

    def test_cohort_not_found(self) -> None:
        eng = _engine()
        assert eng.get_cohort("bad") is None
        assert eng.add_to_cohort("bad", "u") is None
        assert eng.remove_from_cohort("bad", "u") is None


class TestORMPredictiveInterventions:
    def test_intervention_lifecycle(self) -> None:
        eng = _engine()
        iv = eng.create_intervention("u1", "Test")
        iid = iv["intervention_id"]
        assert eng.get_intervention(iid) is not None
        assert all(i["user_id"] == "u1" for i in eng.list_interventions(user_id="u1"))
        assert must(eng.start_intervention(iid))["status"] == "active"
        assert must(eng.complete_intervention(iid, 0.8))["effectiveness"] == 0.8
        iv2 = eng.create_intervention("u1", "Test2")
        assert must(eng.cancel_intervention(iv2["intervention_id"]))["status"] == "cancelled"
        assert len(eng.get_interventions("u1")) == 2

    def test_list_interventions_by_status(self) -> None:
        eng = _engine()
        iv = eng.create_intervention("u1", "A")
        eng.start_intervention(iv["intervention_id"])
        assert all(i["status"] == "active" for i in eng.list_interventions(status="active"))

    def test_intervention_not_found(self) -> None:
        eng = _engine()
        assert eng.get_intervention("bad") is None
        assert eng.start_intervention("bad") is None
        assert eng.complete_intervention("bad", 0.5) is None
        assert eng.cancel_intervention("bad") is None

    def test_get_intervention_owner_scoped(self) -> None:
        # A route passes the authenticated caller, so an owner-scoped read
        # returns the row for the owner and folds a foreign caller into None.
        eng = _engine()
        iid = eng.create_intervention("u1", "Owned")["intervention_id"]
        assert eng.get_intervention(iid, user_id="u1") is not None
        assert eng.get_intervention(iid, user_id="stranger") is None


class TestORMPredictiveForecast:
    def test_forecast_with_data(self) -> None:
        eng = _engine()
        for i in range(6):
            eng.record_metric("u1", "heart_rate", 70.0 + i)
        fc = eng.forecast("u1", "heart_rate")
        assert len(fc["predicted_values"]) > 0

    def test_forecast_declining(self) -> None:
        eng = _engine()
        for i in range(6):
            eng.record_metric("u1", "stress_index", 90.0 - i * 5)
        assert eng.forecast("u1", "stress_index")["predicted_values"]

    def test_forecast_stable(self) -> None:
        eng = _engine()
        for _i in range(6):
            eng.record_metric("u1", "hrv", 50.0)
        assert eng.forecast("u1", "hrv")["predicted_values"]

    def test_forecast_insufficient_data(self) -> None:
        eng = _engine()
        eng.record_metric("u1", "heart_rate", 70.0)
        assert eng.forecast("u1", "heart_rate")["predicted_values"] == []

    def test_population_summary(self) -> None:
        eng = _engine()
        eng.record_metric("u1", "heart_rate", 72.0)
        assert eng.population_summary()["total_users"] >= 1


class TestORMPredictivePerformance:
    """Metric recording and risk assessment persist on the population-health path."""

    def test_record_and_assess_budget(self) -> None:
        eng = _engine()
        start = time.perf_counter()
        for i in range(300):
            eng.record_metric("u1", "hrv", 40.0 + i % 20)
        eng.compute_trend("u1", "hrv")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"predictive orm too slow: {elapsed:.3f}s"
