# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Collab ORM
"""Tests for the persistence-backed collaboration workspace.

Covers channel CRUD with membership join/leave (including the already-member
and not-member paths), archiving, topic setting, message send/edit/delete with
threading and search, reactions with the already-reacted and removal paths,
pin/unpin, presence, typing, notification preferences with the default
fallback, and the not-found returns for every channel and message operation.
Uses the in-memory persistence backend (db=None); no Rust path.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, cast

import pytest

from fluctara.collab.orm_workspace import CollabForbidden, ORMCollabWorkspace
from tests.unit._optional import must


def _eng() -> ORMCollabWorkspace:
    return ORMCollabWorkspace(db=None)


class TestChannels:
    def test_create_and_get(self) -> None:
        eng = _eng()
        channel = eng.create_channel("general", creator_id="u1", topic="hi")
        fetched = eng.get_channel(channel["channel_id"])
        assert must(fetched)["name"] == "general"
        assert "u1" in must(fetched)["members"]

    def test_list_with_user_filter(self) -> None:
        eng = _eng()
        eng.create_channel("a", creator_id="u1")
        eng.create_channel("b", creator_id="u2")
        assert len(eng.list_channels("u1")) == 1
        assert len(eng.list_channels()) == 2

    def test_join_and_idempotent(self) -> None:
        eng = _eng()
        channel = eng.create_channel("a", creator_id="u1")
        cid = channel["channel_id"]
        eng.join_channel(cid, "u2")
        eng.join_channel(cid, "u2")  # already a member
        assert must(eng.get_channel(cid))["members"].count("u2") == 1

    def test_leave_and_non_member(self) -> None:
        eng = _eng()
        channel = eng.create_channel("a", creator_id="u1")
        cid = channel["channel_id"]
        eng.leave_channel(cid, "ghost")  # not a member — no error
        eng.leave_channel(cid, "u1")
        assert "u1" not in must(eng.get_channel(cid))["members"]

    def test_archive(self) -> None:
        eng = _eng()
        channel = eng.create_channel("a")
        archived = eng.archive_channel(channel["channel_id"])
        assert must(archived)["archived"] is True

    def test_set_topic(self) -> None:
        eng = _eng()
        channel = eng.create_channel("a")
        updated = eng.set_topic(channel["channel_id"], "new topic")
        assert must(updated)["topic"] == "new topic"


class TestChannelNotFound:
    def test_missing_channel_operations(self) -> None:
        eng = _eng()
        assert eng.get_channel("nope") is None
        assert eng.join_channel("nope", "u1") is None
        assert eng.leave_channel("nope", "u1") is None
        assert eng.archive_channel("nope") is None
        assert eng.set_topic("nope", "t") is None
        assert eng.send_message("nope", "u1", "hi") is None


class TestMessages:
    def _channel(self, eng: Any) -> str:
        return cast("str", eng.create_channel("a", creator_id="u1")["channel_id"])

    def test_send_and_get(self) -> None:
        eng = _eng()
        cid = self._channel(eng)
        msg = eng.send_message(cid, "u1", "hello")
        assert must(msg)["content"] == "hello"
        assert len(eng.get_messages(cid)) == 1

    def test_thread_filter(self) -> None:
        eng = _eng()
        cid = self._channel(eng)
        eng.send_message(cid, "u1", "root")
        eng.send_message(cid, "u1", "reply", thread_id="t1")
        threaded = eng.get_messages(cid, thread_id="t1")
        assert len(threaded) == 1
        assert threaded[0]["content"] == "reply"

    def test_edit(self) -> None:
        eng = _eng()
        cid = self._channel(eng)
        msg = eng.send_message(cid, "u1", "old")
        edited = eng.edit_message(must(msg)["message_id"], "new")
        assert must(edited)["content"] == "new"
        assert must(edited)["edited"] is True

    def test_delete(self) -> None:
        eng = _eng()
        cid = self._channel(eng)
        msg = eng.send_message(cid, "u1", "x")
        assert eng.delete_message(must(msg)["message_id"]) is True
        assert eng.get_messages(cid) == []

    def test_search_with_and_without_channel(self) -> None:
        eng = _eng()
        cid = self._channel(eng)
        eng.send_message(cid, "u1", "find the keyword here")
        assert len(eng.search_messages("keyword", channel_id=cid)) == 1
        assert len(eng.search_messages("keyword")) == 1
        assert eng.search_messages("absent") == []


class TestReactions:
    def _message(self, eng: Any) -> str:
        cid = eng.create_channel("a", creator_id="u1")["channel_id"]
        return cast("str", eng.send_message(cid, "u1", "hi")["message_id"])

    def test_add_and_idempotent(self) -> None:
        eng = _eng()
        mid = self._message(eng)
        eng.add_reaction(mid, "u1", "👍")
        eng.add_reaction(mid, "u1", "👍")  # already reacted
        msg = eng.add_reaction(mid, "u2", "👍")
        assert sorted(must(msg)["reactions"]["👍"]) == ["u1", "u2"]

    def test_remove(self) -> None:
        eng = _eng()
        mid = self._message(eng)
        eng.add_reaction(mid, "u1", "👍")
        msg = eng.remove_reaction(mid, "u1", "👍")
        assert "u1" not in must(msg)["reactions"]["👍"]

    def test_remove_absent_reaction_is_noop(self) -> None:
        """Removing an unrecorded emoji preserves the message and its other reactions."""
        eng = _eng()
        mid = self._message(eng)
        before = deepcopy(must(eng.add_reaction(mid, "u2", "👍")))
        msg = eng.remove_reaction(mid, "u1", "❤️")  # emoji never added
        assert msg == before
        assert must(msg)["reactions"] == {"👍": ["u2"]}
        assert eng.get_messages(before["channel_id"]) == [before]

    def test_pin_and_unpin(self) -> None:
        eng = _eng()
        mid = self._message(eng)
        assert must(eng.pin_message(mid))["pinned"] is True
        assert must(eng.unpin_message(mid))["pinned"] is False


class TestMessageNotFound:
    def test_missing_message_operations(self) -> None:
        eng = _eng()
        assert eng.edit_message("nope", "x") is None
        assert eng.delete_message("nope") is False
        assert eng.add_reaction("nope", "u1", "👍") is None
        assert eng.remove_reaction("nope", "u1", "👍") is None
        assert eng.pin_message("nope") is None
        assert eng.unpin_message("nope") is None


class TestPresence:
    def test_update_get_list(self) -> None:
        eng = _eng()
        eng.update_presence("u1", "online")
        assert must(eng.get_presence("u1"))["status"] == "online"
        assert len(eng.list_presence()) == 1

    def test_get_missing_presence(self) -> None:
        assert _eng().get_presence("nobody") is None


class TestTyping:
    def test_set_clear_get(self) -> None:
        eng = _eng()
        cid = eng.create_channel("a")["channel_id"]
        eng.set_typing(cid, "u1")
        assert len(eng.get_typing(cid)["users"]) == 1
        assert eng.clear_typing(cid, "u1") == {"cleared": True}
        assert eng.get_typing(cid)["users"] == []


class TestNotificationPrefs:
    def test_set_and_get(self) -> None:
        eng = _eng()
        cid = eng.create_channel("a")["channel_id"]
        eng.set_notification_pref("u1", cid, level="mentions")
        assert eng.get_notification_pref("u1", cid)["level"] == "mentions"

    def test_get_default_when_unset(self) -> None:
        eng = _eng()
        pref = eng.get_notification_pref("u1", "c1")
        assert pref["level"] == "all"

    def test_list_for_user(self) -> None:
        eng = _eng()
        cid = eng.create_channel("a")["channel_id"]
        eng.set_notification_pref("u1", cid)
        assert len(eng.list_notification_prefs("u1")) == 1


class TestAuthorisation:
    """Engine-level owner scoping via the opt-in ``caller_id`` parameter.

    Exercises the visibility model (public/announcement open, private confidential
    to members), the message-author and channel-creator/member mutation gates, and
    the shared-channel presence scoping — directly on the engine so the branches
    are covered independently of the HTTP surface. A trusted caller (``caller_id``
    omitted) keeps the original unscoped behaviour, checked throughout the suite.
    """

    def _private_with_msg(self, eng: ORMCollabWorkspace) -> tuple[str, str]:
        cid = eng.create_channel("secret", channel_type="private", creator_id="owner")["channel_id"]
        mid = must(eng.send_message(cid, "owner", "hush", caller_id="owner"))["message_id"]
        return cid, mid

    # --- Channel visibility ---

    def test_private_channel_invisible_to_outsider(self) -> None:
        eng = _eng()
        cid, _ = self._private_with_msg(eng)
        assert eng.get_channel(cid, "outsider") is None
        assert eng.get_channel(cid, "owner") is not None

    def test_public_channel_visible_to_all(self) -> None:
        eng = _eng()
        cid = eng.create_channel("open", channel_type="public", creator_id="owner")["channel_id"]
        assert eng.get_channel(cid, "outsider") is not None

    def test_announcement_type_is_open(self) -> None:
        eng = _eng()
        cid = eng.create_channel("news", channel_type="announcement", creator_id="owner")[
            "channel_id"
        ]
        assert eng.get_channel(cid, "outsider") is not None

    def test_get_messages_scoped(self) -> None:
        eng = _eng()
        cid, _ = self._private_with_msg(eng)
        assert eng.get_messages(cid, caller_id="outsider") == []
        assert len(eng.get_messages(cid, caller_id="owner")) == 1
        # trusted caller (no caller_id) sees the history unscoped
        assert len(eng.get_messages(cid)) == 1

    def test_search_scoped_to_visible_channels(self) -> None:
        eng = _eng()
        self._private_with_msg(eng)
        assert eng.search_messages("hush", caller_id="outsider") == []
        assert len(eng.search_messages("hush", caller_id="owner")) == 1
        assert len(eng.search_messages("hush")) == 1

    def test_get_typing_scoped(self) -> None:
        eng = _eng()
        cid, _ = self._private_with_msg(eng)
        eng.set_typing(cid, "owner", caller_id="owner")
        assert eng.get_typing(cid, "outsider")["users"] == []
        assert len(eng.get_typing(cid, "owner")["users"]) == 1

    # --- Message author gate ---

    def test_edit_requires_author(self) -> None:
        eng = _eng()
        cid = eng.create_channel("open", channel_type="public", creator_id="owner")["channel_id"]
        mid = must(eng.send_message(cid, "owner", "mine", caller_id="owner"))["message_id"]
        with pytest.raises(CollabForbidden):
            eng.edit_message(mid, "hacked", caller_id="intruder")
        assert must(eng.edit_message(mid, "fixed", caller_id="owner"))["content"] == "fixed"

    def test_edit_outsider_of_private_folds_to_none(self) -> None:
        eng = _eng()
        _, mid = self._private_with_msg(eng)
        # an outsider cannot even see the message's channel → 404, not 403
        assert eng.edit_message(mid, "x", caller_id="outsider") is None

    def test_delete_requires_author(self) -> None:
        eng = _eng()
        cid = eng.create_channel("open", channel_type="public", creator_id="owner")["channel_id"]
        mid = must(eng.send_message(cid, "owner", "mine", caller_id="owner"))["message_id"]
        with pytest.raises(CollabForbidden):
            eng.delete_message(mid, caller_id="intruder")
        assert eng.delete_message(mid, caller_id="owner") is True

    def test_delete_missing_and_invisible(self) -> None:
        eng = _eng()
        assert eng.delete_message("nope", caller_id="x") is False
        _, mid = self._private_with_msg(eng)
        assert eng.delete_message(mid, caller_id="outsider") is False

    # --- Channel mutation gates ---

    def test_send_requires_membership(self) -> None:
        eng = _eng()
        cid = eng.create_channel("open", channel_type="public", creator_id="owner")["channel_id"]
        with pytest.raises(CollabForbidden):
            eng.send_message(cid, "outsider", "hi", caller_id="outsider")
        eng.join_channel(cid, "outsider")
        assert eng.send_message(cid, "outsider", "hi", caller_id="outsider") is not None

    def test_send_private_outsider_folds_to_none(self) -> None:
        eng = _eng()
        cid, _ = self._private_with_msg(eng)
        assert eng.send_message(cid, "outsider", "hi", caller_id="outsider") is None

    def test_archive_requires_creator(self) -> None:
        eng = _eng()
        cid = eng.create_channel("open", channel_type="public", creator_id="owner")["channel_id"]
        with pytest.raises(CollabForbidden):
            eng.archive_channel(cid, caller_id="intruder")
        assert must(eng.archive_channel(cid, caller_id="owner"))["archived"] is True

    def test_set_topic_requires_membership(self) -> None:
        eng = _eng()
        cid = eng.create_channel("open", channel_type="public", creator_id="owner")["channel_id"]
        with pytest.raises(CollabForbidden):
            eng.set_topic(cid, "x", caller_id="intruder")
        assert must(eng.set_topic(cid, "ok", caller_id="owner"))["topic"] == "ok"

    def test_pin_requires_membership(self) -> None:
        eng = _eng()
        cid = eng.create_channel("open", channel_type="public", creator_id="owner")["channel_id"]
        mid = must(eng.send_message(cid, "owner", "m", caller_id="owner"))["message_id"]
        with pytest.raises(CollabForbidden):
            eng.pin_message(mid, caller_id="intruder")
        assert must(eng.pin_message(mid, caller_id="owner"))["pinned"] is True
        assert must(eng.unpin_message(mid, caller_id="owner"))["pinned"] is False

    def test_pin_missing_and_private_outsider(self) -> None:
        eng = _eng()
        assert eng.pin_message("nope", caller_id="x") is None
        _, mid = self._private_with_msg(eng)
        assert eng.pin_message(mid, caller_id="outsider") is None

    def test_reaction_scoped_to_visibility(self) -> None:
        eng = _eng()
        _, mid = self._private_with_msg(eng)
        assert eng.add_reaction(mid, "outsider", "👍", caller_id="outsider") is None
        assert eng.add_reaction(mid, "owner", "👍", caller_id="owner") is not None
        assert eng.remove_reaction(mid, "outsider", "👍", caller_id="outsider") is None
        assert eng.remove_reaction(mid, "owner", "👍", caller_id="owner") is not None

    def test_typing_write_scoped(self) -> None:
        eng = _eng()
        cid, _ = self._private_with_msg(eng)
        assert eng.set_typing(cid, "outsider", caller_id="outsider") is None
        assert eng.clear_typing(cid, "outsider", caller_id="outsider") is None
        assert eng.set_typing(cid, "owner", caller_id="owner") is not None

    # --- Presence scoping ---

    def test_presence_list_scoped_to_shared_channels(self) -> None:
        eng = _eng()
        eng.create_channel("other-team", channel_type="public", creator_id="stranger")
        cid = eng.create_channel("team", channel_type="public", creator_id="a")["channel_id"]
        eng.join_channel(cid, "b")
        for uid in ("a", "b", "stranger"):
            eng.update_presence(uid, "online")
        seen = {p["user_id"] for p in eng.list_presence(caller_id="a")}
        assert seen == {"a", "b"}
        assert len(eng.list_presence()) == 3

    def test_presence_get_scoped(self) -> None:
        eng = _eng()
        cid = eng.create_channel("team", channel_type="public", creator_id="a")["channel_id"]
        eng.join_channel(cid, "b")
        eng.update_presence("b", "online")
        eng.update_presence("stranger", "online")
        assert must(eng.get_presence("b", caller_id="a"))["status"] == "online"
        assert eng.get_presence("stranger", caller_id="a") is None
        assert eng.get_presence("a", caller_id="a") is None  # self, no record yet
