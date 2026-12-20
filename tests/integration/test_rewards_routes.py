# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rewards route contract tests
"""End-to-end contract for the rewards routes at ``/api/v1/gamification``.

The routes run the real ``RewardsStore`` against an isolated in-memory SQLite database.
Beyond the shapes, the tests hold the integrity rules: no route awards XP, coins, streaks or
achievements or names a balance; the retired award, purchase and partner routes are gone;
challenges are created by operators only; the leaderboard is opt-in and never publishes an
account identifier; friendship needs both accounts to ask.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.rewards.store import MAX_PENDING_FRIEND_REQUESTS, RewardsStore
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/gamification"
OPERATOR = "ops"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    """Yield a session on the module's in-memory database."""
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Recreate the schema and make ``OPERATOR`` the only operator for each test."""
    monkeypatch.setenv(OPERATOR_ENV, OPERATOR)
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(user_id: str) -> TestClient:
    """Return a client signed in as ``user_id``."""
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(scope="module")
def alice() -> TestClient:
    """Return a client signed in as ``alice``."""
    return _as("alice")


@pytest.fixture(scope="module")
def bob() -> TestClient:
    """Return a client signed in as ``bob``."""
    return _as("bob")


@pytest.fixture(scope="module")
def ops() -> TestClient:
    """Return a client signed in as the operator."""
    return _as(OPERATOR)


def _grant_xp(user_id: str, xp: int) -> None:
    """Write XP directly to the store, as server-side awarding does."""
    db = _TestSession()
    try:
        store = RewardsStore(db=db)
        record = store._default_progress(user_id)
        record["xp"] = xp
        store._store("progress", user_id, record, user_id=user_id)
    finally:
        db.close()


_CHALLENGE = {
    "name": "Five Sessions",
    "description": "Five sessions this week.",
    "type": "weekly",
    "goal": {"metric": "sessions", "target": 5},
    "duration_days": 7,
}


class TestAuthentication:
    """Every route needs a signed-in caller."""

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", "/progress"),
            ("GET", "/levels"),
            ("GET", "/achievements/all"),
            ("GET", "/skill-trees"),
            ("GET", "/challenges/templates"),
            ("GET", "/leaderboard/global"),
            ("GET", "/friends"),
        ],
    )
    def test_anonymous_is_refused(self, method: str, path: str) -> None:
        """An anonymous request is 401."""
        assert TestClient(_app).request(method, f"{_BASE}{path}").status_code == 401


class TestRetiredRoutes:
    """Routes that let a client award itself or name a balance no longer exist."""

    @pytest.mark.parametrize(
        ("method", "path", "body"),
        [
            ("POST", "/xp/add", {"amount": 1000}),
            ("POST", "/coins/add", {"amount": 1000}),
            ("POST", "/streak/update", {}),
            ("POST", "/achievements/check", {"stats": {"total_sessions": 500}}),
            ("POST", "/leaderboard/update", {"score_type": "total_xp", "value": 1e9}),
            ("GET", "/rewards/unlockables", None),
            ("POST", "/rewards/purchase/premium_pack_1", {"user_coins": 10_000}),
            ("GET", "/rewards/partners", None),
            ("POST", "/rewards/redeem/partner_calm", {}),
        ],
    )
    def test_route_is_gone(
        self, alice: TestClient, method: str, path: str, body: dict[str, Any] | None
    ) -> None:
        """The route answers 404 and the caller's progress is unchanged."""
        response = alice.request(method, f"{_BASE}{path}", json=body)
        assert response.status_code == 404
        assert alice.get(f"{_BASE}/progress").json()["xp"] == 0

    def test_posting_to_the_friends_board_is_not_allowed(self, alice: TestClient) -> None:
        """The friends board is read-only; friend requests go to ``/friends``."""
        response = alice.post(f"{_BASE}/leaderboard/friends", json={"friend_id": "bob"})
        assert response.status_code == 405


class TestProgressAndLevels:
    """Progress, levels and summary read what the server holds."""

    def test_fresh_progress(self, alice: TestClient) -> None:
        """A new account is level 1 with nothing earned."""
        assert alice.get(f"{_BASE}/progress").json() == {
            "user_id": "alice",
            "xp": 0,
            "level": 1,
            "coins": 0,
            "streak_days": 0,
            "streak_best": 0,
            "sessions_completed": 0,
            "listening_minutes": 0,
            "achievements": [],
            "skill_nodes_unlocked": [],
        }

    def test_level_follows_stored_xp(self, alice: TestClient) -> None:
        """The level is derived from stored XP on the level curve."""
        _grant_xp("alice", 1750)
        body = alice.get(f"{_BASE}/progress").json()
        assert (body["xp"], body["level"]) == (1750, 6)

    def test_levels_give_span_to_next(self, alice: TestClient) -> None:
        """Each level lists its cumulative requirement and the span to the next; the top has 0."""
        levels = alice.get(f"{_BASE}/levels").json()["levels"]
        assert levels[0] == {"level": 1, "xp_required": 0, "xp_to_next": 100}
        assert levels[1] == {"level": 2, "xp_required": 100, "xp_to_next": 150}
        assert levels[-1] == {"level": 20, "xp_required": 80_000, "xp_to_next": 0}

    def test_summary(self, alice: TestClient) -> None:
        """The summary wraps the progress with the achievement count."""
        body = alice.get(f"{_BASE}/summary").json()
        assert body["user_id"] == "alice"
        assert body["progress"]["level"] == 1
        assert body["achievements_count"] == 0

    def test_legacy_path_with_account_segment_reads_the_caller(self, alice: TestClient) -> None:
        """The rewritten ``/progress/{user_id}`` path reads the caller, whatever id it names."""
        assert alice.get(f"{_BASE}/progress/bob-0000-1111").json()["user_id"] == "alice"


class TestAchievements:
    """Achievement catalogue routes."""

    def test_catalogue_and_hidden(self, alice: TestClient) -> None:
        """The catalogue lists visible achievements; hidden ones only on request."""
        visible = {a["id"] for a in alice.get(f"{_BASE}/achievements/all").json()["achievements"]}
        hidden = alice.get(f"{_BASE}/achievements/all?include_hidden=true").json()
        assert "first_session" in visible
        assert "early_adopter" not in visible
        assert "early_adopter" in {a["id"] for a in hidden["achievements"]}

    def test_user_view_flags_earned(self, alice: TestClient) -> None:
        """The caller's view flags every entry, none earned on a fresh account."""
        entries = alice.get(f"{_BASE}/achievements/user").json()["achievements"]
        assert entries
        assert not any(e["earned"] for e in entries)

    def test_categories_and_rarities(self, alice: TestClient) -> None:
        """Categories and rarities are listed."""
        categories = alice.get(f"{_BASE}/achievements/categories").json()["categories"]
        assert {"sessions", "streaks", "challenges"} <= {c["id"] for c in categories}
        rarities = alice.get(f"{_BASE}/achievements/rarities").json()["rarities"]
        assert [r["id"] for r in rarities] == ["common", "uncommon", "rare", "epic", "legendary"]


class TestSkillTrees:
    """Skill-tree routes."""

    def test_list_and_tree(self, alice: TestClient) -> None:
        """Trees are listed; a tree shows its nodes; an unknown tree is 404."""
        trees = {t["id"] for t in alice.get(f"{_BASE}/skill-trees").json()["trees"]}
        assert trees == {"focus", "calm", "sleep", "energy", "creativity", "resilience"}
        body = alice.get(f"{_BASE}/skill-trees/focus").json()
        assert body["tree"] == "focus"
        assert [n["id"] for n in body["nodes"]] == ["focus_1", "focus_2", "focus_3"]
        assert alice.get(f"{_BASE}/skill-trees/nope").status_code == 404

    def test_unlock_refused_then_allowed(self, alice: TestClient) -> None:
        """Without XP the unlock is 409 with the reason; with XP it succeeds and keeps XP."""
        refused = alice.post(f"{_BASE}/skill-trees/unlock", json={"node_id": "focus_1"})
        assert refused.status_code == 409
        assert refused.json()["detail"]["error"] == "insufficient_xp"
        _grant_xp("alice", 120)
        allowed = alice.post(f"{_BASE}/skill-trees/unlock", json={"node_id": "focus_1"})
        assert allowed.status_code == 200
        assert allowed.json()["progress"]["xp"] == 120
        tree = alice.get(f"{_BASE}/skill-trees/focus").json()["nodes"]
        assert tree[0]["unlocked"] is True

    def test_unlock_unknown_and_invalid(self, alice: TestClient) -> None:
        """An unknown node is 404; an over-long or extra field is 422."""
        assert (
            alice.post(f"{_BASE}/skill-trees/unlock", json={"node_id": "nope"}).status_code == 404
        )
        too_long = alice.post(f"{_BASE}/skill-trees/unlock", json={"node_id": "x" * 65})
        assert too_long.status_code == 422
        extra = alice.post(f"{_BASE}/skill-trees/unlock", json={"node_id": "focus_1", "xp": 9})
        assert extra.status_code == 422


class TestChallenges:
    """Operator-created challenges with self-reported progress."""

    def test_only_operators_create(self, alice: TestClient, ops: TestClient) -> None:
        """An account is refused 403; the operator creates a challenge that opens now."""
        assert alice.post(f"{_BASE}/challenges/create", json=_CHALLENGE).status_code == 403
        created = ops.post(f"{_BASE}/challenges/create", json=_CHALLENGE)
        assert created.status_code == 201
        body = created.json()
        assert body["open"] is True
        assert body["rewards_credited"] is False
        assert "created_by" not in body

    @pytest.mark.parametrize(
        "change",
        [
            {"goal": {"metric": "sessions", "target": 0}},
            {"goal": {"metric": "steps", "target": 5}},
            {"duration_days": 93},
            {"name": ""},
            {"xp_reward": 100_000},
        ],
    )
    def test_create_bounds(self, ops: TestClient, change: dict[str, Any]) -> None:
        """Out-of-bound targets, windows, names and reward fields are 422."""
        response = ops.post(f"{_BASE}/challenges/create", json={**_CHALLENGE, **change})
        assert response.status_code == 422

    def test_templates_are_accepted_bodies(self, alice: TestClient, ops: TestClient) -> None:
        """Every template can be posted as-is by an operator."""
        templates = alice.get(f"{_BASE}/challenges/templates").json()["templates"]
        assert templates
        for template in templates:
            assert ops.post(f"{_BASE}/challenges/create", json=template).status_code == 201

    def test_join_progress_and_privacy(
        self, alice: TestClient, bob: TestClient, ops: TestClient
    ) -> None:
        """Joining and progress work; no view lists another participant's account."""
        challenge_id = ops.post(f"{_BASE}/challenges/create", json=_CHALLENGE).json()[
            "challenge_id"
        ]
        not_joined = alice.post(f"{_BASE}/challenges/{challenge_id}/progress", json={"amount": 1})
        assert not_joined.status_code == 409
        assert alice.post(f"{_BASE}/challenges/{challenge_id}/join").status_code == 200
        assert bob.post(f"{_BASE}/challenges/{challenge_id}/join").status_code == 200
        progressed = alice.post(f"{_BASE}/challenges/{challenge_id}/progress", json={"amount": 5})
        assert progressed.json()["completed"] is True
        assert alice.get(f"{_BASE}/progress").json()["xp"] == 0
        bob_view = bob.get(f"{_BASE}/challenges/{challenge_id}").json()
        assert bob_view["participant_count"] == 2
        assert bob_view["your_progress"] == 0.0
        active = bob.get(f"{_BASE}/challenges/active").json()["challenges"]
        assert [c["challenge_id"] for c in active] == [challenge_id]
        assert "alice" not in repr(bob_view) and "alice" not in repr(active)

    @pytest.mark.parametrize(
        "body",
        [{"amount": 0}, {"amount": -1}, {"amount": 1001}, {"amount": "Infinity"}, {"value": 1}],
    )
    def test_progress_bounds(
        self, alice: TestClient, ops: TestClient, body: dict[str, Any]
    ) -> None:
        """A non-positive, too large, non-finite or misnamed amount is 422."""
        challenge_id = ops.post(f"{_BASE}/challenges/create", json=_CHALLENGE).json()[
            "challenge_id"
        ]
        alice.post(f"{_BASE}/challenges/{challenge_id}/join")
        response = alice.post(f"{_BASE}/challenges/{challenge_id}/progress", json=body)
        assert response.status_code == 422

    def test_missing_and_closed(self, alice: TestClient, ops: TestClient) -> None:
        """A missing challenge is 404 everywhere; a closed one refuses joining with 409."""
        assert alice.get(f"{_BASE}/challenges/missing").status_code == 404
        assert alice.post(f"{_BASE}/challenges/missing/join").status_code == 404
        missing_progress = alice.post(f"{_BASE}/challenges/missing/progress", json={"amount": 1})
        assert missing_progress.status_code == 404
        challenge_id = ops.post(
            f"{_BASE}/challenges/create", json={**_CHALLENGE, "duration_days": 1}
        ).json()["challenge_id"]
        with _TestSession() as db:
            store = RewardsStore(db=db)
            record = store._load("challenge", challenge_id)
            assert record is not None
            for key in ("starts_at", "ends_at"):
                record[key] = (datetime.fromisoformat(record[key]) - timedelta(days=2)).isoformat()
            store._store("challenge", challenge_id, record)
            db.commit()
        closed = alice.post(f"{_BASE}/challenges/{challenge_id}/join")
        assert closed.status_code == 409
        assert closed.json()["detail"] == "Challenge is not open"
        assert alice.get(f"{_BASE}/challenges/active").json()["challenges"] == []


class TestLeaderboard:
    """Opt-in leaderboard without account identifiers."""

    def test_participation_lifecycle(self, alice: TestClient) -> None:
        """The caller opts in under a name, renames, and leaves."""
        assert alice.get(f"{_BASE}/leaderboard/participation").json()["participating"] is False
        joined = alice.put(f"{_BASE}/leaderboard/participation", json={"display_name": " Alice "})
        assert joined.json()["display_name"] == "Alice"
        left = alice.delete(f"{_BASE}/leaderboard/participation")
        assert left.json()["participating"] is False

    @pytest.mark.parametrize("name", ["a", "alice@example.org", "ab‮cd", "x" * 257])
    def test_display_name_policy(self, alice: TestClient, name: str) -> None:
        """Names outside the policy are 422."""
        response = alice.put(f"{_BASE}/leaderboard/participation", json={"display_name": name})
        assert response.status_code == 422

    @pytest.mark.parametrize(
        ("name", "detail"),
        [
            ("a", "display name must be 2 to 32 characters"),
            ("alice@example.org", "display name must not contain '@'"),
            ("ab\u202ecd", "display name contains a control or invisible character"),
        ],
    )
    def test_display_name_refusals_read_exactly(
        self, alice: TestClient, name: str, detail: str
    ) -> None:
        """The store's policy sentences reach the caller unchanged."""
        response = alice.put(f"{_BASE}/leaderboard/participation", json={"display_name": name})
        assert (response.status_code, response.json()) == (422, {"detail": detail})

    def test_befriending_oneself_reads_exactly(self, alice: TestClient) -> None:
        response = alice.post(f"{_BASE}/friends", json={"friend_id": "alice"})
        assert (response.status_code, response.json()) == (
            422,
            {"detail": "an account cannot befriend itself"},
        )

    def test_board_is_opt_in_ranked_by_stored_xp_and_anonymous(
        self, alice: TestClient, bob: TestClient
    ) -> None:
        """Only opted-in accounts appear, ranked by stored XP, with no account identifiers."""
        _grant_xp("alice", 300)
        _grant_xp("bob", 900)
        _grant_xp("carol", 5000)
        alice.put(f"{_BASE}/leaderboard/participation", json={"display_name": "Alice"})
        bob.put(f"{_BASE}/leaderboard/participation", json={"display_name": "Bob"})
        board = alice.get(f"{_BASE}/leaderboard/global?limit=10").json()
        assert [(r["rank"], r["display_name"], r["xp"]) for r in board["leaderboard"]] == [
            (1, "Bob", 900),
            (2, "Alice", 300),
        ]
        assert board["you"]["rank"] == 2
        assert board["total"] == 2
        assert all("user_id" not in row for row in board["leaderboard"])
        assert "bob" not in repr(board) and "carol" not in repr(board)

    @pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1", "offset=100001"])
    def test_board_query_bounds(self, alice: TestClient, query: str) -> None:
        """Out-of-bound paging is 422."""
        assert alice.get(f"{_BASE}/leaderboard/global?{query}").status_code == 422


class TestFriends:
    """Friendship by mutual request."""

    def test_request_accept_board_and_remove(self, alice: TestClient, bob: TestClient) -> None:
        """A request waits for the other account; friends share a board until one removes."""
        first = alice.post(f"{_BASE}/friends", json={"friend_id": "bob"})
        assert first.json() == {"friend_id": "bob", "status": "requested"}
        assert bob.get(f"{_BASE}/friends").json()["incoming"] == ["alice"]
        assert bob.post(f"{_BASE}/friends", json={"friend_id": "alice"}).json()["status"] == (
            "friends"
        )
        _grant_xp("bob", 400)
        alice.put(f"{_BASE}/leaderboard/participation", json={"display_name": "Alice"})
        bob.put(f"{_BASE}/leaderboard/participation", json={"display_name": "Bob"})
        board = alice.get(f"{_BASE}/leaderboard/friends").json()["leaderboard"]
        assert [r["display_name"] for r in board] == ["Bob", "Alice"]
        rewritten = alice.get(f"{_BASE}/leaderboard/friends/0000-1111-2222")
        assert rewritten.json()["leaderboard"] == board
        removed = alice.delete(f"{_BASE}/friends/bob")
        assert removed.json() == {"friends": [], "requested": [], "incoming": []}
        assert bob.get(f"{_BASE}/friends").json()["friends"] == []

    def test_self_and_limit(self, alice: TestClient, bob: TestClient) -> None:
        """The real HTTP boundary rejects self and overflow, then accepts a freed slot."""
        path = f"{_BASE}/friends"
        assert alice.post(path, json={"friend_id": "alice"}).status_code == 422
        with _TestSession() as db:
            store = RewardsStore(db=db)
            for index in range(MAX_PENDING_FRIEND_REQUESTS - 1):
                store.request_friend("alice", f"friend-{index:03d}")

        for _ in range(2):
            accepted = alice.post(path, json={"friend_id": "last"})
            assert accepted.status_code == 200
            assert accepted.json() == {"friend_id": "last", "status": "requested"}
        limited = alice.post(path, json={"friend_id": "bob"})
        assert limited.status_code == 409
        assert limited.json()["detail"] == "Friend request limit reached"
        assert bob.get(path).json()["incoming"] == []
        assert alice.delete(f"{path}/last").status_code == 200
        assert alice.post(path, json={"friend_id": "bob"}).status_code == 200
        assert bob.get(path).json()["incoming"] == ["alice"]
