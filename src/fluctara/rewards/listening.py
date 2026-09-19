# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reward listening time
"""Server-measured session time and the XP, coins, streak days and session counts it earns.

Session time is measured only from times the server recorded: the ``received_at`` of the
``delivered`` and ``stopped`` checkpoints that an executor or device reported on the
session's delivery receipt. Per channel, a ``delivered`` checkpoint opens an interval and
the next ``stopped`` checkpoint closes it; a ``delivered`` with no later ``stopped`` counts
nothing. The intervals of all channels are merged, so parallel channels count once, and
the total is capped at the compiled session's duration.

This measures the time between two reports the server received, not listening: a client
can report a start and a stop without playing anything. The rules therefore keep what the
time can buy bounded:

- time any earlier award already covered is not counted again, so overlapping sessions
  count once;
- a receipt created more than :data:`CLAIM_WINDOW` ago earns nothing;
- XP and coins stop growing after :data:`DAILY_AWARD_CAP_SECONDS` of covered time in a UTC
  day;
- a session counts towards achievements once, when its own newly covered time reaches
  :data:`MIN_SESSION_SECONDS`;
- a UTC day with at least :data:`ACTIVE_DAY_SECONDS` of covered time is an active day, and
  consecutive active days form the streak.

The numbers are product design values, not measurements of any effect. Days are UTC days.

The account's state lives in one mapping inside its progress record (see
:func:`new_listening_state`), so an award is a single read-modify-write.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

CLAIM_WINDOW = timedelta(hours=48)
"""How long after a receipt is created its session time can still be awarded."""

MIN_SESSION_SECONDS = 60.0
"""Newly covered seconds a session needs before it counts as a completed session."""

ACTIVE_DAY_SECONDS = 60.0
"""Covered seconds in a UTC day that make the day count towards the streak."""

DAILY_AWARD_CAP_SECONDS = 4 * 3600.0
"""Covered seconds per UTC day beyond which no further XP or coins are earned."""

XP_PER_MINUTE = 10
"""XP earned for each whole minute of covered time, up to the daily cap."""

SECONDS_PER_COIN = 300
"""Covered seconds that earn one coin, up to the daily cap."""

MAX_COVERED_INTERVALS = 2880
"""Most separate covered intervals an account may hold within the claim window."""

MAX_ACTIVE_RUNS = 1000
"""Most runs of consecutive active days kept; the oldest runs are dropped first."""

_EXECUTION_LAYERS = frozenset({"executor", "device_telemetry"})


class ClaimWindowClosedError(Exception):
    """The receipt was created more than :data:`CLAIM_WINDOW` ago."""


class ListeningLimitError(Exception):
    """The award would exceed :data:`MAX_COVERED_INTERVALS` within the claim window."""


@dataclass(frozen=True, slots=True)
class Interval:
    """A span of server time, ``start`` inclusive and ``end`` exclusive, both aware UTC."""

    start: datetime
    end: datetime

    @property
    def seconds(self) -> float:
        """Return the length of the span in seconds."""
        return (self.end - self.start).total_seconds()


@dataclass(frozen=True, slots=True)
class ListeningAward:
    """What one award added to an account.

    Attributes
    ----------
    new_seconds:
        Session seconds no earlier award had covered.
    xp, coins:
        XP and coins earned by that time, after the daily cap.
    session_counted:
        Whether this award completed the session for achievement counts.
    """

    new_seconds: float
    xp: int
    coins: int
    session_counted: bool


def parse_server_time(value: str) -> datetime:
    """Parse an ISO-8601 time written by the server into an aware UTC datetime.

    Raises
    ------
    ValueError
        If ``value`` is not ISO-8601 or has no UTC offset.
    """
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError(f"server time has no UTC offset: {value!r}")
    return parsed.astimezone(UTC)


def merge_intervals(intervals: Iterable[Interval]) -> list[Interval]:
    """Return the union of ``intervals`` as sorted, disjoint, non-empty intervals."""
    merged: list[Interval] = []
    for interval in sorted((i for i in intervals if i.end > i.start), key=lambda i: i.start):
        if merged and interval.start <= merged[-1].end:
            if interval.end > merged[-1].end:
                merged[-1] = Interval(merged[-1].start, interval.end)
        else:
            merged.append(interval)
    return merged


def subtract_intervals(
    intervals: Iterable[Interval], covered: Iterable[Interval]
) -> list[Interval]:
    """Return the parts of ``intervals`` that ``covered`` does not overlap, merged and sorted."""
    blocks = merge_intervals(covered)
    remaining: list[Interval] = []
    for interval in merge_intervals(intervals):
        start = interval.start
        for block in blocks:
            if block.end <= start:
                continue
            if block.start >= interval.end:
                break
            if block.start > start:
                remaining.append(Interval(start, block.start))
            start = block.end
            if start >= interval.end:
                break
        if start < interval.end:
            remaining.append(Interval(start, interval.end))
    return remaining


def receipt_session_intervals(
    events: Sequence[Mapping[str, Any]], duration_ns: int
) -> list[Interval]:
    """Return the server-timed intervals of one receipt, capped at ``duration_ns``.

    ``events`` are the receipt's events as the delivery store returns them, each with its
    chain ``sequence``. Only observed ``delivered`` and ``stopped`` checkpoints from an
    executor or device that carry ``received_at`` are used; see the module description.
    """
    opened: dict[str, datetime] = {}
    spans: list[Interval] = []
    for event in sorted(events, key=lambda e: int(e["sequence"])):
        received_at = event.get("received_at")
        if (
            received_at is None
            or event.get("availability") != "observed"
            or event.get("observation_layer") not in _EXECUTION_LAYERS
        ):
            continue
        moment = parse_server_time(str(received_at))
        channel = str(event["channel_id"])
        if event.get("checkpoint") == "delivered":
            opened.setdefault(channel, moment)
        elif event.get("checkpoint") == "stopped" and channel in opened:
            spans.append(Interval(opened.pop(channel), moment))
    allowance = timedelta(microseconds=duration_ns // 1000)
    capped: list[Interval] = []
    for span in merge_intervals(spans):
        if allowance <= timedelta(0):
            break
        end = min(span.end, span.start + allowance)
        capped.append(Interval(span.start, end))
        allowance -= end - span.start
    return capped


def _split_by_utc_day(intervals: Iterable[Interval]) -> dict[date, float]:
    """Return the seconds of ``intervals`` falling on each UTC day."""
    seconds: dict[date, float] = {}
    for interval in intervals:
        start = interval.start
        while start < interval.end:
            midnight = datetime.combine(start.date() + timedelta(days=1), time(), tzinfo=UTC)
            end = min(interval.end, midnight)
            seconds[start.date()] = seconds.get(start.date(), 0.0) + (end - start).total_seconds()
            start = end
    return seconds


def _add_active_day(runs: list[list[str]], day: date) -> None:
    """Insert ``day`` into the sorted runs of consecutive active days, merging neighbours."""
    spans = [(date.fromisoformat(a), date.fromisoformat(b)) for a, b in runs]
    spans.append((day, day))
    spans.sort()
    merged: list[tuple[date, date]] = []
    for first, last in spans:
        if merged and first <= merged[-1][1] + timedelta(days=1):
            merged[-1] = (merged[-1][0], max(merged[-1][1], last))
        else:
            merged.append((first, last))
    runs[:] = [[a.isoformat(), b.isoformat()] for a, b in merged[-MAX_ACTIVE_RUNS:]]


def _run_length(run: Sequence[str]) -> int:
    """Return the number of days in one run."""
    return (date.fromisoformat(run[1]) - date.fromisoformat(run[0])).days + 1


def longest_streak(state: Mapping[str, Any]) -> int:
    """Return the longest run of consecutive active days the server has recorded.

    The value is the larger of ``longest_streak`` in ``state`` (kept when old runs are
    dropped) and the longest run still kept.
    """
    kept = max((_run_length(run) for run in state["active_runs"]), default=0)
    return max(int(state["longest_streak"]), kept)


def current_streak(state: Mapping[str, Any], now: datetime) -> int:
    """Return the run of active days ending today or yesterday (UTC), otherwise 0."""
    runs = state["active_runs"]
    if not runs:
        return 0
    last = runs[-1]
    if date.fromisoformat(last[1]) < now.astimezone(UTC).date() - timedelta(days=1):
        return 0
    return _run_length(last)


def new_listening_state() -> dict[str, Any]:
    """Return the listening state of an account that has no awarded time.

    Keys: ``covered`` (``[start, end]`` ISO pairs within the claim window), ``days`` (per
    UTC day within the window: ``seconds``, ``xp``, ``coins``), ``receipts`` (per receipt
    created within the window: ``created_at``, ``seconds``, ``counted``), ``active_runs``
    (``[first, last]`` ISO dates), ``longest_streak``, ``sessions_completed`` and
    ``listening_seconds``.
    """
    return {
        "covered": [],
        "days": {},
        "receipts": {},
        "active_runs": [],
        "longest_streak": 0,
        "sessions_completed": 0,
        "listening_seconds": 0.0,
    }


def _earned(seconds: float, per_unit: float, amount: int) -> int:
    """Return ``amount`` for each whole ``per_unit`` of ``seconds`` up to the daily cap."""
    return math.floor(min(seconds, DAILY_AWARD_CAP_SECONDS) / per_unit) * amount


def apply_listening(
    state: dict[str, Any],
    *,
    receipt_id: str,
    receipt_created_at: datetime,
    intervals: Sequence[Interval],
    now: datetime,
) -> ListeningAward:
    """Add a receipt's session intervals to ``state`` and return what they earned.

    ``state`` is changed in place: entries older than the claim window are dropped, the
    newly covered time is recorded per UTC day and per receipt, and active days and the
    session count are updated. Calling it again with the same intervals earns nothing.

    Raises
    ------
    ClaimWindowClosedError
        If ``receipt_created_at`` is more than :data:`CLAIM_WINDOW` before ``now``.
    ListeningLimitError
        If the covered intervals would exceed :data:`MAX_COVERED_INTERVALS`; ``state`` is
        then unchanged apart from dropping expired entries.
    """
    window_start = now - CLAIM_WINDOW
    if receipt_created_at < window_start:
        raise ClaimWindowClosedError(receipt_id)
    covered = [Interval(parse_server_time(a), parse_server_time(b)) for a, b in state["covered"]]
    covered = [interval for interval in covered if interval.end >= window_start]
    state["covered"] = [[i.start.isoformat(), i.end.isoformat()] for i in covered]
    state["days"] = {
        day: totals
        for day, totals in state["days"].items()
        if date.fromisoformat(day) >= window_start.date()
    }
    state["receipts"] = {
        rid: entry
        for rid, entry in state["receipts"].items()
        if parse_server_time(entry["created_at"]) >= window_start
    }

    clipped = [Interval(max(i.start, receipt_created_at), min(i.end, now)) for i in intervals]
    new = subtract_intervals(clipped, covered)
    union = merge_intervals([*covered, *new])
    if len(union) > MAX_COVERED_INTERVALS:
        raise ListeningLimitError(receipt_id)
    state["covered"] = [[i.start.isoformat(), i.end.isoformat()] for i in union]

    xp = 0
    coins = 0
    for day, seconds in sorted(_split_by_utc_day(new).items()):
        totals = state["days"].setdefault(day.isoformat(), {"seconds": 0.0, "xp": 0, "coins": 0})
        before = float(totals["seconds"])
        after = before + seconds
        day_xp = _earned(after, 60, XP_PER_MINUTE)
        day_coins = _earned(after, SECONDS_PER_COIN, 1)
        xp += day_xp - int(totals["xp"])
        coins += day_coins - int(totals["coins"])
        totals.update(seconds=after, xp=day_xp, coins=day_coins)
        if before < ACTIVE_DAY_SECONDS <= after:
            _add_active_day(state["active_runs"], day)
            state["longest_streak"] = longest_streak(state)

    new_seconds = sum(interval.seconds for interval in new)
    entry = state["receipts"].setdefault(
        receipt_id,
        {"created_at": receipt_created_at.isoformat(), "seconds": 0.0, "counted": False},
    )
    entry["seconds"] = float(entry["seconds"]) + new_seconds
    counted = not entry["counted"] and entry["seconds"] >= MIN_SESSION_SECONDS
    if counted:
        entry["counted"] = True
        state["sessions_completed"] = int(state["sessions_completed"]) + 1
    state["listening_seconds"] = float(state["listening_seconds"]) + new_seconds
    return ListeningAward(new_seconds=new_seconds, xp=xp, coins=coins, session_counted=counted)
