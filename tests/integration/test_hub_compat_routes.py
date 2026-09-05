# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hub Compat Routes Tests
"""Integration tests for the 7 Phase 50 hub-family compat routes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.hubcompat as hub_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    hub_module._sandboxes.clear()


class TestDocumentation:
    def test_documentation_shape(self, client: TestClient) -> None:
        r = client.get("/api/v4/documentation")
        assert r.status_code == 200
        body = r.json()
        assert body["base_url"] == "http://testserver"
        assert body["runtime_mode"] == "compatibility_only"
        assert body["authentication"]["compatibility_keys_authenticate"] is False
        assert body["current_version"] == "v4"
        assert body["versions_available"] == ["v1", "v2", "v3", "v4"]
        assert body["authentication"]["type"] == "Bearer Token"
        assert "Authorization" in body["authentication"]["header"]
        assert "tiers" in body["rate_limiting"]
        assert "sandbox" in body["rate_limiting"]["tiers"]
        assert "/sessions" in body["endpoints_summary"]
        assert "javascript" in body["sdks"]


class TestHubStatusV3:
    def test_status_alias_shape(self, client: TestClient) -> None:
        r = client.get("/api/v3/hub/status")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "healthy"
        assert body["engine"] == "Integration Hub"
        assert body["api_version"] == "v4"
        assert body["total_sandboxes"] == 0
        assert body["total_partners"] == 0
        assert body["total_templates"] == len(hub_module._TEMPLATES)
        assert "sandbox" in body["partner_tiers"]
        assert "session.completed" in body["webhook_events"]
        assert "webhook" in body["integration_types"]
        # ISO timestamp parses
        datetime.fromisoformat(body["initialized_at"])

    def test_status_reflects_sandbox_count(self, client: TestClient) -> None:
        client.post("/api/v4/sandbox", params={"partner_id": "p1"})
        client.post("/api/v4/sandbox", params={"partner_id": "p2"})
        r = client.get("/api/v3/hub/status")
        assert r.json()["total_sandboxes"] == 2


class TestSandbox:
    def test_create_sandbox_returns_session(self, client: TestClient) -> None:
        r = client.post("/api/v4/sandbox", params={"partner_id": "alice-corp"})
        assert r.status_code == 200
        body = r.json()
        assert "session_id" in body
        assert len(body["session_id"]) > 0
        # expires_at parses and is in the future
        expires = datetime.fromisoformat(body["expires_at"])
        assert expires > datetime.now(UTC)
        assert set(body["mock_data_available"]) == {"users", "sessions", "presets"}

    def test_create_sandbox_missing_partner_id(self, client: TestClient) -> None:
        r = client.post("/api/v4/sandbox")
        assert r.status_code == 422

    def test_get_sandbox_data_users(self, client: TestClient) -> None:
        sid = client.post("/api/v4/sandbox", params={"partner_id": "p"}).json()["session_id"]
        r = client.get(f"/api/v4/sandbox/{sid}/users")
        assert r.status_code == 200
        body = r.json()
        assert body["resource"] == "users"
        assert isinstance(body["data"], list)
        assert body["data"][0]["id"] == "test_user_1"

    def test_get_sandbox_data_unknown_session(self, client: TestClient) -> None:
        r = client.get("/api/v4/sandbox/no-such-id/users")
        assert r.status_code == 404

    def test_get_sandbox_data_unknown_resource(self, client: TestClient) -> None:
        sid = client.post("/api/v4/sandbox", params={"partner_id": "p"}).json()["session_id"]
        r = client.get(f"/api/v4/sandbox/{sid}/unknown_resource")
        assert r.status_code == 404

    def test_get_sandbox_data_expired_session(self, client: TestClient) -> None:
        sid = client.post("/api/v4/sandbox", params={"partner_id": "p"}).json()["session_id"]
        # Force expiry
        with hub_module._LOCK:
            hub_module._sandboxes[sid]["expires_at"] = (
                datetime.now(UTC) - timedelta(hours=1)
            ).isoformat()
        r = client.get(f"/api/v4/sandbox/{sid}/users")
        assert r.status_code == 404

    def test_get_sandbox_increments_request_count(self, client: TestClient) -> None:
        sid = client.post("/api/v4/sandbox", params={"partner_id": "p"}).json()["session_id"]
        client.get(f"/api/v4/sandbox/{sid}/users")
        client.get(f"/api/v4/sandbox/{sid}/sessions")
        assert hub_module._sandboxes[sid]["requests_made"] == 2


class TestTemplates:
    def test_list_all_templates(self, client: TestClient) -> None:
        r = client.get("/api/v4/templates")
        assert r.status_code == 200
        body = r.json()
        assert "templates" in body
        ids = {t["template_id"] for t in body["templates"]}
        assert {
            "quickstart",
            "webhook-integration",
            "embed-player",
            "oauth-integration",
            "data-sync",
        } <= ids

    def test_filter_by_category(self, client: TestClient) -> None:
        r = client.get("/api/v4/templates", params={"category": "Events"})
        body = r.json()
        assert all(t["category"] == "Events" for t in body["templates"])
        assert len(body["templates"]) >= 1

    def test_filter_by_integration_type(self, client: TestClient) -> None:
        r = client.get("/api/v4/templates", params={"integration_type": "webhook"})
        body = r.json()
        assert all(t["integration_type"] == "webhook" for t in body["templates"])

    def test_filter_by_invalid_integration_type(self, client: TestClient) -> None:
        r = client.get("/api/v4/templates", params={"integration_type": "telepathy"})
        assert r.status_code == 400

    def test_filter_combined(self, client: TestClient) -> None:
        r = client.get(
            "/api/v4/templates",
            params={"category": "Authentication", "integration_type": "oauth"},
        )
        body = r.json()
        assert len(body["templates"]) == 1
        assert body["templates"][0]["template_id"] == "oauth-integration"

    def test_get_template_by_id(self, client: TestClient) -> None:
        r = client.get("/api/v4/templates/quickstart")
        assert r.status_code == 200
        body = r.json()
        assert body["template_id"] == "quickstart"
        assert body["integration_type"] == "api"
        assert "javascript" in body["code_samples"]
        assert body["required_scopes"] == ["sessions:write"]

    def test_get_template_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v4/templates/no-such-template")
        assert r.status_code == 404


class TestWebhookEvents:
    def test_webhook_events_catalogue(self, client: TestClient) -> None:
        r = client.get("/api/v4/webhook-events")
        assert r.status_code == 200
        events = r.json()["events"]
        assert "session.started" in events
        assert "session.completed" in events
        assert "biometric.alert" in events
        assert "goal.achieved" in events
        assert len(events) == 9
