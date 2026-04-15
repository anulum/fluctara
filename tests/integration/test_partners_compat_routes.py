# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Partners Compat Routes Tests
"""Integration tests for the 8 /api/v4/partners/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.partnerscompat as partners_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    partners_module._partners.clear()


def _register(client: TestClient, **overrides: object) -> str:
    body: dict[str, object] = {
        "name": "Alice Test",
        "email": "alice@example.test",
        "company": "Test Corp",
    }
    body.update(overrides)
    r = client.post("/api/v4/partners", json=body)
    assert r.status_code == 200
    pid: str = r.json()["partner_id"]
    return pid


class TestRegisterPartner:
    def test_register_default_tier(self, client: TestClient) -> None:
        r = client.post(
            "/api/v4/partners",
            json={
                "name": "Alice",
                "email": "a@x.example",
                "company": "Acme",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["tier"] == "sandbox"
        assert body["rate_limit"] == 100
        assert body["api_key"].startswith("pk_")
        assert body["partner_id"].startswith("prt_")

    def test_register_empty_name(self, client: TestClient) -> None:
        r = client.post(
            "/api/v4/partners",
            json={"name": "", "email": "a@x.example", "company": "Acme"},
        )
        assert r.status_code == 422

    def test_register_short_email(self, client: TestClient) -> None:
        r = client.post(
            "/api/v4/partners",
            json={"name": "Alice", "email": "a", "company": "Acme"},
        )
        assert r.status_code == 422

    def test_register_long_company(self, client: TestClient) -> None:
        r = client.post(
            "/api/v4/partners",
            json={
                "name": "Alice",
                "email": "a@x.example",
                "company": "x" * 250,
            },
        )
        assert r.status_code == 422


class TestGetPartner:
    def test_get_existing(self, client: TestClient) -> None:
        pid = _register(client)
        r = client.get(f"/api/v4/partners/{pid}")
        assert r.status_code == 200
        body = r.json()
        assert body["partner_id"] == pid
        assert body["tier"] == "sandbox"
        assert body["active"] is True
        assert "api_key" not in body  # never exposed via GET

    def test_get_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v4/partners/unknown")
        assert r.status_code == 404


class TestUpdateTier:
    def test_update_tier_success(self, client: TestClient) -> None:
        pid = _register(client)
        r = client.patch(f"/api/v4/partners/{pid}/tier", params={"tier": "growth"})
        assert r.status_code == 200
        body = r.json()
        assert body["updated"] is True
        assert body["tier"] == "growth"
        assert body["rate_limit"] == 5_000

    def test_update_tier_invalid(self, client: TestClient) -> None:
        pid = _register(client)
        r = client.patch(f"/api/v4/partners/{pid}/tier", params={"tier": "platinum"})
        assert r.status_code == 400

    def test_update_tier_unknown_partner(self, client: TestClient) -> None:
        r = client.patch("/api/v4/partners/unknown/tier", params={"tier": "growth"})
        assert r.status_code == 404


class TestRegenerateKey:
    def test_regenerate_key_success(self, client: TestClient) -> None:
        pid = _register(client)
        original = partners_module._partners[pid]["api_key"]
        r = client.post(f"/api/v4/partners/{pid}/regenerate-key")
        assert r.status_code == 200
        body = r.json()
        assert body["regenerated"] is True
        assert body["api_key"].startswith("pk_")
        assert body["api_key"] != original

    def test_regenerate_key_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v4/partners/unknown/regenerate-key")
        assert r.status_code == 404


class TestConfigureWebhooks:
    def test_configure_valid_events(self, client: TestClient) -> None:
        pid = _register(client)
        r = client.post(
            f"/api/v4/partners/{pid}/webhooks",
            json={
                "url": "https://hooks.example/incoming",
                "events": ["session.started", "biometric.alert"],
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["configured"] is True
        assert body["url"] == "https://hooks.example/incoming"
        assert set(body["events"]) == {"session.started", "biometric.alert"}
        assert body["ignored_events"] == []

    def test_configure_filters_invalid_events(self, client: TestClient) -> None:
        pid = _register(client)
        body = client.post(
            f"/api/v4/partners/{pid}/webhooks",
            json={
                "url": "https://hooks.example",
                "events": ["session.completed", "telepathy.activated"],
            },
        ).json()
        assert body["events"] == ["session.completed"]
        assert body["ignored_events"] == ["telepathy.activated"]

    def test_configure_unknown_partner(self, client: TestClient) -> None:
        r = client.post(
            "/api/v4/partners/unknown/webhooks",
            json={"url": "https://x.example", "events": []},
        )
        assert r.status_code == 404

    def test_configure_empty_url(self, client: TestClient) -> None:
        pid = _register(client)
        r = client.post(
            f"/api/v4/partners/{pid}/webhooks",
            json={"url": "", "events": []},
        )
        assert r.status_code == 422


class TestWebhookHistory:
    def test_history_contains_registration_audit_entry(self, client: TestClient) -> None:
        pid = _register(client)
        body = client.get(f"/api/v4/partners/{pid}/webhooks/history").json()
        assert body["history"]
        assert body["history"][0]["event"] == "partner.registered"
        assert body["limit"] == 50

    def test_history_custom_limit(self, client: TestClient) -> None:
        pid = _register(client)
        client.post(
            f"/api/v4/partners/{pid}/webhooks",
            json={"url": "https://hooks.example", "events": ["session.completed"]},
        )
        body = client.get(f"/api/v4/partners/{pid}/webhooks/history", params={"limit": 100}).json()
        assert body["limit"] == 100

    def test_history_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v4/partners/unknown/webhooks/history")
        assert r.status_code == 404

    def test_history_invalid_limit(self, client: TestClient) -> None:
        pid = _register(client)
        r = client.get(f"/api/v4/partners/{pid}/webhooks/history", params={"limit": 0})
        assert r.status_code == 422


class TestUsage:
    def test_usage_default_days(self, client: TestClient) -> None:
        pid = _register(client)
        body = client.get(f"/api/v4/partners/{pid}/usage").json()
        assert body["partner_id"] == pid
        assert body["days"] == 30
        assert body["total_requests"] >= 1
        assert body["tier"] == "sandbox"

    def test_usage_custom_days(self, client: TestClient) -> None:
        pid = _register(client)
        client.get(f"/api/v4/partners/{pid}")
        client.patch(f"/api/v4/partners/{pid}/tier", params={"tier": "growth"})
        body = client.get(f"/api/v4/partners/{pid}/usage", params={"days": 90}).json()
        assert body["days"] == 90
        assert body["total_requests"] >= 3

    def test_usage_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v4/partners/unknown/usage")
        assert r.status_code == 404

    def test_usage_invalid_days(self, client: TestClient) -> None:
        pid = _register(client)
        r = client.get(f"/api/v4/partners/{pid}/usage", params={"days": 0})
        assert r.status_code == 422


class TestRateLimit:
    def test_rate_limit_initial(self, client: TestClient) -> None:
        pid = _register(client)
        body = client.get(f"/api/v4/partners/{pid}/rate-limit").json()
        assert body["partner_id"] == pid
        assert body["tier"] == "sandbox"
        assert body["rate_limit"] == 100
        assert body["remaining"] == body["rate_limit"] - 1
        assert body["window_seconds"] == 3600

    def test_rate_limit_after_tier_change(self, client: TestClient) -> None:
        pid = _register(client)
        client.patch(f"/api/v4/partners/{pid}/tier", params={"tier": "enterprise"})
        body = client.get(f"/api/v4/partners/{pid}/rate-limit").json()
        assert body["tier"] == "enterprise"
        assert body["rate_limit"] == 20_000
        assert body["remaining"] < body["rate_limit"]

    def test_rate_limit_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v4/partners/unknown/rate-limit")
        assert r.status_code == 404
