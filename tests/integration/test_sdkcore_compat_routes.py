# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SDK Partner Program Compat Routes Tests
"""Integration tests for the 15 /api/v3/sdk-core/* compat routes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.sdkcorecompat as sdk_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    sdk_module._partners.clear()
    sdk_module._api_keys.clear()
    sdk_module._key_secret_index.clear()
    sdk_module._usage_records.clear()
    sdk_module._invoices.clear()


def _register_partner(client: TestClient, tier: str = "growth") -> str:
    r = client.post(
        "/api/v3/sdk-core/partner/register",
        json={
            "company_name": "Acme",
            "contact_email": "ops@acme.test",
            "website": "https://acme.test",
            "use_case": "Health and wellness app",
            "tier": tier,
        },
    )
    assert r.status_code == 200, r.text
    pid: str = r.json()["partner_id"]
    return pid


def _create_key(client: TestClient, partner_id: str) -> dict[str, Any]:
    r = client.post(
        "/api/v3/sdk-core/apikey/create",
        json={
            "partner_id": partner_id,
            "name": "primary",
            "scopes": ["read", "write"],
        },
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


class TestStatus:
    def test_status_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/sdk-core/status").json()
        assert body["status"] == "operational"
        assert "starter" in body["supported_tiers"]
        assert body["total_partners"] == 0


class TestPartners:
    def test_register(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk-core/partner/register",
            json={
                "company_name": "Acme",
                "contact_email": "x@y.test",
                "website": "https://acme.test",
                "use_case": "wellness",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["company_name"] == "Acme"
        assert body["tier"] == "starter"
        assert body["is_approved"] is False

    def test_register_invalid_tier(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk-core/partner/register",
            json={
                "company_name": "Acme",
                "contact_email": "x@y.test",
                "website": "https://acme.test",
                "use_case": "wellness",
                "tier": "ghost",
            },
        )
        assert r.status_code == 400

    def test_register_short_company(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk-core/partner/register",
            json={
                "company_name": "",
                "contact_email": "x@y.test",
                "website": "https://acme.test",
                "use_case": "wellness",
            },
        )
        assert r.status_code == 422

    def test_approve(self, client: TestClient) -> None:
        pid = _register_partner(client)
        r = client.post(f"/api/v3/sdk-core/partner/{pid}/approve")
        assert r.status_code == 200
        assert sdk_module._partners[pid]["is_approved"] is True

    def test_approve_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/sdk-core/partner/nope/approve")
        assert r.status_code == 404

    def test_upgrade(self, client: TestClient) -> None:
        pid = _register_partner(client, tier="starter")
        r = client.post(
            f"/api/v3/sdk-core/partner/{pid}/upgrade",
            json={"tier": "scale"},
        )
        assert r.status_code == 200
        assert sdk_module._partners[pid]["tier"] == "scale"

    def test_upgrade_invalid_tier(self, client: TestClient) -> None:
        pid = _register_partner(client)
        r = client.post(
            f"/api/v3/sdk-core/partner/{pid}/upgrade",
            json={"tier": "ghost"},
        )
        assert r.status_code == 400

    def test_upgrade_unknown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk-core/partner/nope/upgrade",
            json={"tier": "scale"},
        )
        assert r.status_code == 404

    def test_branding_update(self, client: TestClient) -> None:
        pid = _register_partner(client)
        r = client.post(
            f"/api/v3/sdk-core/partner/{pid}/branding",
            json={"branding": {"logo_url": "https://x.test/logo.png"}},
        )
        assert r.status_code == 200
        assert sdk_module._partners[pid]["branding"]["logo_url"]

    def test_branding_unknown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk-core/partner/nope/branding",
            json={"branding": {}},
        )
        assert r.status_code == 404


class TestAPIKeys:
    def test_create_key(self, client: TestClient) -> None:
        pid = _register_partner(client)
        body = _create_key(client, pid)
        assert body["api_key"].startswith("sk_")
        assert body["scopes"] == ["read", "write"]
        assert "warning" in body

    def test_create_key_unknown_partner(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk-core/apikey/create",
            json={"partner_id": "nope", "name": "x"},
        )
        assert r.status_code == 404

    def test_create_key_with_expiry(self, client: TestClient) -> None:
        pid = _register_partner(client)
        r = client.post(
            "/api/v3/sdk-core/apikey/create",
            json={
                "partner_id": pid,
                "name": "expiring",
                "expires_days": 30,
            },
        )
        assert r.status_code == 200
        assert r.json()["expires_at"] is not None

    def test_create_key_invalid_expiry(self, client: TestClient) -> None:
        pid = _register_partner(client)
        r = client.post(
            "/api/v3/sdk-core/apikey/create",
            json={
                "partner_id": pid,
                "name": "x",
                "expires_days": 0,
            },
        )
        assert r.status_code == 422

    def test_create_key_limit_reached(self, client: TestClient) -> None:
        # starter tier max 2 keys
        pid = _register_partner(client, tier="starter")
        _create_key(client, pid)
        _create_key(client, pid)
        r = client.post(
            "/api/v3/sdk-core/apikey/create",
            json={"partner_id": pid, "name": "third"},
        )
        assert r.status_code == 400

    def test_validate_key_valid(self, client: TestClient) -> None:
        pid = _register_partner(client)
        key_body = _create_key(client, pid)
        r = client.post(
            "/api/v3/sdk-core/apikey/validate",
            json={"api_key": key_body["api_key"]},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["valid"] is True
        assert body["partner_id"] == pid

    def test_validate_key_invalid(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk-core/apikey/validate",
            json={"api_key": "sk_nope"},
        )
        assert r.status_code == 200
        assert r.json() == {"valid": False}

    def test_validate_key_revoked(self, client: TestClient) -> None:
        pid = _register_partner(client)
        key_body = _create_key(client, pid)
        client.post(f"/api/v3/sdk-core/apikey/{key_body['key_id']}/revoke")
        r = client.post(
            "/api/v3/sdk-core/apikey/validate",
            json={"api_key": key_body["api_key"]},
        )
        assert r.json() == {"valid": False}

    def test_validate_key_expired(self, client: TestClient) -> None:
        pid = _register_partner(client)
        key_body = _create_key(client, pid)
        # Force expiry
        sdk_module._api_keys[key_body["key_id"]]["expires_at"] = (
            datetime.now(UTC) - timedelta(days=1)
        ).isoformat()
        r = client.post(
            "/api/v3/sdk-core/apikey/validate",
            json={"api_key": key_body["api_key"]},
        )
        assert r.json() == {"valid": False}

    def test_revoke_key(self, client: TestClient) -> None:
        pid = _register_partner(client)
        key_body = _create_key(client, pid)
        r = client.post(f"/api/v3/sdk-core/apikey/{key_body['key_id']}/revoke")
        assert r.status_code == 200

    def test_revoke_key_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/sdk-core/apikey/nope/revoke")
        assert r.status_code == 404

    def test_list_partner_keys(self, client: TestClient) -> None:
        pid = _register_partner(client)
        _create_key(client, pid)
        body = client.get(f"/api/v3/sdk-core/partner/{pid}/keys").json()
        assert len(body["keys"]) == 1
        assert body["keys"][0]["key_prefix"].startswith("sk_")
        # Full key never re-exposed
        assert "api_key" not in body["keys"][0]

    def test_list_keys_unknown_partner(self, client: TestClient) -> None:
        r = client.get("/api/v3/sdk-core/partner/nope/keys")
        assert r.status_code == 404


class TestUsage:
    def test_record_usage(self, client: TestClient) -> None:
        pid = _register_partner(client)
        key_body = _create_key(client, pid)
        r = client.post(
            "/api/v3/sdk-core/usage/record",
            json={
                "partner_id": pid,
                "api_key_id": key_body["key_id"],
                "endpoint": "/api/v3/sessions",
                "response_time_ms": 120,
                "status_code": 200,
                "session_id": "sess_001",
            },
        )
        assert r.status_code == 200
        assert "record_id" in r.json()

    def test_record_usage_unknown_key(self, client: TestClient) -> None:
        pid = _register_partner(client)
        r = client.post(
            "/api/v3/sdk-core/usage/record",
            json={
                "partner_id": pid,
                "api_key_id": "nope",
                "endpoint": "/api/v3/sessions",
            },
        )
        assert r.status_code == 404

    def test_usage_stats_empty(self, client: TestClient) -> None:
        pid = _register_partner(client)
        body = client.get(f"/api/v3/sdk-core/usage/{pid}/stats").json()
        assert body["total_requests"] == 0

    def test_usage_stats_with_records(self, client: TestClient) -> None:
        pid = _register_partner(client)
        key_body = _create_key(client, pid)
        for code, rt in [(200, 100), (200, 150), (500, 200)]:
            client.post(
                "/api/v3/sdk-core/usage/record",
                json={
                    "partner_id": pid,
                    "api_key_id": key_body["key_id"],
                    "endpoint": "/api/v3/sessions",
                    "response_time_ms": rt,
                    "status_code": code,
                },
            )
        body = client.get(f"/api/v3/sdk-core/usage/{pid}/stats").json()
        assert body["total_requests"] == 3
        assert body["error_count"] == 1
        assert body["error_rate_percent"] == 33.33
        assert body["avg_response_time_ms"] == 150.0

    def test_usage_stats_unknown_partner(self, client: TestClient) -> None:
        r = client.get("/api/v3/sdk-core/usage/nope/stats")
        assert r.status_code == 404


class TestBilling:
    def test_invoice_empty(self, client: TestClient) -> None:
        pid = _register_partner(client)
        r = client.post(
            f"/api/v3/sdk-core/billing/{pid}/invoice",
            json={
                "period_start": "2026-04-01T00:00:00+00:00",
                "period_end": "2026-04-30T23:59:59+00:00",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["total_sessions"] == 0
        assert body["gross_revenue"] == 0.0

    def test_invoice_with_sessions(self, client: TestClient) -> None:
        pid = _register_partner(client)
        key_body = _create_key(client, pid)
        for i in range(10):
            client.post(
                "/api/v3/sdk-core/usage/record",
                json={
                    "partner_id": pid,
                    "api_key_id": key_body["key_id"],
                    "endpoint": "/api/v3/sessions",
                    "session_id": f"sess_{i}",
                },
            )
        # Wide period covers _now()
        r = client.post(
            f"/api/v3/sdk-core/billing/{pid}/invoice",
            json={
                "period_start": "2020-01-01T00:00:00+00:00",
                "period_end": "2030-12-31T23:59:59+00:00",
            },
        )
        body = r.json()
        assert body["total_sessions"] == 10
        assert body["gross_revenue"] == 1.0
        assert body["partner_share"] == 0.7
        assert body["ccw_share"] == 0.3

    def test_invoice_invalid_date(self, client: TestClient) -> None:
        pid = _register_partner(client)
        r = client.post(
            f"/api/v3/sdk-core/billing/{pid}/invoice",
            json={"period_start": "not-a-date", "period_end": "still-not"},
        )
        assert r.status_code == 400

    def test_invoice_unknown_partner(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk-core/billing/nope/invoice",
            json={
                "period_start": "2026-04-01T00:00:00+00:00",
                "period_end": "2026-04-30T23:59:59+00:00",
            },
        )
        assert r.status_code == 404


class TestWidgetsAndEmbed:
    def test_list_widgets(self, client: TestClient) -> None:
        body = client.get("/api/v3/sdk-core/widgets").json()
        assert "widgets" in body
        ids = {w["id"] for w in body["widgets"]}
        assert "audio_player" in ids
        assert "coherence_meter" in ids

    def test_embed_code(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/sdk-core/embed-code",
            json={
                "partner_id": "prt_x",
                "api_key": "sk_test",
                "widget_type": "audio_player",
            },
        ).json()
        assert "audio_player" in body["embed_code"]
        assert "prt_x" in body["embed_code"]

    def test_embed_code_invalid_widget(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk-core/embed-code",
            json={
                "partner_id": "prt_x",
                "api_key": "sk_test",
                "widget_type": "telepathy_widget",
            },
        )
        assert r.status_code == 400

    def test_react_usage(self, client: TestClient) -> None:
        body = client.get("/api/v3/sdk-core/react-usage", params={"widget": "session_timer"}).json()
        assert body["widget"] == "session_timer"
        assert "import" in body["code"]

    def test_react_usage_invalid_widget(self, client: TestClient) -> None:
        r = client.get("/api/v3/sdk-core/react-usage", params={"widget": "telepathy"})
        assert r.status_code == 400
