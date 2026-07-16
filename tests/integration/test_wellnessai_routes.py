# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WellnessAI Route Contract Tests
"""Route-level contract for the predictive wellness AI at ``/api/v1/wellnessai``.

Real end-to-end tests against ``create_app()`` — no mocks, no fakes; every
value is pinned from the real ORM-backed :class:`WellnessAI` on an isolated
StaticPool database. The surface covers data ingestion (record / batch /
history), predictions (point + trajectory + type catalogue), risk (assess /
types / monitor-all), personalised recommendations (by-goal + goal/intervention
catalogues), trend and pattern analysis, daily insights + summary, the
dashboard, the user-path compat reads (``/dashboard/{id}``,
``/data/{id}/history``, ``/insights/{id}/summary``, ``/patterns/{id}/{metric}``
— the path id is ignored in favour of the token subject), and the model-info
descriptor. Restart survival is pinned in ``test_wellnessai_persistence.py``.

Honest ceiling: the ``if vals:`` guard inside ``_recent_features`` (shared by
``insights_summary`` and ``insights_summary_for_user``) is structurally
unreachable — the metric set is derived from the very points ``vals``
re-selects, so ``vals`` is never empty for a metric in that set. The False arc
of that guard cannot be exercised without fabricating an inconsistent engine
state; it is left as the documented maximum.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(_app)


@pytest.fixture(autouse=True)
def _reset_engine() -> Iterator[None]:
    # Fresh wellness store per test so per-user data does not leak.
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


class TestDataIngestion:
    def test_record_single_point(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/wellnessai/data/record",
            json={"metric": "mood", "value": 7.0},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        body = r.json()
        assert body["metric"] == "mood"
        assert body["value"] == 7.0
        assert body["source"] == "manual"

    def test_batch_reports_added_and_total(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/wellnessai/data/batch",
            json={
                "data_points": [
                    {"metric": "stress", "value": 3.0},
                    {"metric": "mood", "value": 6.0},
                ]
            },
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        assert r.json() == {"added": 2, "total": 2}

    def test_history_round_trips_and_filters_by_metric(self, client: TestClient) -> None:
        client.post(
            "/api/v1/wellnessai/data/batch",
            json={
                "data_points": [
                    {"metric": "mood", "value": 6.0},
                    {"metric": "stress", "value": 3.0},
                ]
            },
            headers=_auth("bob"),
        )
        allh = client.get("/api/v1/wellnessai/data/history", headers=_auth("bob"))
        assert allh.status_code == 200
        assert len(allh.json()["history"]) == 2

        mood = client.get("/api/v1/wellnessai/data/history?metric=mood", headers=_auth("bob"))
        assert mood.status_code == 200
        assert [p["metric"] for p in mood.json()["history"]] == ["mood"]


class TestPredictions:
    def test_default_types_yield_three_predictions(self, client: TestClient) -> None:
        r = client.post("/api/v1/wellnessai/predict", json={}, headers=_auth("alice"))
        assert r.status_code == 200
        preds = r.json()["predictions"]
        assert {p["prediction_type"] for p in preds} == {"mood", "stress", "sleep"}
        for p in preds:
            assert 0.0 <= p["predicted_value"] <= 10.0

    def test_features_shift_the_point_estimate(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/wellnessai/predict",
            json={"types": ["mood"], "features": {"sleep_quality": 8.0}},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        pred = r.json()["predictions"][0]
        # baseline 5.0 + mood.sleep_quality weight 0.25 * (8 - 5) = 5.75
        assert pred["predicted_value"] == 5.75

    def test_trajectory_spans_requested_days(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/wellnessai/predict/trajectory",
            json={"types": ["mood"], "days_ahead": 3},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        trajectory = r.json()["trajectory"]
        assert [step["day"] for step in trajectory] == [1, 2, 3]

    def test_prediction_type_catalogue(self, client: TestClient) -> None:
        r = client.get("/api/v1/wellnessai/predict/types", headers=_auth("alice"))
        assert r.status_code == 200
        assert set(r.json()["types"]) == {
            "mood",
            "stress",
            "sleep",
            "energy",
            "anxiety",
            "focus",
            "burnout",
            "relapse",
        }


class TestRisk:
    def test_assess_known_risk(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/wellnessai/risk/assess",
            json={"risk_type": "burnout", "indicators": {"work_hours": 9.0, "stress_level": 8.0}},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        body = r.json()
        assert body["risk_type"] == "burnout"
        assert body["risk_level"] in {"low", "moderate", "high", "critical"}
        assert 0.0 <= body["risk_score"] <= 1.0

    def test_unknown_risk_type_is_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/wellnessai/risk/assess",
            json={"risk_type": "made_up", "indicators": {}},
            headers=_auth("alice"),
        )
        assert r.status_code == 400

    def test_risk_type_catalogue(self, client: TestClient) -> None:
        r = client.get("/api/v1/wellnessai/risk/types", headers=_auth("alice"))
        assert r.status_code == 200
        assert set(r.json()["types"]) == {"burnout", "relapse", "crisis"}

    def test_monitor_assesses_every_known_risk(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/wellnessai/risk/monitor",
            json={"indicators": {"stress_level": 7.0, "distress_level": 6.0}},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        assessments = r.json()["assessments"]
        assert {a["risk_type"] for a in assessments} == {"burnout", "relapse", "crisis"}


class TestRecommendations:
    def test_recommendations_returned_for_matching_goals(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/wellnessai/recommendations",
            json={"goals": ["stress", "sleep"]},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        recs = r.json()["recommendations"]
        assert recs
        priorities = [rec["priority"] for rec in recs]
        assert priorities == sorted(priorities, reverse=True)

    def test_available_time_filters_long_interventions(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/wellnessai/recommendations",
            json={"goals": ["sleep"], "available_time": 0},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        recs = r.json()["recommendations"]
        # Only the zero-duration sleep-hygiene protocol survives a 0-minute budget.
        assert [rec["title"] for rec in recs] == ["Sleep Hygiene Protocol"]

    def test_goal_catalogue(self, client: TestClient) -> None:
        r = client.get("/api/v1/wellnessai/recommendations/goals", headers=_auth("alice"))
        assert r.status_code == 200
        assert "burnout" in r.json()["goals"]

    def test_intervention_library(self, client: TestClient) -> None:
        r = client.get("/api/v1/wellnessai/recommendations/interventions", headers=_auth("alice"))
        assert r.status_code == 200
        ids = {item["id"] for item in r.json()["interventions"]}
        assert {"binaural", "mindfulness", "exercise"} <= ids


class TestTrendsAndPatterns:
    def test_trends_over_recorded_metric(self, client: TestClient) -> None:
        client.post(
            "/api/v1/wellnessai/data/batch",
            json={
                "data_points": [
                    {"metric": "mood", "value": 6.0},
                    {"metric": "mood", "value": 7.0},
                ]
            },
            headers=_auth("carol"),
        )
        r = client.post(
            "/api/v1/wellnessai/trends",
            json={"metrics": ["mood"]},
            headers=_auth("carol"),
        )
        assert r.status_code == 200
        trend = r.json()["trends"][0]
        assert trend["metric"] == "mood"
        assert "direction" in trend

    def test_patterns_for_sparse_metric(self, client: TestClient) -> None:
        client.post(
            "/api/v1/wellnessai/data/record",
            json={"metric": "mood", "value": 6.0},
            headers=_auth("carol"),
        )
        r = client.get("/api/v1/wellnessai/patterns/mood", headers=_auth("carol"))
        assert r.status_code == 200
        body = r.json()
        assert body["metric"] == "mood"
        # Fewer than seven points → no weekly pattern is inferred.
        assert body["weekly_pattern"] is None


class TestInsightsAndDashboard:
    def test_daily_insights_flag_elevated_stress(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/wellnessai/insights/daily",
            json={"features": {"stress_level": 8.0}},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        insights = r.json()["insights"]
        assert any("mindfulness" in text for text in insights)

    def test_insights_summary_reflects_recorded_data(self, client: TestClient) -> None:
        client.post(
            "/api/v1/wellnessai/data/batch",
            json={
                "data_points": [
                    {"metric": "stress_level", "value": 8.0},
                    {"metric": "sleep_quality", "value": 3.0},
                ]
            },
            headers=_auth("dave"),
        )
        r = client.get("/api/v1/wellnessai/insights/summary", headers=_auth("dave"))
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "dave"
        assert body["data_points"] == 2

    def test_insights_summary_for_a_user_without_data(self, client: TestClient) -> None:
        r = client.get("/api/v1/wellnessai/insights/summary", headers=_auth("empty-user"))
        assert r.status_code == 200
        body = r.json()
        assert body["data_points"] == 0
        assert body["insights"] == [
            "All wellness indicators are within normal range. Keep up your current routine."
        ]

    def test_dashboard_reflects_recorded_data(self, client: TestClient) -> None:
        client.post(
            "/api/v1/wellnessai/data/batch",
            json={
                "data_points": [
                    {"metric": "mood", "value": 6.0},
                    {"metric": "stress", "value": 3.0},
                ]
            },
            headers=_auth("erin"),
        )
        r = client.get("/api/v1/wellnessai/dashboard", headers=_auth("erin"))
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "erin"
        assert body["total_data_points"] == 2
        assert set(body["tracked_metrics"]) == {"mood", "stress"}

    def test_dashboard_for_a_user_without_data(self, client: TestClient) -> None:
        r = client.get("/api/v1/wellnessai/dashboard", headers=_auth("nobody"))
        assert r.status_code == 200
        body = r.json()
        assert body["total_data_points"] == 0
        assert body["tracked_metrics"] == []


class TestUserPathCompatReads:
    """The ``/{path_user_id}/`` variants ignore the path id and read the token subject."""

    def test_dashboard_for_user_returns_the_token_subject(self, client: TestClient) -> None:
        client.post(
            "/api/v1/wellnessai/data/record",
            json={"metric": "mood", "value": 5.0},
            headers=_auth("frank"),
        )
        r = client.get("/api/v1/wellnessai/dashboard/some-other-id", headers=_auth("frank"))
        assert r.status_code == 200
        assert r.json()["user_id"] == "frank"
        assert r.json()["total_data_points"] == 1

    def test_history_for_user_returns_the_token_subject(self, client: TestClient) -> None:
        client.post(
            "/api/v1/wellnessai/data/record",
            json={"metric": "stress", "value": 4.0},
            headers=_auth("frank"),
        )
        r = client.get("/api/v1/wellnessai/data/other-id/history", headers=_auth("frank"))
        assert r.status_code == 200
        assert len(r.json()["history"]) == 1

    def test_insights_summary_for_user_returns_the_token_subject(self, client: TestClient) -> None:
        client.post(
            "/api/v1/wellnessai/data/record",
            json={"metric": "stress_level", "value": 8.0},
            headers=_auth("grace"),
        )
        r = client.get("/api/v1/wellnessai/insights/other-id/summary", headers=_auth("grace"))
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "grace"
        assert body["data_points"] == 1

    def test_patterns_for_user_returns_the_token_subject(self, client: TestClient) -> None:
        client.post(
            "/api/v1/wellnessai/data/record",
            json={"metric": "mood", "value": 6.0},
            headers=_auth("grace"),
        )
        r = client.get("/api/v1/wellnessai/patterns/other-id/mood", headers=_auth("grace"))
        assert r.status_code == 200
        assert r.json()["metric"] == "mood"


class TestModelInfo:
    def test_model_info_descriptor(self, client: TestClient) -> None:
        r = client.get("/api/v1/wellnessai/model/info", headers=_auth("alice"))
        assert r.status_code == 200
        body = r.json()
        assert body["version"] == "1.0.0"
        assert "mood" in body["prediction_types"]
        assert body["risk_levels"] == ["low", "moderate", "high", "critical"]


class TestUnauthenticated:
    def test_routes_require_a_token(self, client: TestClient) -> None:
        assert client.get("/api/v1/wellnessai/dashboard").status_code == 401
        assert (
            client.post(
                "/api/v1/wellnessai/data/record", json={"metric": "mood", "value": 1.0}
            ).status_code
            == 401
        )
