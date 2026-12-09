# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Notifications Durable Routes
"""Real API/database tests for durable legacy notification lifecycle routes."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import notifications
from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform import user_store_provider as provider
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture
def durable_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Create an authenticated client backed by isolated ORM and auth stores."""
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
    client.headers["Authorization"] = f"Bearer {create_token('durable_user', _AUTH_SECRET)}"
    try:
        yield client
    finally:
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory
        provider.reset_user_store()
        notifications._inmem = None


def test_send_list_unread_and_mark_read_are_durable(durable_client: TestClient) -> None:
    """Core notification lifecycle persists through the ORM database."""
    created = durable_client.post(
        "/api/v1/notifications/send",
        json={
            "template_id": "system_alert",
            "context": {"alert_title": "Hydration", "alert_body": "Drink water"},
            "channels": ["in_app"],
            "category": "wellness",
        },
    )

    assert created.status_code == 200, created.text
    payload = created.json()
    notification_id = payload["notification_id"]
    assert payload["status"] == "delivered"
    assert payload["channels"] == ["in_app"]
    assert payload["title"] == "Hydration"

    notifications._inmem = None
    listed = durable_client.get("/api/v1/notifications")
    assert listed.status_code == 200, listed.text
    stored = listed.json()["notifications"][0]
    assert stored["notification_id"] == notification_id
    assert stored["user_id"] == "durable_user"
    assert stored["template_id"] == "system_alert"
    assert stored["title"] == "Hydration"
    assert stored["body"] == "Drink water"
    assert stored["channels"] == ["in_app"]
    assert stored["priority"] == "urgent"
    assert stored["status"] == "delivered"
    assert stored["category"] == "wellness"
    assert stored["metadata"] == {
        "alert_title": "Hydration",
        "alert_body": "Drink water",
    }
    assert stored["created_at"]
    assert stored["read_at"] is None
    assert stored["dismissed_at"] is None
    assert durable_client.get("/api/v1/notifications/unread_count").json() == {"unread": 1}

    marked = durable_client.post(f"/api/v1/notifications/{notification_id}/read")
    assert marked.status_code == 200
    assert marked.json() == {"read": True}
    assert durable_client.get("/api/v1/notifications/unread_count").json() == {"unread": 0}
    assert (
        durable_client.get("/api/v1/notifications", params={"status": "read"}).json()[
            "notifications"
        ][0]["status"]
        == "read"
    )


def test_read_and_dismiss_are_scoped_to_current_user(durable_client: TestClient) -> None:
    """Users cannot mutate another user's durable notification lifecycle state."""
    created = durable_client.post(
        "/api/v1/notifications/send",
        json={
            "template_id": "system_alert",
            "context": {"alert_title": "Private", "alert_body": "Only durable user"},
            "channels": ["in_app"],
        },
    ).json()

    durable_client.headers["Authorization"] = f"Bearer {create_token('other_user', _AUTH_SECRET)}"

    read = durable_client.post(f"/api/v1/notifications/{created['notification_id']}/read")
    dismissed = durable_client.post(f"/api/v1/notifications/{created['notification_id']}/dismiss")

    assert read.status_code == 404
    assert dismissed.status_code == 404
    assert durable_client.get("/api/v1/notifications/unread_count").json() == {"unread": 0}

    durable_client.headers["Authorization"] = f"Bearer {create_token('durable_user', _AUTH_SECRET)}"
    assert durable_client.get("/api/v1/notifications/unread_count").json() == {"unread": 1}


def test_mark_all_read_persists_for_current_user_only(durable_client: TestClient) -> None:
    """Bulk read updates are scoped to the authenticated user in the database."""
    for title in ("A", "B"):
        response = durable_client.post(
            "/api/v1/notifications/send",
            json={
                "template_id": "system_alert",
                "context": {"alert_title": title, "alert_body": "Body"},
                "channels": ["in_app"],
            },
        )
        assert response.status_code == 200, response.text

    durable_client.headers["Authorization"] = f"Bearer {create_token('other_user', _AUTH_SECRET)}"
    other = durable_client.post(
        "/api/v1/notifications/send",
        json={
            "template_id": "system_alert",
            "context": {"alert_title": "Other", "alert_body": "Body"},
            "channels": ["in_app"],
        },
    )
    assert other.status_code == 200, other.text

    durable_client.headers["Authorization"] = f"Bearer {create_token('durable_user', _AUTH_SECRET)}"
    marked = durable_client.post("/api/v1/notifications/read_all")

    assert marked.status_code == 200
    assert marked.json() == {"marked_read": 2}
    assert durable_client.get("/api/v1/notifications/unread_count").json() == {"unread": 0}

    durable_client.headers["Authorization"] = f"Bearer {create_token('other_user', _AUTH_SECRET)}"
    assert durable_client.get("/api/v1/notifications/unread_count").json() == {"unread": 1}


def test_missing_notification_read_returns_404(durable_client: TestClient) -> None:
    """The durable route preserves the existing not-found contract."""
    response = durable_client.post("/api/v1/notifications/missing/read")

    assert response.status_code == 404
    assert response.json()["detail"] == "Notification not found"


def test_dismiss_and_stats_are_durable(durable_client: TestClient) -> None:
    """Dismissal and stats read the same durable notification state."""
    first = durable_client.post(
        "/api/v1/notifications/send",
        json={
            "template_id": "system_alert",
            "context": {"alert_title": "Dismiss me", "alert_body": "Body"},
            "channels": ["in_app"],
        },
    ).json()
    second = durable_client.post(
        "/api/v1/notifications/send",
        json={
            "template_id": "system_alert",
            "context": {"alert_title": "Read me", "alert_body": "Body"},
            "channels": ["in_app"],
        },
    ).json()

    dismiss = durable_client.post(f"/api/v1/notifications/{first['notification_id']}/dismiss")
    read = durable_client.post(f"/api/v1/notifications/{second['notification_id']}/read")
    assert dismiss.json() == {"dismissed": True}
    assert read.json() == {"read": True}
    notifications._inmem = None

    stats = durable_client.get("/api/v1/notifications/stats").json()
    assert stats == {"total": 2, "unread": 0, "read": 1, "dismissed": 1}
    dismissed = durable_client.get("/api/v1/notifications", params={"status": "dismissed"})
    assert dismissed.json()["notifications"][0]["notification_id"] == first["notification_id"]


def test_notification_preferences_are_durable_and_user_scoped(
    durable_client: TestClient,
) -> None:
    """Legacy notification preferences persist outside the in-memory engine."""
    updated = durable_client.put(
        "/api/v1/notifications/preferences",
        json={
            "enabled_channels": ["in_app", "push"],
            "digest_frequency": "daily",
            "quiet_hours_start": 22,
            "quiet_hours_end": 6,
            "muted_categories": ["marketing", "digest"],
        },
    )

    assert updated.status_code == 200, updated.text
    assert updated.json() == {
        "user_id": "durable_user",
        "enabled_channels": ["in_app", "push"],
        "digest_frequency": "daily",
        "quiet_hours_start": 22,
        "quiet_hours_end": 6,
        "muted_categories": ["marketing", "digest"],
    }

    notifications._inmem = None
    stored = durable_client.get("/api/v1/notifications/preferences")
    assert stored.status_code == 200, stored.text
    assert stored.json()["digest_frequency"] == "daily"
    assert stored.json()["muted_categories"] == ["marketing", "digest"]

    muted = durable_client.post(
        "/api/v1/notifications/send",
        json={
            "template_id": "system_alert",
            "context": {"alert_title": "Muted", "alert_body": "Do not show"},
            "channels": ["in_app", "push"],
            "category": "marketing",
        },
    )
    assert muted.status_code == 200, muted.text
    assert muted.json()["channels"] == []

    durable_client.headers["Authorization"] = f"Bearer {create_token('other_user', _AUTH_SECRET)}"
    other_defaults = durable_client.get("/api/v1/notifications/preferences")
    assert other_defaults.status_code == 200, other_defaults.text
    assert other_defaults.json() == {
        "user_id": "other_user",
        "enabled_channels": ["in_app"],
        "digest_frequency": "realtime",
        "quiet_hours_start": None,
        "quiet_hours_end": None,
        "muted_categories": [],
    }


def test_notification_rules_are_durable_and_user_scoped(
    durable_client: TestClient,
) -> None:
    """Legacy alert rules persist, evaluate once per cooldown, and remain owner-scoped."""
    created = durable_client.post(
        "/api/v1/notifications/rules",
        json={
            "name": "EVS high",
            "conditions": [{"metric": "score", "operator": "gt", "threshold": 10}],
            "template_id": "evs_milestone",
            "channels": ["in_app"],
            "priority": "high",
            "cooldown_seconds": 300,
        },
    )

    assert created.status_code == 200, created.text
    rule = created.json()
    rule_id = rule["rule_id"]
    assert rule["name"] == "EVS high"
    assert rule["conditions"] == [{"metric": "score", "operator": "gt", "threshold": 10.0}]
    assert rule["channels"] == ["in_app"]
    assert rule["last_fired_at"] is None

    notifications._inmem = None
    listed = durable_client.get("/api/v1/notifications/rules")
    assert listed.status_code == 200, listed.text
    assert [item["rule_id"] for item in listed.json()["rules"]] == [rule_id]

    fired = durable_client.post(
        "/api/v1/notifications/rules/evaluate",
        json={"metrics": {"score": 11}},
    )
    assert fired.status_code == 200, fired.text
    fired_payload = fired.json()["fired"]
    assert len(fired_payload) == 1
    assert fired_payload[0]["template_id"] == "evs_milestone"
    assert fired_payload[0]["title"] == "EVS milestone reached"
    assert fired_payload[0]["channels"] == ["in_app"]
    assert fired_payload[0]["category"] == "alert"

    assert durable_client.get("/api/v1/notifications/unread_count").json() == {"unread": 1}
    assert durable_client.post(
        "/api/v1/notifications/rules/evaluate",
        json={"metrics": {"score": 12}},
    ).json() == {"fired": []}

    durable_client.headers["Authorization"] = f"Bearer {create_token('other_user', _AUTH_SECRET)}"
    assert durable_client.get("/api/v1/notifications/rules").json() == {"rules": []}
    assert durable_client.delete(f"/api/v1/notifications/rules/{rule_id}").status_code == 404

    durable_client.headers["Authorization"] = f"Bearer {create_token('durable_user', _AUTH_SECRET)}"
    deleted = durable_client.delete(f"/api/v1/notifications/rules/{rule_id}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}


def test_notification_escalation_policies_are_durable_and_user_scoped(
    durable_client: TestClient,
) -> None:
    """Legacy escalation policies persist and remain scoped to their owner."""
    created = durable_client.post(
        "/api/v1/notifications/escalation",
        json={
            "name": "Duty rotation",
            "stages": [
                {"after_minutes": 5, "channels": ["in_app"]},
                {"after_minutes": 15, "channels": ["push"], "target": "on_call"},
            ],
        },
    )

    assert created.status_code == 200, created.text
    policy = created.json()
    policy_id = policy["policy_id"]
    assert policy["name"] == "Duty rotation"
    assert policy["stages"] == [
        {"after_minutes": 5, "channels": ["in_app"]},
        {"after_minutes": 15, "channels": ["push"], "target": "on_call"},
    ]
    assert policy["created_at"]

    notifications._inmem = None
    listed = durable_client.get("/api/v1/notifications/escalation")
    assert listed.status_code == 200, listed.text
    assert [item["policy_id"] for item in listed.json()["policies"]] == [policy_id]

    durable_client.headers["Authorization"] = f"Bearer {create_token('other_user', _AUTH_SECRET)}"
    assert durable_client.get("/api/v1/notifications/escalation").json() == {"policies": []}


def test_template_is_readable_by_id_and_missing_is_404(durable_client: TestClient) -> None:
    """A legacy notification template is readable by id; an unknown id is 404."""
    listed = durable_client.get("/api/v1/notifications/templates")
    assert listed.status_code == 200, listed.text
    templates = listed.json()["templates"]
    assert templates, listed.text
    tid = templates[0]["template_id"]

    got = durable_client.get(f"/api/v1/notifications/templates/{tid}")
    assert got.status_code == 200, got.text
    assert got.json()["template_id"] == tid

    missing = durable_client.get("/api/v1/notifications/templates/not-a-template")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Template not found"


def test_rule_evaluation_applies_configured_preferences(durable_client: TestClient) -> None:
    """A fired rule honours the user's configured preferences (muted category -> no channels)."""
    # Configuring preferences makes get_configured_preferences non-None, so the
    # evaluate path applies them; muting the 'alert' category (rules fire as alerts)
    # zeroes the delivery channels of the fired notification.
    durable_client.put(
        "/api/v1/notifications/preferences",
        json={"enabled_channels": ["in_app"], "muted_categories": ["alert"]},
    )
    durable_client.post(
        "/api/v1/notifications/rules",
        json={
            "name": "Muted alert",
            "conditions": [{"metric": "score", "operator": "gt", "threshold": 10}],
            "template_id": "evs_milestone",
            "channels": ["in_app"],
        },
    )

    fired = durable_client.post(
        "/api/v1/notifications/rules/evaluate",
        json={"metrics": {"score": 11}},
    )
    assert fired.status_code == 200, fired.text
    payload = fired.json()["fired"]
    assert len(payload) == 1
    assert payload[0]["category"] == "alert"
    # The muted category drops every delivery channel while the rule still fires.
    assert payload[0]["channels"] == []
