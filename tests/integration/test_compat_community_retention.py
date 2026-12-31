# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Community retention through authenticated HTTP requests
"""Check both sides of community relationships, room state and vote totals."""

from __future__ import annotations

import json
from contextlib import ExitStack

from fastapi.testclient import TestClient

from tests.integration.retention_accounts import LARGE, accounts

_CLOUD = "/api/v3/cloud"
_COMMUNITY = "/api/v3/community"
_MARKET = f"{_COMMUNITY}/marketplace"
_PROTOCOL = {
    "name": "Practice",
    "description": "Regular practice",
    "goal": "focus",
    "parameters": {},
}
_SESSION = {"title": "Group", "protocol": {}}
_CHALLENGE = {
    "title": "Practice",
    "goal_value": 3,
    "challenge_type": "individual",
    "duration_days": 3,
}


def test_cloud_backups_are_per_account_in_oldest_to_newest_order(client: TestClient) -> None:
    """Valid backups displace only the same owner's oldest snapshot."""
    with accounts(client) as (alice, bob):
        for caller in alice, bob:
            caller.post(f"{_CLOUD}/login", {})
        create = f"{_CLOUD}/backup"
        bob.post(create, {"session_id": "peer", "session_data": {}})
        for n in range(17):
            alice.post(create, {"session_id": str(n), "session_data": {"n": n}})
        alice.post(create, {"session_id": "large", "session_data": {"text": LARGE}}, status=422)
        assert [b["session_data"]["n"] for b in alice.get(f"{_CLOUD}/backups")["backups"]] == list(
            range(1, 17)
        )
        assert bob.get(f"{_CLOUD}/backups")["backups"][0]["session_id"] == "peer"


def test_cloud_limits_protocols_by_author_and_votes_by_rater(client: TestClient) -> None:
    """A departed protocol takes its ratings, a departed rating leaves its protocol."""
    share = f"{_CLOUD}/protocols/share"
    rate = f"{_CLOUD}/protocols/rate"
    with accounts(client) as (alice, bob):
        for caller in alice, bob:
            caller.post(f"{_CLOUD}/login", {})
        peer = bob.post(share, _PROTOCOL)["protocol_id"]
        alice.post(rate, {"protocol_id": peer, "rating": 1})
        ids = [alice.post(share, _PROTOCOL)["protocol_id"] for _ in range(16)]
        for pid in ids:
            alice.post(rate, {"protocol_id": pid, "rating": 4})
        vote = bob.post(rate, {"protocol_id": peer, "rating": 5})
        assert vote["rating_count"] == 1
        assert vote["average_rating"] == 5
        alice.post(share, {**_PROTOCOL, "tags": [LARGE]}, status=422)
        old = {"protocol_id": ids[0], "rating": 2}
        assert bob.post(rate, old)["rating_count"] == 2
        alice.post(share, _PROTOCOL)
        bob.post(rate, old, status=404)
        assert bob.post(rate, {"protocol_id": ids[1], "rating": 2})["average_rating"] == 3


def test_library_likes_and_average_lose_only_the_retired_contribution(client: TestClient) -> None:
    """Contribution windows cross authors. The creator's window crosses readers."""
    share = f"{_MARKET}/share"
    protocol = f"{_MARKET}/protocol"
    with accounts(client) as (alice, bob):
        alice.post(f"{_COMMUNITY}/profile", {"display_name": "Astrid"})
        peer = bob.post(share, _PROTOCOL)["protocol"]["protocol_id"]
        bob.post(f"{protocol}/{peer}/rate", {"rating": 3})
        ids = [alice.post(share, _PROTOCOL)["protocol"]["protocol_id"] for _ in range(16)]
        # Repeating the first like must leave its original position unchanged.
        for pid in [peer, ids[0], peer, *ids[1:]]:
            alice.post(f"{protocol}/{pid}/like")
        for pid in [peer, *ids]:
            alice.post(f"{protocol}/{pid}/download")
            alice.post(f"{protocol}/{pid}/rate", {"rating": 5})
        remaining = bob.get(f"{protocol}/{peer}")
        assert remaining["downloads"] == remaining["likes"] == 0
        assert remaining["rating_count"] == 1
        assert remaining["rating"] == 3
        library = f"{_MARKET}/library"
        assert [
            p["protocol_id"] for p in alice.get(f"{library}/{alice.user_id}")["protocols"]
        ] == ids
        bob.post(f"{protocol}/{ids[0]}/download")
        alice.post(share, {**_PROTOCOL, "parameters": {"text": LARGE}}, status=422)
        assert bob.get(f"{library}/{bob.user_id}")["count"] == 1
        alice.post(share, _PROTOCOL)
        bob.get(f"{protocol}/{ids[0]}", status=404)
        assert bob.get(f"{library}/{bob.user_id}")["count"] == 0
        assert alice.get(f"{_COMMUNITY}/profile/{alice.user_id}")["protocols_shared"] == 16


def test_following_and_friend_requests_expire_on_the_sender_side(client: TestClient) -> None:
    """An old follow disappears from both profiles. A friendship needs two live requests."""
    profile = f"{_COMMUNITY}/profile"
    add = "/api/v3/gamification/leaderboard/friends/add"
    with ExitStack() as stack:
        alice, bob = stack.enter_context(accounts(client))
        peers = [bob]
        for _ in range(8):
            peers.extend(stack.enter_context(accounts(client)))
        for peer in peers:
            peer.post(profile, {"display_name": "Listener"})
            alice.post(f"{profile}/{alice.user_id}/follow/{peer.user_id}")
            alice.post(add, {"user_id": alice.user_id, "friend_id": peer.user_id})
        alice.post(add, {"user_id": alice.user_id, "friend_id": LARGE}, status=422)
        assert alice.get(f"{profile}/{alice.user_id}")["following"] == 16
        assert bob.get(f"{profile}/{bob.user_id}")["followers"] == 0
        assert peers[1].get(f"{profile}/{peers[1].user_id}")["followers"] == 1
        for peer, result in ((bob, "requested"), (peers[1], "friends")):
            request = {"user_id": peer.user_id, "friend_id": alice.user_id}
            assert peer.post(add, request)["status"] == result


def test_community_sessions_and_guest_memberships_have_separate_limits(client: TestClient) -> None:
    """A host keeps its own room when an old guest membership expires."""
    rooms = f"{_COMMUNITY}/sessions"
    with accounts(client) as (alice, bob), accounts(client) as (carol, _):
        first = bob.post(rooms, _SESSION)["session"]["session_id"]
        repeat = bob.post(f"{rooms}/{first}/join", {})
        assert repeat["session"]["participant_count"] == 1
        alice.post(f"{rooms}/{first}/join", {})
        ids = [carol.post(rooms, _SESSION)["session"]["session_id"] for _ in range(16)]
        for sid in ids:
            alice.post(f"{rooms}/{sid}/join", {})
        assert bob.get(f"{rooms}/{first}")["participant_count"] == 1
        alice.get(f"{rooms}/{first}/chat", status=403)
        alice.post(f"{rooms}/{ids[0]}/chat", {"content": "Hi"})
        carol.post(rooms, {**_SESSION, "protocol": {"data": LARGE}}, status=422)
        assert carol.get(f"{rooms}/{ids[0]}/chat")["messages"][0]["content"] == "Hi"
        carol.post(rooms, _SESSION)
        alice.get(f"{rooms}/{ids[0]}", status=404)
        assert alice.get(f"{rooms}/{ids[1]}")["participant_count"] == 2


def test_full_session_keeps_prior_memberships_after_a_refused_join(client: TestClient) -> None:
    """Joining a large session must check the merged roster before releasing a guest slot."""
    path = f"{_COMMUNITY}/sessions"
    with accounts(client) as (alice, bob), accounts(client) as (carol, _):
        visited = [carol.post(path, _SESSION)["session"]["session_id"] for _ in range(16)]
        for sid in visited:
            bob.post(f"{path}/{sid}/join", {})
        sample = {**_SESSION, "protocol": {"notes": ""}}
        public = alice.post(path, sample)["session"]
        assert public.pop("participant_count") == 1
        public["participants"] = {alice.user_id: public["host_name"]}
        available = 65536 - len(json.dumps(public, ensure_ascii=False).encode())
        full = {**sample, "protocol": {"notes": "x" * available}}
        session_id = alice.post(path, full)["session"]["session_id"]
        bob.post(f"{path}/{session_id}/join", {}, status=422)
        assert alice.get(f"{path}/{session_id}")["participant_count"] == 1
        assert carol.get(f"{path}/{visited[0]}")["participant_count"] == 2
        bob.post(f"{path}/{visited[0]}/chat", {"content": "Still here"})


def test_challenges_retire_enrolments_and_allow_progress_to_refresh_one(client: TestClient) -> None:
    """Rewriting progress protects that enrolment, independently of the creator."""
    challenges = f"{_COMMUNITY}/challenges"
    with accounts(client) as (alice, bob):
        peer = bob.post(challenges, _CHALLENGE)["challenge"]["challenge_id"]
        ids = [alice.post(challenges, _CHALLENGE)["challenge"]["challenge_id"] for _ in range(16)]
        for cid in [peer, *ids[:-1]]:
            bob.post(f"{challenges}/{cid}/join")
        bob.post(f"{challenges}/{peer}/progress", {"progress": 2})
        bob.post(f"{challenges}/{ids[-1]}/join")
        assert bob.get(f"{challenges}/{peer}")["your_progress"] == 2
        assert not bob.get(f"{challenges}/{ids[0]}")["joined"]
        alice.post(challenges, {**_CHALLENGE, "rewards": [LARGE]}, status=422)
        for _ in range(2):
            alice.post(challenges, _CHALLENGE)
        bob.get(f"{challenges}/{ids[1]}", status=404)
        assert bob.get(f"{challenges}/user/{bob.user_id}")["count"] == 15
