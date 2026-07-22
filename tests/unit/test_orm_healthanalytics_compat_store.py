# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Health Analytics Compat Store Unit Tests
"""Unit tests for :class:`ORMHealthAnalyticsCompatStore`.

Exercise the ``db=None`` in-memory fallback: per-user metric/forecast lists, the
risk profile, owner-scoped cohorts/interventions, the platform-wide gauges, and
the audit write reduced to a no-op when no database session is bound. The sealed
DB path is covered end-to-end by the health-analytics compat integration suites.
"""

from __future__ import annotations

from fluctara.analytics.orm_compat_store import ORMHealthAnalyticsCompatStore
from tests.unit._optional import must


class TestMetricsAndForecasts:
    def test_metric_list_round_trip(self) -> None:
        store = ORMHealthAnalyticsCompatStore(db=None)
        assert store.list_metrics("alice") == []
        store.append_metric("alice", {"metric_id": "m1", "category": "hrv", "value": 55.0})
        store.append_metric("alice", {"metric_id": "m2", "category": "stress", "value": 40.0})
        metrics = store.list_metrics("alice")
        assert [m["metric_id"] for m in metrics] == ["m1", "m2"]

    def test_forecast_list_round_trip(self) -> None:
        store = ORMHealthAnalyticsCompatStore(db=None)
        assert store.list_forecasts("alice") == []
        store.append_forecast("alice", {"forecast_id": "f1", "category": "hrv"})
        assert len(store.list_forecasts("alice")) == 1


class TestRisk:
    def test_risk_round_trip(self) -> None:
        store = ORMHealthAnalyticsCompatStore(db=None)
        assert store.get_risk("alice") is None
        store.save_risk("alice", {"user_id": "alice", "level": "low", "score": 0.0})
        assert must(store.get_risk("alice"))["level"] == "low"


class TestCohortsAndInterventionsOwnerScoped:
    def test_cohort_owner_scoping(self) -> None:
        store = ORMHealthAnalyticsCompatStore(db=None)
        store.save_cohort({"cohort_id": "c1", "member_ids": []}, "alice")
        assert store.get_owned_cohort("c1", "alice") is not None
        # Foreign owner folds to the same None a missing id returns.
        assert store.get_owned_cohort("c1", "mallory") is None
        assert store.get_owned_cohort("missing", "alice") is None
        assert len(store.list_cohorts("alice")) == 1
        assert store.list_cohorts("mallory") == []
        assert store.count_cohorts() == 1

    def test_intervention_owner_scoping(self) -> None:
        store = ORMHealthAnalyticsCompatStore(db=None)
        store.save_intervention({"intervention_id": "i1", "status": "active"}, "alice")
        assert store.get_owned_intervention("i1", "alice") is not None
        assert store.get_owned_intervention("i1", "mallory") is None
        assert len(store.list_interventions("alice")) == 1
        assert store.count_interventions() == 1


class TestPlatformGauges:
    def test_metric_gauges(self) -> None:
        store = ORMHealthAnalyticsCompatStore(db=None)
        store.append_metric("alice", {"metric_id": "m1", "category": "hrv", "value": 1.0})
        store.append_metric("alice", {"metric_id": "m2", "category": "hrv", "value": 2.0})
        store.append_metric("bob", {"metric_id": "m3", "category": "hrv", "value": 3.0})
        assert store.users_with_metrics() == 2
        assert store.total_metric_count() == 3

    def test_all_risk_profiles(self) -> None:
        store = ORMHealthAnalyticsCompatStore(db=None)
        store.save_risk("alice", {"user_id": "alice", "level": "low"})
        store.save_risk("bob", {"user_id": "bob", "level": "high"})
        levels = {p["level"] for p in store.all_risk_profiles()}
        assert levels == {"low", "high"}


class TestAuditNoop:
    def test_record_audit_is_a_noop_without_a_db(self) -> None:
        store = ORMHealthAnalyticsCompatStore(db=None)
        store.record_audit(
            "health.metric.record", "alice", "health_metric", "m1"
        )  # skipped write must not raise
