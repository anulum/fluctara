# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Learn Sky Facts
"""Astronomy behind the Learn entries' dates and cycles, computed from the approximate model.

The compilation the entries were ported from quoted Sun-sign dates, Mercury retrograde counts
and Saturn return ages from memory. These functions derive them from
:func:`fluctara.cosmic.ephemeris.approximate_states`, and :data:`INGRESS_WINDOWS`,
:data:`MERCURY_RETROGRADES` and :data:`SATURN_RETURN_AGES` hold the results over the ranges the
entries quote. The full ranges take about a minute in pure Python, so the tests recompute
samples against the stored values; the manual gives the calls that regenerate them.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from fluctara.cosmic.astrology import SIGN_LIST, ZodiacSign
from fluctara.cosmic.ephemeris import approximate_states, julian_day_ut

DAYS_PER_JULIAN_YEAR = 365.25
SATURN_SIDEREAL_PERIOD_YEARS = 29.4571
"""Saturn's sidereal period, 10 759.22 days (NASA Planetary Fact Sheet)."""

_RETROGRADE_STEP_DAYS = 0.25
_RETURN_STEP_DAYS = 2.0
_RETURN_WINDOW_YEARS = 2.0
_STATION_SEARCH_DAYS = 60.0
_WRAP_JUMP_DEG = 10.0

MonthDay = tuple[int, int]


def _longitude(body: str, jd_ut: float) -> float:
    """Apparent longitude of date of ``body``."""
    return approximate_states(jd_ut, (body,))[body].longitude


def _speed(body: str, jd_ut: float) -> float:
    """Daily motion in longitude of ``body``."""
    return approximate_states(jd_ut, (body,))[body].speed


def sun_ingress_dates(year: int) -> dict[ZodiacSign, date]:
    """UTC calendar date on which the Sun enters each tropical sign during ``year``.

    The longitude is sampled at 00:00 UTC each day; the Sun moves about 1° a day, so no sign is
    skipped and the crossing lies on the day before the first sample past the boundary.
    """
    first = date(year, 1, 1)
    start = julian_day_ut(datetime(year, 1, 1, tzinfo=UTC))
    dates: dict[ZodiacSign, date] = {}
    previous = _longitude("sun", start)
    for offset in range(1, (date(year + 1, 1, 1) - first).days + 1):
        current = _longitude("sun", start + offset)
        if int(previous // 30.0) != int(current // 30.0):
            dates[SIGN_LIST[int(current // 30.0)]] = first + timedelta(days=offset - 1)
        previous = current
    return dates


def ingress_windows(first_year: int, last_year: int) -> dict[ZodiacSign, tuple[MonthDay, MonthDay]]:
    """Earliest and latest (month, day) of each sign's Sun ingress over the inclusive years."""
    seen: dict[ZodiacSign, list[MonthDay]] = {sign: [] for sign in SIGN_LIST}
    for year in range(first_year, last_year + 1):
        for sign, day in sun_ingress_dates(year).items():
            seen[sign].append((day.month, day.day))
    return {sign: (min(days), max(days)) for sign, days in seen.items()}


@dataclass(frozen=True, slots=True)
class RetrogradePeriod:
    """A retrograde loop between its two stations, as UTC Julian days."""

    station_retrograde: float
    station_direct: float

    @property
    def duration_days(self) -> float:
        """Days from the retrograde station to the direct station."""
        return self.station_direct - self.station_retrograde


def retrograde_periods(body: str, start_jd: float, end_jd: float) -> tuple[RetrogradePeriod, ...]:
    """Retrograde loops of ``body`` whose retrograde station falls in ``[start_jd, end_jd)``.

    Stations are the zero crossings of the daily motion, sampled every six hours and located
    by linear interpolation. A loop already under way at ``start_jd`` is not counted; the
    search runs past ``end_jd`` far enough to find the direct station of the last loop.
    """
    periods: list[RetrogradePeriod] = []
    retrograde_station: float | None = None
    jd = start_jd
    previous = _speed(body, jd)
    while jd < end_jd + _STATION_SEARCH_DAYS:
        current = _speed(body, jd + _RETROGRADE_STEP_DAYS)
        if (previous < 0.0) != (current < 0.0):
            station = jd + _RETROGRADE_STEP_DAYS * previous / (previous - current)
            if current < 0.0:
                retrograde_station = station if station < end_jd else None
            elif retrograde_station is not None:
                periods.append(RetrogradePeriod(retrograde_station, station))
                retrograde_station = None
        previous = current
        jd += _RETROGRADE_STEP_DAYS
    return tuple(periods)


@dataclass(frozen=True, slots=True)
class RetrogradeSummary:
    """Counts and durations of a body's retrograde loops over whole calendar years."""

    first_year: int
    last_year: int
    count: int
    shortest_days: float
    longest_days: float
    mean_days: float
    years_by_station_count: dict[int, int]
    years_with_most_stations: tuple[int, ...]


def _calendar_year(jd_ut: float) -> int:
    """UTC calendar year of a Julian day."""
    epoch = julian_day_ut(datetime(2000, 1, 1, tzinfo=UTC))
    return (datetime(2000, 1, 1, tzinfo=UTC) + timedelta(days=jd_ut - epoch)).year


def retrograde_summary(body: str, first_year: int, last_year: int) -> RetrogradeSummary:
    """Retrograde statistics of ``body`` for loops starting in the inclusive years."""
    start = julian_day_ut(datetime(first_year, 1, 1, tzinfo=UTC))
    end = julian_day_ut(datetime(last_year + 1, 1, 1, tzinfo=UTC))
    periods = retrograde_periods(body, start, end)
    durations = [period.duration_days for period in periods]
    per_year = Counter(_calendar_year(period.station_retrograde) for period in periods)
    counts = [per_year[year] for year in range(first_year, last_year + 1)]
    most = max(counts)
    return RetrogradeSummary(
        first_year=first_year,
        last_year=last_year,
        count=len(periods),
        shortest_days=min(durations),
        longest_days=max(durations),
        mean_days=sum(durations) / len(durations),
        years_by_station_count=dict(sorted(Counter(counts).items())),
        years_with_most_stations=tuple(
            year
            for year, count in zip(range(first_year, last_year + 1), counts, strict=True)
            if count == most
        ),
    )


def _wrapped(angle: float) -> float:
    """Angle folded into ``[-180°, 180°)``."""
    return (angle + 180.0) % 360.0 - 180.0


def return_passes(body: str, birth_jd: float, cycle: int, period_years: float) -> tuple[float, ...]:
    """Ages in years at which ``body`` crosses its birth longitude around its ``cycle``-th return.

    A retrograde loop can carry the body across the point three times; a single pass is
    reported once. The search spans two years either side of ``cycle`` sidereal periods.
    """
    natal = _longitude(body, birth_jd)
    centre = birth_jd + DAYS_PER_JULIAN_YEAR * period_years * cycle
    jd = centre - DAYS_PER_JULIAN_YEAR * _RETURN_WINDOW_YEARS
    end = centre + DAYS_PER_JULIAN_YEAR * _RETURN_WINDOW_YEARS
    ages: list[float] = []
    previous = _wrapped(_longitude(body, jd) - natal)
    while jd < end:
        current = _wrapped(_longitude(body, jd + _RETURN_STEP_DAYS) - natal)
        if (previous < 0.0) != (current < 0.0) and abs(current - previous) < _WRAP_JUMP_DEG:
            crossing = jd + _RETURN_STEP_DAYS * previous / (previous - current)
            ages.append((crossing - birth_jd) / DAYS_PER_JULIAN_YEAR)
        previous = current
        jd += _RETURN_STEP_DAYS
    return tuple(ages)


def saturn_return_age_range(births: Sequence[datetime], cycle: int) -> tuple[float, float]:
    """Youngest first pass and oldest last pass of the ``cycle``-th Saturn return."""
    passes = [
        return_passes("saturn", julian_day_ut(birth), cycle, SATURN_SIDEREAL_PERIOD_YEARS)
        for birth in births
    ]
    return min(ages[0] for ages in passes), max(ages[-1] for ages in passes)


def sample_births(first_year: int, last_year: int) -> tuple[datetime, ...]:
    """Birth moments sampled every third year on 1 January, 1 May and 1 September, 00:00 UTC."""
    return tuple(
        datetime(year, month, 1, tzinfo=UTC)
        for year in range(first_year, last_year + 1, 3)
        for month in (1, 5, 9)
    )


INGRESS_YEARS: tuple[int, int] = (1950, 2050)
INGRESS_WINDOWS: dict[ZodiacSign, tuple[MonthDay, MonthDay]] = {
    ZodiacSign.ARIES: ((3, 19), (3, 21)),
    ZodiacSign.TAURUS: ((4, 19), (4, 20)),
    ZodiacSign.GEMINI: ((5, 20), (5, 21)),
    ZodiacSign.CANCER: ((6, 20), (6, 22)),
    ZodiacSign.LEO: ((7, 22), (7, 23)),
    ZodiacSign.VIRGO: ((8, 22), (8, 23)),
    ZodiacSign.LIBRA: ((9, 22), (9, 23)),
    ZodiacSign.SCORPIO: ((10, 22), (10, 24)),
    ZodiacSign.SAGITTARIUS: ((11, 21), (11, 23)),
    ZodiacSign.CAPRICORN: ((12, 21), (12, 22)),
    ZodiacSign.AQUARIUS: ((1, 19), (1, 21)),
    ZodiacSign.PISCES: ((2, 18), (2, 19)),
}
"""``ingress_windows(1950, 2050)``: UTC dates, so a local calendar can differ by one day."""

MERCURY_RETROGRADES = RetrogradeSummary(
    first_year=2000,
    last_year=2050,
    count=161,
    shortest_days=19.76,
    longest_days=24.22,
    mean_days=22.20,
    years_by_station_count={3: 43, 4: 8},
    years_with_most_stations=(2003, 2009, 2016, 2022, 2029, 2036, 2042, 2049),
)
"""``retrograde_summary("mercury", 2000, 2050)``, durations rounded to 0.01 day."""

SATURN_RETURN_BIRTHS: tuple[int, int] = (1900, 1999)
SATURN_RETURN_AGES: dict[int, tuple[float, float]] = {
    1: (28.42, 29.86),
    2: (58.20, 59.68),
    3: (87.33, 88.81),
}
"""``saturn_return_age_range(sample_births(1900, 1999), cycle)``, rounded to 0.01 year."""
