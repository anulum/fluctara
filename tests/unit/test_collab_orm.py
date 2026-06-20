# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Collab ORM
"""Tests for the persistence-backed collaboration engine.

Covers channel CRUD with membership join/leave (including the already-member
and not-member paths), archiving, topic setting, message send/edit/delete with
threading and search, reactions with the already-reacted and removal paths,
pin/unpin, presence, typing, notification preferences with the default
fallback, and the not-found returns for every channel and message operation.
Uses the in-memory persistence backend (db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.collab.orm_engine import ORMCollabEngine


def _eng() -> ORMCollabEngine:
    return ORMCollabEngine(db=None)


class TestChannels:
    def test_create_and_get(self):
        eng = _eng()
        channel = eng.create_channel("general", creator_id="u1", topic="hi")
        fetched = eng.get_channel(channel["channel_id"])
        assert fetched["name"] == "general"
        assert "u1" in fetched["members"]

    def test_list_with_user_filter(self):
        eng = _eng()
        eng.create_channel("a", creator_id="u1")
        eng.create_channel("b", creator_id="u2")
        assert len(eng.list_channels("u1")) == 1
        assert len(eng.list_channels()) == 2

    def test_join_and_idempotent(self):
        eng = _eng()
        channel = eng.create_channel("a", creator_id="u1")
        cid = channel["channel_id"]
        eng.join_channel(cid, "u2")
        eng.join_channel(cid, "u2")  # already a member
        assert eng.get_channel(cid)["members"].count("u2") == 1

    def test_leave_and_non_member(self):
        eng = _eng()
        channel = eng.create_channel("a", creator_id="u1")
        cid = channel["channel_id"]
        eng.leave_channel(cid, "ghost")  # not a member — no error
        eng.leave_channel(cid, "u1")
        assert "u1" not in eng.get_channel(cid)["members"]

    def test_archive(self):
        eng = _eng()
        channel = eng.create_channel("a")
        archived = eng.archive_channel(channel["channel_id"])
        assert archived["archived"] is True

    def test_set_topic(self):
        eng = _eng()
        channel = eng.create_channel("a")
        updated = eng.set_topic(channel["channel_id"], "new topic")
        assert updated["topic"] == "new topic"


class TestChannelNotFound:
    def test_missing_channel_operations(self):
        eng = _eng()
        assert eng.get_channel("nope") is None
        assert eng.join_channel("nope", "u1") is None
        assert eng.leave_channel("nope", "u1") is None
        assert eng.archive_channel("nope") is None
        assert eng.set_topic("nope", "t") is None
        assert eng.send_message("nope", "u1", "hi") is None


class TestMessages:
    def _channel(self, eng) -> str:
        return eng.create_channel("a", creator_id="u1")["channel_id"]

    def test_send_and_get(self):
        eng = _eng()
        cid = self._channel(eng)
        msg = eng.send_message(cid, "u1", "hello")
        assert msg["content"] == "hello"
        assert len(eng.get_messages(cid)) == 1

    def test_thread_filter(self):
        eng = _eng()
        cid = self._channel(eng)
        eng.send_message(cid, "u1", "root")
        eng.send_message(cid, "u1", "reply", thread_id="t1")
        threaded = eng.get_messages(cid, thread_id="t1")
        assert len(threaded) == 1
        assert threaded[0]["content"] == "reply"

    def test_edit(self):
        eng = _eng()
        cid = self._channel(eng)
        msg = eng.send_message(cid, "u1", "old")
        edited = eng.edit_message(msg["message_id"], "new")
        assert edited["content"] == "new"
        assert edited["edited"] is True

    def test_delete(self):
        eng = _eng()
        cid = self._channel(eng)
        msg = eng.send_message(cid, "u1", "x")
        assert eng.delete_message(msg["message_id"]) is True
        assert eng.get_messages(cid) == []

    def test_search_with_and_without_channel(self):
        eng = _eng()
        cid = self._channel(eng)
        eng.send_message(cid, "u1", "find the keyword here")
        assert len(eng.search_messages("keyword", channel_id=cid)) == 1
        assert len(eng.search_messages("keyword")) == 1
        assert eng.search_messages("absent") == []


class TestReactions:
    def _message(self, eng) -> str:
        cid = eng.create_channel("a", creator_id="u1")["channel_id"]
        return eng.send_message(cid, "u1", "hi")["message_id"]

    def test_add_and_idempotent(self):
        eng = _eng()
        mid = self._message(eng)
        eng.add_reaction(mid, "u1", "👍")
        eng.add_reaction(mid, "u1", "👍")  # already reacted
        msg = eng.add_reaction(mid, "u2", "👍")
        assert sorted(msg["reactions"]["👍"]) == ["u1", "u2"]

    def test_remove(self):
        eng = _eng()
        mid = self._message(eng)
        eng.add_reaction(mid, "u1", "👍")
        msg = eng.remove_reaction(mid, "u1", "👍")
        assert "u1" not in msg["reactions"]["👍"]

    def test_remove_absent_reaction_is_noop(self):
        eng = _eng()
        mid = self._message(eng)
        msg = eng.remove_reaction(mid, "u1", "❤️")  # emoji never added
        assert msg is not None

    def test_pin_and_unpin(self):
        eng = _eng()
        mid = self._message(eng)
        assert eng.pin_message(mid)["pinned"] is True
        assert eng.unpin_message(mid)["pinned"] is False


class TestMessageNotFound:
    def test_missing_message_operations(self):
        eng = _eng()
        assert eng.edit_message("nope", "x") is None
        assert eng.delete_message("nope") is False
        assert eng.add_reaction("nope", "u1", "👍") is None
        assert eng.remove_reaction("nope", "u1", "👍") is None
        assert eng.pin_message("nope") is None
        assert eng.unpin_message("nope") is None


class TestPresence:
    def test_update_get_list(self):
        eng = _eng()
        eng.update_presence("u1", "online")
        assert eng.get_presence("u1")["status"] == "online"
        assert len(eng.list_presence()) == 1

    def test_get_missing_presence(self):
        assert _eng().get_presence("nobody") is None


class TestTyping:
    def test_set_clear_get(self):
        eng = _eng()
        cid = eng.create_channel("a")["channel_id"]
        eng.set_typing(cid, "u1")
        assert len(eng.get_typing(cid)["users"]) == 1
        assert eng.clear_typing(cid, "u1") == {"cleared": True}
        assert eng.get_typing(cid)["users"] == []


class TestNotificationPrefs:
    def test_set_and_get(self):
        eng = _eng()
        cid = eng.create_channel("a")["channel_id"]
        eng.set_notification_pref("u1", cid, level="mentions")
        assert eng.get_notification_pref("u1", cid)["level"] == "mentions"

    def test_get_default_when_unset(self):
        eng = _eng()
        pref = eng.get_notification_pref("u1", "c1")
        assert pref["level"] == "all"

    def test_list_for_user(self):
        eng = _eng()
        cid = eng.create_channel("a")["channel_id"]
        eng.set_notification_pref("u1", cid)
        assert len(eng.list_notification_prefs("u1")) == 1
