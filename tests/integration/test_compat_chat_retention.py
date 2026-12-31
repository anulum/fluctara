# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Collaboration history, membership and presence limits
"""Exercise process retention on messaging and group chat routes."""

from __future__ import annotations

from fastapi.testclient import TestClient

from fluctara.api.v1 import communitycompat
from fluctara.privacy.compat_memory_erasure import erase_compat_memory_data
from tests.integration.retention_accounts import LARGE, accounts

_COLLAB = "/api/v3/collab-msg"
_CHANNELS = f"{_COLLAB}/channels"
_MESSAGES = f"{_COLLAB}/messages"
_PUBLIC = {"name": "Discussion", "channel_type": "public"}


def test_message_retirement_removes_the_pin_and_preserves_other_senders(client: TestClient) -> None:
    """A successful edit refreshes age. An oversized edit or reaction leaves the message intact."""
    with accounts(client) as (alice, bob):
        channel_id = alice.post(_CHANNELS, _PUBLIC)["id"]
        channel = f"{_CHANNELS}/{channel_id}"
        bob.post(f"{channel}/join")
        send = f"{channel}/messages"
        peer = bob.post(send, {"content": "Keep this"})["id"]
        ids = [alice.post(send, {"content": f"Entry {n}"})["id"] for n in range(50)]
        alice.post(f"{_MESSAGES}/{ids[1]}/pin")
        bob.post(f"{_MESSAGES}/{ids[1]}/reactions", {"emoji": "hello"})
        alice.request("PUT", f"{_MESSAGES}/{ids[0]}", {"content": "Revised"})
        alice.request("PUT", f"{_MESSAGES}/{ids[1]}", {"content": LARGE}, status=422)
        bob.post(f"{_MESSAGES}/{ids[1]}/reactions", {"emoji": LARGE}, status=422)
        alice.post(send, {"content": "Text", "reply_to": LARGE}, status=422)
        pinned = alice.get(f"{channel}/pins")["messages"]
        assert [m["content"] for m in pinned] == ["Entry 1"]
        assert pinned[0]["reactions"] == {"hello": [bob.user_id]}
        last = alice.post(send, {"content": "New"})["id"]
        visible = bob.get(f"{send}?limit=500")["messages"]
        assert [m["id"] for m in visible] == [peer, ids[0], *ids[2:], last]
        assert visible[1]["content"] == "Revised"
        assert bob.get(f"{channel}/pins")["count"] == 0
        alice.request("PUT", f"{_MESSAGES}/{ids[1]}", {"content": "Too late"}, status=404)


def test_channel_removal_takes_linked_records_from_both_accounts(client: TestClient) -> None:
    """A member's preferences, pins, reactions, typing and messages follow their room."""
    with accounts(client) as (alice, bob):
        own = bob.post(_CHANNELS, _PUBLIC)["id"]
        oldest = alice.post(_CHANNELS, _PUBLIC)["id"]
        channel = f"{_CHANNELS}/{oldest}"
        bob.post(f"{channel}/join")
        bob.post(f"{channel}/typing")
        msg = bob.post(f"{channel}/messages", {"content": "Hello"})["id"]
        bob.post(f"{_MESSAGES}/{msg}/pin")
        alice.post(f"{_MESSAGES}/{msg}/reactions", {"emoji": "wave"})
        for cid in [oldest, own]:
            bob.post(f"{_COLLAB}/notifications", {"channel_id": cid})
        for _ in range(15):
            alice.post(_CHANNELS, _PUBLIC)
        alice.post(_CHANNELS, {**_PUBLIC, "description": LARGE}, status=422)
        alice.post(f"{_COLLAB}/dm", {"user_b": LARGE}, status=422)
        assert alice.get(f"{channel}/typing")["typing_users"] == [bob.user_id]
        alice.post(_CHANNELS, _PUBLIC)
        bob.get(channel, status=404)
        bob.request("DELETE", f"{_MESSAGES}/{msg}", status=404)
        prefs = bob.get(f"{_COLLAB}/notifications/{bob.user_id}")["preferences"]
        assert [pref["channel_id"] for pref in prefs] == [own]


def test_pins_and_reactions_displace_only_the_callers_earlier_choices(client: TestClient) -> None:
    """The sender owns the messages. Other members own their pins and reactions."""
    with accounts(client) as (alice, bob):
        cid = alice.post(_CHANNELS, _PUBLIC)["id"]
        channel = f"{_CHANNELS}/{cid}"
        bob.post(f"{channel}/join")
        ids = [alice.post(f"{channel}/messages", {"content": str(i)})["id"] for i in range(17)]
        alice.post(f"{_MESSAGES}/{ids[0]}/reactions", {"emoji": "yes"})
        for mid in ids:
            bob.post(f"{_MESSAGES}/{mid}/pin")
            bob.post(f"{_MESSAGES}/{mid}/reactions", {"emoji": "yes"})
        assert [m["id"] for m in bob.get(f"{channel}/pins")["messages"]] == ids[1:]
        messages = alice.get(f"{channel}/messages")["messages"]
        assert messages[0]["reactions"] == {"yes": [alice.user_id]}
        assert messages[1]["reactions"] == {"yes": [bob.user_id]}
        erase_compat_memory_data(bob.user_id)
        assert alice.get(f"{channel}/pins")["count"] == 0
        remaining = alice.get(f"{channel}/messages")["messages"]
        assert remaining[0]["reactions"] == {"yes": [alice.user_id]}
        assert all(not message["reactions"] for message in remaining[1:])
        assert alice.post(f"{channel}/leave")["left"]
        assert alice.post(f"{channel}/join")["joined"]
        assert alice.get(channel)["members"] == [alice.user_id]


def test_public_joins_and_typing_are_bounded_across_creators(client: TestClient) -> None:
    """Leaving a room through the membership limit drops the typing marker too."""
    with accounts(client) as (alice, bob), accounts(client) as (carol, _):
        first, second = [bob.post(_CHANNELS, _PUBLIC)["id"] for _ in range(2)]
        others = [carol.post(_CHANNELS, _PUBLIC)["id"] for _ in range(16)]
        for cid in [first, *others]:
            alice.post(f"{_CHANNELS}/{cid}/typing")
        assert bob.get(f"{_CHANNELS}/{first}/typing")["typing_users"] == []
        for cid in [second, *others]:
            alice.post(f"{_CHANNELS}/{cid}/join")
            if cid == second:
                alice.post(f"{_CHANNELS}/{cid}/typing")
        assert alice.user_id not in bob.get(f"{_CHANNELS}/{second}")["members"]
        assert bob.get(f"{_CHANNELS}/{second}/typing")["typing_users"] == []
        assert alice.user_id in carol.get(f"{_CHANNELS}/{others[0]}")["members"]


def test_invitations_and_notification_preferences_have_independent_windows(
    client: TestClient,
) -> None:
    """Refusing an oversized preference leaves all prior entries unchanged."""
    with accounts(client) as (alice, bob):
        cid = alice.post(_CHANNELS, {"name": "Meeting", "channel_type": "private"})["id"]
        channel = f"{_CHANNELS}/{cid}"
        notifications = f"{_COLLAB}/notifications"
        targets = [bob.user_id, *(f"other-{n}" for n in range(16))]
        for target in targets:
            alice.post(f"{channel}/invitations", {"user_id": target})
            alice.post(notifications, {"channel_id": target})
        assert list(alice.get(channel)["invited"]) == targets[1:]
        bob.post(f"{channel}/join", status=404)
        alice.post(notifications, {"channel_id": targets[1], "muted_until": LARGE}, status=422)
        prefs = alice.get(f"{notifications}/{alice.user_id}")["preferences"]
        assert [p["channel_id"] for p in prefs] == targets[1:]
        assert prefs[0]["muted_until"] is None


def test_presence_replacement_checks_the_complete_value(client: TestClient) -> None:
    """A large replacement does not change status, text or time."""
    with accounts(client) as (alice, _):
        path = f"{_COLLAB}/presence"
        previous = alice.post(path, {"status": "online", "status_text": "Working"})
        alice.post(path, {"status": "away", "status_text": LARGE}, status=422)
        assert alice.get(f"{path}/{alice.user_id}") == previous


def test_group_chat_keeps_one_thousand_messages_per_room_and_per_sender(client: TestClient) -> None:
    """One busy room can trim a different author's message, and one author can fill two rooms."""
    rooms = "/api/v3/community/sessions"
    with accounts(client) as (alice, bob):
        first, busy = [
            alice.post(rooms, {"title": name, "protocol": {}})["session"]["session_id"]
            for name in ("Quiet", "Busy")
        ]
        bob.post(f"{rooms}/{busy}/join", {})
        bob.post(f"{rooms}/{busy}/chat", {"content": "First in this room"})
        alice.post(f"{rooms}/{first}/chat", {"content": "First from this sender"})
        for n in range(1_000):
            alice.post(f"{rooms}/{busy}/chat", {"content": str(n)})
        assert not alice.get(f"{rooms}/{first}/chat")["messages"]
        recent = bob.get(f"{rooms}/{busy}/chat?limit=500")["messages"]
        assert [m["content"] for m in recent] == [str(n) for n in range(500, 1_000)]
        # The guest has one membership left. The host has two rooms and 1,000 messages.
        assert communitycompat.erase_user_data(bob.user_id) == 1
        assert communitycompat.erase_user_data(alice.user_id) == 1_002
