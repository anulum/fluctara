# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual progress projection and persisted read semantics
"""Exercise the authenticated progress overview without replacing its stores."""

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from fluctara.analytics.orm_session_analytics import ORMSessionAnalytics
from fluctara.analytics.session_analytics import SessionRecord
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.orm.base import Base
from fluctara.db.orm.shared import GenericStore
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.rewards.listening import Interval
from fluctara.rewards.store import RewardsStore
from fluctara.server import create_app


@pytest.fixture
def database(tmp_path: Path) -> Iterator[Session]:
    """Provide actual isolated SQLite or explicitly owned PostgreSQL persistence."""
    url = os.environ.get(
        "FLUCTARA_PROGRESS_TEST_DB_URL", sqlite_url_for_path(tmp_path / "progress.db")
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


def test_summary_names_the_actual_record_window(client: TestClient) -> None:
    """A bounded record projection must not claim an unimplemented monthly filter."""
    response = client.get("/api/v1/progress/summary")
    assert response.status_code == 200
    result = response.json()
    assert result["metrics"]["time_range"] == "recent_records"
    assert result["schema_version"] == "progress-overview.v1"
    assert result["recorded_session_limit"] == result["goal_limit"] == 100
    assert result["recorded_session_count"] >= result["metrics"]["total_sessions"]
    assert result["session_source"] == "reported_analytics_records"
    assert result["goal_source"] == "reported_goal_progress"


def test_actual_records_window_ownership_and_read_only_lifecycle(database: Session) -> None:
    """All three operations retain server-earned provenance across actual fresh SQL reads."""
    account = uuid4().hex[:16]
    analytics = ORMSessionAnalytics(database)
    now = datetime.now(UTC)
    award = RewardsStore(database).award_listening(
        account,
        receipt_id=uuid4().hex,
        receipt_created_at=now - timedelta(minutes=2),
        intervals=[Interval(now - timedelta(minutes=2), now)],
    )
    assert "first_session" in award["achievements_earned"]
    for index in range(101):
        # The oldest stored record has999 minutes. A100-record window must exclude it,
        # even though every record deliberately names a calendar date in2010.
        analytics.record_session(
            SessionRecord(
                session_id=uuid4().hex[:16],
                user_id=account,
                protocol_type="synthetic-report",
                started_at="2010-01-01T00:00:00+00:00",
                duration_seconds=59940 if index == 0 else 60,
                completed=index != 0,
            )
        )
    goal = analytics.create_goal(account, "Reported practice", 2)
    analytics.update_goal(account, goal["goal_id"], 1)
    before = list(database.scalars(select(GenericStore)))
    original = {(r.id, r.data_json, r.updated_at) for r in before}
    client = serve(database, account)
    summary = client.get("/api/v1/progress/summary?user_id=foreign").json()
    assert summary["user_id"] == account
    assert summary["recorded_session_count"] == 101
    assert summary["metrics"]["total_sessions"] == 100
    assert summary["metrics"]["total_duration_min"] == 100
    assert summary["metrics"]["completed_sessions"] == 100
    assert summary["goals"][0]["current_value"] == 1
    assert not summary["goals"][0]["achieved"]
    achievements = client.get("/api/v1/progress/achievements").json()
    assert [a["id"] for a in achievements["earned"]] == ["first_session"]
    assert any(not a["evaluated"] for a in achievements["available"])
    level = client.get("/api/v1/progress/level").json()
    assert level["xp"] == summary["progress"]["xp"]
    assert level["xp_to_next_level"] > 0
    database.expire_all()
    assert {
        (r.id, r.data_json, r.updated_at) for r in database.scalars(select(GenericStore))
    } == original
    with Session(database.get_bind()) as fresh:
        assert serve(fresh, account).get("/api/v1/progress/summary").json() == summary
        other = serve(fresh, uuid4().hex[:16])
        for endpoint in ("summary", "achievements", "level"):
            response = other.get(f"/api/v1/progress/{endpoint}?user_id={account}")
            assert response.status_code == 200
            assert response.json()["user_id"] != account
        assert other.get("/api/v1/progress/summary").json()["metrics"]["total_sessions"] == 0
        other.headers.clear()
        for endpoint in ("summary", "achievements", "level"):
            assert other.get(f"/api/v1/progress/{endpoint}").status_code == 401
