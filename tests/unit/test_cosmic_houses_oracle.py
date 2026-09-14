# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Houses Oracle
"""Validate the Ascendant and Midheaven against Swiss Ephemeris.

The analytical angles were silently 180° wrong — ``_ascendant`` returned the
Descendant — which corrupted house cusp 1/7, the whole-sign/equal house rings,
and every Arabic Part that uses the Ascendant. Swiss Ephemeris (``swe.houses``)
is the reference implementation; these tests pin both the Rust and the pure-Python
paths to it across diverse latitudes/epochs, and a dependency-free regression
guard fixes a known-correct value so the 180° flip cannot return unnoticed.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from fluctara.cosmic import astrology as A

swe = pytest.importorskip("swisseph")

# (year, month, day, ut_hour, latitude, longitude) — N/S hemisphere, equator, poles-ish.
_CHARTS = [
    (1990, 5, 15, 14.5, 47.0, 8.0),
    (2000, 1, 1, 0.0, 51.5, 0.0),
    (1985, 7, 4, 18.25, -33.87, 151.21),
    (2023, 12, 21, 6.0, 40.71, -74.01),
    (1970, 3, 21, 12.0, 0.0, 0.0),
    (2010, 9, 9, 23.0, 35.68, 139.69),
]
# Tolerance: Fluctara uses fixed mean obliquity (23.4393°); Swiss Ephemeris uses
# true obliquity + nutation, a sub-0.01° difference in the angles.
_TOL = 0.05


@pytest.mark.parametrize("chart", _CHARTS)
def test_ascendant_and_mc_match_swisseph_rust_path(
    chart: tuple[int, int, int, float, float, float],
) -> None:
    year, month, day, hour, lat, lon = chart
    dt = datetime(year, month, day, int(hour), int((hour % 1) * 60))
    lst = A._local_sidereal_time(dt, lon)
    asc = A._ascendant(lst, lat, A._julian_day(dt), lon)  # jd>0 → Rust path in prod
    mc = A._midheaven(lst)
    _cusps, ascmc = swe.houses(swe.julday(year, month, day, hour), lat, lon, b"P")
    assert abs((asc - ascmc[0] + 180) % 360 - 180) < _TOL
    assert abs((mc - ascmc[1] + 180) % 360 - 180) < _TOL


@pytest.mark.parametrize("chart", _CHARTS)
def test_ascendant_match_swisseph_python_fallback(
    chart: tuple[int, int, int, float, float, float],
) -> None:
    year, month, day, hour, lat, lon = chart
    dt = datetime(year, month, day, int(hour), int((hour % 1) * 60))
    lst = A._local_sidereal_time(dt, lon)
    asc = A._ascendant(lst, lat, 0.0, lon)  # jd=0 → pure-Python path
    _cusps, ascmc = swe.houses(swe.julday(year, month, day, hour), lat, lon, b"P")
    assert abs((asc - ascmc[0] + 180) % 360 - 180) < _TOL


def test_ascendant_regression_not_flipped() -> None:
    """Dependency-free guard: the 1990 reference Ascendant is ~186.4°, not ~6.4°."""
    dt = datetime(1990, 5, 15, 14, 30)
    lst = A._local_sidereal_time(dt, 8.0)
    asc = A._ascendant(lst, 47.0, 0.0, 8.0)  # Python path
    assert abs((asc - 186.37 + 180) % 360 - 180) < 0.1
    # The old bug returned the Descendant (~6.4°); make sure that never returns.
    assert abs((asc - 6.36 + 180) % 360 - 180) > 90.0


@pytest.mark.parametrize("chart", _CHARTS)
def test_placidus_cusps_match_swisseph(
    chart: tuple[int, int, int, float, float, float],
) -> None:
    year, month, day, hour, lat, lon = chart
    dt = datetime(year, month, day, int(hour), int((hour % 1) * 60))
    _asc, _mc, houses = A.placidus_houses(dt, lat, lon)
    cusps, _ascmc = swe.houses(swe.julday(year, month, day, hour), lat, lon, b"P")
    for house in houses:
        reference = cusps[house.number - 1]  # swe cusps[0] is the 1st-house cusp
        assert abs((house.cusp - reference + 180) % 360 - 180) < _TOL, house.number


def test_placidus_structure_and_angles() -> None:
    dt = datetime(1990, 5, 15, 14, 30)
    asc, mc, houses = A.placidus_houses(dt, 47.0, 8.0)
    cusp = {h.number: h.cusp for h in houses}
    assert cusp[1] == pytest.approx(asc % 360.0)
    assert cusp[10] == pytest.approx(mc % 360.0)
    assert cusp[4] == pytest.approx((mc + 180.0) % 360.0)
    assert cusp[7] == pytest.approx((asc + 180.0) % 360.0)
    # Opposite cusps are exactly 180° apart.
    for a, b in ((11, 5), (12, 6), (2, 8), (3, 9)):
        assert abs((cusp[a] - cusp[b] + 180) % 360 - 180) == pytest.approx(180.0, abs=1e-6)
    # Every cusp carries a sign and lies in [0, 360).
    assert all(0.0 <= h.cusp < 360.0 for h in houses)
    assert all(h.sign in set(A.ZodiacSign) for h in houses)


def test_placidus_target_ra_above_and_below_branches() -> None:
    # Above-horizon target sits east of the meridian; below-horizon sits past the IC.
    above = A.placidus_target_ra(0.0, 0.0, 0.0, 1.0 / 3.0, below=False)
    below = A.placidus_target_ra(0.0, 0.0, 0.0, 1.0 / 3.0, below=True)
    import math

    assert above == pytest.approx(math.radians(30.0))  # RAMC=0, DSA=90° at equator → 30°
    assert below == pytest.approx(math.radians(150.0))  # RAMC+180 − 30° = 150°


# Within the polar circles: north and south, near the circle, near and at the poles, at several
# sidereal times. Swiss Ephemeris refuses Placidus there and uses Porphyry.
_POLAR_CHARTS = [
    (2026, 6, 21, 12.0, 70.0, 18.95),
    (2026, 6, 21, 12.0, -70.0, 18.95),
    (2026, 6, 21, 12.0, 66.6, 18.95),
    (2026, 6, 21, 12.0, -66.6, 18.95),
    (2000, 1, 1, 3.5, 78.22, 15.65),
    (1995, 9, 23, 20.0, -77.85, 166.67),
    (2026, 6, 21, 12.0, 89.9, 18.95),
    (2026, 6, 21, 12.0, -89.9, 18.95),
    (2026, 6, 21, 12.0, 90.0, 18.95),
    (2026, 6, 21, 12.0, -90.0, 18.95),
]


def _swiss_moment(chart: tuple[int, int, int, float, float, float]) -> datetime:
    year, month, day, hour, _lat, _lon = chart
    return datetime(year, month, day, int(hour), int(round((hour % 1) * 60)))


@pytest.mark.parametrize("chart", _POLAR_CHARTS)
@pytest.mark.parametrize("python_path", [False, True])
def test_polar_ascendant_matches_swisseph(
    chart: tuple[int, int, int, float, float, float], python_path: bool
) -> None:
    year, month, day, hour, lat, lon = chart
    dt = _swiss_moment(chart)
    lst = A._local_sidereal_time(dt, lon)
    asc = A._ascendant(lst, lat, 0.0 if python_path else A._julian_day(dt), lon)
    _cusps, ascmc = swe.houses(swe.julday(year, month, day, hour), lat, lon, b"O")
    assert abs((asc - ascmc[0] + 180) % 360 - 180) < _TOL
    assert 0.0 <= asc < 360.0


@pytest.mark.parametrize("chart", _POLAR_CHARTS + _CHARTS)
def test_porphyry_cusps_match_swisseph(chart: tuple[int, int, int, float, float, float]) -> None:
    year, month, day, hour, lat, lon = chart
    _asc, _mc, houses = A.porphyry_houses(_swiss_moment(chart), lat, lon)
    cusps, _ascmc = swe.houses(swe.julday(year, month, day, hour), lat, lon, b"O")
    for house in houses:
        assert abs((house.cusp - cusps[house.number - 1] + 180) % 360 - 180) < _TOL, house.number


@pytest.mark.parametrize("chart", _POLAR_CHARTS)
def test_placidus_within_polar_circle_uses_porphyry_like_swisseph(
    chart: tuple[int, int, int, float, float, float],
) -> None:
    year, month, day, hour, lat, lon = chart
    dt = _swiss_moment(chart)
    with pytest.raises(swe.Error):
        swe.houses(swe.julday(year, month, day, hour), lat, lon, b"P")
    assert not A.placidus_defined(lat)
    assert A.placidus_houses(dt, lat, lon) == A.porphyry_houses(dt, lat, lon)
    assert A.effective_house_system("placidus", lat) == "porphyry"
    _asc, _mc, houses = A.placidus_houses(dt, lat, lon)
    widths = [(houses[(i + 1) % 12].cusp - houses[i].cusp) % 360.0 for i in range(12)]
    assert sum(widths) == pytest.approx(360.0)


def test_placidus_defined_up_to_the_polar_circle() -> None:
    assert pytest.approx(66.5607) == A.POLAR_CIRCLE_LATITUDE
    assert A.placidus_defined(66.56) and A.placidus_defined(-66.56)
    assert not A.placidus_defined(A.POLAR_CIRCLE_LATITUDE)
    assert A.effective_house_system("placidus", 47.0) == "placidus"
    assert A.effective_house_system("equal", 80.0) == "equal"


def test_calculate_chart_placidus_differs_from_whole_sign() -> None:
    engine = A.AstrologyCalculator()
    dt = datetime(1990, 5, 15, 14, 30)
    placidus = engine.calculate_chart(dt, 47.0, 8.0, house_system="placidus")
    whole = engine.calculate_chart(dt, 47.0, 8.0, house_system="whole_sign")
    # Intermediate Placidus cusps are unequal-width, so house 11 must differ.
    p11 = next(h.cusp for h in placidus.houses if h.number == 11)
    w11 = next(h.cusp for h in whole.houses if h.number == 11)
    assert abs((p11 - w11 + 180) % 360 - 180) > 0.5
