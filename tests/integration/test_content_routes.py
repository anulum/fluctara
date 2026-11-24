# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Content Library Route Contract Tests
"""End-to-end contract for the curated content library at ``/api/v1/content``.

The playlist owner-scoping boundary (create / read-by-id / add, foreign id ->
404, public playlists readable by anyone) is pinned in
``tests/integration/test_byid_owner_authz.py``. This file pins the residual
catalogue and per-user surfaces those leave uncovered — no mocks; the routes run
the real ``ORMContentLibrary`` against an isolated in-memory database, and the
read-only catalogue is served from the engine's bundled defaults. Covered here:
by-id catalogue read (success + 404), category rollup, featured listing, content
rating (success + 404), play recording + history, favourite toggle + listing,
recommendations (default-to-featured with no history), the user's playlist
listing with the public filter, and the anonymous auth contract.

Combined with the owner-scoping file, ``api/v1/content.py`` reaches full branch
coverage.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/content"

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
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(user_id: str = "content-user") -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _first_content_id(client: TestClient) -> str:
    items = client.get(f"{_BASE}/items").json()["items"]
    assert items, "content catalogue is expected to ship default items"
    return str(items[0]["content_id"])


class TestCatalogue:
    def test_get_content_by_id_success_and_missing(self) -> None:
        c = _as()
        cid = _first_content_id(c)
        ok = c.get(f"{_BASE}/items/{cid}")
        assert ok.status_code == 200
        assert ok.json()["content_id"] == cid

        missing = c.get(f"{_BASE}/items/does-not-exist")
        assert missing.status_code == 404

    def test_categories_are_counted_and_sorted(self) -> None:
        cats = _as().get(f"{_BASE}/categories").json()["categories"]
        assert cats
        assert all("category" in c and "count" in c for c in cats)
        names = [c["category"] for c in cats]
        assert names == sorted(names)

    def test_featured_listing_is_all_featured(self) -> None:
        items = _as().get(f"{_BASE}/featured").json()["items"]
        assert all(i["featured"] for i in items)


class TestRating:
    def test_rate_known_content(self) -> None:
        alice = _as("alice-content")
        bob = _as("bob-content")
        items = alice.get(f"{_BASE}/items").json()["items"]
        target = min(items, key=lambda i: i["rating_count"])
        cid = str(target["content_id"])
        before = alice.get(f"{_BASE}/items/{cid}").json()
        r1 = alice.post(f"{_BASE}/items/{cid}/rate", json={"rating": 5})
        assert r1.status_code == 200
        body1 = r1.json()
        assert body1["content_id"] == cid
        assert body1["count"] == before["rating_count"] + 1
        assert 1.0 <= body1["rating"] <= 5.0
        # Rating persists across requests and repeats by the same caller replace their score.
        after1 = alice.get(f"{_BASE}/items/{cid}").json()
        assert after1["rating_count"] == before["rating_count"] + 1
        assert after1["rating"] == body1["rating"]
        r_repeat = alice.post(f"{_BASE}/items/{cid}/rate", json={"rating": 1})
        assert r_repeat.status_code == 200
        assert r_repeat.json()["count"] == before["rating_count"] + 1
        assert r_repeat.json()["rating"] < body1["rating"]
        # A second user adds a distinct rating and increments rating_count by one.
        r2 = bob.post(f"{_BASE}/items/{cid}/rate", json={"rating": 4})
        assert r2.status_code == 200
        assert r2.json()["count"] == before["rating_count"] + 2
        after2 = alice.get(f"{_BASE}/items/{cid}").json()
        assert after2["rating_count"] == before["rating_count"] + 2
        assert after2["rating"] == r2.json()["rating"]

    def test_rate_unknown_content_is_404(self) -> None:
        r = _as().post(f"{_BASE}/items/nope/rate", json={"rating": 4})
        assert r.status_code == 404


class TestPlaybackAndHistory:
    def test_record_play_then_read_history(self) -> None:
        c = _as("player")
        cid = _first_content_id(c)
        before_plays = c.get(f"{_BASE}/items/{cid}").json()["play_count"]
        rec = c.post(f"{_BASE}/play", json={"content_id": cid})
        assert rec.status_code == 200
        assert rec.json() == {"recorded": True}

        history = c.get(f"{_BASE}/history").json()["history"]
        assert len(history) == 1
        assert history[0]["content_id"] == cid
        assert c.get(f"{_BASE}/items/{cid}").json()["play_count"] == before_plays + 1


class TestFavorites:
    def test_toggle_on_then_off(self) -> None:
        c = _as("fan")
        cid = _first_content_id(c)
        on = c.post(f"{_BASE}/favorites/{cid}")
        assert on.status_code == 200
        assert on.json() == {"content_id": cid, "favorited": True}
        assert len(c.get(f"{_BASE}/favorites").json()["favorites"]) == 1

        off = c.post(f"{_BASE}/favorites/{cid}")
        assert off.json()["favorited"] is False
        assert c.get(f"{_BASE}/favorites").json()["favorites"] == []

        # Delimiter-collision regression: ("a_b", "c") and ("a", "b_c") stay isolated.
        u1 = _as("a_b")
        u2 = _as("a")
        assert u1.post(f"{_BASE}/favorites/c").json() == {"content_id": "c", "favorited": True}
        assert u2.post(f"{_BASE}/favorites/b_c").json() == {"content_id": "b_c", "favorited": True}
        assert [f["content_id"] for f in u1.get(f"{_BASE}/favorites").json()["favorites"]] == ["c"]
        assert [f["content_id"] for f in u2.get(f"{_BASE}/favorites").json()["favorites"]] == [
            "b_c"
        ]


class TestRecommendations:
    def test_recommendations_default_to_featured_without_history(self) -> None:
        recs = _as("newcomer").get(f"{_BASE}/recommendations").json()["recommendations"]
        # With no play history the engine falls back to the featured catalogue.
        assert recs
        assert all(i["featured"] for i in recs)


class TestPlaylistListing:
    def test_listing_and_public_filter(self) -> None:
        c = _as("curator")
        private_id = c.post(
            f"{_BASE}/playlists", json={"title": "private", "is_public": False}
        ).json()["playlist_id"]
        public_id = c.post(
            f"{_BASE}/playlists", json={"title": "public", "is_public": True}
        ).json()["playlist_id"]

        everything = c.get(f"{_BASE}/playlists").json()["playlists"]
        assert {p["playlist_id"] for p in everything} == {private_id, public_id}

        only_public = c.get(f"{_BASE}/playlists?public=true").json()["playlists"]
        assert {p["playlist_id"] for p in only_public} == {public_id}


class TestUnauthenticated:
    def test_user_routes_require_a_token(self) -> None:
        anon = TestClient(_app)
        assert anon.get(f"{_BASE}/history").status_code == 401
        assert anon.get(f"{_BASE}/recommendations").status_code == 401
        assert anon.post(f"{_BASE}/items/any/rate", json={"rating": 5}).status_code == 401
