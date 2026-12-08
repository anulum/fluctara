# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-tenant Compat Routes Tests
"""Integration tests for the 20 /api/v3/tenant/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.tenantcompat as tenant_module
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    """Return a client authenticated as ``user_id``."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    tenant_module._tenants.clear()
    tenant_module._owners.clear()
    tenant_module._branding.clear()
    tenant_module._members.clear()
    tenant_module._settings.clear()
    tenant_module._domains.clear()
    tenant_module._audit_log.clear()


def _create_tenant(
    client: TestClient, name: str = "Acme Clinic", tier: str = "professional"
) -> str:
    r = client.post(
        "/api/v3/tenant/tenants",
        json={
            "name": name,
            "contact_email": "ops@acme.example",
            "tier": tier,
            "org_type": "clinic",
        },
    )
    assert r.status_code == 200, r.text
    tid: str = r.json()["tenant"]["id"]
    return tid


class TestStatus:
    def test_status_is_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """How many organisations exist on the platform is operator state."""
        assert client.get("/api/v3/tenant/status").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "tenant-operator")
        body = _as("tenant-operator").get("/api/v3/tenant/status").json()
        assert body["status"] == "healthy"
        assert "professional" in body["supported_tiers"]
        assert body["total_tenants"] == 0


class TestCreateAndList:
    def test_create_default(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/tenant/tenants",
            json={"name": "Acme", "contact_email": "x@y.test"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "created"
        assert body["tenant"]["tier"] == "professional"
        assert body["tenant"]["status"] == "active"

    def test_create_invalid_tier(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/tenant/tenants",
            json={"name": "Acme", "contact_email": "x@y.test", "tier": "ghost"},
        )
        assert r.status_code == 400

    def test_create_short_name(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/tenant/tenants",
            json={"name": "x", "contact_email": "x@y.test"},
        )
        assert r.status_code == 422

    def test_list_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/tenant/tenants").json()
        assert body == {"count": 0, "tenants": []}

    def test_list_with_filter(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        client.post(f"/api/v3/tenant/tenants/{tid}/suspend", json={"reason": "test"})
        _create_tenant(client, "Beta Clinic")
        body = client.get("/api/v3/tenant/tenants", params={"status": "active"}).json()
        assert body["count"] == 1

    def test_list_invalid_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/tenant/tenants", params={"status": "ghost"})
        assert r.status_code == 400

    def test_list_pagination(self, client: TestClient) -> None:
        for i in range(5):
            _create_tenant(client, f"T{i}")
        body = client.get("/api/v3/tenant/tenants", params={"limit": 2, "offset": 1}).json()
        assert body["count"] == 2


class TestGetUpdateSuspendReactivate:
    def test_get(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        body = client.get(f"/api/v3/tenant/tenants/{tid}").json()
        assert body["id"] == tid

    def test_get_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/tenant/tenants/nope")
        assert r.status_code == 404

    def test_update(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        r = client.put(
            f"/api/v3/tenant/tenants/{tid}",
            json={"name": "Acme Updated"},
        )
        assert r.status_code == 200
        assert r.json()["tenant"]["name"] == "Acme Updated"

    def test_update_not_found(self, client: TestClient) -> None:
        r = client.put("/api/v3/tenant/tenants/nope", json={"name": "x"})
        assert r.status_code == 404

    def test_suspend(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        r = client.post(
            f"/api/v3/tenant/tenants/{tid}/suspend",
            json={"reason": "non-payment"},
        )
        assert r.status_code == 200
        assert tenant_module._tenants[tid]["status"] == "suspended"

    def test_suspend_already_suspended(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        client.post(f"/api/v3/tenant/tenants/{tid}/suspend", json={})
        r = client.post(f"/api/v3/tenant/tenants/{tid}/suspend", json={})
        assert r.status_code == 400

    def test_suspend_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/tenant/tenants/nope/suspend", json={})
        assert r.status_code == 400

    def test_reactivate(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        client.post(f"/api/v3/tenant/tenants/{tid}/suspend", json={})
        r = client.post(f"/api/v3/tenant/tenants/{tid}/reactivate")
        assert r.status_code == 200
        assert tenant_module._tenants[tid]["status"] == "active"

    def test_reactivate_already_active(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        r = client.post(f"/api/v3/tenant/tenants/{tid}/reactivate")
        assert r.status_code == 400

    def test_reactivate_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/tenant/tenants/nope/reactivate")
        assert r.status_code == 400


class TestBranding:
    def _branding_payload(self, **overrides: object) -> dict[str, object]:
        body: dict[str, object] = {
            "organization_name": "Acme",
            "primary_color": "#ff0000",
            "theme_mode": "dark",
        }
        body.update(overrides)
        return body

    def test_update_branding_pro_tier(self, client: TestClient) -> None:
        tid = _create_tenant(client, tier="professional")
        r = client.put(
            f"/api/v3/tenant/tenants/{tid}/branding",
            json=self._branding_payload(),
        )
        assert r.status_code == 200

    def test_update_branding_basic_tier_blocked(self, client: TestClient) -> None:
        tid = _create_tenant(client, tier="basic")
        r = client.put(
            f"/api/v3/tenant/tenants/{tid}/branding",
            json=self._branding_payload(),
        )
        assert r.status_code == 400

    def test_update_branding_invalid_theme(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        r = client.put(
            f"/api/v3/tenant/tenants/{tid}/branding",
            json=self._branding_payload(theme_mode="rainbow"),
        )
        assert r.status_code == 400

    def test_update_branding_unknown_tenant(self, client: TestClient) -> None:
        r = client.put(
            "/api/v3/tenant/tenants/nope/branding",
            json=self._branding_payload(),
        )
        assert r.status_code == 404

    def test_get_branding_none(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        body = client.get(f"/api/v3/tenant/tenants/{tid}/branding").json()
        assert body == {"branding": None}

    def test_get_branding_after_update(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        client.put(
            f"/api/v3/tenant/tenants/{tid}/branding",
            json=self._branding_payload(),
        )
        body = client.get(f"/api/v3/tenant/tenants/{tid}/branding").json()
        assert body["branding"]["organization_name"] == "Acme"

    def test_get_branding_unknown_tenant(self, client: TestClient) -> None:
        r = client.get("/api/v3/tenant/tenants/nope/branding")
        assert r.status_code == 404


class TestMembers:
    def _add_member(self, client: TestClient, tid: str, email: str = "alice@x.test") -> str:
        r = client.post(
            f"/api/v3/tenant/tenants/{tid}/members",
            json={"email": email, "display_name": "Alice", "role": "clinician"},
        )
        assert r.status_code == 200, r.text
        mid: str = r.json()["member"]["id"]
        return mid

    def test_add_member(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        r = client.post(
            f"/api/v3/tenant/tenants/{tid}/members",
            json={
                "email": "alice@x.test",
                "display_name": "Alice",
                "role": "admin",
            },
        )
        assert r.status_code == 200
        assert r.json()["member"]["role"] == "admin"

    def test_add_member_invalid_role(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        r = client.post(
            f"/api/v3/tenant/tenants/{tid}/members",
            json={"email": "x@y.z", "display_name": "x", "role": "wizard"},
        )
        assert r.status_code == 400

    def test_add_member_limit_reached(self, client: TestClient) -> None:
        # trial tier max 2 members
        tid = _create_tenant(client, tier="trial")
        client.post(
            f"/api/v3/tenant/tenants/{tid}/members",
            json={"email": "a@x.test", "display_name": "A", "role": "staff"},
        )
        client.post(
            f"/api/v3/tenant/tenants/{tid}/members",
            json={"email": "b@x.test", "display_name": "B", "role": "staff"},
        )
        r = client.post(
            f"/api/v3/tenant/tenants/{tid}/members",
            json={"email": "c@x.test", "display_name": "C", "role": "staff"},
        )
        assert r.status_code == 400

    def test_add_member_unknown_tenant(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/tenant/tenants/nope/members",
            json={"email": "x@y.z", "display_name": "x"},
        )
        assert r.status_code == 404

    def test_list_members(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        self._add_member(client, tid)
        self._add_member(client, tid, "bob@x.test")
        body = client.get(f"/api/v3/tenant/tenants/{tid}/members").json()
        assert body["count"] == 2

    def test_list_members_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/tenant/tenants/nope/members")
        assert r.status_code == 404

    def test_update_member_role(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        mid = self._add_member(client, tid)
        r = client.put(
            f"/api/v3/tenant/tenants/{tid}/members/{mid}/role",
            json={"role": "owner"},
        )
        assert r.status_code == 200
        assert tenant_module._members[mid]["role"] == "owner"

    def test_update_member_role_invalid(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        mid = self._add_member(client, tid)
        r = client.put(
            f"/api/v3/tenant/tenants/{tid}/members/{mid}/role",
            json={"role": "wizard"},
        )
        assert r.status_code == 400

    def test_update_member_unknown(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        r = client.put(
            f"/api/v3/tenant/tenants/{tid}/members/nope/role",
            json={"role": "admin"},
        )
        assert r.status_code == 404

    def test_remove_member(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        mid = self._add_member(client, tid)
        r = client.delete(f"/api/v3/tenant/tenants/{tid}/members/{mid}")
        assert r.status_code == 200

    def test_remove_member_unknown(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        r = client.delete(f"/api/v3/tenant/tenants/{tid}/members/nope")
        assert r.status_code == 404


class TestUsageAndAudit:
    def test_usage(self, client: TestClient) -> None:
        tid = _create_tenant(client, tier="basic")
        body = client.get(f"/api/v3/tenant/tenants/{tid}/usage").json()
        assert body["limits"]["sessions"] == 500
        assert body["usage"]["members"] == 0

    def test_uncounted_usage_is_named_not_answered_with_zero(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        body = client.get(f"/api/v3/tenant/tenants/{tid}/usage").json()
        assert set(body["not_measured"]) == {"sessions", "patients", "api_calls"}
        assert all("not attributed" in reason for reason in body["not_measured"].values())
        assert "sessions" not in body["usage"]

    def test_member_usage_counts_the_members_that_were_added(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        added = client.post(
            f"/api/v3/tenant/tenants/{tid}/members",
            json={"email": "usage@x.test", "display_name": "Usage", "role": "staff"},
        )
        assert added.status_code == 200, added.text
        body = client.get(f"/api/v3/tenant/tenants/{tid}/usage").json()
        assert body["usage"]["members"] == 1

    def test_usage_with_period(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        body = client.get(
            f"/api/v3/tenant/tenants/{tid}/usage", params={"period": "2026-04"}
        ).json()
        assert body["usage"]["period"] == "2026-04"

    def test_usage_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/tenant/tenants/nope/usage")
        assert r.status_code == 404

    def test_audit_log_empty(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        body = client.get(f"/api/v3/tenant/tenants/{tid}/audit").json()
        # tenant.created entry exists from create_tenant
        assert body["count"] >= 1
        assert any(e["action"] == "tenant.created" for e in body["entries"])

    def test_audit_log_filter_by_action(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        client.put(
            f"/api/v3/tenant/tenants/{tid}",
            json={"name": "x"},
        )
        body = client.get(
            f"/api/v3/tenant/tenants/{tid}/audit",
            params={"action": "tenant.updated"},
        ).json()
        assert all(e["action"] == "tenant.updated" for e in body["entries"])
        assert body["count"] == 1

    def test_audit_log_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/tenant/tenants/nope/audit")
        assert r.status_code == 404


class TestSettings:
    def test_get_default(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        body = client.get(f"/api/v3/tenant/tenants/{tid}/settings").json()
        assert body == {"settings": {}}

    def test_update_settings(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        r = client.put(
            f"/api/v3/tenant/tenants/{tid}/settings",
            json={"settings": {"theme": "dark", "notify_email": True}},
        )
        assert r.status_code == 200
        body = client.get(f"/api/v3/tenant/tenants/{tid}/settings").json()
        assert body["settings"]["theme"] == "dark"

    def test_get_settings_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/tenant/tenants/nope/settings")
        assert r.status_code == 404

    def test_update_settings_unknown(self, client: TestClient) -> None:
        r = client.put(
            "/api/v3/tenant/tenants/nope/settings",
            json={"settings": {}},
        )
        assert r.status_code == 404


class TestDomainsAndExport:
    def test_add_domain(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        r = client.post(
            f"/api/v3/tenant/tenants/{tid}/domains",
            json={"domain": "  ACME.Example.  "},
        )
        assert r.status_code == 200
        assert r.json()["domain"] == "acme.example"
        assert "acme.example" in tenant_module._domains[tid]
        # Malformed hostnames (spaces, paths, single-label, leading hyphen) must be refused.
        for bad in ("not a domain", "evil.example/path", "localhost", "-bad.example"):
            refused = client.post(
                f"/api/v3/tenant/tenants/{tid}/domains",
                json={"domain": bad},
            )
            assert refused.status_code == 400

    def test_add_domain_duplicate_same_tenant(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        client.post(
            f"/api/v3/tenant/tenants/{tid}/domains",
            json={"domain": "acme.example"},
        )
        r = client.post(
            f"/api/v3/tenant/tenants/{tid}/domains",
            json={"domain": "ACME.EXAMPLE"},
        )
        assert r.status_code == 400

    def test_add_domain_duplicate_other_tenant(self, client: TestClient) -> None:
        tid1 = _create_tenant(client)
        tid2 = _create_tenant(client, "Beta")
        client.post(
            f"/api/v3/tenant/tenants/{tid1}/domains",
            json={"domain": "acme.example"},
        )
        r = client.post(
            f"/api/v3/tenant/tenants/{tid2}/domains",
            json={"domain": "ACME.EXAMPLE."},
        )
        assert r.status_code == 400

    def test_add_domain_unknown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/tenant/tenants/nope/domains",
            json={"domain": "acme.example"},
        )
        assert r.status_code == 404

    def test_remove_domain(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        client.post(
            f"/api/v3/tenant/tenants/{tid}/domains",
            json={"domain": "acme.example"},
        )
        r = client.delete(f"/api/v3/tenant/tenants/{tid}/domains/ACME.EXAMPLE.")
        assert r.status_code == 200

    def test_remove_domain_not_found(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        r = client.delete(f"/api/v3/tenant/tenants/{tid}/domains/no-domain")
        assert r.status_code == 404

    def test_remove_domain_unknown_tenant(self, client: TestClient) -> None:
        r = client.delete("/api/v3/tenant/tenants/nope/domains/x.example")
        assert r.status_code == 404

    def test_export_tenant_data(self, client: TestClient) -> None:
        tid = _create_tenant(client)
        client.post(
            f"/api/v3/tenant/tenants/{tid}/members",
            json={"email": "a@x.test", "display_name": "A"},
        )
        client.post(
            f"/api/v3/tenant/tenants/{tid}/domains",
            json={"domain": "acme.example"},
        )
        r = client.post(f"/api/v3/tenant/tenants/{tid}/export")
        assert r.status_code == 200
        body = r.json()
        assert body["tenant"]["id"] == tid
        assert len(body["members"]) == 1
        assert "acme.example" in body["domains"]

        alice_headers = {"Authorization": f"Bearer {create_token('erase_alice', _AUTH_SECRET)}"}
        bob_headers = {"Authorization": f"Bearer {create_token('erase_bob', _AUTH_SECRET)}"}
        t_full = client.post(
            "/api/v3/tenant/tenants",
            json={"name": "Alice Full", "contact_email": "a@acme.test", "tier": "professional"},
            headers=alice_headers,
        ).json()["tenant"]["id"]
        assert (
            client.put(
                f"/api/v3/tenant/tenants/{t_full}/branding",
                json={"organization_name": "Alice Org", "theme_mode": "dark"},
                headers=alice_headers,
            ).status_code
            == 200
        )
        assert (
            client.put(
                f"/api/v3/tenant/tenants/{t_full}/settings",
                json={"settings": {"locale": "en-GB"}},
                headers=alice_headers,
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v3/tenant/tenants/{t_full}/domains",
                json={"domain": "alpha.acme.example"},
                headers=alice_headers,
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v3/tenant/tenants/{t_full}/domains",
                json={"domain": "beta.acme.example"},
                headers=alice_headers,
            ).status_code
            == 200
        )
        mid_alice = client.post(
            f"/api/v3/tenant/tenants/{t_full}/members",
            json={"email": "m@alice.test", "display_name": "Alice Member", "role": "staff"},
            headers=alice_headers,
        ).json()["member"]["id"]
        t_bare = client.post(
            "/api/v3/tenant/tenants",
            json={"name": "Alice Bare", "contact_email": "b@acme.test", "tier": "basic"},
            headers=alice_headers,
        ).json()["tenant"]["id"]
        tenant_module._owners["tnt_dangling"] = "erase_alice"

        t_bob = client.post(
            "/api/v3/tenant/tenants",
            json={"name": "Bob Clinic", "contact_email": "bob@acme.test", "tier": "professional"},
            headers=bob_headers,
        ).json()["tenant"]["id"]
        mid_bob = client.post(
            f"/api/v3/tenant/tenants/{t_bob}/members",
            json={"email": "m@bob.test", "display_name": "Bob Member", "role": "staff"},
            headers=bob_headers,
        ).json()["member"]["id"]

        removed = tenant_module.erase_user_data("erase_alice")
        assert removed > 0
        assert "tnt_dangling" not in tenant_module._owners
        assert t_full not in tenant_module._tenants
        assert t_bare not in tenant_module._tenants
        assert t_full not in tenant_module._branding
        assert t_full not in tenant_module._settings
        assert t_full not in tenant_module._domains
        assert mid_alice not in tenant_module._members
        assert t_bob in tenant_module._tenants
        assert mid_bob in tenant_module._members
        assert all(e["tenant_id"] not in {t_full, t_bare} for e in tenant_module._audit_log)
        assert any(e["tenant_id"] == t_bob for e in tenant_module._audit_log)
        assert tenant_module.erase_user_data("erase_alice") == 0

    def test_export_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/tenant/tenants/nope/export")
        assert r.status_code == 404
