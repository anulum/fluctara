# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Analytics Charts Module Tests
"""Integration tests for the analytics charts compatibility router."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.orm.base import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")


def _session_payload(user_id: str = "dash_user") -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    return {
        "user_id": user_id,
        "protocol_type": "instant_calm",
        "duration_seconds": 1200,
        "completed": True,
        "pre_rating": 4,
        "post_rating": 7,
        "biometrics": {"hrv": 55, "resting_hr": 65, "stress": 40},
        "tags": ["chart", "dashboard"],
        "protocol_id": "dash_proto",
        "started_at": now,
    }


def _record_with_readings(client: TestClient, grant: Callable[[str], None]) -> None:
    """Store a session with readings for the account of the client, which has agreed to it."""
    grant("test_user")
    reply = client.post("/api/v1/analytics/sessions/record", json=_session_payload())
    assert reply.status_code == 200, reply.text


def test_generate_chart_data(client: Any, grant_biometrics: Callable[[str], None]) -> None:
    _record_with_readings(client, grant_biometrics)
    resp = client.post(
        "/api/v1/analytics/charts",
        json={
            "user_id": "dash_user",
            "chart_type": "line",
            "metric": "session_count",
            "time_range": "month",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["chart_type"] == "line"
    assert body["datasets"][0]["label"] == "session_count"
    assert len(body["labels"]) >= 1


def test_charts_available(client: Any) -> None:
    resp = client.get("/api/v1/analytics/charts/available")
    assert resp.status_code == 200
    body = resp.json()
    assert "line" in body["chart_types"]
    assert "session_count" in body["metrics"]


def test_user_aliases(client: Any, tmp_path: Path, grant_biometrics: Callable[[str], None]) -> None:
    _record_with_readings(client, grant_biometrics)
    metrics = client.get("/api/v1/analytics/users/dash_user/metrics")
    goals = client.get("/api/v1/analytics/users/dash_user/goals")
    sessions = client.get("/api/v1/analytics/users/dash_user/sessions")
    stats = client.get("/api/v1/analytics/users/dash_user/statistics")
    freq = client.get("/api/v1/analytics/users/dash_user/frequency-distribution")

    assert metrics.status_code == 200
    assert goals.status_code == 200
    assert sessions.status_code == 200
    assert stats.status_code == 200
    assert freq.status_code == 200

    # Each charts/alias request must bind a fresh request-scoped DB session rather
    # than pinning the first request's closed SQLAlchemy session in a module global.
    account = f"iso_{uuid4().hex[:8]}"
    db_a = create_engine(sqlite_url_for_path(tmp_path / "a.db"))
    db_b = create_engine(sqlite_url_for_path(tmp_path / "b.db"))
    Base.metadata.create_all(db_a)
    Base.metadata.create_all(db_b)
    try:

        def _make_client(eng_db: Any) -> TestClient:
            app = create_app()

            def _req_db() -> Iterator[Session]:
                with Session(eng_db) as s:
                    yield s

            app.dependency_overrides[get_db] = _req_db
            c = TestClient(app)
            c.headers["Authorization"] = f"Bearer {create_token(account, _AUTH_SECRET)}"
            return c

        client_a = _make_client(db_a)
        assert (
            client_a.post(
                "/api/v1/analytics/sessions/record",
                json={"protocol_type": "instant_calm", "duration_seconds": 600},
            ).status_code
            == 200
        )
        assert client_a.get(f"/api/v1/analytics/users/{account}/sessions").json()["count"] == 1

        client_b = _make_client(db_b)
        assert client_b.get(f"/api/v1/analytics/users/{account}/sessions").json()["count"] == 0
    finally:
        db_a.dispose()
        db_b.dispose()


def _as(client: Any, user_id: str) -> TestClient:
    c = TestClient(client.app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def test_record_and_charts_use_token_not_body(client: Any) -> None:
    # The session is recorded under the token user, not the body user_id, and
    # the chart query reads the token user's history — a body user_id is ignored.
    alice = _as(client, "alice_charts")
    alice.post(
        "/api/v1/analytics/sessions/record",
        json={"protocol_type": "instant_calm", "duration_seconds": 600, "user_id": "victim"},
    )
    mine = alice.post(
        "/api/v1/analytics/charts",
        json={"metric": "session_count", "time_range": "all", "user_id": "victim"},
    )
    assert mine.status_code == 200
    assert sum(mine.json()["datasets"][0]["data"]) >= 1


def test_chart_time_ranges_include_fresh_sessions(client: Any) -> None:
    # The record route stamps started_at server-side (analytics.py), so route
    # tests cannot plant old timestamps — every window must therefore contain
    # both fresh sessions (a window that excluded "now" would return 0). The
    # old-session EXCLUSION arc is pinned by the direct helper test below with
    # a 40-day-old timestamp.
    # fresh user each run: the ORM store persists across runs
    user = _as(client, f"range_user_{uuid4().hex[:8]}")
    for _ in range(2):
        user.post(
            "/api/v1/analytics/sessions/record",
            json={"protocol_type": "instant_calm", "duration_seconds": 600},
        )
    for time_range in ("today", "week", "month"):
        resp = user.post(
            "/api/v1/analytics/charts",
            json={"metric": "session_count", "time_range": time_range},
        )
        assert resp.status_code == 200
        assert sum(resp.json()["datasets"][0]["data"]) == 2, time_range


def test_chart_duration_and_completion_metrics(client: Any) -> None:
    # Two same-day sessions (600s completed, 1200s not) pin each metric branch.
    # fresh user each run: the ORM store persists across runs
    user = _as(client, f"metric_user_{uuid4().hex[:8]}")
    day = datetime.now(UTC).isoformat()
    for duration, completed in ((600, True), (1200, False)):
        user.post(
            "/api/v1/analytics/sessions/record",
            json={
                "protocol_type": "instant_calm",
                "duration_seconds": duration,
                "completed": completed,
                "started_at": day,
            },
        )
    expected = {"total_duration": 30.0, "avg_duration": 15.0, "completion_rate": 0.5}
    for metric, value in expected.items():
        resp = user.post(
            "/api/v1/analytics/charts",
            json={"metric": metric, "time_range": "all"},
        )
        assert resp.status_code == 200
        assert resp.json()["datasets"][0]["data"] == [value]


def test_filter_and_bucket_helpers_skip_malformed_timestamps() -> None:
    # Arcs unreachable through the route: non-string / unparsable / naive
    # started_at in the filter, and datetime-instance / missing / unparsable
    # started_at plus the defensive unknown-metric 0.0 in the bucketer
    # (pydantic's pattern blocks unknown metrics at the route).
    from fluctara.api.v1 import analyticscharts as mod

    now = datetime.now(UTC)
    naive_recent = now.replace(tzinfo=None).isoformat()
    sessions: list[dict[str, Any]] = [
        {"started_at": None},  # non-string -> skipped
        {"started_at": "not-a-date"},  # ValueError -> skipped
        {"started_at": naive_recent},  # naive -> treated as UTC, kept
        {"started_at": (now - timedelta(days=40)).isoformat()},  # too old -> dropped
    ]
    kept = list(mod._filter_sessions(sessions, "week"))
    assert kept == [{"started_at": naive_recent}]

    chart = mod._chart_from_sessions(
        [
            {"started_at": now, "duration_seconds": 60},  # datetime instance
            {"started_at": "not-a-date"},  # ValueError -> skipped
            {"started_at": None},  # missing -> skipped
        ],
        metric="mystery_metric",
        chart_type="line",
        time_range="all",
    )
    assert chart["labels"] == [now.date().isoformat()]
    assert chart["datasets"][0]["data"] == [0.0]  # defensive unknown-metric arm


def test_alias_insights_and_export(client: Any) -> None:
    user = _as(client, f"alias_user_{uuid4().hex[:8]}")
    user.post(
        "/api/v1/analytics/sessions/record",
        json={"protocol_type": "instant_calm", "duration_seconds": 600},
    )
    insights = user.get("/api/v1/analytics/users/anyone/insights", params={"limit": 5})
    assert insights.status_code == 200
    body = insights.json()
    assert body["user_id"].startswith("alias_user_")
    assert body["count"] == len(body["insights"])

    export = user.get("/api/v1/analytics/users/anyone/export", params={"format": "json"})
    assert export.status_code == 200
    body = export.json()
    assert body["user_id"].startswith("alias_user_")
    assert body["format"] == "json"
    assert {"metrics", "sessions", "goals", "insights"} <= set(body)
    assert len(body["sessions"]) >= 1


def test_user_alias_path_id_is_ignored(client: Any) -> None:
    # bob has no sessions; requesting alice's path must serve bob's own (empty)
    # data, never alice's — the path id is a read-leak that is neutralised.
    alice = _as(client, "alice_leak")
    alice.post(
        "/api/v1/analytics/sessions/record",
        json={"protocol_type": "instant_calm", "duration_seconds": 600},
    )
    bob = _as(client, "bob_leak")
    leaked = bob.get("/api/v1/analytics/users/alice_leak/sessions")
    assert leaked.status_code == 200
    body = leaked.json()
    assert body["user_id"] == "bob_leak"
    assert body["count"] == 0
