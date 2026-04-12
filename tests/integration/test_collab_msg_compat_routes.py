# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 57 Collaboration / Messaging Compat Routes Tests
"""Integration tests for the 26 /api/v3/collab-msg/* compat routes."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.collabmsgcompat as cm_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    cm_module._channels.clear()
    cm_module._messages.clear()
    cm_module._channel_messages.clear()
    cm_module._presence.clear()
    cm_module._notification_prefs.clear()
    cm_module._typing.clear()


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------


def _create_channel(
    client: TestClient,
    *,
    name: str = "general",
    channel_type: str = "public",
    created_by: str = "alice",
    description: str = "team channel",
    members: list[str] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": name,
        "channel_type": channel_type,
        "created_by": created_by,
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
    sender_id: str = "alice",
    content: str = "hello world",
    message_type: str = "text",
    reply_to: str | None = None,
) -> dict[str, Any]:
    r = client.post(
        f"/api/v3/collab-msg/channels/{channel_id}/messages",
        json={
            "sender_id": sender_id,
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
    def test_status_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/collab-msg/status").json()
        assert body["status"] == "operational"
        assert body["phase"] == 57
        assert body["total_channels"] == 0
        assert body["active_channels"] == 0
        assert body["total_messages"] == 0
        assert body["online_users"] == 0

    def test_status_counts_active_and_messages(self, client: TestClient) -> None:
        ch = _create_channel(client)
        _send_message(client, ch["id"])
        # Mark a second channel as archived to verify active_channels filter.
        ch2 = _create_channel(client, name="archived")
        client.post(f"/api/v3/collab-msg/channels/{ch2['id']}/archive")
        # Set a user online to verify online_users counter.
        client.post(
            "/api/v3/collab-msg/presence",
            json={"user_id": "alice", "status": "online"},
        )
        body = client.get("/api/v3/collab-msg/status").json()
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
        # creator is appended if missing
        assert "alice" in body["members"]
        assert set(body["members"]) == {"alice", "bob", "carol"}

    def test_create_with_creator_in_members_no_dup(self, client: TestClient) -> None:
        body = _create_channel(client, members=["alice", "bob"])
        assert body["members"].count("alice") == 1

    def test_create_invalid_channel_type_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/collab-msg/channels",
            json={"name": "x", "channel_type": "BOGUS", "created_by": "alice"},
        )
        assert r.status_code == 400

    def test_create_missing_required_422(self, client: TestClient) -> None:
        r = client.post("/api/v3/collab-msg/channels", json={"name": "x"})
        assert r.status_code == 422

    def test_create_empty_name_422(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/collab-msg/channels",
            json={"name": "", "channel_type": "public", "created_by": "alice"},
        )
        assert r.status_code == 422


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
        ch1 = _create_channel(client, name="c1", created_by="alice")
        _create_channel(client, name="c2", created_by="bob")
        # bob joins ch1
        client.post(f"/api/v3/collab-msg/channels/{ch1['id']}/join", params={"user_id": "bob"})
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
        ch = _create_channel(client)
        r = client.post(f"/api/v3/collab-msg/channels/{ch['id']}/join", params={"user_id": "bob"})
        assert r.status_code == 200
        body = r.json()
        assert body["joined"] is True
        ch_info = client.get(f"/api/v3/collab-msg/channels/{ch['id']}").json()
        assert "bob" in ch_info["members"]

    def test_join_already_member_idempotent(self, client: TestClient) -> None:
        ch = _create_channel(client)
        r = client.post(
            f"/api/v3/collab-msg/channels/{ch['id']}/join",
            params={"user_id": "alice"},
        )
        assert r.status_code == 200
        ch_info = client.get(f"/api/v3/collab-msg/channels/{ch['id']}").json()
        assert ch_info["members"].count("alice") == 1

    def test_join_missing_404(self, client: TestClient) -> None:
        r = client.post("/api/v3/collab-msg/channels/ch_missing/join", params={"user_id": "bob"})
        assert r.status_code == 404

    def test_join_archived_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        client.post(f"/api/v3/collab-msg/channels/{ch['id']}/archive")
        r = client.post(f"/api/v3/collab-msg/channels/{ch['id']}/join", params={"user_id": "bob"})
        assert r.status_code == 400

    def test_join_direct_400(self, client: TestClient) -> None:
        dm = client.post("/api/v3/collab-msg/dm", json={"user_a": "alice", "user_b": "bob"}).json()
        r = client.post(
            f"/api/v3/collab-msg/channels/{dm['id']}/join",
            params={"user_id": "carol"},
        )
        assert r.status_code == 400


class TestLeaveChannel:
    def test_leave_success(self, client: TestClient) -> None:
        ch = _create_channel(client)
        client.post(f"/api/v3/collab-msg/channels/{ch['id']}/join", params={"user_id": "bob"})
        r = client.post(
            f"/api/v3/collab-msg/channels/{ch['id']}/leave",
            params={"user_id": "bob"},
        )
        assert r.status_code == 200
        ch_info = client.get(f"/api/v3/collab-msg/channels/{ch['id']}").json()
        assert "bob" not in ch_info["members"]

    def test_leave_not_member_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        r = client.post(
            f"/api/v3/collab-msg/channels/{ch['id']}/leave",
            params={"user_id": "ghost"},
        )
        assert r.status_code == 400

    def test_leave_missing_channel_404(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/collab-msg/channels/ch_missing/leave",
            params={"user_id": "alice"},
        )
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
        body = client.post(
            "/api/v3/collab-msg/dm", json={"user_a": "alice", "user_b": "bob"}
        ).json()
        assert body["channel_type"] == "direct"
        assert set(body["members"]) == {"alice", "bob"}

    def test_dm_returns_existing(self, client: TestClient) -> None:
        first = client.post(
            "/api/v3/collab-msg/dm", json={"user_a": "alice", "user_b": "bob"}
        ).json()
        second = client.post(
            "/api/v3/collab-msg/dm", json={"user_a": "alice", "user_b": "bob"}
        ).json()
        assert first["id"] == second["id"]

    def test_dm_reverse_user_order_returns_existing(self, client: TestClient) -> None:
        first = client.post(
            "/api/v3/collab-msg/dm", json={"user_a": "alice", "user_b": "bob"}
        ).json()
        second = client.post(
            "/api/v3/collab-msg/dm", json={"user_a": "bob", "user_b": "alice"}
        ).json()
        assert first["id"] == second["id"]

    def test_dm_skips_non_matching_channels_in_loop(self, client: TestClient) -> None:
        # Seed a regular public channel + a DM with different members so the
        # lookup loop must iterate past at least one non-matching entry
        # before reaching the candidate. Exercises the "False" branch of the
        # condition inside the for-loop (368->367 in coverage).
        _create_channel(client, name="general")
        client.post("/api/v3/collab-msg/dm", json={"user_a": "carol", "user_b": "dan"})
        first = client.post(
            "/api/v3/collab-msg/dm", json={"user_a": "alice", "user_b": "bob"}
        ).json()
        second = client.post(
            "/api/v3/collab-msg/dm", json={"user_a": "alice", "user_b": "bob"}
        ).json()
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
            json={"sender_id": "alice", "content": "hi", "message_type": "BOGUS"},
        )
        assert r.status_code == 400

    def test_send_missing_channel_404(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/collab-msg/channels/ch_missing/messages",
            json={"sender_id": "alice", "content": "hi"},
        )
        assert r.status_code == 404

    def test_send_archived_channel_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        client.post(f"/api/v3/collab-msg/channels/{ch['id']}/archive")
        r = client.post(
            f"/api/v3/collab-msg/channels/{ch['id']}/messages",
            json={"sender_id": "alice", "content": "hi"},
        )
        assert r.status_code == 400

    def test_send_non_member_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        r = client.post(
            f"/api/v3/collab-msg/channels/{ch['id']}/messages",
            json={"sender_id": "ghost", "content": "hi"},
        )
        assert r.status_code == 400

    def test_send_empty_content_422(self, client: TestClient) -> None:
        ch = _create_channel(client)
        r = client.post(
            f"/api/v3/collab-msg/channels/{ch['id']}/messages",
            json={"sender_id": "alice", "content": ""},
        )
        assert r.status_code == 422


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
        client.delete(f"/api/v3/collab-msg/messages/{m['id']}", params={"sender_id": "alice"})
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
        client.delete(f"/api/v3/collab-msg/messages/{m['id']}", params={"sender_id": "alice"})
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
            json={"sender_id": "alice", "content": "edited"},
        )
        assert r.status_code == 200
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/messages").json()
        assert body["messages"][0]["content"] == "edited"
        assert body["messages"][0]["edited"] is True

    def test_edit_missing_404(self, client: TestClient) -> None:
        r = client.put(
            "/api/v3/collab-msg/messages/msg_missing",
            json={"sender_id": "alice", "content": "x"},
        )
        assert r.status_code == 404

    def test_edit_wrong_sender_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        r = client.put(
            f"/api/v3/collab-msg/messages/{m['id']}",
            json={"sender_id": "ghost", "content": "x"},
        )
        assert r.status_code == 400

    def test_edit_deleted_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        client.delete(f"/api/v3/collab-msg/messages/{m['id']}", params={"sender_id": "alice"})
        r = client.put(
            f"/api/v3/collab-msg/messages/{m['id']}",
            json={"sender_id": "alice", "content": "x"},
        )
        assert r.status_code == 400


class TestDeleteMessage:
    def test_delete_success(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        r = client.delete(f"/api/v3/collab-msg/messages/{m['id']}", params={"sender_id": "alice"})
        assert r.status_code == 200

    def test_delete_missing_404(self, client: TestClient) -> None:
        r = client.delete("/api/v3/collab-msg/messages/msg_missing", params={"sender_id": "alice"})
        assert r.status_code == 404

    def test_delete_wrong_sender_400(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        r = client.delete(f"/api/v3/collab-msg/messages/{m['id']}", params={"sender_id": "ghost"})
        assert r.status_code == 400


# -----------------------------------------------------------------------------
# Reactions
# -----------------------------------------------------------------------------


class TestReactions:
    def test_add_reaction_new_emoji(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        r = client.post(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            json={"user_id": "bob", "emoji": "🎉"},
        )
        assert r.status_code == 200

    def test_add_reaction_duplicate_user_idempotent(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        for _ in range(2):
            client.post(
                f"/api/v3/collab-msg/messages/{m['id']}/reactions",
                json={"user_id": "bob", "emoji": "🎉"},
            )
        # Inspect state directly
        msg = cm_module._messages[m["id"]]
        assert msg["reactions"]["🎉"] == ["bob"]

    def test_add_reaction_existing_emoji_new_user(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        for user in ("bob", "carol"):
            client.post(
                f"/api/v3/collab-msg/messages/{m['id']}/reactions",
                json={"user_id": user, "emoji": "🎉"},
            )
        msg = cm_module._messages[m["id"]]
        assert set(msg["reactions"]["🎉"]) == {"bob", "carol"}

    def test_add_reaction_missing_message_404(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/collab-msg/messages/msg_missing/reactions",
            json={"user_id": "bob", "emoji": "🎉"},
        )
        assert r.status_code == 404

    def test_add_reaction_deleted_404(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        client.delete(f"/api/v3/collab-msg/messages/{m['id']}", params={"sender_id": "alice"})
        r = client.post(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            json={"user_id": "bob", "emoji": "🎉"},
        )
        assert r.status_code == 404

    def test_remove_reaction_clears_bucket_when_last(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        client.post(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            json={"user_id": "bob", "emoji": "🎉"},
        )
        r = client.delete(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            params={"user_id": "bob", "emoji": "🎉"},
        )
        assert r.status_code == 200
        msg = cm_module._messages[m["id"]]
        assert "🎉" not in msg["reactions"]

    def test_remove_reaction_keeps_bucket_when_others_remain(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        for user in ("bob", "carol"):
            client.post(
                f"/api/v3/collab-msg/messages/{m['id']}/reactions",
                json={"user_id": user, "emoji": "🎉"},
            )
        client.delete(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            params={"user_id": "bob", "emoji": "🎉"},
        )
        msg = cm_module._messages[m["id"]]
        assert msg["reactions"]["🎉"] == ["carol"]

    def test_remove_reaction_unknown_emoji_404(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        r = client.delete(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            params={"user_id": "bob", "emoji": "🎉"},
        )
        assert r.status_code == 404

    def test_remove_reaction_user_not_in_bucket_404(self, client: TestClient) -> None:
        ch = _create_channel(client)
        m = _send_message(client, ch["id"])
        client.post(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            json={"user_id": "bob", "emoji": "🎉"},
        )
        r = client.delete(
            f"/api/v3/collab-msg/messages/{m['id']}/reactions",
            params={"user_id": "carol", "emoji": "🎉"},
        )
        assert r.status_code == 404

    def test_remove_reaction_missing_message_404(self, client: TestClient) -> None:
        r = client.delete(
            "/api/v3/collab-msg/messages/msg_missing/reactions",
            params={"user_id": "bob", "emoji": "🎉"},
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
        client.delete(f"/api/v3/collab-msg/messages/{m['id']}", params={"sender_id": "alice"})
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
            json={"user_id": "alice", "status": "online", "status_text": "coding"},
        ).json()
        assert body["status"] == "online"
        assert body["status_text"] == "coding"
        assert body["user_id"] == "alice"

    def test_set_presence_updates_existing(self, client: TestClient) -> None:
        client.post(
            "/api/v3/collab-msg/presence",
            json={"user_id": "alice", "status": "online"},
        )
        body = client.post(
            "/api/v3/collab-msg/presence",
            json={"user_id": "alice", "status": "away", "status_text": "afk"},
        ).json()
        assert body["status"] == "away"
        assert body["status_text"] == "afk"

    def test_set_presence_invalid_status_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/collab-msg/presence",
            json={"user_id": "alice", "status": "BOGUS"},
        )
        assert r.status_code == 400

    def test_get_presence_existing(self, client: TestClient) -> None:
        client.post(
            "/api/v3/collab-msg/presence",
            json={"user_id": "alice", "status": "busy"},
        )
        body = client.get("/api/v3/collab-msg/presence/alice").json()
        assert body["status"] == "busy"

    def test_get_presence_missing_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/collab-msg/presence/ghost")
        assert r.status_code == 404

    def test_get_channel_presence(self, client: TestClient) -> None:
        ch = _create_channel(client)
        client.post(f"/api/v3/collab-msg/channels/{ch['id']}/join", params={"user_id": "bob"})
        client.post(
            "/api/v3/collab-msg/presence",
            json={"user_id": "alice", "status": "online"},
        )
        client.post(
            "/api/v3/collab-msg/presence",
            json={"user_id": "bob", "status": "away"},
        )
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/presence").json()
        assert body["count"] == 2
        statuses = {p["user_id"]: p["status"] for p in body["presence"]}
        assert statuses == {"alice": "online", "bob": "away"}

    def test_get_channel_presence_missing_channel_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/collab-msg/channels/ch_missing/presence")
        assert r.status_code == 404

    def test_get_channel_presence_skips_users_without_record(self, client: TestClient) -> None:
        ch = _create_channel(client)
        client.post(f"/api/v3/collab-msg/channels/{ch['id']}/join", params={"user_id": "bob"})
        # Only alice has a presence record.
        client.post(
            "/api/v3/collab-msg/presence",
            json={"user_id": "alice", "status": "online"},
        )
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/presence").json()
        assert body["count"] == 1
        assert body["presence"][0]["user_id"] == "alice"


# -----------------------------------------------------------------------------
# Typing indicators
# -----------------------------------------------------------------------------


class TestTyping:
    def test_set_and_get_typing(self, client: TestClient) -> None:
        ch = _create_channel(client)
        r = client.post(
            f"/api/v3/collab-msg/channels/{ch['id']}/typing",
            json={"user_id": "alice"},
        )
        assert r.status_code == 200
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/typing").json()
        assert "alice" in body["typing_users"]

    def test_set_typing_missing_channel_404(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/collab-msg/channels/ch_missing/typing",
            json={"user_id": "alice"},
        )
        assert r.status_code == 404

    def test_clear_typing_existing(self, client: TestClient) -> None:
        ch = _create_channel(client)
        client.post(
            f"/api/v3/collab-msg/channels/{ch['id']}/typing",
            json={"user_id": "alice"},
        )
        r = client.delete(
            f"/api/v3/collab-msg/channels/{ch['id']}/typing",
            params={"user_id": "alice"},
        )
        assert r.status_code == 200
        body = client.get(f"/api/v3/collab-msg/channels/{ch['id']}/typing").json()
        assert "alice" not in body["typing_users"]

    def test_clear_typing_no_bucket_noop(self, client: TestClient) -> None:
        ch = _create_channel(client)
        r = client.delete(
            f"/api/v3/collab-msg/channels/{ch['id']}/typing",
            params={"user_id": "alice"},
        )
        # No bucket exists for this channel; clear is silent.
        assert r.status_code == 200

    def test_clear_typing_user_not_in_bucket_noop(self, client: TestClient) -> None:
        ch = _create_channel(client)
        client.post(
            f"/api/v3/collab-msg/channels/{ch['id']}/typing",
            json={"user_id": "alice"},
        )
        r = client.delete(
            f"/api/v3/collab-msg/channels/{ch['id']}/typing",
            params={"user_id": "ghost"},
        )
        # User wasn't typing; clear is silent.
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
            json={"user_id": "alice", "channel_id": "ch_x"},
        ).json()
        assert body["level"] == "all"
        assert body["muted_until"] is None

    def test_set_pref_with_level_and_mute(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/collab-msg/notifications",
            json={
                "user_id": "alice",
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
                json={
                    "user_id": "alice",
                    "channel_id": "ch_x",
                    "level": level,
                },
            )
        body = client.get("/api/v3/collab-msg/notifications/alice").json()
        assert body["count"] == 1
        assert body["preferences"][0]["level"] == "none"

    def test_set_pref_invalid_level_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/collab-msg/notifications",
            json={
                "user_id": "alice",
                "channel_id": "ch_x",
                "level": "BOGUS",
            },
        )
        assert r.status_code == 400

    def test_get_user_prefs_filters_by_user(self, client: TestClient) -> None:
        for user in ("alice", "alice", "bob"):
            client.post(
                "/api/v3/collab-msg/notifications",
                json={
                    "user_id": user,
                    "channel_id": f"ch_{user}_1",
                    "level": "all",
                },
            )
        body = client.get("/api/v3/collab-msg/notifications/alice").json()
        assert body["count"] == 1  # one unique (alice, ch_alice_1) key
        assert body["preferences"][0]["user_id"] == "alice"

    def test_get_user_prefs_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/collab-msg/notifications/ghost").json()
        assert body == {"preferences": [], "count": 0}
