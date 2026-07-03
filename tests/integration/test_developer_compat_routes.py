# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Developer Portal Compat Routes Tests
"""Integration tests for the 6 /api/v3/developer/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.developercompat as dev_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    dev_module._keys.clear()
    dev_module._catalogue_cache = None


class TestCatalogue:
    def test_catalogue_shape(self, client: TestClient) -> None:
        r = client.get("/api/v3/developer/catalogue")
        assert r.status_code == 200
        body = r.json()
        assert body["total_endpoints"] >= 1
        assert isinstance(body["categories"], list)
        assert isinstance(body["endpoints"], list)
        assert all(
            {"method", "path", "category", "summary", "tier_required"} <= set(e.keys())
            for e in body["endpoints"]
        )

    def test_catalogue_categories_unique_sorted(self, client: TestClient) -> None:
        body = client.get("/api/v3/developer/catalogue").json()
        cats = body["categories"]
        assert cats == sorted(set(cats))

    def test_catalogue_is_router_derived_not_three_endpoint_stub(self, client: TestClient) -> None:
        body = client.get("/api/v3/developer/catalogue").json()
        paths = {entry["path"] for entry in body["endpoints"]}
        assert body["total_endpoints"] > 50
        assert "/api/v1/sessions" in paths
        assert "/api/v4/partners" in paths


class TestKeys:
    def test_create_key_default_tier(self, client: TestClient) -> None:
        r = client.post("/api/v3/developer/keys", json={"name": "my-app"})
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "my-app"
        assert body["tier"] == "free"
        assert body["key"].startswith("sk_")
        assert body["key_id"].startswith("key_")
        assert "warning" in body
        assert "Save this key now" in body["warning"]

    def test_create_key_custom_tier(self, client: TestClient) -> None:
        r = client.post("/api/v3/developer/keys", json={"name": "premium", "tier": "pro"})
        assert r.status_code == 200
        body = r.json()
        assert body["tier"] == "pro"
        assert body["rate_limit"] == 10_000

    def test_create_key_invalid_tier(self, client: TestClient) -> None:
        r = client.post("/api/v3/developer/keys", json={"name": "x", "tier": "platinum"})
        assert r.status_code == 400
        assert "Invalid tier" in r.json()["detail"]

    def test_create_key_empty_name(self, client: TestClient) -> None:
        r = client.post("/api/v3/developer/keys", json={"name": "", "tier": "free"})
        assert r.status_code == 422

    def test_create_key_name_too_long(self, client: TestClient) -> None:
        r = client.post("/api/v3/developer/keys", json={"name": "x" * 200, "tier": "free"})
        assert r.status_code == 422

    def test_list_keys_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/developer/keys").json()
        assert body == {"keys": []}

    def test_list_keys_after_create(self, client: TestClient) -> None:
        client.post("/api/v3/developer/keys", json={"name": "k1"})
        client.post("/api/v3/developer/keys", json={"name": "k2", "tier": "starter"})
        body = client.get("/api/v3/developer/keys").json()
        assert len(body["keys"]) == 2
        names = {k["name"] for k in body["keys"]}
        assert names == {"k1", "k2"}
        for k in body["keys"]:
            assert k["key_prefix"].startswith("sk_")
            assert "key" not in k  # full key never re-exposed

    def test_revoke_key_success(self, client: TestClient) -> None:
        kid = client.post("/api/v3/developer/keys", json={"name": "k"}).json()["key_id"]
        r = client.post("/api/v3/developer/keys/revoke", json={"key_id": kid})
        assert r.status_code == 200
        assert r.json() == {"status": "revoked", "key_id": kid}
        assert dev_module._keys[kid]["revoked"] is True

    def test_revoke_key_not_found(self, client: TestClient) -> None:
        r = client.post("/api/v3/developer/keys/revoke", json={"key_id": "no-such-key"})
        assert r.status_code == 404

    def test_key_usage_success(self, client: TestClient) -> None:
        kid = client.post("/api/v3/developer/keys", json={"name": "k", "tier": "starter"}).json()[
            "key_id"
        ]
        body = client.get(f"/api/v3/developer/keys/{kid}/usage").json()
        assert body["key_id"] == kid
        assert body["tier"] == "starter"
        assert body["request_count"] == 0
        assert body["rate_limit"] == 1_000
        assert body["revoked"] is False

    def test_key_usage_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/developer/keys/nope/usage")
        assert r.status_code == 404


class TestCatalogueInternals:
    def test_guess_category_without_tags_falls_back_to_path(self) -> None:
        # No tags → the path-shape fallback (all real routes carry tags, so
        # this arc is otherwise unreached).
        assert dev_module._guess_category("/api/v1/sessions", []) == "Sessions"
        assert dev_module._guess_category("/health", []) == "Health"
        assert dev_module._guess_category("/", []) == "General"

    def test_catalogue_is_cached_after_first_build(self) -> None:
        first = dev_module._catalogue()
        # Second call must hit the populated cache, not rebuild.
        second = dev_module._catalogue()
        assert first == second
        assert dev_module._catalogue_cache is not None


class TestTiers:
    def test_tiers_shape(self, client: TestClient) -> None:
        body = client.get("/api/v3/developer/tiers").json()
        assert "tiers" in body
        assert {"free", "starter", "pro", "enterprise"} == set(body["tiers"].keys())
        for limits in body["tiers"].values():
            assert {"requests_per_hour", "websocket_streams", "scopes"} <= set(limits.keys())

    def test_tiers_monotonic_rate_limits(self, client: TestClient) -> None:
        body = client.get("/api/v3/developer/tiers").json()
        free = body["tiers"]["free"]["requests_per_hour"]
        starter = body["tiers"]["starter"]["requests_per_hour"]
        pro = body["tiers"]["pro"]["requests_per_hour"]
        enterprise = body["tiers"]["enterprise"]["requests_per_hour"]
        assert free < starter < pro < enterprise
