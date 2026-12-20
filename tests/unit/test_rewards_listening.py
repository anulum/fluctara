# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reward listening time tests
"""Rules that turn server receive times on a delivery receipt into awards.

The tests hold the integrity rules of :mod:`fluctara.rewards.listening`: only server times
from executor or device checkpoints count, overlapping time counts once, repeating an award
earns nothing, the daily cap and claim window hold, a session counts once and streak days
follow UTC days.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from fluctara.rewards import listening
from fluctara.rewards.listening import (
    ACTIVE_DAY_SECONDS,
    CLAIM_WINDOW,
    DAILY_AWARD_CAP_SECONDS,
    MIN_SESSION_SECONDS,
    ClaimWindowClosedError,
    Interval,
    ListeningLimitError,
    apply_listening,
    current_streak,
    longest_streak,
    merge_intervals,
    new_listening_state,
    parse_server_time,
    receipt_session_intervals,
    subtract_intervals,
)

T0 = datetime(2026, 9, 15, 10, 0, tzinfo=UTC)


def _at(minutes: float) -> datetime:
    """Return ``T0`` plus ``minutes``."""
    return T0 + timedelta(minutes=minutes)


def _span(start: float, end: float) -> Interval:
    """Return the interval between two minute offsets from ``T0``."""
    return Interval(_at(start), _at(end))


def _event(
    sequence: int,
    checkpoint: str,
    minutes: float | None,
    *,
    channel: str = "audio.left",
    availability: str = "observed",
    layer: str = "executor",
) -> dict[str, Any]:
    """Return a stored receipt event received ``minutes`` after ``T0`` (``None``: no time)."""
    return {
        "sequence": sequence,
        "checkpoint": checkpoint,
        "channel_id": channel,
        "availability": availability,
        "observation_layer": layer,
        "received_at": None if minutes is None else _at(minutes).isoformat(),
    }


class TestServerTime:
    """Server times are aware and normalised to UTC."""

    def test_offset_is_normalised(self) -> None:
        """A time with an offset is converted to UTC."""
        assert parse_server_time("2026-09-15T12:00:00+02:00") == T0

    def test_naive_time_is_refused(self) -> None:
        """A time without an offset is not a server time."""
        with pytest.raises(ValueError, match="no UTC offset"):
            parse_server_time("2026-09-15T10:00:00")


class TestIntervals:
    """Union and difference of intervals."""

    def test_merge_joins_overlaps_and_touching_and_drops_empty(self) -> None:
        """Overlapping and touching spans merge, a contained span adds nothing, empty spans go."""
        merged = merge_intervals(
            [_span(20, 30), _span(0, 10), _span(5, 8), _span(10, 12), _span(40, 40)]
        )
        assert merged == [_span(0, 12), _span(20, 30)]

    def test_subtract_cuts_every_covered_part(self) -> None:
        """Covered blocks before, inside, across and after an interval are all removed."""
        covered = [_span(-10, -5), _span(2, 4), _span(8, 12), _span(30, 40)]
        assert subtract_intervals([_span(0, 10), _span(20, 25)], covered) == [
            _span(0, 2),
            _span(4, 8),
            _span(20, 25),
        ]

    def test_subtract_fully_covered_leaves_nothing(self) -> None:
        """An interval inside a covered block leaves nothing."""
        assert subtract_intervals([_span(3, 6)], [_span(0, 10)]) == []

    def test_subtract_block_starting_at_interval_start(self) -> None:
        """A block starting where the interval starts leaves only the tail."""
        assert subtract_intervals([_span(0, 10)], [_span(0, 4)]) == [_span(4, 10)]


class TestReceiptSessionIntervals:
    """Intervals come only from server-timed executor or device checkpoints."""

    def test_delivered_then_stopped_opens_and_closes(self) -> None:
        """A stop closes the interval its channel's first delivery opened."""
        events = [
            _event(1, "compiled", 0, availability="declared", layer="compiler"),
            _event(2, "delivered", 1),
            _event(3, "delivered", 3),
            _event(4, "stopped", 11),
        ]
        assert receipt_session_intervals(events, 3_600 * 10**9) == [_span(1, 11)]

    def test_unusable_events_count_nothing(self) -> None:
        """Untimed, host-observed, unavailable, unpaired and still-open checkpoints add nothing."""
        events = [
            _event(1, "stopped", 0),
            _event(2, "delivered", None),
            _event(3, "stopped", 5),
            _event(4, "delivered", 6, layer="host_observer"),
            _event(5, "stopped", 9, layer="host_observer"),
            _event(6, "delivered", 10, availability="unavailable"),
            _event(7, "stopped", 12),
            _event(8, "delivered", 20),
        ]
        assert receipt_session_intervals(events, 3_600 * 10**9) == []

    def test_device_telemetry_counts_and_channels_merge(self) -> None:
        """Parallel channels count once; events are read in chain order."""
        events = [
            _event(4, "stopped", 10, channel="audio.left"),
            _event(1, "delivered", 0, channel="audio.left"),
            _event(2, "delivered", 5, channel="visual", layer="device_telemetry"),
            _event(3, "stopped", 15, channel="visual", layer="device_telemetry"),
        ]
        assert receipt_session_intervals(events, 3_600 * 10**9) == [_span(0, 15)]

    def test_total_is_capped_at_the_compiled_duration(self) -> None:
        """Replays of a session never exceed its duration; later spans are cut or dropped."""
        events = [
            _event(1, "delivered", 0),
            _event(2, "stopped", 6),
            _event(3, "delivered", 10),
            _event(4, "stopped", 20),
            _event(5, "delivered", 30),
            _event(6, "stopped", 40),
        ]
        assert receipt_session_intervals(events, 10 * 60 * 10**9) == [
            _span(0, 6),
            _span(10, 14),
        ]


class TestStreaks:
    """Streak views over the runs of active days."""

    def test_no_runs(self) -> None:
        """An account with no active day has no streak."""
        state = new_listening_state()
        assert (current_streak(state, T0), longest_streak(state)) == (0, 0)

    def test_run_ending_yesterday_is_current_and_older_is_not(self) -> None:
        """The last run counts while it ends today or yesterday."""
        state = new_listening_state()
        state["active_runs"] = [["2026-09-01", "2026-09-05"], ["2026-09-12", "2026-09-14"]]
        assert current_streak(state, T0) == 3
        assert current_streak(state, T0 + timedelta(days=1)) == 0
        assert longest_streak(state) == 5


def _award(
    state: dict[str, Any],
    spans: list[Interval],
    *,
    receipt: str = "r1",
    created: datetime = T0,
    now: datetime | None = None,
) -> listening.ListeningAward:
    """Apply ``spans`` of one receipt at ``now`` (default: the end of the last span)."""
    return apply_listening(
        state,
        receipt_id=receipt,
        receipt_created_at=created,
        intervals=spans,
        now=now or max(s.end for s in spans),
    )


class TestApplyListening:
    """Awards from newly covered time."""

    def test_first_award_earns_xp_coins_session_and_active_day(self) -> None:
        """Ten minutes earn 100 XP, two coins, a completed session and an active day."""
        state = new_listening_state()
        award = _award(state, [_span(0, 10)])
        assert (award.new_seconds, award.xp, award.coins, award.session_counted) == (
            600.0,
            100,
            2,
            True,
        )
        assert state["sessions_completed"] == 1
        assert state["listening_seconds"] == 600.0
        assert state["active_runs"] == [["2026-09-15", "2026-09-15"]]
        assert state["days"]["2026-09-15"] == {"seconds": 600.0, "xp": 100, "coins": 2}

    def test_repeating_an_award_earns_nothing(self) -> None:
        """The same intervals again add no time, XP, coins or session."""
        state = new_listening_state()
        _award(state, [_span(0, 10)])
        again = _award(state, [_span(0, 10)])
        assert (again.new_seconds, again.xp, again.coins, again.session_counted) == (
            0.0,
            0,
            0,
            False,
        )
        assert state["sessions_completed"] == 1

    def test_overlapping_receipt_counts_only_uncovered_time(self) -> None:
        """A second receipt overlapping the first earns only its uncovered minutes."""
        state = new_listening_state()
        _award(state, [_span(0, 10)])
        award = _award(state, [_span(5, 12)], receipt="r2")
        assert (award.new_seconds, award.xp, award.session_counted) == (120.0, 20, True)
        parallel = _award(state, [_span(1, 9)], receipt="r3")
        assert (parallel.new_seconds, parallel.session_counted) == (0.0, False)
        assert state["sessions_completed"] == 2

    def test_whole_minutes_accumulate_across_awards(self) -> None:
        """XP follows whole minutes of the day's total, so partial minutes are not lost."""
        state = new_listening_state()
        first = _award(state, [_span(0, 0.75)])
        second = _award(state, [_span(0.75, 1.5)])
        assert (first.xp, second.xp) == (0, 10)
        assert (first.session_counted, second.session_counted) == (False, True)
        assert state["active_runs"] == [["2026-09-15", "2026-09-15"]]

    def test_daily_cap_stops_xp_and_coins_but_keeps_time(self) -> None:
        """Time beyond the daily cap is covered and counted but earns no XP or coins."""
        state = new_listening_state()
        cap_minutes = DAILY_AWARD_CAP_SECONDS / 60
        first = _award(state, [_span(0, cap_minutes + 30)])
        assert first.xp == int(cap_minutes) * 10
        assert first.coins == int(DAILY_AWARD_CAP_SECONDS // 300)
        more = _award(state, [_span(cap_minutes + 40, cap_minutes + 50)], receipt="r2")
        assert (more.new_seconds, more.xp, more.coins, more.session_counted) == (
            600.0,
            0,
            0,
            True,
        )

    def test_time_across_midnight_is_split_by_utc_day(self) -> None:
        """Each UTC day gets its own seconds, cap and active-day decision."""
        state = new_listening_state()
        created = datetime(2026, 9, 15, 23, 50, tzinfo=UTC)
        span = Interval(created, created + timedelta(minutes=20))
        award = _award(state, [span], created=created)
        assert award.xp == 200
        assert state["days"]["2026-09-15"]["seconds"] == 600.0
        assert state["days"]["2026-09-16"]["seconds"] == 600.0
        assert state["active_runs"] == [["2026-09-15", "2026-09-16"]]

    def test_short_day_is_not_active(self) -> None:
        """A day under the active threshold does not extend the streak."""
        state = new_listening_state()
        _award(state, [Interval(T0, T0 + timedelta(seconds=ACTIVE_DAY_SECONDS - 1))])
        assert state["active_runs"] == []

    def test_consecutive_days_form_a_streak_even_when_claimed_late(self) -> None:
        """A day claimed after the next one still joins the run."""
        state = new_listening_state()
        day2 = T0 + timedelta(days=1)
        _award(state, [Interval(day2, day2 + timedelta(minutes=5))], created=T0, receipt="b")
        _award(
            state,
            [_span(0, 5)],
            created=T0,
            receipt="a",
            now=day2 + timedelta(minutes=6),
        )
        assert state["active_runs"] == [["2026-09-15", "2026-09-16"]]
        assert longest_streak(state) == 2

    def test_receipt_outside_claim_window_is_refused(self) -> None:
        """A receipt created before the claim window earns nothing and changes nothing."""
        state = new_listening_state()
        now = T0 + CLAIM_WINDOW + timedelta(seconds=1)
        with pytest.raises(ClaimWindowClosedError):
            _award(state, [_span(0, 10)], now=now)
        assert state == new_listening_state()

    def test_intervals_are_clipped_to_receipt_creation_and_now(self) -> None:
        """Time before the receipt existed or after now is not counted."""
        state = new_listening_state()
        award = _award(state, [_span(-5, 20)], now=_at(10))
        assert award.new_seconds == 600.0

    def test_expired_entries_are_dropped(self) -> None:
        """Covered spans, days and receipts older than the window are pruned on the next award."""
        state = new_listening_state()
        _award(state, [_span(0, 10)])
        later = T0 + CLAIM_WINDOW + timedelta(days=1)
        _award(state, [Interval(later, later + timedelta(minutes=2))], receipt="r2", created=later)
        assert state["covered"] == [[later.isoformat(), (later + timedelta(minutes=2)).isoformat()]]
        assert list(state["days"]) == [later.date().isoformat()]
        assert list(state["receipts"]) == ["r2"]
        assert state["sessions_completed"] == 2
        assert state["active_runs"] == [["2026-09-15", "2026-09-15"], ["2026-09-18", "2026-09-18"]]

    def test_session_needs_minimum_new_time(self) -> None:
        """A receipt below the minimum is not a completed session."""
        state = new_listening_state()
        award = _award(state, [Interval(T0, T0 + timedelta(seconds=MIN_SESSION_SECONDS - 1))])
        assert award.session_counted is False
        assert state["receipts"]["r1"]["counted"] is False

    def test_interval_bound_is_enforced(self) -> None:
        """Admit every distinct interval up to the ceiling and refuse the next one."""
        state = new_listening_state()
        limit = listening.MAX_COVERED_INTERVALS
        spans = [
            Interval(T0 + timedelta(seconds=2 * i), T0 + timedelta(seconds=2 * i + 1))
            for i in range(limit + 1)
        ]
        award = _award(state, spans[:-1])
        assert award.new_seconds == limit
        assert len(state["covered"]) == limit
        with pytest.raises(ListeningLimitError):
            _award(state, spans[-1:])
        assert len(state["covered"]) == limit
        assert state["listening_seconds"] == limit

    def test_active_runs_keep_only_the_newest(self) -> None:
        """Expiring the oldest run retains its all-time streak record."""
        state = new_listening_state()
        limit = listening.MAX_ACTIVE_RUNS
        oldest = T0 - timedelta(days=2 * limit + 2)
        _award(state, [Interval(oldest, oldest + timedelta(minutes=5))], created=oldest)
        for offset in (1, 2):
            start = oldest + timedelta(days=offset)
            _award(
                state,
                [Interval(start, start + timedelta(minutes=5))],
                created=start,
                receipt=f"first-{offset}",
            )
        for index in range(1, limit):
            start = oldest + timedelta(days=2 * index + 2)
            _award(
                state,
                [Interval(start, start + timedelta(minutes=5))],
                created=start,
                receipt=f"day-{index}",
            )
        runs = list(state["active_runs"])
        assert len(runs) == limit
        assert runs[0] == [
            oldest.date().isoformat(),
            (oldest + timedelta(days=2)).date().isoformat(),
        ]
        _award(state, [_span(0, 5)], receipt="today")
        assert state["active_runs"] == [*runs[1:], ["2026-09-15", "2026-09-15"]]
        assert longest_streak(state) == 3
