# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Community Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/community`` catalogue surface.

Drives the real ORM-backed community HTTP surface through ``TestClient`` on an
isolated in-memory database (no mocks): profile create/read/update bound to the
caller, operator-only badge awarding and removal, follow/unfollow, the expert
directory (only profiles with
specialties), the shared-protocol marketplace (share record, browse with
goal/tag filters, get/download-counter/like-counter/running-average-rating, the
caller's own library), challenges (create/join/progress/active/user lists), the
public active/scheduled session lists, every 404 branch, and the auth contract
(no exempt prefix -> 401 anonymous). Group-session transcript privacy
(join/leave/start/end/messages membership) lives in ``test_community_authz.py``;
this file pins the discovery/social contract.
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

from fluctara.community.orm_store import ORMCommunityStore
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
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


@pytest.fixture
def app() -> FastAPI:
    return _app


def _as(user_id: str) -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _share(client: TestClient, name: str = "Calm", goal: str = "meditation", **extra: Any) -> str:
    r = client.post(
        "/api/v1/community/marketplace/share",
        json={"creator_name": "Alice", "name": name, "goal": goal, **extra},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["protocol_id"])


class TestProfiles:
    def test_create_get_update_and_no_self_badge(self, app: FastAPI) -> None:
        alice = _as("alice")
        created = alice.post(
            "/api/v1/community/profiles",
            json={"display_name": "Alice", "bio": "hi", "specialties": ["hrv"]},
        )
        assert created.status_code == 200
        body = created.json()
        assert body["user_id"] == "alice"
        assert body["display_name"] == "Alice"
        assert body["specialties"] == ["hrv"]
        assert body["badges"] == []
        assert alice.get("/api/v1/community/profiles").json()["bio"] == "hi"
        upd = alice.patch("/api/v1/community/profiles", json={"bio": "updated"})
        assert upd.status_code == 200
        assert upd.json()["bio"] == "updated"
        sneaked = alice.patch("/api/v1/community/profiles", json={"badges": ["pioneer"]})
        assert sneaked.status_code == 200
        assert sneaked.json()["badges"] == []

    def test_missing_profile_reads_are_404(self, app: FastAPI) -> None:
        bob = _as("bob")
        assert bob.get("/api/v1/community/profiles").status_code == 404
        assert bob.patch("/api/v1/community/profiles", json={"bio": "x"}).status_code == 404

    def test_follow_and_unfollow(self, app: FastAPI) -> None:
        alice = _as("alice")
        f = alice.post("/api/v1/community/profiles/follow", json={"target_id": "bob"})
        assert f.status_code == 200
        assert f.json()["status"] == "followed"
        assert f.json()["target_id"] == "bob"
        u = alice.post("/api/v1/community/profiles/unfollow", json={"target_id": "bob"})
        assert u.json() == {"status": "unfollowed"}

    def test_experts_only_lists_profiles_with_specialties(self, app: FastAPI) -> None:
        _as("gen").post("/api/v1/community/profiles", json={"display_name": "Gen"})
        _as("exp").post(
            "/api/v1/community/profiles",
            json={"display_name": "Exp", "specialties": ["clinical"]},
        )
        experts = _as("alice").get("/api/v1/community/experts").json()["experts"]
        assert [e["user_id"] for e in experts] == ["exp"]


class TestBadges:
    """Only an operator awards or removes a badge, by user id; both are idempotent."""

    @pytest.fixture(autouse=True)
    def _operator(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "ops")

    def _alice_profile(self) -> TestClient:
        alice = _as("alice")
        assert (
            alice.post("/api/v1/community/profiles", json={"display_name": "Alice"}).status_code
            == 200
        )
        return alice

    def test_member_cannot_award_or_remove_a_badge(self, app: FastAPI) -> None:
        alice = self._alice_profile()
        own = alice.post(
            "/api/v1/community/profiles/badge", json={"user_id": "alice", "badge": "pioneer"}
        )
        assert own.status_code == 403
        removed = alice.delete(
            "/api/v1/community/profiles/badge", params={"user_id": "alice", "badge": "pioneer"}
        )
        assert removed.status_code == 403
        assert alice.get("/api/v1/community/profiles").json()["badges"] == []
        anonymous = TestClient(app)
        award = anonymous.post(
            "/api/v1/community/profiles/badge", json={"user_id": "alice", "badge": "pioneer"}
        )
        assert award.status_code == 401
        removal = anonymous.delete(
            "/api/v1/community/profiles/badge", params={"user_id": "alice", "badge": "pioneer"}
        )
        assert removal.status_code == 401

    def test_operator_awards_once_and_removes(self, app: FastAPI) -> None:
        alice = self._alice_profile()
        ops = _as("ops")
        award = {"user_id": "alice", "badge": "pioneer"}
        first = ops.post("/api/v1/community/profiles/badge", json=award)
        assert first.status_code == 200
        assert first.json()["user_id"] == "alice"
        assert first.json()["badges"] == ["pioneer"]
        again = ops.post("/api/v1/community/profiles/badge", json=award)
        assert again.json()["badges"] == ["pioneer"]
        second = ops.post(
            "/api/v1/community/profiles/badge", json={"user_id": "alice", "badge": "7-day_streak"}
        )
        assert second.json()["badges"] == ["pioneer", "7-day_streak"]
        assert alice.get("/api/v1/community/profiles").json()["badges"] == [
            "pioneer",
            "7-day_streak",
        ]

        removed = ops.delete(
            "/api/v1/community/profiles/badge", params={"user_id": "alice", "badge": "pioneer"}
        )
        assert removed.status_code == 200
        assert removed.json()["badges"] == ["7-day_streak"]
        not_held = ops.delete(
            "/api/v1/community/profiles/badge", params={"user_id": "alice", "badge": "pioneer"}
        )
        assert not_held.status_code == 200
        assert not_held.json()["badges"] == ["7-day_streak"]

    def test_badges_stored_before_stay_until_an_operator_removes_them(self, app: FastAPI) -> None:
        self._alice_profile()
        db = _TestSession()
        try:
            ORMCommunityStore(db=db).update_profile(
                "alice", {"badges": ["self claimed!", "", "self claimed!", "pioneer", ""]}
            )
        finally:
            db.close()
        ops = _as("ops")
        legacy = ["self claimed!", "", "self claimed!", "pioneer", ""]
        assert _as("alice").get("/api/v1/community/profiles").json()["badges"] == legacy
        awarded = ops.post(
            "/api/v1/community/profiles/badge", json={"user_id": "alice", "badge": "pioneer"}
        )
        assert awarded.json()["badges"] == legacy
        removed = ops.delete(
            "/api/v1/community/profiles/badge",
            params={"user_id": "alice", "badge": "self claimed!"},
        )
        assert removed.status_code == 200
        assert removed.json()["badges"] == ["", "pioneer", ""]
        empty = ops.delete(
            "/api/v1/community/profiles/badge", params={"user_id": "alice", "badge": ""}
        )
        assert empty.status_code == 200
        assert empty.json()["badges"] == ["pioneer"]

    def test_missing_profile_is_404(self, app: FastAPI) -> None:
        ops = _as("ops")
        award = ops.post(
            "/api/v1/community/profiles/badge", json={"user_id": "ghost", "badge": "pioneer"}
        )
        assert award.status_code == 404
        assert award.json()["detail"] == "Profile not found"
        removal = ops.delete(
            "/api/v1/community/profiles/badge", params={"user_id": "ghost", "badge": "pioneer"}
        )
        assert removal.status_code == 404

    @pytest.mark.parametrize(
        "body",
        [
            {"badge": "pioneer"},
            {"user_id": "alice"},
            {"user_id": "", "badge": "pioneer"},
            {"user_id": "   ", "badge": "pioneer"},
            {"user_id": "alice", "badge": ""},
            {"user_id": "alice", "badge": " pioneer"},
            {"user_id": "alice", "badge": "two words"},
            {"user_id": "alice", "badge": "-leading-dash"},
            {"user_id": "alice", "badge": "x" * 65},
            {"user_id": "alice", "badge": True},
            {"user_id": "alice", "badge": "pioneer", "extra": 1},
        ],
    )
    def test_invalid_award_is_422(self, app: FastAPI, body: dict[str, Any]) -> None:
        self._alice_profile()
        r = _as("ops").post("/api/v1/community/profiles/badge", json=body)
        assert r.status_code == 422
        assert _as("alice").get("/api/v1/community/profiles").json()["badges"] == []

    @pytest.mark.parametrize(
        "params",
        [
            {"badge": "pioneer"},
            {"user_id": "alice"},
            {"user_id": " ", "badge": "pioneer"},
            {"user_id": "alice", "badge": "x" * 4097},
        ],
    )
    def test_invalid_removal_is_422(self, app: FastAPI, params: dict[str, str]) -> None:
        self._alice_profile()
        r = _as("ops").delete("/api/v1/community/profiles/badge", params=params)
        assert r.status_code == 422


class TestMarketplace:
    def test_share_record_and_get(self, app: FastAPI) -> None:
        alice = _as("alice")
        pid = _share(alice, "Deep Calm", "sleep", tags=["theta"])
        got = alice.get(f"/api/v1/community/marketplace/{pid}")
        assert got.status_code == 200
        p = got.json()
        assert p["name"] == "Deep Calm"
        assert p["goal"] == "sleep"
        assert p["creator_id"] == "alice"
        assert (p["downloads"], p["likes"], p["rating"], p["rating_count"]) == (0, 0, 0.0, 0)

    def test_browse_with_goal_and_tag_filters(self, app: FastAPI) -> None:
        alice = _as("alice")
        pid_a = _share(alice, "A", "sleep", tags=["theta"])
        pid_b = _share(alice, "B", "focus", tags=["beta"])
        by_goal = alice.post("/api/v1/community/marketplace/browse", json={"goal": "focus"}).json()[
            "protocols"
        ]
        assert [p["name"] for p in by_goal] == ["B"]
        by_tag = alice.post(
            "/api/v1/community/marketplace/browse", json={"tags": ["theta"]}
        ).json()["protocols"]
        assert [p["name"] for p in by_tag] == ["A"]
        alice.post(f"/api/v1/community/marketplace/{pid_a}/download")
        alice.post(f"/api/v1/community/marketplace/{pid_b}/like")
        by_dl = alice.post(
            "/api/v1/community/marketplace/browse", json={"sort_by": "downloads"}
        ).json()["protocols"]
        assert [p["protocol_id"] for p in by_dl] == [pid_a, pid_b]
        by_likes = alice.post(
            "/api/v1/community/marketplace/browse", json={"sort_by": "likes"}
        ).json()["protocols"]
        assert [p["protocol_id"] for p in by_likes] == [pid_b, pid_a]
        assert (
            alice.post(
                "/api/v1/community/marketplace/browse", json={"sort_by": "unsupported"}
            ).status_code
            == 422
        )

    def test_download_like_rate_counters(self, app: FastAPI) -> None:
        alice = _as("alice")
        pid = _share(alice)
        assert alice.post(f"/api/v1/community/marketplace/{pid}/download").json()["downloads"] == 1
        assert alice.post(f"/api/v1/community/marketplace/{pid}/like").json()["likes"] == 1
        assert (
            alice.post(
                f"/api/v1/community/marketplace/{pid}/rate", json={"rating": True}
            ).status_code
            == 422
        )
        assert (
            alice.post(
                f"/api/v1/community/marketplace/{pid}/rate", json={"rating": "nan"}
            ).status_code
            == 422
        )
        r1 = alice.post(f"/api/v1/community/marketplace/{pid}/rate", json={"rating": 4.0})
        assert r1.json()["rating"] == 4.0
        # One rating per account: repeating replaces the caller's earlier rating.
        r2 = alice.post(f"/api/v1/community/marketplace/{pid}/rate", json={"rating": 2.0})
        assert (r2.json()["rating"], r2.json()["rating_count"]) == (2.0, 1)
        bob = _as("bob")
        r3 = bob.post(f"/api/v1/community/marketplace/{pid}/rate", json={"rating": 5.0})
        assert (r3.json()["rating"], r3.json()["rating_count"]) == (3.5, 2)
        # One like per account as well.
        assert alice.post(f"/api/v1/community/marketplace/{pid}/like").json()["likes"] == 1
        assert bob.post(f"/api/v1/community/marketplace/{pid}/like").json()["likes"] == 2

    def test_marketplace_missing_ids_are_404(self, app: FastAPI) -> None:
        alice = _as("alice")
        assert alice.get("/api/v1/community/marketplace/nope").status_code == 404
        assert alice.post("/api/v1/community/marketplace/nope/download").status_code == 404
        assert alice.post("/api/v1/community/marketplace/nope/like").status_code == 404
        assert (
            alice.post("/api/v1/community/marketplace/nope/rate", json={"rating": 3.0}).status_code
            == 404
        )

    def test_user_library_is_caller_scoped(self, app: FastAPI) -> None:
        alice = _as("alice")
        pid = _share(alice)
        lib = alice.get("/api/v1/community/marketplace/user/library").json()["protocols"]
        assert [p["protocol_id"] for p in lib] == [pid]
        assert (
            _as("bob").get("/api/v1/community/marketplace/user/library").json()["protocols"] == []
        )


class TestChallenges:
    def test_create_join_progress(self, app: FastAPI) -> None:
        alice = _as("alice")
        assert (
            alice.post(
                "/api/v1/community/challenges", json={"title": "Bad", "goal_value": True}
            ).status_code
            == 422
        )
        c = alice.post("/api/v1/community/challenges", json={"title": "7-day streak"})
        assert c.status_code == 200
        cid = c.json()["challenge_id"]
        assert c.json()["status"] == "active"
        assert c.json()["participants"] == []
        # Non-participant cannot log progress before joining
        assert (
            alice.post(
                f"/api/v1/community/challenges/{cid}/progress", json={"value": 3.0}
            ).status_code
            == 404
        )
        joined = alice.post(f"/api/v1/community/challenges/{cid}/join")
        assert joined.status_code == 200
        assert "alice" in joined.json()["participants"]
        assert (
            alice.post(
                f"/api/v1/community/challenges/{cid}/progress", json={"value": True}
            ).status_code
            == 422
        )
        prog = alice.post(f"/api/v1/community/challenges/{cid}/progress", json={"value": 3.0})
        assert prog.status_code == 200
        assert prog.json()["progress"]["alice"] == 3.0

    def test_active_and_user_lists(self, app: FastAPI) -> None:
        alice = _as("alice")
        cid = alice.post("/api/v1/community/challenges", json={"title": "T"}).json()["challenge_id"]
        assert [
            c["challenge_id"]
            for c in alice.get("/api/v1/community/challenges/active").json()["challenges"]
        ] == [cid]
        assert alice.get("/api/v1/community/challenges/user").json()["challenges"] == []
        alice.post(f"/api/v1/community/challenges/{cid}/join")
        assert [
            c["challenge_id"]
            for c in alice.get("/api/v1/community/challenges/user").json()["challenges"]
        ] == [cid]

    def test_missing_challenge_join_and_progress_are_404(self, app: FastAPI) -> None:
        alice = _as("alice")
        assert alice.post("/api/v1/community/challenges/nope/join").status_code == 404
        assert (
            alice.post(
                "/api/v1/community/challenges/nope/progress", json={"value": 1.0}
            ).status_code
            == 404
        )


class TestSessionLists:
    def test_active_and_scheduled_lists(self, app: FastAPI) -> None:
        alice = _as("alice")
        alice.post(
            "/api/v1/community/sessions",
            json={"host_name": "Alice", "title": "Circle", "scheduled_time": "2026-08-01"},
        )
        assert alice.get("/api/v1/community/sessions/active").status_code == 200
        scheduled = alice.get("/api/v1/community/sessions/scheduled").json()["sessions"]
        assert any(s["title"] == "Circle" for s in scheduled)


class TestAuthContract:
    def test_no_token_is_rejected(self, app: FastAPI) -> None:
        anon = TestClient(_app)
        assert anon.get("/api/v1/community/experts").status_code == 401
        assert anon.get("/api/v1/community/challenges/active").status_code == 401
        assert (
            anon.post("/api/v1/community/profiles", json={"display_name": "X"}).status_code == 401
        )


_MP = "/api/v1/community/marketplace"
_FRIENDS = "/api/v1/gamification/friends"


class TestProtocolVisibility:
    """A share is seen only where its visibility allows; elsewhere it is not found."""

    @pytest.mark.parametrize("visibility", ["private", "friends"])
    def test_a_hidden_share_is_the_creators_alone(self, app: FastAPI, visibility: str) -> None:
        """Another account cannot list, read, download, like or rate it; the creator can."""
        bob, alice = _as("bob"), _as("alice")
        pid = _share(bob, name="Bob only", visibility=visibility)
        listed = alice.post(f"{_MP}/browse", json={}).json()["protocols"]
        assert pid not in {p["protocol_id"] for p in listed}
        assert alice.get(f"{_MP}/{pid}").status_code == 404
        assert alice.post(f"{_MP}/{pid}/download").status_code == 404
        assert alice.post(f"{_MP}/{pid}/like").status_code == 404
        assert alice.post(f"{_MP}/{pid}/rate", json={"rating": 5}).status_code == 404
        own = bob.get(f"{_MP}/{pid}").json()
        assert (own["downloads"], own["likes"], own["rating_count"]) == (0, 0, 0)
        assert pid in {
            p["protocol_id"] for p in bob.post(f"{_MP}/browse", json={}).json()["protocols"]
        }

    def test_a_friends_share_reaches_the_creators_friends_while_they_are_friends(
        self, app: FastAPI
    ) -> None:
        """Mutual follows or a pending request open nothing; a friendship does, until it ends."""
        bob, alice, carol = _as("bob"), _as("alice"), _as("carol")
        pid = _share(bob, name="Bob and friends", visibility="friends")
        alone = _share(bob, name="Bob alone", visibility="private")

        def sees(client: TestClient) -> bool:
            listed = client.post(f"{_MP}/browse", json={}).json()["protocols"]
            readable = client.get(f"{_MP}/{pid}").status_code == 200
            return pid in {p["protocol_id"] for p in listed} and readable

        alice.post("/api/v1/community/profiles/follow", json={"target_id": "bob"})
        bob.post("/api/v1/community/profiles/follow", json={"target_id": "alice"})
        assert not sees(alice)
        assert alice.post(_FRIENDS, json={"friend_id": "bob"}).json()["status"] == "requested"
        assert not sees(alice)
        assert bob.post(_FRIENDS, json={"friend_id": "alice"}).json()["status"] == "friends"

        assert sees(alice)
        assert alice.post(f"{_MP}/{pid}/download").json()["downloads"] == 1
        assert alice.post(f"{_MP}/{pid}/like").json()["likes"] == 1
        assert alice.post(f"{_MP}/{pid}/rate", json={"rating": 4}).json()["rating"] == 4.0
        assert alice.get(f"{_MP}/{alone}").status_code == 404
        assert not sees(carol)
        assert carol.post(f"{_MP}/{pid}/download").status_code == 404

        bob.delete(f"{_FRIENDS}/alice")
        assert not sees(alice)
        assert alice.post(f"{_MP}/{pid}/download").status_code == 404
        assert alice.post(f"{_MP}/{pid}/like").status_code == 404
        assert alice.post(f"{_MP}/{pid}/rate", json={"rating": 5}).status_code == 404
        kept = bob.get(f"{_MP}/{pid}").json()
        assert (kept["downloads"], kept["likes"], kept["rating_count"]) == (1, 1, 1)

    @pytest.mark.parametrize("visibility", ["public", "community"])
    def test_a_shared_visibility_is_open_to_every_account(
        self, app: FastAPI, visibility: str
    ) -> None:
        """Public and community shares are listed and usable by any signed-in account."""
        bob, alice = _as("bob"), _as("alice")
        pid = _share(bob, name="For all", visibility=visibility)
        listed = alice.post(f"{_MP}/browse", json={}).json()["protocols"]
        assert pid in {p["protocol_id"] for p in listed}
        assert alice.get(f"{_MP}/{pid}").status_code == 200
        assert alice.post(f"{_MP}/{pid}/download").json()["downloads"] == 1
