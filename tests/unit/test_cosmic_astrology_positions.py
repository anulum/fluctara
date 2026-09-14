# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Astrology Positions
"""Chart positions, applying aspects, provenance and fixed stars on top of the ephemeris.

The ephemeris itself is verified in ``test_cosmic_ephemeris.py``; these tests pin how the chart
layer reads it: the position mapping and its recorded source, the applying/separating rule from
real speeds, aspects derived from the positions a chart shows, and fixed stars precessed to the
chart's equinox.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta, timezone

import pytest

import fluctara.cosmic.astrology as astro
from fluctara.cosmic.astrology import (
    AstrologyCalculator,
    Planet,
    ZodiacSign,
    aspect_is_applying,
    position_series,
)
from fluctara.cosmic.ephemeris import BodyState, EphemerisSeries, EphemerisSource, body_states
from fluctara.cosmic.realtime import CelestialBody

_MOMENT = datetime(2026, 3, 21, 12, tzinfo=UTC)


def _series(states: dict[str, BodyState], source: EphemerisSource) -> EphemerisSeries:
    full = {planet.value: BodyState(0.0, 1.0) for planet in Planet} | states
    return EphemerisSeries(source, "de421.bsp", (full,), ("chiron",))


def test_position_series_maps_states_and_provenance(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Sequence[datetime]] = []

    def fake(moments: Sequence[datetime]) -> EphemerisSeries:
        seen.append(moments)
        return _series({"mars": BodyState(95.5, -0.2)}, EphemerisSource.JPL_SPK)

    monkeypatch.setattr(astro, "body_states", fake)
    series = position_series([_MOMENT])
    mars = series.positions[0][Planet.MARS]
    assert seen == [[_MOMENT]]
    assert (series.source, series.kernel, series.extrapolated) == (
        EphemerisSource.JPL_SPK,
        "de421.bsp",
        ("chiron",),
    )
    assert mars.sign is ZodiacSign.CANCER
    assert mars.degree_in_sign == pytest.approx(5.5)
    assert mars.retrograde is True
    assert mars.speed == -0.2
    assert set(series.positions[0]) == set(Planet)


def test_all_positions_is_the_first_sample() -> None:
    expected = body_states([_MOMENT]).states[0]
    positions = astro.all_positions(_MOMENT)
    assert {planet.value: position.longitude for planet, position in positions.items()} == {
        body: state.longitude for body, state in expected.items()
    }


def test_julian_day_reads_offsets_and_naive_utc() -> None:
    plus_two = timezone(timedelta(hours=2))
    local = datetime(2026, 3, 21, 14, tzinfo=plus_two)
    assert astro._julian_day(local) == astro._julian_day(datetime(2026, 3, 21, 12))
    assert astro._days_j2000(datetime(2000, 1, 1, 12)) == 0.0


def test_every_realtime_body_is_a_chart_planet() -> None:
    assert {body.value for body in CelestialBody} <= {planet.value for planet in Planet}


@pytest.mark.parametrize(
    ("first", "second", "angle", "applying"),
    [
        # Faster body behind the slower one, closing a conjunction.
        ((10.0, 1.0), (15.0, 0.1), 0.0, True),
        # Same bodies after the pass: separating.
        ((20.0, 1.0), (15.0, 0.1), 0.0, False),
        # Retrograde body backing into a square from outside the orb.
        ((105.0, -0.5), (10.0, 0.0), 90.0, True),
        # Across 0°/360°: 355° and 3° are 8° apart and closing.
        ((355.0, 1.0), (3.0, 0.0), 0.0, True),
        # Opposition across the ±180° wrap, separation growing toward 180°.
        ((178.0, 0.0), (359.0, -1.0), 180.0, True),
        # Exact aspect and equal speeds are not applying.
        ((0.0, 1.0), (120.0, 0.2), 120.0, False),
        ((0.0, 0.5), (118.0, 0.5), 120.0, False),
    ],
)
def test_aspect_is_applying_from_real_motion(
    first: tuple[float, float], second: tuple[float, float], angle: float, applying: bool
) -> None:
    assert aspect_is_applying(first[0], first[1], second[0], second[1], angle) is applying


def test_detect_aspects_uses_real_motion() -> None:
    def position(planet: Planet, longitude: float, speed: float) -> astro.PlanetPosition:
        return astro.PlanetPosition(
            planet, longitude, astro._sign(longitude), longitude % 30, speed < 0, speed
        )

    closing = {
        Planet.MARS: position(Planet.MARS, 10.0, 0.7),
        Planet.SATURN: position(Planet.SATURN, 14.0, 0.03),
    }
    (conjunction,) = astro.detect_aspects(closing)
    assert conjunction.applying is True
    # The old rule compared speeds only and called this separating pass applying too.
    passing = {**closing, Planet.MARS: position(Planet.MARS, 18.0, 0.7)}
    (conjunction,) = astro.detect_aspects(passing)
    assert conjunction.applying is False


@pytest.mark.parametrize("house_system", ["whole_sign", "equal", "placidus"])
def test_chart_records_source_and_derives_aspects(
    monkeypatch: pytest.MonkeyPatch, house_system: str
) -> None:
    states = {"sun": BodyState(0.0, 1.0), "moon": BodyState(120.5, 13.0)}
    monkeypatch.setattr(astro, "body_states", lambda _: _series(states, EphemerisSource.JPL_SPK))
    calculator = AstrologyCalculator()
    chart = calculator.calculate_chart(_MOMENT, 46.95, 7.45, house_system=house_system)
    assert chart.ephemeris_source is EphemerisSource.JPL_SPK
    assert chart.ephemeris_kernel == "de421.bsp"
    assert chart.ephemeris_extrapolated == ("chiron",)
    assert chart.aspects == astro.detect_aspects(chart.positions)
    assert len(chart.houses) == 12
    payload = calculator.chart_to_dict(chart)
    assert payload["ephemeris"] == {
        "source": "jpl_spk",
        "kernel": "de421.bsp",
        "extrapolated_bodies": ["chiron"],
    }


def test_fixed_stars_are_precessed_to_the_chart_moment() -> None:
    calculator = AstrologyCalculator()
    # Regulus: 149.829° of the J2000 equinox; 26.2 years of 50.29″ precession later it sits at
    # 150.195° (Skyfield's apparent place from DE421 on 2026-01-01 is 150.196°).
    at_2026 = {Planet.SUN: astro.PlanetPosition(Planet.SUN, 150.19, ZodiacSign.LEO, 0.19, False, 1)}
    (hit,) = calculator.fixed_star_conjunctions(at_2026, _MOMENT, orb=0.05)
    assert hit["star"] == "Regulus"
    assert hit["longitude"] == pytest.approx(150.195, abs=0.002)
    j2000 = datetime(2000, 1, 1, 12, tzinfo=UTC)
    assert calculator.fixed_star_conjunctions(at_2026, j2000, orb=0.05) == []


def test_current_positions_use_an_aware_utc_moment(monkeypatch: pytest.MonkeyPatch) -> None:
    moments: list[datetime] = []

    def fake(dt: datetime) -> dict[Planet, astro.PlanetPosition]:
        moments.append(dt)
        return {Planet.SUN: astro.PlanetPosition(Planet.SUN, 1.0, ZodiacSign.ARIES, 1.0, False, 1)}

    monkeypatch.setattr(astro, "all_positions", fake)
    assert AstrologyCalculator().current_positions()["sun"]["sign"] == "aries"
    assert moments[0].utcoffset() == timedelta(0)


def test_ascendant_prefers_engine_only_with_a_julian_day(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[float, float, float]] = []

    def fake_ascendant(jd: float, lon: float, lat: float) -> float:
        calls.append((jd, lon, lat))
        return 42.0

    monkeypatch.setattr(astro, "engine_function", lambda name: fake_ascendant)
    assert astro._ascendant(3.0, 47.0, 2461120.0, 8.0) == 42.0
    assert calls == [(2461120.0, 8.0, 47.0)]
    python_path = astro._ascendant(3.0, 47.0, 0.0, 8.0)
    monkeypatch.setattr(astro, "engine_function", lambda name: None)
    assert astro._ascendant(3.0, 47.0, 2461120.0, 8.0) == python_path
