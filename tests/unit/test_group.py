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
re-fetching. A processor-time budget guards bulk room creation and joins.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, event, insert
from sqlalchemy.engine import Connection
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db import field_seal
from fluctara.db.models import Base, GenericStore
from fluctara.rewards.store import RewardsStore
from fluctara.sessions.group import (
    JOIN_CODE_ALPHABET,
    JOIN_FAILURE_LIMIT,
    JOIN_FAILURE_WINDOW,
    SHARE_SCOPES,
    GroupRoom,
    GroupRoomManager,
    JoinAttemptsExceededError,
    Participant,
    RoomStatus,
    ShareScope,
    average_band,
    average_tick,
    epoch_ms,
    normalise_join_code,
    server_now,
    synchrony_band,
    synchrony_index,
    valid_evs_score,
    valid_feeling,
    valid_intensity,
)
from tests.group_clock_support import START, GroupClock, install_group_clock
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
        room = mgr.create_room("host", max_participants=2)
        assert mgr.join_room(room.room_id, "u1", "Alice") is True
        assert mgr.join_room(room.room_id, "u2", "Bob") is True
        assert mgr.join_room(room.room_id, "u3", "Carol") is False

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


def _scored_room(mgr: GroupRoomManager, shares: dict[str, tuple[str, float | None]]) -> str:
    """A room hosted by ``host`` whose participants have the given ``(share, score)``."""
    room = mgr.create_room("host")
    for uid, (share, score) in shares.items():
        mgr.join_room(room.room_id, uid, uid.title())
        if score is not None:
            mgr.update_evs(room.room_id, uid, score)
        mgr.set_share(room.room_id, uid, share)
    return room.room_id


class TestGroupEvsAvg:
    """The average exists from three sharers and never pins down one hidden score."""

    def test_missing_room(self) -> None:
        mgr = GroupRoomManager()
        assert mgr.group_evs_avg("nope", "host") is None

    def test_no_scores_yet(self) -> None:
        mgr = GroupRoomManager()
        rid = _scored_room(mgr, {"u1": ("aggregate", None)})
        assert mgr.group_evs_avg(rid, "host") is None

    def test_fewer_than_three_sharers_give_no_average(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Two shared scores and one kept private are not enough, however long one waits."""
        clock = install_group_clock(monkeypatch)
        mgr = GroupRoomManager()
        rid = _scored_room(
            mgr, {"u1": ("aggregate", 60.0), "u2": ("aggregate", 80.0), "u3": ("none", 70.0)}
        )
        clock.advance_ticks(3)
        assert mgr.group_evs_avg(rid, "host") is None

    def test_average_of_three_sharers_ignores_unscored_and_private(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Private and unscored participants neither count nor block the average."""
        clock = install_group_clock(monkeypatch)
        mgr = GroupRoomManager()
        rid = _scored_room(
            mgr,
            {
                "u1": ("aggregate", 60.0),
                "u2": ("aggregate", 80.0),
                "u3": ("aggregate", 70.0),
                "u4": ("none", 10.0),
                "u5": ("aggregate", None),
            },
        )
        clock.advance_ticks(2)
        assert mgr.group_evs_avg(rid, "host") == 70.0
        assert mgr.group_evs_avg(rid, "u1") == 70.0

    def test_exactly_one_hidden_score_withholds_the_average(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Seeing two of three shared scores would give away the third, so no average then."""
        clock = install_group_clock(monkeypatch)
        mgr = GroupRoomManager()
        rid = _scored_room(
            mgr, {"bob": ("room", 30.0), "carol": ("room", 30.0), "alice": ("aggregate", 90.0)}
        )
        clock.advance_ticks(2)
        assert mgr.group_evs_avg(rid, "dave") is None
        assert mgr.group_evs_avg(rid, "bob") is None
        assert mgr.group_evs_avg(rid, "alice") == 50.0

    def test_host_shares_count_as_hidden_from_other_members(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Host-only scores are hidden from members, visible to the host."""
        clock = install_group_clock(monkeypatch)
        mgr = GroupRoomManager()
        rid = _scored_room(
            mgr, {"bob": ("host", 30.0), "carol": ("host", 30.0), "alice": ("aggregate", 90.0)}
        )
        clock.advance_ticks(2)
        assert mgr.group_evs_avg(rid, "host") is None
        assert mgr.group_evs_avg(rid, "dave") == 50.0


class TestReleasedAverage:
    """The average is released in 5-point bands, once a tick, a whole tick after a change."""

    def _room(self, monkeypatch: pytest.MonkeyPatch) -> tuple[GroupRoomManager, str, GroupClock]:
        """Three aggregate sharers (60, 70, 80) and one private member, all at the start tick."""
        clock = install_group_clock(monkeypatch)
        mgr = GroupRoomManager()
        rid = _scored_room(
            mgr,
            {
                "a": ("aggregate", 60.0),
                "b": ("aggregate", 70.0),
                "c": ("aggregate", 80.0),
                "p": ("none", 5.0),
            },
        )
        return mgr, rid, clock

    def test_bands_round_halves_upwards_and_keep_the_scale_ends(self) -> None:
        assert [average_band(x) for x in (0.0, 2.4, 2.5, 62.4, 62.5, 97.6, 100.0)] == [
            0.0,
            0.0,
            5.0,
            60.0,
            65.0,
            100.0,
            100.0,
        ]

    def test_the_clock_is_the_real_one_unless_a_test_moves_it(self) -> None:
        before = datetime.now(UTC)
        assert before <= server_now() <= datetime.now(UTC)
        assert average_tick(START) * 30_000 == epoch_ms(START)
        assert average_tick(START + timedelta(milliseconds=29_999)) == average_tick(START)

    def test_a_new_sharing_set_waits_one_whole_tick(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Seen at tick T, the set's first band comes at T + 2, not at the next boundary."""
        mgr, rid, clock = self._room(monkeypatch)
        assert mgr.group_evs_avg(rid, "host") is None
        clock.advance_ticks(1)
        assert mgr.group_evs_avg(rid, "host") is None
        clock.advance_ticks(1)
        assert mgr.group_evs_avg(rid, "host") == 70.0

    def test_the_band_moves_at_most_once_a_tick(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A read may release the band; the next sharer's score announces it, once."""
        mgr, rid, clock = self._room(monkeypatch)
        clock.advance_ticks(2)
        assert mgr.group_evs_avg(rid, "host") == 70.0
        assert mgr.store_evs(rid, "a", 90.0) is True
        assert mgr.store_evs(rid, "c", 80.0) is False
        assert mgr.group_evs_avg(rid, "host") == 70.0
        clock.advance_ticks(1)
        assert mgr.group_evs_avg(rid, "host") == 80.0
        assert mgr.store_evs(rid, "b", 70.0) is True
        clock.advance_ticks(1)
        assert mgr.store_evs(rid, "b", 71.0) is False
        assert mgr.store_evs(rid, "nobody", 50.0) is None

    def test_a_private_score_never_announces_and_never_swallows_the_announcement(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The private member's score releases the band silently; the next sharer announces it."""
        mgr, rid, clock = self._room(monkeypatch)
        clock.advance_ticks(2)
        assert mgr.store_evs(rid, "p", 55.0) is False
        assert mgr.store_evs(rid, "a", 60.0) is True
        assert mgr.store_evs(rid, "b", 70.0) is False

    def test_a_band_is_announced_again_after_it_was_dropped(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Dropped and released again at the same value, the band is still news to the room."""
        mgr, rid, clock = self._room(monkeypatch)
        clock.advance_ticks(2)
        assert mgr.store_evs(rid, "a", 60.0) is True
        mgr.set_share(rid, "a", "none")
        mgr.set_share(rid, "a", "aggregate")
        clock.advance_ticks(2)
        assert mgr.store_evs(rid, "b", 70.0) is True

    def test_a_read_releases_what_is_due_without_any_write(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A release due since the last write happens on a read (no timers)."""
        mgr, rid, clock = self._room(monkeypatch)
        clock.advance_ticks(5)
        stored = mgr.get_room(rid)
        assert stored is not None and (stored.release or {}).get("band") is None
        refreshed = mgr.refresh_room(rid)
        assert refreshed is not None and refreshed.shared_average_for("host") == 70.0
        assert mgr.refresh_room("nope") is None

    def test_a_joining_sharer_keeps_the_old_band_until_the_wait_is_over(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mgr, rid, clock = self._room(monkeypatch)
        clock.advance_ticks(2)
        assert mgr.group_evs_avg(rid, "host") == 70.0
        mgr.join_room(rid, "d", "D")
        mgr.update_evs(rid, "d", 90.0)
        mgr.set_share(rid, "d", "aggregate")
        clock.advance_ticks(1)
        assert mgr.group_evs_avg(rid, "host") == 70.0
        mgr.set_share(rid, "d", "aggregate")
        clock.advance_ticks(1)
        assert mgr.group_evs_avg(rid, "host") == 75.0

    def test_each_further_change_restarts_the_wait(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mgr, rid, clock = self._room(monkeypatch)
        clock.advance_ticks(1)
        mgr.join_room(rid, "d", "D")
        mgr.update_evs(rid, "d", 90.0)
        mgr.set_share(rid, "d", "aggregate")
        clock.advance_ticks(1)
        assert mgr.group_evs_avg(rid, "host") is None
        clock.advance_ticks(1)
        assert mgr.group_evs_avg(rid, "host") == 75.0

    @pytest.mark.parametrize("how", ["share none", "leave", "forget"])
    def test_a_band_never_stands_on_a_score_no_longer_shared(
        self, monkeypatch: pytest.MonkeyPatch, how: str
    ) -> None:
        """Lowering to none, leaving or withdrawing drops the band at once, ids and all."""
        mgr, rid, clock = self._room(monkeypatch)
        mgr.join_room(rid, "d", "D")
        mgr.update_evs(rid, "d", 50.0)
        mgr.set_share(rid, "d", "aggregate")
        clock.advance_ticks(2)
        assert mgr.group_evs_avg(rid, "host") == 65.0
        if how == "share none":
            mgr.set_share(rid, "a", "none")
        elif how == "leave":
            mgr.leave_room(rid, "a")
        else:
            assert mgr.forget_evs("a") == 1
        room = mgr.get_room(rid)
        assert room is not None and room.release is not None
        assert room.release["band"] is None
        assert all(uid != "a" for uid, _ in room.release["set"])
        assert mgr.group_evs_avg(rid, "host") is None
        clock.advance_ticks(1)
        assert mgr.group_evs_avg(rid, "host") is None
        clock.advance_ticks(1)
        assert mgr.group_evs_avg(rid, "host") == 65.0

    def test_dropping_below_three_sharers_withholds_at_once(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mgr, rid, clock = self._room(monkeypatch)
        clock.advance_ticks(2)
        mgr.set_share(rid, "c", "none")
        clock.advance_ticks(3)
        assert mgr.group_evs_avg(rid, "host") is None

    def test_a_scope_change_that_leaves_one_hidden_now_withholds_at_once(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Released over a, b (aggregate) and c, d (room): c sees it until b shares with all."""
        clock = install_group_clock(monkeypatch)
        mgr = GroupRoomManager()
        rid = _scored_room(
            mgr,
            {
                "a": ("aggregate", 60.0),
                "b": ("aggregate", 70.0),
                "c": ("room", 80.0),
                "d": ("room", 70.0),
            },
        )
        clock.advance_ticks(2)
        assert mgr.group_evs_avg(rid, "c") == mgr.group_evs_avg(rid, "host") == 70.0
        mgr.set_share(rid, "b", "room")
        assert mgr.group_evs_avg(rid, "c") is None
        assert mgr.group_evs_avg(rid, "host") is None

    def test_the_released_set_still_counts_when_the_live_set_grew(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Released over a (aggregate), b and c (room): b may not have it while that band stands.

        Once d shares too, two scores are hidden from b among those sharing now, but the
        standing band still covers only a, b and c — b could still read a off it.
        """
        clock = install_group_clock(monkeypatch)
        mgr = GroupRoomManager()
        rid = _scored_room(
            mgr, {"a": ("aggregate", 60.0), "b": ("room", 70.0), "c": ("room", 80.0)}
        )
        clock.advance_ticks(2)
        assert mgr.group_evs_avg(rid, "a") == 70.0
        assert mgr.group_evs_avg(rid, "b") is None
        mgr.join_room(rid, "d", "D")
        mgr.update_evs(rid, "d", 40.0)
        mgr.set_share(rid, "d", "aggregate")
        assert mgr.group_evs_avg(rid, "b") is None
        clock.advance_ticks(2)
        assert mgr.group_evs_avg(rid, "b") == 65.0

    def test_a_standing_band_is_withheld_below_three_live_sharers(self) -> None:
        """Defence in depth: a stored band never outlives the live three-sharer minimum.

        The release step drops such a band itself; a snapshot rebuilt from a payload
        written otherwise (an older version, a hand-made fixture) is still held to it.
        """
        room = GroupRoom(
            room_id="r",
            host_user_id="host",
            protocol_id=None,
            participants=[
                Participant("a", "A", evs_score=60.0, share="aggregate"),
                Participant("b", "B", evs_score=70.0, share="aggregate"),
            ],
            release={"tick": 1, "band": 65.0, "set": [["a", "aggregate"], ["b", "aggregate"]]},
        )
        assert room.shared_average_for("host") is None

    def test_the_release_state_is_never_in_a_room_view(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mgr, rid, clock = self._room(monkeypatch)
        clock.advance_ticks(2)
        room = mgr.refresh_room(rid)
        assert room is not None and room.release is not None
        for viewer in ("host", "a"):
            view = room.view_for(viewer)
            assert "release" not in view and "pending_release" not in view

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (0, 0.0),
            (100, 100.0),
            (55.5, 55.5),
            (True, None),
            (False, None),
            (-0.1, None),
            (100.1, None),
            (float("nan"), None),
            (float("inf"), None),
            (10**400, None),
            ("50", None),
            (None, None),
        ],
    )
    def test_only_a_real_number_from_0_to_100_is_a_score(
        self, value: object, expected: float | None
    ) -> None:
        assert valid_evs_score(value) == expected


def _reporting_room(
    mgr: GroupRoomManager, reports: dict[str, tuple[str, int | None, int | None]]
) -> str:
    """A room hosted by ``host`` whose participants report ``(self_report_share, calm, alert)``."""
    room = mgr.create_room("host")
    for uid, (scope, calm, alert) in reports.items():
        mgr.join_room(room.room_id, uid, uid.title())
        mgr.set_self_report_share(room.room_id, uid, scope)
        if calm is not None or alert is not None:
            mgr.store_feeling(room.room_id, uid, calm, alert)
    return room.room_id


class TestSelfReport:
    """Calm, alert and the check-in note: shared under their own scope, banded like the score."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [(1, 1), (3, 3), (5, 5), (0, None), (6, None), (True, None), (3.0, None), ("3", None)],
    )
    def test_a_feeling_is_a_whole_number_from_1_to_5(
        self, value: object, expected: int | None
    ) -> None:
        assert valid_feeling(value) == expected

    def test_feelings_are_stored_one_or_both_at_a_time(self) -> None:
        mgr = GroupRoomManager()
        rid = _reporting_room(mgr, {"a": ("none", None, None)})
        assert mgr.store_feeling(rid, "a", calm=2) is False
        assert mgr.store_feeling(rid, "a", alert=4) is False
        room = mgr.get_room(rid)
        assert room is not None and (room.participants[0].calm, room.participants[0].alert) == (
            2,
            4,
        )
        assert mgr.store_feeling(rid, "nobody", calm=3) is None
        for bad in ({}, {"calm": 0}, {"alert": True}, {"calm": 2.5}):
            with pytest.raises(ValueError, match="calm"):
                mgr.store_feeling(rid, "a", **bad)

    def test_no_feeling_after_the_end(self) -> None:
        mgr = GroupRoomManager()
        rid = _reporting_room(mgr, {"a": ("room", None, None)})
        mgr.end_room(rid)
        assert mgr.store_feeling(rid, "a", calm=3) is None

    def test_the_scope_is_its_own_and_survives_a_biometric_withdrawal(self) -> None:
        """Self-report needs no biometric choice, and forgetting the score leaves it alone."""
        mgr = GroupRoomManager()
        rid = _reporting_room(mgr, {"a": ("room", 4, 2)})
        mgr.update_evs(rid, "a", 70.0)
        mgr.set_share(rid, "a", "room")
        mgr.forget_evs("a")
        room = mgr.get_room(rid)
        assert room is not None
        seat = room.participants[0]
        assert (seat.evs_score, seat.share) == (None, "none")
        assert (seat.calm, seat.alert, seat.self_report_share) == (4, 2, "room")
        with pytest.raises(ValueError, match="share must be one of"):
            mgr.set_self_report_share(rid, "a", "everyone")
        assert mgr.set_self_report_share(rid, "nobody", "room") is False

    def test_who_sees_calm_alert_and_the_note(self) -> None:
        """Calm / alert follow the scope; the note goes to its writer and at most the host."""
        mgr = GroupRoomManager()
        rid = _reporting_room(
            mgr,
            {
                "r": ("room", 4, 3),
                "h": ("host", 2, 2),
                "g": ("aggregate", 5, 1),
                "n": ("none", 3, 3),
            },
        )
        mgr.start_room(rid, "host")
        for uid in ("r", "h", "g", "n"):
            assert mgr.check_in(rid, uid, note=f"  note of {uid}  ") is not None
        room = mgr.get_room(rid)
        assert room is not None

        def seen(viewer: str) -> dict[str, tuple[Any, Any, Any]]:
            return {
                row["user_id"]: (row["calm"], row["alert"], row["note"])
                for row in room.roster_for(viewer)
            }

        assert seen("host") == {
            "r": (4, 3, "note of r"),
            "h": (2, 2, "note of h"),
            "g": (None, None, None),
            "n": (None, None, None),
        }
        assert seen("g") == {
            "r": (4, 3, None),
            "h": (None, None, None),
            "g": (5, 1, "note of g"),
            "n": (None, None, None),
        }
        own = next(row for row in room.roster_for("n") if row["user_id"] == "n")
        assert own["self_report_share"] == "none" and own["note"] == "note of n"
        assert "self_report_share" not in next(
            row for row in room.roster_for("n") if row["user_id"] == "r"
        )

    def test_calm_and_alert_are_released_in_half_point_bands(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """2, 3, 5 → 3.33 → 3.5 and 4, 4, 5 → 4.33 → 4.5, a whole tick after the set formed."""
        clock = install_group_clock(monkeypatch)
        mgr = GroupRoomManager()
        rid = _reporting_room(
            mgr, {"a": ("aggregate", 2, 4), "b": ("aggregate", 3, 4), "c": ("aggregate", 5, 5)}
        )
        forming = mgr.refresh_room(rid)
        assert forming is not None
        assert forming.shared_feeling_for("host") == {"calm": None, "alert": None}
        clock.advance_ticks(2)
        room = mgr.refresh_room(rid)
        assert room is not None and room.shared_feeling_for("host") == {"calm": 3.5, "alert": 4.5}
        assert room.shared_feeling_for("a") == {"calm": 3.5, "alert": 4.5}
        assert room.shared_average_for("host") is None
        for viewer in ("host", "a"):
            view = room.view_for(viewer)
            assert not {"calm_release", "calm_pending", "alert_release", "alert_pending"} & set(
                view
            )

    def test_a_feeling_announces_a_band_once_and_a_private_one_never(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = install_group_clock(monkeypatch)
        mgr = GroupRoomManager()
        rid = _reporting_room(
            mgr,
            {
                "a": ("aggregate", 2, 4),
                "b": ("aggregate", 3, 4),
                "c": ("aggregate", 5, 5),
                "p": ("none", 1, 1),
            },
        )
        clock.advance_ticks(2)
        assert mgr.store_feeling(rid, "p", calm=1) is False
        assert mgr.store_feeling(rid, "a", calm=2) is True
        assert mgr.store_feeling(rid, "b", calm=3) is False

    def test_only_a_written_value_the_writer_holds_announces_a_band(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A note alone, or the other metric, never uses up the announcement of a band."""
        clock = install_group_clock(monkeypatch)
        mgr = GroupRoomManager()
        rid = _reporting_room(
            mgr,
            {
                "a": ("aggregate", 3, None),
                "b": ("aggregate", 4, None),
                "c": ("aggregate", 5, None),
                "d": ("aggregate", None, None),
                "e": ("aggregate", None, 2),
            },
        )
        mgr.start_room(rid, "host")
        clock.advance_ticks(2)
        noted = mgr.check_in(rid, "d", note="just a note")
        assert noted is not None and noted[1] is False
        assert mgr.store_feeling(rid, "e", alert=3) is False
        assert mgr.store_feeling(rid, "a", calm=3) is True
        assert mgr.store_feeling(rid, "b", calm=4) is False

    def test_a_check_in_runs_while_active_paused_or_ended_and_keeps_notes_short(self) -> None:
        mgr = GroupRoomManager()
        rid = _reporting_room(mgr, {"a": ("host", None, None)})
        assert mgr.check_in(rid, "a", calm=3) is None
        mgr.start_room(rid, "host")
        outcome = mgr.check_in(rid, "a", calm=3, note="  fine  ")
        assert outcome is not None and outcome[0].participants[0].note == "fine"
        assert outcome[1] is False
        mgr.end_room(rid)
        ended = mgr.check_in(rid, "a", alert=5, note="   ")
        assert ended is not None
        seat = ended[0].participants[0]
        assert (seat.calm, seat.alert, seat.note) == (3, 5, None)
        assert mgr.check_in(rid, "a", note="x" * 280) is not None
        with pytest.raises(ValueError, match="at most 280"):
            mgr.check_in(rid, "a", note=" " + "x" * 281)
        with pytest.raises(ValueError, match="needs calm, alert or a note"):
            mgr.check_in(rid, "a")
        with pytest.raises(ValueError, match="whole numbers"):
            mgr.check_in(rid, "a", calm=9)
        assert mgr.check_in(rid, "nobody", calm=3) is None


def _ring(scores: list[float], start: int = 0) -> list[list[float]]:
    """A ``[tick, score]`` ring over consecutive ticks from ``start``."""
    return [[float(start + i), score] for i, score in enumerate(scores)]


class TestSynchrony:
    """How together the room is: pairwise correlation of the sharers' recent scores."""

    def test_the_index_correlates_common_ticks_and_needs_three_in_valid_pairs(self) -> None:
        rising = [50.0, 52.0, 51.0, 55.0, 57.0, 60.0]
        assert synchrony_index([_ring(rising), _ring(rising), _ring(rising)]) == pytest.approx(1.0)
        falling = [100 - x for x in rising]
        mixed = synchrony_index([_ring(rising), _ring(rising), _ring(falling)])
        assert mixed == pytest.approx(-1 / 3)
        # Two sharers only; a flat series; fewer than six common ticks — none count.
        assert synchrony_index([_ring(rising), _ring(rising)]) is None
        flat = [70.0] * 6
        assert synchrony_index([_ring(rising), _ring(rising), _ring(flat)]) is None
        shifted = _ring(rising, start=3)
        assert synchrony_index([_ring(rising), _ring(rising), shifted]) is None
        # Pairs are taken over the ticks both have, wherever each ring starts.
        long = _ring([*rising, 61.0, 63.0])
        late = _ring([*rising[2:], 61.0, 63.0], start=2)
        assert synchrony_index([long, late, _ring(rising)]) == pytest.approx(1.0)

    def test_flat_series_never_correlate_even_through_rounding(self) -> None:
        """Six equal decimals average one unit off; that residue must not read as ±1."""
        assert synchrony_index([_ring([55.3] * 6), _ring([55.3] * 6), _ring([62.7] * 6)]) is None
        rising = [50.0, 52.0, 51.0, 55.0, 57.0, 60.0]
        assert synchrony_index([_ring(rising), _ring(rising), _ring([55.3] * 6)]) is None
        # Values that differ but whose variance cannot be represented count as flat too.
        tiny = [5e-324, 1e-323] * 3
        assert synchrony_index([_ring(tiny), _ring(tiny), _ring(tiny)]) is None

    @pytest.mark.parametrize(
        ("index", "band"),
        [
            (1.0, 1.0),
            (0.96, 1.0),
            (0.25, 0.3),
            (0.24, 0.2),
            (-0.04, 0.0),
            (-0.25, -0.2),
            (-1.0, -1.0),
        ],
    )
    def test_bands_are_exact_tenths_and_never_minus_zero(self, index: float, band: float) -> None:
        released = synchrony_band(index)
        assert released == band and str(released) == str(band)
        assert str(synchrony_band(-0.04)) == "0.0"

    def test_the_ring_keeps_ten_ticks_while_sharing_and_clears_on_none_or_withdrawal(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = install_group_clock(monkeypatch)
        mgr = GroupRoomManager()
        rid = _scored_room(mgr, {"a": ("aggregate", None), "p": ("none", None)})
        for k in range(12):
            mgr.update_evs(rid, "a", 50.0 + k)
            mgr.update_evs(rid, "a", 60.0 + k)
            mgr.update_evs(rid, "p", 40.0 + k)
            clock.advance_ticks(1)
        room = mgr.get_room(rid)
        assert room is not None
        seats = {p.user_id: p for p in room.participants}
        assert [score for _, score in seats["a"].evs_ring] == [60.0 + k for k in range(2, 12)]
        assert seats["p"].evs_ring == []
        assert all("evs_ring" not in row for row in room.roster_for("host"))
        mgr.set_share(rid, "a", "none")
        room = mgr.get_room(rid)
        assert room is not None and room.participants[0].evs_ring == []
        mgr.set_share(rid, "a", "room")
        mgr.update_evs(rid, "a", 70.0)
        mgr.forget_evs("a")
        room = mgr.get_room(rid)
        assert room is not None and room.participants[0].evs_ring == []

    def test_the_index_is_released_like_an_average_and_announced_once(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Rings reach six ticks at T5; the band follows at T7 and is announced once."""
        clock = install_group_clock(monkeypatch)
        mgr = GroupRoomManager()
        rid = _scored_room(
            mgr, {"a": ("aggregate", None), "b": ("aggregate", None), "c": ("room", None)}
        )
        announced: list[list[bool]] = []
        for k in range(8):
            step = k * (1 + k % 2)
            told = []
            for uid, score in (("a", 50.0 + step), ("b", 60.0 + step), ("c", 90.0 - step)):
                posted = mgr.post_evs(rid, uid, score)
                assert posted is not None
                told.append(posted.synchrony)
            announced.append(told)
            room = mgr.refresh_room(rid)
            assert room is not None
            # a and b rise together, c falls: (1 − 1 − 1) / 3 → the −0.3 band.
            assert room.shared_sync_for("host") == (-0.3 if k >= 7 else None)
            clock.advance_ticks(1)
        # The first sharer to post once the band is out announces it; nobody else does.
        assert announced == [[False] * 3] * 7 + [[True, False, False]]
        assert mgr.post_evs(rid, "nobody", 50.0) is None
        room = mgr.refresh_room(rid)
        assert room is not None
        # c shares with the room, a and b only into the bands: c sees one hidden pair-mate
        # less than the host does, but two (a, b) stay hidden from c — the band stands.
        assert room.shared_sync_for("c") == -0.3
        assert "sync_release" not in room.view_for("host")

    @pytest.mark.parametrize("quiet", ["flat", "silent"])
    def test_a_sharer_outside_every_pair_is_not_counted_as_hidden(
        self, monkeypatch: pytest.MonkeyPatch, quiet: str
    ) -> None:
        """A flat or silent fourth sharer takes no part, so c stays the one hidden contributor.

        a and b share with the room, c and d only into the bands. d is either flat or stops
        posting after six ticks; either way the index covers a, b and c alone, and a viewer
        who sees a and b could read c off it — so it is withheld, and d is not in its set.
        """
        clock = install_group_clock(monkeypatch)
        mgr = GroupRoomManager()
        rid = _scored_room(
            mgr,
            {
                "a": ("room", None),
                "b": ("room", None),
                "c": ("aggregate", None),
                "d": ("aggregate", None),
            },
        )
        for k in range(14):
            step = k * (1 + k % 2)
            for uid in ("a", "b", "c"):
                mgr.update_evs(rid, uid, 50.0 + step)
            if quiet == "flat":
                posted = mgr.post_evs(rid, "d", 50.0)
                assert posted is not None and posted.synchrony is False
            elif k < 6:
                mgr.update_evs(rid, "d", 50.0 + step)
            clock.advance_ticks(1)
        room = mgr.refresh_room(rid)
        assert room is not None and room.sync_release is not None
        assert room.sync_release["band"] == 1.0
        assert [uid for uid, _ in room.sync_release["set"]] == ["a", "b", "c"]
        assert room.shared_sync_for("a") is None
        assert room.shared_sync_for("host") is None
        assert room.shared_sync_for("c") == 1.0

    def test_one_hidden_sharer_withholds_the_index(self, monkeypatch: pytest.MonkeyPatch) -> None:
        clock = install_group_clock(monkeypatch)
        mgr = GroupRoomManager()
        rid = _scored_room(
            mgr, {"a": ("room", None), "b": ("room", None), "c": ("aggregate", None)}
        )
        for k in range(8):
            for uid in ("a", "b", "c"):
                mgr.update_evs(rid, uid, 50.0 + k * (1 + k % 2))
            clock.advance_ticks(1)
        room = mgr.refresh_room(rid)
        assert room is not None
        assert room.shared_sync_for("a") is None
        assert room.shared_sync_for("host") is None


class TestErasureAndExport:
    """A member's places in rooms other accounts host are exported and erased with them."""

    def _rooms(self) -> tuple[GroupRoomManager, str, str, str, str]:
        """Over a fresh database (real friendships and invitations): a manager and four rooms.

        ``seated`` and ``invited`` are hosted by others, ``own`` by the subject ``a``, and
        ``foreign`` does not concern ``a``.
        """
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(bind=engine)
        db = sessionmaker(bind=engine, expire_on_commit=False)()
        mgr = GroupRoomManager(db)
        rewards = RewardsStore(db)
        for first, second in (("h2", "a"), ("a", "h2"), ("h2", "c"), ("c", "h2")):
            rewards.request_friend(first, second)
        seated = mgr.create_room("h1").room_id
        for uid in ("a", "b"):
            mgr.join_room(seated, uid, uid.title())
        mgr.update_evs(seated, "a", 70.0)
        mgr.set_share(seated, "a", "room")
        mgr.set_self_report_share(seated, "a", "host")
        mgr.start_room(seated, "h1")
        mgr.check_in(seated, "a", calm=4, note="private words")
        mgr.check_in(seated, "b", calm=2, note="b's words")
        invited = mgr.create_room("h2").room_id
        assert mgr.invite(invited, "h2", "a") and mgr.invite(invited, "h2", "c")
        own = mgr.create_room("a").room_id
        for uid in ("a", "b"):
            mgr.join_room(own, uid, uid.title())
        foreign = mgr.create_room("h3").room_id
        mgr.join_room(foreign, "b", "B")
        return mgr, seated, invited, own, foreign

    def test_an_export_lists_only_the_subjects_own_places(self) -> None:
        mgr, seated, invited, _own, _foreign = self._rooms()
        places = {place["room_id"]: place for place in mgr.seats_of("a")}
        assert set(places) == {seated, invited}
        seat = places[seated]["seat"]
        assert (seat["evs_score"], seat["share"], seat["calm"], seat["note"]) == (
            70.0,
            "room",
            4,
            "private words",
        )
        assert places[seated]["host_user_id"] == "h1" and places[seated]["invited"] is False
        assert places[invited] == {
            "room_id": invited,
            "host_user_id": "h2",
            "status": "waiting",
            "seat": None,
            "invited": True,
        }
        assert "b's words" not in str(places)

    def test_an_erasure_removes_seat_and_slot_and_leaves_the_rooms(self) -> None:
        mgr, seated, invited, own, foreign = self._rooms()
        assert mgr.erase_member("a") == 2
        rooms = [mgr.get_room(rid) for rid in (seated, invited, own, foreign)]
        kept = [room for room in rooms if room is not None]
        assert len(kept) == 4
        assert [p.user_id for p in kept[0].participants] == ["b"]
        assert kept[1].invited == ["c"]
        # The subject's own room is theirs: it goes whole with their rows, not seat by seat.
        assert [p.user_id for p in kept[2].participants] == ["a", "b"]
        assert mgr.seats_of("a") == []
        assert mgr.erase_member("a") == 0

    def test_an_erasure_drops_a_band_that_covered_the_subject(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = install_group_clock(monkeypatch)
        mgr = GroupRoomManager()
        rid = _scored_room(
            mgr,
            {"a": ("aggregate", 60.0), "b": ("aggregate", 70.0), "c": ("aggregate", 80.0)},
        )
        clock.advance_ticks(2)
        assert mgr.group_evs_avg(rid, "host") == 70.0
        assert mgr.erase_member("a") == 1
        room = mgr.get_room(rid)
        assert room is not None and room.release is not None and room.release["band"] is None


class TestSharing:
    """Who sees a participant's own score follows the participant's choice."""

    def test_default_share_is_none_and_scores_stay_private(self) -> None:
        mgr = GroupRoomManager()
        rid = _scored_room(mgr, {"u1": ("none", 70.0), "u2": ("none", None)})
        room = mgr.get_room(rid)
        assert room is not None
        rows = {r["user_id"]: r for r in room.roster_for("u2")}
        assert rows["u1"]["evs_score"] is None and "share" not in rows["u1"]
        assert rows["u2"]["share"] == "none"
        assert room.roster_for("u1")[0]["evs_score"] == 70.0
        assert room.roster_for("host")[0]["evs_score"] is None

    def test_visibility_by_scope(self) -> None:
        """aggregate: nobody else; host: the host; room: every member."""
        mgr = GroupRoomManager()
        rid = _scored_room(
            mgr, {"agg": ("aggregate", 1.0), "hst": ("host", 2.0), "all": ("room", 3.0)}
        )
        room = mgr.get_room(rid)
        assert room is not None
        seen = {
            viewer: {r["user_id"]: r["evs_score"] for r in room.roster_for(viewer)}
            for viewer in ("host", "agg", "other")
        }
        assert seen["host"] == {"agg": None, "hst": 2.0, "all": 3.0}
        assert seen["agg"] == {"agg": 1.0, "hst": None, "all": 3.0}
        assert seen["other"] == {"agg": None, "hst": None, "all": 3.0}
        view = room.view_for("host")
        assert view["status"] == "waiting" and view["participants"] == room.roster_for("host")

    def test_set_share_refuses_unknown_scopes_and_strangers(self) -> None:
        mgr = GroupRoomManager()
        rid = _scored_room(mgr, {"u1": ("none", None)})
        with pytest.raises(ValueError, match="share must be one of"):
            mgr.set_share(rid, "u1", "everyone")
        assert mgr.set_share(rid, "stranger", "room") is False
        assert mgr.set_share("nope", "u1", "room") is False

    def test_a_room_stored_before_sharing_reads_as_none(self) -> None:
        """Participants stored without a ``share`` field default to ``none``."""
        assert Participant("u1", "Alice").share == ShareScope.NONE.value
        assert {"none", "aggregate", "host", "room"} == SHARE_SCOPES

    def test_the_route_accepts_exactly_the_engine_scopes(self) -> None:
        """The REST model names the scopes without importing the engine; they must agree."""
        from typing import get_args

        from fluctara.api.v1.groupsessions import ShareValue

        assert set(get_args(ShareValue)) == SHARE_SCOPES


class TestSizeAndLeave:
    """Rooms hold 2 to 10; a participant leaves with their score; the host leaving ends it."""

    @pytest.mark.parametrize("size", [1, 11, 0])
    def test_capacity_outside_two_to_ten_is_refused(self, size: int) -> None:
        """A room smaller than two or larger than ten is not opened."""
        with pytest.raises(ValueError, match="max_participants must be 2 to 10"):
            GroupRoomManager().create_room("host", max_participants=size)

    def test_a_participant_leaves_with_seat_score_and_choice(self) -> None:
        """Leaving removes the seat; a second leave, a stranger or a missing room change nothing."""
        mgr = GroupRoomManager()
        rid = _scored_room(mgr, {"u1": ("room", 40.0), "u2": ("none", None)})
        outcome = mgr.leave_room(rid, "u1")
        assert outcome is not None
        room, ended_now = outcome
        assert room.status is RoomStatus.WAITING and ended_now is False
        assert [p.user_id for p in room.participants] == ["u2"]
        assert mgr.leave_room(rid, "u1") is None
        assert mgr.leave_room(rid, "stranger") is None
        assert mgr.leave_room("nope", "u2") is None

    def test_the_host_leaving_ends_the_room_once(self) -> None:
        """The host leaving ends the room; leaving again keeps the first end time."""
        mgr = GroupRoomManager()
        rid = _scored_room(mgr, {"u1": ("none", None)})
        mgr.start_room(rid, "host")
        outcome = mgr.leave_room(rid, "host")
        assert outcome is not None
        room, ended_now = outcome
        assert room.status is RoomStatus.ENDED and room.ended_at and ended_now is True
        assert [p.user_id for p in room.participants] == ["u1"]
        assert mgr.leave_room(rid, "host") is None

    def test_a_seated_host_leaving_an_ended_room_does_not_end_it_again(self) -> None:
        """After an end, the host's leave only frees the seat."""
        mgr = GroupRoomManager()
        rid = _scored_room(mgr, {"host": ("none", None), "u1": ("none", None)})
        ended = mgr.end_room(rid)
        assert ended is not None
        outcome = mgr.leave_room(rid, "host")
        assert outcome is not None
        room, ended_now = outcome
        assert ended_now is False and room.ended_at == ended.ended_at
        assert [p.user_id for p in room.participants] == ["u1"]


class TestJoinCode:
    """A room is joined by its code in any case; failures are counted per account."""

    def test_code_shape_and_host_only_view(self) -> None:
        """Six characters of the alphabet, shown to the host only, normalised from any case."""
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        assert len(room.join_code) == 6 and set(room.join_code) <= set(JOIN_CODE_ALPHABET)
        assert room.view_for("host")["join_code"] == room.join_code
        assert "join_code" not in room.view_for("guest")
        assert normalise_join_code(f"  {room.join_code.lower()} ") == room.join_code

    def test_a_drawn_code_already_taken_is_drawn_again(self) -> None:
        """An actual SQLite uniqueness conflict forces another random draw."""
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        sessions = sessionmaker(bind=engine)
        try:
            with sessions() as db:
                manager = GroupRoomManager(db)
                first = manager.create_room("h1")
                reserved = (
                    db.query(GenericStore)
                    .filter_by(engine="group", entity_type="join_code", entity_id=first.join_code)
                    .one()
                    .data_json
                )
                occupied: list[str] = []

                def reserve_first_draw(
                    connection: Connection,
                    _cursor: object,
                    _statement: str,
                    _params: object,
                    context: Any,
                    _many: bool,
                ) -> None:
                    if occupied or not context.isinsert:
                        return
                    row = context.compiled_parameters[0]
                    if row.get("entity_type") != "join_code":
                        return
                    code = row["entity_id"]
                    occupied.append(code)
                    # Occupy the candidate inside the current write transaction
                    # before the manager's INSERT ON CONFLICT reaches SQLite.
                    connection.execute(
                        insert(GenericStore).values(
                            engine="group",
                            entity_type="join_code",
                            entity_id=code,
                            user_id="h1",
                            data_json=reserved,
                            version=1,
                        )
                    )

                event.listen(engine, "before_cursor_execute", reserve_first_draw)
                try:
                    second = manager.create_room("h2")
                finally:
                    event.remove(engine, "before_cursor_execute", reserve_first_draw)
                (collision,) = occupied
                assert second.join_code not in (collision, first.join_code)
                for code, expected in ((collision, first), (second.join_code, second)):
                    joined = manager.join_by_code(code, "guest", "Guest")
                    assert joined is not None and joined.room_id == expected.room_id
        finally:
            engine.dispose()

    def test_join_by_code_in_any_case_and_again_as_a_member(self) -> None:
        """A code joins once; a member gets the room again; full, ended and unknown answer None."""
        mgr = GroupRoomManager()
        room = mgr.create_room("host", max_participants=2)
        joined = mgr.join_by_code(room.join_code.lower(), "u1", "Alice")
        assert joined is not None and [p.user_id for p in joined.participants] == ["u1"]
        again = mgr.join_by_code(room.join_code, "u1", "Alice")
        assert again is not None and len(again.participants) == 1
        mgr.join_room(room.room_id, "u2", "Bob")
        assert mgr.join_by_code(room.join_code, "u3", "Carol") is None
        mgr.end_room(room.room_id)
        assert mgr.join_by_code(room.join_code, "u4", "Dan") is None
        assert mgr.join_by_code("NOPE22", "u4", "Dan") is None

    def test_an_unseated_host_takes_a_seat_by_code(self) -> None:
        """A room opened without a seat for its host seats the host on joining by code."""
        mgr = GroupRoomManager()
        room = mgr.create_room("host")
        assert room.participants == []
        joined = mgr.join_by_code(room.join_code, "host", "Host")
        assert joined is not None and [p.user_id for p in joined.participants] == ["host"]
        assert mgr.set_share(room.room_id, "host", "room") is True

    def test_in_memory_join_budget_counts_failures_per_account(self) -> None:
        """The documented ten failures in ten minutes apply without a database too."""
        assert JOIN_FAILURE_LIMIT == 10
        assert JOIN_FAILURE_WINDOW.total_seconds() == 600
        manager = GroupRoomManager()
        room = manager.create_room("host")
        wrong = "ZZZZZZ" if room.join_code != "ZZZZZZ" else "YYYYYY"
        for _ in range(JOIN_FAILURE_LIMIT - 1):
            assert manager.join_by_code(wrong, "guest", "G") is None
        assert manager.join_by_code(room.join_code, "guest", "G") is not None
        assert manager.join_by_code(wrong, "guest", "G") is None
        with pytest.raises(JoinAttemptsExceededError):
            manager.join_by_code(room.join_code, "guest", "G")
        assert manager.join_by_code(room.join_code, "other", "O") is not None

    def test_failures_lock_the_account_out_until_they_age(self) -> None:
        """Recent failures survive reopening the session. Expired history allows a new join."""
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        sessions = sessionmaker(bind=engine)
        try:
            with sessions() as db:
                manager = GroupRoomManager(db)
                room = manager.create_room("host")
                wrong = "ZZZZZZ" if room.join_code != "ZZZZZZ" else "YYYYYY"
                for _ in range(JOIN_FAILURE_LIMIT):
                    assert manager.join_by_code(wrong, "guest", "G") is None

            with sessions() as db:
                manager = GroupRoomManager(db)
                with pytest.raises(JoinAttemptsExceededError):
                    manager.join_by_code(room.join_code, "guest", "G")
                assert manager.join_by_code(room.join_code, "other", "O") is not None

                # Reopen with the same persisted history from a previous window.
                failures = (
                    db.query(GenericStore)
                    .filter_by(engine="group", entity_type="join_failures", entity_id="guest")
                    .one()
                )
                history = json.loads(field_seal.unseal(failures.data_json))
                assert len(history["at"]) == JOIN_FAILURE_LIMIT
                history["at"] = [
                    (
                        datetime.fromisoformat(at) - JOIN_FAILURE_WINDOW - timedelta(seconds=1)
                    ).isoformat()
                    for at in history["at"]
                ]
                payload = json.dumps(history)
                failures.data_json = (
                    field_seal.seal(payload) if field_seal.phi_seal_enabled() else payload
                )
                db.commit()

            with sessions() as db:
                joined = GroupRoomManager(db).join_by_code(room.join_code, "guest", "G")
                assert joined is not None and joined.room_id == room.room_id
        finally:
            engine.dispose()


class TestPauseResume:
    """Only the host pauses a running room and resumes a paused one; the pause is not played."""

    def test_pause_and_resume_are_the_hosts_and_follow_the_state(self) -> None:
        """Only the host pauses a running room and resumes a paused one."""
        mgr = GroupRoomManager()
        rid = mgr.create_room("host").room_id
        assert mgr.pause_room(rid, "host") is None
        mgr.start_room(rid, "host")
        assert mgr.pause_room(rid, "guest") is None
        paused = mgr.pause_room(rid, "host")
        assert paused is not None and paused.status is RoomStatus.PAUSED and paused.paused_at
        assert mgr.pause_room(rid, "host") is None
        assert mgr.resume_room(rid, "guest") is None
        resumed = mgr.resume_room(rid, "host")
        assert resumed is not None and resumed.status is RoomStatus.ACTIVE
        assert resumed.paused_at is None and resumed.paused_ms >= 0
        assert mgr.resume_room(rid, "host") is None
        assert mgr.pause_room("nope", "host") is None

    def test_position_stops_while_paused_and_skips_the_pause(self) -> None:
        """The position stands still while paused and leaves the paused time out afterwards."""
        mgr = GroupRoomManager()
        rid = mgr.create_room("host").room_id
        room = mgr.get_room(rid)
        assert room is not None and room.position_ms(datetime.now(UTC)) is None
        mgr.start_room(rid, "host")
        paused = mgr.pause_room(rid, "host")
        assert paused is not None and paused.started_at is not None
        later = datetime.now(UTC) + timedelta(seconds=30)
        frozen = paused.position_ms(later)
        assert frozen is not None and frozen < 30_000
        assert paused.position_ms(later + timedelta(hours=1)) == frozen
        resumed = mgr.resume_room(rid, "host")
        assert resumed is not None
        start = datetime.fromisoformat(resumed.started_at or "")
        at = start + timedelta(seconds=10) + timedelta(milliseconds=resumed.paused_ms)
        assert resumed.position_ms(at) == 10_000
        ended = mgr.end_room(rid)
        assert ended is not None
        stopped = ended.position_ms(datetime.now(UTC))
        assert ended.position_ms(datetime.now(UTC) + timedelta(minutes=5)) == stopped


class TestAdapt:
    """The host changes a running room's protocol (restart) or intensity (no restart)."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [(0.5, 0.5), (1, 1.0), (1.5, 1.5), (0.49, None), (1.51, None), (True, None), ("1", None)],
    )
    def test_an_intensity_is_a_number_from_half_to_one_and_a_half(
        self, value: object, expected: float | None
    ) -> None:
        assert valid_intensity(value) == expected

    def test_only_the_host_adapts_a_running_or_paused_room_with_something_valid(self) -> None:
        mgr = GroupRoomManager()
        rid = mgr.create_room("host", "calm").room_id
        assert mgr.adapt_room(rid, "host", intensity=1.2) is None
        mgr.start_room(rid, "host")
        assert mgr.adapt_room(rid, "guest", intensity=1.2) is None
        cases: list[tuple[dict[str, Any], str]] = [
            ({}, "protocol_id or intensity required"),
            ({"intensity": 2.0}, "intensity must be"),
            ({"intensity": True}, "intensity must be"),
            ({"protocol_id": ""}, "protocol_id must be a non-empty string"),
            ({"protocol_id": 7}, "protocol_id must be a non-empty string"),
            ({"protocol_id": "   "}, "protocol_id must be a non-empty string"),
            ({"protocol_id": "p" * 129}, "at most 128 characters"),
            ({"protocol_id": "focus", "lead_seconds": 31}, "lead_seconds must be 2 to 30"),
        ]
        for bad, message in cases:
            with pytest.raises(ValueError, match=message):
                mgr.adapt_room(rid, "host", **bad)
        mgr.end_room(rid)
        assert mgr.adapt_room(rid, "host", intensity=1.2) is None
        assert mgr.adapt_room("nope", "host", intensity=1.2) is None

    def test_an_intensity_alone_keeps_playback_where_it_is(self) -> None:
        mgr = GroupRoomManager()
        rid = mgr.create_room("host", "calm").room_id
        mgr.start_room(rid, "host", 2)
        before = mgr.get_room(rid)
        adapted = mgr.adapt_room(rid, "host", intensity=0.8)
        assert before is not None and adapted is not None
        assert (adapted.intensity, adapted.protocol_id) == (0.8, "calm")
        assert (adapted.started_at, adapted.paused_ms) == (before.started_at, before.paused_ms)
        assert adapted.view_for("guest")["intensity"] == 0.8

    def test_a_new_protocol_restarts_from_the_beginning_after_the_lead(self) -> None:
        mgr = GroupRoomManager()
        rid = mgr.create_room("host", "calm").room_id
        mgr.start_room(rid, "host", 2)
        time.sleep(2.1)
        mgr.pause_room(rid, "host")
        time.sleep(0.05)
        resumed = mgr.resume_room(rid, "host")
        assert resumed is not None and resumed.paused_ms >= 50
        adapted = mgr.adapt_room(rid, "host", protocol_id="focus", lead_seconds=10)
        assert adapted is not None and adapted.protocol_id == "focus"
        assert adapted.paused_ms == 0 and adapted.status is RoomStatus.ACTIVE
        timing = adapted.timing(datetime.now(UTC))
        assert 9_000 < (timing["countdown_ms"] or 0) <= 10_000 and timing["position_ms"] == 0

    def test_a_new_protocol_in_a_paused_room_stays_paused_and_counts_down_on_resume(self) -> None:
        mgr = GroupRoomManager()
        rid = mgr.create_room("host", "calm").room_id
        mgr.start_room(rid, "host", 2)
        mgr.pause_room(rid, "host")
        adapted = mgr.adapt_room(rid, "host", protocol_id="focus", lead_seconds=10)
        assert adapted is not None and adapted.status is RoomStatus.PAUSED
        later = datetime.now(UTC) + timedelta(minutes=2)
        held = adapted.timing(later)
        assert 9_000 < (held["countdown_ms"] or 0) <= 10_000 and held["position_ms"] == 0
        resumed = mgr.resume_room(rid, "host")
        assert resumed is not None
        running = resumed.timing(datetime.now(UTC))
        assert 9_000 < (running["countdown_ms"] or 0) <= 10_000


class TestHistoryAndDeletion:
    """Ended rooms stay until their host deletes them; each member sees only their own part."""

    def test_history_lists_ended_rooms_hosted_or_sat_in_newest_first(self) -> None:
        mgr = GroupRoomManager()
        first = mgr.create_room("h", "calm").room_id
        for uid in ("a", "b"):
            mgr.join_room(first, uid, uid.title())
        mgr.start_room(first, "h")
        mgr.check_in(first, "a", calm=4, note="mine")
        mgr.check_in(first, "b", calm=2, note="not mine")
        mgr.end_room(first)
        time.sleep(0.01)
        second = mgr.create_room("a", "focus").room_id
        mgr.join_room(second, "b", "B")
        mgr.start_room(second, "a")
        mgr.end_room(second)
        running = mgr.create_room("h").room_id
        mgr.join_room(running, "a", "A")
        mgr.start_room(running, "h")
        elsewhere = mgr.create_room("z").room_id
        mgr.end_room(elsewhere)

        history = mgr.history_for("a")
        assert [row["room_id"] for row in history] == [second, first]
        hosted, sat = history
        assert (hosted["seat"], hosted["members"], hosted["protocol_id"]) == (None, 1, "focus")
        assert (sat["seat"]["calm"], sat["seat"]["note"], sat["members"]) == (4, "mine", 2)
        assert "not mine" not in str(history) and sat["group_avg"] is None
        assert [row["room_id"] for row in mgr.history_for("h")] == [first]
        mgr.leave_room(first, "a")
        assert [row["room_id"] for row in mgr.history_for("a")] == [second]

    def test_only_the_host_deletes_a_waiting_or_ended_room_and_nothing_is_left(self) -> None:
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(bind=engine)
        db = sessionmaker(bind=engine, expire_on_commit=False)()
        mgr = GroupRoomManager(db)
        rewards = RewardsStore(db)
        for first, second in (("h", "f"), ("f", "h")):
            rewards.request_friend(first, second)
        room = mgr.create_room("h")
        assert mgr.invite(room.room_id, "h", "f")
        mgr.join_room(room.room_id, "m", "M")
        mgr.start_room(room.room_id, "h")
        assert mgr.delete_room(room.room_id, "h") is False
        mgr.end_room(room.room_id)
        assert mgr.delete_room(room.room_id, "m") is False
        assert mgr.delete_room(room.room_id, "h") is True
        assert mgr.get_room(room.room_id) is None
        left = db.query(GenericStore).filter(
            GenericStore.engine == "group",
            GenericStore.entity_type.in_(["room", "join_code", "invitation"]),
        )
        assert left.count() == 0
        assert mgr.invitations_for("f") == []
        assert mgr.join_by_code(room.join_code, "x", "X") is None
        assert mgr.delete_room(room.room_id, "h") is False
        waiting = mgr.create_room("h")
        assert mgr.delete_room(waiting.room_id, "h") is True


class TestSynchronisedStart:
    """The host's start lies 2 to 30 seconds ahead; timing tells every client when and where."""

    @pytest.mark.parametrize("lead", [1, 31])
    def test_a_lead_outside_two_to_thirty_is_refused(self, lead: int) -> None:
        mgr = GroupRoomManager()
        rid = mgr.create_room("host").room_id
        with pytest.raises(ValueError, match="lead_seconds must be 2 to 30"):
            mgr.start_room(rid, "host", lead)

    def test_timing_before_during_and_after_the_countdown(self) -> None:
        """No start fields before; a countdown at position 0; then the position runs."""
        mgr = GroupRoomManager()
        rid = mgr.create_room("host").room_id
        room = mgr.get_room(rid)
        assert room is not None
        now = datetime.now(UTC)
        before = room.timing(now)
        assert before["starts_at_ms"] is None and before["countdown_ms"] is None
        assert before["server_ms"] == epoch_ms(now)
        assert mgr.start_room(rid, "host", 10) is True
        started = mgr.get_room(rid)
        assert started is not None and started.started_at is not None
        during = started.timing(datetime.now(UTC))
        assert 9_000 < (during["countdown_ms"] or 0) <= 10_000 and during["position_ms"] == 0
        begins = datetime.fromisoformat(started.started_at)
        after = started.timing(begins + timedelta(seconds=4))
        assert after["countdown_ms"] == 0 and after["position_ms"] == 4_000
        assert after["starts_at_ms"] == epoch_ms(begins)
        assert after["paused_at_ms"] is None

    def test_a_pause_after_playback_began_counts_as_paused_time(self) -> None:
        """Once playing, a pause leaves the start where it is and adds to ``paused_ms``."""
        mgr = GroupRoomManager()
        rid = mgr.create_room("host").room_id
        mgr.start_room(rid, "host", 2)
        time.sleep(2.2)
        paused = mgr.pause_room(rid, "host")
        assert paused is not None and paused.started_at is not None
        time.sleep(0.05)
        resumed = mgr.resume_room(rid, "host")
        assert resumed is not None
        assert resumed.started_at == paused.started_at and resumed.paused_ms >= 50

    def test_a_pause_in_the_countdown_holds_it_and_moves_the_start(self) -> None:
        """Paused during the countdown, it stands still; resumed, the start moves by the pause."""
        mgr = GroupRoomManager()
        rid = mgr.create_room("host").room_id
        mgr.start_room(rid, "host", 20)
        paused = mgr.pause_room(rid, "host")
        assert paused is not None and paused.started_at and paused.paused_at
        later = datetime.now(UTC) + timedelta(seconds=7)
        held = paused.timing(datetime.now(UTC))["countdown_ms"]
        assert paused.timing(later)["countdown_ms"] == held
        assert paused.timing(later)["paused_at_ms"] == epoch_ms(
            datetime.fromisoformat(paused.paused_at)
        )
        resumed = mgr.resume_room(rid, "host")
        assert resumed is not None and resumed.started_at and resumed.paused_ms == 0
        moved = datetime.fromisoformat(resumed.started_at) - datetime.fromisoformat(
            paused.started_at
        )
        assert moved > timedelta(0)
        now = datetime.now(UTC)
        assert abs((resumed.timing(now)["countdown_ms"] or 0) - (held or 0)) < 1_000
        ended = mgr.end_room(rid)
        assert ended is not None and ended.timing(datetime.now(UTC))["countdown_ms"] == 0


class TestVisibilityWithoutADatabase:
    """Friendship lives with the database: a memory manager has no friends to invite or list."""

    def test_an_unknown_visibility_is_refused(self) -> None:
        with pytest.raises(ValueError, match="visibility must be one of: friends, invite"):
            GroupRoomManager().create_room("host", visibility="public")

    def test_no_friends_means_no_invitations_and_no_friends_rooms(self) -> None:
        """Invites fail, a friends room takes only its members by id, nothing is listed."""
        mgr = GroupRoomManager()
        room = mgr.create_room("host", visibility="friends")
        assert mgr.invite(room.room_id, "host", "pal") is False
        assert mgr.invitations_for("pal") == []
        assert mgr.friends_rooms("pal") == []
        assert mgr.may_join_by_id(room, "pal") is False
        assert mgr.may_join_by_id(room, "host") is True
        assert mgr.may_join_by_id(mgr.create_room("host"), "pal") is False
        assert room.summary() == {
            "room_id": room.room_id,
            "host_user_id": "host",
            "protocol_id": None,
            "status": "waiting",
            "visibility": "friends",
            "seats_left": 10,
        }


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
        assert mgr.forget_evs("u1") == 0

    def test_a_room_without_the_account_keeps_its_scores(self) -> None:
        """Removing an account's scores leaves a room where it has no seat as it was."""
        mgr = GroupRoomManager()
        rid = _scored_room(mgr, {"u2": ("room", 40.0), "u3": ("host", 60.0)})
        before = mgr.get_room(rid)
        assert mgr.forget_evs("u1") == 0
        assert mgr.get_room(rid) == before

    def test_resets_a_sharing_choice_even_without_a_score(self) -> None:
        """A withdrawn choice also takes back the sharing scope."""
        mgr = GroupRoomManager()
        rid = _scored_room(mgr, {"u1": ("room", None), "u2": ("host", 40.0)})
        assert mgr.forget_evs("u1") == 1
        room = mgr.get_room(rid)
        assert room is not None
        assert [(p.user_id, p.share, p.evs_score) for p in room.participants] == [
            ("u1", "none", None),
            ("u2", "host", 40.0),
        ]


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
        start = time.thread_time()
        for i in range(1000):
            room = mgr.create_room(f"host{i}")
            mgr.join_room(room.room_id, f"u{i}", "X")
        elapsed = time.thread_time() - start
        assert elapsed < perf_budget(3.0), f"1000 create+join took {elapsed:.3f}s"
