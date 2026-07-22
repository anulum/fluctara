# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test SDK ORM
"""Tests for the persistence-backed SDK store.

Covers API key creation (secret returned once, only the prefix stored), lookup
with the not-found return, revocation with the not-found return and per-user
listing, and usage logging and listing. Uses the in-memory backend (db=None);
no Rust path.
"""

from __future__ import annotations

from fluctara.sdk.orm_store import ORMSDKStore
from tests.unit._optional import must


def _eng() -> ORMSDKStore:
    return ORMSDKStore(db=None)


class TestApiKeys:
    def test_create_returns_secret_but_stores_prefix(self) -> None:
        eng = _eng()
        result = eng.create_api_key("u1", label="cli", scopes=["read", "write"])
        assert "secret" in result
        stored = eng.get_api_key(result["key_id"])
        assert "secret" not in must(stored)
        assert must(stored)["secret_prefix"] == result["secret"][:8]
        assert must(stored)["active"] is True

    def test_get_missing(self) -> None:
        assert _eng().get_api_key("nope") is None

    def test_revoke(self) -> None:
        eng = _eng()
        key = eng.create_api_key("u1")
        revoked = eng.revoke_api_key(key["key_id"])
        assert must(revoked)["active"] is False
        assert "revoked_at" in must(revoked)

    def test_revoke_missing(self) -> None:
        assert _eng().revoke_api_key("nope") is None

    def test_list(self) -> None:
        eng = _eng()
        eng.create_api_key("u1")
        eng.create_api_key("u1")
        assert len(eng.list_api_keys("u1")) == 2


class TestUsageLogs:
    def test_log_and_list(self) -> None:
        eng = _eng()
        key = eng.create_api_key("u1")
        eng.log_usage(key["key_id"], "/api/v1/data", status_code=200)
        assert len(eng.list_usage_logs()) == 1
