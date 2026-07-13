# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Hub ORM
"""Tests for the persistence-backed hub connection store.

Covers hub creation, lookup with the not-found return, listing and deletion,
and device connections with and without an owning user, disconnection and
connection listing. Uses the in-memory backend (db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.hub.orm_connections import ORMHubConnectionStore


def _eng() -> ORMHubConnectionStore:
    return ORMHubConnectionStore(db=None)


class TestHubs:
    def test_create_get_list_delete(self):
        eng = _eng()
        hub = eng.create_hub("Lab", "owner1", "desc")
        assert eng.get_hub(hub["hub_id"])["name"] == "Lab"
        assert len(eng.list_hubs()) == 1
        assert eng.delete_hub(hub["hub_id"]) is True
        assert eng.get_hub(hub["hub_id"]) is None

    def test_get_missing(self):
        assert _eng().get_hub("nope") is None


class TestConnections:
    def test_connect_with_and_without_user(self):
        eng = _eng()
        hub = eng.create_hub("Lab", "owner1")
        with_user = eng.connect(hub["hub_id"], "dev1", user_id="u1")
        without_user = eng.connect(hub["hub_id"], "dev2")
        assert with_user["user_id"] == "u1"
        assert without_user["user_id"] == ""
        assert len(eng.list_connections()) == 2

    def test_disconnect(self):
        eng = _eng()
        hub = eng.create_hub("Lab", "owner1")
        conn = eng.connect(hub["hub_id"], "dev1")
        assert eng.disconnect(conn["connection_id"]) is True
