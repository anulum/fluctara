# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.multitenant.engine import MultitenantEngine


def test_create_tenant():
    eng = MultitenantEngine()
    t = eng.create_tenant("Acme", "acme", plan="starter")
    assert t.tenant_id
    assert t.name == "Acme"
    assert t.slug == "acme"
    assert t.plan == "starter"
    assert t.max_members == 20


def test_create_tenant_with_owner():
    eng = MultitenantEngine()
    t = eng.create_tenant("Org", "org", owner_user_id="u1")
    members = eng.list_members(t.tenant_id)
    assert len(members) == 1
    assert members[0]["role"] == "owner"


def test_get_tenant():
    eng = MultitenantEngine()
    t = eng.create_tenant("X", "x")
    result = eng.get_tenant(t.tenant_id)
    assert result is not None
    assert result["name"] == "X"
    assert eng.get_tenant("nonexistent") is None


def test_list_tenants():
    eng = MultitenantEngine()
    eng.create_tenant("A", "a")
    eng.create_tenant("B", "b")
    assert len(eng.list_tenants()) == 2


def test_update_tenant():
    eng = MultitenantEngine()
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
    assert eng.update_tenant("nonexistent") is None


def test_delete_tenant():
    eng = MultitenantEngine()
    t = eng.create_tenant("Del", "del")
    assert eng.delete_tenant(t.tenant_id) is True
    assert eng.get_tenant(t.tenant_id) is None
    assert eng.delete_tenant("nonexistent") is False


def test_add_member():
    eng = MultitenantEngine()
    t = eng.create_tenant("T", "t")
    m = eng.add_member(t.tenant_id, "u1", "admin")
    assert m is not None
    assert m.role == "admin"
    assert eng.add_member("nonexistent", "u1") is None


def test_list_members():
    eng = MultitenantEngine()
    t = eng.create_tenant("T", "t")
    eng.add_member(t.tenant_id, "u1")
    eng.add_member(t.tenant_id, "u2")
    members = eng.list_members(t.tenant_id)
    assert len(members) == 2


def test_remove_member():
    eng = MultitenantEngine()
    t = eng.create_tenant("T", "t")
    eng.add_member(t.tenant_id, "u1")
    assert eng.remove_member(t.tenant_id, "u1") is True
    assert len(eng.list_members(t.tenant_id)) == 0
    assert eng.remove_member(t.tenant_id, "u1") is False


def test_update_member_role():
    eng = MultitenantEngine()
    t = eng.create_tenant("T", "t")
    eng.add_member(t.tenant_id, "u1", "member")
    updated = eng.update_member_role(t.tenant_id, "u1", "admin")
    assert updated is not None
    assert updated.role == "admin"
    assert eng.update_member_role(t.tenant_id, "ghost", "admin") is None


def test_record_usage():
    eng = MultitenantEngine()
    t = eng.create_tenant("T", "t")
    u1 = eng.record_usage(t.tenant_id, "sessions", 5.0)
    assert u1["sessions"] == 5.0
    u2 = eng.record_usage(t.tenant_id, "sessions", 3.0)
    assert u2["sessions"] == 8.0
    assert eng.record_usage("nonexistent", "x") == {}


def test_get_usage():
    eng = MultitenantEngine()
    t = eng.create_tenant("T", "t")
    eng.record_usage(t.tenant_id, "api_calls", 100)
    usage = eng.get_usage(t.tenant_id)
    assert usage["api_calls"] == 100
    assert eng.get_usage("nonexistent") == {}


def test_audit_log():
    eng = MultitenantEngine()
    t = eng.create_tenant("T", "t", owner_user_id="u1")
    eng.add_member(t.tenant_id, "u2", "member")
    eng.remove_member(t.tenant_id, "u2")
    log = eng.get_audit_log(t.tenant_id)
    actions = [e["action"] for e in log]
    assert "create_tenant" in actions
    assert "add_member" in actions
    assert "remove_member" in actions


def test_plan_limits_enterprise():
    eng = MultitenantEngine()
    t = eng.create_tenant("E", "e", plan="enterprise")
    assert t.max_members == -1
