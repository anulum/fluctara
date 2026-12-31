# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Plugin Marketplace Compat Routes Tests
"""Integration tests for the 24 /api/v3/marketplace/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.marketplacecompat as mp_module
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    # A distinct authenticated caller; marketplace state is module-global.
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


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


def _register_dev(client: TestClient, _label: str = "alice", tier: str = "free") -> str:
    # The developer-account owner is the bearer-token user; _label only varies the
    # call so each registration yields a distinct generated developer id.
    r = client.post(
        "/api/v3/marketplace/developers",
        json={"display_name": "Alice", "tier": tier},
    )
    assert r.status_code == 200, r.text
    dev_id: str = r.json()["id"]
    return dev_id


def _publish(
    client: TestClient,
    dev_id: str,
    slug: str = "focus-pack",
    name: str = "Focus Pack",
    category: str = "audio",
    pricing: str = "free",
    description: str = "Quality focus protocols",
) -> str:
    r = client.post(
        "/api/v3/marketplace/plugins",
        json={
            "name": name,
            "slug": slug,
            "developer_id": dev_id,
            "category": category,
            "description": description,
            "pricing": pricing,
            "version": "1.0.0",
        },
    )
    assert r.status_code == 200, r.text
    pid: str = r.json()["id"]
    return pid


class TestStatus:
    def test_status_is_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Developer, plugin and install totals are business figures for operators."""
        assert client.get("/api/v3/marketplace/status").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "market-operator")
        body = _as("market-operator").get("/api/v3/marketplace/status").json()
        assert body["status"] == "healthy"
        assert body["engine"] == "Plugin Marketplace"
        assert body["total_developers"] == 0
        assert body["total_plugins"] == 0
        assert body["total_installs"] == 0

    def test_status_with_data(self, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        dev = _register_dev(client)
        _publish(client, dev)
        monkeypatch.setenv(OPERATOR_ENV, "market-operator")
        body = _as("market-operator").get("/api/v3/marketplace/status").json()
        assert body["total_developers"] == 1
        assert body["total_plugins"] == 1


class TestDevelopers:
    def test_register_default_tier(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/marketplace/developers",
            json={"display_name": "Alice"},
        )
        assert r.status_code == 200
        body = r.json()
        # The developer account is owned by the bearer-token user.
        assert body["user_id"] == "test_user"
        assert body["display_name"] == "Alice"
        assert body["tier"] == "free"
        assert body["plugins_published"] == 0
        assert body["revenue_share_pct"] == 70.0

    def test_register_premium(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/marketplace/developers",
            json={"user_id": "u", "display_name": "Alice", "tier": "premium"},
        ).json()
        # A publisher's tier is a request: unverified at the base share until granted.
        assert body["tier"] == "free"
        assert body["requested_tier"] == "premium"
        assert body["verified"] is False
        assert body["revenue_share_pct"] == 70.0

    def test_register_invalid_tier(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/marketplace/developers",
            json={"user_id": "u", "display_name": "Alice", "tier": "platinum"},
        )
        assert r.status_code == 400

    def test_register_ignores_body_user_id(self, client: TestClient) -> None:
        # A spoofed body user_id is ignored; the account belongs to the token.
        r = client.post(
            "/api/v3/marketplace/developers",
            json={"user_id": "victim", "display_name": "x"},
        )
        assert r.status_code == 200
        assert r.json()["user_id"] == "test_user"

    def test_register_long_display_name(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/marketplace/developers",
            json={"user_id": "u", "display_name": "x" * 250},
        )
        assert r.status_code == 422

    def test_list_developers_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/marketplace/developers").json()
        assert body == {"developers": []}

    def test_list_developers(self, client: TestClient) -> None:
        _register_dev(client, "alice")
        _register_dev(client, "bob")
        body = client.get("/api/v3/marketplace/developers").json()
        assert len(body["developers"]) == 2

    def test_get_developer(self, client: TestClient) -> None:
        dev_id = _register_dev(client)
        body = client.get(f"/api/v3/marketplace/developers/{dev_id}").json()
        assert body["id"] == dev_id

    def test_get_developer_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/marketplace/developers/nope")
        assert r.status_code == 404

    def test_developer_stats_empty(self, client: TestClient) -> None:
        dev_id = _register_dev(client)
        body = client.get(f"/api/v3/marketplace/developers/{dev_id}/stats").json()
        assert body["plugins_published"] == 0
        assert body["total_installs"] == 0
        assert body["average_plugin_rating"] == 0.0

    def test_developer_stats_with_plugins(self, client: TestClient) -> None:
        dev_id = _register_dev(client)
        _publish(client, dev_id, slug="p1", name="P1")
        _publish(client, dev_id, slug="p2", name="P2")
        body = client.get(f"/api/v3/marketplace/developers/{dev_id}/stats").json()
        assert body["plugins_published"] == 2

    def test_developer_stats_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/marketplace/developers/nope/stats")
        assert r.status_code == 404


class TestPlugins:
    def test_publish_success(self, client: TestClient) -> None:
        dev = _register_dev(client)
        r = client.post(
            "/api/v3/marketplace/plugins",
            json={
                "name": "Focus Pack",
                "slug": "focus-pack",
                "developer_id": dev,
                "category": "audio",
                "description": "x",
                "pricing": "free",
                "version": "1.0.0",
                "tags": ["focus", "morning"],
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "Focus Pack"
        assert body["status"] == "published"
        assert body["category"] == "audio"
        assert body["pricing"] == "free"
        assert body["current_version"] == "1.0.0"
        assert len(body["versions"]) == 1
        assert body["tags"] == ["focus", "morning"]

    def test_publish_unknown_developer(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/marketplace/plugins",
            json={
                "name": "x",
                "slug": "x",
                "developer_id": "ghost",
                "category": "audio",
            },
        )
        assert r.status_code == 400

    def test_publish_duplicate_slug(self, client: TestClient) -> None:
        dev = _register_dev(client)
        _publish(client, dev, slug="dup")
        for colliding_slug in ("dup", "DUP", "  Dup  "):
            r = client.post(
                "/api/v3/marketplace/plugins",
                json={
                    "name": "Other",
                    "slug": colliding_slug,
                    "developer_id": dev,
                    "category": "audio",
                },
            )
            assert r.status_code == 400
        # Invalid slug syntax and boolean price must be rejected
        bad_slug = client.post(
            "/api/v3/marketplace/plugins",
            json={"name": "Bad", "slug": "bad slug!", "developer_id": dev, "category": "audio"},
        )
        assert bad_slug.status_code == 400
        bool_price = client.post(
            "/api/v3/marketplace/plugins",
            json={
                "name": "BoolPrice",
                "slug": "bool-price",
                "developer_id": dev,
                "category": "audio",
                "price": True,
            },
        )
        assert bool_price.status_code == 422

    def test_publish_invalid_category(self, client: TestClient) -> None:
        dev = _register_dev(client)
        r = client.post(
            "/api/v3/marketplace/plugins",
            json={
                "name": "x",
                "slug": "x",
                "developer_id": dev,
                "category": "telepathy",
            },
        )
        assert r.status_code == 400

    def test_publish_invalid_pricing(self, client: TestClient) -> None:
        dev = _register_dev(client)
        r = client.post(
            "/api/v3/marketplace/plugins",
            json={
                "name": "x",
                "slug": "x",
                "developer_id": dev,
                "category": "audio",
                "pricing": "free_trial",
            },
        )
        assert r.status_code == 400

    def test_search_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/marketplace/plugins").json()
        assert body == {"plugins": []}

    def test_search_filter_by_query(self, client: TestClient) -> None:
        dev = _register_dev(client)
        _publish(client, dev, slug="focus", name="Focus", description="quiet")
        _publish(client, dev, slug="sleep", name="Sleep", description="deep")
        body = client.get("/api/v3/marketplace/plugins", params={"query": "focus"}).json()
        assert len(body["plugins"]) == 1
        assert body["plugins"][0]["slug"] == "focus"

    def test_search_filter_by_category(self, client: TestClient) -> None:
        dev = _register_dev(client)
        _publish(client, dev, slug="a", name="A", category="audio")
        _publish(client, dev, slug="b", name="B", category="theme")
        body = client.get("/api/v3/marketplace/plugins", params={"category": "theme"}).json()
        assert len(body["plugins"]) == 1
        assert body["plugins"][0]["category"] == "theme"

    def test_search_filter_by_pricing(self, client: TestClient) -> None:
        dev = _register_dev(client)
        _publish(client, dev, slug="f", name="F", pricing="free")
        _publish(client, dev, slug="o", name="O", pricing="one_time")
        body = client.get("/api/v3/marketplace/plugins", params={"pricing": "one_time"}).json()
        assert len(body["plugins"]) == 1
        assert body["plugins"][0]["pricing"] == "one_time"

    def test_search_invalid_category(self, client: TestClient) -> None:
        r = client.get("/api/v3/marketplace/plugins", params={"category": "telepathy"})
        assert r.status_code == 400

    def test_search_invalid_pricing(self, client: TestClient) -> None:
        r = client.get("/api/v3/marketplace/plugins", params={"pricing": "free_trial"})
        assert r.status_code == 400

    def test_search_invalid_sort(self, client: TestClient) -> None:
        r = client.get("/api/v3/marketplace/plugins", params={"sort_by": "votes"})
        assert r.status_code == 400

    def test_search_sort_rating(self, client: TestClient) -> None:
        dev = _register_dev(client)
        p1 = _publish(client, dev, slug="a", name="A")
        p2 = _publish(client, dev, slug="b", name="B")
        # Add ratings
        client.post(
            f"/api/v3/marketplace/plugins/{p1}/reviews",
            json={"user_id": "u1", "rating": 2},
        )
        client.post(
            f"/api/v3/marketplace/plugins/{p2}/reviews",
            json={"user_id": "u1", "rating": 5},
        )
        body = client.get("/api/v3/marketplace/plugins", params={"sort_by": "rating"}).json()
        assert body["plugins"][0]["id"] == p2

    def test_search_sort_newest(self, client: TestClient) -> None:
        dev = _register_dev(client)
        _publish(client, dev, slug="a", name="A")
        _publish(client, dev, slug="b", name="B")
        body = client.get("/api/v3/marketplace/plugins", params={"sort_by": "newest"}).json()
        assert len(body["plugins"]) == 2

    def test_featured_plugins(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        client.put(
            f"/api/v3/marketplace/plugins/{pid}",
            json={"featured": True},
        )
        body = client.get("/api/v3/marketplace/plugins/featured").json()
        assert len(body["plugins"]) == 1
        assert body["plugins"][0]["featured"] is True

    def test_trending_plugins(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        client.post(
            f"/api/v3/marketplace/plugins/{pid}/install",
            json={"user_id": "u1"},
        )
        body = client.get("/api/v3/marketplace/plugins/trending", params={"limit": 5}).json()
        assert len(body["plugins"]) == 1

    def test_get_plugin(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        body = client.get(f"/api/v3/marketplace/plugins/{pid}").json()
        assert body["id"] == pid

    def test_get_plugin_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/marketplace/plugins/nope")
        assert r.status_code == 404

    def test_get_plugin_by_slug(self, client: TestClient) -> None:
        dev = _register_dev(client)
        _publish(client, dev, slug="Focus-Pack")
        body = client.get("/api/v3/marketplace/plugins/slug/focus-pack").json()
        assert body["slug"] == "focus-pack"
        upper = client.get("/api/v3/marketplace/plugins/slug/FOCUS-PACK").json()
        assert upper["slug"] == "focus-pack"

    def test_get_plugin_by_slug_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/marketplace/plugins/slug/nope")
        assert r.status_code == 404

    def test_update_plugin(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        r = client.put(
            f"/api/v3/marketplace/plugins/{pid}",
            json={
                "description": "updated",
                "tags": ["new"],
                "featured": True,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["description"] == "updated"
        assert body["tags"] == ["new"]
        assert body["featured"] is True

    def test_update_plugin_not_found(self, client: TestClient) -> None:
        r = client.put("/api/v3/marketplace/plugins/nope", json={"description": "x"})
        assert r.status_code == 404

    def test_publish_version_success(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        r = client.post(
            f"/api/v3/marketplace/plugins/{pid}/versions",
            json={"version": "1.1.0", "changelog": "Bug fixes"},
        )
        assert r.status_code == 200
        # Plugin now has 2 versions and current_version updated
        body = client.get(f"/api/v3/marketplace/plugins/{pid}").json()
        assert body["current_version"] == "1.1.0"
        assert len(body["versions"]) == 2

    def test_publish_version_not_found(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/marketplace/plugins/nope/versions",
            json={"version": "1.1.0"},
        )
        assert r.status_code == 404

    def test_suspend_plugin(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        client.put(f"/api/v3/marketplace/plugins/{pid}", json={"featured": True})
        r = client.post(f"/api/v3/marketplace/plugins/{pid}/suspend")
        assert r.status_code == 200
        body = client.get(f"/api/v3/marketplace/plugins/{pid}").json()
        assert body["status"] == "suspended"
        # Suspended plugins must disappear from search, featured, and trending discovery
        assert client.get("/api/v3/marketplace/plugins").json()["plugins"] == []
        assert client.get("/api/v3/marketplace/plugins/featured").json()["plugins"] == []
        assert client.get("/api/v3/marketplace/plugins/trending").json()["plugins"] == []

    def test_suspend_plugin_already_suspended(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        client.post(f"/api/v3/marketplace/plugins/{pid}/suspend")
        r = client.post(f"/api/v3/marketplace/plugins/{pid}/suspend")
        assert r.status_code == 400

    def test_suspend_plugin_not_found(self, client: TestClient) -> None:
        r = client.post("/api/v3/marketplace/plugins/nope/suspend")
        assert r.status_code == 400


class TestInstalls:
    def test_install_success(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        r = client.post(
            f"/api/v3/marketplace/plugins/{pid}/install",
            json={"user_id": "alice"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["plugin_id"] == pid
        # The installer is the bearer-token user, not the spoofed body value.
        assert body["user_id"] == "test_user"
        assert body["status"] == "installed"

    def test_install_unknown_plugin(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/marketplace/plugins/nope/install",
            json={"user_id": "u"},
        )
        assert r.status_code == 400

    def test_install_suspended_plugin(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        client.post(f"/api/v3/marketplace/plugins/{pid}/suspend")
        r = client.post(
            f"/api/v3/marketplace/plugins/{pid}/install",
            json={"user_id": "u"},
        )
        assert r.status_code == 400

    def test_uninstall_success(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        client.post(
            f"/api/v3/marketplace/plugins/{pid}/install",
            json={"user_id": "alice"},
        )
        r = client.post(
            f"/api/v3/marketplace/plugins/{pid}/uninstall",
            json={"user_id": "alice"},
        )
        assert r.status_code == 200

    def test_uninstall_not_installed(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        r = client.post(
            f"/api/v3/marketplace/plugins/{pid}/uninstall",
            json={"user_id": "alice"},
        )
        assert r.status_code == 400

    def test_uninstall_skips_unrelated_installs(self, client: TestClient) -> None:
        # Two installs exist; the loop must skip the first (different
        # plugin) and find the second on the next iteration.
        dev = _register_dev(client)
        p1 = _publish(client, dev, slug="other", name="Other")
        p2 = _publish(client, dev, slug="target", name="Target")
        client.post(
            f"/api/v3/marketplace/plugins/{p1}/install",
            json={"user_id": "alice"},
        )
        client.post(
            f"/api/v3/marketplace/plugins/{p2}/install",
            json={"user_id": "alice"},
        )
        r = client.post(
            f"/api/v3/marketplace/plugins/{p2}/uninstall",
            json={"user_id": "alice"},
        )
        assert r.status_code == 200
        # p1 install untouched
        body = client.get("/api/v3/marketplace/users/alice/installs").json()
        assert len(body["installs"]) == 1
        assert body["installs"][0]["plugin_id"] == p1

    def test_user_installs_empty(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        assert (
            _as("other_installer").post(f"/api/v3/marketplace/plugins/{pid}/install").status_code
            == 200
        )
        assert client.get("/api/v3/marketplace/users/test_user/installs").json() == {"installs": []}
        assert client.get("/api/v3/marketplace/users/other_installer/installs").json() == {
            "installs": []
        }

    def test_user_installs_filters_uninstalled(self, client: TestClient) -> None:
        dev = _register_dev(client)
        p1 = _publish(client, dev, slug="a", name="A")
        p2 = _publish(client, dev, slug="b", name="B")
        p3 = _publish(client, dev, slug="c", name="C")
        other = _as("other_installer")
        client.post(f"/api/v3/marketplace/plugins/{p1}/install", json={"user_id": "alice"})
        client.post(f"/api/v3/marketplace/plugins/{p2}/install", json={"user_id": "alice"})
        other.post(f"/api/v3/marketplace/plugins/{p3}/install")
        client.post(f"/api/v3/marketplace/plugins/{p1}/uninstall", json={"user_id": "alice"})
        own_path = client.get("/api/v3/marketplace/users/test_user/installs").json()["installs"]
        assert [i["plugin_id"] for i in own_path] == [p2]
        assert all(i["user_id"] == "test_user" for i in own_path)
        other_path = client.get("/api/v3/marketplace/users/other_installer/installs").json()[
            "installs"
        ]
        assert [i["plugin_id"] for i in other_path] == [p2]
        assert all(i["user_id"] == "test_user" for i in other_path)
        other_view = other.get("/api/v3/marketplace/users/test_user/installs").json()["installs"]
        assert [i["plugin_id"] for i in other_view] == [p3]
        assert all(i["user_id"] == "other_installer" for i in other_view)


class TestReviews:
    def test_add_review_success(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        r = client.post(
            f"/api/v3/marketplace/plugins/{pid}/reviews",
            json={"user_id": "u1", "rating": 5, "title": "Great", "body": "Loved it"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["rating"] == 5
        assert body["title"] == "Great"
        # plugin avg rating updated
        plugin = client.get(f"/api/v3/marketplace/plugins/{pid}").json()
        assert plugin["avg_rating"] == 5.0
        assert plugin["rating_count"] == 1

    def test_add_review_invalid_rating(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        for bad_rating in (True, False, 6):
            r = client.post(
                f"/api/v3/marketplace/plugins/{pid}/reviews",
                json={"user_id": "u1", "rating": bad_rating},
            )
            assert r.status_code == 422, f"rating={bad_rating!r} returned {r.status_code}"

    def test_add_review_unknown_plugin(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/marketplace/plugins/nope/reviews",
            json={"user_id": "u1", "rating": 5},
        )
        assert r.status_code == 400

    def test_add_review_duplicate(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        client.post(
            f"/api/v3/marketplace/plugins/{pid}/reviews",
            json={"user_id": "u1", "rating": 4},
        )
        r = client.post(
            f"/api/v3/marketplace/plugins/{pid}/reviews",
            json={"user_id": "u1", "rating": 5},
        )
        assert r.status_code == 400

    def test_get_reviews_empty(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        body = client.get(f"/api/v3/marketplace/plugins/{pid}/reviews").json()
        assert body == {"reviews": []}

    def test_get_reviews_with_data(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        client.post(
            f"/api/v3/marketplace/plugins/{pid}/reviews",
            json={"rating": 5},
        )
        # A second, distinct reviewer (different token) so both reviews land.
        second = _as("second_reviewer")
        second.post(
            f"/api/v3/marketplace/plugins/{pid}/reviews",
            json={"rating": 3},
        )
        observer = _as("someone_else")
        own_body = client.get(f"/api/v3/marketplace/plugins/{pid}/reviews").json()
        second_body = second.get(f"/api/v3/marketplace/plugins/{pid}/reviews").json()
        observer_body = observer.get(f"/api/v3/marketplace/plugins/{pid}/reviews").json()
        for resp_body in (own_body, second_body, observer_body):
            assert len(resp_body["reviews"]) == 2
            assert all("user_id" not in rev for rev in resp_body["reviews"])
            assert "test_user" not in str(resp_body)
            assert "second_reviewer" not in str(resp_body)
        assert [rev["is_you"] for rev in own_body["reviews"]] == [True, False]
        assert [rev["is_you"] for rev in second_body["reviews"]] == [False, True]
        assert [rev["is_you"] for rev in observer_body["reviews"]] == [False, False]
        plugin = client.get(f"/api/v3/marketplace/plugins/{pid}").json()
        assert plugin["avg_rating"] == 4.0

    def test_mark_helpful(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        review = client.post(
            f"/api/v3/marketplace/plugins/{pid}/reviews",
            json={"user_id": "u1", "rating": 4},
        ).json()
        rid = review["id"]
        r = client.post(f"/api/v3/marketplace/reviews/{rid}/helpful")
        assert r.status_code == 200
        assert mp_module._reviews[rid]["helpful_count"] == 1
        # Contract-locked standalone mirror: a repeat by the SAME caller keeps
        # incrementing (no per-user dedup here, unlike the native v1 route).
        # Abuse control for this surface is the transport-level per-IP rate
        # limit wired in server.py — do not "fix" the shim's semantics.
        assert client.post(f"/api/v3/marketplace/reviews/{rid}/helpful").status_code == 200
        assert mp_module._reviews[rid]["helpful_count"] == 2

    def test_mark_helpful_not_found(self, client: TestClient) -> None:
        r = client.post("/api/v3/marketplace/reviews/nope/helpful")
        assert r.status_code == 404


class TestCollections:
    def test_create_collection(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/marketplace/collections",
            json={
                "name": "Best of focus",
                "description": "Top focus picks",
                "plugin_ids": [],
                "curated_by": "alice",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "Best of focus"
        assert body["curated_by"] == "alice"

    def test_create_collection_empty_name(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/marketplace/collections",
            json={"name": ""},
        )
        assert r.status_code == 422

    def test_list_collections_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/marketplace/collections").json()
        assert body == {"collections": []}

    def test_list_collections(self, client: TestClient) -> None:
        client.post("/api/v3/marketplace/collections", json={"name": "A"})
        client.post("/api/v3/marketplace/collections", json={"name": "B"})
        body = client.get("/api/v3/marketplace/collections").json()
        assert len(body["collections"]) == 2

    def test_get_collection(self, client: TestClient) -> None:
        cid = client.post("/api/v3/marketplace/collections", json={"name": "x"}).json()["id"]
        body = client.get(f"/api/v3/marketplace/collections/{cid}").json()
        assert body["id"] == cid

    def test_get_collection_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/marketplace/collections/nope")
        assert r.status_code == 404

    def test_add_to_collection(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        cid = client.post("/api/v3/marketplace/collections", json={"name": "x"}).json()["id"]
        r = client.post(
            f"/api/v3/marketplace/collections/{cid}/plugins",
            json={"plugin_id": pid},
        )
        assert r.status_code == 200
        col = client.get(f"/api/v3/marketplace/collections/{cid}").json()
        assert pid in col["plugin_ids"]

    def test_add_to_collection_idempotent(self, client: TestClient) -> None:
        dev = _register_dev(client)
        pid = _publish(client, dev)
        cid = client.post("/api/v3/marketplace/collections", json={"name": "x"}).json()["id"]
        client.post(
            f"/api/v3/marketplace/collections/{cid}/plugins",
            json={"plugin_id": pid},
        )
        client.post(
            f"/api/v3/marketplace/collections/{cid}/plugins",
            json={"plugin_id": pid},
        )
        col = client.get(f"/api/v3/marketplace/collections/{cid}").json()
        assert col["plugin_ids"].count(pid) == 1

        alice_headers = {"Authorization": f"Bearer {create_token('erase_alice', _AUTH_SECRET)}"}
        bob_headers = {"Authorization": f"Bearer {create_token('erase_bob', _AUTH_SECRET)}"}
        carol_headers = {"Authorization": f"Bearer {create_token('erase_carol', _AUTH_SECRET)}"}

        alice_dev = client.post(
            "/api/v3/marketplace/developers",
            json={"display_name": "Alice Dev"},
            headers=alice_headers,
        ).json()["id"]
        alice_p1 = client.post(
            "/api/v3/marketplace/plugins",
            json={
                "name": "Alice One",
                "slug": "alice-p1",
                "developer_id": alice_dev,
                "category": "audio",
            },
            headers=alice_headers,
        ).json()["id"]
        alice_p2 = client.post(
            "/api/v3/marketplace/plugins",
            json={
                "name": "Alice Two",
                "slug": "alice-p2",
                "developer_id": alice_dev,
                "category": "audio",
            },
            headers=alice_headers,
        ).json()["id"]
        mp_module._slug_index.pop("alice-p2", None)

        bob_dev = client.post(
            "/api/v3/marketplace/developers",
            json={"display_name": "Bob Dev"},
            headers=bob_headers,
        ).json()["id"]
        bob_p1 = client.post(
            "/api/v3/marketplace/plugins",
            json={
                "name": "Bob One",
                "slug": "bob-p1",
                "developer_id": bob_dev,
                "category": "audio",
            },
            headers=bob_headers,
        ).json()["id"]
        bob_p2 = client.post(
            "/api/v3/marketplace/plugins",
            json={
                "name": "Bob Two",
                "slug": "bob-p2",
                "developer_id": bob_dev,
                "category": "audio",
            },
            headers=bob_headers,
        ).json()["id"]
        orphan_pid = "plg_orphan_dev"
        mp_module._plugins[orphan_pid] = {
            "id": orphan_pid,
            "name": "Orphan Plugin",
            "slug": "orphan-plugin",
            "developer_id": "dev_missing",
            "category": "audio",
            "status": "published",
            "current_version": "1.0.0",
            "install_count": 0,
            "avg_rating": 0.0,
            "rating_count": 0,
        }

        mix_col_id = client.post(
            "/api/v3/marketplace/collections",
            json={"name": "Mixed", "plugin_ids": [alice_p1, bob_p1]},
        ).json()["id"]

        assert (
            client.post(
                f"/api/v3/marketplace/plugins/{alice_p1}/install", headers=bob_headers
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v3/marketplace/plugins/{bob_p1}/install", headers=bob_headers
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v3/marketplace/plugins/{alice_p1}/reviews",
                json={"rating": 4},
                headers=bob_headers,
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v3/marketplace/plugins/{bob_p1}/reviews",
                json={"rating": 5},
                headers=carol_headers,
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v3/marketplace/plugins/{bob_p1}/install", headers=alice_headers
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v3/marketplace/plugins/{orphan_pid}/install", headers=alice_headers
            ).status_code
            == 200
        )
        mp_module._installs["ins_vanished"] = {
            "id": "ins_vanished",
            "plugin_id": "plg_vanished",
            "user_id": "erase_alice",
            "version": "1.0.0",
            "status": "installed",
            "installed_at": "2026-01-01T00:00:00+00:00",
        }
        assert (
            client.post(
                f"/api/v3/marketplace/plugins/{bob_p1}/reviews",
                json={"rating": 1},
                headers=alice_headers,
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v3/marketplace/plugins/{bob_p2}/reviews",
                json={"rating": 4},
                headers=alice_headers,
            ).status_code
            == 200
        )
        mp_module._reviews["rev_vanished"] = {
            "id": "rev_vanished",
            "plugin_id": "plg_vanished",
            "user_id": "erase_alice",
            "rating": 3,
        }

        removed = mp_module.erase_user_data("erase_alice")
        assert removed > 0
        assert alice_dev not in mp_module._developers
        assert alice_p1 not in mp_module._plugins
        assert alice_p2 not in mp_module._plugins
        assert "alice-p1" not in mp_module._slug_index
        assert client.get("/api/v3/marketplace/plugins/slug/alice-p1").status_code == 404
        assert mp_module._collections[mix_col_id]["plugin_ids"] == [bob_p1]
        assert mp_module._plugins[bob_p1]["install_count"] == 1
        assert mp_module._developers[bob_dev]["total_installs"] == 1
        assert mp_module._plugins[orphan_pid]["install_count"] == 0
        assert mp_module._plugins[bob_p1]["rating_count"] == 1
        assert mp_module._plugins[bob_p1]["avg_rating"] == 5.0
        assert mp_module._plugins[bob_p2]["rating_count"] == 0
        assert mp_module._plugins[bob_p2]["avg_rating"] == 0.0
        assert mp_module.erase_user_data("erase_alice") == 0

    def test_add_to_collection_unknown_collection(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/marketplace/collections/nope/plugins",
            json={"plugin_id": "p"},
        )
        assert r.status_code == 400

    def test_add_to_collection_unknown_plugin(self, client: TestClient) -> None:
        cid = client.post("/api/v3/marketplace/collections", json={"name": "x"}).json()["id"]
        r = client.post(
            f"/api/v3/marketplace/collections/{cid}/plugins",
            json={"plugin_id": "ghost"},
        )
        assert r.status_code == 400
