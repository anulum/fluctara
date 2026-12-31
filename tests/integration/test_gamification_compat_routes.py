# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Gamification compatibility route tests
"""Integration tests for the 29 ``/api/v3/gamification/*`` compatibility routes.

Besides the wire shapes, the tests hold the integrity rules: XP, coins, streak days and
achievements are operator adjustments, purchases spend the stored balance, no partner reward
exists, leaderboard scores come from stored progress and rows carry no account identifier,
friendship needs both accounts to ask, and only operators create challenges.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.gamificationcompat as gm_module
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v3/gamification"
OPERATOR = "ops"


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return a client signed in as ``alice``; other callers pass :func:`_as` headers."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('alice', _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> dict[str, str]:
    """Return the Authorization header of a caller signed in as ``user_id``."""
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


OPS = _as(OPERATOR)


@pytest.fixture(autouse=True)
def reset_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clear the in-memory state and make ``OPERATOR`` the only operator."""
    monkeypatch.setenv(OPERATOR_ENV, OPERATOR)
    gm_module._progress.clear()
    gm_module._user_achievements.clear()
    gm_module._challenges.clear()
    gm_module._enrolled.clear()
    gm_module._leaderboard.clear()
    gm_module._friend_requests.clear()


def _grant(client: TestClient, user_id: str, xp: int = 0, coins: int = 0) -> None:
    """Add XP and coins to ``user_id`` as the operator."""
    if xp:
        assert (
            client.post(
                f"{_BASE}/xp/add", json={"user_id": user_id, "amount": xp}, headers=OPS
            ).status_code
            == 200
        )
    if coins:
        assert (
            client.post(
                f"{_BASE}/coins/add", json={"user_id": user_id, "amount": coins}, headers=OPS
            ).status_code
            == 200
        )


def _create_challenge(client: TestClient, **body: Any) -> dict[str, Any]:
    """Create a challenge as the operator and return the response body."""
    response = client.post(
        f"{_BASE}/challenges/create", json={"template_index": 0, **body}, headers=OPS
    )
    assert response.status_code == 200
    result: dict[str, Any] = response.json()
    return result


class TestStatus:
    """Status route."""

    def test_status(self, client: TestClient) -> None:
        """The status reports the surface and its counts."""
        body = client.get(f"{_BASE}/status", headers=OPS).json()
        assert body["status"] == "operational"
        assert body["phase"] == 33
        assert body["active_users"] == 0


class TestOperatorAdjustments:
    """XP, coins, streaks and achievements are never awarded by their recipient."""

    @pytest.mark.parametrize(
        ("path", "body"),
        [
            ("/xp/add", {"user_id": "alice", "amount": 50}),
            ("/coins/add", {"user_id": "alice", "amount": 50}),
            ("/streak/update/alice", None),
            ("/achievements/check", {"user_id": "alice", "stats": {"sessions": 100}}),
        ],
    )
    def test_account_cannot_award_itself(
        self, client: TestClient, path: str, body: dict[str, Any] | None
    ) -> None:
        """An account is refused 403 and its progress stays empty."""
        response = client.post(f"{_BASE}{path}", json=body)
        assert response.status_code == 403
        progress = client.get(f"{_BASE}/progress/alice").json()
        assert (progress["total_xp"], progress["wellness_coins"], progress["current_streak"]) == (
            0,
            0,
            0,
        )

    def test_operator_adds_xp_with_level_up(self, client: TestClient) -> None:
        """The operator adds XP to a named account; a level-up is reported."""
        first = client.post(
            f"{_BASE}/xp/add",
            json={"user_id": "alice", "amount": 50, "source": "grant"},
            headers=OPS,
        ).json()
        assert (first["total_xp"], first["level"], first["level_up"]) == (50, 1, False)
        assert first["xp_to_next_level"] == 50
        second = client.post(
            f"{_BASE}/xp/add", json={"user_id": "alice", "amount": 60}, headers=OPS
        ).json()
        assert (second["level"], second["level_up"]) == (2, True)
        assert gm_module._progress["alice"]["sources"] == {"grant": 50, "unknown": 60}

    def test_operator_adds_coins(self, client: TestClient) -> None:
        """The operator adds coins to a named account."""
        body = client.post(
            f"{_BASE}/coins/add", json={"user_id": "alice", "amount": 30}, headers=OPS
        ).json()
        assert body["total_coins"] == 30

    @pytest.mark.parametrize(
        "body",
        [
            {"user_id": "alice", "amount": 10_001},
            {"user_id": "alice", "amount": 0},
            {"user_id": "alice", "amount": 1, "source": "s" * 65},
        ],
    )
    def test_adjustment_bounds(self, client: TestClient, body: dict[str, Any]) -> None:
        """Adjustments outside the bounds are 422."""
        for path in ("/xp/add", "/coins/add"):
            assert client.post(f"{_BASE}{path}", json=body, headers=OPS).status_code == 422


class TestStreak:
    """Operator streak adjustments."""

    def test_initial_and_same_day(self, client: TestClient) -> None:
        """The first day starts a streak; a second update the same day changes nothing."""
        body = client.post(f"{_BASE}/streak/update/alice", headers=OPS).json()
        assert (body["current_streak"], body["longest_streak"]) == (1, 1)
        again = client.post(f"{_BASE}/streak/update/alice", headers=OPS).json()
        assert again["current_streak"] == 1

    def test_consecutive_day_increments(self, client: TestClient) -> None:
        """An update the day after extends the streak."""
        client.post(f"{_BASE}/streak/update/alice", headers=OPS)
        gm_module._progress["alice"]["last_streak_iso"] = (
            datetime.now(UTC) - timedelta(days=1)
        ).isoformat()
        body = client.post(f"{_BASE}/streak/update/alice", headers=OPS).json()
        assert body["current_streak"] == 2

    def test_break_resets_but_keeps_longest(self, client: TestClient) -> None:
        """A gap resets the streak and keeps the longest."""
        client.post(f"{_BASE}/streak/update/alice", headers=OPS)
        record = gm_module._progress["alice"]
        record["last_streak_iso"] = (datetime.now(UTC) - timedelta(days=5)).isoformat()
        record["current_streak"] = 4
        record["longest_streak"] = 4
        body = client.post(f"{_BASE}/streak/update/alice", headers=OPS).json()
        assert (body["current_streak"], body["longest_streak"]) == (1, 4)


class TestProgressAndLevels:
    """Progress and the level table."""

    def test_get_progress_creates_default(self, client: TestClient) -> None:
        """Reading progress creates an empty record for the caller."""
        body = client.get(f"{_BASE}/progress/alice").json()
        assert (body["user_id"], body["total_xp"]) == ("alice", 0)

    def test_levels_table(self, client: TestClient) -> None:
        """The table lists every level; the first has nothing from a previous level."""
        body = client.get(f"{_BASE}/levels").json()
        assert body["max_level"] == len(gm_module._LEVEL_XP_REQUIREMENTS)
        assert body["levels"][0]["xp_from_previous"] == 0

    def test_xp_to_next_level_at_max(self, client: TestClient) -> None:
        """At the top level nothing remains to the next level."""
        for _ in range(11):
            _grant(client, "alice", xp=10_000)
        body = client.get(f"{_BASE}/progress/alice").json()
        assert body["level"] == len(gm_module._LEVEL_XP_REQUIREMENTS)
        assert body["xp_to_next_level"] == 0


class TestAchievements:
    """Operator achievement checks and the catalogue."""

    def test_check_credits_rewards_once(self, client: TestClient) -> None:
        """Earned achievements credit XP and coins; a repeated check earns nothing twice."""
        body = client.post(
            f"{_BASE}/achievements/check",
            json={"user_id": "alice", "stats": {"sessions": 10}},
            headers=OPS,
        ).json()
        assert {a["id"] for a in body["achievements_earned"]} == {"first_session", "ten_sessions"}
        assert (body["total_xp_earned"], body["total_coins_earned"]) == (200, 40)
        progress = gm_module._progress["alice"]
        assert (progress["total_xp"], progress["wellness_coins"], progress["level"]) == (200, 40, 2)
        again = client.post(
            f"{_BASE}/achievements/check",
            json={"user_id": "alice", "stats": {"sessions": 10}},
            headers=OPS,
        ).json()
        assert again["count"] == 0
        assert gm_module._progress["alice"]["total_xp"] == 200

    def test_check_no_match(self, client: TestClient) -> None:
        """Statistics reaching no rule earn nothing."""
        body = client.post(
            f"{_BASE}/achievements/check", json={"user_id": "alice", "stats": {}}, headers=OPS
        ).json()
        assert body["count"] == 0

    def test_non_numeric_statistic_is_400_and_writes_nothing(self, client: TestClient) -> None:
        """A non-numeric or boolean statistic is refused before anything is recorded."""
        for bad_value in ("many", True, False):
            response = client.post(
                f"{_BASE}/achievements/check",
                json={"user_id": "alice", "stats": {"sessions": bad_value}},
                headers=OPS,
            )
            assert response.status_code == 400
            assert "stats['sessions']" in response.json()["detail"]
        assert "alice" not in gm_module._user_achievements

    def test_get_user_achievements(self, client: TestClient) -> None:
        """The caller reads the achievements it earned."""
        client.post(
            f"{_BASE}/achievements/check",
            json={"user_id": "alice", "stats": {"sessions": 1}},
            headers=OPS,
        )
        body = client.get(f"{_BASE}/achievements/user/alice").json()
        assert body["total"] == 1

    def test_list_hidden_only_on_request(self, client: TestClient) -> None:
        """Hidden achievements are listed only with ``include_hidden``."""
        default = {a["id"] for a in client.get(f"{_BASE}/achievements").json()["achievements"]}
        hidden = client.get(f"{_BASE}/achievements", params={"include_hidden": "true"}).json()
        assert "secret_master" not in default
        assert "secret_master" in {a["id"] for a in hidden["achievements"]}

    def test_categories_and_rarities(self, client: TestClient) -> None:
        """Categories and rarities (with contract-locked colours) are listed."""
        categories = client.get(f"{_BASE}/achievements/categories").json()["categories"]
        assert {"progress", "streak", "exploration", "social", "mastery"} <= {
            c["id"] for c in categories
        }
        rarities = client.get(f"{_BASE}/achievements/rarities").json()["rarities"]
        assert {r["id"] for r in rarities} == {"common", "uncommon", "rare", "epic", "legendary"}
        assert all(r["color"].startswith("#") for r in rarities)


class TestSkillTrees:
    """Skill-tree routes."""

    def test_list_and_get(self, client: TestClient) -> None:
        """Trees are listed and one tree shows its nodes; an unknown tree is 404."""
        assert len(client.get(f"{_BASE}/skill-trees").json()["skill_trees"]) == 6
        body = client.get(f"{_BASE}/skill-trees/focus").json()
        assert (body["tree_id"], body["total_nodes"], body["unlocked_nodes"]) == ("focus", 3, 0)
        assert client.get(f"{_BASE}/skill-trees/missing").status_code == 404

    def test_unlock_chain(self, client: TestClient) -> None:
        """With XP the caller unlocks a node and then the node it enables."""
        _grant(client, "alice", xp=500)
        root = client.post(
            f"{_BASE}/skill-trees/unlock", json={"user_id": "alice", "node_id": "focus_root"}
        ).json()
        assert root["unlocked"] is True
        chained = client.post(
            f"{_BASE}/skill-trees/unlock", json={"user_id": "alice", "node_id": "focus_pomodoro"}
        ).json()
        assert chained["unlocked"] is True
        tree = client.get(f"{_BASE}/skill-trees/focus", params={"user_id": "alice"}).json()
        assert tree["unlocked_nodes"] == 2

    @pytest.mark.parametrize(
        ("xp", "node_id", "unlocked_first"),
        [
            (0, "missing", False),
            (200, "focus_root", True),
            (1000, "focus_pomodoro", False),
            (0, "focus_root", False),
        ],
    )
    def test_unlock_refusals(
        self, client: TestClient, xp: int, node_id: str, unlocked_first: bool
    ) -> None:
        """Unknown, already unlocked, missing prerequisite and insufficient XP are 400."""
        _grant(client, "alice", xp=xp)
        if unlocked_first:
            client.post(
                f"{_BASE}/skill-trees/unlock", json={"user_id": "alice", "node_id": node_id}
            )
        response = client.post(
            f"{_BASE}/skill-trees/unlock", json={"user_id": "alice", "node_id": node_id}
        )
        assert response.status_code == 400


class TestChallenges:
    """Operator-created challenges."""

    def test_enrolment_window_is_per_participant(self, client: TestClient) -> None:
        """One user's next enrolment leaves the other participant in the oldest challenge."""
        ids = [_create_challenge(client)["challenge_id"] for _ in range(17)]
        first = f"{_BASE}/challenges/{ids[0]}"
        assert (
            client.post(f"{first}/join", json={"user_id": "bob"}, headers=_as("bob")).status_code
            == 200
        )
        for cid in ids:
            result = client.post(f"{_BASE}/challenges/{cid}/join", json={"user_id": "alice"})
            assert result.status_code == 200
        assert client.get(first).json()["your_participation"] is None
        assert client.get(first, headers=_as("bob")).json()["your_participation"]["progress"] == 0
        assert client.get(f"{_BASE}/challenges/{ids[1]}").json()["participant_count"] == 1

    def test_only_operators_create(self, client: TestClient) -> None:
        """An account is refused 403; the operator creates from a template."""
        refused = client.post(f"{_BASE}/challenges/create", json={"template_index": 0})
        assert refused.status_code == 403
        body = _create_challenge(client, duration_hours=24)
        assert body["challenge_id"].startswith("chal_")
        assert body["type"] == "daily"

    def test_custom_goal(self, client: TestClient) -> None:
        """A custom goal replaces the template goal; one without sessions is stored as given."""
        assert _create_challenge(client, template_index=1, custom_goal={"sessions": 10})[
            "goal"
        ] == {"sessions": 10}
        assert _create_challenge(client, custom_goal={"family": "focus"})["goal"] == {
            "family": "focus"
        }

    @pytest.mark.parametrize(
        ("body", "detail"),
        [
            ({"template_index": 99}, "Invalid template index"),
            ({"template_index": 0, "custom_goal": {"sessions": "lots"}}, "custom_goal['sessions']"),
            ({"template_index": 0, "custom_goal": {"sessions": True}}, "custom_goal['sessions']"),
            ({"template_index": 0, "custom_goal": {"sessions": 0}}, "at least 1"),
        ],
    )
    def test_create_refusals(self, client: TestClient, body: dict[str, Any], detail: str) -> None:
        """An unknown template or an invalid session goal is 400."""
        response = client.post(f"{_BASE}/challenges/create", json=body, headers=OPS)
        assert response.status_code == 400
        assert detail in response.json()["detail"]

    def test_join_and_progress(self, client: TestClient) -> None:
        """Joining once, then progress that completes the goal."""
        challenge_id = _create_challenge(client)["challenge_id"]
        join = f"{_BASE}/challenges/{challenge_id}/join"
        assert client.post(join, json={"user_id": "alice"}).json()["success"] is True
        assert client.post(join, json={"user_id": "alice"}).status_code == 400
        progress = f"{_BASE}/challenges/{challenge_id}/progress"
        first = client.post(progress, json={"user_id": "alice", "progress_data": {"sessions": 1}})
        assert first.json()["progress"] == 1
        done = client.post(progress, json={"user_id": "alice", "progress_data": {"sessions": 5}})
        assert done.json()["completed"] is True
        assert gm_module._progress == {}

    def test_join_inactive_and_missing(self, client: TestClient) -> None:
        """An ended challenge refuses joining with 400; a missing one is 404."""
        challenge_id = _create_challenge(client)["challenge_id"]
        gm_module._challenges[challenge_id]["status"] = "ended"
        ended = client.post(f"{_BASE}/challenges/{challenge_id}/join", json={"user_id": "alice"})
        assert ended.status_code == 400
        missing = client.post(f"{_BASE}/challenges/missing/join", json={"user_id": "alice"})
        assert missing.status_code == 404

    @pytest.mark.parametrize(
        ("joined", "progress_data", "detail"),
        [
            (False, {}, "has not joined"),
            (True, {"sessions": "not-a-number"}, "progress_data['sessions']"),
            (True, {"sessions": True}, "progress_data['sessions']"),
            (True, {"sessions": False}, "progress_data['sessions']"),
            (True, {"sessions": -3}, "0 to 1000"),
            (True, {"sessions": 1001}, "0 to 1000"),
        ],
    )
    def test_progress_refusals(
        self, client: TestClient, joined: bool, progress_data: dict[str, Any], detail: str
    ) -> None:
        """Progress without joining, non-numeric, negative or oversized is 400."""
        challenge_id = _create_challenge(client)["challenge_id"]
        if joined:
            client.post(f"{_BASE}/challenges/{challenge_id}/join", json={"user_id": "alice"})
        response = client.post(
            f"{_BASE}/challenges/{challenge_id}/progress",
            json={"user_id": "alice", "progress_data": progress_data},
        )
        assert response.status_code == 400
        assert detail in response.json()["detail"]

    def test_views_hide_other_participants(self, client: TestClient) -> None:
        """Challenge views count participants and show only the caller's participation."""
        challenge_id = _create_challenge(client)["challenge_id"]
        client.post(
            f"{_BASE}/challenges/{challenge_id}/join", json={"user_id": "bob"}, headers=_as("bob")
        )
        client.post(f"{_BASE}/challenges/{challenge_id}/join", json={"user_id": "alice"})
        view = client.get(f"{_BASE}/challenges/{challenge_id}").json()
        assert view["id"] == challenge_id
        assert view["participant_count"] == 2
        assert view["your_participation"]["progress"] == 0
        assert "participants" not in view
        assert "bob" not in repr(view)
        listed = client.get(f"{_BASE}/challenges").json()
        assert listed["total"] == 1
        assert "bob" not in repr(listed)
        stranger = client.get(f"{_BASE}/challenges/{challenge_id}", headers=_as("carol")).json()
        assert stranger["your_participation"] is None
        assert client.get(f"{_BASE}/challenges/missing").status_code == 404

    def test_list_filter_and_templates(self, client: TestClient) -> None:
        """The list filters by type, refuses an unknown type and templates are listed."""
        _create_challenge(client, template_index=0)
        _create_challenge(client, template_index=1)
        weekly = client.get(f"{_BASE}/challenges", params={"challenge_type": "weekly"}).json()
        assert [c["challenge_type"] for c in weekly["challenges"]] == ["weekly"]
        assert (
            client.get(f"{_BASE}/challenges", params={"challenge_type": "BOGUS"}).status_code == 400
        )
        templates = client.get(f"{_BASE}/challenges/templates").json()["templates"]
        assert len(templates) == len(gm_module._CHALLENGE_TEMPLATES)


class TestLeaderboards:
    """Opt-in leaderboard ranked by stored progress."""

    def _seed(self, client: TestClient) -> None:
        """Give three accounts XP and let each opt in under its own name."""
        for user, xp in (("alice", 500), ("bob", 1500), ("carol", 1000)):
            _grant(client, user, xp=xp)
            client.post(
                f"{_BASE}/leaderboard/update",
                json={"user_id": user, "username": user.title()},
                headers=_as(user),
            )

    def test_score_comes_from_stored_progress(self, client: TestClient) -> None:
        """A score in the request is ignored; the stored XP is the score, and it stays live."""
        _grant(client, "alice", xp=40)
        body = client.post(
            f"{_BASE}/leaderboard/update",
            json={"user_id": "alice", "username": "Alice", "score": 10**9, "level": 99},
        ).json()
        assert body["score"] == 40
        _grant(client, "alice", xp=100)
        entry = client.get(f"{_BASE}/leaderboard/global").json()["entries"][0]
        assert (entry["score"], entry["level"]) == (140, 2)

    def test_global_ranking_without_account_ids(self, client: TestClient) -> None:
        """Rows rank by XP and carry the display name, never an account identifier."""
        self._seed(client)
        body = client.get(f"{_BASE}/leaderboard/global").json()
        assert body["total"] == 3
        assert [(e["rank"], e["username"]) for e in body["entries"]] == [
            (1, "Bob"),
            (2, "Carol"),
            (3, "Alice"),
        ]
        assert [e["is_you"] for e in body["entries"]] == [False, False, True]
        assert all("user_id" not in e for e in body["entries"])

    def test_user_rank_and_pagination(self, client: TestClient) -> None:
        """The caller's rank is reported when asked; pages slice the ranking."""
        self._seed(client)
        ranked = client.get(f"{_BASE}/leaderboard/global", params={"user_id": "alice"}).json()
        assert ranked["user_rank"] == 3
        ghost = client.get(
            f"{_BASE}/leaderboard/global", params={"user_id": "ghost"}, headers=_as("ghost")
        ).json()
        assert ghost["user_rank"] is None
        page = client.get(f"{_BASE}/leaderboard/global", params={"limit": 1, "offset": 1}).json()
        assert [e["username"] for e in page["entries"]] == ["Carol"]

    @pytest.mark.parametrize(
        ("username", "detail"),
        [
            ("a", "display name must be 2 to 32 characters"),
            ("me@example.org", "display name must not contain '@'"),
            ("ab\u200bcd", "display name contains a control or invisible character"),
        ],
    )
    def test_display_name_policy(self, client: TestClient, username: str, detail: str) -> None:
        """A name outside the display-name policy is 400 with the rule, and nothing is listed."""
        response = client.post(
            f"{_BASE}/leaderboard/update", json={"user_id": "alice", "username": username}
        )
        assert (response.status_code, response.json()) == (400, {"detail": detail})
        assert gm_module._leaderboard == {}

    def test_friendship_needs_both_accounts(self, client: TestClient) -> None:
        """A request waits for the other account; only mutual friends share the board."""
        self._seed(client)
        first = client.post(
            f"{_BASE}/leaderboard/friends/add", json={"user_id": "alice", "friend_id": "bob"}
        ).json()
        assert (first["success"], first["status"]) == (True, "requested")
        assert "alice" not in gm_module._friend_requests.get("bob", set())
        pending = client.get(f"{_BASE}/leaderboard/friends/alice").json()
        assert [e["username"] for e in pending["entries"]] == ["Alice"]
        accepted = client.post(
            f"{_BASE}/leaderboard/friends/add",
            json={"user_id": "bob", "friend_id": "alice"},
            headers=_as("bob"),
        ).json()
        assert accepted["status"] == "friends"
        board = client.get(f"{_BASE}/leaderboard/friends/alice").json()
        assert [e["username"] for e in board["entries"]] == ["Bob", "Alice"]
        assert board["total"] == 2
        assert all("user_id" not in e for e in board["entries"])

    def test_add_friend_self_400(self, client: TestClient) -> None:
        """Befriending oneself is 400."""
        response = client.post(
            f"{_BASE}/leaderboard/friends/add", json={"user_id": "alice", "friend_id": "alice"}
        )
        assert response.status_code == 400


class TestRewards:
    """Unlockables bought with the stored balance; no partner rewards."""

    def test_unlockables_listing(self, client: TestClient) -> None:
        """The catalogue lists every unlockable, flagged for the caller when named."""
        anonymous = client.get(f"{_BASE}/rewards/unlockables").json()
        assert (anonymous["total"], anonymous["unlocked_count"]) == (len(gm_module._UNLOCKABLES), 0)
        _grant(client, "alice", coins=100)
        client.post(
            f"{_BASE}/rewards/purchase", json={"user_id": "alice", "unlock_id": "theme_aurora"}
        )
        mine = client.get(f"{_BASE}/rewards/unlockables", params={"user_id": "alice"}).json()
        assert mine["unlocked_count"] == 1

    def test_purchase_spends_the_stored_balance(self, client: TestClient) -> None:
        """A client-named balance is ignored; the stored balance pays, once per unlock."""
        without = client.post(
            f"{_BASE}/rewards/purchase",
            json={"user_id": "alice", "unlock_id": "theme_aurora", "user_coins": 1_000_000},
        )
        assert without.status_code == 400
        assert without.json()["detail"] == "Insufficient coins"
        _grant(client, "alice", coins=250)
        body = client.post(
            f"{_BASE}/rewards/purchase", json={"user_id": "alice", "unlock_id": "theme_aurora"}
        ).json()
        assert (body["success"], body["remaining_coins"]) == (True, 150)
        again = client.post(
            f"{_BASE}/rewards/purchase", json={"user_id": "alice", "unlock_id": "theme_aurora"}
        )
        assert again.status_code == 400
        assert again.json()["detail"] == "Already unlocked"
        record = gm_module._progress["alice"]
        assert (record["wellness_coins"], record["unlocked_content"]) == (150, ["theme_aurora"])

    def test_purchase_unknown_400(self, client: TestClient) -> None:
        """An unknown unlock is 400."""
        response = client.post(
            f"{_BASE}/rewards/purchase", json={"user_id": "alice", "unlock_id": "missing"}
        )
        assert response.status_code == 400

    def test_no_partner_rewards(self, client: TestClient) -> None:
        """No partner reward is offered and every redemption is refused without a voucher."""
        assert client.get(f"{_BASE}/rewards/partners").json() == {"rewards": [], "total": 0}
        _grant(client, "alice", coins=5000)
        response = client.post(
            f"{_BASE}/rewards/redeem",
            json={"user_id": "alice", "reward_id": "partner_calm_app_25", "user_coins": 5000},
        )
        assert response.status_code == 400
        assert "voucher" not in response.text.lower()
        assert gm_module._progress["alice"]["wellness_coins"] == 5000


class TestSummary:
    """Summary route."""

    def test_summary_empty_and_with_data(self, client: TestClient) -> None:
        """The summary reports progress and recent achievements."""
        empty = client.get(f"{_BASE}/summary/alice").json()
        assert (empty["progress"]["total_xp"], empty["achievements"]["earned"]) == (0, 0)
        _grant(client, "alice", xp=75)
        client.post(
            f"{_BASE}/achievements/check",
            json={"user_id": "alice", "stats": {"sessions": 1}},
            headers=OPS,
        )
        body = client.get(f"{_BASE}/summary/alice").json()
        assert body["progress"]["total_xp"] == 125
        assert body["achievements"]["earned"] == 1
        assert body["achievements"]["recent"]

        # Direct erasure verification across every branch of erase_user_data.
        assert gm_module.erase_user_data("erase_nobody") == 0
        client.post(f"{_BASE}/leaderboard/update", json={"user_id": "alice", "username": "Alice"})
        client.post(
            f"{_BASE}/leaderboard/friends/add", json={"user_id": "alice", "friend_id": "bob"}
        )
        client.post(
            f"{_BASE}/leaderboard/friends/add",
            json={"user_id": "bob", "friend_id": "alice"},
            headers=_as("bob"),
        )
        client.post(
            f"{_BASE}/leaderboard/friends/add",
            json={"user_id": "carol", "friend_id": "alice"},
            headers=_as("carol"),
        )
        client.post(
            f"{_BASE}/leaderboard/friends/add",
            json={"user_id": "carol", "friend_id": "bob"},
            headers=_as("carol"),
        )
        client.post(
            f"{_BASE}/leaderboard/friends/add",
            json={"user_id": "dave", "friend_id": "bob"},
            headers=_as("dave"),
        )
        c_joined = _create_challenge(client)["challenge_id"]
        c_unjoined = _create_challenge(client)["challenge_id"]
        client.post(f"{_BASE}/challenges/{c_joined}/join", json={"user_id": "alice"})

        removed = gm_module.erase_user_data("alice")
        assert removed > 0
        assert "alice" not in gm_module._progress
        assert "alice" not in gm_module._user_achievements
        assert "alice" not in gm_module._leaderboard
        assert "alice" not in gm_module._friend_requests
        assert "bob" not in gm_module._friend_requests
        assert set(gm_module._friend_requests["carol"]) == {"bob"}
        assert set(gm_module._friend_requests["dave"]) == {"bob"}
        assert "alice" not in gm_module._challenges[c_joined]["participants"]
        assert c_unjoined in gm_module._challenges
        assert gm_module.erase_user_data("alice") == 0
