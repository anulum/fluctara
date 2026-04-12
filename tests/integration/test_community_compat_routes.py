# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 22 Community Compat Routes Tests
"""Integration tests for the 30 /api/v3/community/* compat routes."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.communitycompat as cm_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    cm_module._profiles.clear()
    cm_module._protocols.clear()
    cm_module._protocol_likes.clear()
    cm_module._user_libraries.clear()
    cm_module._sessions.clear()
    cm_module._session_chat.clear()
    cm_module._challenges.clear()


def _create_profile(
    client: TestClient,
    *,
    user_id: str = "alice",
    display_name: str = "Alice",
    bio: str = "",
    specialties: list[str] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "user_id": user_id,
        "display_name": display_name,
        "bio": bio,
    }
    if specialties is not None:
        payload["specialties"] = specialties
    r = client.post("/api/v3/community/profile", json=payload)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _share_protocol(
    client: TestClient,
    *,
    creator_id: str = "alice",
    creator_name: str = "Alice",
    name: str = "Focus 20",
    goal: str = "focus",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    r = client.post(
        "/api/v3/community/marketplace/share",
        json={
            "creator_id": creator_id,
            "creator_name": creator_name,
            "name": name,
            "description": "A protocol for sustained attention.",
            "goal": goal,
            "parameters": {"duration": 20},
            "tags": tags or ["focus"],
        },
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _create_session(
    client: TestClient,
    *,
    host_id: str = "alice",
    chat_enabled: bool = True,
    scheduled_time: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "host_id": host_id,
        "host_name": "Alice",
        "title": "Focus Hour",
        "description": "Group focus session",
        "mode": "synchronized",
        "protocol": {"goal": "focus"},
        "max_participants": 5,
        "chat_enabled": chat_enabled,
    }
    if scheduled_time:
        payload["scheduled_time"] = scheduled_time
    r = client.post("/api/v3/community/sessions", json=payload)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _create_challenge(client: TestClient, *, title: str = "30-day Focus") -> dict[str, Any]:
    r = client.post(
        "/api/v3/community/challenges",
        json={
            "creator_id": "alice",
            "title": title,
            "description": "Hold focus for 30 days",
            "challenge_type": "individual",
            "goal_value": 30,
            "duration_days": 30,
        },
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


class TestStatus:
    def test_status(self, client: TestClient) -> None:
        body = client.get("/api/v3/community/status").json()
        assert body["phase"] == 22
        assert body["status"] == "active"


# -----------------------------------------------------------------------------
# Profiles & follow graph
# -----------------------------------------------------------------------------


class TestProfiles:
    def test_create(self, client: TestClient) -> None:
        body = _create_profile(client)
        assert body["status"] == "created"
        assert body["profile"]["user_id"] == "alice"

    def test_create_duplicate_400(self, client: TestClient) -> None:
        _create_profile(client)
        r = client.post(
            "/api/v3/community/profile",
            json={"user_id": "alice", "display_name": "Alice"},
        )
        assert r.status_code == 400

    def test_get(self, client: TestClient) -> None:
        _create_profile(client)
        body = client.get("/api/v3/community/profile/alice").json()
        assert body["user_id"] == "alice"

    def test_get_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/community/profile/ghost")
        assert r.status_code == 404

    def test_update_each_field(self, client: TestClient) -> None:
        _create_profile(client)
        r = client.put(
            "/api/v3/community/profile/alice",
            json={
                "display_name": "Alicia",
                "bio": "new bio",
                "avatar_url": "https://example.com/a.jpg",
                "specialties": ["focus", "calm"],
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["profile"]["display_name"] == "Alicia"
        assert body["profile"]["bio"] == "new bio"
        # Adding specialties promotes the role to expert.
        assert body["profile"]["role"] == "expert"

    def test_update_clears_specialties_keeps_member(self, client: TestClient) -> None:
        _create_profile(client)
        r = client.put(
            "/api/v3/community/profile/alice",
            json={"specialties": []},
        )
        assert r.status_code == 200
        body = client.get("/api/v3/community/profile/alice").json()
        # Empty specialties → no role promotion
        assert body["role"] == "member"

    def test_update_only_bio_skips_specialties_block(self, client: TestClient) -> None:
        # Update payload omits specialties → exercises the
        # `specialties is not None` False branch.
        _create_profile(client)
        r = client.put(
            "/api/v3/community/profile/alice",
            json={"bio": "shorter"},
        )
        assert r.status_code == 200
        body = client.get("/api/v3/community/profile/alice").json()
        assert body["bio"] == "shorter"
        assert body["role"] == "member"

    def test_update_404(self, client: TestClient) -> None:
        r = client.put("/api/v3/community/profile/ghost", json={"bio": "x"})
        assert r.status_code == 404

    def test_follow_target_missing_404(self, client: TestClient) -> None:
        r = client.post("/api/v3/community/profile/alice/follow/ghost")
        assert r.status_code == 404

    def test_follow_self_400(self, client: TestClient) -> None:
        _create_profile(client)
        r = client.post("/api/v3/community/profile/alice/follow/alice")
        assert r.status_code == 400

    def test_follow_success(self, client: TestClient) -> None:
        _create_profile(client)
        _create_profile(client, user_id="bob", display_name="Bob")
        body = client.post("/api/v3/community/profile/alice/follow/bob").json()
        assert body["status"] == "followed"
        bob = client.get("/api/v3/community/profile/bob").json()
        assert bob["followers"] == 1

    def test_follow_idempotent(self, client: TestClient) -> None:
        _create_profile(client)
        _create_profile(client, user_id="bob", display_name="Bob")
        client.post("/api/v3/community/profile/alice/follow/bob")
        body = client.post("/api/v3/community/profile/alice/follow/bob").json()
        assert body["status"] == "already_following"

    def test_unfollow_success(self, client: TestClient) -> None:
        _create_profile(client)
        _create_profile(client, user_id="bob", display_name="Bob")
        client.post("/api/v3/community/profile/alice/follow/bob")
        body = client.delete("/api/v3/community/profile/alice/follow/bob").json()
        assert body["status"] == "unfollowed"

    def test_unfollow_not_following(self, client: TestClient) -> None:
        _create_profile(client)
        _create_profile(client, user_id="bob", display_name="Bob")
        body = client.delete("/api/v3/community/profile/alice/follow/bob").json()
        assert body["status"] == "not_following"

    def test_unfollow_when_target_missing(self, client: TestClient) -> None:
        # Actor follows someone, then we delete the target profile to exercise
        # the `target is not None` branch on unfollow.
        _create_profile(client)
        _create_profile(client, user_id="bob", display_name="Bob")
        client.post("/api/v3/community/profile/alice/follow/bob")
        del cm_module._profiles["bob"]
        body = client.delete("/api/v3/community/profile/alice/follow/bob").json()
        assert body["status"] == "unfollowed"

    def test_list_experts_filter(self, client: TestClient) -> None:
        _create_profile(client, specialties=["focus"])
        _create_profile(client, user_id="bob", display_name="Bob", specialties=["calm"])
        # Promote both to expert via update
        client.put(
            "/api/v3/community/profile/alice",
            json={"specialties": ["focus"]},
        )
        client.put(
            "/api/v3/community/profile/bob",
            json={"specialties": ["calm"]},
        )
        body = client.get("/api/v3/community/experts").json()
        assert body["count"] == 2
        body = client.get("/api/v3/community/experts", params={"specialty": "focus"}).json()
        assert body["count"] == 1


# -----------------------------------------------------------------------------
# Marketplace
# -----------------------------------------------------------------------------


class TestMarketplace:
    def test_share(self, client: TestClient) -> None:
        body = _share_protocol(client)
        assert body["protocol"]["protocol_id"].startswith("proto_")

    def test_share_increments_creator_count(self, client: TestClient) -> None:
        _create_profile(client)
        _share_protocol(client)
        prof = client.get("/api/v3/community/profile/alice").json()
        assert prof["protocols_shared"] == 1

    def test_share_invalid_visibility_falls_back(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/community/marketplace/share",
            json={
                "creator_id": "alice",
                "creator_name": "Alice",
                "name": "Focus 20",
                "description": "Sustained attention protocol",
                "goal": "focus",
                "parameters": {},
                "visibility": "BOGUS",
            },
        ).json()
        assert r["protocol"]["visibility"] == "community"

    def test_browse_default(self, client: TestClient) -> None:
        _share_protocol(client)
        body = client.get("/api/v3/community/marketplace/browse").json()
        assert body["count"] == 1

    def test_browse_filtered_by_goal(self, client: TestClient) -> None:
        _share_protocol(client, goal="focus")
        _share_protocol(client, name="Calm 10", goal="calm")
        body = client.get("/api/v3/community/marketplace/browse", params={"goal": "calm"}).json()
        assert body["count"] == 1
        assert body["protocols"][0]["goal"] == "calm"

    def test_browse_filtered_by_tags(self, client: TestClient) -> None:
        _share_protocol(client, tags=["focus", "morning"])
        _share_protocol(client, name="Other", goal="calm", tags=["evening"])
        body = client.get("/api/v3/community/marketplace/browse", params={"tags": "morning"}).json()
        assert body["count"] == 1

    def test_browse_sort_by_rating(self, client: TestClient) -> None:
        first = _share_protocol(client, name="A")
        _share_protocol(client, name="B")
        client.post(
            f"/api/v3/community/marketplace/protocol/{first['protocol']['protocol_id']}/rate",
            json={"user_id": "alice", "rating": 5},
        )
        body = client.get(
            "/api/v3/community/marketplace/browse", params={"sort_by": "rating"}
        ).json()
        # Rated higher comes first
        assert body["protocols"][0]["name"] == "A"

    def test_browse_sort_by_likes(self, client: TestClient) -> None:
        _share_protocol(client, name="A")
        liked = _share_protocol(client, name="B")
        client.post(
            f"/api/v3/community/marketplace/protocol/{liked['protocol']['protocol_id']}/like",
            json={"user_id": "alice"},
        )
        body = client.get(
            "/api/v3/community/marketplace/browse", params={"sort_by": "likes"}
        ).json()
        assert body["protocols"][0]["name"] == "B"

    def test_browse_sort_recent(self, client: TestClient) -> None:
        _share_protocol(client, name="A")
        _share_protocol(client, name="B")
        body = client.get(
            "/api/v3/community/marketplace/browse", params={"sort_by": "recent"}
        ).json()
        # Most recent first → B then A
        assert body["protocols"][0]["name"] == "B"

    def test_get_protocol_existing(self, client: TestClient) -> None:
        s = _share_protocol(client)
        body = client.get(
            f"/api/v3/community/marketplace/protocol/{s['protocol']['protocol_id']}"
        ).json()
        assert body["name"] == "Focus 20"

    def test_get_protocol_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/community/marketplace/protocol/missing")
        assert r.status_code == 404

    def test_download(self, client: TestClient) -> None:
        s = _share_protocol(client)
        pid = s["protocol"]["protocol_id"]
        body = client.post(
            f"/api/v3/community/marketplace/protocol/{pid}/download",
            json={"user_id": "bob"},
        ).json()
        assert body["downloads"] == 1
        # Second download by same user does not duplicate library entry
        client.post(
            f"/api/v3/community/marketplace/protocol/{pid}/download",
            json={"user_id": "bob"},
        )
        library = cm_module._user_libraries["bob"]
        assert library.count(pid) == 1

    def test_download_404(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/community/marketplace/protocol/missing/download",
            json={"user_id": "bob"},
        )
        assert r.status_code == 404

    def test_like_idempotent(self, client: TestClient) -> None:
        s = _share_protocol(client)
        pid = s["protocol"]["protocol_id"]
        client.post(
            f"/api/v3/community/marketplace/protocol/{pid}/like",
            json={"user_id": "bob"},
        )
        client.post(
            f"/api/v3/community/marketplace/protocol/{pid}/like",
            json={"user_id": "bob"},
        )
        body = client.get(f"/api/v3/community/marketplace/protocol/{pid}").json()
        assert body["likes"] == 1

    def test_like_404(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/community/marketplace/protocol/missing/like",
            json={"user_id": "bob"},
        )
        assert r.status_code == 404

    def test_rate(self, client: TestClient) -> None:
        s = _share_protocol(client)
        pid = s["protocol"]["protocol_id"]
        for rating in (4, 5):
            client.post(
                f"/api/v3/community/marketplace/protocol/{pid}/rate",
                json={"user_id": "bob", "rating": rating},
            )
        body = client.get(f"/api/v3/community/marketplace/protocol/{pid}").json()
        assert body["rating"] == 4.5
        assert body["rating_count"] == 2

    def test_rate_404(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/community/marketplace/protocol/missing/rate",
            json={"user_id": "bob", "rating": 4},
        )
        assert r.status_code == 404

    def test_library(self, client: TestClient) -> None:
        s = _share_protocol(client)
        pid = s["protocol"]["protocol_id"]
        client.post(
            f"/api/v3/community/marketplace/protocol/{pid}/download",
            json={"user_id": "bob"},
        )
        body = client.get("/api/v3/community/marketplace/library/bob").json()
        assert body["count"] == 1


# -----------------------------------------------------------------------------
# Sessions
# -----------------------------------------------------------------------------


class TestSessions:
    def test_create_active(self, client: TestClient) -> None:
        body = _create_session(client)
        assert body["session"]["status"] == "active"
        assert body["session"]["session_id"].startswith("sess_")

    def test_create_scheduled(self, client: TestClient) -> None:
        body = _create_session(client, scheduled_time="2026-12-31T18:00:00+00:00")
        assert body["session"]["status"] == "scheduled"
        assert body["session"]["scheduled_time"]

    def test_create_invalid_mode_falls_back(self, client: TestClient) -> None:
        # Invalid mode silently falls back to "synchronized" per
        # the standalone contract.
        r = client.post(
            "/api/v3/community/sessions",
            json={
                "host_id": "alice",
                "host_name": "Alice",
                "title": "x",
                "protocol": {},
                "mode": "BOGUS",
            },
        ).json()
        assert r["session"]["mode"] == "synchronized"

    def test_create_invalid_scheduled_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/community/sessions",
            json={
                "host_id": "alice",
                "host_name": "Alice",
                "title": "x",
                "protocol": {},
                "scheduled_time": "not-a-date",
            },
        )
        assert r.status_code == 400

    def test_active_list(self, client: TestClient) -> None:
        _create_session(client)
        body = client.get("/api/v3/community/sessions/active").json()
        assert body["count"] == 1

    def test_scheduled_list(self, client: TestClient) -> None:
        _create_session(client, scheduled_time="2026-12-31T18:00:00+00:00")
        body = client.get("/api/v3/community/sessions/scheduled").json()
        assert body["count"] == 1

    def test_get(self, client: TestClient) -> None:
        s = _create_session(client)
        body = client.get(f"/api/v3/community/sessions/{s['session']['session_id']}").json()
        assert body["session_id"] == s["session"]["session_id"]

    def test_get_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/community/sessions/missing")
        assert r.status_code == 404

    def test_join(self, client: TestClient) -> None:
        s = _create_session(client)
        body = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/join",
            json={"user_id": "bob", "user_name": "Bob"},
        ).json()
        assert body["status"] == "joined"

    def test_join_full_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/community/sessions",
            json={
                "host_id": "alice",
                "host_name": "Alice",
                "title": "x",
                "protocol": {},
                "max_participants": 2,
            },
        ).json()
        client.post(
            f"/api/v3/community/sessions/{r['session']['session_id']}/join",
            json={"user_id": "bob", "user_name": "Bob"},
        )
        r2 = client.post(
            f"/api/v3/community/sessions/{r['session']['session_id']}/join",
            json={"user_id": "carol", "user_name": "Carol"},
        )
        assert r2.status_code == 400

    def test_join_ended_400(self, client: TestClient) -> None:
        s = _create_session(client)
        cm_module._sessions[s["session"]["session_id"]]["status"] = "ended"
        r = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/join",
            json={"user_id": "bob", "user_name": "Bob"},
        )
        assert r.status_code == 400

    def test_leave_success(self, client: TestClient) -> None:
        s = _create_session(client)
        client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/join",
            json={"user_id": "bob", "user_name": "Bob"},
        )
        body = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/leave",
            json={"user_id": "bob", "user_name": "Bob"},
        ).json()
        assert body["status"] == "left"

    def test_leave_not_in_session(self, client: TestClient) -> None:
        s = _create_session(client)
        body = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/leave",
            json={"user_id": "ghost", "user_name": "Ghost"},
        ).json()
        assert body["status"] == "not_in_session"

    def test_start_scheduled(self, client: TestClient) -> None:
        s = _create_session(client, scheduled_time="2026-12-31T18:00:00+00:00")
        body = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/start",
            json={"user_id": "alice"},
        ).json()
        assert body["status"] == "started"

    def test_start_not_host_403(self, client: TestClient) -> None:
        s = _create_session(client, scheduled_time="2026-12-31T18:00:00+00:00")
        r = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/start",
            json={"user_id": "bob"},
        )
        assert r.status_code == 403

    def test_start_already_active_403(self, client: TestClient) -> None:
        s = _create_session(client)
        r = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/start",
            json={"user_id": "alice"},
        )
        assert r.status_code == 403

    def test_end_success(self, client: TestClient) -> None:
        s = _create_session(client)
        body = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/end",
            json={"user_id": "alice"},
        ).json()
        assert body["status"] == "ended"

    def test_end_not_host_403(self, client: TestClient) -> None:
        s = _create_session(client)
        r = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/end",
            json={"user_id": "bob"},
        )
        assert r.status_code == 403

    def test_chat_send_and_get(self, client: TestClient) -> None:
        s = _create_session(client)
        client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/chat",
            json={"user_id": "alice", "user_name": "Alice", "content": "hi"},
        )
        body = client.get(f"/api/v3/community/sessions/{s['session']['session_id']}/chat").json()
        assert len(body["messages"]) == 1
        assert body["messages"][0]["content"] == "hi"

    def test_chat_disabled_400(self, client: TestClient) -> None:
        s = _create_session(client, chat_enabled=False)
        r = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/chat",
            json={"user_id": "alice", "user_name": "Alice", "content": "hi"},
        )
        assert r.status_code == 400

    def test_chat_after_end_400(self, client: TestClient) -> None:
        s = _create_session(client)
        client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/end",
            json={"user_id": "alice"},
        )
        r = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/chat",
            json={"user_id": "alice", "user_name": "Alice", "content": "hi"},
        )
        assert r.status_code == 400

    def test_chat_non_member_400(self, client: TestClient) -> None:
        s = _create_session(client)
        r = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/chat",
            json={"user_id": "ghost", "user_name": "Ghost", "content": "hi"},
        )
        assert r.status_code == 400


# -----------------------------------------------------------------------------
# Challenges
# -----------------------------------------------------------------------------


class TestChallenges:
    def test_create(self, client: TestClient) -> None:
        body = _create_challenge(client)
        assert body["challenge"]["challenge_id"].startswith("chal_")

    def test_create_invalid_type_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/community/challenges",
            json={
                "creator_id": "alice",
                "title": "x",
                "challenge_type": "BOGUS",
                "goal_value": 1,
                "duration_days": 1,
            },
        )
        assert r.status_code == 400

    def test_active_list(self, client: TestClient) -> None:
        _create_challenge(client)
        body = client.get("/api/v3/community/challenges/active").json()
        assert body["count"] == 1

    def test_get(self, client: TestClient) -> None:
        c = _create_challenge(client)
        body = client.get(f"/api/v3/community/challenges/{c['challenge']['challenge_id']}").json()
        assert body["challenge_id"] == c["challenge"]["challenge_id"]

    def test_get_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/community/challenges/missing")
        assert r.status_code == 404

    def test_join(self, client: TestClient) -> None:
        c = _create_challenge(client)
        body = client.post(
            f"/api/v3/community/challenges/{c['challenge']['challenge_id']}/join",
            json={"user_id": "bob"},
        ).json()
        assert body["status"] == "joined"

    def test_join_already_400(self, client: TestClient) -> None:
        c = _create_challenge(client)
        client.post(
            f"/api/v3/community/challenges/{c['challenge']['challenge_id']}/join",
            json={"user_id": "bob"},
        )
        r = client.post(
            f"/api/v3/community/challenges/{c['challenge']['challenge_id']}/join",
            json={"user_id": "bob"},
        )
        assert r.status_code == 400

    def test_join_inactive_400(self, client: TestClient) -> None:
        c = _create_challenge(client)
        cm_module._challenges[c["challenge"]["challenge_id"]]["status"] = "ended"
        r = client.post(
            f"/api/v3/community/challenges/{c['challenge']['challenge_id']}/join",
            json={"user_id": "bob"},
        )
        assert r.status_code == 400

    def test_progress_success(self, client: TestClient) -> None:
        c = _create_challenge(client)
        cid = c["challenge"]["challenge_id"]
        client.post(f"/api/v3/community/challenges/{cid}/join", json={"user_id": "bob"})
        body = client.post(
            f"/api/v3/community/challenges/{cid}/progress",
            json={"user_id": "bob", "progress": 5},
        ).json()
        assert body["progress"] == 5

    def test_progress_negative_400(self, client: TestClient) -> None:
        c = _create_challenge(client)
        r = client.post(
            f"/api/v3/community/challenges/{c['challenge']['challenge_id']}/progress",
            json={"user_id": "bob", "progress": -1},
        )
        assert r.status_code == 400

    def test_progress_not_joined_400(self, client: TestClient) -> None:
        c = _create_challenge(client)
        r = client.post(
            f"/api/v3/community/challenges/{c['challenge']['challenge_id']}/progress",
            json={"user_id": "ghost", "progress": 5},
        )
        assert r.status_code == 400

    def test_user_challenges(self, client: TestClient) -> None:
        c = _create_challenge(client)
        client.post(
            f"/api/v3/community/challenges/{c['challenge']['challenge_id']}/join",
            json={"user_id": "bob"},
        )
        body = client.get("/api/v3/community/challenges/user/bob").json()
        assert body["count"] == 1
