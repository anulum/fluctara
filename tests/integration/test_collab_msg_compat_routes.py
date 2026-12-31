# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 57 Collaboration / Messaging Compat Routes Tests
"""Integration tests for the /api/v3/collab-msg/* compat routes.

Identity is taken from the bearer token, never from the request body or query.
The default ``client`` fixture authenticates as ``alice``; ``_as("bob")`` mints
a second authenticated caller that shares the same process-local in-memory state,
so the multi-user flows drive distinct token identities rather than a body field.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.collabmsgcompat as cm_module
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('alice', _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    # A distinct authenticated caller; collab state is module-global so a fresh
    # app instance still reads/writes the same channels, messages and presence.
    c = TestClient(create_app())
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


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------


def _create_channel(
    client: TestClient,
    *,
    name: str = "general",
    channel_type: str = "public",
    description: str = "team channel",
    members: list[str] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": name,
        "channel_type": channel_type,
        "description": description,
    }
    if members is not None:
        payload["members"] = members
    r = client.post("/api/v3/collab-msg/channels", json=payload)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _send_message(
    client: TestClient,
    channel_id: str,
    *,
    content: str = "hello world",
    message_type: str = "text",
    reply_to: str | None = None,
) -> dict[str, Any]:
    r = client.post(
        f"/api/v3/collab-msg/channels/{channel_id}/messages",
        json={
            "content": content,
            "message_type": message_type,
            "reply_to": reply_to,
        },
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


class TestStatus:
    def test_status_is_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Channel, message and presence counts span the platform."""
        assert client.get("/api/v3/collab-msg/status").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "collab-operator")
        body = _as("collab-operator").get("/api/v3/collab-msg/status").json()
        assert body["status"] == "operational"
        assert body["phase"] == 57
        assert body["total_channels"] == 0
        assert body["active_channels"] == 0
        assert body["total_messages"] == 0
        assert body["online_users"] == 0

    def test_status_counts_active_and_messages(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ch = _create_channel(client)
        _send_message(client, ch["id"])
        # Mark a second channel as archived to verify active_channels filter.
        ch2 = _create_channel(client, name="archived")
        client.post(f"/api/v3/collab-msg/channels/{ch2['id']}/archive")
        # Set the caller online to verify the online_users counter.
        client.post("/api/v3/collab-msg/presence", json={"status": "online"})
        monkeypatch.setenv(OPERATOR_ENV, "collab-operator")
        body = _as("collab-operator").get("/api/v3/collab-msg/status").json()
        assert body["total_channels"] == 2
        assert body["active_channels"] == 1
        assert body["total_messages"] == 1
        assert body["online_users"] == 1


# -----------------------------------------------------------------------------
# Channels — create / list / get
# -----------------------------------------------------------------------------


class TestCreateChannel:
    def test_create_default_seeds_creator(self, client: TestClient) -> None:
        body = _create_channel(client)
        assert body["id"].startswith("ch_")
        assert body["name"] == "general"
        assert body["channel_type"] == "public"
        assert body["created_by"] == "alice"
        assert body["members"] == ["alice"]
        assert body["pinned_message_ids"] == []
        assert body["archived"] is False
        assert "created_at" in body

    def test_create_with_members_appends_creator(self, client: TestClient) -> None:
        body = _create_channel(client, members=["bob", "carol"])
        # The token creator is appended if missing.
        assert "alice" in body["members"]
        assert set(body["members"]) == {"alice", "bob", "carol"}

    def test_create_with_creator_in_members_no_dup(self, client: TestClient) -> None:
        body = _create_channel(client, members=["alice", "bob"])
        assert body["members"].count("alice") == 1

    def test_create_invalid_channel_type_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/collab-msg/channels",
            json={"name": "x", "channel_type": "BOGUS"},
        )
        assert r.status_code == 400

    def test_create_missing_required_422(self, client: TestClient) -> None:
        r = client.post("/api/v3/collab-msg/channels", json={"name": "x"})
        assert r.status_code == 422

    def test_create_empty_name_422(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/collab-msg/channels",
            json={"name": "", "channel_type": "public"},
        )
        assert r.status_code == 422

    def test_creator_is_token_not_body(self, client: TestClient) -> None:
        # A spoofed created_by in the body is ignored; the token owns the channel.
        r = client.post(
            "/api/v3/collab-msg/channels",
            json={"name": "spoof", "channel_type": "public", "created_by": "victim"},
        )
        assert r.status_code == 200
        assert r.json()["created_by"] == "alice"
        assert r.json()["members"] == ["alice"]


class TestListChannels:
    def test_list_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/collab-msg/channels").json()
        assert body["channels"] == []
        assert body["count"] == 0

    def test_list_default_excludes_archived(self, client: TestClient) -> None:
        ch1 = _create_channel(client, name="active")
        ch2 = _create_channel(client, name="archived")
        client.post(f"/api/v3/collab-msg/channels/{ch2['id']}/archive")
        body = client.get("/api/v3/collab-msg/channels").json()
        assert body["count"] == 1
        assert body["channels"][0]["id"] == ch1["id"]

    def test_list_include_archived_true(self, client: TestClient) -> None:
        _create_channel(client, name="active")
        ch2 = _create_channel(client, name="archived")
        client.post(f"/api/v3/collab-msg/channels/{ch2['id']}/archive")
        body = client.get("/api/v3/collab-msg/channels", params={"include_archived": "true"}).json()
        assert body["count"] == 2

    def test_list_filter_by_channel_type(self, client: TestClient) -> None:
        _create_channel(client, name="pub", channel_type="public")
        _create_channel(client, name="ann", channel_type="announcement")
        body = client.get(
            "/api/v3/collab-msg/channels", params={"channel_type": "announcement"}
        ).json()
        assert body["count"] == 1
        assert body["channels"][0]["channel_type"] == "announcement"

    def test_list_filter_by_member_id(self, client: TestClient) -> None:
        bob = _as("bob")
        ch1 = _create_channel(client, name="c1")
        _create_channel(bob, name="c2")
        # bob joins ch1 (driven by bob's token, not a body field).
        bob.post(f"/api/v3/collab-msg/channels/{ch1['id']}/join")
        body = client.get("/api/v3/collab-msg/channels", params={"member_id": "bob"}).json()
        assert body["count"] == 2

    def test_list_filter_invalid_channel_type_400(self, client: TestClient) -> None:
        r = client.get("/api/v3/collab-msg/channels", params={"channel_type": "BOGUS"})
        assert r.status_code == 400


class TestGetChannel:
    def test_get_existing(self, client: TestClient) -> None:
        ch = _create_channel(client)
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}").json()
        assert body["id"] == ch["id"]
        assert body["name"] == "general"

    def test_get_missing_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/collab-msg/channels/ch_missing")
        assert r.status_code == 404


# -----------------------------------------------------------------------------
# Channel membership — join / leave / archive
# -----------------------------------------------------------------------------


class TestJoinChannel:
    def test_join_success(self, client: TestClient) -> None:
        bob = _as("bob")
        ch = _create_channel(client)
        r = bob.post(f"/api/v3/collab-msg/channels/{ch['id']}/join")
        assert r.status_code == 200
        body = r.json()
        assert body["joined"] is True
        assert body["user_id"] == "bob"
        ch_info = client.get(f"/api/v3/collab-msg/channels/{ch['id']}").json()
        assert "bob" in ch_info["members"]

    def test_join_already_member_idempotent(self, client: TestClient) -> None:
        ch = _create_channel(client)
        r = client.post(f"/api/v3/collab-msg/channels/{ch['id']}/join")
        assert r.status_code == 200
        ch_info = client.get(f"/api/v3/collab-msg/channels/{ch['id']}").json()
        assert ch_info["members"].count("alice") == 1

    def test_join_missing_404(self, client: TestClient) -> None:
        r = _as("bob").post("/api/v3/collab-msg/channels/ch_missing/join")
        assert r.status_code == 404

    def test_join_archived_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        client.post(f"/api/v3/collab-msg/channels/{ch['id']}/archive")
        r = _as("bob").post(f"/api/v3/collab-msg/channels/{ch['id']}/join")
        assert r.status_code == 400

    def test_join_direct_400(self, client: TestClient) -> None:
        dm = client.post("/api/v3/collab-msg/dm", json={"user_b": "bob"}).json()
        r = _as("carol").post(f"/api/v3/collab-msg/channels/{dm['id']}/join")
        assert r.status_code == 400


class TestLeaveChannel:
    def test_leave_success(self, client: TestClient) -> None:
        bob = _as("bob")
        ch = _create_channel(client)
        bob.post(f"/api/v3/collab-msg/channels/{ch['id']}/join")
        r = bob.post(f"/api/v3/collab-msg/channels/{ch['id']}/leave")
        assert r.status_code == 200
        ch_info = client.get(f"/api/v3/collab-msg/channels/{ch['id']}").json()
        assert "bob" not in ch_info["members"]

    def test_leave_not_member_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        r = _as("ghost").post(f"/api/v3/collab-msg/channels/{ch['id']}/leave")
        assert r.status_code == 400

    def test_leave_missing_channel_404(self, client: TestClient) -> None:
        r = client.post("/api/v3/collab-msg/channels/ch_missing/leave")
        assert r.status_code == 404


class TestArchiveChannel:
    def test_archive_success(self, client: TestClient) -> None:
        ch = _create_channel(client)
        r = client.post(f"/api/v3/collab-msg/channels/{ch['id']}/archive")
        assert r.status_code == 200
        ch_info = client.get(f"/api/v3/collab-msg/channels/{ch['id']}").json()
        assert ch_info["archived"] is True

    def test_archive_missing_404(self, client: TestClient) -> None:
        r = client.post("/api/v3/collab-msg/channels/ch_missing/archive")
        assert r.status_code == 404


# -----------------------------------------------------------------------------
# DM
# -----------------------------------------------------------------------------


class TestDM:
    def test_dm_create_new(self, client: TestClient) -> None:
        body = client.post("/api/v3/collab-msg/dm", json={"user_b": "bob"}).json()
        assert body["channel_type"] == "direct"
        assert set(body["members"]) == {"alice", "bob"}

    def test_dm_returns_existing(self, client: TestClient) -> None:
        first = client.post("/api/v3/collab-msg/dm", json={"user_b": "bob"}).json()
        second = client.post("/api/v3/collab-msg/dm", json={"user_b": "bob"}).json()
        assert first["id"] == second["id"]

    def test_dm_reverse_user_order_returns_existing(self, client: TestClient) -> None:
        first = client.post("/api/v3/collab-msg/dm", json={"user_b": "bob"}).json()
        # bob opens the DM back to alice — same member set resolves the same channel.
        second = _as("bob").post("/api/v3/collab-msg/dm", json={"user_b": "alice"}).json()
        assert first["id"] == second["id"]

    def test_dm_skips_non_matching_channels_in_loop(self, client: TestClient) -> None:
        # Seed a regular public channel + a DM with different members so the
        # lookup loop must iterate past at least one non-matching entry
        # before reaching the candidate.
        _create_channel(client, name="general")
        _as("carol").post("/api/v3/collab-msg/dm", json={"user_b": "dan"})
        first = client.post("/api/v3/collab-msg/dm", json={"user_b": "bob"}).json()
        second = client.post("/api/v3/collab-msg/dm", json={"user_b": "bob"}).json()
        assert first["id"] == second["id"]


# -----------------------------------------------------------------------------
# Messages — send / list / search
# -----------------------------------------------------------------------------


class TestSendMessage:
    def test_send_success(self, client: TestClient) -> None:
        ch = _create_channel(client)
        body = _send_message(client, ch["id"])
        assert body["id"].startswith("msg_")
        assert body["channel_id"] == ch["id"]
        assert body["sender_id"] == "alice"
        assert body["content"] == "hello world"
        assert body["message_type"] == "text"
        assert body["edited"] is False
        assert body["deleted"] is False
        assert body["reactions"] == {}

    def test_send_with_reply_to(self, client: TestClient) -> None:
        ch = _create_channel(client)
        first = _send_message(client, ch["id"], content="parent")
        reply = _send_message(client, ch["id"], content="child", reply_to=first["id"])
        assert reply["reply_to"] == first["id"]

    def test_send_invalid_message_type_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        r = client.post(
            f"/api/v3/collab-msg/channels/{ch['id']}/messages",
            json={"content": "hi", "message_type": "BOGUS"},
        )
        assert r.status_code == 400

    def test_send_missing_channel_404(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/collab-msg/channels/ch_missing/messages",
            json={"content": "hi"},
        )
        assert r.status_code == 404

    def test_send_archived_channel_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        client.post(f"/api/v3/collab-msg/channels/{ch['id']}/archive")
        r = client.post(
            f"/api/v3/collab-msg/channels/{ch['id']}/messages",
            json={"content": "hi"},
        )
        assert r.status_code == 400

    def test_send_non_member_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        # ghost is authenticated but is not a member of alice's channel.
        r = _as("ghost").post(
            f"/api/v3/collab-msg/channels/{ch['id']}/messages",
            json={"content": "hi"},
        )
        assert r.status_code == 400

    def test_send_empty_content_422(self, client: TestClient) -> None:
        ch = _create_channel(client)
        r = client.post(
            f"/api/v3/collab-msg/channels/{ch['id']}/messages",
            json={"content": ""},
        )
        assert r.status_code == 422

    def test_sender_is_token_not_body(self, client: TestClient) -> None:
        # A spoofed sender_id is ignored; the message is attributed to the token.
        ch = _create_channel(client)
        r = client.post(
            f"/api/v3/collab-msg/channels/{ch['id']}/messages",
            json={"content": "hi", "sender_id": "victim"},
        )
        assert r.status_code == 200
        assert r.json()["sender_id"] == "alice"


class TestListMessages:
    def test_list_returns_messages(self, client: TestClient) -> None:
        ch = _create_channel(client)
        for i in range(3):
            _send_message(client, ch["id"], content=f"m{i}")
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/messages").json()
        assert body["count"] == 3
        assert [m["content"] for m in body["messages"]] == ["m0", "m1", "m2"]

    def test_list_empty(self, client: TestClient) -> None:
        ch = _create_channel(client)
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/messages").json()
        assert body["count"] == 0

    def test_list_excludes_deleted(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        client.delete(f"/api/v3/collab-msg/messages/{m['id']}")
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/messages").json()
        assert body["count"] == 0

    def test_list_limit_truncates_oldest(self, client: TestClient) -> None:
        ch = _create_channel(client)
        for i in range(5):
            _send_message(client, ch["id"], content=f"m{i}")
        body = client.get(
            f"/api/v3/collab-msg/channels/{ch['id']}/messages",
            params={"limit": 2},
        ).json()
        assert body["count"] == 2
        assert [m["content"] for m in body["messages"]] == ["m3", "m4"]

    def test_list_before_id_existing(self, client: TestClient) -> None:
        ch = _create_channel(client)
        msgs = [_send_message(client, ch["id"], content=f"m{i}") for i in range(4)]
        body = client.get(
            f"/api/v3/collab-msg/channels/{ch['id']}/messages",
            params={"before_id": msgs[2]["id"]},
        ).json()
        # before_id m2 returns m0, m1
        assert [m["content"] for m in body["messages"]] == ["m0", "m1"]

    def test_list_before_id_unknown_ignored(self, client: TestClient) -> None:
        ch = _create_channel(client)
        for i in range(2):
            _send_message(client, ch["id"], content=f"m{i}")
        body = client.get(
            f"/api/v3/collab-msg/channels/{ch['id']}/messages",
            params={"before_id": "msg_unknown"},
        ).json()
        # unknown before_id is ignored, all returned
        assert body["count"] == 2

    def test_list_invalid_limit_422(self, client: TestClient) -> None:
        ch = _create_channel(client)
        r = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/messages", params={"limit": 0})
        assert r.status_code == 422


class TestSearchMessages:
    def test_search_match(self, client: TestClient) -> None:
        ch = _create_channel(client)
        _send_message(client, ch["id"], content="apple pie")
        _send_message(client, ch["id"], content="banana split")
        body = client.get("/api/v3/collab-msg/messages/search", params={"query": "apple"}).json()
        assert body["count"] == 1
        assert body["messages"][0]["content"] == "apple pie"

    def test_search_case_insensitive(self, client: TestClient) -> None:
        ch = _create_channel(client)
        _send_message(client, ch["id"], content="HELLO")
        body = client.get("/api/v3/collab-msg/messages/search", params={"query": "hello"}).json()
        assert body["count"] == 1

    def test_search_filtered_by_channel(self, client: TestClient) -> None:
        ch1 = _create_channel(client, name="c1")
        ch2 = _create_channel(client, name="c2")
        _send_message(client, ch1["id"], content="match here")
        _send_message(client, ch2["id"], content="match here")
        body = client.get(
            "/api/v3/collab-msg/messages/search",
            params={"query": "match", "channel_id": ch1["id"]},
        ).json()
        assert body["count"] == 1
        assert body["messages"][0]["channel_id"] == ch1["id"]

    def test_search_skips_deleted(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"], content="apple pie")
        client.delete(f"/api/v3/collab-msg/messages/{m['id']}")
        body = client.get("/api/v3/collab-msg/messages/search", params={"query": "apple"}).json()
        assert body["count"] == 0

    def test_search_no_match(self, client: TestClient) -> None:
        ch = _create_channel(client)
        _send_message(client, ch["id"], content="apple pie")
        body = client.get("/api/v3/collab-msg/messages/search", params={"query": "kiwi"}).json()
        assert body["count"] == 0

    def test_search_caps_at_50(self, client: TestClient) -> None:
        ch = _create_channel(client)
        for i in range(60):
            _send_message(client, ch["id"], content=f"hit {i}")
        body = client.get("/api/v3/collab-msg/messages/search", params={"query": "hit"}).json()
        assert body["count"] == 50

    def test_search_empty_query_422(self, client: TestClient) -> None:
        r = client.get("/api/v3/collab-msg/messages/search", params={"query": ""})
        assert r.status_code == 422


# -----------------------------------------------------------------------------
# Messages — edit / delete
# -----------------------------------------------------------------------------


class TestEditMessage:
    def test_edit_success(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        r = client.put(
            f"/api/v3/collab-msg/messages/{m['id']}",
            json={"content": "edited"},
        )
        assert r.status_code == 200
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/messages").json()
        assert body["messages"][0]["content"] == "edited"
        assert body["messages"][0]["edited"] is True

    def test_edit_missing_404(self, client: TestClient) -> None:
        r = client.put(
            "/api/v3/collab-msg/messages/msg_missing",
            json={"content": "x"},
        )
        assert r.status_code == 404

    def test_edit_wrong_sender_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        # ghost is not the author — the token sender mismatches.
        r = _as("ghost").put(
            f"/api/v3/collab-msg/messages/{m['id']}",
            json={"content": "x"},
        )
        assert r.status_code == 400

    def test_edit_deleted_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        client.delete(f"/api/v3/collab-msg/messages/{m['id']}")
        r = client.put(
            f"/api/v3/collab-msg/messages/{m['id']}",
            json={"content": "x"},
        )
        assert r.status_code == 400


class TestDeleteMessage:
    def test_delete_success(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        r = client.delete(f"/api/v3/collab-msg/messages/{m['id']}")
        assert r.status_code == 200

    def test_delete_missing_404(self, client: TestClient) -> None:
        r = client.delete("/api/v3/collab-msg/messages/msg_missing")
        assert r.status_code == 404

    def test_delete_wrong_sender_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        r = _as("ghost").delete(f"/api/v3/collab-msg/messages/{m['id']}")
        assert r.status_code == 400


# -----------------------------------------------------------------------------
# Reactions
# -----------------------------------------------------------------------------


class TestReactions:
    def test_add_reaction_new_emoji(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        r = _as("bob").post(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            json={"emoji": "🎉"},
        )
        assert r.status_code == 200

    def test_add_reaction_duplicate_user_idempotent(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        bob = _as("bob")
        for _ in range(2):
            bob.post(
                f"/api/v3/collab-msg/messages/{m['id']}/reactions",
                json={"emoji": "🎉"},
            )
        msg = cm_module._messages[m["id"]]
        assert msg["reactions"]["🎉"] == ["bob"]

    def test_add_reaction_existing_emoji_new_user(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        for user in ("bob", "carol"):
            _as(user).post(
                f"/api/v3/collab-msg/messages/{m['id']}/reactions",
                json={"emoji": "🎉"},
            )
        msg = cm_module._messages[m["id"]]
        assert set(msg["reactions"]["🎉"]) == {"bob", "carol"}

    def test_add_reaction_missing_message_404(self, client: TestClient) -> None:
        r = _as("bob").post(
            "/api/v3/collab-msg/messages/msg_missing/reactions",
            json={"emoji": "🎉"},
        )
        assert r.status_code == 404

    def test_add_reaction_deleted_404(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        client.delete(f"/api/v3/collab-msg/messages/{m['id']}")
        r = _as("bob").post(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            json={"emoji": "🎉"},
        )
        assert r.status_code == 404

    def test_remove_reaction_clears_bucket_when_last(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        bob = _as("bob")
        bob.post(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            json={"emoji": "🎉"},
        )
        r = bob.delete(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            params={"emoji": "🎉"},
        )
        assert r.status_code == 200
        msg = cm_module._messages[m["id"]]
        assert "🎉" not in msg["reactions"]

    def test_remove_reaction_keeps_bucket_when_others_remain(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        for user in ("bob", "carol"):
            _as(user).post(
                f"/api/v3/collab-msg/messages/{m['id']}/reactions",
                json={"emoji": "🎉"},
            )
        _as("bob").delete(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            params={"emoji": "🎉"},
        )
        msg = cm_module._messages[m["id"]]
        assert msg["reactions"]["🎉"] == ["carol"]

    def test_remove_reaction_unknown_emoji_404(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        r = _as("bob").delete(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            params={"emoji": "🎉"},
        )
        assert r.status_code == 404

    def test_remove_reaction_user_not_in_bucket_404(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        _as("bob").post(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            json={"emoji": "🎉"},
        )
        r = _as("carol").delete(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            params={"emoji": "🎉"},
        )
        assert r.status_code == 404

    def test_remove_reaction_missing_message_404(self, client: TestClient) -> None:
        r = _as("bob").delete(
            "/api/v3/collab-msg/messages/msg_missing/reactions",
            params={"emoji": "🎉"},
        )
        assert r.status_code == 404


# -----------------------------------------------------------------------------
# Pins
# -----------------------------------------------------------------------------


class TestPins:
    def test_pin_success(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        r = client.post(f"/api/v3/collab-msg/messages/{m['id']}/pin")
        assert r.status_code == 200
        ch_state = cm_module._channels[ch["id"]]
        assert m["id"] in ch_state["pinned_message_ids"]

    def test_pin_idempotent(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        for _ in range(2):
            client.post(f"/api/v3/collab-msg/messages/{m['id']}/pin")
        ch_state = cm_module._channels[ch["id"]]
        assert ch_state["pinned_message_ids"].count(m["id"]) == 1

    def test_pin_missing_404(self, client: TestClient) -> None:
        r = client.post("/api/v3/collab-msg/messages/msg_missing/pin")
        assert r.status_code == 404

    def test_pin_deleted_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        client.delete(f"/api/v3/collab-msg/messages/{m['id']}")
        r = client.post(f"/api/v3/collab-msg/messages/{m['id']}/pin")
        assert r.status_code == 400

    def test_pin_orphaned_channel_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        # Force orphan: drop the channel record but leave the message intact.
        del cm_module._channels[ch["id"]]
        r = client.post(f"/api/v3/collab-msg/messages/{m['id']}/pin")
        assert r.status_code == 400

    def test_unpin_success(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        client.post(f"/api/v3/collab-msg/messages/{m['id']}/pin")
        r = client.post(f"/api/v3/collab-msg/messages/{m['id']}/unpin")
        assert r.status_code == 200
        ch_state = cm_module._channels[ch["id"]]
        assert m["id"] not in ch_state["pinned_message_ids"]

    def test_unpin_not_pinned_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        r = client.post(f"/api/v3/collab-msg/messages/{m['id']}/unpin")
        assert r.status_code == 400

    def test_unpin_missing_message_404(self, client: TestClient) -> None:
        r = client.post("/api/v3/collab-msg/messages/msg_missing/unpin")
        assert r.status_code == 404

    def test_unpin_orphaned_channel_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        client.post(f"/api/v3/collab-msg/messages/{m['id']}/pin")
        del cm_module._channels[ch["id"]]
        r = client.post(f"/api/v3/collab-msg/messages/{m['id']}/unpin")
        assert r.status_code == 400

    def test_get_pinned_messages(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m1 = _send_message(client, ch["id"], content="m1")
        m2 = _send_message(client, ch["id"], content="m2")
        client.post(f"/api/v3/collab-msg/messages/{m1['id']}/pin")
        client.post(f"/api/v3/collab-msg/messages/{m2['id']}/pin")
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/pins").json()
        assert body["count"] == 2
        assert {x["id"] for x in body["messages"]} == {m1["id"], m2["id"]}

    def test_get_pinned_messages_missing_channel_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/collab-msg/channels/ch_missing/pins")
        assert r.status_code == 404


# -----------------------------------------------------------------------------
# Presence
# -----------------------------------------------------------------------------


class TestPresence:
    def test_set_presence_new(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/collab-msg/presence",
            json={"status": "online", "status_text": "coding"},
        ).json()
        assert body["status"] == "online"
        assert body["status_text"] == "coding"
        assert body["user_id"] == "alice"

    def test_set_presence_updates_existing(self, client: TestClient) -> None:
        client.post("/api/v3/collab-msg/presence", json={"status": "online"})
        body = client.post(
            "/api/v3/collab-msg/presence",
            json={"status": "away", "status_text": "afk"},
        ).json()
        assert body["status"] == "away"
        assert body["status_text"] == "afk"

    def test_set_presence_invalid_status_400(self, client: TestClient) -> None:
        r = client.post("/api/v3/collab-msg/presence", json={"status": "BOGUS"})
        assert r.status_code == 400

    def test_set_presence_is_token_not_body(self, client: TestClient) -> None:
        # A spoofed user_id is ignored; presence is recorded for the token user.
        body = client.post(
            "/api/v3/collab-msg/presence",
            json={"status": "busy", "user_id": "victim"},
        ).json()
        assert body["user_id"] == "alice"
        assert client.get("/api/v3/collab-msg/presence/victim").status_code == 404

    def test_get_presence_existing(self, client: TestClient) -> None:
        client.post("/api/v3/collab-msg/presence", json={"status": "busy"})
        body = client.get("/api/v3/collab-msg/presence/alice").json()
        assert body["status"] == "busy"

    def test_get_presence_missing_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/collab-msg/presence/ghost")
        assert r.status_code == 404

    def test_get_channel_presence(self, client: TestClient) -> None:
        bob = _as("bob")
        ch = _create_channel(client)
        bob.post(f"/api/v3/collab-msg/channels/{ch['id']}/join")
        client.post("/api/v3/collab-msg/presence", json={"status": "online"})
        bob.post("/api/v3/collab-msg/presence", json={"status": "away"})
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/presence").json()
        assert body["count"] == 2
        statuses = {p["user_id"]: p["status"] for p in body["presence"]}
        assert statuses == {"alice": "online", "bob": "away"}

    def test_get_channel_presence_missing_channel_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/collab-msg/channels/ch_missing/presence")
        assert r.status_code == 404

    def test_get_channel_presence_skips_users_without_record(self, client: TestClient) -> None:
        bob = _as("bob")
        ch = _create_channel(client)
        bob.post(f"/api/v3/collab-msg/channels/{ch['id']}/join")
        # Only alice has a presence record.
        client.post("/api/v3/collab-msg/presence", json={"status": "online"})
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/presence").json()
        assert body["count"] == 1
        assert body["presence"][0]["user_id"] == "alice"


# -----------------------------------------------------------------------------
# Typing indicators
# -----------------------------------------------------------------------------


class TestTyping:
    def test_set_and_get_typing(self, client: TestClient) -> None:
        ch = _create_channel(client)
        r = client.post(f"/api/v3/collab-msg/channels/{ch['id']}/typing")
        assert r.status_code == 200
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/typing").json()
        assert "alice" in body["typing_users"]

    def test_set_typing_missing_channel_404(self, client: TestClient) -> None:
        r = client.post("/api/v3/collab-msg/channels/ch_missing/typing")
        assert r.status_code == 404

    def test_clear_typing_existing(self, client: TestClient) -> None:
        ch = _create_channel(client)
        client.post(f"/api/v3/collab-msg/channels/{ch['id']}/typing")
        r = client.delete(f"/api/v3/collab-msg/channels/{ch['id']}/typing")
        assert r.status_code == 200
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/typing").json()
        assert "alice" not in body["typing_users"]

    def test_clear_typing_no_bucket_noop(self, client: TestClient) -> None:
        ch = _create_channel(client)
        r = client.delete(f"/api/v3/collab-msg/channels/{ch['id']}/typing")
        # No bucket exists for this channel; clear is silent.
        assert r.status_code == 200

    def test_clear_typing_user_not_in_bucket_noop(self, client: TestClient) -> None:
        ch = _create_channel(client)
        client.post(f"/api/v3/collab-msg/channels/{ch['id']}/typing")
        # ghost wasn't typing; clearing their own (absent) indicator is silent.
        r = _as("ghost").delete(f"/api/v3/collab-msg/channels/{ch['id']}/typing")
        assert r.status_code == 200

    def test_get_typing_empty(self, client: TestClient) -> None:
        ch = _create_channel(client)
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/typing").json()
        assert body["typing_users"] == []


# -----------------------------------------------------------------------------
# Notification preferences
# -----------------------------------------------------------------------------


class TestNotificationPrefs:
    def test_set_pref_default_level(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/collab-msg/notifications",
            json={"channel_id": "ch_x"},
        ).json()
        assert body["level"] == "all"
        assert body["muted_until"] is None
        assert body["user_id"] == "alice"

    def test_set_pref_with_level_and_mute(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/collab-msg/notifications",
            json={
                "channel_id": "ch_x",
                "level": "mentions",
                "muted_until": "2026-04-15T00:00:00Z",
            },
        ).json()
        assert body["level"] == "mentions"
        assert body["muted_until"] == "2026-04-15T00:00:00Z"

    def test_set_pref_overwrites_existing(self, client: TestClient) -> None:
        for level in ("all", "none"):
            client.post(
                "/api/v3/collab-msg/notifications",
                json={"channel_id": "ch_x", "level": level},
            )
        body = client.get("/api/v3/collab-msg/notifications/alice").json()
        assert body["count"] == 1
        assert body["preferences"][0]["level"] == "none"

    def test_set_pref_invalid_level_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/collab-msg/notifications",
            json={"channel_id": "ch_x", "level": "BOGUS"},
        )
        assert r.status_code == 400

    def test_get_user_prefs_filters_by_token_user(self, client: TestClient) -> None:
        # alice sets one pref (twice on the same key → deduped); bob sets another.
        for _ in range(2):
            client.post(
                "/api/v3/collab-msg/notifications",
                json={"channel_id": "ch_alice_1", "level": "all"},
            )
        _as("bob").post(
            "/api/v3/collab-msg/notifications",
            json={"channel_id": "ch_bob_1", "level": "all"},
        )
        # The path id is ignored; the route serves the token user's own prefs.
        body = client.get("/api/v3/collab-msg/notifications/bob").json()
        assert body["count"] == 1
        assert body["preferences"][0]["user_id"] == "alice"

    def test_get_user_prefs_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/collab-msg/notifications/ghost").json()
        assert body == {"preferences": [], "count": 0}

        # Direct erasure verification across every branch of erase_user_data.
        bob = _as("bob")
        carol = _as("carol")
        ch_bob_only_typing = _create_channel(bob, name="bob-typing-only")
        bob.post(f"/api/v3/collab-msg/channels/{ch_bob_only_typing['id']}/typing")
        m_bob_only = _send_message(bob, ch_bob_only_typing["id"], content="bob only")
        bob.post(
            f"/api/v3/collab-msg/messages/{m_bob_only['id']}/reactions",
            json={"emoji": "👍"},
        )
        assert cm_module.erase_user_data("nobody") == 0

        # Presence & notification prefs for alice (erased) and bob (preserved).
        client.post("/api/v3/collab-msg/presence", json={"status": "online"})
        bob.post("/api/v3/collab-msg/presence", json={"status": "away"})
        client.post("/api/v3/collab-msg/notifications", json={"channel_id": "ch_a", "level": "all"})
        bob.post("/api/v3/collab-msg/notifications", json={"channel_id": "ch_b", "level": "none"})

        # Typing buckets: only alice (emptied & removed), alice+bob (bob kept), only bob.
        ch_alice_only_typing = _create_channel(bob, name="alice-typing-only")
        client.post(f"/api/v3/collab-msg/channels/{ch_alice_only_typing['id']}/typing")
        ch_shared = _create_channel(bob, name="shared-public")
        client.post(f"/api/v3/collab-msg/channels/{ch_shared['id']}/join")
        client.post(f"/api/v3/collab-msg/channels/{ch_shared['id']}/typing")
        bob.post(f"/api/v3/collab-msg/channels/{ch_shared['id']}/typing")

        # Dropped channels: alice-owned channel with message + DM created by bob with no messages.
        ch_alice_owned = _create_channel(client, name="alice-owned")
        m_alice_owned = _send_message(client, ch_alice_owned["id"], content="gone with channel")
        dm_ch = bob.post("/api/v3/collab-msg/dm", json={"user_b": "alice"}).json()

        # Surviving private channel where alice is invited (bob stays member -> channel survives).
        ch_priv_survives = _create_channel(
            bob, name="priv-survives", channel_type="private", members=["alice", "carol"]
        )
        # Private channel emptied on alice erasure WITH a message (bob left after sending).
        ch_priv_reaped_msgs = _create_channel(
            bob, name="priv-reaped-msgs", channel_type="private", members=["alice"]
        )
        client.post(f"/api/v3/collab-msg/channels/{ch_priv_reaped_msgs['id']}/join")
        client.post(
            f"/api/v3/collab-msg/channels/{ch_priv_reaped_msgs['id']}/invitations",
            json={"user_id": "carol"},
        )
        m_priv_reaped = _send_message(bob, ch_priv_reaped_msgs["id"], content="orphan private msg")
        bob.post(f"/api/v3/collab-msg/channels/{ch_priv_reaped_msgs['id']}/leave")
        # Private channel emptied on alice erasure WITHOUT messages (0-iter mids loop).
        ch_priv_reaped_empty = _create_channel(
            bob, name="priv-reaped-empty", channel_type="private", members=["alice"]
        )
        client.post(f"/api/v3/collab-msg/channels/{ch_priv_reaped_empty['id']}/join")
        bob.post(f"/api/v3/collab-msg/channels/{ch_priv_reaped_empty['id']}/leave")

        # Sent messages in surviving channel: one pinned, one unpinned, plus an orphaned message.
        m_pinned = _send_message(client, ch_shared["id"], content="alice pinned")
        m_unpinned = _send_message(client, ch_shared["id"], content="alice unpinned")
        client.post(f"/api/v3/collab-msg/messages/{m_pinned['id']}/pin")
        cm_module._messages["msg_orphan_alice"] = {
            "id": "msg_orphan_alice",
            "channel_id": "ch_nonexistent",
            "sender_id": "alice",
            "content": "orphan",
            "message_type": "text",
            "reply_to": None,
            "reactions": {},
            "edited": False,
            "deleted": False,
            "created_at": "2026-01-01T00:00:00+00:00",
        }

        # Reactions on bob's surviving message: alice-only, alice+bob (bob kept), bob-only.
        m_bob_shared = _send_message(bob, ch_shared["id"], content="bob shared")
        client.post(
            f"/api/v3/collab-msg/messages/{m_bob_shared['id']}/reactions", json={"emoji": "🔥"}
        )
        client.post(
            f"/api/v3/collab-msg/messages/{m_bob_shared['id']}/reactions", json={"emoji": "🎉"}
        )
        bob.post(
            f"/api/v3/collab-msg/messages/{m_bob_shared['id']}/reactions", json={"emoji": "🎉"}
        )
        bob.post(
            f"/api/v3/collab-msg/messages/{m_bob_shared['id']}/reactions", json={"emoji": "👍"}
        )
        carol.post("/api/v3/collab-msg/presence", json={"status": "busy"})

        removed = cm_module.erase_user_data("alice")
        assert removed > 0
        assert "alice" not in cm_module._presence
        assert "bob" in cm_module._presence and "carol" in cm_module._presence
        assert not any(p["user_id"] == "alice" for p in cm_module._notification_prefs.values())
        assert any(p["user_id"] == "bob" for p in cm_module._notification_prefs.values())
        assert ch_alice_only_typing["id"] not in cm_module._typing
        assert list(cm_module._typing[ch_shared["id"]].keys()) == ["bob"]
        assert ch_alice_owned["id"] not in cm_module._channels
        assert m_alice_owned["id"] not in cm_module._messages
        assert dm_ch["id"] not in cm_module._channels
        assert "alice" not in cm_module._channels[ch_shared["id"]]["members"]
        assert "alice" not in cm_module._channels[ch_priv_survives["id"]]["invited"]
        assert "carol" in cm_module._channels[ch_priv_survives["id"]]["invited"]
        assert ch_priv_reaped_msgs["id"] not in cm_module._channels
        assert m_priv_reaped["id"] not in cm_module._messages
        assert ch_priv_reaped_empty["id"] not in cm_module._channels
        assert m_pinned["id"] not in cm_module._messages
        assert m_pinned["id"] not in cm_module._channels[ch_shared["id"]]["pinned_message_ids"]
        assert m_unpinned["id"] not in cm_module._messages
        assert "msg_orphan_alice" not in cm_module._messages
        assert cm_module._messages[m_bob_shared["id"]]["reactions"] == {
            "🎉": ["bob"],
            "👍": ["bob"],
        }
        assert cm_module.erase_user_data("alice") == 0
