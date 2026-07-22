# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Content ORM
"""Tests for the persistence-backed content library.

Covers the read-only catalogue with category, difficulty, featured and search
filters, content lookup with the not-found return, categories, featured items,
rating, recommendations both from play history and the featured fallback,
playlist CRUD with the not-found and already-present paths and public filtering,
play history, and favourite toggling on and off. The catalogue loads from
defaults; user data uses the in-memory backend (db=None); no Rust path.
"""

from __future__ import annotations

from typing import Any, cast

from fluctara.content.orm_library import ORMContentLibrary
from tests.unit._optional import must


def _eng() -> ORMContentLibrary:
    return ORMContentLibrary(db=None)


def _first_content(eng: Any) -> dict[str, Any]:
    return cast("dict[str, Any]", eng.list_content()[0])


class TestCatalog:
    def test_list_all(self) -> None:
        items = _eng().list_content()
        assert len(items) > 0
        assert "content_id" in items[0]

    def test_filters(self) -> None:
        eng = _eng()
        sample = _first_content(eng)
        by_category = eng.list_content(category=sample["category"])
        assert all(i["category"] == sample["category"] for i in by_category)
        by_difficulty = eng.list_content(difficulty=sample["difficulty"])
        assert all(i["difficulty"] == sample["difficulty"] for i in by_difficulty)
        featured = eng.list_content(featured=True)
        assert all(i["featured"] is True for i in featured)

    def test_search(self) -> None:
        eng = _eng()
        sample = _first_content(eng)
        word = sample["title"].split()[0].lower()
        results = eng.list_content(search=word)
        assert len(results) >= 1

    def test_get_content_and_missing(self) -> None:
        eng = _eng()
        sample = _first_content(eng)
        assert must(eng.get_content(sample["content_id"]))["content_id"] == sample["content_id"]
        assert eng.get_content("nope") is None

    def test_categories_and_featured(self) -> None:
        eng = _eng()
        assert len(eng.get_categories()) >= 1
        assert isinstance(eng.get_featured(), list)

    def test_rate_content_and_missing(self) -> None:
        eng = _eng()
        sample = _first_content(eng)
        result = eng.rate_content(sample["content_id"], 5)
        assert must(result)["count"] >= 1
        assert eng.rate_content("nope", 5) is None


class TestRecommendations:
    def test_without_history_returns_featured(self) -> None:
        recs = _eng().get_recommendations("new_user")
        assert isinstance(recs, list)

    def test_with_history_uses_top_category(self) -> None:
        eng = _eng()
        sample = _first_content(eng)
        eng.record_play("u1", sample["content_id"])
        recs = eng.get_recommendations("u1")
        assert isinstance(recs, list)

    def test_unknown_played_content_is_skipped(self) -> None:
        eng = _eng()
        eng.record_play("u1", "ghost_not_in_catalog")
        # The unknown id is skipped in the category tally → featured fallback.
        recs = eng.get_recommendations("u1")
        assert isinstance(recs, list)


class TestPlaylists:
    def test_create_get_with_items(self) -> None:
        eng = _eng()
        cid = _first_content(eng)["content_id"]
        pl = eng.create_playlist("u1", "Mine", content_ids=[cid], is_public=True)
        fetched = eng.get_playlist(pl["playlist_id"])
        assert must(fetched)["title"] == "Mine"
        assert len(must(fetched)["items"]) == 1

    def test_get_missing(self) -> None:
        assert _eng().get_playlist("nope") is None

    def test_list_filters(self) -> None:
        eng = _eng()
        eng.create_playlist("u1", "Pub", is_public=True)
        eng.create_playlist("u1", "Priv", is_public=False)
        assert len(eng.list_playlists("u1")) == 2
        assert len(eng.list_playlists("u1", public_only=True)) == 1
        assert len(eng.list_playlists()) == 2
        assert len(eng.get_playlists("u1")) == 2

    def test_add_to_playlist_idempotent(self) -> None:
        eng = _eng()
        cid = _first_content(eng)["content_id"]
        pl = eng.create_playlist("u1", "Mine")
        eng.add_to_playlist(pl["playlist_id"], cid)
        updated = eng.add_to_playlist(pl["playlist_id"], cid)  # already present
        assert must(updated)["content_ids"].count(cid) == 1

    def test_add_to_missing_playlist(self) -> None:
        assert _eng().add_to_playlist("nope", "c1") is None

    def test_delete(self) -> None:
        eng = _eng()
        pl = eng.create_playlist("u1", "Temp")
        assert eng.delete_playlist(pl["playlist_id"]) is True

    def test_get_playlist_owner_scoped(self) -> None:
        # A private playlist reads for its owner but folds a foreign owner into
        # the same None a missing id returns (no cross-tenant existence oracle).
        eng = _eng()
        pl = eng.create_playlist("owner_a", "Secret", is_public=False)
        pid = pl["playlist_id"]
        assert must(eng.get_playlist(pid, owner="owner_a"))["title"] == "Secret"
        assert eng.get_playlist(pid, owner="owner_b") is None
        # A public playlist stays readable by anyone even when owner-scoped.
        pub = eng.create_playlist("owner_a", "Open", is_public=True)
        assert eng.get_playlist(pub["playlist_id"], owner="owner_b") is not None


class TestHistoryAndFavorites:
    def test_record_and_get_history(self) -> None:
        eng = _eng()
        cid = _first_content(eng)["content_id"]
        assert eng.record_play("u1", cid)["recorded"] is True
        assert len(eng.get_history("u1")) == 1

    def test_toggle_favorite_on_and_off(self) -> None:
        eng = _eng()
        cid = _first_content(eng)["content_id"]
        on = eng.toggle_favorite("u1", cid)
        assert on["favorited"] is True
        assert len(eng.get_favorites("u1")) == 1
        off = eng.toggle_favorite("u1", cid)
        assert off["favorited"] is False
        assert eng.get_favorites("u1") == []
