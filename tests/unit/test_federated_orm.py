# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Federated ORM
"""Tests for the persistence-backed federated node store.

Covers node registration, lookup with the not-found return and listing,
deactivation with the not-found return, and sync recording and listing. Uses
the in-memory backend (db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.federated.orm_nodes import ORMFederatedNodeStore


def _eng() -> ORMFederatedNodeStore:
    return ORMFederatedNodeStore(db=None)


class TestNodes:
    def test_register_get_list(self):
        eng = _eng()
        node = eng.register_node("10.0.0.1", label="edge", capacity=100)
        assert eng.get_node(node["node_id"])["label"] == "edge"
        assert len(eng.list_nodes()) == 1

    def test_get_missing(self):
        assert _eng().get_node("nope") is None

    def test_deactivate(self):
        eng = _eng()
        node = eng.register_node("10.0.0.1")
        deactivated = eng.deactivate_node(node["node_id"])
        assert deactivated["status"] == "inactive"
        assert "deactivated_at" in deactivated

    def test_deactivate_missing(self):
        assert _eng().deactivate_node("nope") is None


class TestSyncs:
    def test_record_and_list(self):
        eng = _eng()
        sync = eng.record_sync("node-a", "node-b", records_synced=42)
        assert sync["records_synced"] == 42
        assert len(eng.list_syncs()) == 1
