# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WellnessAI Persistence Round-Trip Tests
"""Restart-survival round-trip for the ORM-backed ``/api/v1/wellnessai`` surface.

The point of Tier 4.1 wiring: wellness metrics written through the HTTP routes
must land in the ORM ``GenericStore`` (engine ``"wellnessai"``, a single
``timeseries`` entity per user) and be served back by a *different*
``WellnessAI`` suite instance on a *different* session bound to the same
database — the situation after a process restart. The former module-global
in-memory suite lost everything. Also pins that a batch preserves append order
across the round-trip (the dashboard/history reads depend on it) and that one
user's series is stored under its own owner-keyed entity.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.wellnessai.suite import WellnessAI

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
def _report_consent(grant_biometrics: Callable[[str], None]) -> None:
    """Exercise the wellness contract with real choices for the test accounts."""
    for account in ("alice-w", "bob-w"):
        grant_biometrics(account)


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(user_id: str) -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestRestartSurvival:
    def test_recorded_metric_is_served_by_a_fresh_suite(self) -> None:
        alice = _as("alice-w")
        recorded = alice.post(
            "/api/v1/wellnessai/data/record", json={"metric": "mood", "value": 7.0}
        )
        assert recorded.status_code == 200

        # "Restart": a brand-new suite on a brand-new session, same database.
        with _TestSession() as fresh_db:
            history = WellnessAI(db=fresh_db).get_history("alice-w")
        assert len(history) == 1
        assert history[0]["metric"] == "mood"
        assert history[0]["value"] == 7.0

    def test_batch_preserves_append_order_across_the_round_trip(self) -> None:
        alice = _as("alice-w")
        posted = alice.post(
            "/api/v1/wellnessai/data/batch",
            json={
                "data_points": [
                    {"metric": "mood", "value": 1.0, "timestamp": "2025-01-01T00:00:00+00:00"},
                    {"metric": "mood", "value": 2.0, "timestamp": "2025-01-05T00:00:00+00:00"},
                    {"metric": "mood", "value": 3.0, "timestamp": "2025-01-09T00:00:00+00:00"},
                ]
            },
        )
        assert posted.json() == {"added": 3, "total": 3}

        with _TestSession() as fresh_db:
            revived = WellnessAI(db=fresh_db)
            history = revived.get_history("alice-w")
            dashboard = revived.get_dashboard("alice-w")
        assert [p["value"] for p in history] == [1.0, 2.0, 3.0]
        # data_span_days uses the first and last points — order must survive.
        assert dashboard["total_data_points"] == 3
        assert dashboard["latest_values"]["mood"] == 3.0
        assert dashboard["data_span_days"] == 8

    def test_dashboard_over_http_reflects_the_persisted_series(self) -> None:
        alice = _as("alice-w")
        alice.post("/api/v1/wellnessai/data/record", json={"metric": "stress", "value": 4.0})
        alice.post("/api/v1/wellnessai/data/record", json={"metric": "sleep", "value": 8.0})
        dash = alice.get("/api/v1/wellnessai/dashboard").json()
        assert dash["total_data_points"] == 2
        assert set(dash["tracked_metrics"]) == {"stress", "sleep"}

    def test_series_is_stored_under_an_owner_keyed_entity(self) -> None:
        alice = _as("alice-w")
        alice.post("/api/v1/wellnessai/data/record", json={"metric": "mood", "value": 5.0})

        with _TestSession() as db:
            row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "wellnessai",
                    GenericStore.entity_type == "timeseries",
                )
                .one()
            )
            assert row.entity_id == "alice-w"
            assert row.user_id == "alice-w"

    def test_two_users_series_do_not_mix(self) -> None:
        _as("alice-w").post("/api/v1/wellnessai/data/record", json={"metric": "mood", "value": 1.0})
        _as("bob-w").post("/api/v1/wellnessai/data/record", json={"metric": "mood", "value": 2.0})

        with _TestSession() as fresh_db:
            suite = WellnessAI(db=fresh_db)
            assert [p["value"] for p in suite.get_history("alice-w")] == [1.0]
            assert [p["value"] for p in suite.get_history("bob-w")] == [2.0]
