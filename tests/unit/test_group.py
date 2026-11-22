# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Group Session
"""Tests for group/multiperson session room management.

Covers room creation with defaults and explicit protocol and capacity, joining
with the missing-room, ended-room, full-room and duplicate-user guards,
starting with the missing-room, wrong-host and not-waiting guards, ending with
the not-found return, EVS updates with the missing-room and unknown-user
guards, and the group average across the missing-room, no-scores, multi-score
and partially-scored cases. The manager persists through
``PersistentEngineMixin``; these tests exercise its no-database in-memory
fallback and pin the value-snapshot contract — reads reconstruct state from
the store rather than aliasing live objects, so mutations are observed by
re-fetching. A wall-clock budget guards bulk room creation and joins.
"""

from __future__ import annotations

import time

from fluctara.sessions.group import GroupRoomManager, RoomStatus
from tests.unit._perf_budget import perf_budget


class TestCreateRoom:
    def test_defaults(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        assert room.host_user_id == "host"
        assert room.protocol_id is None
        assert room.max_participants == 10
        assert room.status == RoomStatus.WAITING
        assert len(room.room_id) == 16
        assert room.created_at
        fetched = mgr.get_room(room.room_id)
        assert fetched == room
        assert fetched is not room  # a value snapshot from the store, not an alias

    def test_explicit_protocol_and_capacity(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host", protocol_id="calm", max_participants=3)
        assert room.protocol_id == "calm"
        assert room.max_participants == 3


class TestJoinRoom:
    def test_join_success_records_participant(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        assert mgr.join_room(room.room_id, "u2", "Bob") is True
        fetched = mgr.get_room(room.room_id)
        assert fetched is not None
        participant = fetched.participants[0]
        assert participant.user_id == "u2"
        assert participant.display_name == "Bob"
        assert participant.joined_at

    def test_join_missing_room(self) -> None:
        mgr = GroupRoomManager()
        assert mgr.join_room("nope", "u2", "Bob") is False

    def test_join_ended_room(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        mgr.end_room(room.room_id)
        assert mgr.join_room(room.room_id, "u2", "Bob") is False

    def test_join_full_room(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host", max_participants=1)
        assert mgr.join_room(room.room_id, "u1", "Alice") is True
        assert mgr.join_room(room.room_id, "u2", "Bob") is False

    def test_join_duplicate_user(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        assert mgr.join_room(room.room_id, "u2", "Bob") is True
        assert mgr.join_room(room.room_id, "u2", "Bob") is False


class TestStartRoom:
    def test_start_success(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        assert mgr.start_room(room.room_id, "host") is True
        fetched = mgr.get_room(room.room_id)
        assert fetched is not None
        assert fetched.status == RoomStatus.ACTIVE
        assert fetched.started_at

    def test_start_missing_room(self) -> None:
        mgr = GroupRoomManager()
        assert mgr.start_room("nope", "host") is False

    def test_start_wrong_host(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        assert mgr.start_room(room.room_id, "intruder") is False

    def test_start_not_waiting(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        mgr.start_room(room.room_id, "host")
        assert mgr.start_room(room.room_id, "host") is False


class TestEndRoom:
    def test_end_success(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        ended = mgr.end_room(room.room_id)
        assert ended is not None
        assert ended.status == RoomStatus.ENDED
        assert ended.ended_at
        # The returned snapshot is the persisted post-mutation state.
        assert mgr.get_room(room.room_id) == ended

    def test_end_missing_room(self) -> None:
        mgr = GroupRoomManager()
        assert mgr.end_room("nope") is None


class TestUpdateEvs:
    def test_update_success(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        mgr.join_room(room.room_id, "u1", "Alice")
        assert mgr.update_evs(room.room_id, "u1", 75.0) is True
        fetched = mgr.get_room(room.room_id)
        assert fetched is not None
        assert fetched.participants[0].evs_score == 75.0

    def test_update_missing_room(self) -> None:
        mgr = GroupRoomManager()
        assert mgr.update_evs("nope", "u1", 50.0) is False

    def test_update_unknown_user(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        mgr.join_room(room.room_id, "u1", "Alice")
        assert mgr.update_evs(room.room_id, "ghost", 50.0) is False


class TestGroupEvsAvg:
    def test_missing_room(self) -> None:
        mgr = GroupRoomManager()
        assert mgr.group_evs_avg("nope") is None

    def test_no_scores_yet(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        mgr.join_room(room.room_id, "u1", "Alice")
        assert mgr.group_evs_avg(room.room_id) is None

    def test_average_of_scores(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        mgr.join_room(room.room_id, "u1", "Alice")
        mgr.join_room(room.room_id, "u2", "Bob")
        mgr.update_evs(room.room_id, "u1", 60.0)
        mgr.update_evs(room.room_id, "u2", 80.0)
        assert mgr.group_evs_avg(room.room_id) == 70.0

    def test_average_ignores_unscored_participants(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        mgr.join_room(room.room_id, "u1", "Alice")
        mgr.join_room(room.room_id, "u2", "Bob")
        mgr.update_evs(room.room_id, "u1", 90.0)
        assert mgr.group_evs_avg(room.room_id) == 90.0


class TestForgetEvs:
    """The ``PUR-BIOMETRIC`` forgetter's manager step."""

    def test_clears_the_account_score_in_every_room_and_keeps_membership(self) -> None:
        """Only the account's scores go; its seats, names and everyone else's scores stay."""
        mgr = GroupRoomManager()
        scored = [mgr.create_room(f"host-{i}") for i in range(2)]
        unscored = mgr.create_room("host-x")
        for room in (*scored, unscored):
            mgr.join_room(room.room_id, "u1", "Alice")
            mgr.join_room(room.room_id, "u2", "Bob")
            mgr.update_evs(room.room_id, "u2", 50.0)
        for room in scored:
            mgr.update_evs(room.room_id, "u1", 90.0)

        assert mgr.forget_evs("u1") == 2
        for room in (*scored, unscored):
            fetched = mgr.get_room(room.room_id)
            assert fetched is not None
            assert [(p.user_id, p.display_name, p.evs_score) for p in fetched.participants] == [
                ("u1", "Alice", None),
                ("u2", "Bob", 50.0),
            ]
            assert mgr.group_evs_avg(room.room_id) == 50.0
        assert mgr.forget_evs("u1") == 0


class TestGetRoom:
    def test_get_existing(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        fetched = mgr.get_room(room.room_id)
        assert fetched == room
        assert fetched is not room

    def test_get_missing(self) -> None:
        mgr = GroupRoomManager()
        assert mgr.get_room("nope") is None


class TestHasMember:
    def test_host_is_member(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        assert room.has_member("host") is True

    def test_host_is_member_before_any_participant_joins(self) -> None:
        # create_room does not enrol the host into `participants`; the host
        # still holds the room and must read/end it.
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        assert room.participants == []
        assert room.has_member("host") is True

    def test_joined_participant_is_member(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        mgr.join_room(room.room_id, "u1", "Alice")
        fetched = mgr.get_room(room.room_id)
        assert fetched is not None
        assert fetched.has_member("u1") is True

    def test_outsider_is_not_member(self) -> None:
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        mgr.join_room(room.room_id, "u1", "Alice")
        fetched = mgr.get_room(room.room_id)
        assert fetched is not None
        assert fetched.has_member("stranger") is False


class TestPerformance:
    def test_bulk_create_and_join(self) -> None:
        mgr = GroupRoomManager()
        start = time.perf_counter()
        for i in range(1000):
            room = mgr.create_room(f"host{i}")
            mgr.join_room(room.room_id, f"u{i}", "X")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(3.0), f"1000 create+join took {elapsed:.3f}s"
