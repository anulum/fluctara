# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Multitenant ORM
"""Tests for the persistence-backed multitenant engine.

Covers tenant creation, lookup with the not-found return and listing, member
addition and per-user listing, and tenant config set and lookup with the
not-found return. Uses the in-memory backend (db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.multitenant.orm_engine import ORMMultitenantEngine


def _eng() -> ORMMultitenantEngine:
    return ORMMultitenantEngine(db=None)


class TestTenants:
    def test_create_get_list(self):
        eng = _eng()
        tenant = eng.create_tenant("Acme", "owner1")
        assert eng.get_tenant(tenant["tenant_id"])["name"] == "Acme"
        assert len(eng.list_tenants()) == 1

    def test_get_missing(self):
        assert _eng().get_tenant("nope") is None


class TestMembers:
    def test_add_and_list(self):
        eng = _eng()
        tenant = eng.create_tenant("Acme", "owner1")
        member = eng.add_member(tenant["tenant_id"], "u2", role="admin")
        assert member["role"] == "admin"
        assert len(eng.list_members("u2")) == 1


class TestConfig:
    def test_set_and_get(self):
        eng = _eng()
        tenant = eng.create_tenant("Acme", "owner1")
        eng.set_tenant_config(tenant["tenant_id"], {"theme": "dark"})
        assert eng.get_tenant_config(tenant["tenant_id"])["config"]["theme"] == "dark"

    def test_get_missing(self):
        assert _eng().get_tenant_config("nope") is None
