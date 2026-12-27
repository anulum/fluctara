# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Community

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import fluctara.community.suite as community_module
from fluctara.community.suite import CommunitySuite, get_suite
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def test_create_profile() -> None:
    cm = CommunitySuite()
    p = cm.create_profile("u1", "Alice", {"bio": "Meditator"})
    assert p.user_id == "u1"
    assert p.display_name == "Alice"
    assert p.bio == "Meditator"


def test_get_profile() -> None:
    cm = CommunitySuite()
    cm.create_profile("u1", "Alice")
    result = cm.get_profile("u1")
    assert result is not None
    assert result["display_name"] == "Alice"
    assert cm.get_profile("ghost") is None


def test_update_profile() -> None:
    cm = CommunitySuite()
    cm.create_profile("u1", "Alice")
    updated = cm.update_profile("u1", {"bio": "Updated bio"})
    assert updated is not None
    assert updated["bio"] == "Updated bio"
    assert cm.update_profile("ghost", {}) is None


def test_follow_and_unfollow() -> None:
    cm = CommunitySuite()
    cm.create_profile("u1", "Alice")
    cm.create_profile("u2", "Bob")
    cm.follow_user("u1", "u2")
    assert must(cm.get_profile("u2"))["followers"] == 1
    assert must(cm.get_profile("u1"))["following"] == 1
    cm.unfollow_user("u1", "u2")
    assert must(cm.get_profile("u2"))["followers"] == 0


def test_award_badge() -> None:
    cm = CommunitySuite()
    cm.create_profile("u1", "Alice")
    result = cm.award_badge("u1", "7-day-streak")
    assert result is not None
    assert "7-day-streak" in result["badges"]
    cm.award_badge("u1", "7-day-streak")
    assert must(cm.get_profile("u1"))["badges"].count("7-day-streak") == 1
    assert cm.award_badge("ghost", "badge") is None


# --- Protocol Marketplace ---


def test_browse_seed_protocols() -> None:
    cm = CommunitySuite()
    protocols = cm.marketplace.browse_protocols()
    assert len(protocols) >= 5


def test_share_protocol() -> None:
    cm = CommunitySuite()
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


def test_browse_by_goal() -> None:
    cm = CommunitySuite()
    sleep = cm.marketplace.browse_protocols(goal="sleep")
    assert all(p["goal"] == "sleep" for p in sleep)


def test_download_protocol() -> None:
    cm = CommunitySuite()
    protocols = cm.marketplace.browse_protocols()
    pid = protocols[0]["protocol_id"]
    before = protocols[0]["downloads"]
    result = cm.marketplace.download_protocol(pid, "u1")
    assert result is not None
    assert result["downloads"] == before + 1
    again = cm.marketplace.download_protocol(pid, "u1")
    assert again is not None and again["downloads"] == before + 1
    other = cm.marketplace.download_protocol(pid, "u2")
    assert other is not None and other["downloads"] == before + 2
    lib = cm.marketplace.get_user_library("u1")
    assert len(lib) == 1


def test_like_and_rate_protocol() -> None:
    cm = CommunitySuite()
    protocols = cm.marketplace.browse_protocols()
    pid = protocols[0]["protocol_id"]
    liked = cm.marketplace.like_protocol(pid)
    assert must(liked)["likes"] >= 1
    rated = cm.marketplace.rate_protocol(pid, 4.5)
    assert must(rated)["rating"] > 0


# --- Group Sessions ---


def test_create_and_join_session() -> None:
    cm = CommunitySuite()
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


def test_leave_session() -> None:
    cm = CommunitySuite()
    s = cm.sessions.create_session("u1", "Alice", {"title": "T"})
    cm.sessions.join_session(s.session_id, "u2")
    result = cm.sessions.leave_session(s.session_id, "u2")
    assert "u2" not in must(result)["participants"]


def test_start_and_end_session() -> None:
    cm = CommunitySuite()
    s = cm.sessions.create_session("u1", "Alice", {"title": "T"})
    started = cm.sessions.start_session(s.session_id, "u1")
    assert must(started)["status"] == "active"
    ended = cm.sessions.end_session(s.session_id, "u1")
    assert must(ended)["status"] == "completed"


def test_session_chat() -> None:
    cm = CommunitySuite()
    s = cm.sessions.create_session("u1", "Alice", {"title": "T"})
    msg = cm.sessions.send_message(s.session_id, "u1", "Alice", "Hello!")
    assert msg is not None
    assert msg["content"] == "Hello!"
    msgs = cm.sessions.get_messages(s.session_id)
    assert len(msgs) == 1


# --- Challenges ---


def test_seed_challenges_exist() -> None:
    cm = CommunitySuite()
    active = cm.challenges.get_active_challenges()
    assert len(active) >= 3


def test_create_and_join_challenge() -> None:
    cm = CommunitySuite()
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


def test_update_challenge_progress() -> None:
    cm = CommunitySuite()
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
    assert must(result)["leaderboard"][0]["user_id"] == "u3"


def test_get_user_challenges() -> None:
    cm = CommunitySuite()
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


class TestCommunityEngine:
    """Unfollow, experts, full sessions, challenge progress and marketplace not-found."""

    def test_unfollow_user(self) -> None:
        cm = CommunitySuite()
        cm.create_profile("u1", "Alice")
        cm.create_profile("u2", "Bob")
        cm.follow_user("u1", "u2")
        assert cm.unfollow_user("u1", "u2")["unfollowed"] == "u2"

    def test_get_experts(self) -> None:
        cm = CommunitySuite()
        p = cm.create_profile("u1", "Expert User")
        p.role = "expert"
        assert len(cm.get_experts()) == 1

    def test_group_session_full(self) -> None:
        cm = CommunitySuite()
        gs = cm.sessions.create_session("u1", "Host", {"title": "Test", "max_participants": 1})
        assert cm.sessions.join_session(gs.session_id, "u2") == {"error": "session full"}

    def test_challenge_update_progress(self) -> None:
        """Progress accumulates for the named participant and persists in the leaderboard."""
        cm = CommunitySuite()
        c = cm.challenges.create_challenge("u1", {"title": "Test", "goal_value": 10.0})
        cm.challenges.join_challenge(c.challenge_id, "u2")
        updated = cm.challenges.update_progress(c.challenge_id, "u2", 5.0)
        assert updated is not None
        assert updated["challenge_id"] == c.challenge_id
        assert updated["participants"] == {"u2": 5.0}
        assert updated["leaderboard"] == [{"user_id": "u2", "progress": 5.0}]
        updated = cm.challenges.update_progress(c.challenge_id, "u2", 2.0)
        assert updated is not None
        assert updated["participants"] == {"u2": 7.0}
        assert cm.challenges.get_user_challenges("u2") == [updated]

    def test_marketplace_browse_by_tags(self) -> None:
        cm = CommunitySuite()
        assert isinstance(cm.marketplace.browse_protocols(tags=["morning"]), list)

    def test_award_badge(self) -> None:
        cm = CommunitySuite()
        cm.create_profile("u1", "User")
        assert "pioneer" in must(cm.award_badge("u1", "pioneer"))["badges"]

    def test_marketplace_not_found(self) -> None:
        cm = CommunitySuite()
        assert cm.marketplace.like_protocol("bad") is None
        assert cm.marketplace.rate_protocol("bad", 3) is None
        assert cm.marketplace.download_protocol("bad", "u1") is None


class TestCommunityEdgeCases:
    """Not-found returns, host guards, idempotent joins and profile-absent follow paths."""

    def test_get_protocol_found_and_missing(self) -> None:
        cm = CommunitySuite()
        pid = cm.marketplace.browse_protocols()[0]["protocol_id"]
        assert cm.marketplace.get_protocol(pid) is not None
        assert cm.marketplace.get_protocol("ghost") is None

    def test_join_session_unknown(self) -> None:
        assert CommunitySuite().sessions.join_session("ghost", "u1") is None

    def test_join_session_idempotent(self) -> None:
        cm = CommunitySuite()
        s = cm.sessions.create_session("u1", "Host", {"title": "T", "max_participants": 5})
        cm.sessions.join_session(s.session_id, "u2")
        result = cm.sessions.join_session(s.session_id, "u2")
        assert must(result)["participants"].count("u2") == 1

    def test_leave_session_unknown_and_non_member(self) -> None:
        cm = CommunitySuite()
        assert cm.sessions.leave_session("ghost", "u1") is None
        s = cm.sessions.create_session("u1", "Host", {"title": "T"})
        result = cm.sessions.leave_session(s.session_id, "stranger")
        assert "stranger" not in must(result)["participants"]

    def test_start_session_wrong_host(self) -> None:
        cm = CommunitySuite()
        s = cm.sessions.create_session("u1", "Host", {"title": "T"})
        assert cm.sessions.start_session(s.session_id, "imposter") is None

    def test_end_session_wrong_host(self) -> None:
        cm = CommunitySuite()
        s = cm.sessions.create_session("u1", "Host", {"title": "T"})
        assert cm.sessions.end_session(s.session_id, "imposter") is None

    def test_send_message_unknown_session(self) -> None:
        assert CommunitySuite().sessions.send_message("ghost", "u1", "U", "hi") is None

    def test_list_active_and_scheduled_sessions(self) -> None:
        cm = CommunitySuite()
        scheduled = cm.sessions.create_session("u1", "Host", {"title": "S"})
        active = cm.sessions.create_session("u2", "Host2", {"title": "A"})
        cm.sessions.start_session(active.session_id, "u2")
        assert len(cm.sessions.list_active_sessions()) == 1
        assert len(cm.sessions.list_scheduled_sessions()) == 1
        assert scheduled.session_id in {
            s["session_id"] for s in cm.sessions.list_scheduled_sessions()
        }

    def test_join_challenge_unknown(self) -> None:
        assert CommunitySuite().challenges.join_challenge("ghost", "u1") is None

    def test_join_challenge_idempotent(self) -> None:
        cm = CommunitySuite()
        c = cm.challenges.create_challenge("u1", {"title": "T", "goal_value": 5})
        cm.challenges.join_challenge(c.challenge_id, "u2")
        result = cm.challenges.join_challenge(c.challenge_id, "u2")
        assert must(result)["participants"]["u2"] == 0.0

    def test_update_progress_unknown_or_non_participant(self) -> None:
        cm = CommunitySuite()
        c = cm.challenges.create_challenge("u1", {"title": "T", "goal_value": 5})
        assert cm.challenges.update_progress("ghost", "u2", 1.0) is None
        assert cm.challenges.update_progress(c.challenge_id, "outsider", 1.0) is None

    def test_follow_unfollow_without_profiles(self) -> None:
        # follower and target have no profiles; the counters are simply skipped.
        cm = CommunitySuite()
        assert cm.follow_user("a", "b")["following"] == "b"
        assert cm.unfollow_user("a", "b")["unfollowed"] == "b"

    def test_award_badge_unknown_user(self) -> None:
        assert CommunitySuite().award_badge("ghost", "x") is None


def test_community_get_suite_singleton() -> None:
    community_module._instance = None
    e1 = get_suite()
    e2 = get_suite()
    assert e1 is e2
    community_module._instance = None


class TestCommunityPerformance:
    """Marketplace browse and session joins sit on the community-feed path."""

    def test_browse_and_join_budget(self) -> None:
        cm = CommunitySuite()
        for i in range(200):
            cm.marketplace.share_protocol(
                f"u{i}", f"User{i}", {"name": f"P{i}", "goal": "focus", "parameters": {}}
            )
        start = time.perf_counter()
        for _ in range(500):
            cm.marketplace.browse_protocols(goal="focus", limit=20)
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"community browse too slow: {elapsed:.3f}s"


def test_terminal_group_session_retains_the_original_times_and_chat() -> None:
    """The standalone manager closes a conversation once, including on retries."""
    sessions = CommunitySuite().sessions
    sid = sessions.create_session("host", "Host", {"title": "Focus"}).session_id
    first = must(sessions.start_session(sid, "host"))
    assert sessions.start_session(sid, "host") == first
    assert sessions.send_message(sid, "host", "Host", "before")
    ended = must(sessions.end_session(sid, "host"))
    assert ended["status"] == "completed"
    assert sessions.end_session(sid, "host") == ended
    assert sessions.start_session(sid, "host") is None
    assert sessions.send_message(sid, "host", "Host", "late") is None
    assert sessions.join_session(sid, "guest") is None
    assert sessions.list_active_sessions() == []
    assert [m["content"] for m in sessions.get_messages(sid)] == ["before"]


def test_concurrent_session_end_returns_one_time() -> None:
    """Two simultaneous host requests observe the same completed session."""
    sessions = CommunitySuite().sessions
    sid = sessions.create_session("host", "Host", {"title": "Focus"}).session_id
    ready = Barrier(2, timeout=120)

    def finish() -> str:
        """Submit an end request once both callers are ready."""
        ready.wait()
        return str(must(sessions.end_session(sid, "host"))["ended_at"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(finish)
        second = pool.submit(finish)
        assert (
            first.result() == second.result() == must(sessions.end_session(sid, "host"))["ended_at"]
        )
