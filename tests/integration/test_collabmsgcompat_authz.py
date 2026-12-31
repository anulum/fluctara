# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 57 Collaboration / Messaging Compat Route Authorisation Tests
"""Channel-membership authorisation for the /api/v3/collab-msg/* routes.

The messaging surface originally enforced membership only on `send`. Every
channel-scoped read (get channel, list, message history, pins, search, presence,
typing) and several channel mutations (archive, pin, unpin, reaction, typing)
acted on a channel/message by id with no membership check — so any authenticated
caller could read a private channel's or a DM's messages, member list and pins,
find their content via the global search, archive a channel (a denial of
service), or pin/unpin within it. These tests drive an owner and an outsider and
confirm the outsider is refused on private/direct channels (404, as if the id
were unknown), while public/announcement channels stay openly readable (the
workspace-directory model the contract encodes) and members act normally.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.collabmsgcompat as cm_module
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
    """Reset channels, messages and their sender and membership indices."""
    cm_module._channels.clear()
    cm_module._messages.clear()
    cm_module._channel_messages.clear()
    cm_module._presence.clear()
    cm_module._notification_prefs.clear()
    cm_module._typing.clear()
    cm_module._typing_rooms.clear()
    cm_module._memberships.clear()
    cm_module._invites.clear()
    cm_module._reactions.clear()
    cm_module._pin_owners.clear()


def _channel(owner: TestClient, *, name: str, channel_type: str) -> dict[str, Any]:
    r = owner.post(
        "/api/v3/collab-msg/channels",
        json={"name": name, "channel_type": channel_type},
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _send(owner: TestClient, channel_id: str, content: str) -> dict[str, Any]:
    r = owner.post(
        f"/api/v3/collab-msg/channels/{channel_id}/messages",
        json={"content": content},
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


class TestPrivateChannelReadsAreMemberOnly:
    def test_outsider_cannot_read_private_channel_or_its_data(self, app: TestClient) -> None:
        owner, outsider = _as(app, "owner"), _as(app, "outsider")
        ch = _channel(owner, name="secret", channel_type="private")
        msg = _send(owner, ch["id"], "merger price is 42M")
        owner.post(f"/api/v3/collab-msg/messages/{msg['id']}/pin")
        owner.post("/api/v3/collab-msg/presence", json={"status": "online"})
        owner.post(f"/api/v3/collab-msg/channels/{ch['id']}/typing")

        cid = ch["id"]
        assert outsider.get(f"/api/v3/collab-msg/channels/{cid}").status_code == 404
        assert outsider.get(f"/api/v3/collab-msg/channels/{cid}/messages").status_code == 404
        assert outsider.get(f"/api/v3/collab-msg/channels/{cid}/pins").status_code == 404
        assert outsider.get(f"/api/v3/collab-msg/channels/{cid}/presence").status_code == 404
        assert outsider.get(f"/api/v3/collab-msg/channels/{cid}/typing").status_code == 404

    def test_outsider_cannot_read_a_dm(self, app: TestClient) -> None:
        owner, outsider = _as(app, "owner"), _as(app, "outsider")
        dm = owner.post("/api/v3/collab-msg/dm", json={"user_b": "friend"}).json()
        _send(owner, dm["id"], "my password is hunter2")
        assert outsider.get(f"/api/v3/collab-msg/channels/{dm['id']}/messages").status_code == 404

    def test_a_joined_member_can_read(self, app: TestClient) -> None:
        owner, guest = _as(app, "owner"), _as(app, "guest")
        # A private channel naming guest invites them; guest reads only after joining.
        r = owner.post(
            "/api/v3/collab-msg/channels",
            json={"name": "team", "channel_type": "private", "members": ["guest"]},
        )
        ch = r.json()
        _send(owner, ch["id"], "hello team")
        messages = f"/api/v3/collab-msg/channels/{ch['id']}/messages"
        assert guest.get(messages).status_code == 404
        assert guest.post(f"/api/v3/collab-msg/channels/{ch['id']}/join").status_code == 200
        body = guest.get(messages).json()
        assert [m["content"] for m in body["messages"]] == ["hello team"]


class TestPresenceByIdIsChannelScoped:
    """`GET /presence/{user_id}` only reveals a peer's presence, not any user's."""

    def test_stranger_cannot_read_a_users_presence(self, app: TestClient) -> None:
        owner, stranger = _as(app, "owner"), _as(app, "stranger")
        owner.post("/api/v3/collab-msg/presence", json={"status": "online"})
        # No shared channel — an indistinguishable 404, identical to an unknown user.
        assert stranger.get("/api/v3/collab-msg/presence/owner").status_code == 404
        # The owner still reads their own presence.
        assert owner.get("/api/v3/collab-msg/presence/owner").json()["status"] == "online"

    def test_channel_peer_can_read_presence(self, app: TestClient) -> None:
        owner, peer = _as(app, "owner"), _as(app, "peer")
        owner.post("/api/v3/collab-msg/presence", json={"status": "busy"})
        # A private channel the peer joined (by its invitation) makes the owner's presence visible.
        ch = owner.post(
            "/api/v3/collab-msg/channels",
            json={"name": "team", "channel_type": "private", "members": ["peer"]},
        ).json()
        peer.post(f"/api/v3/collab-msg/channels/{ch['id']}/join")
        assert peer.get("/api/v3/collab-msg/presence/owner").json()["status"] == "busy"

    def test_public_channel_membership_reveals_presence(self, app: TestClient) -> None:
        owner, viewer = _as(app, "owner"), _as(app, "viewer")
        owner.post("/api/v3/collab-msg/presence", json={"status": "online"})
        # Owner is a member of a public channel; a public-channel reader is a peer.
        owner.post(
            "/api/v3/collab-msg/channels",
            json={"name": "lobby", "channel_type": "public"},
        )
        assert viewer.get("/api/v3/collab-msg/presence/owner").json()["status"] == "online"

    def test_missing_presence_is_404_regardless_of_scope(self, app: TestClient) -> None:
        owner = _as(app, "owner")
        assert owner.get("/api/v3/collab-msg/presence/ghost").status_code == 404


class TestSearchAndListRespectMembership:
    def test_search_does_not_surface_private_content_to_outsiders(self, app: TestClient) -> None:
        owner, outsider = _as(app, "owner"), _as(app, "outsider")
        priv = _channel(owner, name="secret", channel_type="private")
        _send(owner, priv["id"], "codeword banana")
        pub = _channel(owner, name="lobby", channel_type="public")
        _send(owner, pub["id"], "public banana")
        # The outsider's search sees the public hit only, never the private one.
        hits = outsider.get("/api/v3/collab-msg/messages/search", params={"query": "banana"}).json()
        assert [m["channel_id"] for m in hits["messages"]] == [pub["id"]]

    def test_list_hides_private_channels_from_non_members(self, app: TestClient) -> None:
        owner, outsider = _as(app, "owner"), _as(app, "outsider")
        _channel(owner, name="secret", channel_type="private")
        owner.post("/api/v3/collab-msg/dm", json={"user_b": "friend"})
        pub = _channel(owner, name="lobby", channel_type="public")
        names = [c["name"] for c in outsider.get("/api/v3/collab-msg/channels").json()["channels"]]
        assert names == [pub["name"]]


class TestPrivateChannelMutationsAreMemberOnly:
    def test_outsider_cannot_archive_a_private_channel(self, app: TestClient) -> None:
        owner, outsider = _as(app, "owner"), _as(app, "outsider")
        ch = _channel(owner, name="secret", channel_type="private")
        assert outsider.post(f"/api/v3/collab-msg/channels/{ch['id']}/archive").status_code == 404
        assert cm_module._channels[ch["id"]]["archived"] is False

    def test_outsider_cannot_pin_or_react_in_a_private_channel(self, app: TestClient) -> None:
        owner, outsider = _as(app, "owner"), _as(app, "outsider")
        ch = _channel(owner, name="secret", channel_type="private")
        msg = _send(owner, ch["id"], "secret")
        mid = msg["id"]
        assert outsider.post(f"/api/v3/collab-msg/messages/{mid}/pin").status_code == 404
        assert (
            outsider.post(
                f"/api/v3/collab-msg/messages/{mid}/reactions", json={"emoji": "👀"}
            ).status_code
            == 404
        )
        owner.post(f"/api/v3/collab-msg/messages/{mid}/pin")
        assert outsider.post(f"/api/v3/collab-msg/messages/{mid}/unpin").status_code == 404
        assert cm_module._channels[ch["id"]]["pinned_message_ids"] == [mid]

    def test_outsider_cannot_signal_typing_in_a_private_channel(self, app: TestClient) -> None:
        owner, outsider = _as(app, "owner"), _as(app, "outsider")
        ch = _channel(owner, name="secret", channel_type="private")
        assert outsider.post(f"/api/v3/collab-msg/channels/{ch['id']}/typing").status_code == 404
        assert ch["id"] not in cm_module._typing


class TestPublicChannelsStayOpen:
    def test_non_member_can_read_and_react_in_a_public_channel(self, app: TestClient) -> None:
        owner, visitor = _as(app, "owner"), _as(app, "visitor")
        ch = _channel(owner, name="lobby", channel_type="public")
        msg = _send(owner, ch["id"], "welcome all")
        # Public channels are a shared directory: a non-member reads and reacts.
        body = visitor.get(f"/api/v3/collab-msg/channels/{ch['id']}/messages").json()
        assert [m["content"] for m in body["messages"]] == ["welcome all"]
        assert visitor.get(f"/api/v3/collab-msg/channels/{ch['id']}").status_code == 200
        assert (
            visitor.post(
                f"/api/v3/collab-msg/messages/{msg['id']}/reactions", json={"emoji": "🎉"}
            ).status_code
            == 200
        )
