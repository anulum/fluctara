# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Notification & Alerting Compat Routes Tests
"""Integration tests for the 23 /api/v3/notifications/* compat routes."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.notificationscompat as notif_module
from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform import user_store_provider as provider
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    # A distinct authenticated caller backed by the current isolated test DB.
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    app_db = tmp_path / "app.db"
    auth_db = tmp_path / "auth.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(app_db))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    # Templates and escalation policies are tenant-global operator configuration.
    monkeypatch.setenv(OPERATOR_ENV, _OPERATOR)
    provider.reset_user_store()
    engine_mod.init_db(sqlite_url_for_path(app_db))
    notif_module._templates.clear()
    notif_module._notifications.clear()
    notif_module._rules.clear()
    notif_module._escalations.clear()
    notif_module._user_prefs.clear()
    try:
        yield
    finally:
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory
        provider.reset_user_store()
        notif_module._templates.clear()
        notif_module._notifications.clear()
        notif_module._rules.clear()
        notif_module._escalations.clear()
        notif_module._user_prefs.clear()


_OPERATOR = "notify-operator"


def _create_template(client: TestClient, name: str = "welcome") -> str:
    """Create a template as the operator; ``client`` is the account that later uses it."""
    del client
    r = _as(_OPERATOR).post(
        "/api/v3/notifications/templates",
        json={
            "name": name,
            "subject": "Welcome",
            "body": "Hello {{name}}",
            "channels": ["in_app", "email"],
            "priority": "normal",
            "variables": ["name"],
        },
    )
    assert r.status_code == 200, r.text
    tid: str = r.json()["id"]
    return tid


def _send(client: TestClient, _label: str = "alice") -> str:
    # The recipient is the caller's token; _label only documents intent.
    r = client.post(
        "/api/v3/notifications/send",
        json={
            "title": "Hi",
            "body": "Test",
            "channel": "in_app",
        },
    )
    assert r.status_code == 200, r.text
    nid: str = r.json()["id"]
    return nid


class TestStatus:
    def test_status_is_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Template, notification, rule and escalation totals span every account."""
        assert client.get("/api/v3/notifications/status").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "notify-operator")
        body = _as("notify-operator").get("/api/v3/notifications/status").json()
        assert body["status"] == "healthy"
        assert body["engine"] == "Notification & Alerting"
        assert "in_app" in body["channels"]
        assert body["total_templates"] == 0


class TestTemplates:
    def test_create_template(self, client: TestClient) -> None:
        r = _as(_OPERATOR).post(
            "/api/v3/notifications/templates",
            json={
                "name": "welcome",
                "subject": "Welcome",
                "body": "Hello {{name}}",
                "channels": ["in_app", "email"],
                "priority": "high",
                "variables": ["name"],
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "welcome"
        assert body["channels"] == ["in_app", "email"]
        assert body["priority"] == "high"
        assert body["variables"] == ["name"]

    def test_create_template_invalid_channel(self, client: TestClient) -> None:
        r = _as(_OPERATOR).post(
            "/api/v3/notifications/templates",
            json={
                "name": "x",
                "subject": "x",
                "body": "x",
                "channels": ["telepathy"],
            },
        )
        assert r.status_code == 400

    def test_create_template_invalid_priority(self, client: TestClient) -> None:
        r = _as(_OPERATOR).post(
            "/api/v3/notifications/templates",
            json={
                "name": "x",
                "subject": "x",
                "body": "x",
                "priority": "panic",
            },
        )
        assert r.status_code == 400

    def test_create_template_empty_name(self, client: TestClient) -> None:
        r = _as(_OPERATOR).post(
            "/api/v3/notifications/templates",
            json={"name": "", "subject": "x", "body": "x"},
        )
        assert r.status_code == 422

    def test_list_templates(self, client: TestClient) -> None:
        _create_template(client, "a")
        _create_template(client, "b")
        body = client.get("/api/v3/notifications/templates").json()
        assert len(body["templates"]) == 2

    def test_get_template(self, client: TestClient) -> None:
        tid = _create_template(client)
        body = client.get(f"/api/v3/notifications/templates/{tid}").json()
        assert body["id"] == tid

    def test_get_template_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/notifications/templates/nope")
        assert r.status_code == 404


class TestSend:
    def test_send_notification(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/notifications/send",
            json={
                "user_id": "alice",
                "title": "Hi",
                "body": "Welcome",
                "channel": "in_app",
                "priority": "high",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "delivered"
        assert body["channel"] == "in_app"
        assert body["priority"] == "high"

    def test_send_invalid_channel(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/notifications/send",
            json={
                "user_id": "alice",
                "title": "x",
                "body": "x",
                "channel": "telepathy",
            },
        )
        assert r.status_code == 400

    def test_send_empty_title(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/notifications/send",
            json={"user_id": "alice", "title": "", "body": "x"},
        )
        assert r.status_code == 422

    def test_send_from_template(self, client: TestClient) -> None:
        tid = _create_template(client)
        r = client.post(
            "/api/v3/notifications/send-template",
            json={
                "user_id": "alice",
                "template_id": tid,
                "variables": {"name": "Alice"},
            },
        )
        assert r.status_code == 200
        body = r.json()
        # Two channels in the template → two notifications
        assert len(body["notifications"]) == 2
        assert all("Alice" in n["body"] for n in body["notifications"])

    def test_send_from_template_override_channel(self, client: TestClient) -> None:
        tid = _create_template(client)
        body = client.post(
            "/api/v3/notifications/send-template",
            json={
                "user_id": "alice",
                "template_id": tid,
                "variables": {"name": "Alice"},
                "channel_override": "push",
            },
        ).json()
        assert len(body["notifications"]) == 1
        assert body["notifications"][0]["channel"] == "push"

    def test_send_from_template_unknown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/notifications/send-template",
            json={"user_id": "alice", "template_id": "nope"},
        )
        assert r.status_code == 404

    def test_send_from_template_invalid_override(self, client: TestClient) -> None:
        tid = _create_template(client)
        r = client.post(
            "/api/v3/notifications/send-template",
            json={
                "user_id": "alice",
                "template_id": tid,
                "channel_override": "telepathy",
            },
        )
        assert r.status_code == 400


class TestUserListing:
    def test_get_user_notifications_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/notifications/user/alice").json()
        assert body["notifications"] == []

    def test_get_user_notifications(self, client: TestClient) -> None:
        _send(client)
        _send(client)
        _send(_as("bob"))  # a different recipient — must not appear in alice's inbox
        # The path id is ignored; the route serves the token user's own inbox.
        body = client.get("/api/v3/notifications/user/alice").json()
        assert len(body["notifications"]) == 2

    def test_get_user_notifications_survives_in_memory_reset(self, client: TestClient) -> None:
        nid = _send(client)
        notif_module._notifications.clear()

        body = client.get("/api/v3/notifications/user/alice").json()

        assert [item["id"] for item in body["notifications"]] == [nid]

    def test_get_user_notifications_filter_status(self, client: TestClient) -> None:
        nid = _send(client, "alice")
        client.post(f"/api/v3/notifications/{nid}/read")
        body = client.get("/api/v3/notifications/user/alice", params={"status": "read"}).json()
        assert len(body["notifications"]) == 1

    def test_get_user_notifications_invalid_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/notifications/user/alice", params={"status": "ghost"})
        assert r.status_code == 400

    def test_unread_count(self, client: TestClient) -> None:
        _send(client, "alice")
        _send(client, "alice")
        body = client.get("/api/v3/notifications/user/alice/unread-count").json()
        assert body["unread"] == 2

    def test_user_stats(self, client: TestClient) -> None:
        _send(client, "alice")
        nid = _send(client, "alice")
        client.post(f"/api/v3/notifications/{nid}/read")
        body = client.get("/api/v3/notifications/user/alice/stats").json()
        assert body["total"] == 2
        assert body["by_status"]["delivered"] == 1
        assert body["by_status"]["read"] == 1
        assert body["by_channel"]["in_app"] == 2

    def test_get_digest(self, client: TestClient) -> None:
        _send(client, "alice")
        nid = _send(client, "alice")
        client.post(f"/api/v3/notifications/{nid}/dismiss")
        body = client.get("/api/v3/notifications/user/alice/digest").json()
        # Dismissed excluded
        assert len(body["notifications"]) == 1


class TestActions:
    def test_mark_read(self, client: TestClient) -> None:
        nid = _send(client)
        r = client.post(f"/api/v3/notifications/{nid}/read")
        assert r.status_code == 200
        body = client.get("/api/v3/notifications/user/alice", params={"status": "read"}).json()
        assert [item["id"] for item in body["notifications"]] == [nid]

    def test_mark_read_rejects_other_authenticated_user(self, client: TestClient) -> None:
        nid = _send(client)

        r = _as("bob").post(f"/api/v3/notifications/{nid}/read")
        stats = client.get("/api/v3/notifications/user/alice/stats").json()

        assert r.status_code == 400
        assert stats["by_status"] == {"delivered": 1}

    def test_mark_read_dismissed(self, client: TestClient) -> None:
        nid = _send(client)
        client.post(f"/api/v3/notifications/{nid}/dismiss")
        r = client.post(f"/api/v3/notifications/{nid}/read")
        assert r.status_code == 400

    def test_mark_read_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/notifications/nope/read")
        assert r.status_code == 400

    def test_mark_all_read(self, client: TestClient) -> None:
        _send(client)
        _send(client)
        _send(_as("bob"))  # another recipient — untouched by alice's read-all
        body = client.post("/api/v3/notifications/user/alice/read-all").json()
        assert body["marked"] == 2

    def test_mark_all_read_skips_dismissed(self, client: TestClient) -> None:
        nid = _send(client, "alice")
        client.post(f"/api/v3/notifications/{nid}/dismiss")
        _send(client, "alice")
        body = client.post("/api/v3/notifications/user/alice/read-all").json()
        assert body["marked"] == 1

    def test_dismiss(self, client: TestClient) -> None:
        nid = _send(client)
        r = client.post(f"/api/v3/notifications/{nid}/dismiss")
        assert r.status_code == 200

    def test_dismiss_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/notifications/nope/dismiss")
        assert r.status_code == 404


class TestAlertRules:
    def _create_rule(self, client: TestClient, **overrides: object) -> str:
        # The rule owner is the caller's token; owner_id in the body is ignored.
        body: dict[str, object] = {
            "name": "High HRV",
            "conditions": [{"metric": "load", "operator": "gt", "threshold": 80}],
            "channels": ["in_app"],
            "priority": "high",
            "cooldown_minutes": 0,
        }
        body.update(overrides)
        r = client.post("/api/v3/notifications/rules", json=body)
        assert r.status_code == 200, r.text
        rid: str = r.json()["id"]
        return rid

    def test_create_rule(self, client: TestClient) -> None:
        rid = self._create_rule(client)
        rule = client.get(f"/api/v3/notifications/rules/{rid}").json()
        assert rule["name"] == "High HRV"
        assert rule["status"] == "active"
        assert rule["conditions"][0]["operator"] == "gt"

    def test_create_rule_invalid_operator(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/notifications/rules",
            json={
                "name": "x",
                "owner_id": "u",
                "conditions": [{"metric": "x", "operator": "approx", "threshold": 1}],
            },
        )
        assert r.status_code == 400

    def test_create_rule_missing_metric(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/notifications/rules",
            json={
                "name": "x",
                "owner_id": "u",
                "conditions": [{"metric": "", "operator": "gt", "threshold": 1}],
            },
        )
        assert r.status_code == 400

    def test_create_rule_non_numeric_threshold(self, client: TestClient) -> None:
        for bad_threshold in (True, False, "high"):
            r = client.post(
                "/api/v3/notifications/rules",
                json={
                    "name": "x",
                    "owner_id": "u",
                    "conditions": [{"metric": "x", "operator": "gt", "threshold": bad_threshold}],
                },
            )
            assert r.status_code == 400, f"threshold={bad_threshold!r} returned {r.status_code}"
            assert r.json()["detail"] == "Condition threshold must be a finite number"
        for raw_token in ("NaN", "Infinity", "-Infinity"):
            raw_body = (
                '{"name":"x","conditions":'
                f'[{{"metric":"x","operator":"neq","threshold":{raw_token}}}]}}'
            )
            r = client.post(
                "/api/v3/notifications/rules",
                content=raw_body.encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            assert r.status_code == 400, f"raw_token={raw_token} returned {r.status_code}"
            assert r.json()["detail"] == "Condition threshold must be a finite number"

    def test_list_rules_filter_owner(self, client: TestClient) -> None:
        # Each rule is owned by the token that created it.
        self._create_rule(client)
        self._create_rule(_as("bob"), name="Bob's rule")
        body = client.get("/api/v3/notifications/rules", params={"owner_id": "test_user"}).json()
        assert len(body["rules"]) == 1
        assert body["rules"][0]["owner_id"] == "test_user"

    def test_list_rules_filter_status(self, client: TestClient) -> None:
        rid = self._create_rule(client)
        client.post(f"/api/v3/notifications/rules/{rid}/pause")
        body = client.get("/api/v3/notifications/rules", params={"status": "paused"}).json()
        assert len(body["rules"]) == 1

    def test_list_rules_invalid_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/notifications/rules", params={"status": "ghost"})
        assert r.status_code == 400

    def test_get_rule_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/notifications/rules/nope")
        assert r.status_code == 404

    def test_pause_already_paused(self, client: TestClient) -> None:
        rid = self._create_rule(client)
        client.post(f"/api/v3/notifications/rules/{rid}/pause")
        r = client.post(f"/api/v3/notifications/rules/{rid}/pause")
        assert r.status_code == 400

    def test_pause_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/notifications/rules/nope/pause")
        assert r.status_code == 400

    def test_resume_already_active(self, client: TestClient) -> None:
        rid = self._create_rule(client)
        r = client.post(f"/api/v3/notifications/rules/{rid}/resume")
        assert r.status_code == 400

    def test_resume_paused(self, client: TestClient) -> None:
        rid = self._create_rule(client)
        client.post(f"/api/v3/notifications/rules/{rid}/pause")
        r = client.post(f"/api/v3/notifications/rules/{rid}/resume")
        assert r.status_code == 200

    def test_resume_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/notifications/rules/nope/resume")
        assert r.status_code == 400

    def test_evaluate_triggers(self, client: TestClient) -> None:
        rid = self._create_rule(client)
        body = client.post(
            f"/api/v3/notifications/rules/{rid}/evaluate",
            json={"metric_values": {"load": 90}},
        ).json()
        assert body["triggered"] is True
        assert len(body["notifications"]) == 1

    def test_evaluate_does_not_trigger(self, client: TestClient) -> None:
        rid = self._create_rule(client)
        body = client.post(
            f"/api/v3/notifications/rules/{rid}/evaluate",
            json={"metric_values": {"load": 50}},
        ).json()
        assert body["triggered"] is False

    def test_evaluate_missing_metric(self, client: TestClient) -> None:
        rid = self._create_rule(client)
        body = client.post(
            f"/api/v3/notifications/rules/{rid}/evaluate",
            json={"metric_values": {"other": 100}},
        ).json()
        assert body["triggered"] is False

    def test_evaluate_paused_rule(self, client: TestClient) -> None:
        rid = self._create_rule(client)
        client.post(f"/api/v3/notifications/rules/{rid}/pause")
        body = client.post(
            f"/api/v3/notifications/rules/{rid}/evaluate",
            json={"metric_values": {"load": 90}},
        ).json()
        assert body["triggered"] is False

    def test_evaluate_cooldown(self, client: TestClient) -> None:
        rid = self._create_rule(client, cooldown_minutes=60)
        client.post(
            f"/api/v3/notifications/rules/{rid}/evaluate",
            json={"metric_values": {"load": 90}},
        )
        # Second eval should be blocked by cooldown
        body = client.post(
            f"/api/v3/notifications/rules/{rid}/evaluate",
            json={"metric_values": {"load": 95}},
        ).json()
        assert body["triggered"] is False

    def test_evaluate_after_cooldown_expiry(self, client: TestClient) -> None:
        rid = self._create_rule(client, cooldown_minutes=10)
        # Manually backdate the last_triggered_at
        notif_module._rules[rid]["last_triggered_at"] = (
            datetime.now(UTC) - timedelta(minutes=20)
        ).isoformat()
        body = client.post(
            f"/api/v3/notifications/rules/{rid}/evaluate",
            json={"metric_values": {"load": 95}},
        ).json()
        assert body["triggered"] is True

    def test_evaluate_unknown_rule(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/notifications/rules/nope/evaluate",
            json={"metric_values": {}},
        )
        assert r.status_code == 404

    def test_operator_variants(self, client: TestClient) -> None:
        # Cover all operators in _operator_check
        for op, val, threshold, expected in [
            ("gt", 5, 4, True),
            ("gte", 5, 5, True),
            ("lt", 3, 4, True),
            ("lte", 4, 4, True),
            ("eq", 4, 4, True),
            ("neq", 5, 4, True),
        ]:
            rid = self._create_rule(
                client,
                conditions=[{"metric": "x", "operator": op, "threshold": threshold}],
            )
            body = client.post(
                f"/api/v3/notifications/rules/{rid}/evaluate",
                json={"metric_values": {"x": val}},
            ).json()
            assert body["triggered"] is expected, f"op={op} val={val} thr={threshold}"
        # Non-finite and boolean metric values must be refused instead of triggering neq/gt alerts
        neq_rid = self._create_rule(
            client,
            conditions=[{"metric": "x", "operator": "neq", "threshold": 4}],
        )
        for bad_payload in (
            {"metric_values": {"x": "nan"}},
            {"metric_values": {"x": "inf"}},
            {"metric_values": {"x": "-inf"}},
            {"metric_values": {"x": True}},
            {"metric_values": ["not-a-dict"]},
        ):
            bad_resp = client.post(
                f"/api/v3/notifications/rules/{neq_rid}/evaluate",
                json=bad_payload,
            )
            assert bad_resp.status_code == 422, f"payload={bad_payload}"


class TestEscalation:
    def test_create_escalation(self, client: TestClient) -> None:
        r = _as(_OPERATOR).post(
            "/api/v3/notifications/escalation",
            json={
                "name": "On-call",
                "steps": [
                    {"delay_minutes": 5, "action": "notify_owner"},
                    {"delay_minutes": 15, "action": "notify_admin"},
                ],
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "On-call"
        assert len(body["steps"]) == 2

    def test_create_escalation_empty_steps(self, client: TestClient) -> None:
        r = _as(_OPERATOR).post(
            "/api/v3/notifications/escalation",
            json={"name": "x", "steps": []},
        )
        assert r.status_code == 422

    def test_list_escalation(self, client: TestClient) -> None:
        _as(_OPERATOR).post(
            "/api/v3/notifications/escalation",
            json={"name": "x", "steps": [{"action": "notify_owner"}]},
        )
        body = client.get("/api/v3/notifications/escalation").json()
        assert len(body["policies"]) == 1


class TestPreferences:
    def test_set_prefs_full(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/notifications/preferences",
            json={
                "user_id": "alice",
                "digest_frequency": "daily",
                "enabled_channels": ["in_app", "email"],
                "quiet_hours_start": "22:00",
                "quiet_hours_end": "07:00",
                "muted_categories": ["promo"],
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["digest_frequency"] == "daily"
        assert body["enabled_channels"] == ["in_app", "email"]
        assert body["muted_categories"] == ["promo"]

    def test_set_prefs_minimal(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/notifications/preferences",
            json={"user_id": "alice"},
        )
        body = r.json()
        assert body["digest_frequency"] == "realtime"
        assert body["enabled_channels"] == ["in_app"]

    def test_set_prefs_invalid_digest(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/notifications/preferences",
            json={"user_id": "alice", "digest_frequency": "monthly"},
        )
        assert r.status_code == 400

    def test_set_prefs_invalid_channel(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/notifications/preferences",
            json={"user_id": "alice", "enabled_channels": ["telepathy"]},
        )
        assert r.status_code == 400

    def test_get_prefs_default(self, client: TestClient) -> None:
        # The path id is ignored; defaults are returned for the token user.
        body = client.get("/api/v3/notifications/preferences/alice").json()
        assert body["user_id"] == "test_user"
        assert body["digest_frequency"] == "realtime"
        assert body["updated_at"] is None

    def test_get_prefs_after_set(self, client: TestClient) -> None:
        client.post(
            "/api/v3/notifications/preferences",
            json={"user_id": "alice", "digest_frequency": "weekly"},
        )
        body = client.get("/api/v3/notifications/preferences/alice").json()
        assert body["digest_frequency"] == "weekly"


class TestTenantGlobalWritesAreOperatorOnly:
    """Templates and escalation policies are read by every account, so only operators write."""

    def test_a_regular_account_cannot_create_templates_or_policies(
        self, client: TestClient
    ) -> None:
        """403 for an ordinary signed-in account, and nothing is stored."""
        template = {"name": "x", "subject": "x", "body": "x"}
        policy = {"name": "x", "steps": [{"action": "notify_owner"}]}
        assert client.post("/api/v3/notifications/templates", json=template).status_code == 403
        assert client.post("/api/v3/notifications/escalation", json=policy).status_code == 403
        assert client.get("/api/v3/notifications/templates").json() == {"templates": []}
        assert client.get("/api/v3/notifications/escalation").json() == {"policies": []}

    def test_the_stores_are_bounded(self) -> None:
        """At most 500 templates and 200 policies; one more is 409."""
        operator = _as(_OPERATOR)
        for i in range(notif_module.MAX_TEMPLATES):
            notif_module._templates[f"tpl_{i}"] = {"id": f"tpl_{i}"}
        for i in range(notif_module.MAX_ESCALATIONS):
            notif_module._escalations[f"esc_{i}"] = {"id": f"esc_{i}"}
        template = {"name": "x", "subject": "x", "body": "x"}
        policy = {"name": "x", "steps": [{"action": "notify_owner"}]}
        assert operator.post("/api/v3/notifications/templates", json=template).status_code == 409
        assert operator.post("/api/v3/notifications/escalation", json=policy).status_code == 409

    @pytest.mark.parametrize(
        ("path", "body"),
        [
            ("templates", {"name": "x", "subject": "s" * 1_001, "body": "x"}),
            ("templates", {"name": "x", "subject": "x", "body": "b" * 20_001}),
            ("templates", {"name": "x", "subject": "x", "body": "x", "variables": ["v"] * 51}),
            ("templates", {"name": "x", "subject": "x", "body": "x", "variables": ["v" * 101]}),
            ("templates", {"name": "x", "subject": "x", "body": "x", "channels": ["in_app"] * 11}),
            ("escalation", {"name": "x", "steps": [{"action": "notify_owner"}] * 21}),
        ],
    )
    def test_oversized_fields_are_422(self, path: str, body: dict[str, Any]) -> None:
        """Subject, body, variables, channels and steps are bounded."""
        response = _as(_OPERATOR).post(f"/api/v3/notifications/{path}", json=body)
        assert response.status_code == 422, response.text
