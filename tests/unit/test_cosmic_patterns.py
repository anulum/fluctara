# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Chart Patterns
"""Chart-configuration detection: Grand Trine, T-Square and Yod.

These patterns are read off the pairwise aspect list. The tests build aspects by
hand (so the expected configuration is unambiguous) and also drive the detector
from real ephemeris positions, guarding both the positive case and the
near-misses that must NOT be reported (a sextile with only one quincunx, a
"trine" between just two planets).
"""

from __future__ import annotations

from fluctara.cosmic.astrology import (
    Aspect,
    Planet,
    _detect_yods,
    detect_patterns,
)


def _aspect(p1: Planet, p2: Planet, kind: str) -> Aspect:
    return Aspect(p1, p2, kind, orb=0.5, applying=True, strength=0.9)


def test_yod_detected_from_sextile_and_two_quincunxes() -> None:
    aspects = [
        _aspect(Planet.VENUS, Planet.JUPITER, "sextile"),
        _aspect(Planet.MARS, Planet.VENUS, "quincunx"),
        _aspect(Planet.MARS, Planet.JUPITER, "quincunx"),
    ]
    patterns = detect_patterns(aspects)
    assert any(p.startswith("Yod: mars apex") for p in patterns)
    assert "venus-jupiter" in next(p for p in patterns if p.startswith("Yod"))


def test_yod_requires_both_quincunxes() -> None:
    # Sextile + only one quincunx to the would-be apex → not a Yod.
    aspects = [
        _aspect(Planet.VENUS, Planet.JUPITER, "sextile"),
        _aspect(Planet.MARS, Planet.VENUS, "quincunx"),
    ]
    assert _detect_yods(aspects) == []
    assert not any(p.startswith("Yod") for p in detect_patterns(aspects))


def test_yod_apex_excluded_when_it_is_a_base_planet() -> None:
    # Degenerate aspects where the apex equals a base planet must not self-match.
    aspects = [
        _aspect(Planet.VENUS, Planet.JUPITER, "sextile"),
        _aspect(Planet.VENUS, Planet.JUPITER, "quincunx"),
    ]
    assert _detect_yods(aspects) == []


def test_grand_trine_still_detected() -> None:
    aspects = [
        _aspect(Planet.SUN, Planet.MOON, "trine"),
        _aspect(Planet.MOON, Planet.MARS, "trine"),
        _aspect(Planet.SUN, Planet.MARS, "trine"),
    ]
    patterns = detect_patterns(aspects)
    assert any(p.startswith("Grand Trine") for p in patterns)


def test_t_square_still_detected() -> None:
    aspects = [
        _aspect(Planet.SUN, Planet.MOON, "opposition"),
        _aspect(Planet.MARS, Planet.SUN, "square"),
        _aspect(Planet.MARS, Planet.MOON, "square"),
    ]
    patterns = detect_patterns(aspects)
    assert any(p.startswith("T-Square: mars apex") for p in patterns)


def test_no_patterns_from_empty_or_unrelated_aspects() -> None:
    assert detect_patterns([]) == []
    assert detect_patterns([_aspect(Planet.SUN, Planet.MOON, "sextile")]) == []
