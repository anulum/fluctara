# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Learn Zodiac
"""The sign scheme the entries share: elements, modalities, rulerships and dignities.

Elements and modalities follow from a sign's place in the sequence. Modern rulerships are the
ones every chart uses (:data:`fluctara.cosmic.astrology.RULERSHIPS`); the traditional scheme
differs only where the outer planets were given Scorpio, Aquarius and Pisces.
"""

from __future__ import annotations

from enum import StrEnum

from fluctara.cosmic.astrology import EXALTATIONS, RULERSHIPS, SIGN_LIST, Planet, ZodiacSign


class Element(StrEnum):
    """The four elements, repeating from Aries."""

    FIRE = "fire"
    EARTH = "earth"
    AIR = "air"
    WATER = "water"


class Modality(StrEnum):
    """The three modalities, repeating from Aries."""

    CARDINAL = "cardinal"
    FIXED = "fixed"
    MUTABLE = "mutable"


TRADITIONAL_RULERSHIPS: dict[ZodiacSign, Planet] = {
    **RULERSHIPS,
    ZodiacSign.SCORPIO: Planet.MARS,
    ZodiacSign.AQUARIUS: Planet.SATURN,
    ZodiacSign.PISCES: Planet.JUPITER,
}

SIGN_NAMES: dict[ZodiacSign, str] = {sign: sign.value.capitalize() for sign in SIGN_LIST}
PLANET_NAMES: dict[Planet, str] = {
    **{planet: planet.value.capitalize() for planet in Planet},
    Planet.NORTH_NODE: "North Node",
}


def element(sign: ZodiacSign) -> Element:
    """Element of ``sign``."""
    return list(Element)[SIGN_LIST.index(sign) % 4]


def modality(sign: ZodiacSign) -> Modality:
    """Modality of ``sign``."""
    return list(Modality)[SIGN_LIST.index(sign) % 3]


def opposite(sign: ZodiacSign) -> ZodiacSign:
    """Return the sign 180° away."""
    return SIGN_LIST[(SIGN_LIST.index(sign) + 6) % 12]


def domiciles(planet: Planet, traditional: bool = False) -> tuple[ZodiacSign, ...]:
    """Signs ``planet`` rules, in zodiac order, under the modern or traditional scheme."""
    scheme = TRADITIONAL_RULERSHIPS if traditional else RULERSHIPS
    return tuple(sign for sign in SIGN_LIST if scheme[sign] == planet)


def names(signs: tuple[ZodiacSign, ...]) -> str:
    """Sign names joined with "and"."""
    return " and ".join(SIGN_NAMES[sign] for sign in signs)


def rulership_text(planet: Planet) -> str:
    """Modern domiciles, with the traditional ones when they differ."""
    modern = domiciles(planet)
    traditional = domiciles(planet, traditional=True)
    if traditional == modern:
        return names(modern)
    if not traditional:
        return f"{names(modern)} (modern; no sign in the traditional scheme)"
    return f"{names(modern)} (modern); traditionally {names(traditional)}"


def exaltation_text(planet: Planet) -> str | None:
    """Exaltation sign and degree, or ``None`` for bodies the traditional scheme omits."""
    if planet not in EXALTATIONS:
        return None
    sign, degree = EXALTATIONS[planet]
    return f"{SIGN_NAMES[sign]} {degree}°"
