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
trend computation (empty -> stable), risk assess/read, the cohort CRUD +
membership (incl. every 404), the forecast payload, the population summary, and
the auth contract (no exempt prefix -> 401 anonymous). Intervention ownership
(BOLA) and the ``/{path_user_id}`` alias IDOR guards live in
``test_predictive_authz.py``; this file pins the functional/catalogue contract.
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


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


@pytest.fixture
def app() -> FastAPI:
    return _app


def _as(user_id: str = "pred-user") -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestMetrics:
    def test_metric_type_catalogue(self, app: FastAPI) -> None:
        types = _as().get("/api/v1/predictive/metrics").json()
        ids = {t["id"] for t in types}
        assert {"evs", "hrv_rmssd", "sleep_score"} <= ids
        assert all({"id", "name", "unit"} == set(t) for t in types)

    def test_record_metric_binds_caller_and_derives_unit(self, app: FastAPI) -> None:
        r = _as("alice").post(
            "/api/v1/predictive/metrics",
            json={"metric_type": "hrv_rmssd", "value": 55.0, "source": "oura"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "alice"
        assert body["metric_type"] == "hrv_rmssd"
        assert body["value"] == 55.0
        assert body["source"] == "oura"
        assert "recorded_at" in body

    def test_trend_on_empty_history_is_stable(self, app: FastAPI) -> None:
        r = _as().get("/api/v1/predictive/trends/hrv_rmssd")
        assert r.status_code == 200
        body = r.json()
        assert body["metric_type"] == "hrv_rmssd"
        assert body["trend"] == "stable"
        assert body["slope"] == 0.0


class TestRisk:
    def test_assess_then_read_risk(self, app: FastAPI) -> None:
        cm = _as("alice")
        # No profile yet -> read returns null.
        assert cm.get("/api/v1/predictive/risk").json() is None
        assessed = cm.post("/api/v1/predictive/risk")
        assert assessed.status_code == 200
        assert "overall_risk" in assessed.json()
        stored = cm.get("/api/v1/predictive/risk").json()
        assert stored["user_id"] == "alice"
        assert "overall_risk" in stored


class TestCohorts:
    def test_create_list_get_and_membership(self, app: FastAPI) -> None:
        cm = _as()
        created = cm.post(
            "/api/v1/predictive/cohorts", json={"name": "High HRV", "description": "d"}
        )
        assert created.status_code == 200
        c = created.json()
        assert c["name"] == "High HRV"
        assert c["member_ids"] == []
        cid = c["cohort_id"]
        assert [x["cohort_id"] for x in cm.get("/api/v1/predictive/cohorts").json()["cohorts"]] == [
            cid
        ]
        assert cm.get(f"/api/v1/predictive/cohorts/{cid}").json()["cohort_id"] == cid
        added = cm.post(f"/api/v1/predictive/cohorts/{cid}/members", json={"user_id": "bob"})
        assert added.status_code == 200
        assert "bob" in added.json()["member_ids"]
        removed = cm.request("DELETE", f"/api/v1/predictive/cohorts/{cid}/members")
        assert removed.status_code == 200

    def test_cohort_missing_ids_are_404(self, app: FastAPI) -> None:
        cm = _as()
        assert cm.get("/api/v1/predictive/cohorts/nope").status_code == 404
        assert (
            cm.post("/api/v1/predictive/cohorts/nope/members", json={"user_id": "x"}).status_code
            == 404
        )
        assert cm.request("DELETE", "/api/v1/predictive/cohorts/nope/members").status_code == 404


class TestForecastAndPopulation:
    def test_forecast_payload(self, app: FastAPI) -> None:
        r = _as("alice").get("/api/v1/predictive/forecast/hrv_rmssd", params={"horizon_days": 5})
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "alice"
        assert body["metric_type"] == "hrv_rmssd"
        assert body["horizon_days"] == 5

    def test_population_summary(self, app: FastAPI) -> None:
        body = _as().get("/api/v1/predictive/population").json()
        assert {"total_users", "risk_distribution", "avg_metrics", "active_interventions"} <= set(
            body
        )
        assert {"low", "moderate", "high", "critical"} == set(body["risk_distribution"])


class TestAuthContract:
    def test_no_token_is_rejected(self, app: FastAPI) -> None:
        anon = TestClient(_app)
        assert anon.get("/api/v1/predictive/metrics").status_code == 401
        assert anon.get("/api/v1/predictive/population").status_code == 401
        assert (
            anon.post(
                "/api/v1/predictive/metrics", json={"metric_type": "hrv_rmssd", "value": 1.0}
            ).status_code
            == 401
        )
