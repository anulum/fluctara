# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 22 Community Compat Routes Tests
"""Integration tests for the /api/v3/community/* compat routes.

Identity is taken from the bearer token: the profile owner, protocol creator,
session host, chat sender and challenge creator are the token user. The default
``client`` fixture authenticates as ``alice``; ``_as("bob")`` mints a second
authenticated caller sharing the same process-local state, so the follow graph,
multi-participant sessions and challenge flows drive distinct token identities
instead of a body field. Public community reads (a profile, a challenge's
participants) stay open; a user's private library is bound to the token.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator, ValuesView
from types import TracebackType
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.communitycompat as cm_module
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('alice', _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    # A distinct authenticated caller; community state is module-global.
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    """Clear community records and both directions of each contribution index."""
    cm_module._profiles.clear()
    cm_module._protocols.clear()
    cm_module._protocol_likes.clear()
    cm_module._protocol_ratings.clear()
    cm_module._user_libraries.clear()
    cm_module._sessions.clear()
    cm_module._session_chat.clear()
    cm_module._challenges.clear()
    cm_module._guest_sessions.clear()
    cm_module._sent_chat.clear()
    cm_module._challenge_entries.clear()


def _create_profile(
    caller: TestClient,
    *,
    display_name: str = "Alice",
    bio: str = "",
    specialties: list[str] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"display_name": display_name, "bio": bio}
    if specialties is not None:
        payload["specialties"] = specialties
    r = caller.post("/api/v3/community/profile", json=payload)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _share_protocol(
    caller: TestClient,
    *,
    creator_name: str = "Alice",
    name: str = "Focus 20",
    goal: str = "focus",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    r = caller.post(
        "/api/v3/community/marketplace/share",
        json={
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
    caller: TestClient,
    *,
    chat_enabled: bool = True,
    scheduled_time: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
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
    r = caller.post("/api/v3/community/sessions", json=payload)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _create_challenge(caller: TestClient, *, title: str = "30-day Focus") -> dict[str, Any]:
    r = caller.post(
        "/api/v3/community/challenges",
        json={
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
    def test_status_is_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Platform-wide community counts are operator state."""
        assert client.get("/api/v3/community/status").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "community-operator")
        body = _as("community-operator").get("/api/v3/community/status").json()
        assert body["status"] == "active"
        assert set(body["stats"]) == {
            "profiles",
            "shared_protocols",
            "active_sessions",
            "active_challenges",
        }


# -----------------------------------------------------------------------------
# Profiles & follow graph
# -----------------------------------------------------------------------------


class TestProfiles:
    def test_create(self, client: TestClient) -> None:
        body = _create_profile(client)
        assert body["status"] == "created"
        assert body["profile"]["user_id"] == "alice"

    def test_create_is_token_not_body(self, client: TestClient) -> None:
        # A spoofed body user_id is ignored; the profile belongs to the token.
        r = client.post(
            "/api/v3/community/profile",
            json={"user_id": "victim", "display_name": "Alice"},
        )
        assert r.status_code == 200
        assert r.json()["profile"]["user_id"] == "alice"

    def test_create_duplicate_400(self, client: TestClient) -> None:
        _create_profile(client)
        r = client.post("/api/v3/community/profile", json={"display_name": "Alice"})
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
        r = client.put("/api/v3/community/profile/alice", json={"specialties": []})
        assert r.status_code == 200
        body = client.get("/api/v3/community/profile/alice").json()
        # Empty specialties → no role promotion
        assert body["role"] == "member"

    def test_update_only_bio_skips_specialties_block(self, client: TestClient) -> None:
        # Update payload omits specialties → exercises the
        # `specialties is not None` False branch.
        _create_profile(client)
        r = client.put("/api/v3/community/profile/alice", json={"bio": "shorter"})
        assert r.status_code == 200
        body = client.get("/api/v3/community/profile/alice").json()
        assert body["bio"] == "shorter"
        assert body["role"] == "member"

    def test_update_404(self, client: TestClient) -> None:
        # The token user has no profile, so editing one 404s (the path is ignored).
        r = client.put("/api/v3/community/profile/ghost", json={"bio": "x"})
        assert r.status_code == 404

    def test_update_is_owner_only(self, client: TestClient) -> None:
        # bob cannot edit alice's profile by passing her id in the path; the
        # route serves bob's own (absent) profile → 404.
        _create_profile(client)
        r = _as("bob").put("/api/v3/community/profile/alice", json={"bio": "hijacked"})
        assert r.status_code == 404
        assert client.get("/api/v3/community/profile/alice").json()["bio"] == ""

    def test_follow_target_missing_404(self, client: TestClient) -> None:
        r = client.post("/api/v3/community/profile/alice/follow/ghost")
        assert r.status_code == 404

    def test_follow_self_400(self, client: TestClient) -> None:
        _create_profile(client)
        r = client.post("/api/v3/community/profile/alice/follow/alice")
        assert r.status_code == 400

    def test_follow_success(self, client: TestClient) -> None:
        _create_profile(client)
        _create_profile(_as("bob"), display_name="Bob")
        body = client.post("/api/v3/community/profile/alice/follow/bob").json()
        assert body["status"] == "followed"
        bob = client.get("/api/v3/community/profile/bob").json()
        assert bob["followers"] == 1

    def test_follow_idempotent(self, client: TestClient) -> None:
        _create_profile(client)
        _create_profile(_as("bob"), display_name="Bob")
        client.post("/api/v3/community/profile/alice/follow/bob")
        body = client.post("/api/v3/community/profile/alice/follow/bob").json()
        assert body["status"] == "already_following"

    def test_unfollow_success(self, client: TestClient) -> None:
        _create_profile(client)
        _create_profile(_as("bob"), display_name="Bob")
        client.post("/api/v3/community/profile/alice/follow/bob")
        body = client.delete("/api/v3/community/profile/alice/follow/bob").json()
        assert body["status"] == "unfollowed"

    def test_unfollow_not_following(self, client: TestClient) -> None:
        _create_profile(client)
        _create_profile(_as("bob"), display_name="Bob")
        body = client.delete("/api/v3/community/profile/alice/follow/bob").json()
        assert body["status"] == "not_following"

    def test_unfollow_when_target_missing(self, client: TestClient) -> None:
        # Actor follows someone, then we delete the target profile to exercise
        # the `target is not None` branch on unfollow.
        _create_profile(client)
        _create_profile(_as("bob"), display_name="Bob")
        client.post("/api/v3/community/profile/alice/follow/bob")
        del cm_module._profiles["bob"]
        body = client.delete("/api/v3/community/profile/alice/follow/bob").json()
        assert body["status"] == "unfollowed"

    def test_list_experts_filter(self, client: TestClient) -> None:
        _create_profile(client, specialties=["focus"])
        _create_profile(_as("bob"), display_name="Bob", specialties=["calm"])
        # Promote both to expert via update (each by their own token).
        client.put("/api/v3/community/profile/alice", json={"specialties": ["focus"]})
        _as("bob").put("/api/v3/community/profile/bob", json={"specialties": ["calm"]})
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
        assert body["protocol"]["creator_id"] == "alice"

    def test_share_increments_creator_count(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        real_profiles = cm_module._profiles
        real_sessions = cm_module._sessions
        checked_reads = 0

        class _HoldTrackingRLock:
            def __init__(self) -> None:
                self._raw = threading.RLock()
                self._depth = 0
                self._owner: int | None = None

            def __enter__(self) -> bool:
                self._raw.acquire()
                self._depth += 1
                self._owner = threading.get_ident()
                return True

            def __exit__(
                self,
                exc_type: type[BaseException] | None,
                exc_val: BaseException | None,
                exc_tb: TracebackType | None,
            ) -> None:
                self._depth -= 1
                if self._depth == 0:
                    self._owner = None
                self._raw.release()

            def assert_held(self) -> None:
                nonlocal checked_reads
                assert self._depth > 0 and self._owner == threading.get_ident()
                checked_reads += 1

        proxy_lock = _HoldTrackingRLock()

        class _LockPinnedSet(set[str]):
            def __len__(self) -> int:
                proxy_lock.assert_held()
                return super().__len__()

            def __contains__(self, item: object) -> bool:
                proxy_lock.assert_held()
                return super().__contains__(item)

            def __iter__(self) -> Iterator[str]:
                proxy_lock.assert_held()
                return super().__iter__()

        class _PinnedProfileDict(dict[str, Any]):
            def __getitem__(self, key: str) -> Any:
                proxy_lock.assert_held()
                return super().__getitem__(key)

            def __setitem__(self, key: str, value: Any) -> None:
                proxy_lock.assert_held()
                super().__setitem__(key, value)

        class _PinnedProfilesStore:
            def get(self, key: str, default: dict[str, Any] | None = None) -> dict[str, Any] | None:
                proxy_lock.assert_held()
                return real_profiles.get(key, default)

            def __contains__(self, key: object) -> bool:
                proxy_lock.assert_held()
                return key in real_profiles

            def __getitem__(self, key: str) -> dict[str, Any]:
                proxy_lock.assert_held()
                return real_profiles[key]

            def __setitem__(self, key: str, value: dict[str, Any]) -> None:
                proxy_lock.assert_held()
                value["followers"] = _LockPinnedSet(value["followers"])
                value["following"] = _LockPinnedSet(value["following"])
                real_profiles[key] = _PinnedProfileDict(value)

            def values(self) -> ValuesView[dict[str, Any]]:
                proxy_lock.assert_held()
                return real_profiles.values()

            def clear(self) -> None:
                real_profiles.clear()

        class _LockPinnedParticipantsDict(dict[str, str]):
            def __len__(self) -> int:
                proxy_lock.assert_held()
                return super().__len__()

            def __contains__(self, key: object) -> bool:
                proxy_lock.assert_held()
                return super().__contains__(key)

            def __setitem__(self, key: str, value: str) -> None:
                proxy_lock.assert_held()
                super().__setitem__(key, value)

        class _PinnedSessionDict(dict[str, Any]):
            def __getitem__(self, key: str) -> Any:
                proxy_lock.assert_held()
                return super().__getitem__(key)

            def __setitem__(self, key: str, value: Any) -> None:
                proxy_lock.assert_held()
                super().__setitem__(key, value)

        class _PinnedSessionsStore:
            def get(self, key: str, default: dict[str, Any] | None = None) -> dict[str, Any] | None:
                proxy_lock.assert_held()
                return real_sessions.get(key, default)

            def __contains__(self, key: object) -> bool:
                proxy_lock.assert_held()
                return key in real_sessions

            def __getitem__(self, key: str) -> dict[str, Any]:
                proxy_lock.assert_held()
                return real_sessions[key]

            def __setitem__(self, key: str, value: dict[str, Any]) -> None:
                proxy_lock.assert_held()
                value["participants"] = _LockPinnedParticipantsDict(value["participants"])
                real_sessions[key] = _PinnedSessionDict(value)

            def values(self) -> ValuesView[dict[str, Any]]:
                proxy_lock.assert_held()
                return real_sessions.values()

            def clear(self) -> None:
                real_sessions.clear()

        monkeypatch.setattr(cm_module, "_LOCK", proxy_lock)
        monkeypatch.setattr(cm_module, "_profiles", _PinnedProfilesStore())
        monkeypatch.setattr(cm_module, "_sessions", _PinnedSessionsStore())

        created = _create_profile(client)
        assert created["profile"]["display_name"] == "Alice"
        updated = client.put(
            "/api/v3/community/profile/alice", json={"specialties": ["meditation"]}
        ).json()
        assert updated["profile"]["role"] == "expert"
        experts = client.get("/api/v3/community/experts", params={"specialty": "meditation"}).json()
        assert experts["count"] == 1
        shared = _share_protocol(client)
        assert shared["protocol"]["creator_name"] == "Alice"
        sess = _create_session(client)["session"]
        assert sess["host_name"] == "Alice"
        assert client.get("/api/v3/community/sessions/active").json()["count"] == 1
        bob = _as("bob")
        _create_profile(bob, display_name="Bob")
        joined = bob.post(
            f"/api/v3/community/sessions/{sess['session_id']}/join",
            json={"user_name": "Ignored"},
        ).json()
        assert joined["session"]["participant_count"] == 2
        chal = _create_challenge(client)["challenge"]
        assert chal["creator_name"] == "Alice"
        prof = client.get("/api/v3/community/profile/alice").json()
        assert prof["protocols_shared"] == 1
        assert checked_reads > 0

    def test_share_invalid_visibility_falls_back_to_private(self, client: TestClient) -> None:
        """An unknown visibility hides the share instead of opening it to every account."""
        r = client.post(
            "/api/v3/community/marketplace/share",
            json={
                "creator_name": "Alice",
                "name": "Focus 20",
                "description": "Sustained attention protocol",
                "goal": "focus",
                "parameters": {},
                "visibility": "BOGUS",
            },
        ).json()
        assert r["protocol"]["visibility"] == "private"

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
            json={"rating": 5},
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
        ).json()
        assert body["downloads"] == 1
        # A second download by the same account neither duplicates the library entry nor counts.
        again = client.post(f"/api/v3/community/marketplace/protocol/{pid}/download").json()
        assert again["downloads"] == 1
        library = cm_module._user_libraries["alice"]
        assert library.count(pid) == 1
        other = _as("bob").post(f"/api/v3/community/marketplace/protocol/{pid}/download").json()
        assert other["downloads"] == 2

    def test_download_404(self, client: TestClient) -> None:
        r = client.post("/api/v3/community/marketplace/protocol/missing/download")
        assert r.status_code == 404

    def test_like_idempotent(self, client: TestClient) -> None:
        s = _share_protocol(client)
        pid = s["protocol"]["protocol_id"]
        client.post(f"/api/v3/community/marketplace/protocol/{pid}/like")
        client.post(f"/api/v3/community/marketplace/protocol/{pid}/like")
        body = client.get(f"/api/v3/community/marketplace/protocol/{pid}").json()
        assert body["likes"] == 1

    def test_like_404(self, client: TestClient) -> None:
        r = client.post("/api/v3/community/marketplace/protocol/missing/like")
        assert r.status_code == 404

    def test_rate(self, client: TestClient) -> None:
        """One rating per account: repeating replaces it, another account adds one."""
        s = _share_protocol(client)
        pid = s["protocol"]["protocol_id"]
        rate = f"/api/v3/community/marketplace/protocol/{pid}/rate"
        for rating in (4, 5):
            answered = client.post(rate, json={"rating": rating})
        assert answered.json() == {"status": "rated", "new_rating": 5.0, "rating_count": 1}
        assert _as("bob").post(rate, json={"rating": 4}).json()["rating_count"] == 2
        body = client.get(f"/api/v3/community/marketplace/protocol/{pid}").json()
        assert body["rating"] == 4.5
        assert body["rating_count"] == 2

    def test_rate_refuses_a_boolean(self, client: TestClient) -> None:
        """A JSON boolean is refused, not read as a rating of 1."""
        pid = _share_protocol(client)["protocol"]["protocol_id"]
        r = client.post(f"/api/v3/community/marketplace/protocol/{pid}/rate", json={"rating": True})
        assert r.status_code == 422

    def test_rate_404(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/community/marketplace/protocol/missing/rate",
            json={"rating": 4},
        )
        assert r.status_code == 404

    def test_library_is_token_bound(self, client: TestClient) -> None:
        s = _share_protocol(client)
        pid = s["protocol"]["protocol_id"]
        client.post(f"/api/v3/community/marketplace/protocol/{pid}/download")
        # The path id is ignored; the route serves the token user's own library.
        body = client.get("/api/v3/community/marketplace/library/bob").json()
        assert body["count"] == 1
        # A different caller's library is empty — no cross-user leak.
        other = _as("bob").get("/api/v3/community/marketplace/library/alice").json()
        assert other["count"] == 0


# -----------------------------------------------------------------------------
# Sessions
# -----------------------------------------------------------------------------


class TestSessions:
    def test_create_active(self, client: TestClient) -> None:
        body = _create_session(client)
        assert body["session"]["status"] == "active"
        assert body["session"]["session_id"].startswith("sess_")
        assert body["session"]["host_id"] == "alice"

    def test_create_scheduled(self, client: TestClient) -> None:
        body = _create_session(client, scheduled_time="2026-12-31T18:00:00+00:00")
        assert body["session"]["status"] == "scheduled"
        assert body["session"]["scheduled_time"]

    def test_create_invalid_mode_falls_back(self, client: TestClient) -> None:
        # Invalid mode silently falls back to "synchronized" per
        # the standalone contract.
        r = client.post(
            "/api/v3/community/sessions",
            json={"host_name": "Alice", "title": "x", "protocol": {}, "mode": "BOGUS"},
        ).json()
        assert r["session"]["mode"] == "synchronized"

    def test_create_invalid_scheduled_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/community/sessions",
            json={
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
        body = (
            _as("bob")
            .post(
                f"/api/v3/community/sessions/{s['session']['session_id']}/join",
                json={"user_name": "Bob"},
            )
            .json()
        )
        assert body["status"] == "joined"
        assert body["session"]["participant_count"] == 2

    def test_join_full_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/community/sessions",
            json={
                "host_name": "Alice",
                "title": "x",
                "protocol": {},
                "max_participants": 2,
            },
        ).json()
        sid = r["session"]["session_id"]
        bob = _as("bob")
        bob.post(f"/api/v3/community/sessions/{sid}/join", json={"user_name": "Bob"})
        r2 = _as("carol").post(
            f"/api/v3/community/sessions/{sid}/join",
            json={"user_name": "Carol"},
        )
        assert r2.status_code == 400
        # An already-joined participant re-joining a full session succeeds idempotently.
        _create_profile(bob, display_name="Bob Updated")
        rejoin = bob.post(f"/api/v3/community/sessions/{sid}/join", json={"user_name": "Ignored"})
        assert rejoin.status_code == 200
        assert rejoin.json()["session"]["participant_count"] == 2
        assert cm_module._sessions[sid]["participants"]["bob"] == "Bob Updated"

    def test_join_ended_400(self, client: TestClient) -> None:
        s = _create_session(client)
        cm_module._sessions[s["session"]["session_id"]]["status"] = "ended"
        r = _as("bob").post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/join",
            json={"user_name": "Bob"},
        )
        assert r.status_code == 400

    def test_leave_success(self, client: TestClient) -> None:
        s = _create_session(client)
        bob = _as("bob")
        bob.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/join",
            json={"user_name": "Bob"},
        )
        body = bob.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/leave",
            json={"user_name": "Bob"},
        ).json()
        assert body["status"] == "left"

    def test_leave_not_in_session(self, client: TestClient) -> None:
        s = _create_session(client)
        body = (
            _as("ghost")
            .post(
                f"/api/v3/community/sessions/{s['session']['session_id']}/leave",
                json={"user_name": "Ghost"},
            )
            .json()
        )
        assert body["status"] == "not_in_session"

    def test_start_scheduled(self, client: TestClient) -> None:
        s = _create_session(client, scheduled_time="2026-12-31T18:00:00+00:00")
        body = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/start",
        ).json()
        assert body["status"] == "started"

    def test_start_not_host_403(self, client: TestClient) -> None:
        s = _create_session(client, scheduled_time="2026-12-31T18:00:00+00:00")
        r = _as("bob").post(f"/api/v3/community/sessions/{s['session']['session_id']}/start")
        assert r.status_code == 403

    def test_start_already_active_403(self, client: TestClient) -> None:
        s = _create_session(client)
        r = client.post(f"/api/v3/community/sessions/{s['session']['session_id']}/start")
        assert r.status_code == 403

    def test_end_success(self, client: TestClient) -> None:
        s = _create_session(client)
        body = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/end",
        ).json()
        assert body["status"] == "ended"

    def test_end_not_host_403(self, client: TestClient) -> None:
        s = _create_session(client)
        r = _as("bob").post(f"/api/v3/community/sessions/{s['session']['session_id']}/end")
        assert r.status_code == 403

    def test_chat_send_and_get(self, client: TestClient) -> None:
        s = _create_session(client)
        sid = s["session"]["session_id"]
        bob = _as("bob")
        assert (
            bob.post(
                f"/api/v3/community/sessions/{sid}/join", json={"user_name": "Bob"}
            ).status_code
            == 200
        )
        client.post(
            f"/api/v3/community/sessions/{sid}/chat",
            json={"user_name": "Alice", "content": "hi"},
        )
        bob.post(
            f"/api/v3/community/sessions/{sid}/chat",
            json={"user_name": "Bob", "content": "hello from peer"},
        )
        body = client.get(f"/api/v3/community/sessions/{sid}/chat").json()
        bob_body = bob.get(f"/api/v3/community/sessions/{sid}/chat").json()
        assert [m["content"] for m in body["messages"]] == ["hi", "hello from peer"]
        for resp in (body, bob_body):
            assert all("user_id" not in m for m in resp["messages"])
            assert "alice" not in str(resp)
            assert "bob" not in str(resp)
        assert [m["is_you"] for m in body["messages"]] == [True, False]
        assert [m["is_you"] for m in bob_body["messages"]] == [False, True]

    def test_chat_disabled_400(self, client: TestClient) -> None:
        s = _create_session(client, chat_enabled=False)
        r = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/chat",
            json={"user_name": "Alice", "content": "hi"},
        )
        assert r.status_code == 400

    def test_chat_after_end_400(self, client: TestClient) -> None:
        s = _create_session(client)
        client.post(f"/api/v3/community/sessions/{s['session']['session_id']}/end")
        r = client.post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/chat",
            json={"user_name": "Alice", "content": "hi"},
        )
        assert r.status_code == 400

    def test_chat_non_member_400(self, client: TestClient) -> None:
        s = _create_session(client)
        r = _as("ghost").post(
            f"/api/v3/community/sessions/{s['session']['session_id']}/chat",
            json={"user_name": "Ghost", "content": "hi"},
        )
        assert r.status_code == 400


# -----------------------------------------------------------------------------
# Challenges
# -----------------------------------------------------------------------------


class TestChallenges:
    """Exercise challenge creation, self-reported progress and enrolment expiry."""

    def test_create_names_the_creator_without_an_account_id(self, client: TestClient) -> None:
        """A challenge carries its creator's display name, never the account id."""
        body = _create_challenge(client)
        challenge = body["challenge"]
        assert challenge["challenge_id"].startswith("chal_")
        assert "creator_id" not in challenge
        assert challenge["creator_name"]
        assert challenge["progress_source"] == "self_reported"

    def test_create_invalid_type_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/community/challenges",
            json={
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
        body = (
            _as("bob")
            .post(
                f"/api/v3/community/challenges/{c['challenge']['challenge_id']}/join",
            )
            .json()
        )
        assert body["status"] == "joined"

    def test_join_already_400(self, client: TestClient) -> None:
        c = _create_challenge(client)
        bob = _as("bob")
        bob.post(f"/api/v3/community/challenges/{c['challenge']['challenge_id']}/join")
        r = bob.post(f"/api/v3/community/challenges/{c['challenge']['challenge_id']}/join")
        assert r.status_code == 400

    def test_join_inactive_400(self, client: TestClient) -> None:
        c = _create_challenge(client)
        cm_module._challenges[c["challenge"]["challenge_id"]]["status"] = "ended"
        r = _as("bob").post(
            f"/api/v3/community/challenges/{c['challenge']['challenge_id']}/join",
        )
        assert r.status_code == 400

    def test_progress_success(self, client: TestClient) -> None:
        c = _create_challenge(client)
        cid = c["challenge"]["challenge_id"]
        bob = _as("bob")
        bob.post(f"/api/v3/community/challenges/{cid}/join")
        body = bob.post(
            f"/api/v3/community/challenges/{cid}/progress",
            json={"progress": 5},
        ).json()
        assert body["progress"] == 5

    def test_progress_negative_400(self, client: TestClient) -> None:
        c = _create_challenge(client)
        r = _as("bob").post(
            f"/api/v3/community/challenges/{c['challenge']['challenge_id']}/progress",
            json={"progress": -1},
        )
        assert r.status_code == 400

    def test_progress_not_joined_400(self, client: TestClient) -> None:
        c = _create_challenge(client)
        r = _as("ghost").post(
            f"/api/v3/community/challenges/{c['challenge']['challenge_id']}/progress",
            json={"progress": 5},
        )
        assert r.status_code == 400

    def test_user_challenges_answer_for_the_caller_only(self, client: TestClient) -> None:
        """Naming another account in the path tells nobody what that account joined."""
        c = _create_challenge(client)
        challenge_id = c["challenge"]["challenge_id"]
        bob = _as("bob")
        bob.post(f"/api/v3/community/challenges/{challenge_id}/join")
        asked_about_bob = client.get("/api/v3/community/challenges/user/bob").json()
        assert asked_about_bob["user_id"] == "alice"
        assert asked_about_bob["count"] == 0
        assert bob.get("/api/v3/community/challenges/user/alice").json()["count"] == 1

    def test_leaderboard_carries_names_not_account_ids(self, client: TestClient) -> None:
        """Participants appear under their display names, highest progress first."""
        challenge_id = _create_challenge(client)["challenge"]["challenge_id"]
        client.post("/api/v3/community/profile", json={"display_name": "Calm River"})
        client.post(f"/api/v3/community/challenges/{challenge_id}/join")
        client.post(
            f"/api/v3/community/challenges/{challenge_id}/progress",
            json={"progress": 5},
        )
        bob = _as("bob")
        bob.post(f"/api/v3/community/challenges/{challenge_id}/join")
        view = client.get(f"/api/v3/community/challenges/{challenge_id}").json()
        assert view["leaderboard"] == [
            {"display_name": "Calm River", "progress": 5, "is_you": True},
            {"display_name": "Member", "progress": 0, "is_you": False},
        ]
        assert "alice" not in str(view)
        assert "bob" not in str(view)
        assert view["your_progress"] == 5

    def test_progress_is_bounded(self, client: TestClient) -> None:
        """A self-reported progress beyond the bound is refused."""
        challenge_id = _create_challenge(client)["challenge"]["challenge_id"]
        client.post(f"/api/v3/community/challenges/{challenge_id}/join")
        refused = client.post(
            f"/api/v3/community/challenges/{challenge_id}/progress",
            json={"progress": 1_000_001},
        )
        assert refused.status_code == 400

        # Direct erasure verification across every branch of erase_user_data.
        assert cm_module.erase_user_data("nobody") == 0
        bob = _as("bob")
        carol = _as("carol")
        _create_profile(client, display_name="Alice")
        _create_profile(bob, display_name="Bob")
        _create_profile(carol, display_name="Carol")
        client.post("/api/v3/community/profile/alice/follow/bob")
        bob.post("/api/v3/community/profile/bob/follow/alice")

        p_alice = _share_protocol(client, name="Alice Proto")["protocol"]["protocol_id"]
        bob.post(f"/api/v3/community/marketplace/protocol/{p_alice}/download")
        p_bob1 = _share_protocol(bob, name="Bob Proto 1")["protocol"]["protocol_id"]
        p_bob2 = _share_protocol(bob, name="Bob Proto 2")["protocol"]["protocol_id"]
        p_zero = _share_protocol(bob, name="Bob Zero Downloads")["protocol"]["protocol_id"]
        p_carol = _share_protocol(carol, name="Carol Untouched")["protocol"]["protocol_id"]

        client.post(f"/api/v3/community/marketplace/protocol/{p_bob1}/download")
        cm_module._user_libraries["alice"].extend([p_zero, "proto_stale_missing"])
        client.post(f"/api/v3/community/marketplace/protocol/{p_bob1}/like")
        client.post(f"/api/v3/community/marketplace/protocol/{p_bob1}/rate", json={"rating": 5})
        carol.post(f"/api/v3/community/marketplace/protocol/{p_bob1}/rate", json={"rating": 3})
        client.post(f"/api/v3/community/marketplace/protocol/{p_bob2}/rate", json={"rating": 4})

        s_alice = _create_session(client)["session"]["session_id"]
        client.post(
            f"/api/v3/community/sessions/{s_alice}/chat",
            json={"user_name": "Alice", "content": "host msg"},
        )
        s_bob1 = _create_session(bob)["session"]["session_id"]
        client.post(f"/api/v3/community/sessions/{s_bob1}/join", json={"user_name": "Alice"})
        client.post(
            f"/api/v3/community/sessions/{s_bob1}/chat",
            json={"user_name": "Alice", "content": "alice chat"},
        )
        bob.post(
            f"/api/v3/community/sessions/{s_bob1}/chat",
            json={"user_name": "Bob", "content": "bob chat"},
        )
        s_bob2 = _create_session(bob)["session"]["session_id"]
        bob.post(
            f"/api/v3/community/sessions/{s_bob2}/chat",
            json={"user_name": "Bob", "content": "bob only chat"},
        )
        s_bob3 = _create_session(bob)["session"]["session_id"]

        c_bob1 = _create_challenge(bob)["challenge"]["challenge_id"]
        client.post(f"/api/v3/community/challenges/{c_bob1}/join")
        c_bob2 = _create_challenge(bob)["challenge"]["challenge_id"]

        removed = cm_module.erase_user_data("alice")
        assert removed > 0
        assert "alice" not in cm_module._profiles
        assert "alice" not in cm_module._profiles["bob"]["followers"]
        assert "alice" not in cm_module._profiles["bob"]["following"]
        assert "alice" not in cm_module._user_libraries
        assert p_alice not in cm_module._protocols
        assert "bob" not in cm_module._user_libraries
        library = bob.get("/api/v3/community/marketplace/library/bob")
        assert library.status_code == 200
        assert library.json() == {"user_id": "bob", "protocols": [], "count": 0}
        assert cm_module._protocols[p_bob1]["downloads"] == 0
        assert cm_module._protocols[p_zero]["downloads"] == 0
        assert cm_module._protocols[p_bob1]["likes"] == 0
        assert cm_module._protocols[p_bob1]["rating_count"] == 1
        assert cm_module._protocols[p_bob1]["rating"] == pytest.approx(3.0)
        assert cm_module._protocols[p_bob2]["rating_count"] == 0
        assert cm_module._protocols[p_bob2]["rating"] == 0.0
        assert p_carol in cm_module._protocols
        assert s_alice not in cm_module._sessions
        assert "alice" not in cm_module._sessions[s_bob1]["participants"]
        assert [m["user_id"] for m in cm_module._session_chat[s_bob1]] == ["bob"]
        assert [m["user_id"] for m in cm_module._session_chat[s_bob2]] == ["bob"]
        assert cm_module._session_chat[s_bob3] == []
        assert challenge_id not in cm_module._challenges
        assert "alice" not in cm_module._challenges[c_bob1]["participants"]
        assert c_bob2 in cm_module._challenges
        assert cm_module.erase_user_data("alice") == 0


def test_terminal_group_session_cannot_reopen_chat_or_join(client: TestClient) -> None:
    """A late v3 start must not reopen a cancelled scheduled session."""
    session = _create_session(client, scheduled_time="2030-12-31T18:00:00+00:00")["session"]
    path = f"/api/v3/community/sessions/{session['session_id']}"
    assert client.post(f"{path}/end").json() == {"status": "ended"}
    assert client.post(f"{path}/start").status_code == 403
    assert _as("guest").post(f"{path}/join", json={"user_name": "Guest"}).status_code == 400
    assert (
        client.post(f"{path}/chat", json={"user_name": "Alice", "content": "late"}).status_code
        == 400
    )
    assert client.get(f"{path}/chat").json()["messages"] == []
    assert client.post(f"{path}/end").json() == {"status": "ended"}
