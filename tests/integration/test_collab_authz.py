# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Collaboration Route Authorisation Tests
"""Cross-user authorisation for the native /api/v1/collab/* (ORM-backed) surface.

Before this suite the routes drove the collaboration workspace by channel/message id
with no caller identity: any authenticated user could read a private channel's
history and member roster, rewrite or delete another member's message, pin,
retopic or archive a channel they never joined, and enumerate every user's
presence. These tests drive an owner (alice) and an outsider (mallory) — each with
their own bearer token — over both a private and a public channel and confirm the
outsider is refused on the private channel exactly as if the id were unknown
(404, no existence leak), may read but not tamper with the public channel (403 for
a role they lack), and that presence is scoped to users who share a channel.

The suite runs against an isolated in-memory database (a dependency override) so
its data neither sees nor pollutes the rest of the session-scoped test DB, and a
table reset between tests keeps every case deterministic.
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


def _as(user_id: str) -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _channel(owner: TestClient, *, name: str, channel_type: str, topic: str = "") -> dict[str, Any]:
    r = owner.post(
        "/api/v1/collab/channels",
        json={"name": name, "channel_type": channel_type, "topic": topic},
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _send(owner: TestClient, channel_id: str, content: str) -> dict[str, Any]:
    r = owner.post(
        "/api/v1/collab/messages",
        json={"channel_id": channel_id, "content": content},
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


class TestPrivateChannelIsConfidential:
    """A private channel and its messages are invisible to a non-member (404)."""

    def test_outsider_cannot_read_channel(self) -> None:
        alice, mallory = _as("alice"), _as("mallory")
        cid = _channel(alice, name="p", channel_type="private", topic="secret")["channel_id"]
        assert mallory.get(f"/api/v1/collab/channels/{cid}").status_code == 404
        assert alice.get(f"/api/v1/collab/channels/{cid}").status_code == 200

    def test_outsider_sees_no_messages_or_search_hits(self) -> None:
        alice, mallory = _as("alice"), _as("mallory")
        cid = _channel(alice, name="p", channel_type="private")["channel_id"]
        _send(alice, cid, "confidential-token-xyz")
        assert mallory.get(f"/api/v1/collab/channels/{cid}/messages").json()["messages"] == []
        r = mallory.get("/api/v1/collab/search", params={"query": "confidential-token-xyz"})
        assert r.json()["results"] == []
        # the owner still finds it
        assert alice.get(
            "/api/v1/collab/search", params={"query": "confidential-token-xyz"}
        ).json()["results"]

    def test_outsider_cannot_mutate_anything(self) -> None:
        alice, mallory = _as("alice"), _as("mallory")
        cid = _channel(alice, name="p", channel_type="private", topic="orig")["channel_id"]
        mid = _send(alice, cid, "orig msg")["message_id"]
        assert (
            mallory.patch(f"/api/v1/collab/messages/{mid}", json={"content": "x"}).status_code
            == 404
        )
        assert mallory.delete(f"/api/v1/collab/messages/{mid}").status_code == 404
        assert mallory.post(f"/api/v1/collab/messages/{mid}/pin").status_code == 404
        assert mallory.post(f"/api/v1/collab/messages/{mid}/unpin").status_code == 404
        assert (
            mallory.patch(f"/api/v1/collab/channels/{cid}/topic", params={"topic": "x"}).status_code
            == 404
        )
        assert mallory.post(f"/api/v1/collab/channels/{cid}/archive").status_code == 404
        assert mallory.post(f"/api/v1/collab/channels/{cid}/typing").status_code == 404
        assert (
            mallory.post(
                f"/api/v1/collab/messages/{mid}/reactions", json={"emoji": "x"}
            ).status_code
            == 404
        )
        # the owner's channel and message are untouched
        ch = alice.get(f"/api/v1/collab/channels/{cid}").json()
        assert ch["topic"] == "orig" and ch["archived"] is False
        assert [
            m["content"]
            for m in alice.get(f"/api/v1/collab/channels/{cid}/messages").json()["messages"]
        ] == ["orig msg"]

    def test_outsider_typing_read_is_empty(self) -> None:
        alice, mallory = _as("alice"), _as("mallory")
        cid = _channel(alice, name="p", channel_type="private")["channel_id"]
        alice.post(f"/api/v1/collab/channels/{cid}/typing")
        assert mallory.get(f"/api/v1/collab/channels/{cid}/typing").json()["users"] == []
        assert len(alice.get(f"/api/v1/collab/channels/{cid}/typing").json()["users"]) == 1

    def test_listing_is_member_scoped(self) -> None:
        # GET /channels lists only channels the caller is a MEMBER of — a public
        # channel stays readable by id but does not appear until the caller joins,
        # and a foreign private channel never appears.
        alice, mallory = _as("alice"), _as("mallory")
        private = _channel(alice, name="p", channel_type="private")["channel_id"]
        public = _channel(alice, name="pub", channel_type="public")["channel_id"]
        mine = [c["channel_id"] for c in alice.get("/api/v1/collab/channels").json()["channels"]]
        assert private in mine and public in mine
        assert mallory.get("/api/v1/collab/channels").json()["channels"] == []
        mallory.post(f"/api/v1/collab/channels/{public}/join")
        theirs = [
            c["channel_id"] for c in mallory.get("/api/v1/collab/channels").json()["channels"]
        ]
        assert theirs == [public]


class TestPublicChannelIsOpenButRoleGated:
    """A public channel is readable by all, but mutations need the right role."""

    def test_outsider_may_read(self) -> None:
        alice, mallory = _as("alice"), _as("mallory")
        cid = _channel(alice, name="pub", channel_type="public")["channel_id"]
        _send(alice, cid, "hello all")
        assert mallory.get(f"/api/v1/collab/channels/{cid}").status_code == 200
        assert [
            m["content"]
            for m in mallory.get(f"/api/v1/collab/channels/{cid}/messages").json()["messages"]
        ] == ["hello all"]

    def test_outsider_cannot_tamper_or_post_without_joining(self) -> None:
        alice, mallory = _as("alice"), _as("mallory")
        cid = _channel(alice, name="pub", channel_type="public")["channel_id"]
        mid = _send(alice, cid, "alice msg")["message_id"]
        refusals = (
            (
                mallory.patch(f"/api/v1/collab/messages/{mid}", json={"content": "x"}),
                "Only the message author can edit it",
            ),
            (
                mallory.delete(f"/api/v1/collab/messages/{mid}"),
                "Only the message author can delete it",
            ),
            (
                mallory.post(f"/api/v1/collab/messages/{mid}/pin"),
                "Only a channel member can pin messages",
            ),
            (
                mallory.post(f"/api/v1/collab/channels/{cid}/archive"),
                "Only the channel creator can archive it",
            ),
        )
        for response, detail in refusals:
            assert (response.status_code, response.json()) == (403, {"detail": detail})
        assert (
            mallory.patch(f"/api/v1/collab/channels/{cid}/topic", params={"topic": "x"}).status_code
            == 403
        )
        assert (
            mallory.post(
                "/api/v1/collab/messages", json={"channel_id": cid, "content": "hi"}
            ).status_code
            == 403
        )

    def test_member_acts_normally_after_joining(self) -> None:
        alice, mallory = _as("alice"), _as("mallory")
        cid = _channel(alice, name="pub", channel_type="public")["channel_id"]
        assert mallory.post(f"/api/v1/collab/channels/{cid}/join").status_code == 200
        own = _send(mallory, cid, "mallory msg")
        assert (
            mallory.patch(
                f"/api/v1/collab/messages/{own['message_id']}", json={"content": "edited"}
            ).json()["content"]
            == "edited"
        )
        assert (
            mallory.post(f"/api/v1/collab/messages/{own['message_id']}/pin").json()["pinned"]
            is True
        )
        assert (
            mallory.post(f"/api/v1/collab/messages/{own['message_id']}/unpin").json()["pinned"]
            is False
        )
        assert (
            mallory.patch(f"/api/v1/collab/channels/{cid}/topic", params={"topic": "t"}).status_code
            == 200
        )
        # but only the creator may archive, even for a member
        assert mallory.post(f"/api/v1/collab/channels/{cid}/archive").status_code == 403
        assert alice.post(f"/api/v1/collab/channels/{cid}/archive").json()["archived"] is True


class TestMemberHappyPath:
    """A member exercises every mutation successfully — the routes still work."""

    def test_reaction_delete_and_typing_round_trip(self) -> None:
        alice = _as("alice")
        cid = _channel(alice, name="pub", channel_type="public")["channel_id"]
        mid = _send(alice, cid, "own msg")["message_id"]
        assert alice.post(f"/api/v1/collab/messages/{mid}/reactions", json={"emoji": "👍"}).json()[
            "reactions"
        ]["👍"] == ["alice"]
        assert (
            alice.request(
                "DELETE",
                f"/api/v1/collab/messages/{mid}/reactions",
                params={"emoji": "👍"},
            ).status_code
            == 200
        )
        assert alice.post(f"/api/v1/collab/channels/{cid}/typing").status_code == 200
        assert alice.request("DELETE", f"/api/v1/collab/channels/{cid}/typing").json() == {
            "cleared": True
        }
        assert alice.delete(f"/api/v1/collab/messages/{mid}").json() == {"deleted": True}

    def test_join_missing_channel_is_404_and_leave_works(self) -> None:
        alice = _as("alice")
        assert alice.post("/api/v1/collab/channels/ghost/join").status_code == 404
        cid = _channel(alice, name="pub", channel_type="public")["channel_id"]
        assert "alice" not in alice.post(f"/api/v1/collab/channels/{cid}/leave").json()["members"]

    def test_notification_prefs_round_trip(self) -> None:
        alice = _as("alice")
        cid = _channel(alice, name="pub", channel_type="public")["channel_id"]
        assert (
            alice.post(
                "/api/v1/collab/notifications/prefs",
                json={"channel_id": cid, "level": "mentions"},
            ).json()["level"]
            == "mentions"
        )
        assert alice.get(f"/api/v1/collab/notifications/prefs/{cid}").json()["level"] == "mentions"
        assert alice.get("/api/v1/collab/notifications/prefs").json()["prefs"]


class TestNotFoundPaths:
    """An unknown channel/message id is a 404 on every id-addressed route."""

    def test_unknown_ids_are_404(self) -> None:
        alice = _as("alice")
        assert alice.post("/api/v1/collab/channels/ghost/leave").status_code == 404
        assert (
            alice.request(
                "DELETE", "/api/v1/collab/messages/ghost/reactions", params={"emoji": "x"}
            ).status_code
            == 404
        )
        assert alice.post("/api/v1/collab/messages/ghost/unpin").status_code == 404
        assert alice.request("DELETE", "/api/v1/collab/channels/ghost/typing").status_code == 404

    def test_send_message_to_missing_channel_is_404(self) -> None:
        alice = _as("alice")
        r = alice.post("/api/v1/collab/messages", json={"channel_id": "ghost", "content": "hi"})
        assert r.status_code == 404


class TestPresenceScoping:
    """Presence is visible only for users who share a channel with the caller."""

    def test_list_and_lookup_scoped(self) -> None:
        alice, mallory, bob = _as("alice"), _as("mallory"), _as("bob")
        cid = _channel(alice, name="pub", channel_type="public")["channel_id"]
        mallory.post(f"/api/v1/collab/channels/{cid}/join")
        for c in (alice, mallory, bob):
            assert c.post("/api/v1/collab/presence", json={"status": "online"}).status_code == 200
        seen = {p["user_id"] for p in alice.get("/api/v1/collab/presence").json()["presence"]}
        assert "mallory" in seen  # shares the public channel
        assert "bob" not in seen  # shares nothing with alice
        # a targeted lookup of a non-shared user folds to the offline default
        assert alice.get("/api/v1/collab/presence", params={"user_id": "bob"}).json() == {
            "user_id": "bob",
            "status": "offline",
            "last_seen": None,
        }
        assert (
            alice.get("/api/v1/collab/presence", params={"user_id": "mallory"}).json()["status"]
            == "online"
        )


class TestAuthenticationStillRequired:
    """The gap is authorisation, not authentication — no token is still 401."""

    def test_unauthenticated_is_rejected(self) -> None:
        anon = TestClient(_app)
        assert anon.get("/api/v1/collab/channels").status_code == 401
        assert anon.get("/api/v1/collab/presence").status_code == 401
