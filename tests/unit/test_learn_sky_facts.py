# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Learn Sky Facts
"""Sun ingresses, Mercury retrogrades and Saturn returns against the stored Learn figures.

The stored tables cover a century; these tests recompute sample years and births and require
them inside the stored ranges, plus known dates: the 2024 equinoxes and solstices (UTC) and the
four Mercury retrograde stations of 2003.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from fluctara.cosmic.astrology import SIGN_LIST, ZodiacSign
from fluctara.cosmic.ephemeris import julian_day_ut
from fluctara.learn import sky_facts


def test_2024_ingresses_fall_on_the_known_utc_dates() -> None:
    """Computed 2024 solar ingresses match the known UTC equinox and solstice dates."""
    dates = sky_facts.sun_ingress_dates(2024)
    assert list(dates) == [*SIGN_LIST[10:], *SIGN_LIST[:10]]
    assert dates[ZodiacSign.ARIES] == date(2024, 3, 20)
    assert dates[ZodiacSign.CANCER] == date(2024, 6, 20)
    assert dates[ZodiacSign.LIBRA] == date(2024, 9, 22)
    assert dates[ZodiacSign.CAPRICORN] == date(2024, 12, 21)


def test_sample_years_lie_inside_the_stored_windows() -> None:
    """Recomputed solar ingress dates for sample years stay within the stored windows."""
    first, last = sky_facts.INGRESS_YEARS
    windows = sky_facts.ingress_windows(1987, 1988)
    for year in (first, 1987, 2031, last):
        for sign, day in sky_facts.sun_ingress_dates(year).items():
            earliest, latest = sky_facts.INGRESS_WINDOWS[sign]
            assert earliest <= (day.month, day.day) <= latest, (year, sign, day)
    for sign, (earliest, latest) in windows.items():
        stored_earliest, stored_latest = sky_facts.INGRESS_WINDOWS[sign]
        assert stored_earliest <= earliest <= latest <= stored_latest


def test_2003_has_four_mercury_retrograde_stations() -> None:
    """Mercury retrograde summary for 2003 records four stations inside stored bounds."""
    summary = sky_facts.retrograde_summary("mercury", 2003, 2003)
    stored = sky_facts.MERCURY_RETROGRADES
    assert summary.count == 4
    assert summary.years_by_station_count == {4: 1}
    assert summary.years_with_most_stations == (2003,)
    assert 2003 in stored.years_with_most_stations
    assert stored.shortest_days - 0.01 <= summary.shortest_days
    assert summary.longest_days <= stored.longest_days + 0.01
    assert summary.shortest_days <= summary.mean_days <= summary.longest_days


def test_retrograde_periods_skip_loops_cut_by_the_window() -> None:
    """Retrograde search excludes loops that start or end outside the query interval."""
    whole = sky_facts.retrograde_periods(
        "mercury",
        julian_day_ut(datetime(2024, 3, 1, tzinfo=UTC)),
        julian_day_ut(datetime(2024, 6, 1, tzinfo=UTC)),
    )
    assert len(whole) == 1
    loop = whole[0]
    assert 20.0 < loop.duration_days < 25.0
    started_inside = sky_facts.retrograde_periods(
        "mercury", loop.station_retrograde + 1.0, loop.station_direct + 5.0
    )
    assert started_inside == ()
    ends_before_station = sky_facts.retrograde_periods(
        "mercury", loop.station_retrograde - 20.0, loop.station_retrograde - 0.5
    )
    assert ends_before_station == ()


def test_saturn_return_ages_lie_inside_the_stored_range() -> None:
    """Recomputed first Saturn return ages lie inside the stored century bounds."""
    births = sky_facts.sample_births(1960, 1962)
    assert births == tuple(datetime(1960, month, 1, tzinfo=UTC) for month in (1, 5, 9))
    low, high = sky_facts.saturn_return_age_range(births[:1], 1)
    stored_low, stored_high = sky_facts.SATURN_RETURN_AGES[1]
    assert stored_low <= low <= high <= stored_high


def test_return_search_ignores_the_wrap_opposite_the_birth_position() -> None:
    """Return pass search ignores the 180-degree wrap discontinuity opposite birth longitude."""
    birth = julian_day_ut(datetime(1960, 1, 1, tzinfo=UTC))
    half_period = sky_facts.SATURN_SIDEREAL_PERIOD_YEARS / 2.0
    assert sky_facts.return_passes("saturn", birth, 1, half_period) == ()
