# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Gamification Compat Authorisation Tests
"""Two-token authorisation tests for /api/v3/gamification/* compat routes.

The standalone wire carries the target ``user_id`` in the request body, path
or query. Behind the multi-user ``AuthMiddleware`` the authenticated caller is
authoritative: a caller may only read or mutate its own gamification account,
so a client-supplied ``user_id`` naming another account is refused with 403.
These tests hold two real bearer tokens (alice, mallory) and assert that
mallory — naming alice's id — is refused on every per-user route, that a caller
still operates freely on its own account, and that the shared community
surfaces (global leaderboard, challenge objects, static catalogues) stay open.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.gamificationcompat as gm_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

ALICE = "alice-real-id"
MALLORY = "mallory-real-id"
B = "/api/v3/gamification"


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    gm_module._progress.clear()
    gm_module._user_achievements.clear()
    gm_module._challenges.clear()
    gm_module._leaderboard.clear()
    gm_module._friends.clear()


def _h(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


A = _h(ALICE)
M = _h(MALLORY)


# -----------------------------------------------------------------------------
# Guard — the surface is behind the middleware
# -----------------------------------------------------------------------------


class TestGuard:
    def test_no_token_progress_401(self, client: TestClient) -> None:
        assert client.get(f"{B}/progress/{ALICE}").status_code == 401

    def test_no_token_xp_add_401(self, client: TestClient) -> None:
        r = client.post(f"{B}/xp/add", json={"user_id": ALICE, "amount": 1})
        assert r.status_code == 401


# -----------------------------------------------------------------------------
# Body-carried user_id — foreign caller refused, owner permitted
# -----------------------------------------------------------------------------


class TestBodyIdentityBinding:
    def test_xp_add_foreign_403(self, client: TestClient) -> None:
        r = client.post(f"{B}/xp/add", json={"user_id": ALICE, "amount": 999999}, headers=M)
        assert r.status_code == 403
        # alice's account is untouched (no record minted by the refused write)
        assert ALICE not in gm_module._progress

    def test_xp_add_own_200(self, client: TestClient) -> None:
        r = client.post(f"{B}/xp/add", json={"user_id": MALLORY, "amount": 50}, headers=M)
        assert r.status_code == 200
        assert r.json()["total_xp"] == 50

    def test_coins_add_foreign_403(self, client: TestClient) -> None:
        r = client.post(f"{B}/coins/add", json={"user_id": ALICE, "amount": 5000}, headers=M)
        assert r.status_code == 403

    def test_achievements_check_foreign_403(self, client: TestClient) -> None:
        r = client.post(
            f"{B}/achievements/check",
            json={"user_id": ALICE, "stats": {"sessions": 100}},
            headers=M,
        )
        assert r.status_code == 403

    def test_skill_unlock_foreign_403(self, client: TestClient) -> None:
        r = client.post(
            f"{B}/skill-trees/unlock", json={"user_id": ALICE, "node_id": "focus_root"}, headers=M
        )
        assert r.status_code == 403

    def test_leaderboard_update_spoof_foreign_403(self, client: TestClient) -> None:
        r = client.post(
            f"{B}/leaderboard/update",
            json={"user_id": ALICE, "username": "HACKED", "score": 0},
            headers=M,
        )
        assert r.status_code == 403
        assert ALICE not in gm_module._leaderboard

    def test_leaderboard_update_own_200(self, client: TestClient) -> None:
        r = client.post(
            f"{B}/leaderboard/update",
            json={"user_id": MALLORY, "username": "Mallory", "score": 10},
            headers=M,
        )
        assert r.status_code == 200

    def test_add_friend_foreign_actor_403(self, client: TestClient) -> None:
        # mallory tries to add a friend edge *on alice's account*
        r = client.post(
            f"{B}/leaderboard/friends/add",
            json={"user_id": ALICE, "friend_id": MALLORY},
            headers=M,
        )
        assert r.status_code == 403
        assert ALICE not in gm_module._friends

    def test_add_friend_own_actor_200(self, client: TestClient) -> None:
        # mallory may befriend anyone *as herself* (friend_id is the target)
        r = client.post(
            f"{B}/leaderboard/friends/add",
            json={"user_id": MALLORY, "friend_id": ALICE},
            headers=M,
        )
        assert r.status_code == 200

    def test_purchase_foreign_403(self, client: TestClient) -> None:
        r = client.post(
            f"{B}/rewards/purchase",
            json={"user_id": ALICE, "unlock_id": "theme_aurora", "user_coins": 99999},
            headers=M,
        )
        assert r.status_code == 403

    def test_redeem_foreign_403(self, client: TestClient) -> None:
        r = client.post(
            f"{B}/rewards/redeem",
            json={"user_id": ALICE, "reward_id": "partner_oura_50", "user_coins": 99999},
            headers=M,
        )
        assert r.status_code == 403


# -----------------------------------------------------------------------------
# Path-carried user_id — foreign caller refused, owner permitted
# -----------------------------------------------------------------------------


class TestPathIdentityBinding:
    def test_streak_update_foreign_403(self, client: TestClient) -> None:
        assert client.post(f"{B}/streak/update/{ALICE}", headers=M).status_code == 403

    def test_streak_update_own_200(self, client: TestClient) -> None:
        assert client.post(f"{B}/streak/update/{MALLORY}", headers=M).status_code == 200

    def test_progress_foreign_403(self, client: TestClient) -> None:
        assert client.get(f"{B}/progress/{ALICE}", headers=M).status_code == 403

    def test_progress_own_200(self, client: TestClient) -> None:
        r = client.get(f"{B}/progress/{MALLORY}", headers=M)
        assert r.status_code == 200
        assert r.json()["user_id"] == MALLORY

    def test_achievements_user_foreign_403(self, client: TestClient) -> None:
        assert client.get(f"{B}/achievements/user/{ALICE}", headers=M).status_code == 403

    def test_friend_leaderboard_foreign_403(self, client: TestClient) -> None:
        assert client.get(f"{B}/leaderboard/friends/{ALICE}", headers=M).status_code == 403

    def test_friend_leaderboard_own_200(self, client: TestClient) -> None:
        assert client.get(f"{B}/leaderboard/friends/{MALLORY}", headers=M).status_code == 200

    def test_summary_foreign_403(self, client: TestClient) -> None:
        assert client.get(f"{B}/summary/{ALICE}", headers=M).status_code == 403

    def test_summary_own_200(self, client: TestClient) -> None:
        assert client.get(f"{B}/summary/{MALLORY}", headers=M).status_code == 200


# -----------------------------------------------------------------------------
# Optional query user_id — foreign refused, own permitted, omitted generic
# -----------------------------------------------------------------------------


class TestQueryIdentityBinding:
    def test_skill_tree_foreign_query_403(self, client: TestClient) -> None:
        r = client.get(f"{B}/skill-trees/focus", params={"user_id": ALICE}, headers=M)
        assert r.status_code == 403

    def test_skill_tree_own_query_200(self, client: TestClient) -> None:
        r = client.get(f"{B}/skill-trees/focus", params={"user_id": MALLORY}, headers=M)
        assert r.status_code == 200

    def test_skill_tree_no_query_200(self, client: TestClient) -> None:
        r = client.get(f"{B}/skill-trees/focus", headers=M)
        assert r.status_code == 200

    def test_unlockables_foreign_query_403(self, client: TestClient) -> None:
        r = client.get(f"{B}/rewards/unlockables", params={"user_id": ALICE}, headers=M)
        assert r.status_code == 403

    def test_unlockables_own_query_200(self, client: TestClient) -> None:
        r = client.get(f"{B}/rewards/unlockables", params={"user_id": MALLORY}, headers=M)
        assert r.status_code == 200

    def test_global_leaderboard_foreign_query_403(self, client: TestClient) -> None:
        r = client.get(f"{B}/leaderboard/global", params={"user_id": ALICE}, headers=M)
        assert r.status_code == 403

    def test_global_leaderboard_own_query_200(self, client: TestClient) -> None:
        r = client.get(f"{B}/leaderboard/global", params={"user_id": MALLORY}, headers=M)
        assert r.status_code == 200

    def test_global_leaderboard_no_query_200(self, client: TestClient) -> None:
        assert client.get(f"{B}/leaderboard/global", headers=M).status_code == 200


# -----------------------------------------------------------------------------
# Challenges — the object is shared; joining / progressing is bound to caller
# -----------------------------------------------------------------------------


class TestChallengeParticipationBinding:
    def _make(self, client: TestClient) -> str:
        cid = client.post(f"{B}/challenges/create", json={"template_index": 0}, headers=A).json()[
            "challenge_id"
        ]
        return str(cid)

    def test_join_as_foreign_403(self, client: TestClient) -> None:
        cid = self._make(client)
        r = client.post(f"{B}/challenges/{cid}/join", json={"user_id": ALICE}, headers=M)
        assert r.status_code == 403
        assert ALICE not in gm_module._challenges[cid]["participants"]

    def test_join_as_self_200(self, client: TestClient) -> None:
        cid = self._make(client)
        r = client.post(f"{B}/challenges/{cid}/join", json={"user_id": MALLORY}, headers=M)
        assert r.status_code == 200

    def test_progress_as_foreign_403(self, client: TestClient) -> None:
        cid = self._make(client)
        client.post(f"{B}/challenges/{cid}/join", json={"user_id": ALICE}, headers=A)
        r = client.post(
            f"{B}/challenges/{cid}/progress",
            json={"user_id": ALICE, "progress_data": {"sessions": 1}},
            headers=M,
        )
        assert r.status_code == 403

    def test_get_challenge_shared(self, client: TestClient) -> None:
        # The challenge object is a shared community primitive: any caller reads it.
        cid = self._make(client)
        assert client.get(f"{B}/challenges/{cid}", headers=M).status_code == 200

    def test_list_challenges_shared(self, client: TestClient) -> None:
        self._make(client)
        assert client.get(f"{B}/challenges", headers=M).status_code == 200


# -----------------------------------------------------------------------------
# Shared / static surfaces stay open to any authenticated caller
# -----------------------------------------------------------------------------


class TestSharedSurfacesOpen:
    @pytest.mark.parametrize(
        "path",
        [
            "/status",
            "/levels",
            "/achievements",
            "/achievements/categories",
            "/achievements/rarities",
            "/skill-trees",
            "/challenges/templates",
            "/rewards/partners",
        ],
    )
    def test_static_open(self, client: TestClient, path: str) -> None:
        assert client.get(f"{B}{path}", headers=M).status_code == 200

    def test_global_leaderboard_shared_read(self, client: TestClient) -> None:
        # A caller may read the public global board (no user_id filter).
        client.post(
            f"{B}/leaderboard/update",
            json={"user_id": ALICE, "username": "Alice", "score": 500},
            headers=A,
        )
        body = client.get(f"{B}/leaderboard/global", headers=M).json()
        assert body["total"] == 1
        assert body["entries"][0]["user_id"] == ALICE
