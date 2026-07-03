# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Health Analytics Compat Routes Tests
"""Integration tests for the 21 /api/v3/health-analytics/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.healthanalyticscompat as ha_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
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


@pytest.fixture(autouse=True)
def reset_state() -> None:
    ha_module._metrics.clear()
    ha_module._risk_profiles.clear()
    ha_module._cohorts.clear()
    ha_module._interventions.clear()
    ha_module._forecasts.clear()
    ha_module._cohort_owners.clear()
    ha_module._intervention_owners.clear()


class TestHealthAnalyticsStatus:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/health-analytics/status")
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

    def test_risk_distribution(self, client: TestClient) -> None:
        for user in ("a", "b", "c"):
            uc = _client_as(client, user)
            uc.post(
                "/api/v3/health-analytics/metrics",
                json={"category": "hrv", "value": 55.0},
            )
            uc.post(f"/api/v3/health-analytics/risk/{user}/assess")
        r = client.get("/api/v3/health-analytics/risk/distribution")
        assert r.json()["total"] == 3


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

    def test_forecast_valid(self, client: TestClient) -> None:
        for val in (40.0, 50.0, 60.0, 70.0, 80.0):
            client.post(
                "/api/v3/health-analytics/metrics",
                json={"user_id": "u", "category": "hrv", "value": val},
            )
        r = client.post(
            "/api/v3/health-analytics/forecasts",
            json={"user_id": "u", "category": "hrv", "horizon_days": 7},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["direction"] == "improving"
        assert body["predicted_value"] > body["current_value"]

    def test_forecast_invalid_category(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/health-analytics/forecasts",
            json={"user_id": "u", "category": "BOGUS"},
        )
        assert r.status_code == 400

    def test_get_forecasts(self, client: TestClient) -> None:
        for val in (40.0, 50.0, 60.0):
            client.post(
                "/api/v3/health-analytics/metrics",
                json={"user_id": "u", "category": "hrv", "value": val},
            )
        client.post(
            "/api/v3/health-analytics/forecasts",
            json={"user_id": "u", "category": "hrv", "horizon_days": 7},
        )
        r = client.get("/api/v3/health-analytics/forecasts/u")
        assert len(r.json()["forecasts"]) == 1


class TestPopulationSummary:
    def test_summary_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/health-analytics/population/summary")
        body = r.json()
        assert body["total_users"] == 0
        assert body["assessed_users"] == 0

    def test_summary_with_data(self, client: TestClient) -> None:
        for user in ("a", "b"):
            uc = _client_as(client, user)
            uc.post(
                "/api/v3/health-analytics/metrics",
                json={"category": "hrv", "value": 55.0},
            )
            uc.post(f"/api/v3/health-analytics/risk/{user}/assess")
        r = client.get("/api/v3/health-analytics/population/summary")
        body = r.json()
        assert body["total_users"] == 2
        assert body["assessed_users"] == 2


class TestLinearTrendHelper:
    def test_empty(self) -> None:
        slope, direction = ha_module._linear_trend([])
        assert slope == 0.0
        assert direction == "stable"

    def test_single(self) -> None:
        slope, direction = ha_module._linear_trend([50.0])
        assert direction == "stable"
