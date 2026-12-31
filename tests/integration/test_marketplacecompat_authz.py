# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Marketplace Compat Route Authorization Tests
"""Cross-user authorisation for the /api/v3/marketplace/* compat routes.

Every mutating developer/plugin route is bound to the developer-account owner
(the bearer-token user), and the public developer catalogue must not disclose
the owning account. A second authenticated caller ("attacker") proves each
cross-user path is refused while the owner's own path still succeeds, and that
the contract-locked 400/404 shapes for missing objects are preserved.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.marketplacecompat as mp_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _client(user_id: str) -> TestClient:
    # Marketplace compat state is module-global, so distinct callers differ
    # only by their bearer-token subject.
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture
def owner() -> TestClient:
    return _client("owner-user")


@pytest.fixture
def attacker() -> TestClient:
    return _client("attacker-user")


@pytest.fixture(autouse=True)
def reset_state() -> None:
    """Clear listings, contributions and their links between tests."""
    mp_module._developers.clear()
    mp_module._plugins.clear()
    mp_module._slug_index.clear()
    mp_module._installs.clear()
    mp_module._reviews.clear()
    mp_module._collections.clear()
    mp_module._published.clear()
    mp_module._links.clear()
    mp_module._collection_creators.clear()
    mp_module._additions.clear()


def _register(client: TestClient) -> str:
    r = client.post(
        "/api/v3/marketplace/developers",
        json={"display_name": "Owner Dev"},
    )
    assert r.status_code == 200, r.text
    dev_id: str = r.json()["id"]
    return dev_id


def _publish(client: TestClient, dev_id: str, slug: str = "owned") -> str:
    r = client.post(
        "/api/v3/marketplace/plugins",
        json={
            "name": "Owned Plugin",
            "slug": slug,
            "developer_id": dev_id,
            "category": "audio",
        },
    )
    assert r.status_code == 200, r.text
    pid: str = r.json()["id"]
    return pid


class TestPublishBinding:
    def test_attacker_cannot_publish_under_another_developer(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        dev = _register(owner)
        r = attacker.post(
            "/api/v3/marketplace/plugins",
            json={
                "name": "Spoofed",
                "slug": "spoofed",
                "developer_id": dev,
                "category": "audio",
            },
        )
        assert r.status_code == 403
        # Nothing was published under the victim developer.
        assert (
            owner.get(f"/api/v3/marketplace/developers/{dev}/stats").json()["plugins_published"]
            == 0
        )

    def test_owner_publishes_under_own_developer(self, owner: TestClient) -> None:
        dev = _register(owner)
        assert _publish(owner, dev)

    def test_unknown_developer_stays_400(self, owner: TestClient) -> None:
        r = owner.post(
            "/api/v3/marketplace/plugins",
            json={"name": "x", "slug": "x", "developer_id": "ghost", "category": "audio"},
        )
        assert r.status_code == 400


class TestUpdateOwnership:
    def test_attacker_cannot_update_or_feature_foreign_plugin(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        dev = _register(owner)
        pid = _publish(owner, dev)
        r = attacker.put(
            f"/api/v3/marketplace/plugins/{pid}",
            json={"featured": True, "description": "pwned"},
        )
        assert r.status_code == 403
        after = owner.get(f"/api/v3/marketplace/plugins/{pid}").json()
        assert after["featured"] is False
        assert after["description"] != "pwned"

    def test_owner_updates_own_plugin(self, owner: TestClient) -> None:
        dev = _register(owner)
        pid = _publish(owner, dev)
        r = owner.put(
            f"/api/v3/marketplace/plugins/{pid}",
            json={"featured": True},
        )
        assert r.status_code == 200
        assert r.json()["featured"] is True

    def test_missing_plugin_stays_404(self, owner: TestClient) -> None:
        assert (
            owner.put("/api/v3/marketplace/plugins/nope", json={"description": "x"}).status_code
            == 404
        )


class TestVersionOwnership:
    def test_attacker_cannot_ship_version_of_foreign_plugin(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        dev = _register(owner)
        pid = _publish(owner, dev)
        r = attacker.post(
            f"/api/v3/marketplace/plugins/{pid}/versions",
            json={"version": "9.9.9"},
        )
        assert r.status_code == 403
        assert owner.get(f"/api/v3/marketplace/plugins/{pid}").json()["current_version"] == "1.0.0"

    def test_owner_ships_own_version(self, owner: TestClient) -> None:
        dev = _register(owner)
        pid = _publish(owner, dev)
        r = owner.post(
            f"/api/v3/marketplace/plugins/{pid}/versions",
            json={"version": "1.1.0"},
        )
        assert r.status_code == 200
        assert owner.get(f"/api/v3/marketplace/plugins/{pid}").json()["current_version"] == "1.1.0"

    def test_missing_plugin_stays_404(self, owner: TestClient) -> None:
        assert (
            owner.post(
                "/api/v3/marketplace/plugins/nope/versions", json={"version": "1"}
            ).status_code
            == 404
        )

    def test_orphaned_plugin_has_no_owner(self, owner: TestClient, attacker: TestClient) -> None:
        # The developer row vanishes while the plugin lingers: nobody owns it,
        # yet installing must not raise KeyError 500.
        dev = _register(owner)
        pid = _publish(owner, dev)
        mp_module._developers.pop(dev)
        assert (
            owner.post(
                f"/api/v3/marketplace/plugins/{pid}/versions", json={"version": "2.0.0"}
            ).status_code
            == 403
        )
        assert attacker.post(f"/api/v3/marketplace/plugins/{pid}/install").status_code == 200


class TestSuspendOwnership:
    def test_attacker_cannot_suspend_foreign_plugin(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        dev = _register(owner)
        pid = _publish(owner, dev)
        r = attacker.post(f"/api/v3/marketplace/plugins/{pid}/suspend")
        assert r.status_code == 403
        assert owner.get(f"/api/v3/marketplace/plugins/{pid}").json()["status"] == "published"

    def test_owner_suspends_own_plugin(self, owner: TestClient) -> None:
        dev = _register(owner)
        pid = _publish(owner, dev)
        assert owner.post(f"/api/v3/marketplace/plugins/{pid}/suspend").status_code == 200

    def test_missing_plugin_stays_400(self, owner: TestClient) -> None:
        assert owner.post("/api/v3/marketplace/plugins/nope/suspend").status_code == 400


class TestDeveloperCatalogueDoesNotLeakOwner:
    def test_get_developer_omits_user_id(self, owner: TestClient) -> None:
        dev = _register(owner)
        body = owner.get(f"/api/v3/marketplace/developers/{dev}").json()
        assert body["id"] == dev
        assert "user_id" not in body

    def test_list_developers_omits_user_id(self, owner: TestClient) -> None:
        _register(owner)
        listing = owner.get("/api/v3/marketplace/developers").json()["developers"]
        assert listing
        assert all("user_id" not in d for d in listing)

    def test_register_response_still_shows_own_account(self, owner: TestClient) -> None:
        # The owner's own register response keeps user_id — it is their account.
        body = owner.post("/api/v3/marketplace/developers", json={"display_name": "Me"}).json()
        assert body["user_id"] == "owner-user"
