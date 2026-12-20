# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reward store tests
"""The rewards store: progress, skill unlocks, challenges, leaderboard and friendships.

Each behaviour runs against the in-memory fallback and a real SQLite ``GenericStore`` so the
persisted path is the one asserted, not a mock.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.models import Base
from fluctara.rewards import store as store_module
from fluctara.rewards.challenges import ChallengeMetric, ChallengeType
from fluctara.rewards.listening import (
    CLAIM_WINDOW,
    ClaimWindowClosedError,
    Interval,
    apply_listening,
    new_listening_state,
)
from fluctara.rewards.store import (
    MAX_PENDING_FRIEND_REQUESTS,
    ChallengeClosedError,
    ChallengeNotJoinedError,
    FriendRequestLimitError,
    RewardsStore,
)


@pytest.fixture
def start() -> datetime:
    """Provide a recent completed interval away from UTC day boundaries."""
    return datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=1)


def _expire(store: RewardsStore, challenge_id: str) -> None:
    """Move the persisted one-day challenge into the past."""
    record = store._load("challenge", challenge_id)
    assert record is not None
    for key in ("starts_at", "ends_at"):
        record[key] = (datetime.fromisoformat(record[key]) - timedelta(days=2)).isoformat()
    store._store("challenge", challenge_id, record)


@pytest.fixture(params=["memory", "sqlite"])
def store(request: pytest.FixtureRequest) -> Iterator[RewardsStore]:
    """Yield a store backed by memory or by a private SQLite database."""
    if request.param == "memory":
        yield RewardsStore()
        return
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    session: Session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield RewardsStore(db=session)
    finally:
        session.close()
        engine.dispose()


def _set_xp(store: RewardsStore, user_id: str, xp: int) -> None:
    """Write XP the way server-side awarding does, bypassing every route."""
    record = store._default_progress(user_id)
    record["xp"] = xp
    record["level"] = 99  # a stored level is never trusted
    store._store("progress", user_id, record, user_id=user_id)


def test_store_clock_is_timezone_aware() -> None:
    """The real clock returns an aware UTC time."""
    assert RewardsStore._now().tzinfo is UTC


class TestProgress:
    """Reading progress."""

    def test_unknown_account_reads_empty_without_writing(self, store: RewardsStore) -> None:
        """A fresh account reads as level 1 with nothing earned, and no row is created."""
        assert store.progress("fresh") == {
            "user_id": "fresh",
            "xp": 0,
            "level": 1,
            "coins": 0,
            "streak_days": 0,
            "streak_best": 0,
            "sessions_completed": 0,
            "listening_minutes": 0,
            "achievements": [],
            "skill_nodes_unlocked": [],
        }
        assert store._load("progress", "fresh") is None

    def test_level_is_derived_from_xp(self, store: RewardsStore) -> None:
        """A stored level is ignored; the level follows the XP."""
        _set_xp(store, "u", 1000)
        assert store.progress("u")["level"] == 5

    def test_legacy_record_without_counters(self, store: RewardsStore) -> None:
        """A record missing counters reads them as zero."""
        store._store("progress", "old", {"user_id": "old", "xp": 120}, user_id="old")
        view = store.progress("old")
        assert view["coins"] == 0
        assert view["skill_nodes_unlocked"] == []
        assert view["level"] == 2


class TestListeningAwards:
    """Awards from server-timed session intervals."""

    def test_first_session_earns_time_and_the_first_achievement(
        self, store: RewardsStore, start: datetime
    ) -> None:
        """Ten minutes earn 100 XP and 2 coins plus First Step's 50 XP and 10 coins."""
        outcome = store.award_listening(
            "u",
            receipt_id="r1",
            receipt_created_at=start,
            intervals=[Interval(start, start + timedelta(minutes=10))],
        )
        assert {k: v for k, v in outcome.items() if k != "progress"} == {
            "new_seconds": 600.0,
            "xp": 150,
            "coins": 12,
            "session_counted": True,
            "achievements_earned": ["first_session"],
        }
        progress = store.progress("u")
        assert progress == outcome["progress"]
        assert (progress["xp"], progress["coins"], progress["level"]) == (150, 12, 2)
        assert (progress["streak_days"], progress["streak_best"]) == (1, 1)
        assert (progress["sessions_completed"], progress["listening_minutes"]) == (1, 10)
        assert progress["achievements"] == ["first_session"]

    def test_repeat_award_is_harmless(self, store: RewardsStore, start: datetime) -> None:
        """Awarding the same intervals again adds nothing and earns no achievement twice."""
        kwargs: dict[str, Any] = {
            "receipt_id": "r1",
            "receipt_created_at": start,
            "intervals": [Interval(start, start + timedelta(minutes=10))],
        }
        store.award_listening("u", **kwargs)
        again = store.award_listening("u", **kwargs)
        assert (again["xp"], again["coins"], again["achievements_earned"]) == (0, 0, [])
        assert store.progress("u")["xp"] == 150

    def test_three_days_earn_the_streak_achievement(self, store: RewardsStore) -> None:
        """Three local days earn Three-Day Habit and a later gap resets the streak."""
        # Keep local time between 06:00 and 18:00 so three dates always fit in 48 hours.
        now = datetime.now(UTC)
        zone = ZoneInfo("UTC" if 6 <= now.hour < 18 else "Etc/GMT+12")
        store.set_streak_time_zone("u", zone.key)
        midnight = now.astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
        past = new_listening_state()
        for day, hours in enumerate((-25, -12, 1)):
            begin = midnight + timedelta(hours=hours)
            end = begin + timedelta(minutes=2)
            outcome = store.award_listening(
                "u",
                receipt_id=f"r{day}",
                receipt_created_at=begin,
                intervals=[Interval(begin, end)],
            )
            # Build the same history a week earlier for the inactive account view.
            week = timedelta(days=7)
            apply_listening(
                past,
                receipt_id=f"r{day}",
                receipt_created_at=begin - week,
                intervals=[Interval(begin - week, end - week)],
                now=end - week,
                time_zone=zone,
            )
        assert outcome["achievements_earned"] == ["streak_3"]
        assert store.progress("u")["streak_days"] == 3
        earned = store._load("progress", "u")
        assert earned is not None
        earned["listening"] = past
        store._store("progress", "u", earned, user_id="u")
        progress = store.progress("u")
        assert (progress["streak_days"], progress["streak_best"]) == (0, 3)

    def test_refused_award_writes_nothing(self, store: RewardsStore) -> None:
        """A receipt outside the claim window leaves no record."""
        start = datetime.now(UTC) - CLAIM_WINDOW - timedelta(minutes=1)
        with pytest.raises(ClaimWindowClosedError):
            store.award_listening(
                "u",
                receipt_id="r1",
                receipt_created_at=start,
                intervals=[Interval(start, start + timedelta(minutes=5))],
            )
        assert store._load("progress", "u") is None

    def test_legacy_streak_fields_are_not_trusted(
        self, store: RewardsStore, start: datetime
    ) -> None:
        """Stored ``streak_days`` and ``streak_best`` are ignored and earn no streak achievement."""
        store._store(
            "progress",
            "old",
            {"user_id": "old", "xp": 0, "streak_days": 40, "streak_best": 90},
            user_id="old",
        )
        progress = store.progress("old")
        assert (progress["streak_days"], progress["streak_best"]) == (0, 0)
        outcome = store.award_listening(
            "old",
            receipt_id="r1",
            receipt_created_at=start,
            intervals=[Interval(start, start + timedelta(minutes=2))],
        )
        assert outcome["achievements_earned"] == ["first_session"]
        assert outcome["progress"]["streak_best"] == 1


class TestSkillUnlock:
    """Unlocking skill nodes."""

    def test_refusal_writes_nothing(self, store: RewardsStore) -> None:
        """A refused unlock returns the reason and creates no record."""
        assert store.unlock_skill_node("u", "focus_1") == {
            "unlocked": False,
            "error": "insufficient_xp",
            "required": 100,
            "available": 0,
        }
        assert store._load("progress", "u") is None

    def test_unlock_keeps_xp(self, store: RewardsStore) -> None:
        """A permitted unlock records the node and spends no XP."""
        _set_xp(store, "u", 300)
        outcome = store.unlock_skill_node("u", "focus_1")
        assert outcome["unlocked"] is True
        assert outcome["node_id"] == "focus_1"
        assert outcome["progress"]["xp"] == 300
        assert outcome["progress"]["skill_nodes_unlocked"] == ["focus_1"]
        assert store.unlock_skill_node("u", "focus_1")["error"] == "already_unlocked"

    def test_unknown_node(self, store: RewardsStore) -> None:
        """An unknown node raises KeyError."""
        with pytest.raises(KeyError):
            store.unlock_skill_node("u", "nope")


def _challenge(store: RewardsStore, days: int = 7) -> str:
    """Create a sessions challenge and return its identifier."""
    view = store.create_challenge(
        name="Five",
        description="Five sessions.",
        challenge_type=ChallengeType.WEEKLY,
        metric=ChallengeMetric.SESSIONS,
        target=5,
        duration_days=days,
        created_by="ops",
    )
    return str(view["challenge_id"])


class TestChallenges:
    """Creating, joining and progressing challenges."""

    def test_create_and_read(self, store: RewardsStore) -> None:
        """A created challenge is open, readable and listed."""
        challenge_id = _challenge(store)
        view = store.challenge(challenge_id, "alice")
        assert view["open"] is True
        assert view["participant_count"] == 0
        assert [c["challenge_id"] for c in store.open_challenges("alice")] == [challenge_id]

    def test_listing_orders_by_end_and_drops_closed_and_retired(self, store: RewardsStore) -> None:
        """Open challenges list soonest ending first; closed and retired shapes are dropped."""
        long_id = _challenge(store, days=30)
        short_id = _challenge(store, days=2)
        closing_id = _challenge(store, days=1)
        store._store("challenge", "legacy", {"challenge_id": "legacy", "participants": []})
        _expire(store, closing_id)
        listed = [c["challenge_id"] for c in store.open_challenges("alice")]
        assert listed == [short_id, long_id]
        assert closing_id not in listed

    def test_absent_and_retired_challenges_are_not_found(self, store: RewardsStore) -> None:
        """A missing id and a retired-shape record both raise KeyError everywhere."""
        store._store("challenge", "legacy", {"challenge_id": "legacy", "participants": []})
        for challenge_id in ("missing", "legacy"):
            with pytest.raises(KeyError):
                store.challenge(challenge_id, "alice")
            with pytest.raises(KeyError):
                store.join_challenge(challenge_id, "alice")
            with pytest.raises(KeyError):
                store.record_challenge_progress(challenge_id, "alice", 1.0)

    def test_join_is_idempotent_and_progress_accumulates(self, store: RewardsStore) -> None:
        """Joining twice keeps one entry; progress adds up and completes at the target."""
        challenge_id = _challenge(store)
        store.join_challenge(challenge_id, "alice")
        joined = store.join_challenge(challenge_id, "alice")
        assert joined["participant_count"] == 1
        store.record_challenge_progress(challenge_id, "alice", 3.0)
        view = store.record_challenge_progress(challenge_id, "alice", 2.0)
        assert view["your_progress"] == 5.0
        assert view["completed"] is True
        assert store.progress("alice")["xp"] == 0

    def test_progress_requires_joining(self, store: RewardsStore) -> None:
        """Progress from an account that has not joined is refused."""
        challenge_id = _challenge(store)
        with pytest.raises(ChallengeNotJoinedError):
            store.record_challenge_progress(challenge_id, "bob", 1.0)

    def test_closed_challenge_refuses_join_and_progress(self, store: RewardsStore) -> None:
        """After the window ends, joining and progress are refused but the view remains."""
        challenge_id = _challenge(store, days=1)
        store.join_challenge(challenge_id, "alice")
        _expire(store, challenge_id)
        with pytest.raises(ChallengeClosedError):
            store.join_challenge(challenge_id, "bob")
        with pytest.raises(ChallengeClosedError):
            store.record_challenge_progress(challenge_id, "alice", 1.0)
        assert store.challenge(challenge_id, "alice")["open"] is False


class TestLeaderboard:
    """Opt-in participation and ranking."""

    def test_participation_lifecycle(self, store: RewardsStore) -> None:
        """Joining sets the name, renaming keeps the opt-in time, leaving clears it."""
        assert store.leaderboard_participation("u") == {
            "participating": False,
            "display_name": None,
            "joined_at": None,
        }
        before = datetime.now(UTC)
        joined = store.join_leaderboard("u", "  Calm   River ")
        joined_at = datetime.fromisoformat(joined["joined_at"])
        assert before <= joined_at <= datetime.now(UTC)
        assert joined == {
            "participating": True,
            "display_name": "Calm River",
            "joined_at": joined_at.isoformat(),
        }
        renamed = store.join_leaderboard("u", "River")
        assert renamed["display_name"] == "River"
        assert renamed["joined_at"] == joined_at.isoformat()
        assert store.leave_leaderboard("u")["participating"] is False
        assert store.leave_leaderboard("u")["participating"] is False

    def test_policy_violation_writes_nothing(self, store: RewardsStore) -> None:
        """A refused display name raises and leaves the account out."""
        with pytest.raises(ValueError, match="'@'"):
            store.join_leaderboard("u", "me@example.org")
        assert store.leaderboard_participation("u")["participating"] is False

    def test_global_board_lists_opted_in_accounts_by_stored_xp(self, store: RewardsStore) -> None:
        """Only opted-in accounts rank, by server XP, without account ids, with the caller's row."""
        _set_xp(store, "alice", 500)
        _set_xp(store, "bob", 900)
        _set_xp(store, "hidden", 10_000)
        store.join_leaderboard("alice", "Alice")
        store.join_leaderboard("bob", "Bob")
        store.join_leaderboard("carol", "Carol")
        board = store.global_leaderboard("alice", limit=2, offset=0)
        assert board["total"] == 3
        assert [r["display_name"] for r in board["leaderboard"]] == ["Bob", "Alice"]
        assert board["you"] == {
            "rank": 2,
            "display_name": "Alice",
            "xp": 500,
            "level": 4,
            "is_you": True,
        }
        page_two = store.global_leaderboard("alice", limit=2, offset=2)
        assert [r["display_name"] for r in page_two["leaderboard"]] == ["Carol"]
        assert page_two["leaderboard"][0]["xp"] == 0
        assert "alice" not in repr(board) and "bob" not in repr(board)
        assert store.global_leaderboard("hidden", limit=10, offset=0)["you"] is None


class TestFriends:
    """Friendship by mutual request."""

    def test_mutual_request_makes_friends(self, store: RewardsStore) -> None:
        """A request is pending until the other account asks too."""
        assert store.request_friend("alice", "bob") == {"friend_id": "bob", "status": "requested"}
        assert store.request_friend("alice", "bob")["status"] == "requested"
        assert store.friends("alice") == {"friends": [], "requested": ["bob"], "incoming": []}
        assert store.friends("bob") == {"friends": [], "requested": [], "incoming": ["alice"]}
        assert store.request_friend("bob", "alice") == {"friend_id": "alice", "status": "friends"}
        assert store.friends("alice") == {"friends": ["bob"], "requested": [], "incoming": []}
        assert store.friends("bob")["friends"] == ["alice"]

    def test_self_request_refused(self, store: RewardsStore) -> None:
        """An account cannot befriend itself."""
        with pytest.raises(ValueError, match="itself"):
            store.request_friend("alice", "alice")

    def test_removal_ends_both_directions(self, store: RewardsStore) -> None:
        """Removing a friend leaves neither account related to the other."""
        store.request_friend("alice", "bob")
        store.request_friend("bob", "alice")
        empty: dict[str, list[str]] = {"friends": [], "requested": [], "incoming": []}
        assert store.remove_friend("bob", "alice") == empty
        assert store.friends("alice") == empty

    def test_declining_an_incoming_request(self, store: RewardsStore) -> None:
        """The recipient can decline; the requester's request is withdrawn with it."""
        store.request_friend("alice", "bob")
        store.remove_friend("bob", "alice")
        assert store.friends("alice")["requested"] == []

    def test_request_counts_only_while_the_requester_row_exists(self, store: RewardsStore) -> None:
        """Deleting the requester's own rows withdraws its request from the recipient's view."""
        store.request_friend("alice", "bob")
        store.request_friend("bob", "alice")
        for row in store._list_entities("friend_request", user_id="alice", limit=None):
            store._delete_owned(
                "friend_request", store_module._pair_key("alice", row["to_id"]), "alice"
            )
        assert store.friends("bob") == {"friends": [], "requested": ["alice"], "incoming": []}
        assert store.are_friends("bob", "alice") is False

    def test_are_friends_answers_what_friends_lists(self, store: RewardsStore) -> None:
        """Friends only once both asked, in either order of the pair, never with oneself."""
        assert store.are_friends("alice", "bob") is False
        store.request_friend("alice", "bob")
        assert (store.are_friends("alice", "bob"), store.are_friends("bob", "alice")) == (
            False,
            False,
        )
        store.request_friend("bob", "alice")
        assert store.are_friends("alice", "bob") and store.are_friends("bob", "alice")
        assert store.friends("alice")["friends"] == ["bob"]
        assert not store.are_friends("alice", "alice")
        assert not store.are_friends("", "bob")
        store.remove_friend("bob", "alice")
        assert (store.are_friends("alice", "bob"), store.friends("alice")["friends"]) == (False, [])

    def test_request_limit(self, store: RewardsStore) -> None:
        """The production pending limit is per sender and permits retries and withdrawals."""
        assert MAX_PENDING_FRIEND_REQUESTS == 200
        recipients = [f"friend-{index:03d}" for index in range(MAX_PENDING_FRIEND_REQUESTS)]
        for recipient in recipients:
            assert store.request_friend("alice", recipient)["status"] == "requested"

        with pytest.raises(FriendRequestLimitError):
            store.request_friend("alice", "bob")
        assert store.friends("bob")["incoming"] == []
        assert store.request_friend("alice", recipients[0])["status"] == "requested"
        assert store.friends("alice")["requested"] == recipients
        assert store.request_friend("carol", "bob")["status"] == "requested"

        store.remove_friend("alice", recipients[0])
        assert store.friends(recipients[0])["incoming"] == []
        assert store.request_friend("alice", "bob")["status"] == "requested"
        assert store.friends("bob")["incoming"] == ["alice", "carol"]
        with pytest.raises(FriendRequestLimitError):
            store.request_friend("alice", recipients[0])

    def test_friends_board_includes_only_opted_in_friends_and_caller(
        self, store: RewardsStore
    ) -> None:
        """The friends board ranks the caller and mutual friends who opted in."""
        for account, xp in (("alice", 100), ("bob", 300), ("carol", 200), ("dave", 50)):
            _set_xp(store, account, xp)
            store.join_leaderboard(account, account.title())
        store.request_friend("alice", "bob")
        store.request_friend("bob", "alice")
        store.request_friend("alice", "carol")
        board = store.friends_leaderboard("alice")["leaderboard"]
        assert [r["display_name"] for r in board] == ["Bob", "Alice"]
