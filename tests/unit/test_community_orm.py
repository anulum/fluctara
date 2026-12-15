# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Community ORM Engine
"""Tests for the ORM-backed community store.

Covers profiles with update, follow/unfollow, badges and the experts filter;
the protocol marketplace with sharing, goal and tag browsing, download, like
and rating; group sessions across the waiting → active → ended lifecycle with
join/leave, messaging and active/scheduled listings; challenges with join and
progress; and the not-found returns across every mutating lookup. Each test
runs against a fresh in-memory SQLite database via the PersistentEngineMixin.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from fluctara.community.orm_store import ORMCommunityStore
from fluctara.community.suite import protocol_visible_to
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from tests.orm_session_support import owned_session
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return owned_session(engine)


def _engine() -> ORMCommunityStore:
    return ORMCommunityStore(db=_db())


def _file_sessionmaker(tmp_path: Path) -> sessionmaker[Session]:
    """WAL file-backed session factory for multi-threaded engine instances."""
    engine = create_engine(
        sqlite_url_for_path(tmp_path / "comm.db"),
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn: Any, _record: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()

    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _run_concurrently(workers: int, work: Callable[[int], None]) -> None:
    """Release ``workers`` threads from a shared barrier to maximise contention."""
    barrier = threading.Barrier(workers)
    errors: list[BaseException] = []

    def runner(index: int) -> None:
        barrier.wait()
        try:
            work(index)
        except BaseException as exc:  # noqa: BLE001 — surfaced via assertion
            errors.append(exc)

    threads = [threading.Thread(target=runner, args=(i,)) for i in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors, errors


class TestORMCommunityProfiles:
    def test_profile_lifecycle(self) -> None:
        eng = _engine()
        eng.create_profile("u1", "Alice", {"bio": "hi"})
        assert must(eng.get_profile("u1"))["display_name"] == "Alice"
        assert must(eng.update_profile("u1", {"bio": "updated"}))["bio"] == "updated"
        assert must(eng.award_badge("u1", "pioneer"))["badges"] == ["pioneer"]
        assert must(eng.award_badge("u1", "pioneer"))["badges"] == ["pioneer"]
        assert must(eng.award_badge("u1", "mentor"))["badges"] == ["pioneer", "mentor"]
        assert must(eng.remove_badge("u1", "pioneer"))["badges"] == ["mentor"]
        assert must(eng.remove_badge("u1", "pioneer"))["badges"] == ["mentor"]

    def test_follow_and_unfollow(self) -> None:
        eng = _engine()
        assert eng.follow_user("u1", "u2")["status"] == "followed"
        assert eng.unfollow_user("u1", "u2")["status"] == "unfollowed"

    def test_get_experts_filters_by_specialties(self) -> None:
        eng = _engine()
        eng.create_profile("u2", "Pro", {"specialties": ["hrv"]})
        for i in range(105):
            eng.create_profile(f"plain-{i}", f"Plain {i}")
        experts = eng.get_experts()
        assert [e["user_id"] for e in experts] == ["u2"]

    def test_profile_not_found(self) -> None:
        eng = _engine()
        assert eng.get_profile("bad") is None
        assert eng.update_profile("bad", {}) is None
        assert eng.award_badge("bad", "x") is None
        assert eng.remove_badge("bad", "x") is None

    def test_badges_survive_a_null_stored_list(self) -> None:
        eng = _engine()
        eng.create_profile("u3", "Null")
        eng.update_profile("u3", {"badges": None})
        assert must(eng.remove_badge("u3", "x"))["badges"] == []
        eng.update_profile("u3", {"badges": None})
        assert must(eng.award_badge("u3", "x"))["badges"] == ["x"]


class TestORMCommunityMarketplace:
    def test_share_browse_download_like_rate(self) -> None:
        eng = _engine()
        p = eng.share_protocol("u1", "Alice", {"name": "Focus", "goal": "focus", "tags": ["am"]})
        pid = p["protocol_id"]
        assert must(eng.get_shared_protocol(pid))["name"] == "Focus"
        assert len(eng.browse_protocols(goal="focus")) == 1
        assert len(eng.browse_protocols(tags=["am"])) == 1
        assert len(eng.browse_protocols(goal="sleep")) == 0
        assert must(eng.download_protocol(pid, "u2"))["downloads"] == 1
        assert must(eng.like_protocol(pid, "u2"))["likes"] == 1
        rated = eng.rate_protocol(pid, 4.0, "u2")
        assert must(rated)["rating"] == 4.0
        assert must(rated)["rating_count"] == 1
        for bad_rating in (float("nan"), float("inf"), True, 0.5, 5.5):
            with pytest.raises(ValueError):
                eng.rate_protocol(pid, bad_rating, "u2")
        assert must(eng.get_shared_protocol(pid))["rating"] == 4.0
        assert len(eng.get_user_library("u1")) == 1

        # Sorting parity across downloads, likes, rating, recent/newest and no 200-row cap
        p_more = eng.share_protocol(
            "u1", "Alice", {"name": "More", "goal": "focus", "tags": ["am"]}
        )
        mid = p_more["protocol_id"]
        eng.download_protocol(mid, "u2")
        eng.download_protocol(mid, "u3")
        eng.like_protocol(pid, "u3")
        eng.rate_protocol(mid, 5.0, "u2")
        assert [
            x["protocol_id"] for x in eng.browse_protocols(goal="focus", sort_by="downloads")
        ] == [
            mid,
            pid,
        ]
        assert [x["protocol_id"] for x in eng.browse_protocols(goal="focus", sort_by="likes")] == [
            pid,
            mid,
        ]
        assert [x["protocol_id"] for x in eng.browse_protocols(goal="focus", sort_by="rating")] == [
            mid,
            pid,
        ]
        assert [x["protocol_id"] for x in eng.browse_protocols(goal="focus", sort_by="newest")] == [
            mid,
            pid,
        ]
        for i in range(205):
            eng.share_protocol("priv", "Priv", {"name": f"Priv {i}", "visibility": "private"})
        visible = eng.browse_protocols(goal="focus", viewer="u2")
        assert {x["protocol_id"] for x in visible} == {pid, mid}
        assert len(eng.get_user_library("priv")) == 205

    def test_marketplace_not_found(self) -> None:
        eng = _engine()
        assert eng.get_shared_protocol("bad") is None
        assert eng.download_protocol("bad", "u") is None
        assert eng.like_protocol("bad", "u") is None
        assert eng.rate_protocol("bad", 5, "u") is None


class TestORMCommunityVotes:
    """One like and one rating per account; earlier anonymous counts stay as the baseline."""

    def test_a_repeated_rating_replaces_the_earlier_one(self) -> None:
        """Repeating changes nothing in the count; each new account adds one rating."""
        eng = _engine()
        pid = eng.share_protocol("u1", "Alice", {"name": "Focus"})["protocol_id"]
        assert must(eng.rate_protocol(pid, 4.0, "u2"))["rating"] == 4.0
        replaced = must(eng.rate_protocol(pid, 2.0, "u2"))
        assert (replaced["rating"], replaced["rating_count"]) == (2.0, 1)
        second = must(eng.rate_protocol(pid, 5.0, "u3"))
        assert (second["rating"], second["rating_count"]) == (3.5, 2)
        again = must(eng.rate_protocol(pid, 5.0, "u3"))
        assert (again["rating"], again["rating_count"]) == (3.5, 2)

    def test_a_repeated_like_counts_once(self) -> None:
        """A like by the same account counts once; a like by another account adds one."""
        eng = _engine()
        pid = eng.share_protocol("u1", "Alice", {"name": "Focus"})["protocol_id"]
        assert must(eng.like_protocol(pid, "u2"))["likes"] == 1
        assert must(eng.like_protocol(pid, "u2"))["likes"] == 1
        assert must(eng.like_protocol(pid, "u3"))["likes"] == 2

    def test_a_repeated_download_counts_once(self) -> None:
        """A download by the same account still returns the protocol but counts once."""
        eng = _engine()
        pid = eng.share_protocol("u1", "Alice", {"name": "Focus"})["protocol_id"]
        assert must(eng.download_protocol(pid, "u2"))["downloads"] == 1
        again = must(eng.download_protocol(pid, "u2"))
        assert (again["protocol_id"], again["downloads"]) == (pid, 1)
        assert must(eng.download_protocol(pid, "u3"))["downloads"] == 2
        assert must(eng.get_shared_protocol(pid))["downloads"] == 2

    def test_a_vote_needs_an_account(self) -> None:
        """A like, a rating or a download without an account is refused."""
        eng = _engine()
        pid = eng.share_protocol("u1", "Alice", {"name": "Focus"})["protocol_id"]
        with pytest.raises(ValueError):
            eng.download_protocol(pid, "")
        with pytest.raises(ValueError):
            eng.like_protocol(pid, "")
        with pytest.raises(ValueError):
            eng.rate_protocol(pid, 4.0, "")

    def test_counts_stored_before_stay_as_the_baseline(self) -> None:
        """A stored average of 5.0 over 3 anonymous ratings and 7 likes stays and is extended."""
        db = _db()
        eng = ORMCommunityStore(db=db)
        pid = eng.share_protocol("u1", "Alice", {"name": "Old"})["protocol_id"]
        row = (
            db.query(GenericStore)
            .filter(
                GenericStore.engine == "community",
                GenericStore.entity_type == "shared_protocol",
                GenericStore.entity_id == pid,
            )
            .one()
        )
        legacy = {
            **json.loads(row.data_json),
            "rating": 5.0,
            "rating_count": 3,
            "likes": 7,
            "downloads": 9,
        }
        row.data_json = json.dumps(legacy)
        db.commit()
        first = must(eng.rate_protocol(pid, 1.0, "u2"))
        assert (first["rating"], first["rating_count"]) == (4.0, 4)
        replaced = must(eng.rate_protocol(pid, 3.0, "u2"))
        assert (replaced["rating"], replaced["rating_count"]) == (4.5, 4)
        assert must(eng.like_protocol(pid, "u2"))["likes"] == 8
        assert must(eng.like_protocol(pid, "u2"))["likes"] == 8
        assert must(eng.download_protocol(pid, "u2"))["downloads"] == 10
        assert must(eng.download_protocol(pid, "u2"))["downloads"] == 10

    def test_concurrent_votes_by_many_accounts_are_all_counted(self, tmp_path: Path) -> None:
        """Twenty accounts liking and rating at once give 20 likes, 20 ratings, exact mean."""
        maker = _file_sessionmaker(tmp_path)
        pid = ORMCommunityStore(db=maker()).share_protocol("u1", "Alice", {"name": "Hot"})[
            "protocol_id"
        ]

        def work(i: int) -> None:
            store = ORMCommunityStore(db=maker())
            store.download_protocol(pid, f"voter{i}")
            store.download_protocol(pid, f"voter{i}")
            store.like_protocol(pid, f"voter{i}")
            store.rate_protocol(pid, float(1 + i % 5), f"voter{i}")
            store.rate_protocol(pid, float(1 + i % 5), f"voter{i}")

        _run_concurrently(20, work)
        final = must(ORMCommunityStore(db=maker()).get_shared_protocol(pid))
        assert final["likes"] == 20
        assert final["downloads"] == 20
        assert final["rating_count"] == 20
        assert final["rating"] == pytest.approx(3.0)


class TestORMCommunityGroupSessions:
    def test_session_lifecycle(self) -> None:
        eng = _engine()
        s = eng.create_group_session("u1", "Host", {"title": "T"})
        sid = s["session_id"]
        assert must(eng.join_group_session(sid, "u2"))["participants"] == ["u1", "u2"]
        assert "u2" not in must(eng.leave_group_session(sid, "u2"))["participants"]
        msg = eng.send_message(sid, "u1", "Host", "hello")
        assert must(msg)["content"] == "hello"
        assert len(eng.get_messages(sid, "u1")) == 1
        assert must(eng.start_group_session(sid, "u1"))["status"] == "active"
        assert len(eng.list_active_sessions()) == 1
        assert must(eng.end_group_session(sid, "u1"))["status"] == "ended"

    def test_join_is_idempotent(self) -> None:
        eng = _engine()
        s = eng.create_group_session("u1", "Host", {"title": "T"})
        eng.join_group_session(s["session_id"], "u2")
        assert must(eng.join_group_session(s["session_id"], "u2"))["participants"].count("u2") == 1

    def test_scheduled_listing(self) -> None:
        eng = _engine()
        waiting = eng.create_group_session("u1", "Host", {"title": "Waiting"})
        active = eng.create_group_session("u1", "Host", {"title": "Active"})
        eng.start_group_session(active["session_id"], "u1")
        for i in range(205):
            done = eng.create_group_session("u1", "Host", {"title": f"Done {i}"})
            eng.end_group_session(done["session_id"], "u1")
        assert [s["session_id"] for s in eng.list_scheduled_sessions()] == [waiting["session_id"]]
        assert [s["session_id"] for s in eng.list_active_sessions()] == [active["session_id"]]

    def test_join_rejected_when_not_waiting(self) -> None:
        eng = _engine()
        s = eng.create_group_session("u1", "Host", {"title": "T"})
        eng.start_group_session(s["session_id"], "u1")  # active
        assert eng.join_group_session(s["session_id"], "u3") is None

    def test_start_and_end_wrong_host(self) -> None:
        eng = _engine()
        s = eng.create_group_session("u1", "Host", {"title": "T"})
        assert eng.start_group_session(s["session_id"], "imposter") is None
        assert eng.end_group_session(s["session_id"], "imposter") is None

    def test_leave_non_member(self) -> None:
        eng = _engine()
        s = eng.create_group_session("u1", "Host", {"title": "T"})
        assert (
            "stranger"
            not in must(eng.leave_group_session(s["session_id"], "stranger"))["participants"]
        )

    def test_session_not_found(self) -> None:
        eng = _engine()
        assert eng.join_group_session("bad", "u") is None
        assert eng.leave_group_session("bad", "u") is None
        assert eng.start_group_session("bad", "u") is None
        assert eng.end_group_session("bad", "u") is None
        assert eng.send_message("bad", "u", "n", "c") is None
        assert eng.get_messages("bad", "u") == []

    def test_messages_are_participant_private(self) -> None:
        eng = _engine()
        sid = eng.create_group_session("host", "Host", {"title": "T"})["session_id"]
        eng.send_message(sid, "host", "Host", "secret")
        # a non-participant can neither read the transcript nor post to it
        assert eng.get_messages(sid, "outsider") == []
        assert eng.send_message(sid, "outsider", "Nope", "hi") is None
        # the refused post left the transcript untouched
        assert len(eng.get_messages(sid, "host")) == 1
        # a member who joins may then read and post
        eng.join_group_session(sid, "member")
        assert must(eng.send_message(sid, "member", "Member", "hello"))["content"] == "hello"
        assert len(eng.get_messages(sid, "member")) == 2
        assert eng.get_messages(sid, "member", limit=0) == []
        assert eng.get_messages(sid, "member", limit=-5) == []


class TestORMCommunityChallenges:
    def test_challenge_lifecycle(self) -> None:
        eng = _engine()
        c = eng.create_challenge("u1", {"title": "T", "goal_value": 10})
        cid = c["challenge_id"]
        # Non-participant cannot log progress
        assert eng.update_progress(cid, "u2", 5.0) is None
        assert must(eng.join_challenge(cid, "u2"))["participants"] == ["u2"]
        assert must(eng.update_progress(cid, "u2", 5.0))["progress"]["u2"] == 5.0
        for bad_val in (float("nan"), float("inf"), True, 0.0, -2.0):
            with pytest.raises(ValueError):
                eng.update_progress(cid, "u2", bad_val)
        for i in range(205):
            eng.create_challenge("u1", {"title": f"Extra {i}"})
        assert len(eng.get_active_challenges()) == 206
        assert [ch["challenge_id"] for ch in eng.get_user_challenges("u2")] == [cid]

    def test_join_is_idempotent(self) -> None:
        eng = _engine()
        c = eng.create_challenge("u1", {"title": "T"})
        eng.join_challenge(c["challenge_id"], "u2")
        assert must(eng.join_challenge(c["challenge_id"], "u2"))["participants"].count("u2") == 1

    def test_challenge_not_found(self) -> None:
        eng = _engine()
        assert eng.join_challenge("bad", "u") is None
        assert eng.update_progress("bad", "u", 1) is None


class TestORMCommunityCapacity:
    """Group-session joins respect ``max_participants``."""

    def test_join_rejected_when_full(self) -> None:
        eng = _engine()
        s = eng.create_group_session("host", "Host", {"title": "T", "max_participants": 2})
        sid = s["session_id"]
        # Host already occupies one of the two seats.
        assert must(eng.join_group_session(sid, "u2"))["participants"] == ["host", "u2"]
        assert eng.join_group_session(sid, "u3") is None
        assert "u3" not in must(eng._load("group_session", sid))["participants"]

    def test_existing_member_rejoin_not_capacity_blocked(self) -> None:
        eng = _engine()
        s = eng.create_group_session("host", "Host", {"title": "T", "max_participants": 1})
        # The single seat is the host's; a re-join by the host stays idempotent.
        rejoined = eng.join_group_session(s["session_id"], "host")
        assert must(rejoined)["participants"] == ["host"]


class TestORMCommunityConcurrency:
    """Concurrent mutations on the persistent path lose neither state nor seats."""

    def test_capacity_holds_under_concurrent_joins(self, tmp_path: Path) -> None:
        maker = _file_sessionmaker(tmp_path)
        cap = 5
        sid = ORMCommunityStore(db=maker()).create_group_session(
            "host", "Host", {"title": "T", "max_participants": cap}
        )["session_id"]

        def work(i: int) -> None:
            ORMCommunityStore(db=maker()).join_group_session(sid, f"u{i}")

        _run_concurrently(20, work)
        participants = must(ORMCommunityStore(db=maker())._load("group_session", sid))[
            "participants"
        ]
        assert len(participants) == cap  # host + (cap - 1) joiners, never overfilled

    def test_concurrent_messages_are_all_kept(self, tmp_path: Path) -> None:
        maker = _file_sessionmaker(tmp_path)
        sid = ORMCommunityStore(db=maker()).create_group_session(
            "host", "Host", {"title": "T", "max_participants": 100}
        )["session_id"]
        workers, msgs = 12, 8

        def work(i: int) -> None:
            eng = ORMCommunityStore(db=maker())
            eng.join_group_session(sid, f"u{i}")
            for j in range(msgs):
                eng.send_message(sid, f"u{i}", f"U{i}", f"m{i}-{j}")

        _run_concurrently(workers, work)
        stored = must(ORMCommunityStore(db=maker())._load("group_session", sid))["messages"]
        assert len(stored) == workers * msgs

    def test_concurrent_downloads_count_exactly(self, tmp_path: Path) -> None:
        """Sixteen accounts downloading ten times each at once count 16: none lost or doubled."""
        maker = _file_sessionmaker(tmp_path)
        pid = ORMCommunityStore(db=maker()).share_protocol("u1", "A", {"name": "P"})["protocol_id"]
        workers, hits = 16, 10

        def work(i: int) -> None:
            eng = ORMCommunityStore(db=maker())
            for _ in range(hits):
                eng.download_protocol(pid, f"viewer{i}")

        _run_concurrently(workers, work)
        final = ORMCommunityStore(db=maker())._load("shared_protocol", pid)
        assert must(final)["downloads"] == workers


class TestORMCommunityPerformance:
    """Protocol sharing and browsing persist on the community-marketplace path."""

    def test_share_and_browse_budget(self) -> None:
        eng = _engine()
        start = time.perf_counter()
        for i in range(200):
            eng.share_protocol(f"u{i}", "X", {"name": f"P{i}", "goal": "focus"})
        eng.browse_protocols(goal="focus", limit=20)
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"community orm too slow: {elapsed:.3f}s"


def test_store_without_a_viewer_sees_only_shared_visibilities() -> None:
    """With no viewer only public and community shares are listed, read or counted."""
    eng = _engine()
    hidden = eng.share_protocol("bob", "Bob", {"name": "h", "visibility": "private"})
    shared = eng.share_protocol("bob", "Bob", {"name": "s", "visibility": "community"})
    assert {p["protocol_id"] for p in eng.browse_protocols()} == {shared["protocol_id"]}
    assert eng.get_shared_protocol(hidden["protocol_id"]) is None
    assert eng.like_protocol(hidden["protocol_id"], "alice") is None
    assert eng.rate_protocol(hidden["protocol_id"], 4.0, "alice") is None
    own = eng.get_shared_protocol(hidden["protocol_id"], viewer="bob")
    assert own is not None and (own["likes"], own["rating_count"]) == (0, 0)


def test_a_record_without_visibility_counts_as_public() -> None:
    """Records stored before the field existed stay visible; a hidden one needs its creator."""
    assert protocol_visible_to({"creator_id": "bob"}, "alice") is True
    assert protocol_visible_to({"creator_id": "bob", "visibility": "private"}, None) is False
    assert protocol_visible_to({"creator_id": "bob", "visibility": "friends"}, "bob") is True
    assert protocol_visible_to({"creator_id": "", "visibility": "private"}, "") is False


def test_a_friends_share_needs_the_friendship_answer() -> None:
    """``friends`` opens to whom ``is_friend(creator, viewer)`` accepts; ``private`` never does."""
    asked: list[tuple[str, str]] = []

    def friend_of_bob(creator: str, viewer: str) -> bool:
        asked.append((creator, viewer))
        return creator == "bob" and viewer == "alice"

    friends = {"creator_id": "bob", "visibility": "friends"}
    assert protocol_visible_to(friends, "alice", is_friend=friend_of_bob) is True
    assert protocol_visible_to(friends, "carol", is_friend=friend_of_bob) is False
    assert protocol_visible_to(friends, "alice") is False
    private = {"creator_id": "bob", "visibility": "private"}
    assert protocol_visible_to(private, "alice", is_friend=friend_of_bob) is False
    assert protocol_visible_to({"visibility": "friends"}, "alice", is_friend=friend_of_bob) is False
    assert asked == [("bob", "alice"), ("bob", "carol")]


def test_a_store_in_memory_has_no_friends() -> None:
    """Friendship lives with the database, so a memory store keeps a friends share its creator's."""
    eng = ORMCommunityStore()
    share = eng.share_protocol("bob", "Bob", {"name": "Close", "visibility": "friends"})
    assert eng.get_shared_protocol(share["protocol_id"], viewer="alice") is None
    assert eng.download_protocol(share["protocol_id"], "alice") is None
    assert eng.get_shared_protocol(share["protocol_id"], viewer="bob") is not None
