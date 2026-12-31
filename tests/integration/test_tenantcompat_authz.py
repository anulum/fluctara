# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-tenant Compat Route Authorisation Tests
"""Cross-user authorisation for the /api/v3/tenant/* compat routes.

Every tenant is bound to the account that created it, and every route acts
only on tenants that account owns. A second authenticated caller ("attacker")
must never see, read, mutate, or export another account's tenant: a tenant it
does not own is indistinguishable from a missing one (404, or the conflated 400
for suspend/reactivate), so tenant ids cannot be probed. The single-owner
contract test suite (test_tenant_compat_routes.py) still passes because its
calls all run as one user, who owns everything it touches.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.tenantcompat as tenant_module
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app


def _client(user_id: str) -> TestClient:
    # Tenant compat state is module-global, so distinct callers differ only by
    # their bearer-token subject.
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture
def owner() -> TestClient:
    return _client("owner-user")


@pytest.fixture
def attacker() -> TestClient:
    return _client("attacker-user")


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


def _create(client: TestClient, name: str = "Owned Clinic", tier: str = "professional") -> str:
    r = client.post(
        "/api/v3/tenant/tenants",
        json={"name": name, "contact_email": "ops@owned.test", "tier": tier},
    )
    assert r.status_code == 200, r.text
    tid: str = r.json()["tenant"]["id"]
    return tid


def _add_member(client: TestClient, tid: str, email: str = "coord@owned.test") -> str:
    r = client.post(
        f"/api/v3/tenant/tenants/{tid}/members",
        json={"email": email, "display_name": "Coordinator", "role": "admin"},
    )
    assert r.status_code == 200, r.text
    mid: str = r.json()["member"]["id"]
    return mid


class TestListScoping:
    def test_list_shows_only_owned_tenants(self, owner: TestClient, attacker: TestClient) -> None:
        owned = _create(owner, "Owner Co")
        others = _create(attacker, "Attacker Co")
        owner_list = {t["id"] for t in owner.get("/api/v3/tenant/tenants").json()["tenants"]}
        attacker_list = {t["id"] for t in attacker.get("/api/v3/tenant/tenants").json()["tenants"]}
        assert owned in owner_list and others not in owner_list
        assert others in attacker_list and owned not in attacker_list

    def test_status_counts_are_operator_only(
        self, owner: TestClient, attacker: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A tenant total is platform state: a member account cannot read it."""
        _create(owner)
        assert attacker.get("/api/v3/tenant/status").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "tenant-platform-operator")
        body = _as("tenant-platform-operator").get("/api/v3/tenant/status").json()
        assert body["total_tenants"] == 1
        assert "tenants" not in body


class TestReadRoutesRefuseNonOwner:
    @pytest.mark.parametrize(
        "method_path",
        [
            ("get", "/api/v3/tenant/tenants/{tid}"),
            ("get", "/api/v3/tenant/tenants/{tid}/branding"),
            ("get", "/api/v3/tenant/tenants/{tid}/members"),
            ("get", "/api/v3/tenant/tenants/{tid}/usage"),
            ("get", "/api/v3/tenant/tenants/{tid}/audit"),
            ("get", "/api/v3/tenant/tenants/{tid}/settings"),
        ],
    )
    def test_non_owner_read_is_404(
        self, owner: TestClient, attacker: TestClient, method_path: tuple[str, str]
    ) -> None:
        tid = _create(owner)
        method, path = method_path
        r = getattr(attacker, method)(path.format(tid=tid))
        assert r.status_code == 404

    def test_export_refuses_non_owner_and_leaks_no_pii(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        tid = _create(owner)
        _add_member(owner, tid, "patient-coordinator@owned.test")
        owner.post(f"/api/v3/tenant/tenants/{tid}/domains", json={"domain": "owned.example"})
        r = attacker.post(f"/api/v3/tenant/tenants/{tid}/export")
        assert r.status_code == 404
        assert "patient-coordinator@owned.test" not in r.text
        assert "owned.example" not in r.text

    def test_owner_export_still_returns_full_record(self, owner: TestClient) -> None:
        tid = _create(owner)
        _add_member(owner, tid)
        body = owner.post(f"/api/v3/tenant/tenants/{tid}/export").json()
        assert body["tenant"]["id"] == tid
        assert len(body["members"]) == 1


class TestMutatingRoutesRefuseNonOwner:
    """Keep another account's tenant and its settings inaccessible."""

    def test_non_owner_update_is_404(self, owner: TestClient, attacker: TestClient) -> None:
        tid = _create(owner)
        r = attacker.put(f"/api/v3/tenant/tenants/{tid}", json={"name": "Hijacked"})
        assert r.status_code == 404
        assert owner.get(f"/api/v3/tenant/tenants/{tid}").json()["name"] == "Owned Clinic"

    def test_non_owner_branding_update_is_404(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        tid = _create(owner)
        r = attacker.put(
            f"/api/v3/tenant/tenants/{tid}/branding",
            json={"organization_name": "Evil", "theme_mode": "dark"},
        )
        assert r.status_code == 404

    def test_non_owner_settings_write_is_404(self, owner: TestClient, attacker: TestClient) -> None:
        tid = _create(owner)
        r = attacker.put(
            f"/api/v3/tenant/tenants/{tid}/settings", json={"settings": {"pwned": True}}
        )
        assert r.status_code == 404
        assert owner.get(f"/api/v3/tenant/tenants/{tid}/settings").json()["settings"] == {}

    def test_non_owner_add_member_is_404(self, owner: TestClient, attacker: TestClient) -> None:
        tid = _create(owner)
        r = attacker.post(
            f"/api/v3/tenant/tenants/{tid}/members",
            json={"email": "x@y.z", "display_name": "X", "role": "owner"},
        )
        assert r.status_code == 404
        assert owner.get(f"/api/v3/tenant/tenants/{tid}/members").json()["count"] == 0

    def test_non_owner_cannot_escalate_or_remove_a_members_role(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        tid = _create(owner)
        mid = _add_member(owner, tid)
        assert (
            attacker.put(
                f"/api/v3/tenant/tenants/{tid}/members/{mid}/role", json={"role": "owner"}
            ).status_code
            == 404
        )
        assert attacker.delete(f"/api/v3/tenant/tenants/{tid}/members/{mid}").status_code == 404
        assert tenant_module._members[mid]["role"] == "admin"

    def test_non_owner_domain_add_and_remove_are_404(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        """A refused domain change leaves the owner's existing domain in place."""
        tid = _create(owner)
        owner.post(f"/api/v3/tenant/tenants/{tid}/domains", json={"domain": "owned.example"})
        assert (
            attacker.post(
                f"/api/v3/tenant/tenants/{tid}/domains", json={"domain": "evil.example"}
            ).status_code
            == 404
        )
        assert (
            attacker.delete(f"/api/v3/tenant/tenants/{tid}/domains/owned.example").status_code
            == 404
        )
        assert set(tenant_module._domains[tid]) == {"owned.example"}
        exported = owner.post(f"/api/v3/tenant/tenants/{tid}/export")
        assert exported.status_code == 200
        assert exported.json()["domains"] == ["owned.example"]


class TestSuspendReactivateConflate400:
    def test_non_owner_suspend_is_400_like_missing(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        tid = _create(owner)
        # A non-owned tenant yields the same 400 as an unknown id, so existence
        # is not disclosed, and the victim tenant stays active.
        assert attacker.post(f"/api/v3/tenant/tenants/{tid}/suspend", json={}).status_code == 400
        assert attacker.post("/api/v3/tenant/tenants/nope/suspend", json={}).status_code == 400
        assert owner.get(f"/api/v3/tenant/tenants/{tid}").json()["status"] == "active"

    def test_non_owner_reactivate_is_400_like_missing(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        tid = _create(owner)
        owner.post(f"/api/v3/tenant/tenants/{tid}/suspend", json={})
        assert attacker.post(f"/api/v3/tenant/tenants/{tid}/reactivate").status_code == 400
        assert owner.get(f"/api/v3/tenant/tenants/{tid}").json()["status"] == "suspended"


class TestOwnerPathsUnaffected:
    def test_owner_full_lifecycle_still_works(self, owner: TestClient) -> None:
        tid = _create(owner)
        assert owner.get(f"/api/v3/tenant/tenants/{tid}").status_code == 200
        assert (
            owner.put(f"/api/v3/tenant/tenants/{tid}", json={"name": "Renamed"}).status_code == 200
        )
        assert owner.post(f"/api/v3/tenant/tenants/{tid}/suspend", json={}).status_code == 200
        assert owner.post(f"/api/v3/tenant/tenants/{tid}/reactivate").status_code == 200

    def test_missing_tenant_contract_preserved(self, owner: TestClient) -> None:
        assert owner.get("/api/v3/tenant/tenants/nope").status_code == 404
        assert owner.post("/api/v3/tenant/tenants/nope/suspend", json={}).status_code == 400
