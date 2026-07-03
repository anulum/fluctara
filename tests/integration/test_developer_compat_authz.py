# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Developer Portal Compat Authorisation Tests
"""Two-token authorisation tests for the /api/v3/developer/* key store.

These reproduce the cross-tenant key enumeration / tampering defect and
prove its closure: the module-global ``_keys`` store had no owner concept,
so any authenticated caller could list, read the usage of, and revoke every
other caller's API key by ``key_id``. Each key now records its ``owner`` and
every list/revoke/usage route is scoped to the caller — a foreign or unknown
``key_id`` is an indistinguishable 404.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.developercompat as dev_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    # Header-less: every request carries its own bearer so we can wield two
    # distinct identities against the surface.
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    dev_module._keys.clear()
    dev_module._catalogue_cache = None


def _auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


ALICE = _auth("alice-real-id")
MALLORY = _auth("mallory-real-id")


def _create(client: TestClient, headers: dict[str, str], name: str, tier: str = "free") -> str:
    r = client.post(
        "/api/v3/developer/keys",
        json={"name": name, "tier": tier},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return str(r.json()["key_id"])


class TestListKeysScopedToOwner:
    def test_list_returns_only_own_keys(self, client: TestClient) -> None:
        _create(client, ALICE, "alice-a")
        _create(client, ALICE, "alice-b")
        _create(client, MALLORY, "mallory-a", tier="pro")

        alice_keys = client.get("/api/v3/developer/keys", headers=ALICE).json()["keys"]
        mallory_keys = client.get("/api/v3/developer/keys", headers=MALLORY).json()["keys"]

        assert {k["name"] for k in alice_keys} == {"alice-a", "alice-b"}
        assert {k["name"] for k in mallory_keys} == {"mallory-a"}

    def test_caller_with_no_keys_sees_empty_even_when_store_populated(
        self, client: TestClient
    ) -> None:
        _create(client, ALICE, "alice-only")
        # A third identity that created nothing must see an empty list, not
        # the store-wide dump the pre-fix route returned.
        bob = _auth("bob-real-id")
        assert client.get("/api/v3/developer/keys", headers=bob).json() == {"keys": []}

    def test_list_never_leaks_owner_field(self, client: TestClient) -> None:
        _create(client, ALICE, "alice-a")
        keys = client.get("/api/v3/developer/keys", headers=ALICE).json()["keys"]
        assert keys and all("owner" not in k for k in keys)


class TestRevokeRequiresOwnership:
    def test_cannot_revoke_foreign_key(self, client: TestClient) -> None:
        kid = _create(client, ALICE, "alice-prod")
        r = client.post(
            "/api/v3/developer/keys/revoke",
            json={"key_id": kid},
            headers=MALLORY,
        )
        assert r.status_code == 404
        # Alice's key is untouched.
        assert dev_module._keys[kid]["revoked"] is False

    def test_owner_can_revoke_own_key(self, client: TestClient) -> None:
        kid = _create(client, ALICE, "alice-prod")
        r = client.post(
            "/api/v3/developer/keys/revoke",
            json={"key_id": kid},
            headers=ALICE,
        )
        assert r.status_code == 200
        assert r.json() == {"status": "revoked", "key_id": kid}
        assert dev_module._keys[kid]["revoked"] is True


class TestUsageRequiresOwnership:
    def test_cannot_read_foreign_key_usage(self, client: TestClient) -> None:
        kid = _create(client, ALICE, "alice-prod", tier="pro")
        r = client.get(f"/api/v3/developer/keys/{kid}/usage", headers=MALLORY)
        assert r.status_code == 404

    def test_owner_reads_own_key_usage(self, client: TestClient) -> None:
        kid = _create(client, ALICE, "alice-prod", tier="pro")
        body = client.get(f"/api/v3/developer/keys/{kid}/usage", headers=ALICE).json()
        assert body["key_id"] == kid
        assert body["tier"] == "pro"
        assert "owner" not in body

    def test_create_response_never_leaks_owner(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/developer/keys",
            json={"name": "alice-a", "tier": "free"},
            headers=ALICE,
        )
        assert "owner" not in r.json()
