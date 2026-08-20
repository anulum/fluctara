# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Gamification Route Contract Tests
"""End-to-end contract for the gamification system at ``/api/v1/gamification``.

Real end-to-end tests against ``create_app()`` — no mocks, no fakes; the routes
run the real ``ORMGamificationStore`` against an isolated in-memory StaticPool
database. The surface covers progression (xp / coins / streak / progress /
levels), achievements (check / user / all / category + rarity catalogues), skill
trees (list / by-id / unlock), challenges (create / get / join / progress / active
/ templates, with the not-found paths), the leaderboard (update / global / friends),
rewards (unlockables / purchase-404 / partners / redeem), the summary, and the
anonymous auth contract.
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

_BASE = "/api/v1/gamification"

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


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token('gami-user', _AUTH_SECRET)}"
    return c


class TestProgression:
    def test_add_xp_recomputes_level(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/xp/add", json={"amount": 1200})
        assert r.status_code == 200
        body = r.json()
        assert body["xp"] == 1200
        assert body["level"] == 2  # 1 + 1200 // 1000

    def test_add_coins(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/coins/add", json={"amount": 30})
        assert r.status_code == 200
        assert r.json()["coins"] == 30

    def test_update_streak(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/streak/update", json={})
        assert r.status_code == 200
        body = r.json()
        assert body["streak_days"] == 1
        assert body["streak_best"] == 1

    def test_progress_defaults_to_zero(self, client: TestClient) -> None:
        body = client.get(f"{_BASE}/progress").json()
        assert body["xp"] == 0
        assert body["level"] == 1
        assert body["coins"] == 0

    def test_levels_catalogue(self, client: TestClient) -> None:
        levels = client.get(f"{_BASE}/levels").json()["levels"]
        assert levels[0]["level"] == 1
        assert levels[0]["xp_required"] == 0
        # The final level has no next level to advance to.
        assert levels[-1]["xp_to_next"] is None


class TestAchievements:
    def test_check_returns_earned_list(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/achievements/check", json={"stats": {"sessions_completed": 5}})
        assert r.status_code == 200
        assert r.json()["earned"] == []

    def test_user_achievements_empty(self, client: TestClient) -> None:
        assert client.get(f"{_BASE}/achievements/user").json()["achievements"] == []

    def test_all_achievements_empty(self, client: TestClient) -> None:
        assert client.get(f"{_BASE}/achievements/all").json()["achievements"] == []

    def test_category_catalogue(self, client: TestClient) -> None:
        cats = client.get(f"{_BASE}/achievements/categories").json()["categories"]
        assert {"sessions", "streaks", "social"} <= {c["id"] for c in cats}

    def test_rarity_catalogue(self, client: TestClient) -> None:
        rarities = client.get(f"{_BASE}/achievements/rarities").json()["rarities"]
        assert {r["id"] for r in rarities} == {
            "common",
            "uncommon",
            "rare",
            "epic",
            "legendary",
        }


class TestSkillTrees:
    def test_list_trees(self, client: TestClient) -> None:
        trees = client.get(f"{_BASE}/skill-trees").json()["trees"]
        assert {t["id"] for t in trees} == {
            "focus",
            "calm",
            "sleep",
            "energy",
            "creativity",
            "resilience",
        }

    def test_get_tree_returns_nodes(self, client: TestClient) -> None:
        r = client.get(f"{_BASE}/skill-trees/focus")
        assert r.status_code == 200
        body = r.json()
        assert body["tree"] == "focus"
        root = next(node for node in body["nodes"] if node["id"] == "focus_1")
        assert root["available"] is True
        assert root["unlocked"] is False

    def test_get_unknown_tree_is_404(self, client: TestClient) -> None:
        r = client.get(f"{_BASE}/skill-trees/unknown")
        assert r.status_code == 404
        assert r.json()["detail"] == "Skill tree 'unknown' not found"

    def test_unlock_node(self, client: TestClient) -> None:
        assert client.post(f"{_BASE}/xp/add", json={"amount": 200}).status_code == 200
        r = client.post(f"{_BASE}/skill-trees/unlock", json={"node_id": "focus_1"})
        assert r.status_code == 200
        body = r.json()
        assert body["unlocked"] is True
        assert body["node_id"] == "focus_1"
        assert body["progress"]["xp"] == 100
        assert "focus_1" in body["progress"]["skill_nodes_unlocked"]

    def test_unlock_unknown_node_is_404(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/skill-trees/unlock", json={"node_id": "unknown"})
        assert r.status_code == 404
        assert "Unknown node: unknown" in r.json()["detail"]


class TestChallenges:
    def _create(self, client: TestClient, name: str = "Weekly Focus") -> str:
        r = client.post(f"{_BASE}/challenges/create", json={"name": name})
        assert r.status_code == 200
        return str(r.json()["challenge_id"])

    def test_create_then_get(self, client: TestClient) -> None:
        cid = self._create(client)
        got = client.get(f"{_BASE}/challenges/{cid}")
        assert got.status_code == 200
        assert got.json()["name"] == "Weekly Focus"
        assert got.json()["status"] == "active"

    def test_get_unknown_challenge_is_404(self, client: TestClient) -> None:
        assert client.get(f"{_BASE}/challenges/nope").status_code == 404

    def test_join_success_and_missing(self, client: TestClient) -> None:
        cid = self._create(client)
        joined = client.post(f"{_BASE}/challenges/{cid}/join", json={})
        assert joined.status_code == 200
        assert "gami-user" in joined.json()["participants"]

        assert client.post(f"{_BASE}/challenges/nope/join", json={}).status_code == 404

    def test_progress_success_and_missing(self, client: TestClient) -> None:
        cid = self._create(client)
        prog = client.post(f"{_BASE}/challenges/{cid}/progress", json={"value": 5.0})
        assert prog.status_code == 200
        assert prog.json()["progress"]["gami-user"] == 5.0

        assert (
            client.post(f"{_BASE}/challenges/nope/progress", json={"value": 1.0}).status_code == 404
        )

    def test_active_and_templates(self, client: TestClient) -> None:
        cid = self._create(client)
        active = client.get(f"{_BASE}/challenges/active").json()["challenges"]
        assert cid in {c["challenge_id"] for c in active}
        templates = client.get(f"{_BASE}/challenges/templates").json()["templates"]
        assert cid in {c["challenge_id"] for c in templates}


class TestLeaderboard:
    def test_update_then_global(self, client: TestClient) -> None:
        upd = client.post(f"{_BASE}/leaderboard/update", json={"value": 100.0})
        assert upd.status_code == 200
        assert upd.json()["value"] == 100.0

        board = client.get(f"{_BASE}/leaderboard/global").json()["leaderboard"]
        assert "gami-user" in {e["user_id"] for e in board}

    def test_friends(self, client: TestClient) -> None:
        added = client.post(f"{_BASE}/leaderboard/friends", json={"friend_id": "bob"})
        assert added.status_code == 200
        assert added.json()["friend_id"] == "bob"

        # A friends board includes the caller's own leaderboard entries.
        client.post(f"{_BASE}/leaderboard/update", json={"value": 42.0})
        board = client.get(f"{_BASE}/leaderboard/friends").json()["leaderboard"]
        assert "gami-user" in {e["user_id"] for e in board}


class TestRewards:
    def test_unlockables_empty(self, client: TestClient) -> None:
        assert client.get(f"{_BASE}/rewards/unlockables").json()["unlockables"] == []

    def test_purchase_unknown_is_404(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/rewards/purchase/nope", json={"user_coins": 100})
        assert r.status_code == 404

    def test_partner_rewards_empty(self, client: TestClient) -> None:
        assert client.get(f"{_BASE}/rewards/partners").json()["rewards"] == []

    def test_redeem(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/rewards/redeem/reward-1", json={})
        assert r.status_code == 200
        assert r.json() == {"redeemed": True, "reward_id": "reward-1", "user_id": "gami-user"}


class TestSummary:
    def test_summary(self, client: TestClient) -> None:
        body = client.get(f"{_BASE}/summary").json()
        assert body["user_id"] == "gami-user"
        assert body["achievements_count"] == 0
        assert "progress" in body


class TestUnauthenticated:
    def test_routes_require_a_token(self) -> None:
        anon = TestClient(_app)
        assert anon.get(f"{_BASE}/progress").status_code == 401
        assert anon.post(f"{_BASE}/xp/add", json={"amount": 10}).status_code == 401
