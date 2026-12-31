# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 22 Community Compat Route Authorisation Tests
"""Per-caller authorisation for the /api/v3/community/* compat routes.

The community surface is large (30 routes). Most mutations already bind to the
bearer-token subject (host, creator, follower, rater, library owner) and the
lifecycle guards (``start``/``end``) check the host. The gap these tests pin is
the group-session chat: sending a message requires participation, but *reading*
the history did not — so a non-participant could read a private session's
messages, each of which carries the sender's account id. These tests interleave
distinct authenticated callers so that a read-side authorisation gap is
observable, and guard the already-correct owner/host bindings against
regression.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.communitycompat as cm_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def app() -> TestClient:
    return TestClient(create_app())


def _as(app: TestClient, user_id: str) -> TestClient:
    c = TestClient(app.app)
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


def _host_session(caller: TestClient) -> str:
    r = caller.post(
        "/api/v3/community/sessions",
        json={
            "host_name": "Host",
            "title": "Private Focus",
            "description": "",
            "mode": "synchronized",
            "protocol": {"goal": "focus"},
            "max_participants": 5,
        },
    )
    assert r.status_code == 200, r.text
    sid: str = r.json()["session"]["session_id"]
    return sid


def _post_chat(caller: TestClient, sid: str, content: str) -> None:
    r = caller.post(
        f"/api/v3/community/sessions/{sid}/chat",
        json={"user_name": "X", "content": content},
    )
    assert r.status_code == 200, r.text


class TestChatReadIsMembershipGated:
    def test_non_participant_cannot_read_chat(self, app: TestClient) -> None:
        alice, ghost = _as(app, "alice"), _as(app, "ghost")
        sid = _host_session(alice)
        _post_chat(alice, sid, "secret plan")
        # Ghost never joined; the read must be refused, not leak the message or
        # the sender's account id.
        r = ghost.get(f"/api/v3/community/sessions/{sid}/chat")
        assert r.status_code == 403

    def test_participant_can_read_chat(self, app: TestClient) -> None:
        alice, bob = _as(app, "alice"), _as(app, "bob")
        sid = _host_session(alice)
        bob.post(
            f"/api/v3/community/sessions/{sid}/join",
            json={"user_name": "Bob"},
        )
        _post_chat(alice, sid, "hello team")
        # Both the host and a joined member may read.
        for member in (alice, bob):
            body = member.get(f"/api/v3/community/sessions/{sid}/chat").json()
            assert [m["content"] for m in body["messages"]] == ["hello team"]

    def test_member_who_left_can_no_longer_read_chat(self, app: TestClient) -> None:
        alice, bob = _as(app, "alice"), _as(app, "bob")
        sid = _host_session(alice)
        bob.post(f"/api/v3/community/sessions/{sid}/join", json={"user_name": "Bob"})
        _post_chat(alice, sid, "members only")
        assert bob.get(f"/api/v3/community/sessions/{sid}/chat").status_code == 200
        bob.post(f"/api/v3/community/sessions/{sid}/leave")
        # Having left, bob loses read access, symmetric with losing send access.
        assert bob.get(f"/api/v3/community/sessions/{sid}/chat").status_code == 403

    def test_read_chat_of_missing_session_is_404(self, app: TestClient) -> None:
        alice = _as(app, "alice")
        assert alice.get("/api/v3/community/sessions/sess_missing/chat").status_code == 404


class TestSessionLifecycleIsHostOnly:
    def test_non_host_cannot_start_or_end(self, app: TestClient) -> None:
        alice, bob = _as(app, "alice"), _as(app, "bob")
        sid = _host_session(alice)
        bob.post(f"/api/v3/community/sessions/{sid}/join", json={"user_name": "Bob"})
        assert bob.post(f"/api/v3/community/sessions/{sid}/start").status_code == 403
        assert bob.post(f"/api/v3/community/sessions/{sid}/end").status_code == 403


class TestLibraryAndProfileAreTokenBound:
    def test_library_path_id_is_ignored_in_favour_of_token(self, app: TestClient) -> None:
        alice, bob = _as(app, "alice"), _as(app, "bob")
        # Alice downloads a protocol bob shared; the library is the caller's own,
        # regardless of the id in the path.
        pid = bob.post(
            "/api/v3/community/marketplace/share",
            json={
                "creator_name": "Bob",
                "name": "Focus 20",
                "description": "A protocol for sustained attention.",
                "goal": "focus",
                "parameters": {"duration": 20},
            },
        ).json()["protocol"]["protocol_id"]
        alice.post(f"/api/v3/community/marketplace/protocol/{pid}/download")
        # Alice asks for "bob"'s library path but receives her own.
        body: dict[str, Any] = alice.get("/api/v3/community/marketplace/library/bob").json()
        assert body["user_id"] == "alice"
        assert [p["protocol_id"] for p in body["protocols"]] == [pid]
        # Bob's own library is untouched by alice's download.
        assert bob.get("/api/v3/community/marketplace/library/alice").json()["protocols"] == []

    def test_profile_update_edits_only_the_token_owner(self, app: TestClient) -> None:
        alice, bob = _as(app, "alice"), _as(app, "bob")
        alice.post("/api/v3/community/profile", json={"display_name": "Alice"})
        bob.post("/api/v3/community/profile", json={"display_name": "Bob"})
        # Bob PUTs against alice's path id; only bob's own profile changes.
        bob.put(
            "/api/v3/community/profile/alice",
            json={"display_name": "Bob Edited"},
        )
        assert alice.get("/api/v3/community/profile/alice").json()["display_name"] == "Alice"
        assert bob.get("/api/v3/community/profile/bob").json()["display_name"] == "Bob Edited"


_CMP = "/api/v3/community/marketplace"


def _compat_share(caller: TestClient, visibility: str) -> str:
    """Share a protocol through the compat route with ``visibility``; return its id."""
    r = caller.post(
        f"{_CMP}/share",
        json={
            "name": "Shared protocol",
            "description": "A protocol for the visibility tests.",
            "goal": "relaxation",
            "parameters": {"beat_hz": 10},
            "visibility": visibility,
        },
    )
    assert r.status_code == 200, r.text
    return str(r.json()["protocol"]["protocol_id"])


@pytest.mark.parametrize("visibility", ["private", "friends"])
def test_compat_hidden_share_is_the_creators_alone(app: TestClient, visibility: str) -> None:
    """Another account cannot list, read, download, like or rate it; the creator can."""
    bob, alice = _as(app, "bob"), _as(app, "alice")
    pid = _compat_share(bob, visibility)
    listed = alice.get(f"{_CMP}/browse").json()["protocols"]
    assert pid not in {p["protocol_id"] for p in listed}
    assert alice.get(f"{_CMP}/protocol/{pid}").status_code == 404
    assert alice.post(f"{_CMP}/protocol/{pid}/download").status_code == 404
    assert alice.post(f"{_CMP}/protocol/{pid}/like").status_code == 404
    assert alice.post(f"{_CMP}/protocol/{pid}/rate", json={"rating": 5}).status_code == 404
    own = bob.get(f"{_CMP}/protocol/{pid}").json()
    assert (own["downloads"], own["likes"], own["rating_count"]) == (0, 0, 0)
    assert own["visibility"] == "private"


@pytest.mark.parametrize("visibility", ["public", "community"])
def test_compat_shared_visibility_is_open_to_every_account(
    app: TestClient, visibility: str
) -> None:
    """Public and community shares are listed and readable by any signed-in account."""
    bob, alice = _as(app, "bob"), _as(app, "alice")
    pid = _compat_share(bob, visibility)
    assert pid in {p["protocol_id"] for p in alice.get(f"{_CMP}/browse").json()["protocols"]}
    assert alice.get(f"{_CMP}/protocol/{pid}").status_code == 200
