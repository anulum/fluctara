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
- XP and coins stop growing after :data:`DAILY_AWARD_CAP_SECONDS` of covered time in a local
  calendar day (evaluated in the account's IANA time zone, defaulting to UTC);
- a session counts towards achievements once, when its own newly covered time reaches
  :data:`MIN_SESSION_SECONDS`;
- a local calendar day with at least :data:`ACTIVE_DAY_SECONDS` of covered time is an active
  day, and consecutive active days (optionally bridged by bounded non-punitive rest days)
  form the streak. Rest days preserve continuity without adding XP, coins, or active-day
  counts.

The numbers are product design values, not measurements of any effect.

The account's state lives in one mapping inside its progress record (see
:func:`new_listening_state`), so an award is a single read-modify-write.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fluctara.platform.account_time import valid_time_zone
from fluctara.refusals import RequestRefusal

CLAIM_WINDOW = timedelta(hours=48)
"""How long after a receipt is created its session time can still be awarded."""

MIN_SESSION_SECONDS = 60.0
"""Newly covered seconds a session needs before it counts as a completed session."""

ACTIVE_DAY_SECONDS = 60.0
"""Covered seconds in a local calendar day that make the day count towards the streak."""

DAILY_AWARD_CAP_SECONDS = 4 * 3600.0
"""Covered seconds per local calendar day beyond which no further XP or coins are earned."""

XP_PER_MINUTE = 10
"""XP earned for each whole minute of covered time, up to the daily cap."""

SECONDS_PER_COIN = 300
"""Covered seconds that earn one coin, up to the daily cap."""

MAX_COVERED_INTERVALS = 2880
"""Most separate covered intervals an account may hold within the claim window."""

MAX_ACTIVE_RUNS = 1000
"""Most runs of consecutive active days kept; the oldest runs are dropped first."""

MAX_REST_DAYS_PER_WEEK = 2
"""Most non-punitive rest/grace days an account may record in one ISO calendar week."""

MAX_REST_DAYS_RETAINED = 1000
"""Most recorded rest days kept in listening state; the oldest entries are dropped first."""

_EXECUTION_LAYERS = frozenset({"executor", "device_telemetry"})


class ClaimWindowClosedError(Exception):
    """The receipt was created more than :data:`CLAIM_WINDOW` ago."""


class ListeningLimitError(Exception):
    """The award would exceed :data:`MAX_COVERED_INTERVALS` within the claim window."""


class RestDayLimitError(Exception):
    """The account already used :data:`MAX_REST_DAYS_PER_WEEK` rest days in that ISO week."""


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
    new_seconds : float
        Session seconds no earlier award had covered.
    xp : int
        XP and coins earned by that time, after the daily cap.
    coins : int
        XP and coins earned by that time, after the daily cap.
    session_counted : bool
        Whether this award completed the session for achievement counts.
    """

    new_seconds: float
    xp: int
    coins: int
    session_counted: bool


def resolve_time_zone(time_zone: str | ZoneInfo | None = None) -> ZoneInfo:
    """Validate and return an IANA :class:`~zoneinfo.ZoneInfo`, defaulting to ``UTC``.

    String names are validated through :func:`fluctara.platform.account_time.valid_time_zone`
    so rewards enforces the same portable IANA allowlist and legacy alias handling as the
    shared account clock.

    Parameters
    ----------
    time_zone : str | ZoneInfo | None
        IANA time zone identifier (for example ``"America/Los_Angeles"``), an existing
        :class:`~zoneinfo.ZoneInfo`, or ``None`` for ``"UTC"``.

    Returns
    -------
    ZoneInfo
        Resolved IANA time zone.

    Raises
    ------
    RequestRefusal
        If ``time_zone`` is blank or not a valid portable IANA time zone key.
    """
    if time_zone is None:
        return ZoneInfo("UTC")
    if isinstance(time_zone, ZoneInfo):
        return time_zone
    cleaned = time_zone.strip()
    if not cleaned:
        raise RequestRefusal("time_zone must be a non-empty IANA time zone name")
    resolved = valid_time_zone(cleaned)
    if resolved is None:
        raise RequestRefusal(f"unknown IANA time zone: {time_zone!r}")
    return resolved


def parse_server_time(value: str) -> datetime:
    """Parse an ISO-8601 time written by the server into an aware UTC datetime.

    Parameters
    ----------
    value : str
        Input value to validate or record.

    Returns
    -------
    datetime
        Parsed timestamp in server time.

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


def _next_local_day_start_utc(local_day: date, zone: ZoneInfo) -> datetime:
    """Return the earliest UTC instant whose local calendar date in ``zone`` is ``local_day + 1``.

    Handles 23-hour spring-forward days, 25-hour fall-back days, and time zones where a DST
    transition occurs directly at midnight ``00:00``.
    """
    target_day = local_day + timedelta(days=1)
    return datetime(
        target_day.year, target_day.month, target_day.day, tzinfo=zone, fold=0
    ).astimezone(UTC)


def split_by_local_day(
    intervals: Iterable[Interval],
    time_zone: str | ZoneInfo | None = None,
) -> dict[date, float]:
    """Return the elapsed seconds of ``intervals`` falling on each local calendar day.

    Parameters
    ----------
    intervals : Iterable[Interval]
        Aware UTC intervals to attribute to local calendar dates.
    time_zone : str | ZoneInfo | None
        IANA time zone name, :class:`~zoneinfo.ZoneInfo`, or ``None`` for ``"UTC"``.

    Returns
    -------
    dict[date, float]
        Mapping from local calendar date to elapsed real seconds on that date.
    """
    zone = resolve_time_zone(time_zone)
    seconds: dict[date, float] = {}
    for interval in intervals:
        start = interval.start.astimezone(UTC)
        end_utc = interval.end.astimezone(UTC)
        while start < end_utc:
            local_day = start.astimezone(zone).date()
            next_boundary = _next_local_day_start_utc(local_day, zone)
            chunk_end = min(end_utc, next_boundary)
            seconds[local_day] = seconds.get(local_day, 0.0) + (chunk_end - start).total_seconds()
            start = chunk_end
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


def _rest_day_set(state: Mapping[str, Any]) -> set[date]:
    """Return the set of recorded non-punitive rest days in ``state``."""
    return {date.fromisoformat(str(d)) for d in state.get("rest_days", [])}


def _all_days_bridged(start_exclusive: date, end_exclusive: date, rest_days: set[date]) -> bool:
    """Return whether every calendar day strictly between two dates is a recorded rest day."""
    cursor = start_exclusive + timedelta(days=1)
    while cursor < end_exclusive:
        if cursor not in rest_days:
            return False
        cursor += timedelta(days=1)
    return True


def _remove_active_days(
    runs: Sequence[Sequence[str]],
    *,
    remove: set[date],
    max_day: date,
) -> list[list[str]]:
    """Return ``runs`` with dates in ``remove`` or after ``max_day`` excised."""
    kept: list[tuple[date, date]] = []
    for first_iso, last_iso in runs:
        first = date.fromisoformat(first_iso)
        last = min(date.fromisoformat(last_iso), max_day)
        if first > last:
            continue
        # The day after ``last`` closes the final segment, so a run without cuts stays whole.
        bounds = [*sorted(day for day in remove if first <= day <= last), last + timedelta(days=1)]
        seg_start = first
        for cut in bounds:
            if seg_start < cut:
                kept.append((seg_start, cut - timedelta(days=1)))
            seg_start = cut + timedelta(days=1)
    return [[a.isoformat(), b.isoformat()] for a, b in kept[-MAX_ACTIVE_RUNS:]]


def _bridged_chains(
    state: Mapping[str, Any], *, max_day: date | None = None
) -> list[tuple[int, date]]:
    """Return ``(active_days_count, last_active_day)`` for each rest-day-bridged run chain.

    Recorded rest days bridge gaps between adjacent active runs so a planned rest day does
    not break the streak, while only server-measured active days contribute to the length.
    When ``max_day`` is given, dates strictly after ``max_day`` are ignored.
    """
    runs = state["active_runs"]
    if not runs:
        return []
    spans: list[tuple[date, date]] = []
    for first_iso, last_iso in runs:
        first = date.fromisoformat(first_iso)
        last = date.fromisoformat(last_iso)
        if max_day is not None:
            if first > max_day:
                continue
            last = min(last, max_day)
        spans.append((first, last))
    if not spans:
        return []
    spans.sort()
    rest_days = _rest_day_set(state)
    if max_day is not None:
        rest_days = {day for day in rest_days if day <= max_day}
    chains: list[tuple[int, date]] = []
    chain_active = (spans[0][1] - spans[0][0]).days + 1
    chain_last = spans[0][1]
    for first, last in spans[1:]:
        span_days = (last - first).days + 1
        if first <= chain_last + timedelta(days=1) or _all_days_bridged(
            chain_last, first, rest_days
        ):
            chain_active += span_days
            chain_last = max(chain_last, last)
        else:
            chains.append((chain_active, chain_last))
            chain_active = span_days
            chain_last = last
    chains.append((chain_active, chain_last))
    return chains


def longest_streak(state: Mapping[str, Any]) -> int:
    """Return the longest count of active days in an unbroken (or rest-bridged) streak.

    The value is the larger of ``longest_streak`` in ``state`` (kept when old runs are
    dropped) and the longest rest-bridged chain still kept.
    """
    kept = max((active_days for active_days, _ in _bridged_chains(state)), default=0)
    return max(int(state["longest_streak"]), kept)


def current_streak(
    state: Mapping[str, Any],
    now: datetime,
    *,
    time_zone: str | ZoneInfo | None = None,
) -> int:
    """Return the current streak of active days in ``time_zone``, bridged by rest days.

    Parameters
    ----------
    state : Mapping[str, Any]
        Listening state mapping as created by :func:`new_listening_state`.
    now : datetime
        Current aware timestamp.
    time_zone : str | ZoneInfo | None
        IANA time zone name, :class:`~zoneinfo.ZoneInfo`, or ``None`` for ``"UTC"``.

    Returns
    -------
    int
        Count of server-measured active days in the active streak ending today, yesterday,
        or bridged continuously to yesterday by recorded rest days; otherwise ``0``.
        Future active calendar dates beyond today in ``time_zone`` are never counted.
    """
    zone = resolve_time_zone(time_zone)
    today_local = now.astimezone(zone).date()
    chains = _bridged_chains(state, max_day=today_local)
    if not chains:
        return 0
    active_days, last_active = chains[-1]
    if last_active >= today_local - timedelta(days=1):
        return active_days
    rest_days = {day for day in _rest_day_set(state) if day <= today_local}
    if _all_days_bridged(last_active, today_local, rest_days):
        return active_days
    return 0


def reconcile_time_zone(
    state: dict[str, Any],
    *,
    now: datetime,
    time_zone: str | ZoneInfo | None = None,
) -> bool:
    """Reconcile in-window listening buckets, active days, and rest markers to ``time_zone``.

    Re-buckets retained server-timed intervals in ``state["covered"]`` onto local calendar
    days in ``time_zone``, rebuilds recent daily cap buckets without clawing back earned XP
    or coins, removes superseded or future active days while preserving pre-window historical
    runs and archived best streaks, and drops rest markers strictly beyond ``today + 1 day``.

    Parameters
    ----------
    state : dict[str, Any]
        Listening state mapping mutated in place.
    now : datetime
        Current aware timestamp.
    time_zone : str | ZoneInfo | None
        Target IANA time zone name, :class:`~zoneinfo.ZoneInfo`, or ``None`` for ``"UTC"``.

    Returns
    -------
    bool
        ``True`` when ``state`` was reconciled against a changed or unrecorded zone or
        contained future markers; ``False`` when already consistent with ``time_zone``.
    """
    new_zone = resolve_time_zone(time_zone)
    today_local = now.astimezone(new_zone).date()
    max_rest_day = today_local + timedelta(days=1)
    recorded_zone_raw = state.get("time_zone")
    has_future_active = any(
        date.fromisoformat(last_iso) > today_local for _, last_iso in state.get("active_runs", [])
    )
    has_future_rest = any(day > max_rest_day for day in _rest_day_set(state))
    if recorded_zone_raw == new_zone.key and not has_future_active and not has_future_rest:
        return False

    old_zone = (
        resolve_time_zone(str(recorded_zone_raw))
        if isinstance(recorded_zone_raw, str) and recorded_zone_raw.strip()
        else ZoneInfo("UTC")
    )

    old_kept = max((active_days for active_days, _ in _bridged_chains(state)), default=0)
    archived = int(state.get("archived_longest_streak", 0))
    if int(state.get("longest_streak", 0)) > old_kept:
        archived = max(archived, int(state["longest_streak"]))
    state["archived_longest_streak"] = archived

    window_start = now - CLAIM_WINDOW
    window_start_new_day = window_start.astimezone(new_zone).date()
    all_covered = [
        Interval(parse_server_time(a), parse_server_time(b)) for a, b in state.get("covered", [])
    ]
    eligible_covered = [
        Interval(max(interval.start, window_start), interval.end)
        for interval in all_covered
        if interval.end > window_start
    ]
    state["covered"] = [[i.start.isoformat(), i.end.isoformat()] for i in eligible_covered]
    old_day_seconds = split_by_local_day(eligible_covered, old_zone)
    new_day_seconds = split_by_local_day(eligible_covered, new_zone)

    old_days_raw: Mapping[str, Any] = state.get("days", {})
    residual_seconds: dict[date, float] = {}
    remove_days: set[date] = set()
    for day_iso, totals in old_days_raw.items():
        day = date.fromisoformat(day_iso)
        recorded = float(totals.get("seconds", 0.0))
        residual = max(0.0, recorded - old_day_seconds.get(day, 0.0))
        if residual > 1e-6:
            residual_seconds[day] = residual
        if day in old_day_seconds and residual < ACTIVE_DAY_SECONDS:
            remove_days.add(day)
    for day in old_day_seconds:
        if day not in residual_seconds or residual_seconds[day] < ACTIVE_DAY_SECONDS:
            remove_days.add(day)

    rebuilt_seconds: dict[date, float] = {}
    for day, secs in residual_seconds.items():
        if window_start_new_day <= day <= today_local:
            rebuilt_seconds[day] = rebuilt_seconds.get(day, 0.0) + secs
    for day, secs in new_day_seconds.items():
        if day <= today_local:
            rebuilt_seconds[day] = rebuilt_seconds.get(day, 0.0) + secs

    state["days"] = {
        day.isoformat(): {
            "seconds": secs,
            "xp": _earned(secs, 60, XP_PER_MINUTE),
            "coins": _earned(secs, SECONDS_PER_COIN, 1),
        }
        for day, secs in sorted(rebuilt_seconds.items())
        if day >= window_start_new_day
    }

    runs = _remove_active_days(
        state.get("active_runs", []), remove=remove_days, max_day=today_local
    )
    for day, secs in sorted(rebuilt_seconds.items()):
        if secs >= ACTIVE_DAY_SECONDS and day <= today_local:
            _add_active_day(runs, day)
    state["active_runs"] = runs

    if "rest_days" in state:
        kept_rest = [day.isoformat() for day in sorted(_rest_day_set(state)) if day <= max_rest_day]
        state["rest_days"] = kept_rest[-MAX_REST_DAYS_RETAINED:]

    new_kept = max((active_days for active_days, _ in _bridged_chains(state)), default=0)
    state["longest_streak"] = max(archived, new_kept)
    state["time_zone"] = new_zone.key
    return True


def rest_days_in_iso_week(state: Mapping[str, Any], reference_day: date) -> int:
    """Return how many recorded rest days fall in the same ISO week as ``reference_day``."""
    ref_week = reference_day.isocalendar()[:2]
    return sum(1 for day in _rest_day_set(state) if day.isocalendar()[:2] == ref_week)


def record_rest_day(
    state: dict[str, Any],
    *,
    now: datetime,
    day: date | None = None,
    time_zone: str | ZoneInfo | None = None,
    max_per_week: int = MAX_REST_DAYS_PER_WEEK,
) -> date:
    """Record a non-punitive rest/grace day in ``state`` without adding XP or active days.

    Parameters
    ----------
    state : dict[str, Any]
        Listening state mapping mutated in place.
    now : datetime
        Current aware timestamp.
    day : date | None
        Optional local calendar date within ``[today - 1 day, today + 1 day]`` in
        ``time_zone``; defaults to today's local calendar date.
    time_zone : str | ZoneInfo | None
        IANA time zone name, :class:`~zoneinfo.ZoneInfo`, or ``None`` for ``"UTC"``.
    max_per_week : int
        Maximum rest days permitted in one ISO calendar week (default
        :data:`MAX_REST_DAYS_PER_WEEK`).

    Returns
    -------
    date
        The local calendar date recorded as a rest day.

    Raises
    ------
    RequestRefusal
        If ``time_zone`` is invalid or ``day`` lies outside ``[today - 1 day, today + 1 day]``.
    RestDayLimitError
        If recording a new rest day would exceed ``max_per_week`` in its ISO calendar week.
    """
    zone = resolve_time_zone(time_zone)
    reconcile_time_zone(state, now=now, time_zone=zone)
    today_local = now.astimezone(zone).date()
    target = today_local if day is None else day
    if target < today_local - timedelta(days=1) or target > today_local + timedelta(days=1):
        raise RequestRefusal(
            "rest day must be yesterday, today, or tomorrow in the account's local time zone"
        )
    existing = _rest_day_set(state)
    if target not in existing:
        if rest_days_in_iso_week(state, target) >= max_per_week:
            raise RestDayLimitError(
                f"at most {max_per_week} rest days may be recorded per ISO week"
            )
        existing.add(target)
        state["rest_days"] = [d.isoformat() for d in sorted(existing)[-MAX_REST_DAYS_RETAINED:]]
        state["longest_streak"] = longest_streak(state)
    return target


def new_listening_state() -> dict[str, Any]:
    """Return the listening state of an account that has no awarded time.

    Keys: ``covered`` (``[start, end]`` ISO pairs within the claim window), ``days`` (per
    local calendar day within the window: ``seconds``, ``xp``, ``coins``), ``receipts``
    (per receipt created within the window: ``created_at``, ``seconds``, ``counted``),
    ``active_runs`` (``[first, last]`` ISO dates), ``longest_streak``,
    ``sessions_completed`` and ``listening_seconds``. Non-punitive rest days are stored
    under ``rest_days`` once recorded.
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
    time_zone: str | ZoneInfo | None = None,
) -> ListeningAward:
    """Add a receipt's session intervals to ``state`` and return what they earned.

    ``state`` is changed in place: entries older than the claim window are dropped, the
    newly covered time is recorded per local calendar day (in ``time_zone``, defaulting to
    UTC) and per receipt, and active days and the session count are updated. Calling it
    again with the same intervals earns nothing.

    Parameters
    ----------
    state : dict[str, Any]
        Listening balance to update with the receipt.
    receipt_id : str
        Receipt identifier used to recognise repeated submissions.
    receipt_created_at : datetime
        Creation time used to place the receipt in the accounting period.
    intervals : Sequence[Interval]
        Listening periods to account for in this receipt.
    now : datetime
        Clock or reference time for the operation.
    time_zone : str | ZoneInfo | None
        Local time zone used for listening period boundaries.

    Returns
    -------
    ListeningAward
        Award calculated from the accounted listening intervals.

    Raises
    ------
    ClaimWindowClosedError
        If ``receipt_created_at`` is more than :data:`CLAIM_WINDOW` before ``now``.
    ListeningLimitError
        If the covered intervals would exceed :data:`MAX_COVERED_INTERVALS`; ``state`` is
        then unchanged apart from dropping expired entries.

    Notes
    -----
    ``ValueError`` — If ``time_zone`` is not a valid IANA time zone.
    """
    zone = resolve_time_zone(time_zone)
    window_start = now - CLAIM_WINDOW
    if receipt_created_at < window_start:
        raise ClaimWindowClosedError(receipt_id)
    if (
        state.get("covered")
        or state.get("days")
        or state.get("active_runs")
        or state.get("rest_days")
    ):
        reconcile_time_zone(state, now=now, time_zone=zone)
    else:
        state["time_zone"] = zone.key
    covered = [Interval(parse_server_time(a), parse_server_time(b)) for a, b in state["covered"]]
    covered = [interval for interval in covered if interval.end >= window_start]
    state["covered"] = [[i.start.isoformat(), i.end.isoformat()] for i in covered]
    window_start_local_day = window_start.astimezone(zone).date()
    state["days"] = {
        day: totals
        for day, totals in state["days"].items()
        if date.fromisoformat(day) >= window_start_local_day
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
    for day, seconds in sorted(split_by_local_day(new, zone).items()):
        totals = state["days"].setdefault(day.isoformat(), {"seconds": 0.0, "xp": 0, "coins": 0})
        before = float(totals["seconds"])
        after = before + seconds
        day_xp = _earned(after, 60, XP_PER_MINUTE)
        day_coins = _earned(after, SECONDS_PER_COIN, 1)
        xp += day_xp - int(totals["xp"])
        coins += day_coins - int(totals["coins"])
        totals.update(seconds=after, xp=day_xp, coins=day_coins)
        if before < ACTIVE_DAY_SECONDS <= after:
            if len(state["active_runs"]) >= MAX_ACTIVE_RUNS:
                state["archived_longest_streak"] = max(
                    int(state.get("archived_longest_streak", 0)),
                    longest_streak(state),
                )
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
