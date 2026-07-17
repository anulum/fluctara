# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 33 Gamification Compat Routes Tests
"""Integration tests for the 29 /api/v3/gamification/* compat routes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.gamificationcompat as gm_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    # The compat routes bind the client-supplied ``user_id`` to the
    # authenticated caller, so this default caller IS "alice": every request
    # below names "alice" as its own account. Multi-user cases (leaderboard
    # ranking) authenticate the other users with their own per-request token.
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('alice', _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> dict[str, str]:
    """Authorization header for a caller acting as ``user_id`` (their own id)."""
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


@pytest.fixture(autouse=True)
def reset_state() -> None:
    gm_module._progress.clear()
    gm_module._user_achievements.clear()
    gm_module._challenges.clear()
    gm_module._leaderboard.clear()
    gm_module._friends.clear()


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


class TestStatus:
    def test_status(self, client: TestClient) -> None:
        body = client.get("/api/v3/gamification/status").json()
        assert body["status"] == "operational"
        assert body["phase"] == 33


# -----------------------------------------------------------------------------
# XP & coins
# -----------------------------------------------------------------------------


class TestXPCoins:
    def test_add_xp_for_another_user_is_403(self, client: TestClient) -> None:
        # The authenticated principal is authoritative; naming another account
        # is refused without confirming that the account exists.
        response = client.post(
            "/api/v3/gamification/xp/add",
            json={"user_id": "mallory", "amount": 50, "source": "session"},
        )
        assert response.status_code == 403
        assert response.json()["detail"] == "Forbidden"

    def test_add_xp_no_levelup(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/gamification/xp/add",
            json={"user_id": "alice", "amount": 50, "source": "session"},
        ).json()
        assert body["total_xp"] == 50
        assert body["level"] == 1
        assert body["level_up"] is False
        assert body["xp_to_next_level"] == 50

    def test_add_xp_triggers_levelup(self, client: TestClient) -> None:
        client.post(
            "/api/v3/gamification/xp/add",
            json={"user_id": "alice", "amount": 50},
        )
        body = client.post(
            "/api/v3/gamification/xp/add",
            json={"user_id": "alice", "amount": 60, "source": "challenge"},
        ).json()
        assert body["level"] == 2
        assert body["level_up"] is True

    def test_add_coins(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/gamification/coins/add",
            json={"user_id": "alice", "amount": 30, "source": "challenge"},
        ).json()
        assert body["total_coins"] == 30


class TestStreak:
    def test_initial_streak(self, client: TestClient) -> None:
        body = client.post("/api/v3/gamification/streak/update/alice").json()
        assert body["current_streak"] == 1
        assert body["longest_streak"] == 1

    def test_same_day_no_increment(self, client: TestClient) -> None:
        client.post("/api/v3/gamification/streak/update/alice")
        body = client.post("/api/v3/gamification/streak/update/alice").json()
        # Same day → still 1
        assert body["current_streak"] == 1

    def test_consecutive_day_increments(self, client: TestClient) -> None:
        # Start a streak then artificially backdate the last_streak_iso to yesterday.
        client.post("/api/v3/gamification/streak/update/alice")
        record = gm_module._progress["alice"]
        record["last_streak_iso"] = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        body = client.post("/api/v3/gamification/streak/update/alice").json()
        assert body["current_streak"] == 2

    def test_break_resets(self, client: TestClient) -> None:
        client.post("/api/v3/gamification/streak/update/alice")
        record = gm_module._progress["alice"]
        record["last_streak_iso"] = (datetime.now(UTC) - timedelta(days=5)).isoformat()
        record["current_streak"] = 4
        record["longest_streak"] = 4
        body = client.post("/api/v3/gamification/streak/update/alice").json()
        assert body["current_streak"] == 1
        # Longest streak should remain 4 (current dropped, longest unchanged)
        assert body["longest_streak"] == 4


class TestProgressAndLevels:
    def test_get_progress_creates_default(self, client: TestClient) -> None:
        body = client.get("/api/v3/gamification/progress/alice").json()
        assert body["user_id"] == "alice"
        assert body["total_xp"] == 0

    def test_levels_table(self, client: TestClient) -> None:
        body = client.get("/api/v3/gamification/levels").json()
        assert body["max_level"] == len(gm_module._LEVEL_XP_REQUIREMENTS)
        # First entry has zero xp_from_previous (idx 0 branch)
        assert body["levels"][0]["xp_from_previous"] == 0

    def test_xp_to_next_level_at_max(self, client: TestClient) -> None:
        # Push the user past the highest XP requirement so _xp_to_next_level
        # exercises the `level >= len(LEVEL_XP_REQUIREMENTS)` early-return branch.
        client.post(
            "/api/v3/gamification/xp/add",
            json={"user_id": "alice", "amount": 200000},
        )
        body = client.get("/api/v3/gamification/progress/alice").json()
        assert body["level"] == len(gm_module._LEVEL_XP_REQUIREMENTS)
        assert body["xp_to_next_level"] == 0


# -----------------------------------------------------------------------------
# Achievements
# -----------------------------------------------------------------------------


class TestAchievements:
    def test_check_unlocks_first_session(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/gamification/achievements/check",
            json={"user_id": "alice", "stats": {"sessions": 1}},
        ).json()
        ids = {a["id"] for a in body["achievements_earned"]}
        assert "first_session" in ids

    def test_check_idempotent(self, client: TestClient) -> None:
        client.post(
            "/api/v3/gamification/achievements/check",
            json={"user_id": "alice", "stats": {"sessions": 1}},
        )
        body = client.post(
            "/api/v3/gamification/achievements/check",
            json={"user_id": "alice", "stats": {"sessions": 1}},
        ).json()
        # Already-earned achievements should not appear again
        ids = {a["id"] for a in body["achievements_earned"]}
        assert "first_session" not in ids

    def test_check_no_match(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/gamification/achievements/check",
            json={"user_id": "alice", "stats": {}},
        ).json()
        assert body["count"] == 0

    def test_get_user_achievements(self, client: TestClient) -> None:
        client.post(
            "/api/v3/gamification/achievements/check",
            json={"user_id": "alice", "stats": {"sessions": 10}},
        )
        body = client.get("/api/v3/gamification/achievements/user/alice").json()
        assert body["total"] >= 1

    def test_list_default_excludes_hidden(self, client: TestClient) -> None:
        body = client.get("/api/v3/gamification/achievements").json()
        ids = {a["id"] for a in body["achievements"]}
        assert "secret_master" not in ids

    def test_list_include_hidden(self, client: TestClient) -> None:
        body = client.get(
            "/api/v3/gamification/achievements", params={"include_hidden": "true"}
        ).json()
        ids = {a["id"] for a in body["achievements"]}
        assert "secret_master" in ids

    def test_categories(self, client: TestClient) -> None:
        body = client.get("/api/v3/gamification/achievements/categories").json()
        ids = {c["id"] for c in body["categories"]}
        assert {"progress", "streak", "exploration", "social", "mastery"}.issubset(ids)

    def test_rarities(self, client: TestClient) -> None:
        body = client.get("/api/v3/gamification/achievements/rarities").json()
        ids = {r["id"] for r in body["rarities"]}
        assert ids == {"common", "uncommon", "rare", "epic", "legendary"}


# -----------------------------------------------------------------------------
# Skill trees
# -----------------------------------------------------------------------------


class TestSkillTrees:
    def test_list(self, client: TestClient) -> None:
        body = client.get("/api/v3/gamification/skill-trees").json()
        assert len(body["skill_trees"]) == 6

    def test_get_existing(self, client: TestClient) -> None:
        body = client.get("/api/v3/gamification/skill-trees/focus").json()
        assert body["tree_id"] == "focus"
        assert body["total_nodes"] == 3
        assert body["unlocked_nodes"] == 0

    def test_get_with_user(self, client: TestClient) -> None:
        client.post(
            "/api/v3/gamification/xp/add",
            json={"user_id": "alice", "amount": 200},
        )
        client.post(
            "/api/v3/gamification/skill-trees/unlock",
            json={"user_id": "alice", "node_id": "focus_root"},
        )
        body = client.get(
            "/api/v3/gamification/skill-trees/focus", params={"user_id": "alice"}
        ).json()
        assert body["unlocked_nodes"] == 1

    def test_get_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/gamification/skill-trees/missing")
        assert r.status_code == 404

    def test_unlock_success(self, client: TestClient) -> None:
        client.post(
            "/api/v3/gamification/xp/add",
            json={"user_id": "alice", "amount": 200},
        )
        body = client.post(
            "/api/v3/gamification/skill-trees/unlock",
            json={"user_id": "alice", "node_id": "focus_root"},
        ).json()
        assert body["unlocked"] is True

    def test_unlock_chain_with_prereq_satisfied(self, client: TestClient) -> None:
        # Unlock focus_root then focus_pomodoro so the prerequisite check loop
        # exercises the branch where the prereq IS already unlocked
        # (continue to next iteration, no exception).
        client.post(
            "/api/v3/gamification/xp/add",
            json={"user_id": "alice", "amount": 500},
        )
        client.post(
            "/api/v3/gamification/skill-trees/unlock",
            json={"user_id": "alice", "node_id": "focus_root"},
        )
        body = client.post(
            "/api/v3/gamification/skill-trees/unlock",
            json={"user_id": "alice", "node_id": "focus_pomodoro"},
        ).json()
        assert body["unlocked"] is True

    def test_unlock_unknown_node_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/gamification/skill-trees/unlock",
            json={"user_id": "alice", "node_id": "missing"},
        )
        assert r.status_code == 400

    def test_unlock_already_unlocked_400(self, client: TestClient) -> None:
        client.post(
            "/api/v3/gamification/xp/add",
            json={"user_id": "alice", "amount": 200},
        )
        client.post(
            "/api/v3/gamification/skill-trees/unlock",
            json={"user_id": "alice", "node_id": "focus_root"},
        )
        r = client.post(
            "/api/v3/gamification/skill-trees/unlock",
            json={"user_id": "alice", "node_id": "focus_root"},
        )
        assert r.status_code == 400

    def test_unlock_missing_prerequisite_400(self, client: TestClient) -> None:
        client.post(
            "/api/v3/gamification/xp/add",
            json={"user_id": "alice", "amount": 1000},
        )
        r = client.post(
            "/api/v3/gamification/skill-trees/unlock",
            json={"user_id": "alice", "node_id": "focus_pomodoro"},
        )
        assert r.status_code == 400

    def test_unlock_insufficient_xp_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/gamification/skill-trees/unlock",
            json={"user_id": "alice", "node_id": "focus_root"},
        )
        assert r.status_code == 400


# -----------------------------------------------------------------------------
# Challenges
# -----------------------------------------------------------------------------


class TestChallenges:
    def test_create_default_template(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/gamification/challenges/create",
            json={"template_index": 0, "duration_hours": 24},
        ).json()
        assert body["challenge_id"].startswith("chal_")
        assert body["type"] == "daily"

    def test_create_with_custom_goal(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/gamification/challenges/create",
            json={
                "template_index": 1,
                "duration_hours": 48,
                "custom_goal": {"sessions": 10},
            },
        ).json()
        assert body["goal"] == {"sessions": 10}

    def test_create_invalid_template_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/gamification/challenges/create",
            json={"template_index": 99},
        )
        assert r.status_code == 400

    def test_join_success(self, client: TestClient) -> None:
        c = client.post(
            "/api/v3/gamification/challenges/create",
            json={"template_index": 0},
        ).json()
        body = client.post(
            f"/api/v3/gamification/challenges/{c['challenge_id']}/join",
            json={"user_id": "alice"},
        ).json()
        assert body["success"] is True

    def test_join_already_joined_400(self, client: TestClient) -> None:
        c = client.post("/api/v3/gamification/challenges/create", json={"template_index": 0}).json()
        client.post(
            f"/api/v3/gamification/challenges/{c['challenge_id']}/join",
            json={"user_id": "alice"},
        )
        r = client.post(
            f"/api/v3/gamification/challenges/{c['challenge_id']}/join",
            json={"user_id": "alice"},
        )
        assert r.status_code == 400

    def test_join_inactive_400(self, client: TestClient) -> None:
        c = client.post("/api/v3/gamification/challenges/create", json={"template_index": 0}).json()
        gm_module._challenges[c["challenge_id"]]["status"] = "ended"
        r = client.post(
            f"/api/v3/gamification/challenges/{c['challenge_id']}/join",
            json={"user_id": "alice"},
        )
        assert r.status_code == 400

    def test_join_404(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/gamification/challenges/missing/join",
            json={"user_id": "alice"},
        )
        assert r.status_code == 404

    def test_progress_update(self, client: TestClient) -> None:
        c = client.post("/api/v3/gamification/challenges/create", json={"template_index": 0}).json()
        client.post(
            f"/api/v3/gamification/challenges/{c['challenge_id']}/join",
            json={"user_id": "alice"},
        )
        body = client.post(
            f"/api/v3/gamification/challenges/{c['challenge_id']}/progress",
            json={"user_id": "alice", "progress_data": {"sessions": 1}},
        ).json()
        assert body["progress"] == 1

    def test_progress_completes(self, client: TestClient) -> None:
        c = client.post("/api/v3/gamification/challenges/create", json={"template_index": 0}).json()
        client.post(
            f"/api/v3/gamification/challenges/{c['challenge_id']}/join",
            json={"user_id": "alice"},
        )
        body = client.post(
            f"/api/v3/gamification/challenges/{c['challenge_id']}/progress",
            json={"user_id": "alice", "progress_data": {"sessions": 5}},
        ).json()
        assert body["completed"] is True

    def test_progress_user_not_joined_400(self, client: TestClient) -> None:
        # The caller (alice) submits progress for a challenge it never joined.
        c = client.post("/api/v3/gamification/challenges/create", json={"template_index": 0}).json()
        r = client.post(
            f"/api/v3/gamification/challenges/{c['challenge_id']}/progress",
            json={"user_id": "alice", "progress_data": {}},
        )
        assert r.status_code == 400

    def test_progress_non_numeric_sessions_400(self, client: TestClient) -> None:
        # ``progress_data`` is ``dict[str, Any]``; a non-numeric ``sessions`` used
        # to reach ``int(...)`` unguarded and surface as a 500. It is now a 400.
        c = client.post("/api/v3/gamification/challenges/create", json={"template_index": 0}).json()
        client.post(
            f"/api/v3/gamification/challenges/{c['challenge_id']}/join",
            json={"user_id": "alice"},
        )
        r = client.post(
            f"/api/v3/gamification/challenges/{c['challenge_id']}/progress",
            json={"user_id": "alice", "progress_data": {"sessions": "not-a-number"}},
        )
        assert r.status_code == 400
        assert "progress_data['sessions']" in r.json()["detail"]

    def test_create_non_numeric_custom_goal_400(self, client: TestClient) -> None:
        # A non-numeric ``custom_goal['sessions']`` is rejected at the create
        # boundary (was: stored, then a 500 on the next progress update).
        r = client.post(
            "/api/v3/gamification/challenges/create",
            json={"template_index": 0, "custom_goal": {"sessions": "lots"}},
        )
        assert r.status_code == 400
        assert "custom_goal['sessions']" in r.json()["detail"]

    def test_create_custom_goal_without_sessions_key(self, client: TestClient) -> None:
        # A custom goal that carries no ``sessions`` key skips the numeric guard
        # and is stored verbatim; progress then falls back to the default target.
        body = client.post(
            "/api/v3/gamification/challenges/create",
            json={"template_index": 0, "custom_goal": {"family": "focus"}},
        ).json()
        assert body["goal"] == {"family": "focus"}

    def test_get_existing(self, client: TestClient) -> None:
        c = client.post("/api/v3/gamification/challenges/create", json={"template_index": 0}).json()
        body = client.get(f"/api/v3/gamification/challenges/{c['challenge_id']}").json()
        assert body["id"] == c["challenge_id"]

    def test_get_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/gamification/challenges/missing")
        assert r.status_code == 404

    def test_list_active(self, client: TestClient) -> None:
        client.post("/api/v3/gamification/challenges/create", json={"template_index": 0})
        body = client.get("/api/v3/gamification/challenges").json()
        assert body["total"] >= 1

    def test_list_with_type_filter(self, client: TestClient) -> None:
        client.post("/api/v3/gamification/challenges/create", json={"template_index": 0})
        client.post("/api/v3/gamification/challenges/create", json={"template_index": 1})
        body = client.get(
            "/api/v3/gamification/challenges", params={"challenge_type": "weekly"}
        ).json()
        assert all(c["challenge_type"] == "weekly" for c in body["challenges"])

    def test_list_invalid_type_400(self, client: TestClient) -> None:
        r = client.get("/api/v3/gamification/challenges", params={"challenge_type": "BOGUS"})
        assert r.status_code == 400

    def test_templates(self, client: TestClient) -> None:
        body = client.get("/api/v3/gamification/challenges/templates").json()
        assert len(body["templates"]) == len(gm_module._CHALLENGE_TEMPLATES)


# -----------------------------------------------------------------------------
# Leaderboards
# -----------------------------------------------------------------------------


class TestLeaderboards:
    def _seed(self, client: TestClient) -> None:
        # Each user posts its OWN leaderboard entry (authenticated as itself);
        # a caller may no longer write another user's entry.
        for user, score in (("alice", 500), ("bob", 1500), ("carol", 1000)):
            client.post(
                "/api/v3/gamification/leaderboard/update",
                json={"user_id": user, "username": user.title(), "score": score},
                headers=_as(user),
            )

    def test_update_and_global(self, client: TestClient) -> None:
        self._seed(client)
        body = client.get("/api/v3/gamification/leaderboard/global").json()
        assert body["total"] == 3
        assert body["entries"][0]["user_id"] == "bob"  # highest score
        assert body["entries"][0]["rank"] == 1

    def test_global_with_user_rank(self, client: TestClient) -> None:
        self._seed(client)
        body = client.get(
            "/api/v3/gamification/leaderboard/global", params={"user_id": "alice"}
        ).json()
        assert body["user_rank"] == 3

    def test_global_user_not_in_board(self, client: TestClient) -> None:
        self._seed(client)
        # "ghost" authenticates as itself and queries its own rank; it never
        # posted an entry, so it is absent from the board.
        body = client.get(
            "/api/v3/gamification/leaderboard/global",
            params={"user_id": "ghost"},
            headers=_as("ghost"),
        ).json()
        assert body["user_rank"] is None

    def test_global_pagination(self, client: TestClient) -> None:
        self._seed(client)
        body = client.get(
            "/api/v3/gamification/leaderboard/global",
            params={"limit": 1, "offset": 1},
        ).json()
        assert len(body["entries"]) == 1
        assert body["entries"][0]["user_id"] == "carol"

    def test_add_friend(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/gamification/leaderboard/friends/add",
            json={"user_id": "alice", "friend_id": "bob"},
        ).json()
        assert body["success"] is True

    def test_add_friend_self_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/gamification/leaderboard/friends/add",
            json={"user_id": "alice", "friend_id": "alice"},
        )
        assert r.status_code == 400

    def test_friends_leaderboard(self, client: TestClient) -> None:
        self._seed(client)
        client.post(
            "/api/v3/gamification/leaderboard/friends/add",
            json={"user_id": "alice", "friend_id": "bob"},
        )
        body = client.get("/api/v3/gamification/leaderboard/friends/alice").json()
        ids = {e["user_id"] for e in body["entries"]}
        assert ids == {"alice", "bob"}


# -----------------------------------------------------------------------------
# Rewards
# -----------------------------------------------------------------------------


class TestRewards:
    def test_unlockables_anonymous(self, client: TestClient) -> None:
        body = client.get("/api/v3/gamification/rewards/unlockables").json()
        assert body["total"] == len(gm_module._UNLOCKABLES)
        assert body["unlocked_count"] == 0

    def test_unlockables_with_user(self, client: TestClient) -> None:
        client.post(
            "/api/v3/gamification/rewards/purchase",
            json={
                "user_id": "alice",
                "unlock_id": "theme_aurora",
                "user_coins": 200,
            },
        )
        body = client.get(
            "/api/v3/gamification/rewards/unlockables", params={"user_id": "alice"}
        ).json()
        assert body["unlocked_count"] == 1

    def test_purchase_success(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/gamification/rewards/purchase",
            json={
                "user_id": "alice",
                "unlock_id": "theme_aurora",
                "user_coins": 250,
            },
        ).json()
        assert body["success"] is True
        assert body["remaining_coins"] == 150

    def test_purchase_idempotent(self, client: TestClient) -> None:
        client.post(
            "/api/v3/gamification/rewards/purchase",
            json={
                "user_id": "alice",
                "unlock_id": "theme_aurora",
                "user_coins": 200,
            },
        )
        client.post(
            "/api/v3/gamification/rewards/purchase",
            json={
                "user_id": "alice",
                "unlock_id": "theme_aurora",
                "user_coins": 200,
            },
        )
        record = gm_module._progress["alice"]
        assert record["unlocked_content"].count("theme_aurora") == 1

    def test_purchase_unknown_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/gamification/rewards/purchase",
            json={"user_id": "alice", "unlock_id": "missing", "user_coins": 200},
        )
        assert r.status_code == 400

    def test_purchase_insufficient_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/gamification/rewards/purchase",
            json={"user_id": "alice", "unlock_id": "theme_aurora", "user_coins": 10},
        )
        assert r.status_code == 400

    def test_partner_rewards_list(self, client: TestClient) -> None:
        body = client.get("/api/v3/gamification/rewards/partners").json()
        assert body["total"] == len(gm_module._PARTNER_REWARDS)

    def test_redeem_success(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/gamification/rewards/redeem",
            json={
                "user_id": "alice",
                "reward_id": "partner_calm_app_25",
                "user_coins": 600,
            },
        ).json()
        assert body["success"] is True
        assert body["voucher_code"].startswith("VOUCH-")

    def test_redeem_unknown_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/gamification/rewards/redeem",
            json={"user_id": "alice", "reward_id": "missing", "user_coins": 600},
        )
        assert r.status_code == 400

    def test_redeem_insufficient_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/gamification/rewards/redeem",
            json={
                "user_id": "alice",
                "reward_id": "partner_calm_app_25",
                "user_coins": 10,
            },
        )
        assert r.status_code == 400


# -----------------------------------------------------------------------------
# Summary
# -----------------------------------------------------------------------------


class TestSummary:
    def test_summary_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/gamification/summary/alice").json()
        assert body["progress"]["total_xp"] == 0
        assert body["achievements"]["earned"] == 0

    def test_summary_with_data(self, client: TestClient) -> None:
        client.post(
            "/api/v3/gamification/xp/add",
            json={"user_id": "alice", "amount": 75},
        )
        client.post(
            "/api/v3/gamification/achievements/check",
            json={"user_id": "alice", "stats": {"sessions": 1}},
        )
        body = client.get("/api/v3/gamification/summary/alice").json()
        assert body["progress"]["total_xp"] == 75
        assert body["achievements"]["earned"] >= 1
        assert body["achievements"]["recent"]
