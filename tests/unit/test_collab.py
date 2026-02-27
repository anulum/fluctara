# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.collab.engine import CollabEngine


def test_create_channel():
    eng = CollabEngine()
    ch = eng.create_channel("general", "public", "admin")
    assert ch.channel_id
    assert ch.name == "general"
    assert "admin" in ch.members


def test_get_channel():
    eng = CollabEngine()
    ch = eng.create_channel("dev", "private", "u1")
    result = eng.get_channel(ch.channel_id)
    assert result is not None
    assert result["name"] == "dev"
    assert eng.get_channel("nonexistent") is None


def test_join_and_leave_channel():
    eng = CollabEngine()
    ch = eng.create_channel("general", "public", "u1")
    eng.join_channel(ch.channel_id, "u2")
    result = eng.get_channel(ch.channel_id)
    assert "u2" in result["members"]
    eng.leave_channel(ch.channel_id, "u2")
    result = eng.get_channel(ch.channel_id)
    assert "u2" not in result["members"]


def test_archive_channel():
    eng = CollabEngine()
    ch = eng.create_channel("old", "public", "u1")
    eng.archive_channel(ch.channel_id)
    channels = eng.list_channels()
    assert len(channels) == 0


def test_set_topic():
    eng = CollabEngine()
    ch = eng.create_channel("dev", "public", "u1")
    result = eng.set_topic(ch.channel_id, "New topic")
    assert result["topic"] == "New topic"


def test_send_and_get_messages():
    eng = CollabEngine()
    ch = eng.create_channel("chat", "public", "u1")
    msg = eng.send_message(ch.channel_id, "u1", "Hello!")
    assert msg is not None
    assert msg.content == "Hello!"
    messages = eng.get_messages(ch.channel_id)
    assert len(messages) == 1


def test_send_to_nonexistent_channel():
    eng = CollabEngine()
    assert eng.send_message("bad_id", "u1", "test") is None


def test_edit_message():
    eng = CollabEngine()
    ch = eng.create_channel("chat", "public", "u1")
    msg = eng.send_message(ch.channel_id, "u1", "draft")
    result = eng.edit_message(msg.message_id, "final")
    assert result["content"] == "final"
    assert result["edited_at"] is not None


def test_delete_message():
    eng = CollabEngine()
    ch = eng.create_channel("chat", "public", "u1")
    msg = eng.send_message(ch.channel_id, "u1", "delete me")
    assert eng.delete_message(msg.message_id) is True
    assert eng.delete_message("nonexistent") is False


def test_reactions():
    eng = CollabEngine()
    ch = eng.create_channel("chat", "public", "u1")
    msg = eng.send_message(ch.channel_id, "u1", "React!")
    result = eng.add_reaction(msg.message_id, "u2", "👍")
    assert "👍" in result["reactions"]
    result = eng.remove_reaction(msg.message_id, "u2", "👍")
    assert "👍" not in result["reactions"]


def test_pin_unpin():
    eng = CollabEngine()
    ch = eng.create_channel("chat", "public", "u1")
    msg = eng.send_message(ch.channel_id, "u1", "Important")
    eng.pin_message(msg.message_id)
    ch_data = eng.get_channel(ch.channel_id)
    assert msg.message_id in ch_data["pinned_messages"]
    eng.unpin_message(msg.message_id)
    ch_data = eng.get_channel(ch.channel_id)
    assert msg.message_id not in ch_data["pinned_messages"]


def test_search_messages():
    eng = CollabEngine()
    ch = eng.create_channel("chat", "public", "u1")
    eng.send_message(ch.channel_id, "u1", "alpha test")
    eng.send_message(ch.channel_id, "u1", "beta release")
    results = eng.search_messages("alpha")
    assert len(results) == 1


def test_presence():
    eng = CollabEngine()
    p = eng.update_presence("u1", "online")
    assert p.status == "online"
    result = eng.get_presence("u1")
    assert result["status"] == "online"


def test_typing():
    eng = CollabEngine()
    ch = eng.create_channel("chat", "public", "u1")
    result = eng.set_typing(ch.channel_id, "u1")
    assert "u1" in result["typing"]
    result = eng.clear_typing(ch.channel_id, "u1")
    assert "u1" not in result["typing"]


def test_notification_prefs():
    eng = CollabEngine()
    ch = eng.create_channel("chat", "public", "u1")
    pref = eng.set_notification_pref("u1", ch.channel_id, "mentions")
    assert pref.level == "mentions"
    result = eng.get_notification_pref("u1", ch.channel_id)
    assert result["level"] == "mentions"
    prefs = eng.list_notification_prefs("u1")
    assert len(prefs) == 1


def test_thread_messages():
    eng = CollabEngine()
    ch = eng.create_channel("chat", "public", "u1")
    parent = eng.send_message(ch.channel_id, "u1", "Thread start")
    eng.send_message(ch.channel_id, "u1", "Reply", thread_id=parent.message_id)
    thread_msgs = eng.get_messages(ch.channel_id, thread_id=parent.message_id)
    assert len(thread_msgs) == 1
