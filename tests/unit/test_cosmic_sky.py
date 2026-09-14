# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Sky
"""Sky snapshots, house placement and lunation times.

Lunation references are Skyfield's ``almanac.moon_phases`` on the full DE421 file. Through the
JPL excerpt fixture the calendar must match them within two seconds; through the approximate
model within the minute its lunar residual allows.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import fluctara.cosmic.sky as sky_mod
from fluctara.cosmic import ephemeris as eph
from fluctara.cosmic.astrology import (
    House,
    Planet,
    PositionSeries,
    ZodiacSign,
    detect_aspects,
    placidus_houses,
    porphyry_houses,
    position_series,
)
from fluctara.cosmic.ephemeris import EphemerisSource
from fluctara.cosmic.sky import (
    HouseSystem,
    LunationKind,
    house_of,
    lunar_phase,
    lunation_calendar,
    sky_snapshot,
)

_KERNEL = (
    Path(__file__).resolve().parents[1]
    / "fixtures"
    / "ephemeris"
    / "de421_2025-12-15_2026-04-15.bsp"
)
_MOMENT = datetime(2026, 3, 21, 12, tzinfo=UTC)
_BERN = (46.95, 7.45)


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


# skyfield.almanac.moon_phases on the full DE421 file.
_DE421_JAN_FEB_2026 = [
    (LunationKind.FULL_MOON, _utc("2026-01-03T10:02:55")),
    (LunationKind.LAST_QUARTER, _utc("2026-01-10T15:48:24")),
    (LunationKind.NEW_MOON, _utc("2026-01-18T19:51:59")),
    (LunationKind.FIRST_QUARTER, _utc("2026-01-26T04:47:23")),
    (LunationKind.FULL_MOON, _utc("2026-02-01T22:09:15")),
    (LunationKind.LAST_QUARTER, _utc("2026-02-09T12:43:06")),
    (LunationKind.NEW_MOON, _utc("2026-02-17T12:01:09")),
    (LunationKind.FIRST_QUARTER, _utc("2026-02-24T12:27:37")),
]
_DE421_APR_MAY_2026 = [
    (LunationKind.FULL_MOON, _utc("2026-04-02T02:11:58")),
    (LunationKind.LAST_QUARTER, _utc("2026-04-10T04:51:39")),
    (LunationKind.NEW_MOON, _utc("2026-04-17T11:51:48")),
    (LunationKind.FIRST_QUARTER, _utc("2026-04-24T02:31:45")),
    (LunationKind.FULL_MOON, _utc("2026-05-01T17:23:11")),
    (LunationKind.LAST_QUARTER, _utc("2026-05-09T21:10:28")),
    (LunationKind.NEW_MOON, _utc("2026-05-16T20:01:03")),
    (LunationKind.FIRST_QUARTER, _utc("2026-05-23T11:10:57")),
    (LunationKind.FULL_MOON, _utc("2026-05-31T08:45:12")),
]


@pytest.fixture
def approximate(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(eph, "spk_ephemeris", lambda: None)
    yield


@pytest.fixture
def jpl_excerpt(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv(eph.EPHEMERIS_PATH_ENV, str(_KERNEL))
    eph.spk_ephemeris.cache_clear()
    yield
    eph.spk_ephemeris.cache_clear()


@pytest.mark.parametrize(
    ("elongation", "name", "illumination", "waxing"),
    [
        (0.0, "new_moon", 0.0, True),
        (22.4, "new_moon", 0.0377, True),
        (22.5, "waxing_crescent", 0.0381, True),
        (90.0, "first_quarter", 0.5, True),
        (135.0, "waxing_gibbous", 0.8536, True),
        (180.0, "full_moon", 1.0, False),
        (225.0, "waning_gibbous", 0.8536, False),
        (270.0, "last_quarter", 0.5, False),
        (315.0, "waning_crescent", 0.1464, False),
        (350.0, "new_moon", 0.0076, False),
    ],
)
def test_lunar_phase_sectors_and_illumination(
    elongation: float, name: str, illumination: float, waxing: bool
) -> None:
    phase = lunar_phase(100.0, (100.0 + elongation) % 360.0)
    assert phase.elongation == pytest.approx(elongation)
    assert phase.phase_name == name
    assert phase.illumination == pytest.approx(illumination, abs=1e-4)
    assert phase.waxing is waxing


def _ring(cusps: Sequence[float]) -> list[House]:
    return [House(number, cusp, ZodiacSign.ARIES) for number, cusp in enumerate(cusps, start=1)]


def test_house_of_wraps_the_last_house_to_the_first() -> None:
    equal_from_350 = _ring([(350.0 + 30.0 * index) % 360.0 for index in range(12)])
    assert house_of(350.0, equal_from_350) == 1
    assert house_of(5.0, equal_from_350) == 1
    assert house_of(20.0, equal_from_350) == 2
    assert house_of(349.9, equal_from_350) == 12
    # Houses given out of order are read by number.
    assert house_of(20.0, list(reversed(equal_from_350))) == 2


def test_house_of_rejects_cusps_that_do_not_cover_the_circle() -> None:
    with pytest.raises(ValueError, match="do not cover"):
        house_of(10.0, _ring([0.0] * 12))


def test_snapshot_without_place_has_no_observer_quantities(approximate: None) -> None:
    snapshot = sky_snapshot(_MOMENT)
    positions = {placement.position.planet: placement.position for placement in snapshot.placements}
    assert snapshot.place is None
    assert all(placement.house is None for placement in snapshot.placements)
    assert list(positions) == list(Planet)
    dignities = {placement.position.planet: placement.dignity for placement in snapshot.placements}
    assert dignities[Planet.NORTH_NODE] is None
    assert dignities[Planet.CHIRON] is None
    assert dignities[Planet.SUN] == "exaltation"  # the Sun in Aries
    assert list(snapshot.aspects) == detect_aspects(positions)
    assert snapshot.moon == lunar_phase(
        positions[Planet.SUN].longitude, positions[Planet.MOON].longitude
    )
    assert snapshot.source is EphemerisSource.APPROXIMATE
    assert snapshot.extrapolated == ()
    assert all(contact["orb"] <= sky_mod.FIXED_STAR_ORB_DEG for contact in snapshot.fixed_stars)


@pytest.mark.parametrize("system", list(HouseSystem))
def test_snapshot_with_place_places_every_body(approximate: None, system: HouseSystem) -> None:
    snapshot = sky_snapshot(_MOMENT, (*_BERN, system), include_minor=False)
    assert snapshot.place is not None
    assert snapshot.place.house_system is system
    assert snapshot.place.requested_house_system is system
    assert len(snapshot.place.houses) == 12
    assert snapshot.place.arabic_parts
    for placement in snapshot.placements:
        assert placement.house == house_of(placement.position.longitude, snapshot.place.houses)
    assert all(aspect.aspect_type not in {"quincunx", "semisextile"} for aspect in snapshot.aspects)


def test_polar_placidus_snapshot_uses_porphyry_and_says_so(approximate: None) -> None:
    tromso = (69.65, 18.96)
    snapshot = sky_snapshot(_MOMENT, (*tromso, HouseSystem.PLACIDUS))
    assert snapshot.place is not None
    assert snapshot.place.house_system is HouseSystem.PORPHYRY
    assert snapshot.place.requested_house_system is HouseSystem.PLACIDUS
    assert list(snapshot.place.houses) == porphyry_houses(_MOMENT, *tromso)[2]
    for placement in snapshot.placements:
        assert 1 <= house_of(placement.position.longitude, snapshot.place.houses) <= 12


def test_placidus_snapshot_uses_placidus_angles(approximate: None) -> None:
    snapshot = sky_snapshot(_MOMENT, (*_BERN, HouseSystem.PLACIDUS))
    ascendant, midheaven, houses = placidus_houses(_MOMENT, *_BERN)
    assert snapshot.place is not None
    assert (snapshot.place.ascendant, snapshot.place.midheaven) == (ascendant, midheaven)
    assert list(snapshot.place.houses) == houses


def _assert_lunations(
    found: Sequence[sky_mod.Lunation],
    expected: Sequence[tuple[LunationKind, datetime]],
    tolerance: timedelta,
) -> None:
    assert [lunation.kind for lunation in found] == [kind for kind, _ in expected]
    for lunation, (_, moment) in zip(found, expected, strict=True):
        assert abs(lunation.moment - moment) <= tolerance, (lunation, moment)


def test_lunations_through_jpl_file_match_the_almanac(jpl_excerpt: None) -> None:
    calendar = lunation_calendar(datetime(2026, 1, 1, tzinfo=UTC), 59)
    assert calendar.source is EphemerisSource.JPL_SPK
    assert calendar.kernel == _KERNEL.name
    _assert_lunations(calendar.lunations, _DE421_JAN_FEB_2026, timedelta(seconds=2))


def test_lunations_through_approximate_model(approximate: None) -> None:
    start = datetime(2026, 4, 1, 12, tzinfo=UTC)
    calendar = lunation_calendar(start, 60)
    assert calendar.source is EphemerisSource.APPROXIMATE
    assert (calendar.start, calendar.end) == (start, start + timedelta(days=60))
    _assert_lunations(calendar.lunations, _DE421_APR_MAY_2026, timedelta(seconds=60))


def test_window_without_a_lunation_is_empty(approximate: None) -> None:
    # 2026-04-03 to 04-04 lies between the full moon of 04-02 and the last quarter of 04-10.
    calendar = lunation_calendar(datetime(2026, 4, 3, tzinfo=UTC), 1)
    assert calendar.lunations == ()


def test_refined_lunation_outside_the_window_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    # Only a refinement that disagrees with the scan (a different source across the coverage
    # edge) can move a bracketed lunation out of the window. Simulate one: every refinement sees
    # the Moon 20° behind, so each Newton step pushes the 02:12 full moon further past the end.
    calls: list[int] = []

    def lagging(moments: Sequence[datetime]) -> PositionSeries:
        series = position_series(moments)
        calls.append(len(moments))
        if len(calls) == 1:
            return series
        shifted = tuple(
            {
                planet: replace(position, longitude=(position.longitude - 20.0) % 360.0)
                if planet is Planet.MOON
                else position
                for planet, position in positions.items()
            }
            for positions in series.positions
        )
        return PositionSeries(series.source, series.kernel, shifted, series.extrapolated)

    monkeypatch.setattr(eph, "spk_ephemeris", lambda: None)
    monkeypatch.setattr(sky_mod, "position_series", lagging)
    calendar = lunation_calendar(datetime(2026, 4, 1, 18, tzinfo=UTC), 1)
    assert len(calls) == 1 + sky_mod.LUNATION_REFINEMENTS
    assert calendar.lunations == ()


def test_calendar_reports_the_less_precise_refinement_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []

    def mixed(moments: Sequence[datetime]) -> PositionSeries:
        series = position_series(moments)
        calls.append(len(moments))
        source = EphemerisSource.JPL_SPK if len(calls) == 1 else EphemerisSource.APPROXIMATE
        extrapolated = ("chiron",) if len(calls) == 1 else ("pluto", "chiron")
        kernel = "scan.bsp" if len(calls) == 1 else ""
        return PositionSeries(source, kernel, series.positions, extrapolated)

    monkeypatch.setattr(eph, "spk_ephemeris", lambda: None)
    monkeypatch.setattr(sky_mod, "position_series", mixed)
    calendar = lunation_calendar(datetime(2026, 4, 1, 12, tzinfo=UTC), 10)
    assert calendar.source is EphemerisSource.APPROXIMATE
    assert calendar.kernel == ""
    assert calendar.extrapolated == ("chiron", "pluto")
    assert len(calls) == 1 + sky_mod.LUNATION_REFINEMENTS
