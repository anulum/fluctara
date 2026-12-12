# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Compatibility User Path Route Tests
"""Focused coverage for legacy CCW Standalone user-path route compatibility."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.analytics.orm_session_analytics import ORMSessionAnalytics
from fluctara.api.v1 import notifications
from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform import user_store_provider as provider
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture
def isolated_notification_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """Create an authenticated client backed by isolated notification storage."""
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    app_db = tmp_path / "app.db"
    auth_db = tmp_path / "auth.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(app_db))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    provider.reset_user_store()
    notifications._inmem = None
    engine_mod.init_db(sqlite_url_for_path(app_db))
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    try:
        yield client
    finally:
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory
        provider.reset_user_store()
        notifications._inmem = None


def test_analytics_goals_are_token_scoped(client: TestClient) -> None:
    # A body user_id is ignored: the goal is created for the bearer-token user,
    # and the token-scoped list (not a cross-user path) reads it back.
    """An analytics goal is created and the goal list is returned."""
    create = client.post(
        "/api/v1/analytics/goals",
        json={
            "user_id": "compat_analytics",
            "goal_type": "sessions",
            "target_value": 12,
            "target_days": 30,
        },
    )
    assert create.status_code == 200

    listed = client.get("/api/v1/analytics/goals")
    assert listed.status_code == 200
    assert "goals" in listed.json()


def test_spaceweather_user_paths_answer_501(client: TestClient) -> None:
    """Per-user space-weather correlations and recommendations are not provided."""
    assert client.get("/api/v1/spaceweather/correlations/compat_sw").status_code == 501
    assert client.get("/api/v1/spaceweather/recommendations/compat_sw").status_code == 501


def test_voiceai_twin_supports_explicit_user_paths(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """The voice twin path alias creates and reads a twin."""
    grant_biometrics("test_user")
    created = client.post(
        "/api/v1/voiceai/twin/compat_twin",
        json={"stress": 0.8, "energy": 0.3, "focus": 0.4},
    )
    assert created.status_code == 200
    assert abs(created.json()["stress_level"] - 0.8) < 0.01

    loaded = client.get("/api/v1/voiceai/twin/compat_twin")
    assert loaded.status_code == 200
    assert abs(loaded.json()["energy_level"] - 0.3) < 0.01
    assert "recommended_protocol" in loaded.json()


def test_education_ignores_explicit_user_path(client: TestClient) -> None:
    # The /{user_id} path segment (and a ?user_id= query on complete) is a
    # frontend-URL convenience only: the completion is recorded under the
    # bearer-token subject and the caller's own progress is served regardless
    # of the id in the path — never the account named there.
    """A lesson completion is recorded under the token, not the query user."""
    completed = client.post(
        "/api/v1/education/lessons/safety_guide/complete",
        params={"user_id": "compat_edu"},  # ignored — recorded under the token
    )
    assert completed.status_code == 200
    assert completed.json()["user_id"] == "test_user"

    progress = client.get("/api/v1/education/progress/compat_edu")
    assert progress.status_code == 200
    body = progress.json()
    assert body["completion_pct"] > 0
    # Every record served belongs to the caller, not the path id.
    assert body["progress"], "caller's own completion should be present"
    assert all(p["user_id"] == "test_user" for p in body["progress"])

    next_lesson = client.get("/api/v1/education/next/compat_edu")
    assert next_lesson.status_code == 200


def test_wellnessai_dashboard_ignores_explicit_user_path(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    # The path segment is ignored; the dashboard always belongs to the caller.
    """The wellness dashboard answers for the token's account."""
    grant_biometrics("test_user")
    response = client.get("/api/v1/wellnessai/dashboard/compat_wellness")
    assert response.status_code == 200
    assert response.json()["user_id"] == "test_user"


def test_billing_tier_supports_explicit_user_path(client: TestClient) -> None:
    """The billing tier path alias answers with the free tier."""
    response = client.get("/api/v1/billing/tier/compat_billing")
    assert response.status_code == 200
    assert response.json()["tier"] == "FREE"


def test_notifications_support_explicit_user_paths(
    isolated_notification_client: TestClient,
) -> None:
    """Notification path aliases count unread notifications and mark them all read."""
    for title in ("One", "Two", "Three"):
        created = isolated_notification_client.post(
            "/api/v1/notifications/send",
            json={
                "template_id": "system_alert",
                "context": {"alert_title": title, "alert_body": "Body"},
                "channels": ["in_app"],
            },
        )
        assert created.status_code == 200, created.text

    unread = isolated_notification_client.get("/api/v1/notifications/compat_notify/unread_count")
    assert unread.status_code == 200
    assert unread.json()["unread"] == 3

    read_all = isolated_notification_client.post("/api/v1/notifications/compat_notify/read_all")
    assert read_all.status_code == 200
    assert read_all.json()["marked_read"] == 3


def test_community_profile_patch_supports_explicit_user_path(client: TestClient) -> None:
    """The community profile path alias updates the token's profile."""
    created = client.post(
        "/api/v1/community/profiles",
        json={"user_id": "ignored_by_native_route", "display_name": "Compat Operator"},
    )
    assert created.status_code == 200

    updated = client.patch(
        "/api/v1/community/profiles/test_user",
        json={"bio": "Updated through explicit user path", "specialties": ["focus"]},
    )
    assert updated.status_code == 200
    assert updated.json()["bio"] == "Updated through explicit user path"
    assert updated.json()["specialties"] == ["focus"]


def test_personalization_aliases_support_explicit_user_paths(client: TestClient) -> None:
    # The /{user_id} alias segment is stripped by the middleware; both writes
    # persist under the bearer-token subject, never the account named in the
    # path, and the token-scoped reads serve them back.
    """Personalisation path aliases update profile and preferences."""
    profile_resp = client.patch(
        "/api/v1/personalization/profile/compat_personal",
        json={"intent": "focus"},
    )
    preferences_resp = client.post(
        "/api/v1/personalization/preferences/compat_personal",
        json={"soundscape": "rain"},
    )

    assert profile_resp.status_code == 200
    assert profile_resp.json()["user_id"] == "test_user"
    assert profile_resp.json()["intent"] == "focus"
    assert preferences_resp.status_code == 200
    assert preferences_resp.json()["user_id"] == "test_user"
    assert preferences_resp.json()["preferences"]["soundscape"] == "rain"
    assert client.get("/api/v1/personalization/profile").json()["intent"] == "focus"


def test_therapy_profile_patch_supports_explicit_user_path(client: TestClient) -> None:
    """The therapy profile path alias updates the framework and goals."""
    updated = client.patch(
        "/api/v1/therapy/profile/test_user",
        json={"preferred_framework": "dbt", "goals": ["sleep"]},
    )
    assert updated.status_code == 200
    assert updated.json()["preferred_framework"] == "dbt"
    assert updated.json()["goals"] == ["sleep"]


def test_analytics_insight_dismiss_supports_explicit_user_path(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The insight dismissal alias passes the token's account and the insight."""
    captured: dict[str, tuple[str, str]] = {}

    def fake_dismiss(_self: object, user_id: str, insight_id: str) -> bool:
        """Record the dismissal arguments and report success."""
        captured["args"] = (user_id, insight_id)
        return True

    monkeypatch.setattr(ORMSessionAnalytics, "dismiss_insight", fake_dismiss)

    response = client.post("/api/v1/analytics/insights/compat_analytics/insight-42/dismiss")
    assert response.status_code == 200
    assert response.json()["dismissed"] is True
    assert captured["args"] == ("test_user", "insight-42")


def test_privacy_withdraw_supports_explicit_user_path(
    client: TestClient,
) -> None:
    """The consent withdrawal alias withdraws a granted purpose."""
    purpose = "PUR-MAIL-OPTIONAL"
    granted = client.post(
        "/api/v1/privacy/consent",
        json={"purpose": purpose, "granted": True},
    )
    assert granted.status_code == 200

    withdrawn = client.post(f"/api/v1/privacy/consent/test_user/withdraw/{purpose}")
    assert withdrawn.status_code == 200
    assert withdrawn.json()["withdrawn"] is True
    current = {row["purpose_id"]: row for row in client.get("/api/v1/privacy/consent").json()}
    assert current[purpose]["granted"] is False
