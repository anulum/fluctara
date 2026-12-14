# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sleep Circadian / Reference Route Contract Tests
"""End-to-end contract tests for the circadian + stage-reference surface of
``/api/v1/sleep``.

The per-user owner confinement of sleep sessions and dream sessions (start/stop/
stage/list, foreign id -> 404) is pinned in
``tests/integration/test_byid_owner_authz.py``. This file pins the residual
caller-scoped circadian surface and the static stage catalogue those leave
uncovered (zero test doubles; the routes run the real ORM sleep store on an isolated
in-memory database): the circadian profile round-trip (null before set; no invented
hormone, light or nap measurements after), the time-of-day recommendation, the sleep
-stage frequency catalogue, and the auth contract (non-exempt prefix -> 401
anonymous).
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

_BASE = "/api/v1/sleep"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    """Yield an isolated in-memory SQLite session for each FastAPI request."""
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    """Reset the in-memory ORM schema before each test case."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


@pytest.fixture
def app() -> FastAPI:
    """Return the shared FastAPI test application with isolated DB overrides."""
    return _app


def _as(user_id: str = "sleep-user") -> TestClient:
    """Build an authenticated TestClient bearing a token for ``user_id``."""
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestStageCatalogue:
    """Contract tests for the static sleep-stage editorial frequency catalogue."""

    def test_stages_reference(self, app: FastAPI) -> None:
        """GET /api/v1/sleep/stages returns non-empty stages with low_hz and high_hz bounds."""
        stages = _as().get(f"{_BASE}/stages").json()["stages"]
        assert stages
        sample = next(iter(stages.values()))
        assert {"low_hz", "high_hz"} == set(sample)


class TestCircadian:
    """Contract tests for caller-scoped circadian profile and hour recommendations."""

    def test_profile_round_trip(self, app: FastAPI) -> None:
        """Circadian profile reads null before creation and persists declared clocks afterwards."""
        cm = _as("alice")
        # No profile yet -> read returns null.
        assert cm.get(f"{_BASE}/circadian").json() is None
        created = cm.post(
            f"{_BASE}/circadian/profile",
            json={"chronotype": "intermediate", "wake_time": "07:00", "sleep_time": "23:00"},
        ).json()
        assert created["user_id"] == "alice"
        assert created["chronotype"] == "intermediate"
        # Declared clocks do not provide measured hormone, light or optimal nap data.
        assert created["optimal_nap_window"] is None
        assert created["melatonin_onset_est"] is None
        assert created["measurement_source"] == "user_report"
        stored = cm.get(f"{_BASE}/circadian").json()
        assert stored["wake_time"] == "07:00"

    def test_recommendation_by_hour(self, app: FastAPI) -> None:
        """Circadian recommendations map midday and small hours to editorial phases."""
        cm = _as("bob")
        # Default hour 12 with a 07:00 wake time -> the midday productivity block.
        midday = cm.get(f"{_BASE}/circadian/recommend").json()
        assert midday["phase"] == "midday"
        assert midday["protocol"] is None
        assert midday["frequency_source"] == "editorial_catalogue"
        assert midday["frequency"] == 14.0
        # A small-hours request folds into the deep-sleep delta protocol.
        night = cm.get(f"{_BASE}/circadian/recommend", params={"hour": 2}).json()
        assert night["phase"] == "night"
        assert night["protocol"] is None


class TestAuthContract:
    """Authentication enforcement checks for the /api/v1/sleep surface."""

    def test_surface_requires_authentication(self) -> None:
        """Anonymous requests to stage and circadian endpoints fail with 401."""
        anon = TestClient(_app)
        assert anon.get(f"{_BASE}/stages").status_code == 401
        assert anon.get(f"{_BASE}/circadian").status_code == 401
        assert (
            anon.post(f"{_BASE}/circadian/profile", json={"chronotype": "intermediate"}).status_code
            == 401
        )
