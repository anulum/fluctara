# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Health Analytics Compat Routes Tests
"""Integration tests for the /api/v3/health-analytics compatibility routes.

Beyond the shapes, the tests hold the rules: a trend and a forecast are worded by the
category's direction (a rising stress index declines, it does not improve), a forecast
extrapolates recorded time in days and refuses readings that do not span a day, a risk
level is published with its method and basis, and the platform-wide aggregates are
operator-only.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.healthanalyticscompat as ha_module
from fluctara.analytics.metric_categories import CATEGORIES, RISK_BASIS
from fluctara.analytics.orm_compat_store import ORMHealthAnalyticsCompatStore
from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import AuditEntry, GenericStore
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app

_ENGINE = "healthanalytics_compat"


@pytest.fixture(scope="module", autouse=True)
def _ha_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    # Metrics/risk/cohorts/interventions/forecasts now persist in the sealed
    # GenericStore; give this module its own SQLite file to avoid cross-suite bleed.
    db_path = tmp_path_factory.mktemp("healthanalytics-compat") / "ha.sqlite"
    db_url = sqlite_url_for_path(db_path)
    init_db(db_url)
    yield db_url


@pytest.fixture(scope="module")
def client(_ha_db: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


def _client_as(app_client: TestClient, user_id: str) -> TestClient:
    """A second client bound to the same app but authenticated as ``user_id``.

    Identity is taken from the bearer token, so population/cohort aggregates that
    span several users must be driven by distinct authenticated callers rather
    than a body ``user_id``.
    """
    c = TestClient(app_client.app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


OPERATOR = "ha-operator"


@pytest.fixture
def operator(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """A client whose account holds the operator role."""
    monkeypatch.setenv(OPERATOR_ENV, OPERATOR)
    return _client_as(client, OPERATOR)


def _seed_daily(user_id: str, category: str, values: tuple[float, ...]) -> None:
    """Record ``values`` for ``user_id`` one day apart, oldest first."""
    db = get_session()
    try:
        store = ORMHealthAnalyticsCompatStore(db=db)
        start = datetime.now(UTC) - timedelta(days=len(values))
        for index, value in enumerate(values):
            store.append_metric(
                user_id,
                {
                    "metric_id": f"hm_seed_{category}_{index}",
                    "user_id": user_id,
                    "category": category,
                    "value": value,
                    "unit": "",
                    "recorded_at": (start + timedelta(days=index)).isoformat(),
                },
            )
        db.commit()
    finally:
        db.close()


@pytest.fixture(autouse=True)
def reset_state(_ha_db: str) -> None:
    db = get_session()
    try:
        db.query(GenericStore).filter(GenericStore.engine == _ENGINE).delete()
        db.query(AuditEntry).delete()
        db.commit()
    finally:
        db.close()


def _raw_data_json(entity_type: str, entity_id: str) -> str:
    """Return the raw ``data_json`` column for one row (at-rest bytes)."""
    db = get_session()
    try:
        row = (
            db.query(GenericStore)
            .filter(
                GenericStore.engine == _ENGINE,
                GenericStore.entity_type == entity_type,
                GenericStore.entity_id == entity_id,
            )
            .first()
        )
        assert row is not None
        return row.data_json
    finally:
        db.close()


def _audit_actions() -> list[str]:
    db = get_session()
    try:
        return [r.action for r in db.query(AuditEntry).order_by(AuditEntry.id).all()]
    finally:
        db.close()


def _audit_details() -> list[str | None]:
    db = get_session()
    try:
        return [r.details_json for r in db.query(AuditEntry).all()]
    finally:
        db.close()


class TestHealthAnalyticsStatus:
    def test_status_is_operator_only(self, client: TestClient, operator: TestClient) -> None:
        """Platform-wide counts are operator state, not something any account may read."""
        assert client.get("/api/v3/health-analytics/status").status_code == 403
        r = operator.get("/api/v3/health-analytics/status")
        assert r.status_code == 200
        body = r.json()
        assert body["service"] == "predictive-health-analytics"
        assert body["phase"] == 58


class TestMetrics:
    def test_record_metric(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/health-analytics/metrics",
            json={"user_id": "alice", "category": "hrv", "value": 55.0, "unit": "ms"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["category"] == "hrv"
        assert body["value"] == 55.0
        for bad_val in (True, False):
            bad = client.post(
                "/api/v3/health-analytics/metrics",
                json={"category": "hrv", "value": bad_val},
            )
            assert bad.status_code == 422

    def test_record_metric_invalid_category(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/health-analytics/metrics",
            json={"user_id": "alice", "category": "BOGUS", "value": 1.0},
        )
        assert r.status_code == 400

    def test_get_user_metrics_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/health-analytics/metrics/ghost")
        assert r.json() == {"metrics": []}

    def test_get_user_metrics_with_filter(self, client: TestClient) -> None:
        for cat, val in [("hrv", 50.0), ("stress", 40.0), ("hrv", 60.0)]:
            client.post(
                "/api/v3/health-analytics/metrics",
                json={"user_id": "u", "category": cat, "value": val},
            )
        r = client.get("/api/v3/health-analytics/metrics/u?category=hrv")
        metrics = r.json()["metrics"]
        assert len(metrics) == 2
        assert all(m["category"] == "hrv" for m in metrics)

    def test_get_user_metrics_invalid_category_filter(self, client: TestClient) -> None:
        r = client.get("/api/v3/health-analytics/metrics/u?category=BOGUS")
        assert r.status_code == 400

    def test_metric_trend_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/health-analytics/metrics/u/trend/hrv")
        body = r.json()
        assert body["sample_count"] == 0
        assert body["direction"] == "stable"

    def test_metric_trend_improving(self, client: TestClient) -> None:
        for val in (30.0, 40.0, 55.0, 65.0, 75.0):
            client.post(
                "/api/v3/health-analytics/metrics",
                json={"user_id": "u", "category": "hrv", "value": val},
            )
        r = client.get("/api/v3/health-analytics/metrics/u/trend/hrv")
        body = r.json()
        assert body["direction"] == "improving"
        assert body["sample_count"] == 5

    def test_metric_trend_declining(self, client: TestClient) -> None:
        for val in (75.0, 65.0, 55.0, 40.0, 30.0):
            client.post(
                "/api/v3/health-analytics/metrics",
                json={"user_id": "u", "category": "hrv", "value": val},
            )
        r = client.get("/api/v3/health-analytics/metrics/u/trend/hrv")
        assert r.json()["direction"] == "declining"

    def test_metric_trend_stable(self, client: TestClient) -> None:
        for _ in range(5):
            client.post(
                "/api/v3/health-analytics/metrics",
                json={"user_id": "u", "category": "hrv", "value": 50.0},
            )
        r = client.get("/api/v3/health-analytics/metrics/u/trend/hrv")
        assert r.json()["direction"] == "stable"
        for _ in range(2):
            client.post(
                "/api/v3/health-analytics/metrics",
                json={"category": "stress", "value": 1e308},
            )
        big_trend = client.get("/api/v3/health-analytics/metrics/u/trend/stress").json()
        assert big_trend["mean"] == pytest.approx(1e308)


class TestRisk:
    def test_assess_low_risk(self, client: TestClient) -> None:
        # Good metrics all around
        for cat, val in [("hrv", 70.0), ("resting_hr", 60.0), ("stress", 30.0)]:
            client.post(
                "/api/v3/health-analytics/metrics",
                json={"user_id": "u", "category": cat, "value": val},
            )
        r = client.post("/api/v3/health-analytics/risk/u/assess")
        body = r.json()
        assert body["level"] == "low"
        assert body["score"] == 0.0
        big_user = _client_as(client, "big_stress_user")
        for _ in range(2):
            big_user.post(
                "/api/v3/health-analytics/metrics",
                json={"category": "stress", "value": 1e308},
            )
        big_risk = big_user.post("/api/v3/health-analytics/risk/x/assess").json()
        assert big_risk["metric_averages"]["stress"] == pytest.approx(1e308)

    def test_assess_critical_risk(self, client: TestClient) -> None:
        # All risk factors triggered
        for cat, val in [
            ("hrv", 20.0),
            ("resting_hr", 95.0),
            ("stress", 85.0),
            ("sleep_quality", 30.0),
            ("coherence", 0.1),
        ]:
            client.post(
                "/api/v3/health-analytics/metrics",
                json={"user_id": "u", "category": cat, "value": val},
            )
        r = client.post("/api/v3/health-analytics/risk/u/assess")
        body = r.json()
        assert body["level"] == "critical"
        assert body["score"] >= 80

    def test_assess_moderate_risk(self, client: TestClient) -> None:
        # Just low HRV (30 points → moderate)
        client.post(
            "/api/v3/health-analytics/metrics",
            json={"user_id": "u", "category": "hrv", "value": 25.0},
        )
        r = client.post("/api/v3/health-analytics/risk/u/assess")
        assert r.json()["level"] == "moderate"

    def test_assess_high_risk(self, client: TestClient) -> None:
        # HRV + resting_hr = 55 → high tier (>=50, <80)
        for cat, val in [("hrv", 25.0), ("resting_hr", 90.0)]:
            client.post(
                "/api/v3/health-analytics/metrics",
                json={"user_id": "u", "category": cat, "value": val},
            )
        r = client.post("/api/v3/health-analytics/risk/u/assess")
        assert r.json()["level"] == "high"

    def test_get_risk_profile_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/health-analytics/risk/ghost")
        assert r.status_code == 404

    def test_get_risk_profile_after_assess(self, client: TestClient) -> None:
        client.post(
            "/api/v3/health-analytics/metrics",
            json={"user_id": "u", "category": "hrv", "value": 55.0},
        )
        client.post("/api/v3/health-analytics/risk/u/assess")
        r = client.get("/api/v3/health-analytics/risk/u")
        assert r.status_code == 200

    def test_risk_distribution_is_operator_only(
        self, client: TestClient, operator: TestClient
    ) -> None:
        """How the whole platform's accounts are distributed is operator state."""
        for user in ("a", "b", "c"):
            uc = _client_as(client, user)
            uc.post(
                "/api/v3/health-analytics/metrics",
                json={"category": "hrv", "value": 55.0},
            )
            uc.post(f"/api/v3/health-analytics/risk/{user}/assess")
        assert client.get("/api/v3/health-analytics/risk/distribution").status_code == 403
        assert operator.get("/api/v3/health-analytics/risk/distribution").json()["total"] == 3

    def test_risk_publishes_its_method_and_basis(self, client: TestClient) -> None:
        """A level says what produced it and that it is not a clinical assessment."""
        client.post("/api/v3/health-analytics/metrics", json={"category": "hrv", "value": 20.0})
        body = client.post("/api/v3/health-analytics/risk/x/assess").json()
        assert body["method"] == "fixed_weight_rule"
        assert body["basis"] == RISK_BASIS
        assert "not clinical cut-offs" in body["basis"]
        assert body["risk_factors"] == ["low_hrv"]


class TestCohorts:
    def test_create_cohort(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/health-analytics/cohorts",
            json={
                "name": "My Cohort",
                "cohort_type": "research",
                "member_ids": ["alice", "bob"],
            },
        )
        assert r.status_code == 200
        assert r.json()["name"] == "My Cohort"
        dedup = client.post(
            "/api/v3/health-analytics/cohorts",
            json={
                "name": "Dedup Cohort",
                "cohort_type": "research",
                "member_ids": ["alice", "bob", "alice"],
            },
        )
        assert dedup.status_code == 200
        assert dedup.json()["member_ids"] == ["alice", "bob"]

    def test_create_cohort_invalid_type(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/health-analytics/cohorts",
            json={"name": "X", "cohort_type": "BOGUS"},
        )
        assert r.status_code == 400

    def test_list_cohorts(self, client: TestClient) -> None:
        client.post(
            "/api/v3/health-analytics/cohorts",
            json={"name": "A", "cohort_type": "research"},
        )
        client.post(
            "/api/v3/health-analytics/cohorts",
            json={"name": "B", "cohort_type": "clinical"},
        )
        r = client.get("/api/v3/health-analytics/cohorts")
        assert len(r.json()["cohorts"]) == 2

    def test_list_cohorts_filter(self, client: TestClient) -> None:
        client.post(
            "/api/v3/health-analytics/cohorts",
            json={"name": "A", "cohort_type": "research"},
        )
        client.post(
            "/api/v3/health-analytics/cohorts",
            json={"name": "B", "cohort_type": "clinical"},
        )
        r = client.get("/api/v3/health-analytics/cohorts?cohort_type=research")
        assert len(r.json()["cohorts"]) == 1

    def test_list_cohorts_invalid_filter(self, client: TestClient) -> None:
        r = client.get("/api/v3/health-analytics/cohorts?cohort_type=BOGUS")
        assert r.status_code == 400

    def test_get_cohort(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/health-analytics/cohorts",
            json={"name": "A", "cohort_type": "research"},
        )
        cid = create.json()["cohort_id"]
        r = client.get(f"/api/v3/health-analytics/cohorts/{cid}")
        assert r.status_code == 200

    def test_get_cohort_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/health-analytics/cohorts/nonexistent")
        assert r.status_code == 404

    def test_add_cohort_member(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/health-analytics/cohorts",
            json={"name": "A", "cohort_type": "research"},
        )
        cid = create.json()["cohort_id"]
        r = client.post(
            f"/api/v3/health-analytics/cohorts/{cid}/members",
            json={"user_id": "alice"},
        )
        assert r.status_code == 200
        assert r.json()["member_count"] == 1

    def test_add_member_idempotent(self, client: TestClient) -> None:
        """Adding same user twice doesn't duplicate."""
        create = client.post(
            "/api/v3/health-analytics/cohorts",
            json={"name": "A", "cohort_type": "research", "member_ids": ["alice"]},
        )
        cid = create.json()["cohort_id"]
        r = client.post(
            f"/api/v3/health-analytics/cohorts/{cid}/members",
            json={"user_id": "alice"},
        )
        assert r.json()["member_count"] == 1

    def test_add_member_unknown_cohort(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/health-analytics/cohorts/nonexistent/members",
            json={"user_id": "alice"},
        )
        assert r.status_code == 404

    def test_cohort_summary(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/health-analytics/cohorts",
            json={"name": "A", "cohort_type": "research", "member_ids": ["alice"]},
        )
        cid = create.json()["cohort_id"]
        # Seed a risk profile for alice
        client.post(
            "/api/v3/health-analytics/metrics",
            json={"user_id": "alice", "category": "hrv", "value": 70.0},
        )
        client.post("/api/v3/health-analytics/risk/alice/assess")
        r = client.get(f"/api/v3/health-analytics/cohorts/{cid}/summary")
        body = r.json()
        assert body["member_count"] == 1
        assert "risk_distribution" in body

    def test_cohort_summary_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/health-analytics/cohorts/nonexistent/summary")
        assert r.status_code == 404

    def test_cohort_summary_member_without_profile(self, client: TestClient) -> None:
        """Member with no risk profile is counted but skipped in distribution."""
        create = client.post(
            "/api/v3/health-analytics/cohorts",
            json={
                "name": "A",
                "cohort_type": "research",
                "member_ids": ["no_profile_user"],
            },
        )
        cid = create.json()["cohort_id"]
        r = client.get(f"/api/v3/health-analytics/cohorts/{cid}/summary")
        body = r.json()
        assert body["member_count"] == 1
        # All risk levels at zero because no profile exists
        assert all(v == 0 for v in body["risk_distribution"].values())


class TestInterventions:
    def test_create_intervention(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/health-analytics/interventions",
            json={
                "name": "Stress Relief",
                "protocol_type": "alpha_relax",
                "user_ids": ["alice"],
            },
        )
        assert r.status_code == 200
        assert r.json()["status"] == "active"
        dedup = client.post(
            "/api/v3/health-analytics/interventions",
            json={
                "name": "Dedup Intv",
                "protocol_type": "alpha_relax",
                "user_ids": ["alice", "alice"],
            },
        )
        assert dedup.status_code == 200
        assert dedup.json()["user_ids"] == ["alice"]

    def test_list_interventions(self, client: TestClient) -> None:
        client.post(
            "/api/v3/health-analytics/interventions",
            json={"name": "A", "protocol_type": "x"},
        )
        r = client.get("/api/v3/health-analytics/interventions")
        assert len(r.json()["interventions"]) == 1

    def test_list_interventions_filter_active(self, client: TestClient) -> None:
        client.post(
            "/api/v3/health-analytics/interventions",
            json={"name": "A", "protocol_type": "x"},
        )
        r = client.get("/api/v3/health-analytics/interventions?status=active")
        assert len(r.json()["interventions"]) == 1

    def test_list_interventions_invalid_filter(self, client: TestClient) -> None:
        r = client.get("/api/v3/health-analytics/interventions?status=BOGUS")
        assert r.status_code == 400

    def test_get_intervention(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/health-analytics/interventions",
            json={"name": "A", "protocol_type": "x"},
        )
        intv_id = create.json()["intervention_id"]
        r = client.get(f"/api/v3/health-analytics/interventions/{intv_id}")
        assert r.status_code == 200

    def test_get_intervention_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/health-analytics/interventions/nonexistent")
        assert r.status_code == 404

    def test_complete_intervention(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/health-analytics/interventions",
            json={"name": "A", "protocol_type": "x"},
        )
        intv_id = create.json()["intervention_id"]
        r = client.post(f"/api/v3/health-analytics/interventions/{intv_id}/complete")
        assert r.status_code == 200

    def test_complete_twice_fails(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/health-analytics/interventions",
            json={"name": "A", "protocol_type": "x"},
        )
        intv_id = create.json()["intervention_id"]
        client.post(f"/api/v3/health-analytics/interventions/{intv_id}/complete")
        r = client.post(f"/api/v3/health-analytics/interventions/{intv_id}/complete")
        assert r.status_code == 400

    def test_complete_unknown_intervention(self, client: TestClient) -> None:
        r = client.post("/api/v3/health-analytics/interventions/nonexistent/complete")
        assert r.status_code == 400

    def test_effectiveness_empty(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/health-analytics/interventions",
            json={"name": "A", "protocol_type": "x", "user_ids": ["u"]},
        )
        intv_id = create.json()["intervention_id"]
        r = client.get(f"/api/v3/health-analytics/interventions/{intv_id}/effectiveness")
        assert r.json()["mean_focus_improvement"] == 0.0

    def test_effectiveness_with_data(self, client: TestClient) -> None:
        # Two focus metrics for u showing improvement, recorded as u.
        uc = _client_as(client, "u")
        for val in (50.0, 80.0):
            uc.post(
                "/api/v3/health-analytics/metrics",
                json={"category": "focus", "value": val},
            )
        create = client.post(
            "/api/v3/health-analytics/interventions",
            json={"name": "A", "protocol_type": "x", "user_ids": ["u"]},
        )
        intv_id = create.json()["intervention_id"]
        r = client.get(f"/api/v3/health-analytics/interventions/{intv_id}/effectiveness")
        assert r.json()["mean_focus_improvement"] == 30.0
        for uid in ("big_u1", "big_u2"):
            uc_big = _client_as(client, uid)
            uc_big.post(
                "/api/v3/health-analytics/metrics",
                json={"category": "focus", "value": 0.0},
            )
            uc_big.post(
                "/api/v3/health-analytics/metrics",
                json={"category": "focus", "value": 1e308},
            )
        big_intv = client.post(
            "/api/v3/health-analytics/interventions",
            json={"name": "Big", "protocol_type": "x", "user_ids": ["big_u1", "big_u2"]},
        ).json()["intervention_id"]
        big_eff = client.get(f"/api/v3/health-analytics/interventions/{big_intv}/effectiveness")
        assert big_eff.json()["mean_focus_improvement"] == pytest.approx(1e308)

    def test_effectiveness_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/health-analytics/interventions/nonexistent/effectiveness")
        assert r.status_code == 404


class TestForecasting:
    def test_forecast_insufficient_data(self, client: TestClient) -> None:
        for val in (50.0, 55.0):  # Only 2 values
            client.post(
                "/api/v3/health-analytics/metrics",
                json={"user_id": "u", "category": "hrv", "value": val},
            )
        r = client.post(
            "/api/v3/health-analytics/forecasts",
            json={"user_id": "u", "category": "hrv", "horizon_days": 7},
        )
        assert r.status_code == 400

    def test_forecast_extrapolates_recorded_days(self, client: TestClient) -> None:
        """The slope is per day of recorded time and the wording follows the direction."""
        _seed_daily("test_user", "hrv", (40.0, 50.0, 60.0, 70.0, 80.0))
        r = client.post(
            "/api/v3/health-analytics/forecasts",
            json={"category": "hrv", "horizon_days": 7},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["direction"] == "improving"
        assert body["slope_per_day"] == pytest.approx(10.0, abs=0.01)
        assert len(body["predicted_values"]) == 7
        assert body["predicted_value"] == pytest.approx(150.0, abs=0.5)
        assert body["samples_used"] == 5
        assert body["span_days"] == pytest.approx(4.0, abs=0.01)
        assert "confidence" not in body

    def test_rising_stress_is_not_called_improving(self, client: TestClient) -> None:
        """Lower is better for stress, so a rising series declines."""
        _seed_daily("test_user", "stress", (30.0, 45.0, 60.0, 75.0))
        forecast = client.post(
            "/api/v3/health-analytics/forecasts",
            json={"category": "stress", "horizon_days": 3},
        ).json()
        assert forecast["direction"] == "declining"
        assert forecast["metric_direction"] == "lower_is_better"
        trend = client.get("/api/v3/health-analytics/metrics/x/trend/stress").json()
        assert trend["direction"] == "declining"
        assert trend["metric_direction"] == "lower_is_better"

    def test_readings_inside_one_day_forecast_nothing(self, client: TestClient) -> None:
        """Readings that do not span a day cannot carry a per-day extrapolation."""
        for val in (40.0, 50.0, 60.0):
            client.post(
                "/api/v3/health-analytics/metrics",
                json={"category": "hrv", "value": val},
            )
        r = client.post(
            "/api/v3/health-analytics/forecasts",
            json={"category": "hrv", "horizon_days": 7},
        )
        assert r.status_code == 400
        assert "Insufficient data for forecast" in r.json()["detail"]

    def test_forecast_invalid_category(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/health-analytics/forecasts",
            json={"user_id": "u", "category": "BOGUS"},
        )
        assert r.status_code == 400
        bool_horizon = client.post(
            "/api/v3/health-analytics/forecasts",
            json={"category": "hrv", "horizon_days": True},
        )
        assert bool_horizon.status_code == 422

    def test_get_forecasts(self, client: TestClient) -> None:
        """A generated forecast is listed back to the account that asked for it."""
        _seed_daily("test_user", "hrv", (40.0, 50.0, 60.0))
        client.post(
            "/api/v3/health-analytics/forecasts",
            json={"category": "hrv", "horizon_days": 7},
        )
        r = client.get("/api/v3/health-analytics/forecasts/u")
        assert len(r.json()["forecasts"]) == 1


class TestPopulationSummary:
    def test_summary_empty(self, operator: TestClient) -> None:
        """With nothing recorded the operator summary counts nothing."""
        body = operator.get("/api/v3/health-analytics/population/summary").json()
        assert body["total_users"] == 0
        assert body["assessed_users"] == 0

    def test_summary_with_data_is_operator_only(
        self, client: TestClient, operator: TestClient
    ) -> None:
        """Every account's risk distribution is visible to operators alone."""
        for user in ("a", "b"):
            uc = _client_as(client, user)
            uc.post(
                "/api/v3/health-analytics/metrics",
                json={"category": "hrv", "value": 55.0},
            )
            uc.post(f"/api/v3/health-analytics/risk/{user}/assess")
        assert client.get("/api/v3/health-analytics/population/summary").status_code == 403
        body = operator.get("/api/v3/health-analytics/population/summary").json()
        assert body["total_users"] == 2
        assert body["assessed_users"] == 2


class TestCategoryVocabulary:
    def test_every_route_category_has_a_direction(self) -> None:
        """The wire vocabulary and the direction registry cannot drift apart."""
        assert {c.value for c in ha_module.MetricCategory} == set(CATEGORIES)

    def test_a_single_reading_has_no_trend(self, client: TestClient) -> None:
        """One reading cannot be rising or falling."""
        client.post("/api/v3/health-analytics/metrics", json={"category": "focus", "value": 50.0})
        body = client.get("/api/v3/health-analytics/metrics/x/trend/focus").json()
        assert (body["direction"], body["sample_count"]) == ("stable", 1)


class TestPurePythonFallback:
    """Cover the ``_HAS_RUST is False`` scoring/trend paths regardless of whether
    the Rust engine is built in the running environment."""

    def test_metric_trend_route_pure_python(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The trend wording is the same whichever scoring path runs."""
        monkeypatch.setattr(ha_module, "_HAS_RUST", False)
        for val in (30.0, 45.0, 60.0, 75.0):
            client.post(
                "/api/v3/health-analytics/metrics",
                json={"category": "hrv", "value": val},
            )
        body = client.get("/api/v3/health-analytics/metrics/x/trend/hrv").json()
        assert body["direction"] == "improving"

    def test_assess_risk_pure_python(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(ha_module, "_HAS_RUST", False)
        # sleep_quality=90 is present in the averages but does NOT trigger its rule
        # (poor_sleep fires below 50), exercising the "present, not triggered" arm
        # of the pure-Python scoring loop; the other three all trigger.
        for cat, val in [
            ("hrv", 20.0),
            ("resting_hr", 95.0),
            ("stress", 85.0),
            ("sleep_quality", 90.0),
        ]:
            client.post(
                "/api/v3/health-analytics/metrics",
                json={"category": cat, "value": val},
            )
        body = client.post("/api/v3/health-analytics/risk/x/assess").json()
        # hrv(30) + resting_hr(25) + stress(25) = 80, sleep_quality untriggered → critical.
        assert body["level"] == "critical"
        assert body["score"] >= 80


class TestEngineParity:
    """The risk assessment scores the same with and without the compiled engine."""

    if ha_module._HAS_RUST:

        @pytest.mark.parametrize(
            "readings",
            [
                pytest.param({}, id="no readings"),
                pytest.param({"hrv": 45.0, "stress": 40.0}, id="nothing triggered"),
                pytest.param({"hrv": 20.0, "sleep_quality": 30.0}, id="two rules"),
                pytest.param(
                    {
                        "hrv": 20.0,
                        "resting_hr": 95.0,
                        "stress": 85.0,
                        "sleep_quality": 30.0,
                        "coherence": 0.1,
                    },
                    id="every rule, capped at 100",
                ),
            ],
        )
        def test_both_implementations_assess_the_same_risk(
            self, client: TestClient, monkeypatch: pytest.MonkeyPatch, readings: dict[str, float]
        ) -> None:
            """Score, level, factors and averages agree; only the assessment time differs."""
            for category, value in readings.items():
                client.post(
                    "/api/v3/health-analytics/metrics", json={"category": category, "value": value}
                )
            bodies = []
            for native in (True, False):
                monkeypatch.setattr(ha_module, "_HAS_RUST", native)
                body = client.post("/api/v3/health-analytics/risk/x/assess").json()
                body.pop("assessed_at")
                bodies.append(body)
            assert bodies[0] == bodies[1]


class TestPersistenceSealingAudit:
    def test_metrics_survive_a_fresh_store_read(self, client: TestClient) -> None:
        # The capstone point: recorded metrics are durable, not process-local.
        client.post("/api/v3/health-analytics/metrics", json={"category": "hrv", "value": 55.0})
        from fluctara.analytics.orm_compat_store import ORMHealthAnalyticsCompatStore

        db = get_session()
        try:
            reloaded = ORMHealthAnalyticsCompatStore(db=db).list_metrics("test_user")
        finally:
            db.close()
        assert len(reloaded) == 1
        assert reloaded[0]["category"] == "hrv"

    def test_metrics_plaintext_at_rest_without_key(self, client: TestClient) -> None:
        client.post("/api/v3/health-analytics/metrics", json={"category": "hrv", "value": 55.0})
        raw = _raw_data_json("metrics", "test_user")
        assert not raw.startswith("phi1:")

    def test_metrics_sealed_at_rest_when_key_configured(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "unit-test-phi-key-0123456789")
        client.post(
            "/api/v3/health-analytics/metrics",
            json={"category": "hrv", "value": 137.42},
        )
        raw = _raw_data_json("metrics", "test_user")
        assert raw.startswith("phi1:")
        assert "137.42" not in raw
        # Wire read is unchanged.
        body = client.get("/api/v3/health-analytics/metrics/x").json()
        assert body["metrics"][0]["value"] == 137.42

    def test_cohort_sealed_at_rest_when_key_configured(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "unit-test-phi-key-0123456789")
        cid = client.post(
            "/api/v3/health-analytics/cohorts",
            json={"name": "SecretCohort", "cohort_type": "clinical", "member_ids": ["subj"]},
        ).json()["cohort_id"]
        raw = _raw_data_json("cohort", cid)
        assert raw.startswith("phi1:")
        assert "SecretCohort" not in raw
        assert "subj" not in raw

    def test_audit_written_on_phi_writes(self, client: TestClient) -> None:
        client.post("/api/v3/health-analytics/metrics", json={"category": "hrv", "value": 55.0})
        client.post("/api/v3/health-analytics/risk/x/assess")
        cid = client.post(
            "/api/v3/health-analytics/cohorts",
            json={"name": "C", "cohort_type": "research"},
        ).json()["cohort_id"]
        client.post(
            f"/api/v3/health-analytics/cohorts/{cid}/members",
            json={"user_id": "m1"},
        )
        client.post(
            "/api/v3/health-analytics/interventions",
            json={"name": "I", "protocol_type": "x"},
        )
        actions = set(_audit_actions())
        assert {
            "health.metric.record",
            "health.risk.assess",
            "health.cohort.create",
            "health.cohort.member.add",
            "health.intervention.create",
        } <= actions

    def test_audit_records_no_phi_values(self, client: TestClient) -> None:
        client.post(
            "/api/v3/health-analytics/metrics",
            json={"category": "hrv", "value": 424242.42},
        )
        assert all(d is None or "424242.42" not in d for d in _audit_details())
