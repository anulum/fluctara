# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Content

from __future__ import annotations

from fluctara.content.library import ContentLibrary
from tests.unit._optional import must


def test_list_content_defaults() -> None:
    lib = ContentLibrary()
    items = lib.list_content()
    assert len(items) == 14


def test_list_content_by_category() -> None:
    lib = ContentLibrary()
    sleep = lib.list_content(category="sleep")
    assert all(i["category"] == "sleep" for i in sleep)
    assert len(sleep) >= 2


def test_list_content_by_difficulty() -> None:
    beginner = ContentLibrary().list_content(difficulty="beginner")

    assert beginner
    assert all(item["difficulty"] == "beginner" for item in beginner)


def test_list_content_featured() -> None:
    lib = ContentLibrary()
    featured = lib.list_content(featured=True)
    assert len(featured) >= 4
    assert all(i["featured"] for i in featured)


def test_list_content_search() -> None:
    lib = ContentLibrary()
    results = lib.list_content(search="gamma")
    assert len(results) >= 1


def test_get_content() -> None:
    lib = ContentLibrary()
    item = lib.get_content("sleep-deep-delta-001")
    assert item is not None
    assert item["title"] == "Deep Delta Sleep Journey"
    assert lib.get_content("nonexistent") is None


def test_get_categories() -> None:
    lib = ContentLibrary()
    cats = lib.get_categories()
    names = [c["category"] for c in cats]
    assert "sleep" in names
    assert "focus" in names


def test_rate_content() -> None:
    lib = ContentLibrary()
    item = lib.get_content("focus-deep-work-001")
    old_count = must(item)["rating_count"]
    result = lib.rate_content("focus-deep-work-001", 5)
    assert result is not None
    assert result["count"] == old_count + 1
    assert lib.rate_content("nonexistent", 5) is None


def test_record_play() -> None:
    lib = ContentLibrary()
    item_before = lib.get_content("focus-deep-work-001")
    old_count = must(item_before)["play_count"]
    result = lib.record_play("u1", "focus-deep-work-001")
    assert result["recorded"] is True
    item_after = lib.get_content("focus-deep-work-001")
    assert must(item_after)["play_count"] == old_count + 1


def test_record_play_preserves_history_for_retired_content() -> None:
    lib = ContentLibrary()

    assert lib.record_play("u1", "retired-content") == {"recorded": True}
    assert lib.get_history("u1")[0]["content_id"] == "retired-content"
    assert lib.get_recommendations("u1")


def test_get_history() -> None:
    lib = ContentLibrary()
    lib.record_play("u1", "sleep-deep-delta-001")
    lib.record_play("u1", "focus-deep-work-001")
    history = lib.get_history("u1")
    assert len(history) == 2


def test_toggle_favorite() -> None:
    lib = ContentLibrary()
    r1 = lib.toggle_favorite("u1", "sleep-deep-delta-001")
    assert r1["favorited"] is True
    r2 = lib.toggle_favorite("u1", "sleep-deep-delta-001")
    assert r2["favorited"] is False


def test_get_favorites() -> None:
    lib = ContentLibrary()
    lib.toggle_favorite("u1", "sleep-deep-delta-001")
    lib.toggle_favorite("u1", "focus-deep-work-001")
    favs = lib.get_favorites("u1")
    assert len(favs) == 2


def test_create_playlist() -> None:
    lib = ContentLibrary()
    pl = lib.create_playlist(
        "u1",
        "Sleep Mix",
        content_ids=["sleep-deep-delta-001", "sleep-onset-001"],
    )
    assert pl["playlist_id"]
    assert pl["title"] == "Sleep Mix"
    assert len(pl["content_ids"]) == 2


def test_list_playlists() -> None:
    lib = ContentLibrary()
    lib.create_playlist("u1", "A")
    lib.create_playlist("u2", "B", is_public=True)
    assert len(lib.list_playlists()) == 2
    assert len(lib.list_playlists(user_id="u1")) == 1
    assert len(lib.list_playlists(public_only=True)) == 1


def test_get_playlist_with_items() -> None:
    lib = ContentLibrary()
    pl = lib.create_playlist(
        "u1",
        "Test",
        content_ids=["sleep-deep-delta-001"],
    )
    result = lib.get_playlist(pl["playlist_id"])
    assert result is not None
    assert len(result["items"]) == 1
    assert lib.get_playlist("nonexistent") is None


def test_add_to_playlist() -> None:
    lib = ContentLibrary()
    pl = lib.create_playlist("u1", "Test")
    result = lib.add_to_playlist(pl["playlist_id"], "focus-deep-work-001")
    assert result is not None
    assert "focus-deep-work-001" in result["content_ids"]
    unchanged = lib.add_to_playlist(pl["playlist_id"], "focus-deep-work-001")
    assert unchanged is not None
    assert unchanged["content_ids"] == ["focus-deep-work-001"]
    assert lib.add_to_playlist("nonexistent", "x") is None


def test_get_featured() -> None:
    lib = ContentLibrary()
    featured = lib.get_featured()
    assert len(featured) >= 4


def test_get_recommendations_no_history() -> None:
    lib = ContentLibrary()
    recs = lib.get_recommendations("u1")
    assert len(recs) >= 1


def test_get_recommendations_with_history() -> None:
    lib = ContentLibrary()
    lib.record_play("u1", "sleep-deep-delta-001")
    lib.record_play("u1", "sleep-onset-001")
    recs = lib.get_recommendations("u1")
    assert all(r["category"] == "sleep" for r in recs)
