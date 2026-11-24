# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Marketplace Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/marketplace`` catalogue surface.

Drives the real ORM-backed marketplace HTTP surface through ``TestClient`` on an
isolated per-test database (no mocks): the published-plugin record (derived
unique slug, developer ``plugin_count`` increment, zeroed counters), the version
roster (initial published version plus added versions in chronological order and
404 on missing plugin), catalogue reads (by id, by slug, list), search with
query/tag/category/pricing filters, ``installs``/``rating``/``newest`` sorting
and the limit cap, featured and install-sorted trending, the install/uninstall
lifecycle (one active install per user per plugin, 400 on repeat install,
counter increment/decrement, caller-scoped install list), reviews (record shape,
automatic ``rating``/``rating_count`` recomputation, per-plugin listing,
helpful-vote counter), curator-bound collections, every 404/400 branch, and the
anonymous 401 contract. Ownership/authz paths (developer identity binding,
revenue privacy, foreign publishing) live in ``test_marketplace_authz.py``; this
file pins the catalogue contract.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    """Each test starts from empty tables on the isolated in-memory database."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


@pytest.fixture
def app() -> FastAPI:
    return _app


def _client(app: FastAPI, user_id: str) -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _developer(client: TestClient, display_name: str = "Dev One") -> str:
    r = client.post("/api/v1/marketplace/developers", json={"display_name": display_name})
    assert r.status_code == 200, r.text
    return str(r.json()["developer_id"])


def _plugin(
    client: TestClient,
    developer_id: str,
    name: str = "Test Plugin",
    **extra: Any,
) -> dict[str, Any]:
    r = client.post(
        "/api/v1/marketplace/plugins",
        json={"developer_id": developer_id, "name": name, "description": "d", **extra},
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


class TestPluginCatalogue:
    def test_publish_returns_full_record_with_derived_slug(self, app: FastAPI) -> None:
        alice = _client(app, "alice-mkt")
        dev = _developer(alice)
        p = _plugin(alice, dev, "My Audio Tool", category="audio", tags=["hrv"])
        assert len(p["plugin_id"]) == 16
        assert p["slug"] == "my-audio-tool"
        assert p["category"] == "audio"
        assert p["tags"] == ["hrv"]
        assert (p["installs"], p["rating"], p["rating_count"]) == (0, 0.0, 0)
        assert p["status"] == "published"
        assert p["version"] == "1.0.0"
        # Developer plugin_count increments on publish and is reflected on both profile and revenue.
        assert alice.get(f"/api/v1/marketplace/developers/{dev}").json()["plugin_count"] == 1
        assert (
            alice.get(f"/api/v1/marketplace/developers/{dev}/revenue").json()["plugin_count"] == 1
        )
        # Publishing a second plugin with the same name disambiguates the slug uniquely.
        dup = _plugin(alice, dev, "My Audio Tool", category="audio")
        assert dup["slug"] == "my-audio-tool-1"
        assert (
            alice.get("/api/v1/marketplace/plugins/slug/my-audio-tool-1").json()["plugin_id"]
            == dup["plugin_id"]
        )
        assert alice.get(f"/api/v1/marketplace/developers/{dev}").json()["plugin_count"] == 2

    def test_get_by_id_by_slug_and_list(self, app: FastAPI) -> None:
        alice = _client(app, "alice-mkt")
        dev = _developer(alice)
        p = _plugin(alice, dev, "Sleep Aid")
        assert alice.get(f"/api/v1/marketplace/plugins/{p['plugin_id']}").json() == p
        assert alice.get("/api/v1/marketplace/plugins/slug/sleep-aid").json() == p
        listed = alice.get("/api/v1/marketplace/plugins").json()
        assert [x["plugin_id"] for x in listed] == [p["plugin_id"]]

    def test_missing_plugin_and_slug_are_404(self, app: FastAPI) -> None:
        alice = _client(app, "alice-mkt")
        assert alice.get("/api/v1/marketplace/plugins/nope").status_code == 404
        assert alice.get("/api/v1/marketplace/plugins/slug/nope").status_code == 404
        assert alice.get("/api/v1/marketplace/plugins/nope/versions").status_code == 404

    def test_version_roster_updates_current_version(self, app: FastAPI) -> None:
        alice = _client(app, "alice-mkt")
        dev = _developer(alice)
        pid = _plugin(alice, dev)["plugin_id"]
        other_pid = _plugin(alice, dev, "Other Plugin")["plugin_id"]
        alice.post(
            f"/api/v1/marketplace/plugins/{other_pid}/versions",
            json={"version": "9.0.0", "changelog": "Other"},
        )
        v = alice.post(
            f"/api/v1/marketplace/plugins/{pid}/versions",
            json={"version": "2.0.0", "changelog": "New"},
        )
        assert v.status_code == 200
        assert v.json()["version"] == "2.0.0"
        assert v.json()["changelog"] == "New"
        assert alice.get(f"/api/v1/marketplace/plugins/{pid}").json()["version"] == "2.0.0"
        roster = alice.get(f"/api/v1/marketplace/plugins/{pid}/versions")
        assert roster.status_code == 200
        versions = roster.json()
        assert [item["version"] for item in versions] == ["1.0.0", "2.0.0"]
        assert versions[1]["changelog"] == "New"
        assert all(item["plugin_id"] == pid for item in versions)


class TestSearchFeaturedTrending:
    def test_search_filters_query_category_pricing_and_limit(self, app: FastAPI) -> None:
        alice = _client(app, "alice-mkt")
        bob = _client(app, "bob-mkt")
        dev = _developer(alice)
        alpha = _plugin(alice, dev, "Alpha Waves", category="audio", pricing="free", tags=["hrv"])
        beta = _plugin(alice, dev, "Beta Focus", category="focus", pricing="paid", price_cents=500)
        by_query = alice.get("/api/v1/marketplace/search", params={"query": "alpha"}).json()[
            "plugins"
        ]
        assert [p["name"] for p in by_query] == ["Alpha Waves"]
        by_tag = alice.get("/api/v1/marketplace/search", params={"query": "hrv"}).json()["plugins"]
        assert [p["name"] for p in by_tag] == ["Alpha Waves"]
        by_cat = alice.get("/api/v1/marketplace/search", params={"category": "focus"}).json()[
            "plugins"
        ]
        assert [p["name"] for p in by_cat] == ["Beta Focus"]
        by_price = alice.get("/api/v1/marketplace/search", params={"pricing": "paid"}).json()[
            "plugins"
        ]
        assert [p["name"] for p in by_price] == ["Beta Focus"]
        limited = alice.get("/api/v1/marketplace/search", params={"limit": 1}).json()["plugins"]
        assert len(limited) == 1
        # Sorting honours installs, rating, and newest.
        alice.post(f"/api/v1/marketplace/plugins/{alpha['plugin_id']}/install")
        bob.post(f"/api/v1/marketplace/plugins/{alpha['plugin_id']}/install")
        alice.post(f"/api/v1/marketplace/plugins/{alpha['plugin_id']}/reviews", json={"rating": 2})
        alice.post(f"/api/v1/marketplace/plugins/{beta['plugin_id']}/reviews", json={"rating": 5})
        by_installs = alice.get("/api/v1/marketplace/search", params={"sort": "installs"}).json()[
            "plugins"
        ]
        assert [p["plugin_id"] for p in by_installs] == [alpha["plugin_id"], beta["plugin_id"]]
        by_rating = alice.get("/api/v1/marketplace/search", params={"sort": "rating"}).json()[
            "plugins"
        ]
        assert [p["plugin_id"] for p in by_rating] == [beta["plugin_id"], alpha["plugin_id"]]
        by_newest = alice.get("/api/v1/marketplace/search", params={"sort": "newest"}).json()[
            "plugins"
        ]
        assert [p["plugin_id"] for p in by_newest] == [beta["plugin_id"], alpha["plugin_id"]]

    def test_featured_and_trending_sorted_by_installs(self, app: FastAPI) -> None:
        alice = _client(app, "alice-mkt")
        bob = _client(app, "bob-mkt")
        dev = _developer(alice)
        quiet = _plugin(alice, dev, "Quiet One")["plugin_id"]
        hot = _plugin(alice, dev, "Hot One")["plugin_id"]
        assert alice.post(f"/api/v1/marketplace/plugins/{hot}/install").status_code == 200
        assert bob.post(f"/api/v1/marketplace/plugins/{hot}/install").status_code == 200
        featured = alice.get("/api/v1/marketplace/featured").json()["plugins"]
        assert {p["plugin_id"] for p in featured} == {quiet, hot}
        trending = alice.get("/api/v1/marketplace/trending").json()["plugins"]
        assert [p["plugin_id"] for p in trending] == [hot, quiet]


class TestInstallLifecycle:
    def test_install_record_and_counter(self, app: FastAPI) -> None:
        alice = _client(app, "alice-mkt")
        dev = _developer(alice)
        pid = _plugin(alice, dev)["plugin_id"]
        r = alice.post(f"/api/v1/marketplace/plugins/{pid}/install")
        assert r.status_code == 200
        inst = r.json()
        assert len(inst["install_id"]) == 16
        assert inst["plugin_id"] == pid
        assert inst["user_id"] == "alice-mkt"
        assert alice.get(f"/api/v1/marketplace/plugins/{pid}").json()["installs"] == 1

    def test_install_missing_plugin_is_400(self, app: FastAPI) -> None:
        alice = _client(app, "alice-mkt")
        assert alice.post("/api/v1/marketplace/plugins/nope/install").status_code == 400

    def test_installs_list_is_caller_scoped_and_uninstall_removes(self, app: FastAPI) -> None:
        alice = _client(app, "alice-mkt")
        bob = _client(app, "bob-mkt")
        dev = _developer(alice)
        pid = _plugin(alice, dev)["plugin_id"]
        alice.post(f"/api/v1/marketplace/plugins/{pid}/install")
        assert [
            i["plugin_id"] for i in alice.get("/api/v1/marketplace/installs").json()["installs"]
        ] == [pid]
        assert bob.get("/api/v1/marketplace/installs").json()["installs"] == []
        assert alice.get(f"/api/v1/marketplace/plugins/{pid}/uninstall").status_code == 405
        r = alice.post(f"/api/v1/marketplace/plugins/{pid}/uninstall")
        assert r.status_code == 200
        assert r.json() == {"uninstalled": True}
        assert alice.get("/api/v1/marketplace/installs").json()["installs"] == []
        assert alice.get(f"/api/v1/marketplace/plugins/{pid}").json()["installs"] == 0

    def test_uninstall_without_install_is_404(self, app: FastAPI) -> None:
        alice = _client(app, "alice-mkt")
        dev = _developer(alice)
        pid = _plugin(alice, dev)["plugin_id"]
        assert alice.post(f"/api/v1/marketplace/plugins/{pid}/uninstall").status_code == 404

    def test_double_install_is_rejected_and_reinstall_after_uninstall_works(
        self, app: FastAPI
    ) -> None:
        """Enforce one active install per user per plugin; repeat install returns 400."""
        alice = _client(app, "alice-mkt")
        dev = _developer(alice)
        pid = _plugin(alice, dev)["plugin_id"]
        assert alice.post(f"/api/v1/marketplace/plugins/{pid}/install").status_code == 200
        dup = alice.post(f"/api/v1/marketplace/plugins/{pid}/install")
        assert dup.status_code == 400
        assert alice.get(f"/api/v1/marketplace/plugins/{pid}").json()["installs"] == 1
        assert len(alice.get("/api/v1/marketplace/installs").json()["installs"]) == 1
        assert alice.post(f"/api/v1/marketplace/plugins/{pid}/uninstall").status_code == 200
        assert alice.get(f"/api/v1/marketplace/plugins/{pid}").json()["installs"] == 0
        # Re-installing after uninstall succeeds cleanly.
        assert alice.post(f"/api/v1/marketplace/plugins/{pid}/install").status_code == 200
        assert alice.get(f"/api/v1/marketplace/plugins/{pid}").json()["installs"] == 1


class TestReviews:
    def test_review_record_and_per_plugin_listing(self, app: FastAPI) -> None:
        alice = _client(app, "alice-mkt")
        bob = _client(app, "bob-mkt")
        dev = _developer(alice)
        pid = _plugin(alice, dev)["plugin_id"]
        r = alice.post(
            f"/api/v1/marketplace/plugins/{pid}/reviews",
            json={"rating": 5, "title": "Great", "body": "Love it"},
        )
        assert r.status_code == 200
        rev = r.json()
        assert rev["rating"] == 5
        assert rev["user_id"] == "alice-mkt"
        assert rev["helpful_votes"] == 0
        listed = alice.get(f"/api/v1/marketplace/plugins/{pid}/reviews").json()["reviews"]
        assert [x["review_id"] for x in listed] == [rev["review_id"]]
        p = alice.get(f"/api/v1/marketplace/plugins/{pid}").json()
        assert (p["rating"], p["rating_count"]) == (5.0, 1)
        # Adding a second review by another user recomputes the rounded mean and rating_count.
        r2 = bob.post(
            f"/api/v1/marketplace/plugins/{pid}/reviews",
            json={"rating": 4, "title": "Solid", "body": "Good"},
        )
        assert r2.status_code == 200
        p2 = alice.get(f"/api/v1/marketplace/plugins/{pid}").json()
        assert (p2["rating"], p2["rating_count"]) == (4.5, 2)
        # Re-submitting by the same caller replaces their review without inflating rating_count.
        r3 = bob.post(
            f"/api/v1/marketplace/plugins/{pid}/reviews",
            json={"rating": 3, "title": "Revised", "body": "Updated"},
        )
        assert r3.status_code == 200
        assert r3.json()["review_id"] == r2.json()["review_id"]
        p3 = alice.get(f"/api/v1/marketplace/plugins/{pid}").json()
        assert (p3["rating"], p3["rating_count"]) == (4.0, 2)

    def test_review_missing_plugin_is_404_and_rating_bounds_422(self, app: FastAPI) -> None:
        alice = _client(app, "alice-mkt")
        assert (
            alice.post("/api/v1/marketplace/plugins/nope/reviews", json={"rating": 4}).status_code
            == 404
        )
        dev = _developer(alice)
        pid = _plugin(alice, dev)["plugin_id"]
        assert (
            alice.post(f"/api/v1/marketplace/plugins/{pid}/reviews", json={"rating": 6}).status_code
            == 422
        )

    def test_helpful_vote_increments_and_missing_is_404(self, app: FastAPI) -> None:
        alice = _client(app, "alice-mkt")
        dev = _developer(alice)
        pid = _plugin(alice, dev)["plugin_id"]
        rid = alice.post(f"/api/v1/marketplace/plugins/{pid}/reviews", json={"rating": 4}).json()[
            "review_id"
        ]
        r = alice.post(f"/api/v1/marketplace/reviews/{rid}/helpful")
        assert r.status_code == 200
        assert r.json() == {"voted": True}
        listed = alice.get(f"/api/v1/marketplace/plugins/{pid}/reviews").json()["reviews"]
        assert listed[0]["helpful_votes"] == 1
        assert alice.post("/api/v1/marketplace/reviews/nope/helpful").status_code == 404

    def test_helpful_vote_dedups_per_caller_token(self, app: FastAPI) -> None:
        """One vote per user per review — the voter is the token, not the body."""
        alice = _client(app, "alice-mkt")
        dev = _developer(alice)
        pid = _plugin(alice, dev)["plugin_id"]
        rid = alice.post(f"/api/v1/marketplace/plugins/{pid}/reviews", json={"rating": 4}).json()[
            "review_id"
        ]
        assert alice.post(f"/api/v1/marketplace/reviews/{rid}/helpful").json() == {"voted": True}
        # Alice's repeat is idempotent: 200 with voted=false, count unchanged.
        repeat = alice.post(f"/api/v1/marketplace/reviews/{rid}/helpful")
        assert repeat.status_code == 200
        assert repeat.json() == {"voted": False}
        # A second account still counts — and the listing never names the
        # voter (bob appears nowhere; alice appears only as the review author).
        bob = _client(app, "bob-mkt")
        assert bob.post(f"/api/v1/marketplace/reviews/{rid}/helpful").json() == {"voted": True}
        (listed,) = alice.get(f"/api/v1/marketplace/plugins/{pid}/reviews").json()["reviews"]
        assert listed["helpful_votes"] == 2
        assert "bob-mkt" not in repr(listed)


class TestCollections:
    def test_collection_binds_curator_and_round_trips(self, app: FastAPI) -> None:
        alice = _client(app, "alice-mkt")
        dev = _developer(alice)
        pid = _plugin(alice, dev)["plugin_id"]
        r = alice.post(
            "/api/v1/marketplace/collections",
            json={"name": "Best Of", "description": "Top picks", "plugin_ids": [pid]},
        )
        assert r.status_code == 200
        col = r.json()
        assert col["curator_id"] == "alice-mkt"
        assert col["plugin_ids"] == [pid]
        assert alice.get(f"/api/v1/marketplace/collections/{col['collection_id']}").json() == col
        listed = alice.get("/api/v1/marketplace/collections").json()["collections"]
        assert [c["collection_id"] for c in listed] == [col["collection_id"]]

    def test_missing_collection_is_404(self, app: FastAPI) -> None:
        alice = _client(app, "alice-mkt")
        assert alice.get("/api/v1/marketplace/collections/nope").status_code == 404


class TestAuthContract:
    def test_routes_require_a_token(self, app: FastAPI) -> None:
        anon = TestClient(app)
        assert anon.get("/api/v1/marketplace/plugins").status_code == 401
        assert anon.get("/api/v1/marketplace/search").status_code == 401
        assert anon.post("/api/v1/marketplace/collections", json={"name": "X"}).status_code == 401
