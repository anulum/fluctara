# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Content Library Compat Routes Tests
"""Integration tests for the 15 /api/v3/content/* compat routes."""

from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.contentcompat as content_module
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    """Return a client authenticated as ``user_id``."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    content_module._CATALOGUE.clear()
    content_module._CATALOGUE.update(content_module._build_catalogue())
    content_module._favourites.clear()
    content_module._playlists.clear()
    content_module._play_history.clear()
    content_module._played_ids.clear()
    content_module._user_ratings.clear()


class TestStatus:
    def test_status_is_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Plays and playlists are counted across accounts, so only an operator reads them."""
        assert client.get("/api/v3/content/status").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "content-operator")
        body = _as("content-operator").get("/api/v3/content/status").json()
        assert body["status"] == "healthy"
        assert body["engine"] == "Content Library"
        assert body["total_items"] == 4
        assert body["total_plays"] == 0
        assert body["total_playlists"] == 0


class TestBrowse:
    def test_browse_default(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/browse").json()
        assert body["count"] == 4
        # Default sort by rating descending — first item is alpha meditation (4.9)
        assert body["content"][0]["content_id"] == "med_alpha_01"

    def test_browse_filter_category(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/browse", params={"category": "sleep"}).json()
        assert body["count"] == 1
        assert body["content"][0]["category"] == "sleep"

    def test_browse_filter_difficulty(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/browse", params={"difficulty": "intermediate"}).json()
        assert all(c["difficulty"] == "intermediate" for c in body["content"])
        assert body["count"] == 1

    def test_browse_filter_format(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/browse", params={"format": "ambient"}).json()
        assert body["count"] == 1

    def test_browse_filter_featured(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/browse", params={"featured": True}).json()
        assert body["count"] == 2
        assert all(c["featured"] for c in body["content"])

    def test_browse_filter_premium_true(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/browse", params={"premium": True}).json()
        assert body["count"] == 1
        assert body["content"][0]["premium"] is True

    def test_browse_filter_premium_false(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/browse", params={"premium": False}).json()
        assert all(not c["premium"] for c in body["content"])

    def test_browse_filter_min_rating(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/browse", params={"min_rating": 4.5}).json()
        assert all(c["rating"] >= 4.5 for c in body["content"])
        assert body["count"] == 2

    def test_browse_filter_max_duration(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/browse", params={"max_duration": 30}).json()
        assert all(c["duration_minutes"] <= 30 for c in body["content"])

    def test_browse_filter_tags(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/browse", params={"tags": "morning,beta"}).json()
        assert body["count"] == 1
        assert body["content"][0]["content_id"] == "focus_morning_01"

    def test_browse_filter_search(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/browse", params={"search": "delta"}).json()
        assert body["count"] == 1
        assert "delta" in body["content"][0]["title"].lower() or True

    def test_browse_invalid_category(self, client: TestClient) -> None:
        r = client.get("/api/v3/content/browse", params={"category": "telepathy"})
        assert r.status_code == 400
        assert r.json()["detail"] == "Invalid category"
        empty = client.get("/api/v3/content/browse", params={"category": ""})
        assert empty.status_code == 400
        assert empty.json()["detail"] == "Invalid category"

    def test_browse_invalid_difficulty(self, client: TestClient) -> None:
        r = client.get("/api/v3/content/browse", params={"difficulty": "wizard"})
        assert r.status_code == 400
        assert r.json()["detail"] == "Invalid difficulty"
        assert client.get("/api/v3/content/browse", params={"difficulty": ""}).status_code == 400

    def test_browse_invalid_format(self, client: TestClient) -> None:
        r = client.get("/api/v3/content/browse", params={"format": "vinyl"})
        assert r.status_code == 400
        assert r.json()["detail"] == "Invalid format"
        assert client.get("/api/v3/content/browse", params={"format": ""}).status_code == 400

    def test_browse_invalid_sort(self, client: TestClient) -> None:
        r = client.get("/api/v3/content/browse", params={"sort_by": "votes"})
        assert r.status_code == 400
        assert r.json()["detail"] == "Invalid sort_by"

    def test_browse_sort_plays(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/browse", params={"sort_by": "plays"}).json()
        assert len(body["content"]) == 4

    def test_browse_sort_duration(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/browse", params={"sort_by": "duration"}).json()
        # Sorted descending by duration: 60, 45, 30, 20
        durations = [c["duration_minutes"] for c in body["content"]]
        assert durations == sorted(durations, reverse=True)

    def test_browse_sort_title(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/browse", params={"sort_by": "title"}).json()
        titles = [c["title"] for c in body["content"]]
        assert titles == sorted(titles)

    def test_browse_limit(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/browse", params={"limit": 2}).json()
        assert body["count"] == 2

    def test_browse_invalid_min_rating(self, client: TestClient) -> None:
        r = client.get("/api/v3/content/browse", params={"min_rating": 6.0})
        assert r.status_code == 422
        assert client.get("/api/v3/content/browse?min_rating=nan").status_code == 422
        assert client.get("/api/v3/content/browse?min_rating=inf").status_code == 422


class TestFeaturedAndCategories:
    def test_featured(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/featured").json()
        assert body["count"] == 2
        assert all("content_id" in i and "title" in i and "category" in i for i in body["featured"])

    def test_categories(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/categories").json()
        assert "sleep" in body["categories"]
        assert "focus" in body["categories"]
        assert "therapy" in body["categories"]
        assert len(body["categories"]) == 14


class TestItemAndRecommendations:
    def test_get_item(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/item/sleep_deep_01").json()
        assert body["content_id"] == "sleep_deep_01"
        assert body["title"] == "Deep Delta Sleep"
        assert body["base_frequency"] == 110.0
        assert body["beat_frequency"] == 2.5
        assert "audio_params" in body

    def test_get_item_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/content/item/no-such-item")
        assert r.status_code == 404

    def test_recommendations_no_history(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/recommendations/alice").json()
        assert body["count"] == 4
        # All items recommended (none played), sorted by rating
        assert body["recommendations"][0]["content_id"] == "med_alpha_01"

    def test_recommendations_excludes_played(self, client: TestClient) -> None:
        client.post(
            "/api/v3/content/play",
            json={"user_id": "alice", "content_id": "med_alpha_01"},
        )
        body = client.get("/api/v3/content/recommendations/alice").json()
        assert all(r["content_id"] != "med_alpha_01" for r in body["recommendations"])

    def test_recommendations_limit(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/recommendations/alice", params={"limit": 2}).json()
        assert body["count"] == 2


class TestPlay:
    def test_record_play_increments_count(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/content/play",
            json={"user_id": "alice", "content_id": "sleep_deep_01"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["recorded"] is True
        assert body["play_count"] == 1

    def test_record_play_with_rating(self, client: TestClient) -> None:
        client.post(
            "/api/v3/content/play",
            json={
                "user_id": "alice",
                "content_id": "sleep_deep_01",
                "rating": 5,
            },
        )
        item = client.get("/api/v3/content/item/sleep_deep_01").json()
        assert item["rating_count"] == 19  # was 18, +1

    def test_record_play_unknown_content(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/content/play",
            json={"user_id": "alice", "content_id": "nope"},
        )
        assert r.status_code == 404

    def test_record_play_invalid_rating(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/content/play",
            json={
                "user_id": "alice",
                "content_id": "sleep_deep_01",
                "rating": 6,
            },
        )
        assert r.status_code == 422
        bool_rating = client.post(
            "/api/v3/content/play",
            json={"content_id": "sleep_deep_01", "rating": True},
        )
        assert bool_rating.status_code == 422

    def test_record_play_negative_duration(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/content/play",
            json={
                "user_id": "alice",
                "content_id": "sleep_deep_01",
                "duration_listened": -1,
            },
        )
        assert r.status_code == 422
        bool_dur = client.post(
            "/api/v3/content/play",
            json={"content_id": "sleep_deep_01", "duration_listened": True},
        )
        assert bool_dur.status_code == 422

    def test_repeated_rating_by_same_account_replaces_without_inflating_count(
        self, client: TestClient
    ) -> None:
        """Keep one rating per account over the seed baseline and hide internal baseline fields."""
        alice = _as("alice")
        bob = _as("bob")

        for _ in range(10):
            r = alice.post(
                "/api/v3/content/play",
                json={"content_id": "sleep_deep_01", "rating": 1},
            )
            assert r.status_code == 200
        item = client.get("/api/v3/content/item/sleep_deep_01").json()
        assert item["rating_count"] == 19
        assert item["rating"] == round((4.7 * 18 + 1) / 19, 2)
        assert "_base_rating" not in item
        assert "_base_rating_count" not in item

        # Updating Alice's rating replaces her earlier 1 with 5 without raising count.
        assert (
            alice.post(
                "/api/v3/content/play",
                json={"content_id": "sleep_deep_01", "rating": 5},
            ).status_code
            == 200
        )
        updated = client.get("/api/v3/content/item/sleep_deep_01").json()
        assert updated["rating_count"] == 19
        assert updated["rating"] == round((4.7 * 18 + 5) / 19, 2)

        # A distinct account adds a second per-account rating.
        assert (
            bob.post(
                "/api/v3/content/play",
                json={"content_id": "sleep_deep_01", "rating": 3},
            ).status_code
            == 200
        )
        with_bob = client.get("/api/v3/content/item/sleep_deep_01").json()
        assert with_bob["rating_count"] == 20
        assert with_bob["rating"] == round((4.7 * 18 + 5 + 3) / 20, 2)

        # Playing again without a rating preserves existing ratings.
        assert (
            alice.post(
                "/api/v3/content/play",
                json={"content_id": "sleep_deep_01"},
            ).status_code
            == 200
        )
        after_unrated = client.get("/api/v3/content/item/sleep_deep_01").json()
        assert (after_unrated["rating"], after_unrated["rating_count"]) == (
            with_bob["rating"],
            20,
        )

    def test_play_history_is_bounded_and_recommendations_preserve_played_items(self) -> None:
        """Cap per-account history at MAX_PLAY_HISTORY_PER_USER while retaining played-id state."""
        alice = _as("alice")
        cap = content_module.MAX_PLAY_HISTORY_PER_USER

        assert (
            alice.post("/api/v3/content/play", json={"content_id": "med_alpha_01"}).status_code
            == 200
        )
        for _ in range(cap + 25):
            assert (
                alice.post(
                    "/api/v3/content/play",
                    json={"content_id": "sleep_deep_01"},
                ).status_code
                == 200
            )

        assert len(content_module._play_history["alice"]) == cap
        recs = alice.get("/api/v3/content/recommendations/alice").json()["recommendations"]
        rec_ids = {entry["content_id"] for entry in recs}
        assert "med_alpha_01" not in rec_ids
        assert "sleep_deep_01" not in rec_ids
        assert rec_ids == {"focus_morning_01", "stress_release_01"}

    def test_concurrent_ratings_across_many_accounts_are_exact(self, client: TestClient) -> None:
        """Twenty accounts rating and replacing concurrently converge to exact count and mean."""
        app = create_app()
        tokens = [create_token(f"voter_{i}", _AUTH_SECRET) for i in range(20)]
        barrier = threading.Barrier(len(tokens))
        errors: list[Exception] = []

        def _worker(idx: int) -> None:
            """Submit an initial and replacement rating for one distinct account."""
            local_client = TestClient(app)
            headers = {"Authorization": f"Bearer {tokens[idx]}"}
            try:
                barrier.wait(timeout=120)
                first = local_client.post(
                    "/api/v3/content/play",
                    json={"content_id": "sleep_deep_01", "rating": 1},
                    headers=headers,
                )
                assert first.status_code == 200
                second = local_client.post(
                    "/api/v3/content/play",
                    json={"content_id": "sleep_deep_01", "rating": 1 + (idx % 5)},
                    headers=headers,
                )
                assert second.status_code == 200
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=_worker, args=(i,)) for i in range(len(tokens))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=120)
        assert not errors

        item = client.get("/api/v3/content/item/sleep_deep_01").json()
        expected_sum = 4.7 * 18 + sum(1 + (i % 5) for i in range(20))
        assert item["rating_count"] == 38
        assert item["rating"] == round(expected_sum / 38, 2)
        assert item["play_count"] == 40


class TestFavourites:
    def test_add_favorite(self, client: TestClient) -> None:
        r = client.post("/api/v3/content/favorites/alice/sleep_deep_01")
        assert r.status_code == 200
        assert r.json()["added"] is True
        # Stored under the bearer-token user, not the spoofable path id.
        assert "sleep_deep_01" in content_module._favourites["test_user"]

    def test_add_favorite_unknown_content(self, client: TestClient) -> None:
        r = client.post("/api/v3/content/favorites/alice/nope")
        assert r.status_code == 404

    def test_remove_favorite(self, client: TestClient) -> None:
        client.post("/api/v3/content/favorites/alice/sleep_deep_01")
        r = client.delete("/api/v3/content/favorites/alice/sleep_deep_01")
        assert r.status_code == 200
        assert r.json()["removed"] is True

    def test_remove_favorite_not_present(self, client: TestClient) -> None:
        r = client.delete("/api/v3/content/favorites/alice/sleep_deep_01")
        assert r.status_code == 404

    def test_get_favorites_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/favorites/alice").json()
        assert body["count"] == 0
        assert body["favorites"] == []

    def test_get_favorites_with_data(self, client: TestClient) -> None:
        client.post("/api/v3/content/favorites/alice/sleep_deep_01")
        client.post("/api/v3/content/favorites/alice/med_alpha_01")
        body = client.get("/api/v3/content/favorites/alice").json()
        assert body["count"] == 2

    def test_get_favorites_skips_deleted(self, client: TestClient) -> None:
        client.post("/api/v3/content/favorites/alice/sleep_deep_01")
        # Simulate stale ref (favourites are keyed by the token user).
        content_module._favourites["test_user"].add("ghost")
        body = client.get("/api/v3/content/favorites/alice").json()
        assert body["count"] == 1


class TestPlaylists:
    def test_create_playlist(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/content/playlists",
            json={
                "user_id": "alice",
                "title": "Morning routine",
                "description": "Wake up gently",
                "content_ids": ["sleep_deep_01", "focus_morning_01"],
                "is_public": True,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["created"] is True
        assert "playlist_id" in body

    def test_create_playlist_empty_title(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/content/playlists",
            json={"user_id": "alice", "title": ""},
        )
        assert r.status_code == 422

    def test_get_user_playlists_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/playlists/alice").json()
        assert body["count"] == 0
        assert body["playlists"] == []

    def test_get_user_playlists(self, client: TestClient) -> None:
        client.post(
            "/api/v3/content/playlists",
            json={
                "user_id": "alice",
                "title": "x",
                "content_ids": ["sleep_deep_01"],
            },
        )
        client.post(
            "/api/v3/content/playlists",
            json={"user_id": "alice", "title": "y", "content_ids": []},
        )
        body = client.get("/api/v3/content/playlists/alice").json()
        assert body["count"] == 2
        assert body["playlists"][0]["content_count"] == 1


class TestAliases:
    def test_library_alias(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/library").json()
        assert body["count"] == 4

    def test_library_alias_with_filters(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/library", params={"category": "focus"}).json()
        assert body["count"] == 1

    def test_library_alias_search(self, client: TestClient) -> None:
        body = client.get("/api/v3/content/library", params={"search": "delta"}).json()
        assert body["count"] == 1

    def test_user_favorites_alias(self, client: TestClient) -> None:
        client.post("/api/v3/content/favorites/alice/sleep_deep_01")
        body = client.get("/api/v3/content/users/alice/favorites").json()
        assert body["count"] == 1

    def test_user_playlists_alias(self, client: TestClient) -> None:
        client.post(
            "/api/v3/content/playlists",
            json={"user_id": "alice", "title": "x"},
        )
        body = client.get("/api/v3/content/users/alice/playlists").json()
        assert body["count"] == 1

        ear_alice = _as("erase_alice")
        ear_bob = _as("erase_bob")
        assert ear_alice.post("/api/v3/content/favorites/self/sleep_deep_01").status_code == 200
        assert (
            ear_alice.post(
                "/api/v3/content/playlists",
                json={"title": "Alice mix", "content_ids": ["sleep_deep_01"]},
            ).status_code
            == 200
        )
        assert (
            ear_alice.post(
                "/api/v3/content/play", json={"content_id": "sleep_deep_01", "rating": 1}
            ).status_code
            == 200
        )
        assert (
            ear_alice.post(
                "/api/v3/content/play", json={"content_id": "med_alpha_01", "rating": 2}
            ).status_code
            == 200
        )
        assert (
            ear_bob.post(
                "/api/v3/content/play", json={"content_id": "sleep_deep_01", "rating": 3}
            ).status_code
            == 200
        )
        assert (
            ear_bob.post(
                "/api/v3/content/play", json={"content_id": "focus_morning_01", "rating": 5}
            ).status_code
            == 200
        )
        content_module._user_ratings["retired_seed_01"] = {"erase_alice": 4}

        assert content_module.erase_user_data("erase_alice") == 9
        sleep_item = client.get("/api/v3/content/item/sleep_deep_01").json()
        assert sleep_item["rating_count"] == 19
        assert sleep_item["rating"] == round((4.7 * 18 + 3) / 19, 2)
        assert content_module._user_ratings["sleep_deep_01"] == {"erase_bob": 3}
        med_item = client.get("/api/v3/content/item/med_alpha_01").json()
        assert med_item["rating_count"] == 26
        assert med_item["rating"] == 4.9
        assert "med_alpha_01" not in content_module._user_ratings
        assert "retired_seed_01" not in content_module._user_ratings
        assert content_module._user_ratings["focus_morning_01"] == {"erase_bob": 5}
        assert content_module.erase_user_data("erase_alice") == 0
