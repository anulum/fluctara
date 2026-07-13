# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Arabic Parts
"""Arabic Parts (Lots): the ``A + B - C`` arithmetic and the day/night sect rule.

The classical correctness hinge is sect: the Lot of Fortune is ``Asc + Moon -
Sun`` by day and the reverse by night, so the same chart yields two different
points depending on whether the Sun is above the horizon. These tests pin that
reversal exactly, the angle/cusp/planet term resolution, and the graceful
degradation when a chart is missing a planet or house.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from fluctara.cosmic.arabic_parts import (
    PART_KEYS,
    ArabicPart,
    compute_all_parts,
    compute_part,
    is_day_chart,
)
from fluctara.cosmic.astrology import AstrologyCalculator, House, Planet, PlanetPosition, ZodiacSign


def _pos(planet: Planet, longitude: float) -> PlanetPosition:
    return PlanetPosition(
        planet=planet,
        longitude=longitude,
        sign=ZodiacSign.ARIES,
        degree_in_sign=longitude % 30.0,
        retrograde=False,
        speed=1.0,
    )


def _full_house_ring(ascendant: float) -> list[House]:
    return [House(i + 1, (ascendant + i * 30.0) % 360.0, ZodiacSign.ARIES) for i in range(12)]


def test_is_day_chart_above_and_below_horizon() -> None:
    # Sun 200° ahead of the Ascendant → houses 7-12 → above horizon → day.
    assert is_day_chart(ascendant=0.0, sun_longitude=200.0) is True
    # Sun 90° ahead → houses 1-6 → below horizon → night.
    assert is_day_chart(ascendant=0.0, sun_longitude=90.0) is False


def test_fortune_reverses_between_day_and_night() -> None:
    asc = 100.0
    positions = {Planet.SUN: _pos(Planet.SUN, 10.0), Planet.MOON: _pos(Planet.MOON, 40.0)}
    houses = _full_house_ring(asc)

    day = compute_part("fortune", asc, positions, houses, day_chart=True)
    night = compute_part("fortune", asc, positions, houses, day_chart=False)
    assert day is not None and night is not None
    # Day: asc + moon - sun = 100 + 40 - 10 = 130
    assert day.longitude == pytest.approx(130.0)
    assert day.formula == "asc + moon - sun"
    # Night: asc + sun - moon = 100 + 10 - 40 = 70
    assert night.longitude == pytest.approx(70.0)
    assert night.formula == "asc + sun - moon"


def test_non_hermetic_lot_does_not_reverse() -> None:
    asc = 100.0
    positions = {Planet.SUN: _pos(Planet.SUN, 10.0), Planet.VENUS: _pos(Planet.VENUS, 40.0)}
    houses = _full_house_ring(asc)
    day = compute_part("love", asc, positions, houses, day_chart=True)
    night = compute_part("love", asc, positions, houses, day_chart=False)
    assert day is not None and night is not None
    assert day.longitude == night.longitude == pytest.approx(130.0)  # asc + venus - sun
    assert day.formula == "asc + venus - sun"


def test_part_resolves_descendant_and_house_cusp() -> None:
    asc = 0.0
    houses = _full_house_ring(asc)
    positions = {
        Planet.VENUS: _pos(Planet.VENUS, 50.0),
        Planet.MOON: _pos(Planet.MOON, 80.0),
        Planet.MARS: _pos(Planet.MARS, 20.0),
        Planet.SATURN: _pos(Planet.SATURN, 300.0),
    }
    # Marriage = asc + desc - venus = 0 + 180 - 50 = 130
    marriage = compute_part("marriage", asc, positions, houses, day_chart=True)
    assert marriage is not None
    assert marriage.longitude == pytest.approx(130.0)
    # Death = asc + cusp8 - moon; cusp8 = (0 + 7*30) = 210 → 0 + 210 - 80 = 130
    death = compute_part("death", asc, positions, houses, day_chart=True)
    assert death is not None
    assert death.longitude == pytest.approx(130.0)


def test_unknown_key_returns_none() -> None:
    assert compute_part("not_a_lot", 0.0, {}, _full_house_ring(0.0), day_chart=True) is None


def test_missing_planet_degrades_to_none() -> None:
    # Love needs Venus; absent → None rather than KeyError.
    positions = {Planet.SUN: _pos(Planet.SUN, 10.0)}
    assert compute_part("love", 0.0, positions, _full_house_ring(0.0), day_chart=True) is None


def test_missing_house_cusp_degrades_to_none() -> None:
    # Death needs the 8th cusp; a ring without house 8 → None.
    houses = [h for h in _full_house_ring(0.0) if h.number != 8]
    positions = {Planet.MOON: _pos(Planet.MOON, 80.0)}
    assert compute_part("death", 0.0, positions, houses, day_chart=True) is None


def test_compute_all_parts_infers_sect_from_sun() -> None:
    asc = 0.0
    houses = _full_house_ring(asc)
    # Sun below horizon (90° ahead) → night chart inferred.
    positions = {
        Planet.SUN: _pos(Planet.SUN, 90.0),
        Planet.MOON: _pos(Planet.MOON, 40.0),
        Planet.VENUS: _pos(Planet.VENUS, 50.0),
        Planet.MERCURY: _pos(Planet.MERCURY, 60.0),
        Planet.MARS: _pos(Planet.MARS, 20.0),
        Planet.SATURN: _pos(Planet.SATURN, 300.0),
    }
    parts = compute_all_parts(asc, positions, houses, day_chart=None)
    fortune = next(p for p in parts if p.key == "fortune")
    # Night sect → asc + sun - moon = 0 + 90 - 40 = 50
    assert fortune.longitude == pytest.approx(50.0)


def test_compute_all_parts_skips_missing_and_defaults_day_without_sun() -> None:
    # No Sun → defaults to a day chart; only lots whose terms are all present appear.
    asc = 0.0
    houses = _full_house_ring(asc)
    positions = {Planet.MOON: _pos(Planet.MOON, 40.0)}
    parts = compute_all_parts(asc, positions, houses, day_chart=None)
    # Only "death" (asc + cusp8 - moon) needs nothing beyond the Moon and a cusp.
    assert {p.key for p in parts} == {"death"}


def test_compute_all_parts_honours_explicit_sect() -> None:
    asc = 0.0
    houses = _full_house_ring(asc)
    positions = {Planet.SUN: _pos(Planet.SUN, 90.0), Planet.MOON: _pos(Planet.MOON, 40.0)}
    # Explicit day_chart skips Sun-based inference; Fortune stays in day form.
    parts = compute_all_parts(asc, positions, houses, day_chart=True)
    fortune = next(p for p in parts if p.key == "fortune")
    assert fortune.formula == "asc + moon - sun"
    assert fortune.longitude == pytest.approx((0.0 + 40.0 - 90.0) % 360.0)


def test_real_chart_produces_all_ten_parts() -> None:
    chart = AstrologyCalculator().calculate_chart(
        datetime(1990, 5, 15, 14, 30, tzinfo=UTC), lat=47.0, lon=8.0
    )
    parts = compute_all_parts(chart.ascendant, chart.positions, chart.houses)
    assert len(parts) == len(PART_KEYS) == 10
    assert all(isinstance(p, ArabicPart) for p in parts)
    assert all(0.0 <= p.longitude < 360.0 for p in parts)
    assert all(0.0 <= p.degree_in_sign < 30.0 for p in parts)


def test_chart_to_dict_embeds_arabic_parts() -> None:
    engine = AstrologyCalculator()
    chart = engine.calculate_chart(datetime(1990, 5, 15, 14, 30, tzinfo=UTC), lat=47.0, lon=8.0)
    payload = engine.chart_to_dict(chart)
    assert "arabic_parts" in payload
    assert len(payload["arabic_parts"]) == 10
    fortune = next(p for p in payload["arabic_parts"] if p["key"] == "fortune")
    assert set(fortune) == {"key", "name", "formula", "longitude", "sign", "degree", "meaning"}
    assert fortune["name"] == "Part of Fortune"
