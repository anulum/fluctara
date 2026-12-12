# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Multitenant ORM
"""Tests for the persistence-backed tenant store.

Covers tenant creation, lookup with the not-found return and listing, member
addition and per-user listing, and tenant config set and lookup with the
not-found return. Uses the in-memory backend (db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.multitenant.orm_tenants import ORMTenantStore
from tests.unit._optional import must


def _eng() -> ORMTenantStore:
    return ORMTenantStore(db=None)


class TestTenants:
    def test_create_get_list(self) -> None:
        eng = _eng()
        tenant = eng.create_tenant("Acme", "owner1")
        assert must(eng.get_tenant(tenant["tenant_id"]))["name"] == "Acme"
        assert len(eng.list_tenants()) == 1

    def test_get_missing(self) -> None:
        assert _eng().get_tenant("nope") is None


class TestVisibility:
    def test_visible_to_returns_owned_and_member_tenants_only(self) -> None:
        eng = _eng()
        owned = eng.create_tenant("Owned", "alice")["tenant_id"]
        member_of = eng.create_tenant("MemberOf", "bob")["tenant_id"]
        _other = eng.create_tenant("Stranger", "carol")["tenant_id"]
        eng.add_member(member_of, "alice", role="member")

        visible = {t["tenant_id"] for t in eng.list_tenants_visible_to("alice")}
        assert visible == {owned, member_of}
        # A tenant alice neither owns nor belongs to is not visible.
        assert _other not in visible

        # Memberships beyond the default 100-row entity cap remain visible.
        for idx in range(105):
            extra = eng.create_tenant(f"Extra-{idx}", "bob")["tenant_id"]
            eng.add_member(extra, "alice", role="member")
        all_visible = eng.list_tenants_visible_to("alice", limit=200)
        assert len(all_visible) == 107
        assert extra in {t["tenant_id"] for t in all_visible}

    def test_visible_to_is_empty_for_an_unrelated_user(self) -> None:
        eng = _eng()
        eng.create_tenant("Owned", "alice")
        assert eng.list_tenants_visible_to("nobody") == []

    def test_visible_to_deduplicates_when_owner_is_also_a_member(self) -> None:
        eng = _eng()
        tid = eng.create_tenant("Both", "alice")["tenant_id"]
        eng.add_member(tid, "alice", role="admin")
        visible = eng.list_tenants_visible_to("alice")
        assert [t["tenant_id"] for t in visible] == [tid]

    def test_visible_to_skips_an_orphan_member_row(self) -> None:
        # Deleting a tenant cascades its member rows and config; an orphan
        # membership row pointing at a missing tenant is also skipped safely.
        eng = _eng()
        tid = eng.create_tenant("Doomed", "bob")["tenant_id"]
        mid = eng.add_member(tid, "alice", role="member")["member_id"]
        eng.set_tenant_config(tid, {"theme": "dark"})
        assert eng.delete_tenant(tid) is True
        assert eng.get_member(mid) is None
        assert eng.get_tenant_config(tid) is None
        eng.add_member("ghost-tenant", "alice", role="member")
        assert eng.list_tenants_visible_to("alice") == []


class TestTenantUpdateDelete:
    def test_update_tenant_persists_the_merge(self) -> None:
        eng = _eng()
        created = eng.create_tenant("Acme", "owner1")
        tid = created["tenant_id"]
        created_at = created["created_at"]
        updated = eng.update_tenant(
            tid,
            {
                "name": "Acme Renamed",
                "plan": "pro",
                "tenant_id": "tampered",
                "created_at": "1999-01-01T00:00:00+00:00",
                "owner_id": "",
            },
        )
        assert updated is not None
        assert updated["name"] == "Acme Renamed"
        # The change is durable, not just returned, and immutable fields survive.
        reloaded = must(eng.get_tenant(tid))
        assert reloaded["name"] == "Acme Renamed"
        assert reloaded["plan"] == "pro"
        assert reloaded["tenant_id"] == tid
        assert reloaded["created_at"] == created_at
        assert reloaded["owner_id"] == "owner1"
        # Valid ownership transfer syncs both payload and visibility scope.
        transferred = must(eng.update_tenant(tid, {"owner_id": "owner2"}))
        assert transferred["owner_id"] == "owner2"
        assert eng.list_tenants_visible_to("owner1") == []
        assert [t["tenant_id"] for t in eng.list_tenants_visible_to("owner2")] == [tid]

    def test_update_missing_tenant_returns_none(self) -> None:
        assert _eng().update_tenant("nope", {"name": "x"}) is None

    def test_delete_tenant(self) -> None:
        eng = _eng()
        tid = eng.create_tenant("Acme", "owner1")["tenant_id"]
        assert eng.delete_tenant(tid) is True
        assert eng.get_tenant(tid) is None
        assert eng.delete_tenant(tid) is False


class TestMembers:
    def test_add_and_list(self) -> None:
        eng = _eng()
        tenant = eng.create_tenant("Acme", "owner1")
        other = eng.create_tenant("Busy", "owner2")
        for idx in range(105):
            eng.add_member(other["tenant_id"], f"other-{idx}", role="member")
        member = eng.add_member(tenant["tenant_id"], "u2", role="admin")
        assert member["role"] == "admin"
        # Filtering happens before limit so busy sibling tenants cannot hide members.
        members = eng.list_members(tenant["tenant_id"])
        assert [m["member_id"] for m in members] == [member["member_id"]]
        assert len(eng.list_members(other["tenant_id"], limit=None)) == 105
        # A different tenant sees none of this tenant's members.
        assert eng.list_members("other-tenant") == []

    def test_member_mutations_are_tenant_scoped(self) -> None:
        eng = _eng()
        t1 = eng.create_tenant("T1", "o1")["tenant_id"]
        t2 = eng.create_tenant("T2", "o2")["tenant_id"]
        mid = eng.add_member(t1, "u", role="member")["member_id"]
        # Another tenant can neither re-role nor remove t1's member.
        assert eng.update_member_role(t2, mid, "admin") is None
        assert eng.remove_member(t2, mid) is False
        assert must(eng.get_member(mid))["role"] == "member"
        # The owning tenant can.
        assert must(eng.update_member_role(t1, mid, "admin"))["role"] == "admin"
        assert eng.remove_member(t1, mid) is True
        assert eng.get_member(mid) is None


class TestConfig:
    def test_set_and_get(self) -> None:
        eng = _eng()
        tenant = eng.create_tenant("Acme", "owner1")
        eng.set_tenant_config(tenant["tenant_id"], {"theme": "dark"})
        assert must(eng.get_tenant_config(tenant["tenant_id"]))["config"]["theme"] == "dark"

    def test_get_missing(self) -> None:
        assert _eng().get_tenant_config("nope") is None


def test_usage_is_private_to_metering_and_removed_with_the_tenant() -> None:
    """Ensure updates and returned objects cannot rewrite committed metering history."""
    eng = _eng()
    tenant = eng.create_tenant("Studio", "owner")
    tid = tenant["tenant_id"]
    assert eng.get_usage(tid) == {}
    totals = must(eng.record_usage(tid, "owner", "sessions"))
    totals.clear()
    eng.get_usage(tid).clear()
    eng.get_audit_log(tid)[0]["details"].clear()
    assert eng.get_usage(tid) == {"sessions": 1}
    assert eng.get_audit_log(tid)[0]["details"]["total"] == 1
    assert eng.update_tenant(tid, {"_usage_meter": {}}) == tenant
    assert eng.get_tenant(tid) == tenant
    assert eng.list_tenants() == [tenant]
    assert eng.list_tenants_visible_to("owner") == [tenant]
    assert eng.record_usage(tid, "owner", "minutes", 3) == {"sessions": 1, "minutes": 3}
    assert eng.delete_tenant(tid)
    assert eng.record_usage(tid, "owner", "sessions") is None
    assert eng.get_usage(tid) == {}
    assert eng.get_audit_log(tid) == []


def test_usage_history_rolls_over_without_resetting_the_total() -> None:
    """Retain the latest 500 deltas while counting every accepted increment."""
    eng = _eng()
    tid = eng.create_tenant("Studio", "owner")["tenant_id"]
    for _ in range(502):
        eng.record_usage(tid, "owner", "sessions")
    history = eng.get_audit_log(tid, 500)
    assert [event["details"]["total"] for event in history] == list(range(3, 503))
    assert len({event["entry_id"] for event in history}) == 500
    assert eng.get_usage(tid) == {"sessions": 502}
