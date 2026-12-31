# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Gamification compatibility authorisation tests
"""Authorisation of the ``/api/v3/gamification/*`` compatibility routes.

The wire carries the target ``user_id`` in the body, path or query, but the authenticated
caller is authoritative. Two real bearer tokens (alice, mallory) and an operator show that:

- XP, coins, streak days and achievements are operator adjustments — no account, not even
  the account named, may make them;
- every other per-user route acts only on the caller's own account (403 otherwise);
- challenges are created by operators only, and joining or progressing binds to the caller;
- shared surfaces (catalogues, the global leaderboard, challenge views) stay readable but
  expose no other account's identifier.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.gamificationcompat as gm_module
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app

ALICE = "alice-real-id"
MALLORY = "mallory-real-id"
OPERATOR = "ops-real-id"
B = "/api/v3/gamification"


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return an unauthenticated client; each request carries its own token."""
    return TestClient(create_app())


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


def _h(user_id: str) -> dict[str, str]:
    """Return the Authorization header of a caller signed in as ``user_id``."""
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


A = _h(ALICE)
M = _h(MALLORY)
OPS = _h(OPERATOR)


class TestGuard:
    """The surface is behind the authentication middleware."""

    def test_no_token_is_401(self, client: TestClient) -> None:
        """Anonymous reads and writes are 401."""
        assert client.get(f"{B}/progress/{ALICE}").status_code == 401
        assert client.post(f"{B}/xp/add", json={"user_id": ALICE, "amount": 1}).status_code == 401

    def test_platform_status_requires_an_operator(self, client: TestClient) -> None:
        """Only an operator sees process totals, even when the leaderboard is empty."""
        status = f"{B}/status"
        assert client.get(status).status_code == 401
        assert client.get(status, headers=A).status_code == 403
        for user, headers in ((ALICE, A), (MALLORY, M)):
            assert client.get(f"{B}/progress/{user}", headers=headers).is_success
        listed = client.post(
            f"{B}/leaderboard/update", json={"user_id": ALICE, "username": "Alice"}, headers=A
        )
        assert listed.is_success
        assert client.post(
            f"{B}/challenges/create", json={"template_index": 0}, headers=OPS
        ).is_success
        for headers in (A, M):
            refused = client.get(status, headers=headers)
            assert refused.status_code == 403
            assert refused.json() == {"detail": "Operator role required"}
        assert client.get(status, headers=OPS).json() == {
            "status": "operational",
            "phase": 33,
            "module": "gamification_system",
            "active_users": 2,
            "active_challenges": 1,
            "leaderboard_size": 1,
        }


class TestOperatorAdjustments:
    """Awards are operator actions, never the recipient's or another account's."""

    @pytest.mark.parametrize(
        ("path", "body"),
        [
            ("/xp/add", {"user_id": MALLORY, "amount": 50}),
            ("/coins/add", {"user_id": MALLORY, "amount": 5000}),
            ("/achievements/check", {"user_id": MALLORY, "stats": {"sessions": 100}}),
            (f"/streak/update/{MALLORY}", None),
            ("/xp/add", {"user_id": ALICE, "amount": 999_999}),
            ("/coins/add", {"user_id": ALICE, "amount": 5000}),
            ("/achievements/check", {"user_id": ALICE, "stats": {"sessions": 100}}),
            (f"/streak/update/{ALICE}", None),
        ],
    )
    def test_accounts_are_refused(self, client: TestClient, path: str, body: object) -> None:
        """Mallory is refused for her own and for alice's account, and nothing is written."""
        response = client.post(f"{B}{path}", json=body, headers=M)
        assert response.status_code == 403
        assert gm_module._progress == {}
        assert gm_module._user_achievements == {}

    def test_operator_adjusts_any_account(self, client: TestClient) -> None:
        """The operator adjusts a named account."""
        response = client.post(f"{B}/xp/add", json={"user_id": ALICE, "amount": 50}, headers=OPS)
        assert response.status_code == 200
        assert gm_module._progress[ALICE]["total_xp"] == 50
        assert client.post(f"{B}/streak/update/{ALICE}", headers=OPS).status_code == 200


class TestBodyIdentityBinding:
    """Body-carried ``user_id`` must be the caller's own."""

    @pytest.mark.parametrize(
        ("path", "body"),
        [
            ("/skill-trees/unlock", {"user_id": ALICE, "node_id": "focus_root"}),
            ("/leaderboard/update", {"user_id": ALICE, "username": "Hacked"}),
            ("/leaderboard/friends/add", {"user_id": ALICE, "friend_id": MALLORY}),
            ("/rewards/purchase", {"user_id": ALICE, "unlock_id": "theme_aurora"}),
            ("/rewards/redeem", {"user_id": ALICE, "reward_id": "anything"}),
        ],
    )
    def test_foreign_account_is_403(self, client: TestClient, path: str, body: object) -> None:
        """Naming alice's account as mallory is 403 and leaves alice untouched."""
        response = client.post(f"{B}{path}", json=body, headers=M)
        assert response.status_code == 403
        assert response.json()["detail"] == "Forbidden"
        assert ALICE not in gm_module._progress
        assert ALICE not in gm_module._leaderboard
        assert ALICE not in gm_module._friend_requests

    def test_own_account_is_allowed(self, client: TestClient) -> None:
        """Mallory acts on her own account."""
        board = client.post(
            f"{B}/leaderboard/update", json={"user_id": MALLORY, "username": "Mallory"}, headers=M
        )
        assert board.status_code == 200
        friend = client.post(
            f"{B}/leaderboard/friends/add", json={"user_id": MALLORY, "friend_id": ALICE}, headers=M
        )
        assert friend.json()["status"] == "requested"
        assert MALLORY not in gm_module._friend_requests.get(ALICE, set())


class TestPathIdentityBinding:
    """Path-carried ``user_id`` must be the caller's own."""

    @pytest.mark.parametrize(
        "path", ["/progress/{}", "/achievements/user/{}", "/leaderboard/friends/{}", "/summary/{}"]
    )
    def test_foreign_403_own_200(self, client: TestClient, path: str) -> None:
        """Alice's path is 403 for mallory; mallory's own path is 200."""
        assert client.get(f"{B}{path.format(ALICE)}", headers=M).status_code == 403
        assert client.get(f"{B}{path.format(MALLORY)}", headers=M).status_code == 200


class TestQueryIdentityBinding:
    """An optional query ``user_id`` must be the caller's own; omitting it is allowed."""

    @pytest.mark.parametrize(
        "path", ["/skill-trees/focus", "/rewards/unlockables", "/leaderboard/global"]
    )
    def test_query_binding(self, client: TestClient, path: str) -> None:
        """A foreign query id is 403; the caller's own id and no id are 200."""
        assert client.get(f"{B}{path}", params={"user_id": ALICE}, headers=M).status_code == 403
        assert client.get(f"{B}{path}", params={"user_id": MALLORY}, headers=M).status_code == 200
        assert client.get(f"{B}{path}", headers=M).status_code == 200


class TestChallengeBinding:
    """Challenge creation is operator-only; participation binds to the caller."""

    def _make(self, client: TestClient) -> str:
        """Create a challenge as the operator and return its identifier."""
        response = client.post(f"{B}/challenges/create", json={"template_index": 0}, headers=OPS)
        return str(response.json()["challenge_id"])

    def test_accounts_cannot_create(self, client: TestClient) -> None:
        """An account creating a challenge is 403 and nothing is stored."""
        response = client.post(f"{B}/challenges/create", json={"template_index": 0}, headers=A)
        assert response.status_code == 403
        assert gm_module._challenges == {}

    def test_join_and_progress_bind_to_caller(self, client: TestClient) -> None:
        """Joining or progressing as another account is 403; joining as oneself is 200."""
        cid = self._make(client)
        foreign = client.post(f"{B}/challenges/{cid}/join", json={"user_id": ALICE}, headers=M)
        assert foreign.status_code == 403
        assert ALICE not in gm_module._challenges[cid]["participants"]
        assert (
            client.post(
                f"{B}/challenges/{cid}/join", json={"user_id": MALLORY}, headers=M
            ).status_code
            == 200
        )
        client.post(f"{B}/challenges/{cid}/join", json={"user_id": ALICE}, headers=A)
        progress = client.post(
            f"{B}/challenges/{cid}/progress",
            json={"user_id": ALICE, "progress_data": {"sessions": 1}},
            headers=M,
        )
        assert progress.status_code == 403

    def test_views_are_shared_without_participant_ids(self, client: TestClient) -> None:
        """Any caller reads a challenge and the list; neither names other participants."""
        cid = self._make(client)
        client.post(f"{B}/challenges/{cid}/join", json={"user_id": ALICE}, headers=A)
        view = client.get(f"{B}/challenges/{cid}", headers=M)
        listed = client.get(f"{B}/challenges", headers=M)
        assert view.status_code == listed.status_code == 200
        assert ALICE not in view.text
        assert ALICE not in listed.text


class TestSharedSurfaces:
    """Static catalogues and the global leaderboard stay readable."""

    @pytest.mark.parametrize(
        "path",
        [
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
        """Any authenticated caller reads the catalogue."""
        assert client.get(f"{B}{path}", headers=M).status_code == 200

    def test_global_leaderboard_hides_account_ids(self, client: TestClient) -> None:
        """Mallory sees alice's display name and score, never alice's account identifier."""
        client.post(
            f"{B}/leaderboard/update", json={"user_id": ALICE, "username": "Alice"}, headers=A
        )
        response = client.get(f"{B}/leaderboard/global", headers=M)
        body = response.json()
        assert body["total"] == 1
        assert body["entries"][0]["username"] == "Alice"
        assert body["entries"][0]["is_you"] is False
        assert ALICE not in response.text
