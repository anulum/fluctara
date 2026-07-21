# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Collab

from __future__ import annotations

import time

from tests.unit._perf_budget import perf_budget

from fluctara.collab.workspace import CollabWorkspace


def test_create_channel():
    eng = CollabWorkspace()
    ch = eng.create_channel("general", "public", "admin")
    assert ch.channel_id
    assert ch.name == "general"
    assert "admin" in ch.members


def test_get_channel():
    eng = CollabWorkspace()
    ch = eng.create_channel("dev", "private", "u1")
    result = eng.get_channel(ch.channel_id)
    assert result is not None
    assert result["name"] == "dev"
    assert eng.get_channel("nonexistent") is None


def test_join_and_leave_channel():
    eng = CollabWorkspace()
    ch = eng.create_channel("general", "public", "u1")
    eng.join_channel(ch.channel_id, "u2")
    result = eng.get_channel(ch.channel_id)
    assert "u2" in result["members"]
    eng.leave_channel(ch.channel_id, "u2")
    result = eng.get_channel(ch.channel_id)
    assert "u2" not in result["members"]


def test_archive_channel():
    eng = CollabWorkspace()
    ch = eng.create_channel("old", "public", "u1")
    eng.archive_channel(ch.channel_id)
    channels = eng.list_channels()
    assert len(channels) == 0


def test_set_topic():
    eng = CollabWorkspace()
    ch = eng.create_channel("dev", "public", "u1")
    result = eng.set_topic(ch.channel_id, "New topic")
    assert result["topic"] == "New topic"


def test_send_and_get_messages():
    eng = CollabWorkspace()
    ch = eng.create_channel("chat", "public", "u1")
    msg = eng.send_message(ch.channel_id, "u1", "Hello!")
    assert msg is not None
    assert msg.content == "Hello!"
    messages = eng.get_messages(ch.channel_id)
    assert len(messages) == 1


def test_send_to_nonexistent_channel():
    eng = CollabWorkspace()
    assert eng.send_message("bad_id", "u1", "test") is None


def test_edit_message():
    eng = CollabWorkspace()
    ch = eng.create_channel("chat", "public", "u1")
    msg = eng.send_message(ch.channel_id, "u1", "draft")
    result = eng.edit_message(msg.message_id, "final")
    assert result["content"] == "final"
    assert result["edited_at"] is not None


def test_delete_message():
    eng = CollabWorkspace()
    ch = eng.create_channel("chat", "public", "u1")
    msg = eng.send_message(ch.channel_id, "u1", "delete me")
    assert eng.delete_message(msg.message_id) is True
    assert eng.delete_message("nonexistent") is False


def test_reactions():
    eng = CollabWorkspace()
    ch = eng.create_channel("chat", "public", "u1")
    msg = eng.send_message(ch.channel_id, "u1", "React!")
    result = eng.add_reaction(msg.message_id, "u2", "👍")
    assert "👍" in result["reactions"]
    result = eng.remove_reaction(msg.message_id, "u2", "👍")
    assert "👍" not in result["reactions"]


def test_pin_unpin():
    eng = CollabWorkspace()
    ch = eng.create_channel("chat", "public", "u1")
    msg = eng.send_message(ch.channel_id, "u1", "Important")
    eng.pin_message(msg.message_id)
    ch_data = eng.get_channel(ch.channel_id)
    assert msg.message_id in ch_data["pinned_messages"]
    eng.unpin_message(msg.message_id)
    ch_data = eng.get_channel(ch.channel_id)
    assert msg.message_id not in ch_data["pinned_messages"]


def test_search_messages():
    eng = CollabWorkspace()
    ch = eng.create_channel("chat", "public", "u1")
    eng.send_message(ch.channel_id, "u1", "alpha test")
    eng.send_message(ch.channel_id, "u1", "beta release")
    results = eng.search_messages("alpha")
    assert len(results) == 1


def test_presence():
    eng = CollabWorkspace()
    p = eng.update_presence("u1", "online")
    assert p.status == "online"
    result = eng.get_presence("u1")
    assert result["status"] == "online"


def test_typing():
    eng = CollabWorkspace()
    ch = eng.create_channel("chat", "public", "u1")
    result = eng.set_typing(ch.channel_id, "u1")
    assert "u1" in result["typing"]
    result = eng.clear_typing(ch.channel_id, "u1")
    assert "u1" not in result["typing"]


def test_notification_prefs():
    eng = CollabWorkspace()
    ch = eng.create_channel("chat", "public", "u1")
    pref = eng.set_notification_pref("u1", ch.channel_id, "mentions")
    assert pref.level == "mentions"
    result = eng.get_notification_pref("u1", ch.channel_id)
    assert result["level"] == "mentions"
    prefs = eng.list_notification_prefs("u1")
    assert len(prefs) == 1


def test_thread_messages():
    eng = CollabWorkspace()
    ch = eng.create_channel("chat", "public", "u1")
    parent = eng.send_message(ch.channel_id, "u1", "Thread start")
    eng.send_message(ch.channel_id, "u1", "Reply", thread_id=parent.message_id)
    thread_msgs = eng.get_messages(ch.channel_id, thread_id=parent.message_id)
    assert len(thread_msgs) == 1


class TestCollabWorkspace:
    """Channel, message, reaction and pin operations on the happy path."""

    def test_list_channels_user_filter(self):
        eng = CollabWorkspace()
        eng.create_channel("general", "public", "u1")
        channels = eng.list_channels(user_id="u2")
        assert any(c["name"] == "general" for c in channels)

    def test_join_channel(self):
        eng = CollabWorkspace()
        ch = eng.create_channel("test", "private", "u1")
        result = eng.join_channel(ch.channel_id, "u2")
        assert "u2" in result["members"]

    def test_leave_channel(self):
        eng = CollabWorkspace()
        ch = eng.create_channel("test", "public", "u1")
        eng.join_channel(ch.channel_id, "u2")
        result = eng.leave_channel(ch.channel_id, "u2")
        assert "u2" not in result["members"]

    def test_archive_channel(self):
        eng = CollabWorkspace()
        ch = eng.create_channel("test", "public", "u1")
        result = eng.archive_channel(ch.channel_id)
        assert result["archived"] is True

    def test_set_topic(self):
        eng = CollabWorkspace()
        ch = eng.create_channel("test", "public", "u1")
        result = eng.set_topic(ch.channel_id, "New Topic")
        assert result["topic"] == "New Topic"

    def test_edit_message(self):
        eng = CollabWorkspace()
        ch = eng.create_channel("test", "public", "u1")
        msg = eng.send_message(ch.channel_id, "u1", "hello")
        result = eng.edit_message(msg.message_id, "updated")
        assert result["content"] == "updated"

    def test_remove_reaction_clears_emoji(self):
        eng = CollabWorkspace()
        ch = eng.create_channel("test", "public", "u1")
        msg = eng.send_message(ch.channel_id, "u1", "hello")
        eng.add_reaction(msg.message_id, "u1", "thumbsup")
        result = eng.remove_reaction(msg.message_id, "u1", "thumbsup")
        assert "thumbsup" not in result["reactions"]

    def test_pin_message(self):
        eng = CollabWorkspace()
        ch = eng.create_channel("test", "public", "u1")
        msg = eng.send_message(ch.channel_id, "u1", "important")
        result = eng.pin_message(msg.message_id)
        assert result["pinned"] is True

    def test_unpin_message(self):
        eng = CollabWorkspace()
        ch = eng.create_channel("test", "public", "u1")
        msg = eng.send_message(ch.channel_id, "u1", "important")
        eng.pin_message(msg.message_id)
        result = eng.unpin_message(msg.message_id)
        assert result["pinned"] is False

    def test_search_messages(self):
        eng = CollabWorkspace()
        ch = eng.create_channel("test", "public", "u1")
        eng.send_message(ch.channel_id, "u1", "special keyword")
        results = eng.search_messages("keyword")
        assert len(results) == 1

    def test_clear_typing(self):
        eng = CollabWorkspace()
        ch = eng.create_channel("test", "public", "u1")
        eng.update_presence("u1", "online")
        eng.set_typing(ch.channel_id, "u1")
        result = eng.clear_typing(ch.channel_id, "u1")
        assert "u1" not in result["typing"]

    def test_notification_pref(self):
        eng = CollabWorkspace()
        ch = eng.create_channel("test", "public", "u1")
        eng.set_notification_pref("u1", ch.channel_id, "mentions")
        result = eng.get_notification_pref("u1", ch.channel_id)
        assert result["level"] == "mentions"

    def test_not_found_returns_none(self):
        eng = CollabWorkspace()
        assert eng.join_channel("bad", "u1") is None
        assert eng.leave_channel("bad", "u1") is None
        assert eng.archive_channel("bad") is None
        assert eng.set_topic("bad", "t") is None
        assert eng.edit_message("bad", "x") is None
        assert eng.add_reaction("bad", "u1", "x") is None
        assert eng.remove_reaction("bad", "u1", "x") is None
        assert eng.pin_message("bad") is None
        assert eng.unpin_message("bad") is None


class TestCollabEdgeBranches:
    """Idempotent membership, reaction edge cases, search filters and presence updates."""

    def setup_method(self):
        self.eng = CollabWorkspace()
        self.ch = self.eng.create_channel("c", "public", "u1")

    def test_join_idempotent_when_already_member(self):
        self.eng.join_channel(self.ch.channel_id, "u2")
        result = self.eng.join_channel(self.ch.channel_id, "u2")
        assert result["members"].count("u2") == 1

    def test_leave_when_not_member_is_noop(self):
        result = self.eng.leave_channel(self.ch.channel_id, "ghost")
        assert "ghost" not in result["members"]

    def test_add_reaction_same_user_twice(self):
        msg = self.eng.send_message(self.ch.channel_id, "u1", "x")
        self.eng.add_reaction(msg.message_id, "u1", "thumbsup")
        result = self.eng.add_reaction(msg.message_id, "u1", "thumbsup")
        assert result["reactions"]["thumbsup"] == ["u1"]

    def test_remove_reaction_user_absent_leaves_list(self):
        msg = self.eng.send_message(self.ch.channel_id, "u1", "x")
        self.eng.add_reaction(msg.message_id, "u1", "thumbsup")
        result = self.eng.remove_reaction(msg.message_id, "other", "thumbsup")
        assert "u1" in result["reactions"]["thumbsup"]

    def test_remove_reaction_keeps_emoji_with_other_users(self):
        msg = self.eng.send_message(self.ch.channel_id, "u1", "x")
        self.eng.add_reaction(msg.message_id, "u1", "thumbsup")
        self.eng.add_reaction(msg.message_id, "u2", "thumbsup")
        result = self.eng.remove_reaction(msg.message_id, "u1", "thumbsup")
        assert result["reactions"]["thumbsup"] == ["u2"]

    def test_pin_twice_keeps_single_entry(self):
        msg = self.eng.send_message(self.ch.channel_id, "u1", "x")
        self.eng.pin_message(msg.message_id)
        self.eng.pin_message(msg.message_id)
        ch = self.eng.get_channel(self.ch.channel_id)
        assert ch["pinned_messages"].count(msg.message_id) == 1

    def test_unpin_when_not_pinned(self):
        msg = self.eng.send_message(self.ch.channel_id, "u1", "x")
        result = self.eng.unpin_message(msg.message_id)
        assert result["pinned"] is False

    def test_search_channel_filter_skips_other_channels(self):
        other = self.eng.create_channel("other", "public", "u1")
        self.eng.send_message(self.ch.channel_id, "u1", "findme here")
        self.eng.send_message(other.channel_id, "u1", "findme there")
        results = self.eng.search_messages("findme", channel_id=self.ch.channel_id)
        assert len(results) == 1
        assert results[0]["channel_id"] == self.ch.channel_id

    def test_search_respects_limit(self):
        for i in range(10):
            self.eng.send_message(self.ch.channel_id, "u1", f"match {i}")
        assert len(self.eng.search_messages("match", limit=3)) == 3

    def test_update_presence_existing_user(self):
        self.eng.update_presence("u1", "online")
        p = self.eng.update_presence("u1", "away")
        assert p.status == "away"
        assert len(self.eng.list_presence()) == 1

    def test_list_presence_filtered(self):
        self.eng.update_presence("u1", "online")
        self.eng.update_presence("u2", "away")
        filtered = self.eng.list_presence(user_ids=["u1"])
        assert len(filtered) == 1
        assert filtered[0]["user_id"] == "u1"

    def test_get_typing_reports_current(self):
        self.eng.set_typing(self.ch.channel_id, "u1")
        assert "u1" in self.eng.get_typing(self.ch.channel_id)["typing"]

    def test_get_notification_pref_default(self):
        result = self.eng.get_notification_pref("nouser", "nochannel")
        assert result["level"] == "all"
        assert result["muted_until"] is None


class TestCollabPerformance:
    """Message send/search sit on the real-time collaboration hot path."""

    def test_message_throughput_budget(self):
        eng = CollabWorkspace()
        ch = eng.create_channel("c", "public", "u1")
        start = time.perf_counter()
        for i in range(10_000):
            eng.send_message(ch.channel_id, "u1", f"msg {i}")
        eng.get_messages(ch.channel_id, limit=50)
        eng.search_messages("msg")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"message throughput too slow: {elapsed:.3f}s"
