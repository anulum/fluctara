# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Multitenant
"""Exercise in-memory tenant lifecycle, membership, metering and audit semantics."""

from __future__ import annotations

from fluctara.multitenant.suite import MultitenantSuite


def test_create_tenant() -> None:
    """Check that the starter plan supplies its member limit at creation."""
    eng = MultitenantSuite()
    t = eng.create_tenant("Acme", "acme", plan="starter")
    assert t.tenant_id
    assert t.name == "Acme"
    assert t.slug == "acme"
    assert t.plan == "starter"
    assert t.max_members == 20


def test_create_tenant_with_owner() -> None:
    """Verify that specifying an owner creates one owner membership."""
    eng = MultitenantSuite()
    t = eng.create_tenant("Org", "org", owner_user_id="u1")
    members = eng.list_members(t.tenant_id)
    assert len(members) == 1
    assert members[0]["role"] == "owner"


def test_get_tenant() -> None:
    """Distinguish a stored tenant from an unknown identifier."""
    eng = MultitenantSuite()
    t = eng.create_tenant("X", "x")
    result = eng.get_tenant(t.tenant_id)
    assert result is not None
    assert result["name"] == "X"
    assert eng.get_tenant("nonexistent") is None


def test_list_tenants() -> None:
    """List both tenants registered in the same suite."""
    eng = MultitenantSuite()
    eng.create_tenant("A", "a")
    eng.create_tenant("B", "b")
    assert len(eng.list_tenants()) == 2


def test_update_tenant() -> None:
    """Apply a plan and branding change, then check that omitted fields survive."""
    eng = MultitenantSuite()
    t = eng.create_tenant("Old", "old", plan="free")
    updated = eng.update_tenant(
        t.tenant_id,
        name="New",
        plan="professional",
        branding={"color": "#ff0000"},
        custom_domain="custom.example.com",
    )
    assert updated is not None
    assert updated.name == "New"
    assert updated.plan == "professional"
    assert updated.max_members == 100
    assert updated.branding["color"] == "#ff0000"
    assert updated.custom_domain == "custom.example.com"
    unchanged = eng.update_tenant(t.tenant_id)
    assert unchanged is updated
    assert unchanged.name == "New"
    assert unchanged.plan == "professional"
    assert unchanged.branding == {"color": "#ff0000"}
    assert unchanged.custom_domain == "custom.example.com"
    assert eng.update_tenant("nonexistent") is None


def test_delete_tenant() -> None:
    """Report whether a tenant was present when deletion was requested."""
    eng = MultitenantSuite()
    t = eng.create_tenant("Del", "del")
    assert eng.delete_tenant(t.tenant_id) is True
    assert eng.get_tenant(t.tenant_id) is None
    assert eng.delete_tenant("nonexistent") is False


def test_add_member() -> None:
    """Create an administrator only for an existing tenant."""
    eng = MultitenantSuite()
    t = eng.create_tenant("T", "t")
    m = eng.add_member(t.tenant_id, "u1", "admin")
    assert m is not None
    assert m.role == "admin"
    assert eng.add_member("nonexistent", "u1") is None


def test_list_members() -> None:
    """List the two memberships added to one tenant."""
    eng = MultitenantSuite()
    t = eng.create_tenant("T", "t")
    eng.add_member(t.tenant_id, "u1")
    eng.add_member(t.tenant_id, "u2")
    members = eng.list_members(t.tenant_id)
    assert len(members) == 2


def test_remove_member() -> None:
    """Report a removal only on the first request for the same member."""
    eng = MultitenantSuite()
    t = eng.create_tenant("T", "t")
    eng.add_member(t.tenant_id, "u1")
    assert eng.remove_member(t.tenant_id, "u1") is True
    assert len(eng.list_members(t.tenant_id)) == 0
    assert eng.remove_member(t.tenant_id, "u1") is False


def test_update_member_role() -> None:
    """Promote a member without creating a membership for an unknown user."""
    eng = MultitenantSuite()
    t = eng.create_tenant("T", "t")
    eng.add_member(t.tenant_id, "u1", "member")
    updated = eng.update_member_role(t.tenant_id, "u1", "admin")
    assert updated is not None
    assert updated.role == "admin"
    assert eng.update_member_role(t.tenant_id, "ghost", "admin") is None


def test_record_usage() -> None:
    """Accumulate two usage increments and refuse to meter an absent tenant."""
    eng = MultitenantSuite()
    t = eng.create_tenant("T", "t")
    u1 = eng.record_usage(t.tenant_id, "sessions", 5.0)
    assert u1["sessions"] == 5.0
    u2 = eng.record_usage(t.tenant_id, "sessions", 3.0)
    assert u2["sessions"] == 8.0
    assert eng.record_usage("nonexistent", "x") == {}


def test_get_usage() -> None:
    """Read a recorded usage count and the empty result for a missing tenant."""
    eng = MultitenantSuite()
    t = eng.create_tenant("T", "t")
    eng.record_usage(t.tenant_id, "api_calls", 100)
    usage = eng.get_usage(t.tenant_id)
    assert usage["api_calls"] == 100
    assert eng.get_usage("nonexistent") == {}


def test_audit_log() -> None:
    """Track creation and membership changes in the tenant history."""
    eng = MultitenantSuite()
    t = eng.create_tenant("T", "t", owner_user_id="u1")
    eng.add_member(t.tenant_id, "u2", "member")
    eng.remove_member(t.tenant_id, "u2")
    log = eng.get_audit_log(t.tenant_id)
    actions = [e["action"] for e in log]
    assert "create_tenant" in actions
    assert "add_member" in actions
    assert "remove_member" in actions


def test_plan_limits_enterprise() -> None:
    """Check the unlimited member marker for the enterprise plan."""
    eng = MultitenantSuite()
    t = eng.create_tenant("E", "e", plan="enterprise")
    assert t.max_members == -1


def test_delete_keeps_the_other_membership_and_usage_of_a_shared_user() -> None:
    """Deleting one organisation must leave the same user's other tenant intact."""
    suite = MultitenantSuite()
    first = suite.create_tenant("First", "first", owner_user_id="shared")
    second = suite.create_tenant("Second", "second")
    member = suite.add_member(second.tenant_id, "shared", "practitioner")
    assert member is not None
    suite.record_usage(first.tenant_id, "sessions", 5)
    suite.record_usage(second.tenant_id, "sessions", 2)
    history = suite.get_audit_log(second.tenant_id)

    assert suite.delete_tenant(first.tenant_id)
    assert suite.list_members(first.tenant_id) == []
    assert suite.get_usage(first.tenant_id) == {}
    (remaining,) = suite.list_members(second.tenant_id)
    assert remaining["member_id"] == member.member_id
    assert remaining["role"] == "practitioner"
    assert suite.get_usage(second.tenant_id) == {"sessions": 2}
    assert suite.get_audit_log(second.tenant_id) == history


def test_branding_and_audit_reads_are_independent_snapshots() -> None:
    """Check partial branding updates and protect retained history from reader edits."""
    suite = MultitenantSuite()
    tenant = suite.create_tenant("Studio", "studio")
    key = tenant.tenant_id
    suite.update_tenant(key, branding={"theme": "dark", "logo": "wave"})
    snapshot = suite.get_tenant(key)
    assert snapshot is not None
    suite.update_tenant(key, branding={"theme": "light"})
    assert snapshot["branding"] == {"theme": "dark", "logo": "wave"}
    snapshot["branding"].clear()
    assert tenant.branding == {"theme": "light", "logo": "wave"}

    suite.add_member(key, "listener")
    suite.update_member_role(key, "listener", "practitioner")
    joined, promoted = suite.get_audit_log(key, limit=2)
    assert joined["action"] == "add_member"
    assert promoted["action"] == "update_role"
    promoted["details"].clear()
    assert suite.get_audit_log(key, limit=1)[0]["details"] == {"role": "practitioner"}
