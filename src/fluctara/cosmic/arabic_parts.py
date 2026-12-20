# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Arabic Parts
"""Arabic Parts (Lots) — derived chart points from angle/planet longitude sums.

A Lot is a sensitive ecliptic point computed as ``A + B - C`` (mod 360), where the
three terms are chart longitudes (an angle, a house cusp, or a planet). For the
two Hermetic lots — Fortune and Spirit — the second and third terms swap for a
nocturnal (night) chart, which is the classical "sect reversal"; the remaining
lots in common use keep a single formula.

DISCLAIMER: Like the rest of :mod:`fluctara.cosmic`, this is cultural/divinatory
tradition, not evidence-based science. The arithmetic is exact; the meaning is
not. Do not use for clinical or medical decisions.

Reference for the formulae: traditional Hellenistic practice (Lot of Fortune
``Asc + Moon - Sun`` by day, reversed by night), as catalogued in the CCW
standalone astrology engine.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fluctara.cosmic.astrology import Planet, ZodiacSign, _sign

if TYPE_CHECKING:
    from fluctara.cosmic.astrology import House, PlanetPosition

# key -> (display name, term A, term B, term C, reverse B/C at night)
# Each term is "asc", "desc", "cuspN" (a house cusp), or a Planet value.
_PARTS: dict[str, tuple[str, str, str, str, bool]] = {
    "fortune": ("Part of Fortune", "asc", "moon", "sun", True),
    "spirit": ("Part of Spirit", "asc", "sun", "moon", True),
    "love": ("Part of Love", "asc", "venus", "sun", False),
    "marriage": ("Part of Marriage", "asc", "desc", "venus", False),
    "death": ("Part of Death", "asc", "cusp8", "moon", False),
    "career": ("Part of Career", "asc", "saturn", "sun", False),
    "commerce": ("Part of Commerce", "asc", "mercury", "sun", False),
    "inheritance": ("Part of Inheritance", "asc", "moon", "saturn", False),
    "sickness": ("Part of Sickness", "asc", "mars", "saturn", False),
    "courage": ("Part of Courage", "asc", "mars", "sun", False),
}

# Short traditional attributions (cultural tradition, not claims of fact).
_MEANINGS: dict[str, str] = {
    "fortune": "body, vitality, material circumstance",
    "spirit": "mind, intention, vocation",
    "love": "affection, attraction, harmony",
    "marriage": "partnership, union",
    "death": "endings, transformation",
    "career": "work, standing, achievement",
    "commerce": "trade, exchange, negotiation",
    "inheritance": "legacy, inherited resource",
    "sickness": "affliction, depletion",
    "courage": "boldness, initiative, drive",
}

PART_KEYS: tuple[str, ...] = tuple(_PARTS)


@dataclass(frozen=True)
class ArabicPart:
    """A computed Lot, located on the ecliptic.

    Attributes
    ----------
    key : str
        Stable lookup key (e.g. ``"fortune"``).
    name : str
        Display name (e.g. ``"Part of Fortune"``).
    formula : str
        The term expression used, e.g. ``"asc + moon - sun"``.
    longitude : float
        Ecliptic longitude of the Lot, degrees in ``[0, 360)``.
    sign : ZodiacSign
        Zodiac sign the Lot falls in.
    degree_in_sign : float
        Degrees into ``sign`` in ``[0, 30)``.
    meaning : str
        Short traditional attribution.
    """

    key: str
    name: str
    formula: str
    longitude: float
    sign: ZodiacSign
    degree_in_sign: float
    meaning: str


def is_day_chart(ascendant: float, sun_longitude: float) -> bool:
    """Return ``True`` when the Sun is above the horizon (a diurnal chart).

    Measured from the Ascendant, ecliptic longitudes ``180°``–``360°`` ahead lie
    in houses 7–12 (above the horizon); the Sun there means a day chart.

    Parameters
    ----------
    ascendant : float
        Ascendant longitude in degrees.
    sun_longitude : float
        The Sun's ecliptic longitude in degrees.

    Returns
    -------
    bool
        Whether the Sun is above the horizon.
    """
    return ((sun_longitude - ascendant) % 360) > 180.0


def _house_cusp(houses: list[House], number: int) -> float:
    for house in houses:
        if house.number == number:
            return house.cusp
    raise KeyError(f"house {number} not present in chart")


def _resolve_term(
    term: str,
    ascendant: float,
    positions: dict[Planet, PlanetPosition],
    houses: list[House],
) -> float:
    """Resolve a formula term to an ecliptic longitude in degrees."""
    if term == "asc":
        return ascendant
    if term == "desc":
        return (ascendant + 180.0) % 360.0
    if term.startswith("cusp"):
        return _house_cusp(houses, int(term[4:]))
    return positions[Planet(term)].longitude


def compute_part(
    key: str,
    ascendant: float,
    positions: dict[Planet, PlanetPosition],
    houses: list[House],
    day_chart: bool,
) -> ArabicPart | None:
    """Compute a single Lot by ``key``.

    Returns ``None`` for an unknown ``key`` or when a required planet/house is
    absent from the chart (so a partial chart degrades gracefully rather than
    raising).
    """
    spec = _PARTS.get(key)
    if spec is None:
        return None
    name, term_a, term_b, term_c, reverse_at_night = spec
    try:
        a = _resolve_term(term_a, ascendant, positions, houses)
        b = _resolve_term(term_b, ascendant, positions, houses)
        c = _resolve_term(term_c, ascendant, positions, houses)
    except KeyError, ValueError:
        return None
    if reverse_at_night and not day_chart:
        b, c = c, b
        formula = f"{term_a} + {term_c} - {term_b}"
    else:
        formula = f"{term_a} + {term_b} - {term_c}"
    longitude = (a + b - c) % 360.0
    return ArabicPart(
        key=key,
        name=name,
        formula=formula,
        longitude=longitude,
        sign=_sign(longitude),
        degree_in_sign=longitude % 30.0,
        meaning=_MEANINGS[key],
    )


def compute_all_parts(
    ascendant: float,
    positions: dict[Planet, PlanetPosition],
    houses: list[House],
    day_chart: bool | None = None,
) -> list[ArabicPart]:
    """Compute every known Lot for a chart.

    When ``day_chart`` is ``None`` the sect is inferred from the Sun's position
    via :func:`is_day_chart` (falling back to a day chart if the Sun is absent).
    Lots whose terms are missing from the chart are skipped.
    """
    if day_chart is None:
        sun = positions.get(Planet.SUN)
        day_chart = is_day_chart(ascendant, sun.longitude) if sun is not None else True
    parts = []
    for key in _PARTS:
        part = compute_part(key, ascendant, positions, houses, day_chart)
        if part is not None:
            parts.append(part)
    return parts
