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
and partially-scored cases. The manager is pure in-memory state with no Rust
path. A wall-clock budget guards bulk room creation and joins.
"""

from __future__ import annotations

import time

from fluctara.sessions.group import GroupSessionManager, RoomStatus


class TestCreateRoom:
    def test_defaults(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        assert room.host_user_id == "host"
        assert room.protocol_id is None
        assert room.max_participants == 10
        assert room.status == RoomStatus.WAITING
        assert len(room.room_id) == 16
        assert room.created_at
        assert mgr.get_room(room.room_id) is room

    def test_explicit_protocol_and_capacity(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host", protocol_id="calm", max_participants=3)
        assert room.protocol_id == "calm"
        assert room.max_participants == 3


class TestJoinRoom:
    def test_join_success_records_participant(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        assert mgr.join_room(room.room_id, "u2", "Bob") is True
        participant = room.participants[0]
        assert participant.user_id == "u2"
        assert participant.display_name == "Bob"
        assert participant.joined_at

    def test_join_missing_room(self):
        mgr = GroupSessionManager()
        assert mgr.join_room("nope", "u2", "Bob") is False

    def test_join_ended_room(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        mgr.end_room(room.room_id)
        assert mgr.join_room(room.room_id, "u2", "Bob") is False

    def test_join_full_room(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host", max_participants=1)
        assert mgr.join_room(room.room_id, "u1", "Alice") is True
        assert mgr.join_room(room.room_id, "u2", "Bob") is False

    def test_join_duplicate_user(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        assert mgr.join_room(room.room_id, "u2", "Bob") is True
        assert mgr.join_room(room.room_id, "u2", "Bob") is False


class TestStartRoom:
    def test_start_success(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        assert mgr.start_room(room.room_id, "host") is True
        assert room.status == RoomStatus.ACTIVE
        assert room.started_at

    def test_start_missing_room(self):
        mgr = GroupSessionManager()
        assert mgr.start_room("nope", "host") is False

    def test_start_wrong_host(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        assert mgr.start_room(room.room_id, "intruder") is False

    def test_start_not_waiting(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        mgr.start_room(room.room_id, "host")
        assert mgr.start_room(room.room_id, "host") is False


class TestEndRoom:
    def test_end_success(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        ended = mgr.end_room(room.room_id)
        assert ended is room
        assert ended.status == RoomStatus.ENDED
        assert ended.ended_at

    def test_end_missing_room(self):
        mgr = GroupSessionManager()
        assert mgr.end_room("nope") is None


class TestUpdateEvs:
    def test_update_success(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        mgr.join_room(room.room_id, "u1", "Alice")
        assert mgr.update_evs(room.room_id, "u1", 75.0) is True
        assert room.participants[0].evs_score == 75.0

    def test_update_missing_room(self):
        mgr = GroupSessionManager()
        assert mgr.update_evs("nope", "u1", 50.0) is False

    def test_update_unknown_user(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        mgr.join_room(room.room_id, "u1", "Alice")
        assert mgr.update_evs(room.room_id, "ghost", 50.0) is False


class TestGroupEvsAvg:
    def test_missing_room(self):
        mgr = GroupSessionManager()
        assert mgr.group_evs_avg("nope") is None

    def test_no_scores_yet(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        mgr.join_room(room.room_id, "u1", "Alice")
        assert mgr.group_evs_avg(room.room_id) is None

    def test_average_of_scores(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        mgr.join_room(room.room_id, "u1", "Alice")
        mgr.join_room(room.room_id, "u2", "Bob")
        mgr.update_evs(room.room_id, "u1", 60.0)
        mgr.update_evs(room.room_id, "u2", 80.0)
        assert mgr.group_evs_avg(room.room_id) == 70.0

    def test_average_ignores_unscored_participants(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        mgr.join_room(room.room_id, "u1", "Alice")
        mgr.join_room(room.room_id, "u2", "Bob")
        mgr.update_evs(room.room_id, "u1", 90.0)
        assert mgr.group_evs_avg(room.room_id) == 90.0


class TestGetRoom:
    def test_get_existing(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        assert mgr.get_room(room.room_id) is room

    def test_get_missing(self):
        mgr = GroupSessionManager()
        assert mgr.get_room("nope") is None


class TestHasMember:
    def test_host_is_member(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        assert room.has_member("host") is True

    def test_host_is_member_before_any_participant_joins(self):
        # create_room does not enrol the host into `participants`; the host
        # still holds the room and must read/end it.
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        assert room.participants == []
        assert room.has_member("host") is True

    def test_joined_participant_is_member(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        mgr.join_room(room.room_id, "u1", "Alice")
        assert room.has_member("u1") is True

    def test_outsider_is_not_member(self):
        mgr = GroupSessionManager()
        room = mgr.create_room("host")
        mgr.join_room(room.room_id, "u1", "Alice")
        assert room.has_member("stranger") is False


class TestPerformance:
    def test_bulk_create_and_join(self):
        mgr = GroupSessionManager()
        start = time.perf_counter()
        for i in range(1000):
            room = mgr.create_room(f"host{i}")
            mgr.join_room(room.room_id, f"u{i}", "X")
        elapsed = time.perf_counter() - start
        assert elapsed < 3.0, f"1000 create+join took {elapsed:.3f}s"
