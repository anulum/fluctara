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
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.api.v1.privacy import reset_rights_store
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
    """Yield a session on the module's in-memory database."""
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(scope="module", autouse=True)
def _report_consent(client: TestClient, tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Grant each account once on a separate ledger shared by these positive route cases."""
    ledger = tmp_path_factory.mktemp("wellness") / "rights.db"
    with pytest.MonkeyPatch.context() as env:
        env.setenv("FLUCTARA_RIGHTS_DB_PATH", str(ledger))
        try:
            for user in (
                "alice",
                "bob",
                "carol",
                "dave",
                "empty-user",
                "erin",
                "frank",
                "grace",
                "nobody",
            ):
                reply = client.post(
                    "/api/v1/privacy/consent",
                    json={"purpose": "PUR-BIOMETRIC", "granted": True},
                    headers=_auth(user),
                )
                assert reply.status_code == 200
            yield
        finally:
            reset_rights_store()


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return an unauthenticated client on the module database."""
    return TestClient(_app)


@pytest.fixture(autouse=True)
def _reset_engine() -> Iterator[None]:
    # Fresh wellness store per test so per-user data does not leak.
    """Recreate the schema so per-account data does not leak between tests."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _auth(uid: str) -> dict[str, str]:
    """Return the Authorization header of ``uid``."""
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


class TestDataIngestion:
    """Recording values and reading history."""

    def test_record_single_point(self, client: TestClient) -> None:
        """One value is recorded and returned."""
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
        """A batch reports how many values were added and the total."""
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
        """History returns recorded values and filters by metric."""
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
    """Fixed-weight scores and trajectories."""

    def test_default_types_yield_three_predictions(self, client: TestClient) -> None:
        """The default request scores three types."""
        r = client.post("/api/v1/wellnessai/predict", json={}, headers=_auth("alice"))
        assert r.status_code == 200
        preds = r.json()["predictions"]
        assert {p["prediction_type"] for p in preds} == {"mood", "stress", "sleep"}
        for p in preds:
            assert 0.0 <= p["predicted_value"] <= 10.0

    def test_features_shift_the_point_estimate(self, client: TestClient) -> None:
        """Supplied features move the score."""
        r = client.post(
            "/api/v1/wellnessai/predict",
            json={"types": ["mood"], "features": {"sleep_quality": 8.0}},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        pred = r.json()["predictions"][0]
        # baseline 5.0 + mood.sleep_quality weight 0.25 * (8 - 5) = 5.75
        assert pred["predicted_value"] == 5.75

    def test_trajectory_extrapolates_recorded_history(self, client: TestClient) -> None:
        """Recorded values are extrapolated per day; a type without history is listed."""
        client.post(
            "/api/v1/wellnessai/data/batch",
            json={
                "data_points": [
                    {"metric": "mood", "value": v, "timestamp": f"2025-03-0{d}T09:00:00Z"}
                    for d, v in ((1, 3.0), (2, 4.0), (3, 5.0))
                ]
            },
            headers=_auth("alice"),
        )
        r = client.post(
            "/api/v1/wellnessai/predict/trajectory",
            json={"types": ["mood", "focus"], "days_ahead": 3},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        body = r.json()
        assert [step["day"] for step in body["trajectory"]] == [1, 2, 3]
        assert [step["predictions"]["mood"] for step in body["trajectory"]] == [6.0, 7.0, 8.0]
        assert body["insufficient_history"] == ["focus"]

    def test_unknown_prediction_type_is_400(self, client: TestClient) -> None:
        """A type without weights is refused with its name."""
        r = client.post(
            "/api/v1/wellnessai/predict",
            json={"types": ["luck"]},
            headers=_auth("alice"),
        )
        assert (r.status_code, r.json()) == (400, {"detail": "Unknown prediction type: luck"})

    def test_unrelated_key_error_is_a_server_fault(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Only an unknown score type is a 400; another KeyError keeps its text out."""

        def broken(*args: object, **kwargs: object) -> None:
            raise KeyError("internal-lookup-marker")

        monkeypatch.setattr("fluctara.wellnessai.suite.WellnessAI.get_risk", broken)
        faulting = TestClient(client.app, raise_server_exceptions=False)
        r = faulting.post(
            "/api/v1/wellnessai/risk/assess",
            json={"risk_type": "relapse", "indicators": {}},
            headers=_auth("alice"),
        )
        assert r.status_code == 500
        assert "internal-lookup-marker" not in r.text

    def test_prediction_type_catalogue(self, client: TestClient) -> None:
        """Every score type is listed."""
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
    """Fixed-weight risk scores and the crisis refusal."""

    def test_assess_known_risk(self, client: TestClient) -> None:
        """A known risk type is scored."""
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
        """An unknown risk type is 400."""
        r = client.post(
            "/api/v1/wellnessai/risk/assess",
            json={"risk_type": "made_up", "indicators": {}},
            headers=_auth("alice"),
        )
        # The sentence reads plainly, without the quotes a KeyError adds.
        assert (r.status_code, r.json()) == (400, {"detail": "Unknown risk type: made_up"})

    def test_risk_type_catalogue(self, client: TestClient) -> None:
        """Burnout and relapse are scored; crisis risk is listed as not scored."""
        r = client.get("/api/v1/wellnessai/risk/types", headers=_auth("alice"))
        assert r.status_code == 200
        assert set(r.json()["types"]) == {"burnout", "relapse"}
        assert r.json()["not_scored"] == ["crisis"]

    def test_crisis_risk_is_refused_with_contacts(self, client: TestClient) -> None:
        """Crisis risk is refused with 400 and crisis contacts."""
        r = client.post(
            "/api/v1/wellnessai/risk/assess",
            json={"risk_type": "crisis", "indicators": {"distress_level": 9.0}},
            headers=_auth("alice"),
        )
        assert r.status_code == 400
        assert r.json()["detail"]["error"] == "crisis_risk_not_scored"
        assert r.json()["detail"]["crisis_support"]["helplines"]

    def test_monitor_assesses_every_scored_risk(self, client: TestClient) -> None:
        """The monitor returns burnout and relapse, each stating its method."""
        r = client.post(
            "/api/v1/wellnessai/risk/monitor",
            json={"indicators": {"stress_level": 7.0, "distress_level": 6.0}},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        assessments = r.json()["assessments"]
        assert {a["risk_type"] for a in assessments} == {"burnout", "relapse"}
        assert all(a["method"] == "fixed_weight_rule" for a in assessments)


class TestRecommendations:
    """Recommendations and their catalogues."""

    def test_recommendations_returned_for_matching_goals(self, client: TestClient) -> None:
        """Recommendations match the requested goals."""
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
        """Only the zero-duration sleep routine survives a 0-minute budget."""
        r = client.post(
            "/api/v1/wellnessai/recommendations",
            json={"goals": ["sleep"], "available_time": 0},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        recs = r.json()["recommendations"]
        assert [rec["title"] for rec in recs] == ["Sleep Routine"]

    def test_goal_catalogue(self, client: TestClient) -> None:
        """Every goal is listed."""
        r = client.get("/api/v1/wellnessai/recommendations/goals", headers=_auth("alice"))
        assert r.status_code == 200
        assert "burnout" in r.json()["goals"]

    def test_intervention_library(self, client: TestClient) -> None:
        """The intervention library is listed."""
        r = client.get("/api/v1/wellnessai/recommendations/interventions", headers=_auth("alice"))
        assert r.status_code == 200
        ids = {item["id"] for item in r.json()["interventions"]}
        assert {"binaural", "mindfulness", "exercise"} <= ids


class TestTrendsAndPatterns:
    """Trends and weekday patterns."""

    def test_trends_over_recorded_metric(self, client: TestClient) -> None:
        """A trend is reported for a recorded metric."""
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
        """Too few values give no weekly pattern."""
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
    """Insights and the dashboard."""

    def test_daily_insights_flag_elevated_stress(self, client: TestClient) -> None:
        """A high stress rating triggers its suggestion."""
        r = client.post(
            "/api/v1/wellnessai/insights/daily",
            json={"features": {"stress_level": 8.0}},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        insights = r.json()["insights"]
        assert any("mindfulness" in text for text in insights)

    def test_insights_summary_reflects_recorded_data(self, client: TestClient) -> None:
        """The summary uses the latest recorded values."""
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
        """An account without data gets the no-threshold message."""
        r = client.get("/api/v1/wellnessai/insights/summary", headers=_auth("empty-user"))
        assert r.status_code == 200
        body = r.json()
        assert body["data_points"] == 0
        assert body["insights"] == ["None of the values you rated crossed a suggestion threshold."]

    @pytest.mark.parametrize(
        ("path", "payload"),
        [
            ("/data/record", {"metric": "m" * 65, "value": 1.0}),
            ("/data/record", {"metric": "mood", "value": 2_000_000.0}),
            ("/data/batch", {"data_points": [{"metric": "mood", "value": 1, "timestamp": "soon"}]}),
            ("/predict", {"types": ["mood"] * 17}),
            ("/predict/trajectory", {"types": ["mood"], "days_ahead": 31}),
            ("/recommendations", {"goals": ["sleep"], "available_time": -1}),
        ],
    )
    def test_request_bounds(self, client: TestClient, path: str, payload: dict[str, Any]) -> None:
        """Over-long ids, out-of-range values, unparsable times and oversized lists are 422."""
        r = client.post(f"/api/v1/wellnessai{path}", json=payload, headers=_auth("alice"))
        assert r.status_code == 422

    def test_unknown_prediction_type_is_400(self, client: TestClient) -> None:
        """An unknown prediction type is refused."""
        r = client.post(
            "/api/v1/wellnessai/predict", json={"types": ["luck"]}, headers=_auth("alice")
        )
        assert r.status_code == 400

    def test_dashboard_reflects_recorded_data(self, client: TestClient) -> None:
        """The dashboard lists recorded metrics and latest values."""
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
        """An account without data has an empty dashboard."""
        r = client.get("/api/v1/wellnessai/dashboard", headers=_auth("nobody"))
        assert r.status_code == 200
        body = r.json()
        assert body["total_data_points"] == 0
        assert body["tracked_metrics"] == []


class TestUserPathCompatReads:
    """The ``/{path_user_id}/`` variants ignore the path id and read the token subject."""

    def test_dashboard_for_user_returns_the_token_subject(self, client: TestClient) -> None:
        """The path account is ignored for the dashboard."""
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
        """The path account is ignored for history."""
        client.post(
            "/api/v1/wellnessai/data/record",
            json={"metric": "stress", "value": 4.0},
            headers=_auth("frank"),
        )
        r = client.get("/api/v1/wellnessai/data/other-id/history", headers=_auth("frank"))
        assert r.status_code == 200
        assert len(r.json()["history"]) == 1

    def test_insights_summary_for_user_returns_the_token_subject(self, client: TestClient) -> None:
        """The path account is ignored for the insight summary."""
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
        """The path account is ignored for patterns."""
        client.post(
            "/api/v1/wellnessai/data/record",
            json={"metric": "mood", "value": 6.0},
            headers=_auth("grace"),
        )
        r = client.get("/api/v1/wellnessai/patterns/other-id/mood", headers=_auth("grace"))
        assert r.status_code == 200
        assert r.json()["metric"] == "mood"


class TestModelInfo:
    """Model descriptor."""

    def test_model_info_descriptor(self, client: TestClient) -> None:
        """The descriptor lists types, features and levels."""
        r = client.get("/api/v1/wellnessai/model/info", headers=_auth("alice"))
        assert r.status_code == 200
        body = r.json()
        assert body["version"] == "1.0.0"
        assert "mood" in body["prediction_types"]
        assert body["risk_levels"] == ["low", "moderate", "high", "critical"]


class TestUnauthenticated:
    """Authentication."""

    def test_routes_require_a_token(self, client: TestClient) -> None:
        """Every route needs a token."""
        assert client.get("/api/v1/wellnessai/dashboard").status_code == 401
        assert (
            client.post(
                "/api/v1/wellnessai/data/record", json={"metric": "mood", "value": 1.0}
            ).status_code
            == 401
        )
