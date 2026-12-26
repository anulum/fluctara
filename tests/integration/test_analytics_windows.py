# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Persisted analytics windows
"""Check dashboard ranges through real account-scoped analytics routes."""

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.analytics.orm_session_analytics import ORMSessionAnalytics
from fluctara.analytics.session_analytics import SessionRecord
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.orm.base import Base
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app

pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.fixture
def database(tmp_path: Path) -> Iterator[Session]:
    """Provide actual isolated SQLite or explicitly owned PostgreSQL persistence."""
    url = os.environ.get(
        "FLUCTARA_ANALYTICS_TEST_DB_URL", sqlite_url_for_path(tmp_path / "analytics.db")
    )
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


def serve(db: Session, account: str) -> TestClient:
    """Serve the actual registered application with a real account-scoped SQL session."""
    app = create_app()

    def request_session() -> Iterator[Session]:
        """Bind the production dependency to the fixture's actual SQL session."""
        yield db

    app.dependency_overrides[get_db] = request_session
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(account, get_auth_secret())}"
    return client


def test_dashboard_ranges(database: Session) -> None:
    """Compare both sides of each UTC cutoff, legacy paths and full-history counts."""
    caller, foreign = uuid4().hex, uuid4().hex
    store = ORMSessionAnalytics(db=database)
    now = datetime.now(UTC)

    def record(account: str, stamp: str, complete: bool) -> None:
        """Persist distinct sessions through the same engine as the production recorder."""
        store.record_session(
            SessionRecord(uuid4().hex, account, "focus", stamp, 60 if complete else 120, complete)
        )

    record(foreign, now.isoformat(), True)
    for _ in range(101):
        record(caller, now.isoformat(), True)
    for days in (1, 7, 30, 90, 365):
        cutoff = now - timedelta(days=days)
        record(caller, (cutoff + timedelta(minutes=5)).replace(tzinfo=None).isoformat(), False)
        record(
            caller,
            (cutoff - timedelta(minutes=5)).astimezone(timezone(timedelta(hours=3))).isoformat(),
            True,
        )
    record(caller, "undated", False)
    database.commit()
    with Session(database.get_bind()) as fresh:
        client = serve(fresh, caller)
        base = "/api/v1/analytics"
        aliases = ("/metrics", f"/metrics/{foreign}", f"/users/{foreign}/metrics")
        for name, count in (
            ("today", 102),
            ("week", 104),
            ("month", 106),
            ("quarter", 108),
            ("year", 110),
            ("all", 112),
            ("all_time", 112),
        ):
            complete = 101 + (count - 102) // 2
            minutes = 2 * count - complete
            for path in aliases:
                response = client.get(base + path, params={"time_range": name})
                assert response.status_code == 200, (path, name, response.text)
                body = response.json()
                assert body.get("metrics", body) == {
                    "user_id": caller,
                    "time_range": name,
                    "total_sessions": count,
                    "completed_sessions": complete,
                    "total_duration_min": minutes,
                    "avg_duration_min": round(minutes / count, 1),
                    "completion_rate": round(complete / count, 2),
                }, (path, name)
            chart = client.post(base + "/charts", json={"time_range": name})
            assert chart.status_code == 200
            assert sum(chart.json()["datasets"][0]["data"]) == min(count, 111)
        assert client.get(base + "/metrics").json()["total_sessions"] == 106
        assert client.get("/api/v1/progress/summary").json()["metrics"]["total_sessions"] == 100


def test_invalid_ranges(database: Session) -> None:
    """Reject unknown windows and keep the progress-only limit private."""
    client = serve(database, uuid4().hex)
    for path in (
        "metrics",
        "metrics/other",
        "users/other/metrics",
        "users/other/statistics",
        "users/other/export",
    ):
        for invalid in ("", "recent_records", "forever"):
            result = client.get("/api/v1/analytics/" + path, params={"time_range": invalid})
            assert result.status_code == 422, (path, invalid, result.text)
