# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.content.engine import ContentLibrary


def test_list_content_defaults():
    lib = ContentLibrary()
    items = lib.list_content()
    assert len(items) == 14


def test_list_content_by_category():
    lib = ContentLibrary()
    sleep = lib.list_content(category="sleep")
    assert all(i["category"] == "sleep" for i in sleep)
    assert len(sleep) >= 2


def test_list_content_featured():
    lib = ContentLibrary()
    featured = lib.list_content(featured=True)
    assert len(featured) >= 4
    assert all(i["featured"] for i in featured)


def test_list_content_search():
    lib = ContentLibrary()
    results = lib.list_content(search="gamma")
    assert len(results) >= 1


def test_get_content():
    lib = ContentLibrary()
    item = lib.get_content("sleep-deep-delta-001")
    assert item is not None
    assert item["title"] == "Deep Delta Sleep Journey"
    assert lib.get_content("nonexistent") is None


def test_get_categories():
    lib = ContentLibrary()
    cats = lib.get_categories()
    names = [c["category"] for c in cats]
    assert "sleep" in names
    assert "focus" in names


def test_rate_content():
    lib = ContentLibrary()
    item = lib.get_content("focus-deep-work-001")
    old_count = item["rating_count"]
    result = lib.rate_content("focus-deep-work-001", 5)
    assert result is not None
    assert result["count"] == old_count + 1
    assert lib.rate_content("nonexistent", 5) is None


def test_record_play():
    lib = ContentLibrary()
    item_before = lib.get_content("focus-deep-work-001")
    old_count = item_before["play_count"]
    result = lib.record_play("u1", "focus-deep-work-001")
    assert result["recorded"] is True
    item_after = lib.get_content("focus-deep-work-001")
    assert item_after["play_count"] == old_count + 1


def test_get_history():
    lib = ContentLibrary()
    lib.record_play("u1", "sleep-deep-delta-001")
    lib.record_play("u1", "focus-deep-work-001")
    history = lib.get_history("u1")
    assert len(history) == 2


def test_toggle_favorite():
    lib = ContentLibrary()
    r1 = lib.toggle_favorite("u1", "sleep-deep-delta-001")
    assert r1["favorited"] is True
    r2 = lib.toggle_favorite("u1", "sleep-deep-delta-001")
    assert r2["favorited"] is False


def test_get_favorites():
    lib = ContentLibrary()
    lib.toggle_favorite("u1", "sleep-deep-delta-001")
    lib.toggle_favorite("u1", "focus-deep-work-001")
    favs = lib.get_favorites("u1")
    assert len(favs) == 2


def test_create_playlist():
    lib = ContentLibrary()
    pl = lib.create_playlist(
        "u1",
        "Sleep Mix",
        content_ids=["sleep-deep-delta-001", "sleep-onset-001"],
    )
    assert pl["playlist_id"]
    assert pl["title"] == "Sleep Mix"
    assert len(pl["content_ids"]) == 2


def test_list_playlists():
    lib = ContentLibrary()
    lib.create_playlist("u1", "A")
    lib.create_playlist("u2", "B", is_public=True)
    assert len(lib.list_playlists()) == 2
    assert len(lib.list_playlists(user_id="u1")) == 1
    assert len(lib.list_playlists(public_only=True)) == 1


def test_get_playlist_with_items():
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


def test_add_to_playlist():
    lib = ContentLibrary()
    pl = lib.create_playlist("u1", "Test")
    result = lib.add_to_playlist(pl["playlist_id"], "focus-deep-work-001")
    assert result is not None
    assert "focus-deep-work-001" in result["content_ids"]
    assert lib.add_to_playlist("nonexistent", "x") is None


def test_get_featured():
    lib = ContentLibrary()
    featured = lib.get_featured()
    assert len(featured) >= 4


def test_get_recommendations_no_history():
    lib = ContentLibrary()
    recs = lib.get_recommendations("u1")
    assert len(recs) >= 1


def test_get_recommendations_with_history():
    lib = ContentLibrary()
    lib.record_play("u1", "sleep-deep-delta-001")
    lib.record_play("u1", "sleep-onset-001")
    recs = lib.get_recommendations("u1")
    assert all(r["category"] == "sleep" for r in recs)
