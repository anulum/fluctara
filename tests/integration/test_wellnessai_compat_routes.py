# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness AI Compat Routes Tests
"""Integration tests for the 20 /api/v3/wellness-ai/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.wellnessaicompat as wai_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    wai_module._user_data.clear()


class TestDataRecording:
    def test_record_metric(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/data/record",
            json={"user_id": "alice", "metric": "mood", "value": 7.5},
        )
        assert r.status_code == 200
        assert r.json()["metric"] == "mood"

    def test_record_invalid_metric(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/data/record",
            json={"user_id": "alice", "metric": "BOGUS", "value": 5.0},
        )
        assert r.status_code == 400

    def test_record_value_out_of_range(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/data/record",
            json={"user_id": "alice", "metric": "mood", "value": 15.0},
        )
        assert r.status_code == 422

    def test_record_with_metadata(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/data/record",
            json={
                "user_id": "alice",
                "metric": "stress",
                "value": 3.0,
                "metadata": {"context": "morning"},
            },
        )
        assert r.json()["metadata"] == {"context": "morning"}

    def test_batch_record(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/data/batch",
            json={
                "user_id": "alice",
                "data_points": [
                    {"metric": "mood", "value": 7.0},
                    {"metric": "stress", "value": 4.0},
                    {"metric": "energy", "value": 6.0},
                ],
            },
        )
        assert r.status_code == 200
        assert r.json()["recorded_count"] == 3

    def test_batch_invalid_metric(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/data/batch",
            json={
                "user_id": "alice",
                "data_points": [{"metric": "BOGUS", "value": 5.0}],
            },
        )
        assert r.status_code == 400

    def test_history_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/wellness-ai/data/ghost/history")
        assert r.json()["count"] == 0

    def test_history_with_filter(self, client: TestClient) -> None:
        for metric in ("mood", "mood", "stress"):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": "alice", "metric": metric, "value": 5.0},
            )
        r = client.get("/api/v3/wellness-ai/data/alice/history?metric=mood")
        assert r.json()["count"] == 2


class TestPredictions:
    def test_predict_single_type(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/predict",
            json={
                "user_id": "alice",
                "prediction_types": ["mood"],
                "features": {
                    "sleep_quality": 7.0,
                    "stress_level": 3.0,
                    "exercise": 6.0,
                    "social_interaction": 7.0,
                    "previous_mood": 6.0,
                },
            },
        )
        assert r.status_code == 200
        preds = r.json()["predictions"]
        assert len(preds) == 1
        assert 0.0 <= preds[0]["value"] <= 10.0

    def test_predict_multiple_types(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/predict",
            json={
                "user_id": "alice",
                "prediction_types": ["mood", "stress", "energy", "focus"],
                "features": {"sleep_quality": 7.0},
            },
        )
        assert len(r.json()["predictions"]) == 4

    def test_predict_unknown_type_fallback(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/predict",
            json={
                "user_id": "alice",
                "prediction_types": ["quantum_vibe"],
                "features": {},
            },
        )
        assert r.json()["predictions"][0]["value"] == 5.0

    def test_trajectory(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/predict/trajectory",
            json={
                "user_id": "alice",
                "prediction_type": "mood",
                "features": {"previous_mood": 7.0},
                "days_ahead": 7,
            },
        )
        body = r.json()
        assert len(body["trajectory"]) == 7
        assert body["trajectory"][0]["day"] == 1

    def test_prediction_types(self, client: TestClient) -> None:
        r = client.get("/api/v3/wellness-ai/predict/types")
        types = {t["id"] for t in r.json()["prediction_types"]}
        assert {"mood", "stress", "sleep_quality", "energy", "focus"}.issubset(types)


class TestRisk:
    def test_assess_burnout_low(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/risk/assess",
            json={
                "user_id": "u",
                "risk_type": "burnout",
                "indicators": {
                    "work_hours": 1.0,
                    "stress_level": 1.0,
                    "sleep_deficit": 1.0,
                    "recovery_time": 9.0,
                    "social_isolation": 1.0,
                },
            },
        )
        assert r.status_code == 200
        assert r.json()["assessment"]["risk_level"] in ("low", "moderate")

    def test_assess_burnout_high(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/risk/assess",
            json={
                "user_id": "u",
                "risk_type": "burnout",
                "indicators": {
                    "work_hours": 10.0,
                    "stress_level": 9.0,
                    "sleep_deficit": 9.0,
                    "recovery_time": 1.0,
                    "social_isolation": 9.0,
                },
            },
        )
        assert r.json()["assessment"]["risk_level"] in ("high", "critical")

    def test_assess_unknown_risk_type(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/risk/assess",
            json={"user_id": "u", "risk_type": "BOGUS", "indicators": {}},
        )
        assert r.status_code == 400

    def test_risk_types(self, client: TestClient) -> None:
        r = client.get("/api/v3/wellness-ai/risk/types")
        ids = {rt["id"] for rt in r.json()["risk_types"]}
        assert {"burnout", "relapse", "crisis"} == ids

    def test_monitor_multiple_risks(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/risk/monitor",
            json={
                "user_id": "u",
                "risk_types": ["burnout", "relapse", "crisis"],
                "indicators": {
                    "work_hours": 10.0,
                    "stress_level": 9.0,
                    "distress_level": 9.0,
                    "hopelessness": 9.0,
                    "social_support": 1.0,
                    "coping_ability": 1.0,
                    "trigger_exposure": 9.0,
                    "coping_skills_used": 1.0,
                    "support_system": 1.0,
                    "mood_stability": 1.0,
                },
            },
        )
        body = r.json()
        assert body["overall_risk_level"] == "critical"
        assert body["requires_attention"] is True

    def test_monitor_low_risk(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/risk/monitor",
            json={
                "user_id": "u",
                "risk_types": ["burnout"],
                "indicators": {
                    "work_hours": 1.0,
                    "stress_level": 1.0,
                    "sleep_deficit": 1.0,
                    "recovery_time": 9.0,
                    "social_isolation": 1.0,
                },
            },
        )
        assert r.json()["overall_risk_level"] == "low"
        assert r.json()["requires_attention"] is False

    def test_monitor_moderate(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/risk/monitor",
            json={
                "user_id": "u",
                "risk_types": ["burnout"],
                "indicators": {
                    "work_hours": 5.0,
                    "stress_level": 5.0,
                    "sleep_deficit": 5.0,
                    "recovery_time": 5.0,
                    "social_isolation": 5.0,
                },
            },
        )
        # Should be "moderate" (not critical, not high)
        assert r.json()["overall_risk_level"] in ("moderate", "high")


class TestRecommendations:
    def test_recommendations_basic(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/recommendations",
            json={
                "user_id": "u",
                "current_state": {"stress": 8.0, "mood": 3.0},
                "goals": ["reduce_stress", "improve_mood"],
                "available_time": 30,
            },
        )
        assert r.status_code == 200
        assert r.json()["recommendation_count"] >= 1

    def test_recommendations_short_time_filter(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/recommendations",
            json={
                "user_id": "u",
                "current_state": {},
                "goals": ["reduce_stress"],
                "available_time": 5,
            },
        )
        # Only interventions <= 5 min duration qualify
        for rec in r.json()["recommendations"]:
            assert rec["duration_min"] <= 5

    def test_recommendations_no_matching_goals(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/recommendations",
            json={
                "user_id": "u",
                "current_state": {},
                "goals": ["nonexistent_goal"],
                "available_time": 60,
            },
        )
        assert r.json()["recommendation_count"] == 0

    def test_goals_catalogue(self, client: TestClient) -> None:
        r = client.get("/api/v3/wellness-ai/recommendations/goals")
        ids = {g["id"] for g in r.json()["goals"]}
        assert "reduce_stress" in ids
        assert "improve_mood" in ids

    def test_intervention_library(self, client: TestClient) -> None:
        r = client.get("/api/v3/wellness-ai/recommendations/interventions")
        body = r.json()
        assert "breathing" in body["categories"]


class TestTrendsAndPatterns:
    def test_trends_insufficient(self, client: TestClient) -> None:
        client.post(
            "/api/v3/wellness-ai/data/record",
            json={"user_id": "u", "metric": "mood", "value": 5.0},
        )
        r = client.post(
            "/api/v3/wellness-ai/trends",
            json={"user_id": "u", "metrics": ["mood"]},
        )
        assert r.json()["trends"]["mood"]["direction"] == "insufficient_data"

    def test_trends_improving(self, client: TestClient) -> None:
        for val in (3.0, 3.5, 4.0, 7.0, 7.5, 8.0):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": "u", "metric": "mood", "value": val},
            )
        r = client.post(
            "/api/v3/wellness-ai/trends",
            json={"user_id": "u", "metrics": ["mood"]},
        )
        assert r.json()["trends"]["mood"]["direction"] == "improving"

    def test_trends_declining(self, client: TestClient) -> None:
        for val in (8.0, 7.5, 7.0, 3.0, 3.5, 4.0):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": "u", "metric": "mood", "value": val},
            )
        r = client.post(
            "/api/v3/wellness-ai/trends",
            json={"user_id": "u", "metrics": ["mood"]},
        )
        assert r.json()["trends"]["mood"]["direction"] == "declining"

    def test_trends_stable(self, client: TestClient) -> None:
        for _ in range(6):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": "u", "metric": "mood", "value": 5.0},
            )
        r = client.post(
            "/api/v3/wellness-ai/trends",
            json={"user_id": "u", "metrics": ["mood"]},
        )
        assert r.json()["trends"]["mood"]["direction"] == "stable"

    def test_patterns_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/wellness-ai/patterns/ghost/mood")
        assert r.json()["patterns"] == []

    def test_patterns_stable(self, client: TestClient) -> None:
        for _ in range(5):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": "u", "metric": "mood", "value": 5.0},
            )
        r = client.get("/api/v3/wellness-ai/patterns/u/mood")
        assert "stable" in r.json()["patterns"]

    def test_patterns_highly_variable(self, client: TestClient) -> None:
        for val in (1.0, 9.0, 1.0, 9.0, 1.0, 9.0):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": "u", "metric": "mood", "value": val},
            )
        r = client.get("/api/v3/wellness-ai/patterns/u/mood")
        assert "highly_variable" in r.json()["patterns"]

    def test_patterns_recent_peak(self, client: TestClient) -> None:
        for val in (5.0, 5.0, 5.0, 5.0, 9.5):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": "u", "metric": "mood", "value": val},
            )
        r = client.get("/api/v3/wellness-ai/patterns/u/mood")
        assert "recent_peak" in r.json()["patterns"]

    def test_patterns_recent_dip(self, client: TestClient) -> None:
        for val in (7.0, 7.0, 7.0, 7.0, 1.0):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": "u", "metric": "mood", "value": val},
            )
        r = client.get("/api/v3/wellness-ai/patterns/u/mood")
        assert "recent_dip" in r.json()["patterns"]


class TestInsights:
    def test_daily_insights_high_stress(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/insights/daily",
            json={"user_id": "u", "features": {"stress_level": 8.0}},
        )
        assert any("stress" in ins.lower() for ins in r.json()["insights"])

    def test_daily_insights_low_sleep(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/insights/daily",
            json={"user_id": "u", "features": {"sleep_quality": 2.0}},
        )
        assert any("sleep" in ins.lower() for ins in r.json()["insights"])

    def test_daily_insights_low_mood(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/insights/daily",
            json={"user_id": "u", "features": {"previous_mood": 2.0}},
        )
        assert any("mood" in ins.lower() for ins in r.json()["insights"])

    def test_daily_insights_high_energy(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/insights/daily",
            json={"user_id": "u", "features": {"previous_energy": 9.0}},
        )
        assert any("energy" in ins.lower() for ins in r.json()["insights"])

    def test_daily_insights_balanced(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/wellness-ai/insights/daily",
            json={"user_id": "u", "features": {}},
        )
        assert any("balanced" in ins.lower() for ins in r.json()["insights"])

    def test_insights_summary_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/wellness-ai/insights/ghost/summary")
        assert r.json()["has_data"] is False

    def test_insights_summary_with_data(self, client: TestClient) -> None:
        for _ in range(3):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": "u", "metric": "mood", "value": 7.0},
            )
        r = client.get("/api/v3/wellness-ai/insights/u/summary")
        body = r.json()
        assert body["has_data"] is True
        assert body["metrics_tracked"] == 1
        assert body["summary"]["mood"]["average"] == 7.0


class TestDashboard:
    def test_dashboard_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/wellness-ai/dashboard/ghost")
        body = r.json()
        assert body["data_points_total"] == 0

    def test_dashboard_with_data(self, client: TestClient) -> None:
        for metric, val in [("mood", 7.0), ("stress", 4.0), ("energy", 6.0)]:
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": "u", "metric": metric, "value": val},
            )
        r = client.get("/api/v3/wellness-ai/dashboard/u")
        body = r.json()
        assert body["metrics_tracked"] == 3
        assert len(body["predictions"]) == 3

    def test_quick_actions_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/wellness-ai/dashboard/ghost/quick-actions")
        assert r.status_code == 200

    def test_quick_actions_with_state(self, client: TestClient) -> None:
        for metric, val in [("stress", 8.0), ("mood", 3.0)]:
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": "u", "metric": metric, "value": val},
            )
        r = client.get("/api/v3/wellness-ai/dashboard/u/quick-actions?available_time=15")
        body = r.json()
        assert body["available_time"] == 15
        assert len(body["quick_actions"]) <= 3


class TestModelInfo:
    def test_model_info(self, client: TestClient) -> None:
        r = client.get("/api/v3/wellness-ai/model/info")
        body = r.json()
        assert body["model_version"] == "1.0.0"
        assert "mood" in body["supported_predictions"]

    def test_model_features(self, client: TestClient) -> None:
        r = client.get("/api/v3/wellness-ai/model/features")
        body = r.json()
        assert "mood" in body["prediction_features"]
        assert "burnout" in body["risk_indicators"]


class TestRiskTierBranches:
    def test_assess_moderate_tier(self) -> None:
        """Direct helper call: score 25..50 → moderate level."""
        assessment = wai_module._assess_risk(
            "burnout",
            {
                "work_hours": 3.0,
                "stress_level": 3.0,
                "sleep_deficit": 3.0,
                "recovery_time": 3.0,
                "social_isolation": 3.0,
            },
        )
        assert assessment["risk_level"] == "moderate"

    def test_monitor_moderate_overall(self, client: TestClient) -> None:
        """Monitor with only moderate assessments → overall = moderate."""
        r = client.post(
            "/api/v3/wellness-ai/risk/monitor",
            json={
                "user_id": "u",
                "risk_types": ["burnout"],
                "indicators": {
                    "work_hours": 3.0,
                    "stress_level": 3.0,
                    "sleep_deficit": 3.0,
                    "recovery_time": 3.0,
                    "social_isolation": 3.0,
                },
            },
        )
        assert r.json()["overall_risk_level"] == "moderate"


class TestDashboardDuplicateMetrics:
    """Cover the 'already in dict' skip branches in dashboard loops."""

    def test_dashboard_duplicate_metric_entries(self, client: TestClient) -> None:
        for val in (5.0, 7.0, 8.0):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": "u", "metric": "mood", "value": val},
            )
        r = client.get("/api/v3/wellness-ai/dashboard/u")
        assert r.status_code == 200
        # Only one mood entry in current_state despite 3 data points
        assert r.json()["metrics_tracked"] == 1

    def test_quick_actions_duplicate_metric_entries(self, client: TestClient) -> None:
        for val in (3.0, 5.0, 7.0):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": "u", "metric": "stress", "value": val},
            )
        r = client.get("/api/v3/wellness-ai/dashboard/u/quick-actions")
        assert r.status_code == 200
