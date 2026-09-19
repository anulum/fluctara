# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Learn Readings
"""Traditional readings of a placement or an aspect, composed from the library's entries.

The compilation's generator glued keywords into a template and fell back to filler such as
"blends mars's energy with leo's qualities". These readings use the same entries and the
compilation's hand-written blends, skip the filler, add the dignity the chart assigns, and match
aspect pairs in either order. Every reading is cultural tradition.
"""

from __future__ import annotations

from dataclasses import dataclass

from fluctara.cosmic.astrology import ASPECT_DEFS, Planet, ZodiacSign, dignity
from fluctara.learn.aspects import ASPECT_ENTRIES
from fluctara.learn.entries import Entry
from fluctara.learn.houses import HOUSE_ENTRIES
from fluctara.learn.planets import PLANET_ENTRIES
from fluctara.learn.signs import SIGN_ENTRIES
from fluctara.learn.zodiac import PLANET_NAMES, SIGN_NAMES, Element, element, modality

READING_NOTE = "A reading reports tradition; it is not a description of a person."

_PLANETS: dict[str, Entry] = {entry.key: entry for entry in PLANET_ENTRIES}
_SIGNS: dict[str, Entry] = {entry.key: entry for entry in SIGN_ENTRIES}
_HOUSES: dict[str, Entry] = {entry.key: entry for entry in HOUSE_ENTRIES}
_ASPECTS: dict[str, Entry] = {entry.key: entry for entry in ASPECT_ENTRIES}

_ARTICLES: dict[Element, str] = {
    Element.FIRE: "a",
    Element.EARTH: "an",
    Element.AIR: "an",
    Element.WATER: "a",
}

READABLE_BODIES: tuple[Planet, ...] = tuple(Planet(key) for key in _PLANETS)
READABLE_ASPECTS: tuple[str, ...] = tuple(_ASPECTS)

_BLENDS: dict[tuple[Planet, ZodiacSign], str] = {
    (Planet.SUN, ZodiacSign.ARIES): "expresses their core self through bold action and initiative",
    (Planet.SUN, ZodiacSign.TAURUS): (
        "finds their identity in stability, sensuality and building lasting value"
    ),
    (Planet.SUN, ZodiacSign.GEMINI): "shines through communication, learning and connecting ideas",
    (Planet.MOON, ZodiacSign.CANCER): (
        "feels deeply at home nurturing others and creating emotional security"
    ),
    (Planet.MOON, ZodiacSign.CAPRICORN): (
        "processes emotions through achievement and practical action"
    ),
    (Planet.MERCURY, ZodiacSign.VIRGO): "thinks with precision, analysis and attention to detail",
    (Planet.VENUS, ZodiacSign.LIBRA): (
        "loves harmoniously, values beauty and seeks balanced partnerships"
    ),
    (Planet.MARS, ZodiacSign.ARIES): "acts with direct, courageous, pioneering energy",
}

_PAIRS: dict[tuple[frozenset[Planet], str], str] = {
    (frozenset({Planet.SUN, Planet.MOON}), "conjunction"): (
        "Conscious will and emotional needs are read as unified: wants and needs aligned, a "
        "sense of inner consistency."
    ),
    (frozenset({Planet.SUN, Planet.MOON}), "opposition"): (
        "Conscious self and emotional needs are read as pulling in different directions, "
        "bringing awareness but also tension between what one wants and what one feels."
    ),
    (frozenset({Planet.VENUS, Planet.MARS}), "conjunction"): (
        "The love nature and the desire nature are read as merged, giving passionate, direct "
        "expression of both affection and desire."
    ),
    (frozenset({Planet.MERCURY, Planet.JUPITER}), "trine"): (
        "Thinking is read as expanding naturally to embrace big ideas, with communication that "
        "flows easily and optimistically."
    ),
}


@dataclass(frozen=True, slots=True)
class Reading:
    """A composed traditional reading and the entries it draws on."""

    title: str
    paragraphs: tuple[str, ...]
    related: tuple[str, ...]


def _themes(entry: Entry, count: int) -> str:
    """The first ``count`` (at least two) keywords of an entry, lower-case, joined for prose."""
    words = [word.lower() for word in entry.keywords[:count]]
    return ", ".join(words[:-1]) + f" and {words[-1]}"


def read_placement(planet: Planet, sign: ZodiacSign, house: int | None = None) -> Reading:
    """Traditional reading of ``planet`` in ``sign``, and in ``house`` when one is given.

    Raises ``KeyError`` for a body without an entry and ``ValueError`` for a house outside 1–12.
    """
    body = _PLANETS[planet.value]
    place = _SIGNS[sign.value]
    if house is not None and not 1 <= house <= 12:
        raise ValueError("house must be between 1 and 12")
    name, sign_name = PLANET_NAMES[planet], SIGN_NAMES[sign]
    paragraphs = [
        f"{name} represents {_themes(body, 3)}. In {sign_name}, {_ARTICLES[element(sign)]} "
        f"{element(sign).value} {modality(sign).value} sign, tradition colours these themes with "
        f"{_themes(place, 2)}.",
    ]
    blend = _BLENDS.get((planet, sign))
    if blend is not None:
        paragraphs.append(f"The placement is read as someone who {blend}.")
    rank = dignity(planet, sign)
    if rank == "peregrine":
        paragraphs.append(
            f"Tradition counts {name} in {sign_name} as peregrine: neither strengthened nor "
            "weakened by the sign."
        )
    else:
        paragraphs.append(f"Tradition counts {name} in {sign_name} as in its {rank}.")
    related = [body.id, place.id]
    if house is not None:
        rooms = _HOUSES[str(house)]
        paragraphs.append(
            f"In the {rooms.name}, these themes are placed among {_themes(rooms, 4)}."
        )
        related.append(rooms.id)
    paragraphs.append(READING_NOTE)
    title = f"{name} in {sign_name}" + (f", house {house}" if house is not None else "")
    return Reading(title, tuple(paragraphs), tuple(related))


def read_aspect(first: Planet, second: Planet, aspect: str) -> Reading:
    """Traditional reading of an aspect between two bodies, in either order.

    Raises ``KeyError`` for a body or aspect without an entry and ``ValueError`` when both
    bodies are the same.
    """
    if first == second:
        raise ValueError("an aspect needs two different bodies")
    one, two, link = _PLANETS[first.value], _PLANETS[second.value], _ASPECTS[aspect]
    angle, orb = ASPECT_DEFS[aspect]
    nature = link.keywords[0].lower()
    paragraphs = [
        f"This contact of {nature} joins {PLANET_NAMES[first]}'s themes of {_themes(one, 2)} "
        f"with {PLANET_NAMES[second]}'s themes of {_themes(two, 2)}.",
    ]
    pair = _PAIRS.get((frozenset({first, second}), aspect))
    if pair is not None:
        paragraphs.append(pair)
    paragraphs.append(f"Charts count the {link.name.lower()} within ±{orb:g}° of {angle:g}°.")
    paragraphs.append(READING_NOTE)
    return Reading(
        f"{PLANET_NAMES[first]} {aspect} {PLANET_NAMES[second]}",
        tuple(paragraphs),
        (one.id, link.id, two.id),
    )
