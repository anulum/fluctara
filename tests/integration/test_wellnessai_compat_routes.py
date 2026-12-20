# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness AI Compat Routes Tests
"""Integration tests for the /api/v3/wellness-ai/* compat routes.

Every per-user route acts on the signed-in account; a path or body naming another account is
refused with 403 (see ``TestAccountBinding``).
"""

from __future__ import annotations

import json
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.wellnessaicompat as wai_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

USER = "test_user"


@pytest.fixture(autouse=True)
def _report_consent(grant_biometrics: Callable[[str], None]) -> None:
    """Exercise the wellness contract with real choices for the test accounts."""
    grant_biometrics(USER)


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    """Return a client for the full application without credentials."""
    return TestClient(create_app())


@pytest.fixture
def client(app_client: TestClient) -> TestClient:
    """Return the client signed in as ``USER``."""
    app_client.headers["Authorization"] = f"Bearer {create_token(USER, _AUTH_SECRET)}"
    return app_client


@pytest.fixture(autouse=True)
def reset_state() -> None:
    """Clear the in-memory data between tests."""
    wai_module._user_data.clear()


class TestDataRecording:
    """Recording single and batched wellness values and reading history."""

    def test_record_metric(self, client: TestClient) -> None:
        """A supported metric is recorded."""
        r = client.post(
            "/api/v3/wellness-ai/data/record",
            json={"user_id": USER, "metric": "mood", "value": 7.5},
        )
        assert r.status_code == 200
        assert r.json()["metric"] == "mood"

    def test_record_invalid_metric(self, client: TestClient) -> None:
        """An unsupported metric is a 400."""
        r = client.post(
            "/api/v3/wellness-ai/data/record",
            json={"user_id": USER, "metric": "BOGUS", "value": 5.0},
        )
        assert r.status_code == 400

    def test_record_value_out_of_range(self, client: TestClient) -> None:
        """A value above 10 is a 422."""
        r = client.post(
            "/api/v3/wellness-ai/data/record",
            json={"user_id": USER, "metric": "mood", "value": 15.0},
        )
        assert r.status_code == 422

    def test_record_with_metadata(self, client: TestClient) -> None:
        """Metadata is echoed with the record."""
        r = client.post(
            "/api/v3/wellness-ai/data/record",
            json={
                "user_id": USER,
                "metric": "stress",
                "value": 3.0,
                "metadata": {"context": "morning"},
            },
        )
        assert r.json()["metadata"] == {"context": "morning"}

    def test_batch_record(self, client: TestClient) -> None:
        """A batch records every point."""
        r = client.post(
            "/api/v3/wellness-ai/data/batch",
            json={
                "user_id": USER,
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
        """A batch with an unsupported metric is a 400."""
        r = client.post(
            "/api/v3/wellness-ai/data/batch",
            json={
                "user_id": USER,
                "data_points": [{"metric": "BOGUS", "value": 5.0}],
            },
        )
        assert r.status_code == 400

    def test_history_empty(self, client: TestClient) -> None:
        """An account without data has an empty history."""
        r = client.get(f"/api/v3/wellness-ai/data/{USER}/history")
        assert r.json()["count"] == 0

    def test_history_with_filter(self, client: TestClient) -> None:
        """History can be filtered by metric."""
        for metric in ("mood", "mood", "stress"):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": USER, "metric": metric, "value": 5.0},
            )
        r = client.get(f"/api/v3/wellness-ai/data/{USER}/history?metric=mood")
        assert r.json()["count"] == 2


class TestPredictions:
    """Rule-weighted predictions and trajectories."""

    def test_predict_single_type(self, client: TestClient) -> None:
        """One prediction is returned per requested type."""
        r = client.post(
            "/api/v3/wellness-ai/predict",
            json={
                "user_id": USER,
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
        """Several types are predicted together."""
        r = client.post(
            "/api/v3/wellness-ai/predict",
            json={
                "user_id": USER,
                "prediction_types": ["mood", "stress", "energy", "focus"],
                "features": {"sleep_quality": 7.0},
            },
        )
        assert len(r.json()["predictions"]) == 4

    def test_predict_unknown_type_is_400(self, client: TestClient) -> None:
        """An unknown prediction type is refused instead of inventing a neutral 5."""
        r = client.post(
            "/api/v3/wellness-ai/predict",
            json={
                "user_id": USER,
                "prediction_types": ["quantum_vibe"],
                "features": {},
            },
        )
        assert (r.status_code, r.json()) == (
            400,
            {"detail": "Unknown prediction type: quantum_vibe"},
        )

    def test_predictions_state_their_method_without_confidence(self, client: TestClient) -> None:
        """A score names its fixed-weight method and basis and claims no confidence."""
        body = client.post(
            "/api/v3/wellness-ai/predict",
            json={"user_id": USER, "prediction_types": ["mood"], "features": {"exercise": 3.0}},
        ).json()["predictions"][0]
        assert body["method"] == "fixed_weight_rule"
        assert "Not fitted to any data" in body["basis"]
        assert "confidence" not in body

    def test_trajectory_needs_recorded_history(self, client: TestClient) -> None:
        """Without recorded ratings spanning a day there is no trajectory, and no invented one."""
        r = client.post(
            "/api/v3/wellness-ai/predict/trajectory",
            json={
                "user_id": USER,
                "prediction_type": "mood",
                "features": {"previous_mood": 7.0},
                "days_ahead": 7,
            },
        )
        body = r.json()
        assert body["trajectory"] == []
        assert body["samples_used"] == 0
        assert "your own recorded ratings" in body["basis"]

    def test_trajectory_extrapolates_recorded_ratings(self, client: TestClient) -> None:
        """Ratings over several days are extrapolated day by day and clamped to 0-10."""
        wai_module._user_data[USER] = [
            {"metric": "mood", "value": value, "timestamp": f"2026-09-0{day}T08:00:00+00:00"}
            for day, value in ((1, 5.0), (2, 7.0), (3, 9.0))
        ]
        body = client.post(
            "/api/v3/wellness-ai/predict/trajectory",
            json={"user_id": USER, "prediction_type": "mood", "days_ahead": 3},
        ).json()
        assert body["trajectory"] == [
            {"day": 1, "value": 10.0},
            {"day": 2, "value": 10.0},
            {"day": 3, "value": 10.0},
        ]
        assert body["samples_used"] == 3
        assert body["forecast_from"] == "2026-09-03T08:00:00+00:00"

    def test_trajectory_unknown_type_is_400(self, client: TestClient) -> None:
        """A type outside the catalogue is refused."""
        r = client.post(
            "/api/v3/wellness-ai/predict/trajectory",
            json={"user_id": USER, "prediction_type": "luck"},
        )
        assert r.status_code == 400

    def test_prediction_types(self, client: TestClient) -> None:
        """The prediction types are listed."""
        r = client.get("/api/v3/wellness-ai/predict/types")
        types = {t["id"] for t in r.json()["prediction_types"]}
        assert {"mood", "stress", "sleep_quality", "energy", "focus"}.issubset(types)


class TestRisk:
    """Risk assessment and monitoring levels."""

    def test_assess_burnout_low(self, client: TestClient) -> None:
        """Mild indicators give a low burnout level."""
        r = client.post(
            "/api/v3/wellness-ai/risk/assess",
            json={
                "user_id": USER,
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
        """Severe indicators give a high or critical burnout level."""
        r = client.post(
            "/api/v3/wellness-ai/risk/assess",
            json={
                "user_id": USER,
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
        """An unknown risk type is a 400."""
        r = client.post(
            "/api/v3/wellness-ai/risk/assess",
            json={"user_id": USER, "risk_type": "BOGUS", "indicators": {}},
        )
        assert r.status_code == 400

    def test_risk_types(self, client: TestClient) -> None:
        """Burnout and relapse are scored; crisis risk is listed as not scored."""
        body = client.get("/api/v3/wellness-ai/risk/types").json()
        assert {rt["id"] for rt in body["risk_types"]} == {"burnout", "relapse"}
        assert body["not_scored"] == ["crisis"]
        assert body["method"] == "fixed_weight_rule"

    @pytest.mark.parametrize("path", ["/risk/assess", "/risk/monitor"])
    def test_crisis_risk_is_refused_with_crisis_contacts(
        self, client: TestClient, path: str
    ) -> None:
        """Crisis risk is never scored; the refusal carries crisis contacts."""
        payload = {"user_id": USER, "indicators": {"distress_level": 9.0}}
        payload |= {"risk_type": "crisis"} if path == "/risk/assess" else {"risk_types": ["crisis"]}
        r = client.post(f"/api/v3/wellness-ai{path}", json=payload)
        assert r.status_code == 400
        detail = r.json()["detail"]
        assert detail["error"] == "crisis_risk_not_scored"
        assert detail["crisis_support"]["directory"]["url"] == "https://findahelpline.com/"

    def test_monitor_multiple_risks(self, client: TestClient) -> None:
        """A critical assessment makes the overall level critical, stated as a fixed rule."""
        r = client.post(
            "/api/v3/wellness-ai/risk/monitor",
            json={
                "user_id": USER,
                "risk_types": ["burnout", "relapse"],
                "indicators": {
                    "work_hours": 10.0,
                    "stress_level": 9.0,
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
        assert "not a clinical assessment" in body["basis"]
        assert all(a["method"] == "fixed_weight_rule" for a in body["assessments"])

    def test_monitor_low_risk(self, client: TestClient) -> None:
        """Mild indicators keep the overall level low."""
        r = client.post(
            "/api/v3/wellness-ai/risk/monitor",
            json={
                "user_id": USER,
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
        """Middle indicators give a moderate or high overall level."""
        r = client.post(
            "/api/v3/wellness-ai/risk/monitor",
            json={
                "user_id": USER,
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
    """Intervention recommendations and catalogues."""

    def test_recommendations_basic(self, client: TestClient) -> None:
        """Stress and mood goals produce recommendations."""
        r = client.post(
            "/api/v3/wellness-ai/recommendations",
            json={
                "user_id": USER,
                "current_state": {"stress": 8.0, "mood": 3.0},
                "goals": ["reduce_stress", "improve_mood"],
                "available_time": 30,
            },
        )
        assert r.status_code == 200
        assert r.json()["recommendation_count"] >= 1

    def test_recommendations_short_time_filter(self, client: TestClient) -> None:
        """Five minutes of time keeps only short interventions."""
        r = client.post(
            "/api/v3/wellness-ai/recommendations",
            json={
                "user_id": USER,
                "current_state": {},
                "goals": ["reduce_stress"],
                "available_time": 5,
            },
        )
        # Only interventions <= 5 min duration qualify
        for rec in r.json()["recommendations"]:
            assert rec["duration_min"] <= 5

    def test_recommendations_no_matching_goals(self, client: TestClient) -> None:
        """Unknown goals produce no recommendations."""
        r = client.post(
            "/api/v3/wellness-ai/recommendations",
            json={
                "user_id": USER,
                "current_state": {},
                "goals": ["nonexistent_goal"],
                "available_time": 60,
            },
        )
        assert r.json()["recommendation_count"] == 0

    def test_goals_catalogue(self, client: TestClient) -> None:
        """The goals catalogue lists stress and mood goals."""
        r = client.get("/api/v3/wellness-ai/recommendations/goals")
        ids = {g["id"] for g in r.json()["goals"]}
        assert "reduce_stress" in ids
        assert "improve_mood" in ids

    def test_intervention_library(self, client: TestClient) -> None:
        """The library includes breathing."""
        r = client.get("/api/v3/wellness-ai/recommendations/interventions")
        body = r.json()
        assert "breathing" in body["categories"]


class TestTrendsAndPatterns:
    """Trends across recorded values and per-metric patterns."""

    def test_trends_insufficient(self, client: TestClient) -> None:
        """One value is insufficient for a trend."""
        client.post(
            "/api/v3/wellness-ai/data/record",
            json={"user_id": USER, "metric": "mood", "value": 5.0},
        )
        r = client.post(
            "/api/v3/wellness-ai/trends",
            json={"user_id": USER, "metrics": ["mood"]},
        )
        assert r.json()["trends"]["mood"]["direction"] == "insufficient_data"

    def test_trends_improving(self, client: TestClient) -> None:
        """Higher later values are improving."""
        for val in (3.0, 3.5, 4.0, 7.0, 7.5, 8.0):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": USER, "metric": "mood", "value": val},
            )
        r = client.post(
            "/api/v3/wellness-ai/trends",
            json={"user_id": USER, "metrics": ["mood"]},
        )
        assert r.json()["trends"]["mood"]["direction"] == "improving"

    def test_trends_declining(self, client: TestClient) -> None:
        """Lower later values are declining."""
        for val in (8.0, 7.5, 7.0, 3.0, 3.5, 4.0):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": USER, "metric": "mood", "value": val},
            )
        r = client.post(
            "/api/v3/wellness-ai/trends",
            json={"user_id": USER, "metrics": ["mood"]},
        )
        assert r.json()["trends"]["mood"]["direction"] == "declining"

    def test_trends_stable(self, client: TestClient) -> None:
        """Equal values are stable."""
        for _ in range(6):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": USER, "metric": "mood", "value": 5.0},
            )
        r = client.post(
            "/api/v3/wellness-ai/trends",
            json={"user_id": USER, "metrics": ["mood"]},
        )
        assert r.json()["trends"]["mood"]["direction"] == "stable"

    def test_rising_stress_is_declining(self, client: TestClient) -> None:
        """Rising stress or anxiety is worded declining; an unknown metric rises."""
        for val in (2.0, 3.0, 5.0, 7.0, 8.0, 9.0):
            for metric in ("stress", "anxiety", "productivity"):
                client.post(
                    "/api/v3/wellness-ai/data/record",
                    json={"user_id": USER, "metric": metric, "value": val},
                )
        trends = client.post(
            "/api/v3/wellness-ai/trends",
            json={"user_id": USER, "metrics": ["stress", "anxiety", "productivity", "unlisted"]},
        ).json()["trends"]
        assert trends["stress"]["direction"] == "declining"
        assert trends["stress"]["metric_direction"] == "lower_is_better"
        assert trends["anxiety"]["direction"] == "declining"
        assert trends["productivity"]["direction"] == "improving"
        assert trends["unlisted"] == {
            "direction": "insufficient_data",
            "metric_direction": "neutral",
            "change_pct": None,
            "sample_count": 0,
            "mean": None,
        }

    def test_trends_use_only_the_window(self, client: TestClient) -> None:
        """Values older than the window are left out."""
        wai_module._user_data[USER] = [
            {"metric": "mood", "value": 1.0, "timestamp": "2020-01-01T00:00:00+00:00"},
            {"metric": "mood", "value": 9.0, "timestamp": "2020-01-02T00:00:00+00:00"},
        ]
        trends = client.post(
            "/api/v3/wellness-ai/trends",
            json={"user_id": USER, "metrics": ["mood"], "window_days": 7},
        ).json()["trends"]
        assert trends["mood"]["sample_count"] == 0

    def test_model_info_claims_no_learning(self, client: TestClient) -> None:
        """Model info says the weights are fixed."""
        body = client.get("/api/v3/wellness-ai/model/info").json()
        assert body["update_frequency"] == "Fixed weights; nothing is learned or updated"
        assert "crisis" not in body["supported_risks"]
        types = client.get("/api/v3/wellness-ai/predict/types").json()
        assert all("Not fitted" in t["description"] for t in types["prediction_types"])

    @pytest.mark.parametrize(
        ("path", "payload"),
        [
            ("/data/record", {"metric": "mood", "value": 5, "source": "s" * 65}),
            ("/predict", {"prediction_types": ["mood"] * 17, "features": {}}),
            ("/predict", {"prediction_types": ["mood"], "features": {"f": float("inf")}}),
            ("/trends", {"metrics": ["mood"] * 17}),
            ("/recommendations", {"current_state": {}, "goals": ["g"] * 17}),
        ],
    )
    def test_request_bounds(
        self, client: TestClient, path: str, payload: dict[str, object]
    ) -> None:
        """Over-long text, oversized lists and non-finite numbers are refused."""
        body = json.dumps({"user_id": USER, **payload}, allow_nan=True)
        r = client.post(
            f"/api/v3/wellness-ai{path}",
            content=body,
            headers={"content-type": "application/json"},
        )
        assert r.status_code == 422

    def test_patterns_empty(self, client: TestClient) -> None:
        """No values give no patterns."""
        r = client.get(f"/api/v3/wellness-ai/patterns/{USER}/mood")
        assert r.json()["patterns"] == []

    def test_patterns_stable(self, client: TestClient) -> None:
        """Equal values are stable."""
        for _ in range(5):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": USER, "metric": "mood", "value": 5.0},
            )
        r = client.get(f"/api/v3/wellness-ai/patterns/{USER}/mood")
        assert "stable" in r.json()["patterns"]

    def test_patterns_highly_variable(self, client: TestClient) -> None:
        """Alternating extremes are highly variable."""
        for val in (1.0, 9.0, 1.0, 9.0, 1.0, 9.0):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": USER, "metric": "mood", "value": val},
            )
        r = client.get(f"/api/v3/wellness-ai/patterns/{USER}/mood")
        assert "highly_variable" in r.json()["patterns"]

    def test_patterns_recent_peak(self, client: TestClient) -> None:
        """A high last value is a recent peak."""
        for val in (5.0, 5.0, 5.0, 5.0, 9.5):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": USER, "metric": "mood", "value": val},
            )
        r = client.get(f"/api/v3/wellness-ai/patterns/{USER}/mood")
        assert "recent_peak" in r.json()["patterns"]

    def test_patterns_recent_dip(self, client: TestClient) -> None:
        """A low last value is a recent dip."""
        for val in (7.0, 7.0, 7.0, 7.0, 1.0):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": USER, "metric": "mood", "value": val},
            )
        r = client.get(f"/api/v3/wellness-ai/patterns/{USER}/mood")
        assert "recent_dip" in r.json()["patterns"]


class TestInsights:
    """Daily insight rules and per-metric summaries."""

    def test_daily_insights_high_stress(self, client: TestClient) -> None:
        """High stress yields a stress insight."""
        r = client.post(
            "/api/v3/wellness-ai/insights/daily",
            json={"user_id": USER, "features": {"stress_level": 8.0}},
        )
        assert any("stress" in ins.lower() for ins in r.json()["insights"])

    def test_daily_insights_low_sleep(self, client: TestClient) -> None:
        """Low sleep quality yields a sleep insight."""
        r = client.post(
            "/api/v3/wellness-ai/insights/daily",
            json={"user_id": USER, "features": {"sleep_quality": 2.0}},
        )
        assert any("sleep" in ins.lower() for ins in r.json()["insights"])

    def test_daily_insights_low_mood(self, client: TestClient) -> None:
        """Low mood yields a mood insight."""
        r = client.post(
            "/api/v3/wellness-ai/insights/daily",
            json={"user_id": USER, "features": {"previous_mood": 2.0}},
        )
        assert any("mood" in ins.lower() for ins in r.json()["insights"])

    def test_daily_insights_high_energy(self, client: TestClient) -> None:
        """High energy yields an energy insight."""
        r = client.post(
            "/api/v3/wellness-ai/insights/daily",
            json={"user_id": USER, "features": {"previous_energy": 9.0}},
        )
        assert any("energy" in ins.lower() for ins in r.json()["insights"])

    def test_daily_insights_without_threshold(self, client: TestClient) -> None:
        """No crossed threshold says so instead of calling everything balanced."""
        r = client.post(
            "/api/v3/wellness-ai/insights/daily",
            json={"user_id": USER, "features": {}},
        )
        assert r.json()["insights"] == [
            "None of the values you rated crossed a suggestion threshold."
        ]

    def test_insights_summary_empty(self, client: TestClient) -> None:
        """Without data the summary has no data."""
        r = client.get(f"/api/v3/wellness-ai/insights/{USER}/summary")
        assert r.json()["has_data"] is False

    def test_insights_summary_with_data(self, client: TestClient) -> None:
        """Recorded values are summarised."""
        for _ in range(3):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": USER, "metric": "mood", "value": 7.0},
            )
        r = client.get(f"/api/v3/wellness-ai/insights/{USER}/summary")
        body = r.json()
        assert body["has_data"] is True
        assert body["metrics_tracked"] == 1
        assert body["summary"]["mood"]["average"] == 7.0


class TestDashboard:
    """Dashboard state and quick actions."""

    def test_dashboard_empty(self, client: TestClient) -> None:
        """An empty dashboard has no data points."""
        r = client.get(f"/api/v3/wellness-ai/dashboard/{USER}")
        body = r.json()
        assert body["data_points_total"] == 0

    def test_dashboard_with_data(self, client: TestClient) -> None:
        """The dashboard shows the recorded metrics."""
        for metric, val in [("mood", 7.0), ("stress", 4.0), ("energy", 6.0)]:
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": USER, "metric": metric, "value": val},
            )
        r = client.get(f"/api/v3/wellness-ai/dashboard/{USER}")
        body = r.json()
        assert body["metrics_tracked"] == 3
        assert len(body["predictions"]) == 3

    def test_quick_actions_empty(self, client: TestClient) -> None:
        """Quick actions work without data."""
        r = client.get(f"/api/v3/wellness-ai/dashboard/{USER}/quick-actions")
        assert r.status_code == 200

    def test_quick_actions_with_state(self, client: TestClient) -> None:
        """Quick actions use the recorded state."""
        for metric, val in [("stress", 8.0), ("mood", 3.0)]:
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": USER, "metric": metric, "value": val},
            )
        r = client.get(f"/api/v3/wellness-ai/dashboard/{USER}/quick-actions?available_time=15")
        body = r.json()
        assert body["available_time"] == 15
        assert len(body["quick_actions"]) <= 3


class TestModelInfo:
    """Model description and feature lists."""

    def test_model_info(self, client: TestClient) -> None:
        """Model info names the version and predictions."""
        r = client.get("/api/v3/wellness-ai/model/info")
        body = r.json()
        assert body["model_version"] == "1.0.0"
        assert "mood" in body["supported_predictions"]

    def test_model_features(self, client: TestClient) -> None:
        """Feature lists cover mood and burnout."""
        r = client.get("/api/v3/wellness-ai/model/features")
        body = r.json()
        assert "mood" in body["prediction_features"]
        assert "burnout" in body["risk_indicators"]


class TestRiskTierBranches:
    """Moderate risk tiers from the helper and the monitor."""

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
                "user_id": USER,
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
        """Repeated values for one metric count as one tracked metric."""
        for val in (5.0, 7.0, 8.0):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": USER, "metric": "mood", "value": val},
            )
        r = client.get(f"/api/v3/wellness-ai/dashboard/{USER}")
        assert r.status_code == 200
        # Only one mood entry in current_state despite 3 data points
        assert r.json()["metrics_tracked"] == 1

    def test_quick_actions_duplicate_metric_entries(self, client: TestClient) -> None:
        """Repeated values for one metric still yield quick actions."""
        for val in (3.0, 5.0, 7.0):
            client.post(
                "/api/v3/wellness-ai/data/record",
                json={"user_id": USER, "metric": "stress", "value": val},
            )
        r = client.get(f"/api/v3/wellness-ai/dashboard/{USER}/quick-actions")
        assert r.status_code == 200


class TestStorageBounds:
    """Batches are validated as a whole and each account keeps a bounded history."""

    @pytest.mark.parametrize("value", ["high", 11.0, -1.0, True])
    def test_batch_with_an_invalid_value_stores_nothing(
        self, client: TestClient, value: object
    ) -> None:
        """One non-numeric or out-of-range value refuses the whole batch."""
        r = client.post(
            "/api/v3/wellness-ai/data/batch",
            json={
                "data_points": [
                    {"metric": "mood", "value": 5.0},
                    {"metric": "mood", "value": value},
                ]
            },
        )
        assert r.status_code == 400
        assert not wai_module._user_data

    def test_batch_size_is_bounded(self, client: TestClient) -> None:
        """More than 500 points in one batch is refused."""
        points = [{"metric": "mood", "value": 5.0}] * 501
        assert (
            client.post("/api/v3/wellness-ai/data/batch", json={"data_points": points}).status_code
            == 422
        )

    def test_oldest_points_are_dropped_beyond_the_cap(self, client: TestClient) -> None:
        """Both entry paths evict in insertion order across metrics at full capacity."""
        base = "/api/v3/wellness-ai"
        limit = wai_module.routes.MAX_DATA_POINTS_PER_ACCOUNT

        def check_history(expected: list[float]) -> None:
            dashboard = client.get(f"{base}/dashboard/{USER}")
            assert dashboard.status_code == 200, dashboard.text
            assert dashboard.json()["data_points_total"] == limit
            history = client.get(f"{base}/data/{USER}/history", params={"metric": "mood"})
            assert history.status_code == 200, history.text
            assert sorted(item["value"] for item in history.json()["data"]) == expected

        # Track the oldest four points through filtered history. The unfiltered
        # history endpoint returns at most a thousand points per request.
        for start in range(0, limit, 500):
            points = [
                {"metric": "mood", "value": i + 1} if i < 4 else {"metric": "stress", "value": 5}
                for i in range(start, min(start + 500, limit))
            ]
            response = client.post(f"{base}/data/batch", json={"data_points": points})
            assert response.status_code == 200, response.text
            assert response.json()["recorded_count"] == len(points)
        check_history([1.0, 2.0, 3.0, 4.0])

        single = client.post(f"{base}/data/record", json={"metric": "mood", "value": 6.0})
        assert single.status_code == 200, single.text
        check_history([2.0, 3.0, 4.0, 6.0])
        batch = client.post(
            f"{base}/data/batch",
            json={"data_points": [{"metric": "mood", "value": v} for v in (7.0, 8.0)]},
        )
        assert batch.status_code == 200, batch.text
        assert batch.json()["recorded_count"] == 2
        check_history([4.0, 6.0, 7.0, 8.0])


class TestAccountBinding:
    """No route reads or writes another account's data."""

    @pytest.mark.parametrize(
        "path",
        [
            "/api/v3/wellness-ai/data/alice/history",
            "/api/v3/wellness-ai/patterns/alice/mood",
            "/api/v3/wellness-ai/insights/alice/summary",
            "/api/v3/wellness-ai/dashboard/alice",
            "/api/v3/wellness-ai/dashboard/alice/quick-actions",
        ],
    )
    def test_reading_another_account_is_forbidden(self, client: TestClient, path: str) -> None:
        """A path naming another account is refused."""
        assert client.get(path).status_code == 403

    @pytest.mark.parametrize(
        ("path", "body"),
        [
            ("/api/v3/wellness-ai/data/record", {"metric": "mood", "value": 5.0}),
            ("/api/v3/wellness-ai/data/batch", {"data_points": [{"metric": "mood", "value": 5.0}]}),
            ("/api/v3/wellness-ai/predict", {"prediction_types": ["mood"], "features": {}}),
            ("/api/v3/wellness-ai/predict/trajectory", {"prediction_type": "mood", "features": {}}),
            ("/api/v3/wellness-ai/risk/assess", {"risk_type": "burnout", "indicators": {}}),
            ("/api/v3/wellness-ai/risk/monitor", {"indicators": {}}),
            (
                "/api/v3/wellness-ai/recommendations",
                {"current_state": {}, "goals": ["reduce_stress"]},
            ),
            ("/api/v3/wellness-ai/trends", {"metrics": ["mood"]}),
            ("/api/v3/wellness-ai/insights/daily", {"features": {}}),
        ],
    )
    def test_writing_as_another_account_is_forbidden(
        self, client: TestClient, path: str, body: dict[str, object]
    ) -> None:
        """A body naming another account is refused and stores nothing."""
        assert client.post(path, json={"user_id": "alice", **body}).status_code == 403
        assert not wai_module._user_data

    def test_data_stays_with_its_account(
        self, app_client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """One account's data points are invisible to another account."""
        grant_biometrics("alice")
        grant_biometrics("mallory")
        alice = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
        mallory = {"Authorization": f"Bearer {create_token('mallory', _AUTH_SECRET)}"}
        app_client.post(
            "/api/v3/wellness-ai/data/record",
            headers=alice,
            json={"metric": "mood", "value": 2.0},
        )
        assert (
            app_client.get("/api/v3/wellness-ai/data/alice/history", headers=mallory).status_code
            == 403
        )
        own = app_client.get("/api/v3/wellness-ai/data/mallory/history", headers=mallory).json()
        assert own["count"] == 0
        assert (
            app_client.get("/api/v3/wellness-ai/data/alice/history", headers=alice).json()["count"]
            == 1
        )
