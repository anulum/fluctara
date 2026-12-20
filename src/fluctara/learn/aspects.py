# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Learn Aspects
"""Entries for the aspects the compilation described.

Angles and orbs come from :data:`fluctara.cosmic.astrology.ASPECT_DEFS`, the values every chart
uses; the compilation's figures agreed with them. The semi-sextile, which charts also draw, has
no entry yet and is listed among the library's gaps.
"""

from __future__ import annotations

from fluctara.cosmic.astrology import ASPECT_DEFS
from fluctara.learn.entries import Entry, Evidence, Fact, Section, Topic
from fluctara.learn.sections import ASTROLOGY_TESTS, tradition
from fluctara.learn.sources import FLUCTARA_CHART


def _aspect(
    key: str,
    name: str,
    symbol: str,
    nature: str,
    summary: str,
    effect: str,
    key_phrase: str,
    geometry: str,
    corrections: tuple[str, ...] = (),
) -> Entry:
    """Return an aspect entry with the chart's angle and orb."""
    angle, orb = ASPECT_DEFS[key]
    return Entry(
        topic=Topic.ASPECT,
        key=key,
        name=name,
        symbol=symbol,
        summary=summary,
        summary_evidence=Evidence.CULTURAL_TRADITION,
        keywords=(nature,),
        sections=(
            tradition("Effect", effect),
            tradition("Key phrase", key_phrase),
            Section("Geometry", Evidence.MATHEMATICS, geometry, sources=(FLUCTARA_CHART,)),
            ASTROLOGY_TESTS,
        ),
        facts=(
            Fact("Angle", f"{angle:g}°", Evidence.MATHEMATICS, (FLUCTARA_CHART,)),
            Fact("Orb in charts", f"±{orb:g}°", Evidence.CULTURAL_TRADITION, (FLUCTARA_CHART,)),
            Fact("Nature", nature, Evidence.CULTURAL_TRADITION),
        ),
        corrections=corrections,
    )


ASPECT_ENTRIES: tuple[Entry, ...] = (
    _aspect(
        "conjunction",
        "Conjunction",
        "☌",
        "Blending",
        "A conjunction occurs when two planets occupy nearly the same degree of the zodiac. "
        "Their energies merge and intensify, for better or worse depending on the planets.",
        "The energies of both planets fuse together, creating a powerful focal point. This can "
        "be harmonious or challenging depending on the planets involved.",
        "“I am one with”",
        "The two longitudes differ by less than the orb. Near a sign boundary the pair can sit "
        "in neighbouring signs.",
        corrections=(
            "“The same degree of the zodiac” now reads “nearly the same degree”: charts count a "
            "conjunction anywhere within the orb.",
        ),
    ),
    _aspect(
        "opposition",
        "Opposition",
        "☍",
        "Awareness",
        "An opposition occurs when planets are 180 degrees apart, facing each other across the "
        "zodiac. This creates tension but also awareness and the potential for balance.",
        "Creates a push-pull dynamic requiring integration and balance. Others often embody one "
        "end of the opposition.",
        "“I must balance”",
        "The longitudes differ by 180° within the orb. Signs 180° apart share a modality and "
        "pair fire with air and earth with water.",
    ),
    _aspect(
        "trine",
        "Trine",
        "△",
        "Flow",
        "A trine connects planets 120 degrees apart, usually in signs of the same element. It is "
        "treated as the most harmonious aspect, creating natural flow and ease.",
        "Easy flow of energy between planets; natural talents and abilities. Can sometimes "
        "indicate areas taken for granted or underdeveloped.",
        "“I naturally express”",
        "Signs 120° apart share an element, so a trine joins signs of one element unless the "
        "orb carries one planet across a sign boundary.",
        corrections=(
            "“The most harmonious aspect” is attributed to the tradition rather than stated as a "
            "property.",
        ),
    ),
    _aspect(
        "square",
        "Square",
        "□",
        "Tension",
        "A square connects planets 90 degrees apart, creating friction and challenge. It is a "
        "dynamic aspect that drives action through tension.",
        "Creates tension that motivates growth and action; challenges that lead to strength "
        "when worked through; internal conflict requiring resolution.",
        "“I must work to integrate”",
        "Signs 90° apart share a modality, so a square joins cardinal, fixed or mutable signs "
        "unless it crosses a sign boundary.",
    ),
    _aspect(
        "sextile",
        "Sextile",
        "⚹",
        "Opportunity",
        "A sextile connects planets 60 degrees apart, creating opportunities and potential that "
        "must be actively developed.",
        "Offers opportunities that require effort to manifest; supportive connections that aid "
        "development; mental and social opportunities.",
        "“I have the opportunity to”",
        "Signs 60° apart pair fire with air and earth with water.",
    ),
    _aspect(
        "quincunx",
        "Quincunx (Inconjunct)",
        "⚻",
        "Adjustment",
        "A quincunx connects planets 150 degrees apart, in signs that share neither element nor "
        "modality. It is said to require constant adjustment and adaptation.",
        "Creates a sense of disconnect requiring continual adjustment and creative "
        "problem-solving. Some astrologers associate it with health matters.",
        "“I must continually adjust”",
        "Signs 150° apart share neither element, modality nor polarity.",
        corrections=(
            "“Health issues sometimes manifest” is reported as an association some astrologers "
            "make, not as an effect.",
            "“Signs with nothing in common” is made precise: no shared element or modality.",
        ),
    ),
)
