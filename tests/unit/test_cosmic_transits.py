# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Transits
"""Transits: aspects from moving planets to a fixed natal chart.

The subtle part is applying vs separating — decided by re-sampling the transiting
planet a few hours later. These tests inject a deterministic two-sample ephemeris
(via ``position_series``) so the orb maths, the applying/separating verdict, the
stationary (zero-speed) path and the missing-body guards are all exercised
exactly, then a real-ephemeris smoke test confirms end-to-end wiring.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import pytest

import fluctara.cosmic.transits as transits_mod
from fluctara.cosmic.astrology import (
    Planet,
    PlanetPosition,
    PositionSeries,
    ZodiacSign,
    all_positions,
)
from fluctara.cosmic.ephemeris import EphemerisSource
from fluctara.cosmic.transits import Transit, _separation, compute_transits

_BASE = datetime(2026, 6, 30, 12, 0, tzinfo=UTC)


def _pos(planet: Planet, longitude: float, speed: float = 1.0) -> PlanetPosition:
    return PlanetPosition(
        planet=planet,
        longitude=longitude,
        sign=ZodiacSign.ARIES,
        degree_in_sign=longitude % 30.0,
        retrograde=speed < 0,
        speed=speed,
    )


def test_separation_wraps_around_zero() -> None:
    assert _separation(10.0, 350.0) == pytest.approx(20.0)
    assert _separation(10.0, 200.0) == pytest.approx(170.0)
    assert _separation(0.0, 0.0) == 0.0
    assert _separation(0.0, 180.0) == pytest.approx(180.0)


def _install_ephemeris(
    monkeypatch: pytest.MonkeyPatch,
    now: dict[Planet, PlanetPosition],
    later: dict[Planet, PlanetPosition],
) -> None:
    def fake(moments: Sequence[datetime]) -> PositionSeries:
        assert list(moments) == [_BASE, _BASE + timedelta(hours=6)]
        return PositionSeries(EphemerisSource.APPROXIMATE, "", (now, later))

    monkeypatch.setattr(transits_mod, "position_series", fake)


def test_applying_transit_detected(monkeypatch: pytest.MonkeyPatch) -> None:
    # Sun at 119° trine (120°) to a natal planet at 0° → orb 1°; six hours later
    # the orb tightens to 0.5° → applying.
    natal = {Planet.MARS: _pos(Planet.MARS, 0.0)}
    _install_ephemeris(
        monkeypatch,
        now={Planet.SUN: _pos(Planet.SUN, 119.0, speed=1.0)},
        later={Planet.SUN: _pos(Planet.SUN, 119.5, speed=1.0)},
    )
    result = compute_transits(natal, _BASE)
    trine = next(t for t in result if t.aspect_type == "trine")
    assert trine.transiting_planet == Planet.SUN
    assert trine.natal_planet == Planet.MARS
    assert trine.orb == pytest.approx(1.0)
    assert trine.applying is True
    assert trine.days_to_exact == pytest.approx(1.0)  # orb 1° / 1°/day
    assert trine.strength == pytest.approx(1.0 - 1.0 / 8.0, abs=1e-3)


def test_separating_transit_detected(monkeypatch: pytest.MonkeyPatch) -> None:
    natal = {Planet.MARS: _pos(Planet.MARS, 0.0)}
    _install_ephemeris(
        monkeypatch,
        now={Planet.SUN: _pos(Planet.SUN, 119.0, speed=1.0)},
        later={Planet.SUN: _pos(Planet.SUN, 118.0, speed=1.0)},  # orb widens to 2°
    )
    trine = next(t for t in compute_transits(natal, _BASE) if t.aspect_type == "trine")
    assert trine.applying is False


def test_no_aspect_outside_orb(monkeypatch: pytest.MonkeyPatch) -> None:
    # Sun at 45° to a natal planet at 0° is 15° from any aspect → nothing.
    natal = {Planet.MARS: _pos(Planet.MARS, 0.0)}
    _install_ephemeris(
        monkeypatch,
        now={Planet.SUN: _pos(Planet.SUN, 45.0)},
        later={Planet.SUN: _pos(Planet.SUN, 45.1)},
    )
    assert compute_transits(natal, _BASE) == []


def test_stationary_planet_zero_days_to_exact(monkeypatch: pytest.MonkeyPatch) -> None:
    natal = {Planet.MARS: _pos(Planet.MARS, 0.0)}
    _install_ephemeris(
        monkeypatch,
        now={Planet.SUN: _pos(Planet.SUN, 2.0, speed=0.0)},  # conjunction within 8°
        later={Planet.SUN: _pos(Planet.SUN, 2.0, speed=0.0)},
    )
    conj = next(t for t in compute_transits(natal, _BASE) if t.aspect_type == "conjunction")
    assert conj.days_to_exact == 0.0


def test_missing_transiting_body_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    # `now` has no transiting bodies at all → no transits, no error.
    natal = {Planet.MARS: _pos(Planet.MARS, 0.0)}
    _install_ephemeris(monkeypatch, now={}, later={})
    assert compute_transits(natal, _BASE) == []


def test_missing_later_sample_defaults_to_separating(monkeypatch: pytest.MonkeyPatch) -> None:
    # Body present now but absent in the later sample → applying stays False.
    natal = {Planet.MARS: _pos(Planet.MARS, 0.0)}
    _install_ephemeris(
        monkeypatch,
        now={Planet.SUN: _pos(Planet.SUN, 0.0)},  # exact conjunction
        later={},
    )
    conj = next(t for t in compute_transits(natal, _BASE) if t.aspect_type == "conjunction")
    assert conj.applying is False


def test_orb_factor_widens_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    # Square orb is 7°; at 9° off it needs orb_factor > ~1.29 to register.
    natal = {Planet.MARS: _pos(Planet.MARS, 0.0)}
    _install_ephemeris(
        monkeypatch,
        now={Planet.SUN: _pos(Planet.SUN, 99.0)},  # 9° past square (90°)
        later={Planet.SUN: _pos(Planet.SUN, 98.0)},
    )
    assert compute_transits(natal, _BASE, orb_factor=1.0) == []
    widened = compute_transits(natal, _BASE, orb_factor=1.5)
    assert any(t.aspect_type == "square" for t in widened)


def test_real_ephemeris_smoke() -> None:
    natal = all_positions(datetime(1990, 5, 15, 14, 30, tzinfo=UTC))
    result = compute_transits(natal, datetime(2026, 6, 30, 12, 0, tzinfo=UTC))
    assert result  # the moving Sun/Moon always aspect something natal
    assert all(isinstance(t, Transit) for t in result)
    assert all(0.0 <= t.orb <= 8.0 for t in result)
    assert all(0.0 <= t.strength <= 1.0 for t in result)
    assert all(t.transiting_planet in transits_mod.TRANSITING for t in result)
