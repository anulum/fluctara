# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic CGP
"""Unit tests for the base CGP calculation functions (calculate_cgp,
calculate_temporal_cgp, interpret_transits).

Relocated from the dissolved test_final_gaps.py bucket, which was the only test
exercising these base cosmic/cgp.py functions directly — the realtime wrapper and
the /api/v1/cgp routes call them indirectly, but a sysmon import-order artifact
(cgp is imported at app construction, before per-test tracing) leaves the bodies
unattributed there. The imports stay inside each test so the module loads within
the traced test body.
"""

from __future__ import annotations

import math
import subprocess
import sys
from datetime import datetime

import pytest


def test_cgp_score() -> None:
    from fluctara.cosmic.cgp import calculate_cgp

    score = calculate_cgp(datetime(2024, 6, 15, 12, 0))
    assert score.total is not None
    assert score.dominant_planet is not None
    assert score.dominant_element in ("fire", "water", "air", "earth", "unassigned")


def test_cgp_temporal() -> None:
    from fluctara.cosmic.cgp import calculate_temporal_cgp

    scores = calculate_temporal_cgp(datetime(2024, 6, 15), hours=6, step_hours=2)
    assert len(scores) == 3


def test_cgp_transits() -> None:
    from fluctara.cosmic.cgp import interpret_transits

    transits = interpret_transits(datetime(2024, 6, 15, 12, 0))
    assert isinstance(transits, list)
    if transits:
        assert transits[0].recommended_protocol is not None


def test_planetary_frequency_transposes_into_the_audible_band(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import fluctara.cosmic.cgp as cgp

    periods = [
        1e-9,
        0.001,
        1.0,
        27.321661,
        87.969,
        224.701,
        365.256,
        686.98,
        4332.589,
        10759.22,
        1e12,
    ]
    engine = [cgp.planetary_frequency_hz(period) for period in periods]
    monkeypatch.setattr(cgp, "engine_function", lambda _name: None)
    python = [cgp.planetary_frequency_hz(period) for period in periods]
    assert python == engine
    assert all(cgp.AUDIBLE_FLOOR_HZ <= freq <= cgp.AUDIBLE_CEILING_HZ for freq in python)
    assert abs(cgp.planetary_frequency_hz(365.256) - 136.10) < 0.01
    assert abs(cgp.planetary_frequency_hz(87.969) - 141.27) < 0.01


def test_planetary_frequency_refuses_periods_that_never_settle() -> None:
    from fluctara.cosmic.cgp import planetary_frequency_hz

    for period in (0.0, -1.0, math.inf, math.nan, 1e305):
        with pytest.raises(ValueError, match="positive finite"):
            planetary_frequency_hz(period)


@pytest.mark.parametrize(
    "period_hex",
    ["0x0.0000000000001p-1022", "0x0.0000308b91419p-1022"],
)
def test_planetary_frequency_refuses_reciprocal_overflow(period_hex: str) -> None:
    """An overflowing reciprocal is refused within a bounded public-library process.

    Parameters
    ----------
    period_hex:
        Either the smallest positive f64 period or the neighbor below the accepted domain.
    """
    script = (
        "import sys\n"
        "from fluctara.cosmic.cgp import planetary_frequency_hz\n"
        "try:\n"
        "    planetary_frequency_hz(float.fromhex(sys.argv[1]))\n"
        "except ValueError:\n"
        "    print('refused')\n"
        "else:\n"
        "    raise AssertionError('overflowing reciprocal was accepted')\n"
    )
    completed = subprocess.run(
        [sys.executable, "-B", "-c", script, period_hex],
        capture_output=True,
        text=True,
        timeout=300,
        check=True,
    )
    assert completed.stdout.strip() == "refused"
    from fluctara.cosmic.cgp import planetary_frequency_hz

    with pytest.raises(ValueError, match="finite"):
        planetary_frequency_hz(float.fromhex(period_hex))


@pytest.mark.parametrize(
    ("period_hex", "frequency_hex"),
    [
        ("0x0.0000308b9141ap-1022", "0x1.ffffffffdc800p+8"),
        ("0x1.845c8a0ce5128p+1007", "0x1.0000000000000p+7"),
        ("0x1.f11a4a4df2035p-24", "0x1.9000000000000p+6"),
        ("0x1.8daea1d7f4cf7p-27", "0x1.f400000000000p+9"),
    ],
)
def test_planetary_frequency_preserves_valid_boundaries(
    period_hex: str, frequency_hex: str
) -> None:
    """Accepted period extremes and audible endpoints retain their baseline f64 bits.

    Parameters
    ----------
    period_hex:
        Exact baseline period in days, including a valid subnormal value.
    frequency_hex:
        Independently captured original native/reference output in hertz.
    """
    from fluctara.cosmic.cgp import planetary_frequency_hz

    assert planetary_frequency_hz(float.fromhex(period_hex)).hex() == frequency_hex


def test_ecliptic_longitude_is_the_chart_position() -> None:
    from datetime import UTC

    from fluctara.cosmic.astrology import Planet, all_positions
    from fluctara.cosmic.cgp import ecliptic_longitude

    moment = datetime(2026, 3, 21, 12, 0, tzinfo=UTC)
    positions = all_positions(moment)
    jd = 2461121.0
    for planet in (Planet.SUN, Planet.MERCURY, Planet.MOON):
        longitude = ecliptic_longitude(planet.value, jd)
        assert longitude is not None
        assert abs(longitude - positions[planet].longitude) < 1e-9
    assert ecliptic_longitude("earth", jd) is None
    assert ecliptic_longitude("vulcan", jd) is None


def test_every_body_has_the_element_of_its_domicile() -> None:
    from fluctara.cosmic.cgp import _PLANET_ELEMENT

    assert _PLANET_ELEMENT["mercury"] == "air"
    assert _PLANET_ELEMENT["venus"] == "earth"
    assert _PLANET_ELEMENT["uranus"] == "air"
    assert _PLANET_ELEMENT["neptune"] == "water"
    assert _PLANET_ELEMENT["pluto"] == "water"
    assert _PLANET_ELEMENT["north_node"] == "unassigned"
    assert _PLANET_ELEMENT["chiron"] == "unassigned"


def test_a_sky_without_aspects_names_the_sun(monkeypatch: pytest.MonkeyPatch) -> None:
    import fluctara.cosmic.cgp as cgp
    from fluctara.cosmic.astrology import Planet, PlanetPosition, ZodiacSign

    spread = {
        planet: PlanetPosition(planet, 13.0 + 29.0 * index, ZodiacSign.ARIES, 13.0, False, 1.0)
        for index, planet in enumerate(list(Planet)[:2])
    }
    monkeypatch.setattr(cgp, "all_positions", lambda _moment: spread)
    score = cgp.calculate_cgp(datetime(2024, 6, 15, 12, 0))
    assert (score.total, score.dominant_planet, score.dominant_element) == (0.0, "sun", "fire")
    assert cgp.interpret_transits(datetime(2024, 6, 15, 12, 0)) == []


def test_both_paths_score_the_same_sky(monkeypatch: pytest.MonkeyPatch) -> None:
    import fluctara.cosmic.cgp as cgp

    moment = datetime(2024, 6, 15, 12, 0)
    calls: list[str] = []

    def fake_engine(name: str) -> object:
        calls.append(name)
        if name == "py_planetary_frequency_hz":
            return lambda period: 1.0 / (period * 86400.0)
        return cgp.angular_separation

    monkeypatch.setattr(cgp, "engine_function", fake_engine)
    with_engine = (cgp.calculate_cgp(moment), cgp.interpret_transits(moment))
    assert cgp.planetary_frequency_hz(2.0) == 1.0 / (2.0 * 86400.0)
    assert calls == ["py_cgp_angular_separation"] * 2 + ["py_planetary_frequency_hz"]
    monkeypatch.setattr(cgp, "engine_function", lambda _name: None)
    without = (cgp.calculate_cgp(moment), cgp.interpret_transits(moment))
    assert with_engine == without
    assert cgp.angular_separation(350.0, 10.0) == 20.0
    assert cgp.angular_separation(0.0, 180.0) == 180.0
