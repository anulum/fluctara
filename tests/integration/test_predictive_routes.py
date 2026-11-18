# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictive Health Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/predictive`` functional surface.

Drives the real ORM-backed predictive-health HTTP surface through ``TestClient``
on an isolated in-memory database (no mocks): the metric-type catalogue, metric
recording bound to the caller (unit derived from the type), per-user metric read,
trend computation (empty -> stable), risk assess/read, the operator cohort surface
and self-service membership (incl. every 404), the forecast payload, the operator
population summary, and the auth contract (no exempt prefix -> 401 anonymous).
Intervention ownership (BOLA), cohort confinement and the ``/{path_user_id}`` alias
IDOR guards live in ``test_predictive_authz.py``; this file pins the
functional/catalogue contract.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.predictive.metrics import METRICS, metric_catalogue
from fluctara.predictive.trends import FORECAST_METHOD, RISK_BASIS
from fluctara.server import _AUTH_SECRET, create_app

OPERATOR = "pred-operator"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    """Yield a session on the isolated in-memory database."""
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Recreate the schema and configure ``OPERATOR`` as the only operator."""
    monkeypatch.setenv(OPERATOR_ENV, OPERATOR)
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


@pytest.fixture
def app() -> FastAPI:
    """Return the application wired to the in-memory database."""
    return _app


def _as(user_id: str = "pred-user") -> TestClient:
    """Return a client signed in as ``user_id``."""
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestMetrics:
    """Metric catalogue, recording and trends."""

    def test_metric_type_catalogue(self, app: FastAPI) -> None:
        """The catalogue is the metric registry with id, name, unit and direction."""
        types = _as().get("/api/v1/predictive/metrics").json()
        assert types == metric_catalogue()
        assert all({"id", "name", "unit", "direction"} == set(t) for t in types)
        assert {"evs_score", "hrv_rmssd", "stress_index", "session_duration"} <= {
            t["id"] for t in types
        }

    @pytest.mark.parametrize("metric_type", ["evs", "hrv", "custom"])
    def test_unregistered_metric_is_refused_everywhere(
        self, app: FastAPI, metric_type: str
    ) -> None:
        """Recording, reading, trends and forecasts refuse an unregistered metric with 422."""
        cm = _as()
        recorded = cm.post(
            "/api/v1/predictive/metrics", json={"metric_type": metric_type, "value": 1.0}
        )
        known = ", ".join(METRICS)
        # The body validator answers in the standard per-field shape.
        assert recorded.status_code == 422
        (problem,) = recorded.json()["detail"]
        assert problem["loc"] == ["body", "metric_type"]
        assert problem["msg"] == f"Value error, Unknown metric type: {metric_type}. Known: {known}"
        for path in (
            f"/api/v1/predictive/metrics/pred-user?metric_type={metric_type}",
            f"/api/v1/predictive/trends/{metric_type}",
            f"/api/v1/predictive/trends/pred-user/{metric_type}",
            f"/api/v1/predictive/forecast/{metric_type}",
            f"/api/v1/predictive/forecast/pred-user/{metric_type}",
        ):
            r = cm.get(path)
            assert (r.status_code, r.json()) == (
                422,
                {"detail": f"Unknown metric type: {metric_type}. Known: {known}"},
            ), path
        assert cm.get("/api/v1/predictive/metrics/pred-user").json()["metrics"] == []

    @pytest.mark.parametrize(
        "path",
        [
            "/api/v1/predictive/metrics/pred-user?limit=0",
            "/api/v1/predictive/metrics/pred-user?limit=1001",
            "/api/v1/predictive/trends/hrv_rmssd?window=1",
            "/api/v1/predictive/trends/hrv_rmssd?window=366",
            "/api/v1/predictive/forecast/hrv_rmssd?horizon_days=0",
            "/api/v1/predictive/forecast/hrv_rmssd?horizon_days=91",
        ],
    )
    def test_query_bounds(self, app: FastAPI, path: str) -> None:
        """Limits, windows and horizons outside their bounds are 422."""
        assert _as().get(path).status_code == 422

    def test_source_label_is_bounded(self, app: FastAPI) -> None:
        """A source label longer than 64 characters is 422."""
        r = _as().post(
            "/api/v1/predictive/metrics",
            json={"metric_type": "hrv_rmssd", "value": 1.0, "source": "s" * 65},
        )
        assert r.status_code == 422

    def test_record_metric_binds_caller_and_derives_unit(self, app: FastAPI) -> None:
        """A recorded metric belongs to the caller and carries its source."""
        r = _as("alice").post(
            "/api/v1/predictive/metrics",
            json={"metric_type": "hrv_rmssd", "value": 55.0, "source": "oura"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "alice"
        assert body["metric_type"] == "hrv_rmssd"
        assert body["value"] == 55.0
        assert body["unit"] == "ms"
        assert body["source"] == "oura"
        assert "recorded_at" in body

    def test_trend_on_empty_history_is_stable(self, app: FastAPI) -> None:
        """Without history the trend is stable with zero slope."""
        r = _as().get("/api/v1/predictive/trends/hrv_rmssd")
        assert r.status_code == 200
        body = r.json()
        assert body["metric_type"] == "hrv_rmssd"
        assert body["trend"] == "stable"
        assert body["slope"] == 0.0
        assert body["direction"] == "higher_is_better"

    def test_rising_stress_is_declining_over_the_api(self, app: FastAPI) -> None:
        """Stress is lower-is-better, so a rise reads as declining."""
        cm = _as("stressed")
        for value in (40.0, 50.0, 60.0):
            cm.post(
                "/api/v1/predictive/metrics", json={"metric_type": "stress_index", "value": value}
            )
        body = cm.get("/api/v1/predictive/trends/stress_index").json()
        assert body["trend"] == "declining"
        assert body["direction"] == "lower_is_better"
        assert body["change_pct"] == 40.0


class TestRisk:
    """Risk assessment and reading."""

    def test_assess_then_read_risk(self, app: FastAPI) -> None:
        """Before an assessment the profile is null; afterwards it is stored."""
        cm = _as("alice")
        assert cm.get("/api/v1/predictive/risk").json() is None
        assessed = cm.post("/api/v1/predictive/risk")
        assert assessed.status_code == 200
        assert "overall_risk" in assessed.json()
        stored = cm.get("/api/v1/predictive/risk").json()
        assert stored["user_id"] == "alice"
        assert "overall_risk" in stored
        assert stored["basis"] == RISK_BASIS
        assert stored["metrics_assessed"] == 0


class TestCohorts:
    """Operator cohort definitions and self-service membership."""

    def test_create_list_get_and_membership(self, app: FastAPI) -> None:
        """An operator defines a cohort; an account enrols and withdraws itself."""
        operator = _as(OPERATOR)
        created = operator.post(
            "/api/v1/predictive/cohorts",
            json={"name": "High HRV", "description": "d", "criteria": {"hrv_rmssd_min": 60}},
        )
        assert created.status_code == 200
        c = created.json()
        assert c["name"] == "High HRV"
        assert c["criteria"] == {"hrv_rmssd_min": 60}
        assert c["member_ids"] == []
        cid = c["cohort_id"]
        listed = operator.get("/api/v1/predictive/cohorts").json()["cohorts"]
        assert [x["cohort_id"] for x in listed] == [cid]

        member = _as("bob")
        added = member.post(f"/api/v1/predictive/cohorts/{cid}/members", json={"user_id": "bob"})
        assert added.status_code == 200
        assert added.json() == {
            "cohort_id": cid,
            "name": "High HRV",
            "description": "d",
            "member_count": 1,
            "is_member": True,
        }
        assert operator.get(f"/api/v1/predictive/cohorts/{cid}").json()["member_ids"] == ["bob"]

        removed = member.request("DELETE", f"/api/v1/predictive/cohorts/{cid}/members")
        assert removed.status_code == 200
        assert removed.json()["member_count"] == 0
        assert removed.json()["is_member"] is False
        assert operator.get(f"/api/v1/predictive/cohorts/{cid}").json()["member_ids"] == []

    def test_enrolling_without_a_body_enrols_the_caller(self, app: FastAPI) -> None:
        """A request without a body, or naming no account, enrols the caller once."""
        cid = (
            _as(OPERATOR).post("/api/v1/predictive/cohorts", json={"name": "c"}).json()["cohort_id"]
        )
        member = _as("carol")
        first = member.post(f"/api/v1/predictive/cohorts/{cid}/members")
        second = member.post(f"/api/v1/predictive/cohorts/{cid}/members", json={})
        assert first.status_code == second.status_code == 200
        assert second.json()["member_count"] == 1
        assert second.json()["is_member"] is True

    def test_withdrawing_when_not_a_member_changes_nothing(self, app: FastAPI) -> None:
        """Withdrawing an account that never enrolled leaves the members as they are."""
        cid = (
            _as(OPERATOR).post("/api/v1/predictive/cohorts", json={"name": "c"}).json()["cohort_id"]
        )
        _as("dave").post(f"/api/v1/predictive/cohorts/{cid}/members")
        r = _as("erin").request("DELETE", f"/api/v1/predictive/cohorts/{cid}/members")
        assert r.status_code == 200
        assert r.json()["member_count"] == 1
        assert r.json()["is_member"] is False

    def test_cohort_missing_ids_are_404(self, app: FastAPI) -> None:
        """Unknown cohort ids are a 404 on every cohort route."""
        assert _as(OPERATOR).get("/api/v1/predictive/cohorts/nope").status_code == 404
        cm = _as()
        assert cm.post("/api/v1/predictive/cohorts/nope/members", json={}).status_code == 404
        assert cm.request("DELETE", "/api/v1/predictive/cohorts/nope/members").status_code == 404

    @pytest.mark.parametrize(
        "body",
        [
            {"name": ""},
            {"name": "n" * 129},
            {"name": "n", "description": "d" * 2001},
            {"name": "n", "criteria": {f"k{i}": i for i in range(65)}},
        ],
    )
    def test_cohort_definition_bounds(self, app: FastAPI, body: dict[str, Any]) -> None:
        """An empty or overlong name, an overlong description or 65 criteria are a 422."""
        assert _as(OPERATOR).post("/api/v1/predictive/cohorts", json=body).status_code == 422

    def test_cohort_definition_at_the_bounds(self, app: FastAPI) -> None:
        """A 128-character name, 2 000-character description and 64 criteria are accepted."""
        body = {
            "name": "n" * 128,
            "description": "d" * 2000,
            "criteria": {f"k{i}": i for i in range(64)},
        }
        assert _as(OPERATOR).post("/api/v1/predictive/cohorts", json=body).status_code == 200


class TestForecastAndPopulation:
    """Forecast payload and the operator population summary."""

    def test_forecast_payload(self, app: FastAPI) -> None:
        """A forecast echoes the caller, metric type and horizon."""
        r = _as("alice").get("/api/v1/predictive/forecast/hrv_rmssd", params={"horizon_days": 5})
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "alice"
        assert body["metric_type"] == "hrv_rmssd"
        assert body["horizon_days"] == 5
        assert body["method"] == FORECAST_METHOD
        assert body["predicted_values"] == []
        assert body["forecast_from"] is None
        assert "confidence" not in body

    def test_population_summary(self, app: FastAPI) -> None:
        """The operator summary counts accounts and the risk distribution."""
        _as("alice").post(
            "/api/v1/predictive/metrics", json={"metric_type": "sleep_score", "value": 50.0}
        )
        body = _as(OPERATOR).get("/api/v1/predictive/population").json()
        assert {"total_users", "risk_distribution", "avg_metrics", "active_interventions"} <= set(
            body
        )
        assert {"low", "moderate", "high", "critical"} == set(body["risk_distribution"])
        assert body["total_users"] == 1
        assert body["avg_metrics"] == {"sleep_score": 50.0}


class TestAuthContract:
    """Unauthenticated requests are refused."""

    def test_no_token_is_rejected(self, app: FastAPI) -> None:
        """Without a token metrics, population and recording are a 401."""
        anon = TestClient(_app)
        assert anon.get("/api/v1/predictive/metrics").status_code == 401
        assert anon.get("/api/v1/predictive/population").status_code == 401
        assert (
            anon.post(
                "/api/v1/predictive/metrics", json={"metric_type": "hrv_rmssd", "value": 1.0}
            ).status_code
            == 401
        )
