# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests of the shown session history
"""The list of past sessions follows the window of the plan and deletes nothing."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.analytics.orm_session_analytics import ORMSessionAnalytics
from fluctara.analytics.session_analytics import SessionRecord
from fluctara.api.v1 import sessions
from fluctara.api.v1.analyticscompat.state import _sessions as recorded_by_v3
from fluctara.api.v1.plan_access import within_window
from fluctara.db.engine import get_session
from fluctara.db.sessions import SessionStore
from fluctara.platform.auth import create_token, get_auth_secret
from tests.paid_membership import join_plan, own_billing


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SessionStore]:
    """Keep the sessions of the test in a file of their own."""
    before = sessions._store
    own = SessionStore(tmp_path / "sessions.db")
    sessions.set_store(own)
    try:
        yield own
    finally:
        sessions._store = before
        own.close()


def _aged(store: SessionStore, owner: str, days: int) -> str:
    """Record a session and move it into the past."""
    session = store.create(protocol_id=f"day-{days}", user_id=owner)
    moment = (datetime.now(UTC) - timedelta(days=days)).isoformat()
    with store._locked() as conn:
        conn.execute("UPDATE sessions SET created_at = ? WHERE id = ?", (moment, session.id))
    return session.id


def test_the_list_of_sessions_follows_the_plan(
    app: FastAPI, store: SessionStore, tmp_path: Path
) -> None:
    """Free sees a week, Premium ninety days, Pro everything; no session is lost."""
    owner = uuid.uuid4().hex
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(owner, get_auth_secret())}"
    recent, month, old = (_aged(store, owner, days) for days in (1, 30, 100))

    def shown() -> list[str]:
        return [item["id"] for item in client.get("/api/v1/sessions").json()]

    with own_billing(tmp_path):
        assert shown() == [recent]
        assert client.get(f"/api/v1/sessions/{old}").status_code == 200
        join_plan(owner, "PREMIUM")
        assert shown() == [recent, month]
        join_plan(owner, "PRO")
        assert shown() == [recent, month, old]


def test_an_unknown_plan_shows_the_complete_list(
    app: FastAPI, store: SessionStore, tmp_path: Path
) -> None:
    """An outage at the payment provider does not hide a person's own sessions."""
    owner = uuid.uuid4().hex
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(owner, get_auth_secret())}"
    kept = [_aged(store, owner, days) for days in (1, 100)]
    provider = {
        "POLAR_ACCESS_TOKEN": "local-provider-test",
        "POLAR_API_BASE": "http://127.0.0.1:9",
        "POLAR_PRODUCT_PREMIUM_MONTHLY": "test-premium",
    }
    with own_billing(tmp_path, **provider):
        assert [item["id"] for item in client.get("/api/v1/sessions").json()] == kept


def test_the_lists_of_analytics_sessions_follow_the_same_window(
    app: FastAPI, tmp_path: Path
) -> None:
    """Both interfaces leave out what the plan does not show, and the export keeps it."""
    owner = uuid.uuid4().hex
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(owner, get_auth_secret())}"
    ages = (100, 30, 1)
    moments = {f"day-{age}": datetime.now(UTC) - timedelta(days=age) for age in ages}
    with get_session() as db:
        for name, moment in moments.items():
            ORMSessionAnalytics(db).record_session(
                SessionRecord(
                    session_id=f"{owner}-{name}",
                    user_id=owner,
                    protocol_type=name,
                    started_at=moment.isoformat(),
                    duration_seconds=60,
                    completed=True,
                )
            )
    recorded_by_v3[owner] = [
        {"session_id": name, "protocol_type": name, "started_at": moment.isoformat()}
        for name, moment in moments.items()
    ]

    def shown() -> list[list[str]]:
        """Read the four lists, newest first."""
        return [
            [item["protocol_type"] for item in client.get(path).json()["sessions"]]
            for path in (
                "/api/v1/analytics/history",
                f"/api/v1/analytics/users/{owner}/sessions",
                f"/api/v3/analytics/sessions/history/{owner}?time_range=all_time",
                f"/api/v3/analytics/users/{owner}/sessions?time_range=all_time",
            )
        ]

    try:
        with own_billing(tmp_path):
            assert shown() == [["day-1"]] * 4
            join_plan(owner, "PREMIUM")
            assert shown() == [["day-1", "day-30"]] * 4
            join_plan(owner, "PRO")
            assert shown() == [["day-1", "day-30", "day-100"]] * 4
    finally:
        del recorded_by_v3[owner]


def test_an_entry_without_a_readable_time_stays() -> None:
    """A damaged time does not hide a person's own entry."""
    since = datetime.now(UTC)
    # The last time has no zone, so it cannot be compared with the window.
    entries: list[dict[str, Any]] = [
        {},
        {"started_at": None},
        {"started_at": "soon"},
        {"started_at": "2026-01-01"},
    ]
    old: dict[str, Any] = {"started_at": (since - timedelta(days=1)).isoformat()}
    assert within_window([*entries, old], since) == entries
    assert within_window([old], None) == [old]
