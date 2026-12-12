# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Multitenant Authz
"""Per-tenant authorization for the /api/v1/tenants routes.

Regression cover for the broken-access-control defect where every tenant route
was gated only by authentication: any signed-in user could read, modify, or
delete any tenant, enumerate its members, and escalate roles. The routes now
bind ownership to the creator and require an owner/admin relationship for
mutations; unrelated callers cannot even observe a tenant's existence.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.db.engine import init_db, sqlite_url_for_path
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _client(app: FastAPI, user_id: str) -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture
def app_clients(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, TestClient]]:
    """One app on an isolated DB, with owner / attacker / member clients."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    app = create_app()
    yield {
        "owner": _client(app, "owner-user"),
        "attacker": _client(app, "attacker-user"),
        "member": _client(app, "member-user"),
    }


def _make_tenant(client: TestClient, name: str = "Acme", **body: object) -> str:
    r = client.post("/api/v1/tenants/", json={"name": name, "slug": name.lower(), **body})
    assert r.status_code == 200, r.text
    return str(r.json()["tenant_id"])


class TestOwnershipBinding:
    def test_creator_becomes_owner_and_client_owner_id_is_ignored(
        self, app_clients: dict[str, TestClient]
    ) -> None:
        r = app_clients["owner"].post(
            "/api/v1/tenants/",
            json={"name": "Acme", "slug": "acme", "owner_user_id": "attacker-user"},
        )
        assert r.status_code == 200
        # Ownership is the authenticated caller, never the client-supplied id.
        assert r.json()["owner_id"] == "owner-user"

    def test_list_is_scoped_to_the_caller(self, app_clients: dict[str, TestClient]) -> None:
        tid = _make_tenant(app_clients["owner"])
        owner_ids = {
            t["tenant_id"] for t in app_clients["owner"].get("/api/v1/tenants/").json()["tenants"]
        }
        attacker_ids = {
            t["tenant_id"]
            for t in app_clients["attacker"].get("/api/v1/tenants/").json()["tenants"]
        }
        assert tid in owner_ids
        assert tid not in attacker_ids


class TestUnrelatedCallerIsBlocked:
    def test_every_tenant_route_hides_the_tenant_from_a_stranger(
        self, app_clients: dict[str, TestClient]
    ) -> None:
        tid = _make_tenant(app_clients["owner"])
        atk = app_clients["attacker"]
        # Reads: existence is not leaked (404, not 403).
        assert atk.get(f"/api/v1/tenants/{tid}").status_code == 404
        assert atk.get(f"/api/v1/tenants/{tid}/members").status_code == 404
        assert atk.get(f"/api/v1/tenants/{tid}/usage").status_code == 404
        assert atk.get(f"/api/v1/tenants/{tid}/audit").status_code == 404
        # Mutations: likewise blocked.
        assert atk.patch(f"/api/v1/tenants/{tid}", json={"name": "Pwned"}).status_code == 404
        assert atk.delete(f"/api/v1/tenants/{tid}").status_code == 404
        assert (
            atk.post(
                f"/api/v1/tenants/{tid}/members", json={"user_id": "attacker-user", "role": "owner"}
            ).status_code
            == 404
        )

    def test_a_stranger_cannot_read_the_tenant_after_a_failed_write(
        self, app_clients: dict[str, TestClient]
    ) -> None:
        tid = _make_tenant(app_clients["owner"], name="Secret")
        app_clients["attacker"].patch(f"/api/v1/tenants/{tid}", json={"name": "Pwned"})
        # The owner's view is unchanged — the attacker's write never landed.
        assert app_clients["owner"].get(f"/api/v1/tenants/{tid}").json()["name"] == "Secret"


class TestMemberRoleBoundary:
    def test_a_plain_member_reads_but_cannot_mutate(
        self, app_clients: dict[str, TestClient]
    ) -> None:
        owner, member = app_clients["owner"], app_clients["member"]
        tid = _make_tenant(owner)
        assert (
            owner.post(
                f"/api/v1/tenants/{tid}/members",
                json={"user_id": "member-user", "role": "member"},
            ).status_code
            == 200
        )
        # The member can read the tenant and its roster.
        assert member.get(f"/api/v1/tenants/{tid}").status_code == 200
        assert member.get(f"/api/v1/tenants/{tid}/members").status_code == 200
        # But an admin-only action is forbidden (403 — existence is known now).
        assert member.patch(f"/api/v1/tenants/{tid}", json={"name": "x"}).status_code == 403
        assert (
            member.post(
                f"/api/v1/tenants/{tid}/members", json={"user_id": "x", "role": "admin"}
            ).status_code
            == 403
        )
        assert member.delete(f"/api/v1/tenants/{tid}").status_code == 403

    def test_an_admin_member_may_mutate(self, app_clients: dict[str, TestClient]) -> None:
        owner, member = app_clients["owner"], app_clients["member"]
        tid = _make_tenant(owner)
        owner.post(
            f"/api/v1/tenants/{tid}/members",
            json={"user_id": "member-user", "role": "admin"},
        )
        assert member.patch(f"/api/v1/tenants/{tid}", json={"name": "Renamed"}).status_code == 200


class TestMemberLifecycleSucceeds:
    def test_owner_updates_role_and_removes_a_real_member(
        self, app_clients: dict[str, TestClient]
    ) -> None:
        owner = app_clients["owner"]
        tid = _make_tenant(owner)
        added = owner.post(
            f"/api/v1/tenants/{tid}/members", json={"user_id": "member-user", "role": "member"}
        )
        assert added.status_code == 200
        member_id = added.json()["member_id"]
        reroled = owner.patch(f"/api/v1/tenants/{tid}/members/{member_id}/role?role=admin")
        assert reroled.status_code == 200
        assert reroled.json() == {"user_id": "member-user", "role": "admin"}
        removed = owner.delete(f"/api/v1/tenants/{tid}/members/{member_id}")
        assert removed.status_code == 200
        assert removed.json() == {"removed": True}


class TestNotFoundAfterAuthorization:
    def test_removing_an_unknown_member_is_404(self, app_clients: dict[str, TestClient]) -> None:
        owner = app_clients["owner"]
        tid = _make_tenant(owner)
        assert owner.delete(f"/api/v1/tenants/{tid}/members/nope").status_code == 404

    def test_rerole_of_an_unknown_member_is_404(self, app_clients: dict[str, TestClient]) -> None:
        owner = app_clients["owner"]
        tid = _make_tenant(owner)
        assert owner.patch(f"/api/v1/tenants/{tid}/members/nope/role?role=admin").status_code == 404

    def test_a_stranger_is_blocked_even_when_the_tenant_has_other_members(
        self, app_clients: dict[str, TestClient]
    ) -> None:
        # Exercises the role-resolution loop iterating a member that is not the
        # caller before concluding the caller has no access.
        owner, attacker = app_clients["owner"], app_clients["attacker"]
        tid = _make_tenant(owner)
        owner.post(
            f"/api/v1/tenants/{tid}/members",
            json={"user_id": "member-user", "role": "member"},
        )
        assert attacker.get(f"/api/v1/tenants/{tid}").status_code == 404


class TestConcurrentDeleteRaces:
    """A tenant (or member's tenant) can vanish between the authorization load
    and the mutation; the defensive 404 guards cover that race."""

    def test_update_races_a_delete(
        self, app_clients: dict[str, TestClient], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from fluctara.multitenant.orm_tenants import ORMTenantStore

        owner = app_clients["owner"]
        tid = _make_tenant(owner)
        monkeypatch.setattr(ORMTenantStore, "update_tenant", lambda self, t, u: None)
        assert owner.patch(f"/api/v1/tenants/{tid}", json={"name": "x"}).status_code == 404

    def test_delete_races_a_delete(
        self, app_clients: dict[str, TestClient], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from fluctara.multitenant.orm_tenants import ORMTenantStore

        owner = app_clients["owner"]
        tid = _make_tenant(owner)
        monkeypatch.setattr(ORMTenantStore, "delete_tenant", lambda self, t: False)
        assert owner.delete(f"/api/v1/tenants/{tid}").status_code == 404


class TestOwnerHappyPath:
    def test_owner_update_persists(self, app_clients: dict[str, TestClient]) -> None:
        owner = app_clients["owner"]
        tid = _make_tenant(owner)
        assert owner.patch(f"/api/v1/tenants/{tid}", json={"name": "Renamed"}).status_code == 200
        assert owner.get(f"/api/v1/tenants/{tid}").json()["name"] == "Renamed"

    def test_owner_usage_and_audit(self, app_clients: dict[str, TestClient]) -> None:
        """Reject nonfinite deltas, overflow and invalid history limits without changing state."""
        owner = app_clients["owner"]
        tid = _make_tenant(owner)
        assert owner.post(f"/api/v1/tenants/{tid}/usage?metric=sessions&value=1").status_code == 200
        assert owner.get(f"/api/v1/tenants/{tid}/usage").status_code == 200
        assert owner.get(f"/api/v1/tenants/{tid}/audit").status_code == 200
        for bad_value in ("nan", "inf", "-inf"):
            assert (
                owner.post(
                    f"/api/v1/tenants/{tid}/usage?metric=sessions&value={bad_value}"
                ).status_code
                == 422
            )
        usage = f"/api/v1/tenants/{tid}/usage"
        assert owner.post(usage, params={"metric": "bytes", "value": 1e308}).status_code == 200
        assert owner.post(usage, params={"metric": "bytes", "value": 1e308}).status_code == 422
        assert owner.get(usage).json() == {"sessions": 1.0, "bytes": 1e308}
        assert len(owner.get(f"/api/v1/tenants/{tid}/audit").json()["entries"]) == 2
        for bad_limit in (0, -1, 501):
            assert owner.get(f"/api/v1/tenants/{tid}/audit?limit={bad_limit}").status_code == 422

    def test_owner_can_delete(self, app_clients: dict[str, TestClient]) -> None:
        owner, member = app_clients["owner"], app_clients["member"]
        tid = _make_tenant(owner)
        assert (
            owner.post(
                f"/api/v1/tenants/{tid}/members",
                json={"user_id": "member-user", "role": "member"},
            ).status_code
            == 200
        )
        assert tid in {t["tenant_id"] for t in member.get("/api/v1/tenants/").json()["tenants"]}
        assert owner.delete(f"/api/v1/tenants/{tid}").status_code == 200
        # Gone — for both the owner and previously attached members.
        assert owner.get(f"/api/v1/tenants/{tid}").status_code == 404
        assert member.get(f"/api/v1/tenants/{tid}").status_code == 404
        assert tid not in {t["tenant_id"] for t in member.get("/api/v1/tenants/").json()["tenants"]}


def test_usage_survives_reopening_the_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read committed increments and the matching history from a fresh app and engine."""
    url = sqlite_url_for_path(tmp_path / "usage.db")
    try:
        with monkeypatch.context() as env:
            env.setenv("FLUCTARA_DB_URL", url)
            init_db(url)
            app = create_app()
            owner = _client(app, "owner")
            member = _client(app, "member")
            tid = _make_tenant(owner)
            root = f"/api/v1/tenants/{tid}"
            other = f"/api/v1/tenants/{_make_tenant(owner, 'Other')}"
            response = owner.post(root + "/members", json={"user_id": "member"})
            member_id = response.json()["member_id"]
            usage = root + "/usage?metric=sessions"
            assert owner.post(usage + "&value=3").json() == {"sessions": 3}
            assert member.get(root + "/usage").json() == {"sessions": 3}
            assert member.post(usage).status_code == 403
            assert owner.patch(root + f"/members/{member_id}/role?role=admin").status_code == 200
            assert member.post(usage + "&value=-0.5").json() == {"sessions": 2.5}
            assert owner.patch(root, json={"name": "Renamed"}).json()["name"] == "Renamed"

            init_db(url)
            restarted = _client(create_app(), "owner")
            assert restarted.get(root + "/usage").json() == {"sessions": 2.5}
            assert restarted.get(other + "/usage").json() == {}
            assert restarted.get(other + "/audit").json() == {"entries": []}
            history = restarted.get(root + "/audit").json()["entries"]
            assert [e["actor"] for e in history] == ["owner", "member"]
            assert all(e["tenant_id"] == tid and e["action"] == "record_usage" for e in history)
            assert history[-1]["details"] == {"metric": "sessions", "value": -0.5, "total": 2.5}
            assert restarted.get(root + "/audit?limit=1").json() == {"entries": history[-1:]}
            assert restarted.delete(root).status_code == 200
            assert restarted.get(root + "/usage").status_code == 404
            assert restarted.get(root + "/audit").status_code == 404
    finally:
        init_db()
