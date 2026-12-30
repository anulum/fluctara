# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Notifications Durable Routes
"""Real API/database tests for durable legacy notification lifecycle routes."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from fluctara.api.v1 import notifications
from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base
from fluctara.platform import user_store_provider as provider
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET


@pytest.fixture
def durable_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, app: FastAPI
) -> Iterator[TestClient]:
    """Create an authenticated client backed by isolated ORM and auth stores."""
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    app_db = tmp_path / "app.db"
    auth_db = tmp_path / "auth.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(app_db))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    provider.reset_user_store()
    notifications._inmem = None
    engine = create_engine(sqlite_url_for_path(app_db), connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(connection: Any, _: object) -> None:
        """Enforce the same account references as the service database."""
        connection.execute("PRAGMA foreign_keys=ON")

    try:
        # Without an explicit transaction SQLite commits each table and index separately.
        with engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA journal_mode=WAL")
            connection.exec_driver_sql("BEGIN")
            Base.metadata.create_all(connection)
        engine_mod._engine = engine
        engine_mod._SessionLocal = sessionmaker(
            bind=engine, autoflush=False, expire_on_commit=False
        )
        client = TestClient(app)
        client.headers["Authorization"] = f"Bearer {create_token('durable_user', _AUTH_SECRET)}"
        yield client
    finally:
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory
        engine.dispose()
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


def test_one_evaluation_keeps_each_matching_rule_once(durable_client: TestClient) -> None:
    """Two matching rules share the inbox and respect its preferences and their cooldowns."""
    root = "/api/v1/notifications"
    configured = durable_client.put(f"{root}/preferences", json={"enabled_channels": ["push"]})
    assert configured.status_code == 200, configured.text
    for priority, channel in (("high", "in_app"), ("urgent", "push")):
        response = durable_client.post(
            f"{root}/rules",
            json={
                "name": f"Score alert by {channel}",
                "conditions": [{"metric": "score", "operator": "gte", "threshold": 10}],
                "template_id": "evs_milestone",
                "priority": priority,
                "cooldown_seconds": 86400,
                "channels": [channel],
            },
        )
        assert response.status_code == 200, response.text

    metrics = {"metrics": {"score": 11}}
    fired = durable_client.post(f"{root}/rules/evaluate", json=metrics).json()["fired"]
    assert [(row["priority"], row["channels"]) for row in fired] == [
        ("high", []),
        ("urgent", ["push"]),
    ]
    assert [row["channel"] for row in fired] == ["in_app", "push"]
    assert durable_client.post(f"{root}/rules/evaluate", json=metrics).json() == {"fired": []}
    assert notifications.erase_user_data("durable_user") == 0
    inbox = durable_client.get(root).json()["notifications"]
    assert len(inbox) == 2
    assert {row["notification_id"] for row in inbox} == {row["notification_id"] for row in fired}


def test_bulk_read_preserves_legacy_reads_and_dismissals(durable_client: TestClient) -> None:
    """A migration default must not overwrite earlier reads or their timestamps."""
    root = "/api/v1/notifications"
    ids = [
        durable_client.post(
            f"{root}/send",
            json={
                "template_id": "system_alert",
                "context": {"alert_title": title, "alert_body": "Body"},
            },
        ).json()["id"]
        for title in ("read", "dismissed", "new", "blank")
    ]
    assert durable_client.post(f"{root}/{ids[0]}/read").status_code == 200
    assert durable_client.post(f"{root}/{ids[1]}/read").status_code == 200
    assert durable_client.post(f"{root}/{ids[1]}/dismiss").status_code == 200
    with engine_mod.get_engine().begin() as connection:
        connection.execute(
            text("UPDATE notifications SET status='delivered' WHERE id=:id"), {"id": ids[0]}
        )
        connection.execute(text("UPDATE notifications SET status='' WHERE id=:id"), {"id": ids[3]})

    def inbox(status: str) -> dict[str, dict[str, Any]]:
        """Index one response by ID independently of the creation order."""
        result = durable_client.get(root, params={"status": status})
        assert result.status_code == 200
        return {item["id"]: item for item in result.json()["notifications"]}

    assert set(inbox("unread")) == set(inbox("delivered")) == set(ids[2:])
    assert durable_client.get(f"{root}/unread_count").json() == {"unread": 2}
    assert durable_client.get(f"{root}/stats").json() == {
        "total": 4,
        "unread": 2,
        "read": 1,
        "dismissed": 1,
    }
    reads = inbox("read")
    assert set(reads) == {ids[0]}
    assert reads[ids[0]]["status"] == "read"
    assert reads[ids[0]]["read_at"]
    assert set(inbox("dismissed")) == {ids[1]}

    statements: list[tuple[str, bool]] = []

    def record_sql(
        _conn: Any, _cursor: Any, statement: str, _params: Any, _context: Any, many: bool
    ) -> None:
        """Record inbox traffic without retaining message contents."""
        if "notifications" in statement.lower() and statement.startswith(("SELECT", "UPDATE")):
            statements.append((statement.split()[0], many))

    engine = engine_mod.get_engine()
    event.listen(engine, "before_cursor_execute", record_sql)
    try:
        assert durable_client.post(f"{root}/read_all").json() == {"marked_read": 2}
    finally:
        event.remove(engine, "before_cursor_execute", record_sql)
    assert statements == [("UPDATE", False)]
    assert durable_client.post(f"{root}/read_all").json() == {"marked_read": 0}
    assert durable_client.get(f"{root}/stats").json() == {
        "total": 4,
        "unread": 0,
        "read": 3,
        "dismissed": 1,
    }
    after = inbox("read")
    assert after[ids[0]] == reads[ids[0]]
    assert after[ids[2]]["read_at"] == after[ids[3]]["read_at"]
    assert set(inbox("dismissed")) == {ids[1]}


def test_invalid_rule_never_reaches_the_inbox(durable_client: TestClient) -> None:
    """Reject malformed conditions and metrics before recording a rule or cooldown."""
    root = "/api/v1/notifications/rules"
    valid = {"metric": "score", "operator": "neq", "threshold": 10}
    rule = {"name": "Different score", "template_id": "evs_milestone", "conditions": [valid]}
    for condition in (
        {},
        {**valid, "operator": "unknown"},
        {**valid, "threshold": "NaN"},
        {**valid, "threshold": False},
        {**valid, "metric": ""},
    ):
        response = durable_client.post(root, json={**rule, "conditions": [condition]})
        assert response.status_code == 422
    for cooldown in (-1, 2**31):
        assert (
            durable_client.post(root, json={**rule, "cooldown_seconds": cooldown}).status_code
            == 422
        )
    assert durable_client.get(root).json() == {"rules": []}
    assert durable_client.post(root, json=rule).status_code == 200
    evaluate = f"{root}/evaluate"
    assert durable_client.post(evaluate, json={"metrics": {"score": "Infinity"}}).status_code == 422
    assert durable_client.post(evaluate, json={"metrics": {"score": 10}}).json() == {"fired": []}
    result = durable_client.post(evaluate, json={"metrics": {"score": 11}})
    assert result.json()["fired"][0]["body"] == "Congratulations! Your EVS score hit 11.0."


def test_notification_cleanup_with_and_without_a_live_centre(durable_client: TestClient) -> None:
    """Repeated sends populate only the database, even with an active template catalogue."""
    root = "/api/v1/notifications"
    with engine_mod.get_session() as db:
        assert notifications.forget_biometric_notifications("durable_user", db) == 0
    assert notifications.erase_user_data("durable_user") == 0
    denied = durable_client.post(
        f"{root}/send", json={"template_id": "system_alert", "channels": ["email"]}
    )
    assert denied.status_code == 400
    assert denied.json()["detail"]["code"] == "legacy_notification_email_disabled"
    received: set[str] = set()
    for index in range(24):
        payload = {"template_id": "device_disconnect", "context": {"device_name": f"Pad {index}"}}
        result = durable_client.post(f"{root}/send", json=payload)
        assert result.status_code == 200, result.text
        received.add(result.json()["notification_id"])
    assert len(received) == 24
    assert notifications.erase_user_data("durable_user") == 0
    inbox = durable_client.get(root).json()["notifications"]
    assert len(inbox) == 24
    assert {item["notification_id"] for item in inbox} == received
    assert durable_client.get(f"{root}/unread_count").json() == {"unread": 24}


def test_notification_withdrawal_clears_only_biometric_copies(
    durable_client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Withdrawal removes two database records, preserving the ordinary message."""
    root = "/api/v1/notifications"
    payload = {"template_id": "system_alert", "context": {"nested": [{"pulse": 60}]}}
    assert durable_client.post(f"{root}/send", json=payload).status_code == 403
    grant_biometrics("durable_user")
    assert durable_client.post(f"{root}/send", json=payload).status_code == 200
    rule = {
        "name": "Reading",
        "conditions": [{"metric": "heart_rate", "operator": "gte", "threshold": 60}],
        "template_id": "system_alert",
    }
    assert durable_client.post(f"{root}/rules", json=rule).status_code == 200
    result = durable_client.post(f"{root}/rules/evaluate", json={"metrics": {"heart_rate": 65}})
    assert result.json()["fired"][0]["metadata"] == {"heart_rate": 65}
    plain = durable_client.post(
        f"{root}/send", json={"template_id": "device_disconnect", "context": {"device_name": "Pad"}}
    )
    assert plain.status_code == 200
    with engine_mod.get_session() as db:
        assert notifications.forget_biometric_notifications("durable_user", db) == 2
        assert notifications.forget_biometric_notifications("durable_user", db) == 0
    assert notifications.erase_user_data("durable_user") == 0
    assert durable_client.get(root).json()["notifications"] == [plain.json()]
