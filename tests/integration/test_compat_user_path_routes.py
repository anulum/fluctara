# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Compatibility User Path Route Tests
"""Focused coverage for legacy CCW Standalone user-path route compatibility."""

from __future__ import annotations

from typing import Any


def test_analytics_goals_are_token_scoped(client):
    # A body user_id is ignored: the goal is created for the bearer-token user,
    # and the token-scoped list (not a cross-user path) reads it back.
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


def test_spaceweather_supports_explicit_user_paths(client):
    correlations = client.get("/api/v1/spaceweather/correlations/compat_sw")
    assert correlations.status_code == 200
    assert correlations.json()["user_id"] == "compat_sw"

    recommendations = client.get("/api/v1/spaceweather/recommendations/compat_sw")
    assert recommendations.status_code == 200
    assert recommendations.json()["user_id"] == "compat_sw"


def test_voiceai_twin_supports_explicit_user_paths(client):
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


def test_education_supports_explicit_user_paths(client):
    completed = client.post(
        "/api/v1/education/lessons/safety_guide/complete",
        params={"user_id": "compat_edu"},
    )
    assert completed.status_code == 200

    progress = client.get("/api/v1/education/progress/compat_edu")
    assert progress.status_code == 200
    assert "progress" in progress.json()
    assert "completion_pct" in progress.json()
    assert progress.json()["completion_pct"] > 0

    next_lesson = client.get("/api/v1/education/next/compat_edu")
    assert next_lesson.status_code == 200


def test_wellnessai_dashboard_ignores_explicit_user_path(client):
    # The path segment is ignored; the dashboard always belongs to the caller.
    response = client.get("/api/v1/wellnessai/dashboard/compat_wellness")
    assert response.status_code == 200
    assert response.json()["user_id"] == "test_user"


def test_billing_tier_supports_explicit_user_path(client):
    response = client.get("/api/v1/billing/tier/compat_billing")
    assert response.status_code == 200
    assert response.json()["tier"] == "FREE"


def test_notifications_support_explicit_user_paths(client, monkeypatch):
    import fluctara.api.v1.notifications as notifications_module

    captured: dict[str, tuple[str, ...]] = {}

    class DummyEngine:
        def unread_count(self, user_id: str) -> int:
            captured["unread"] = (user_id,)
            return 3

        def mark_all_read(self, user_id: str) -> int:
            captured["read_all"] = (user_id,)
            return 3

    monkeypatch.setattr(notifications_module, "_inmem", DummyEngine())

    unread = client.get("/api/v1/notifications/compat_notify/unread_count")
    assert unread.status_code == 200
    assert unread.json()["unread"] == 3
    assert captured["unread"] == ("test_user",)

    read_all = client.post("/api/v1/notifications/compat_notify/read_all")
    assert read_all.status_code == 200
    assert read_all.json()["marked_read"] == 3
    assert captured["read_all"] == ("test_user",)


def test_community_profile_patch_supports_explicit_user_path(client):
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


def test_personalization_aliases_support_explicit_user_paths(client, monkeypatch):
    import fluctara.api.v1.personalization as personalization_module

    captured: list[tuple[str, str, dict[str, Any]]] = []

    class DummyEngine:
        def update_profile(self, user_id: str, data: dict[str, Any]) -> None:
            captured.append(("profile", user_id, data))

        def set_preferences(self, user_id: str, data: dict[str, Any]) -> None:
            captured.append(("preferences", user_id, data))

    monkeypatch.setattr(personalization_module, "_get_inmem", lambda: DummyEngine())

    profile_resp = client.patch(
        "/api/v1/personalization/profile/compat_personal",
        json={"intent": "focus"},
    )
    preferences_resp = client.post(
        "/api/v1/personalization/preferences/compat_personal",
        json={"soundscape": "rain"},
    )

    assert profile_resp.status_code == 200
    assert preferences_resp.status_code == 200
    assert ("profile", "test_user", {"intent": "focus"}) in captured
    assert ("preferences", "test_user", {"soundscape": "rain"}) in captured


def test_therapy_profile_patch_supports_explicit_user_path(client):
    updated = client.patch(
        "/api/v1/therapy/profile/test_user",
        json={"preferred_framework": "dbt", "goals": ["sleep"]},
    )
    assert updated.status_code == 200
    assert updated.json()["preferred_framework"] == "dbt"
    assert updated.json()["goals"] == ["sleep"]


def test_analytics_insight_dismiss_supports_explicit_user_path(client, monkeypatch):
    import fluctara.api.v1.analytics as analytics_module

    captured: dict[str, tuple[str, str]] = {}

    def fake_dismiss(_self: object, user_id: str, insight_id: str) -> bool:
        captured["args"] = (user_id, insight_id)
        return True

    monkeypatch.setattr(analytics_module.ORMAnalyticsEngine, "dismiss_insight", fake_dismiss)

    response = client.post("/api/v1/analytics/insights/compat_analytics/insight-42/dismiss")
    assert response.status_code == 200
    assert response.json()["dismissed"] is True
    assert captured["args"] == ("test_user", "insight-42")


def test_privacy_withdraw_supports_explicit_user_path(client, monkeypatch):
    import fluctara.api.v1.privacy as privacy_module

    captured: dict[str, tuple[str, str]] = {}

    def fake_withdraw(_self: object, user_id: str, purpose: str) -> bool:
        captured["args"] = (user_id, purpose)
        return True

    monkeypatch.setattr(privacy_module.ORMPrivacyEngine, "withdraw_consent", fake_withdraw)

    withdrawn = client.post("/api/v1/privacy/consent/test_user/withdraw/marketing")
    assert withdrawn.status_code == 200
    assert withdrawn.json()["withdrawn"] is True
    assert captured["args"] == ("test_user", "marketing")
