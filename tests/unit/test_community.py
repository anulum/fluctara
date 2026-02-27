# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.community.engine import CommunityManager


def test_create_profile():
    cm = CommunityManager()
    p = cm.create_profile("u1", "Alice", {"bio": "Meditator"})
    assert p.user_id == "u1"
    assert p.display_name == "Alice"
    assert p.bio == "Meditator"


def test_get_profile():
    cm = CommunityManager()
    cm.create_profile("u1", "Alice")
    result = cm.get_profile("u1")
    assert result is not None
    assert result["display_name"] == "Alice"
    assert cm.get_profile("ghost") is None


def test_update_profile():
    cm = CommunityManager()
    cm.create_profile("u1", "Alice")
    updated = cm.update_profile("u1", {"bio": "Updated bio"})
    assert updated is not None
    assert updated["bio"] == "Updated bio"
    assert cm.update_profile("ghost", {}) is None


def test_follow_and_unfollow():
    cm = CommunityManager()
    cm.create_profile("u1", "Alice")
    cm.create_profile("u2", "Bob")
    cm.follow_user("u1", "u2")
    assert cm.get_profile("u2")["followers"] == 1
    assert cm.get_profile("u1")["following"] == 1
    cm.unfollow_user("u1", "u2")
    assert cm.get_profile("u2")["followers"] == 0


def test_award_badge():
    cm = CommunityManager()
    cm.create_profile("u1", "Alice")
    result = cm.award_badge("u1", "7-day-streak")
    assert result is not None
    assert "7-day-streak" in result["badges"]
    cm.award_badge("u1", "7-day-streak")
    assert cm.get_profile("u1")["badges"].count("7-day-streak") == 1
    assert cm.award_badge("ghost", "badge") is None


# --- Protocol Marketplace ---


def test_browse_seed_protocols():
    cm = CommunityManager()
    protocols = cm.marketplace.browse_protocols()
    assert len(protocols) >= 5


def test_share_protocol():
    cm = CommunityManager()
    p = cm.marketplace.share_protocol(
        "u1",
        "Alice",
        {
            "name": "My Focus",
            "goal": "focus",
            "parameters": {"carrier_hz": 200, "beat_hz": 14},
        },
    )
    assert p.protocol_id
    assert p.creator_id == "u1"


def test_browse_by_goal():
    cm = CommunityManager()
    sleep = cm.marketplace.browse_protocols(goal="sleep")
    assert all(p["goal"] == "sleep" for p in sleep)


def test_download_protocol():
    cm = CommunityManager()
    protocols = cm.marketplace.browse_protocols()
    pid = protocols[0]["protocol_id"]
    result = cm.marketplace.download_protocol(pid, "u1")
    assert result is not None
    assert result["downloads"] >= 1
    lib = cm.marketplace.get_user_library("u1")
    assert len(lib) == 1


def test_like_and_rate_protocol():
    cm = CommunityManager()
    protocols = cm.marketplace.browse_protocols()
    pid = protocols[0]["protocol_id"]
    liked = cm.marketplace.like_protocol(pid)
    assert liked["likes"] >= 1
    rated = cm.marketplace.rate_protocol(pid, 4.5)
    assert rated["rating"] > 0


# --- Group Sessions ---


def test_create_and_join_session():
    cm = CommunityManager()
    s = cm.sessions.create_session(
        "u1",
        "Alice",
        {
            "title": "Morning Meditation",
            "max_participants": 5,
        },
    )
    assert s.session_id
    assert "u1" in s.participants
    result = cm.sessions.join_session(s.session_id, "u2")
    assert result is not None
    assert "u2" in result["participants"]


def test_leave_session():
    cm = CommunityManager()
    s = cm.sessions.create_session("u1", "Alice", {"title": "T"})
    cm.sessions.join_session(s.session_id, "u2")
    result = cm.sessions.leave_session(s.session_id, "u2")
    assert "u2" not in result["participants"]


def test_start_and_end_session():
    cm = CommunityManager()
    s = cm.sessions.create_session("u1", "Alice", {"title": "T"})
    started = cm.sessions.start_session(s.session_id, "u1")
    assert started["status"] == "active"
    ended = cm.sessions.end_session(s.session_id, "u1")
    assert ended["status"] == "completed"


def test_session_chat():
    cm = CommunityManager()
    s = cm.sessions.create_session("u1", "Alice", {"title": "T"})
    msg = cm.sessions.send_message(s.session_id, "u1", "Alice", "Hello!")
    assert msg is not None
    assert msg["content"] == "Hello!"
    msgs = cm.sessions.get_messages(s.session_id)
    assert len(msgs) == 1


# --- Challenges ---


def test_seed_challenges_exist():
    cm = CommunityManager()
    active = cm.challenges.get_active_challenges()
    assert len(active) >= 3


def test_create_and_join_challenge():
    cm = CommunityManager()
    c = cm.challenges.create_challenge(
        "u1",
        {
            "title": "10-Day Focus",
            "challenge_type": "streak",
            "goal_value": 10,
        },
    )
    assert c.challenge_id
    result = cm.challenges.join_challenge(c.challenge_id, "u2")
    assert result is not None
    assert "u2" in result["participants"]


def test_update_challenge_progress():
    cm = CommunityManager()
    c = cm.challenges.create_challenge(
        "u1",
        {
            "title": "Test",
            "goal_value": 5,
        },
    )
    cm.challenges.join_challenge(c.challenge_id, "u2")
    cm.challenges.join_challenge(c.challenge_id, "u3")
    cm.challenges.update_progress(c.challenge_id, "u2", 3.0)
    cm.challenges.update_progress(c.challenge_id, "u3", 5.0)
    result = cm.challenges.update_progress(c.challenge_id, "u2", 1.0)
    assert result["leaderboard"][0]["user_id"] == "u3"


def test_get_user_challenges():
    cm = CommunityManager()
    c = cm.challenges.create_challenge(
        "u1",
        {
            "title": "T",
            "goal_value": 1,
        },
    )
    cm.challenges.join_challenge(c.challenge_id, "u2")
    user_c = cm.challenges.get_user_challenges("u2")
    assert len(user_c) == 1
