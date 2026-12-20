# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Learn Lunar Phases
"""Entries for the eight lunar phases.

The meanings are the compilation's, which follow Rudhyar's lunation cycle. The astronomy uses
the sectors :func:`fluctara.cosmic.sky.lunar_phase` names in the Moon view: 45° of elongation
centred on each principal phase. Rudhyar counted each phase from its exact angle instead, and
both ranges are given.
"""

from __future__ import annotations

import math

from fluctara.learn.entries import Entry, Evidence, Fact, Section, Topic
from fluctara.learn.sections import ASTROLOGY_TESTS, tradition
from fluctara.learn.sources import CCW_COMPILATION, MEEUS_1998, RUDHYAR_1967

SYNODIC_MONTH_DAYS = 29.530589
"""Mean interval between new moons (Meeus 1998, chapter 49)."""

PHASE_WIDTH_DEG = 45.0

THE_LUNAR_CYCLE = Section(
    "The cycle",
    Evidence.ASTRONOMY,
    "The phase is set by the Moon's elongation, its angle east of the Sun along the ecliptic. "
    f"A cycle takes {SYNODIC_MONTH_DAYS} days on average, but the Moon's elliptical orbit "
    "makes single months and single phases shorter or longer than the mean.",
    sources=(MEEUS_1998,),
)


def illuminated_fraction(elongation_deg: float) -> float:
    """Lit fraction of the disc at an elongation, as the Moon view computes it."""
    return (1.0 - math.cos(math.radians(elongation_deg))) / 2.0


def _range(start: float, end: float) -> str:
    """Elongation range, wrapping through 0°."""
    return f"{start % 360.0:g}°–{end % 360.0:g}°"


def _illumination_range(index: int) -> str:
    """Illuminated fraction across a view sector, from its dimmer to its brighter edge."""
    edges = sorted(
        (
            illuminated_fraction(index * PHASE_WIDTH_DEG - PHASE_WIDTH_DEG / 2.0),
            illuminated_fraction(index * PHASE_WIDTH_DEG + PHASE_WIDTH_DEG / 2.0),
        )
    )
    low, high = edges
    if index == 0:
        low = 0.0
    if index == 4:
        high = 1.0
    return f"{low * 100:.1f}%–{high * 100:.1f}%"


def _phase(
    index: int,
    key: str,
    name: str,
    meaning: str,
    energy: str,
    activities: str,
) -> Entry:
    """Return a lunar phase entry for sector ``index`` (0 = new moon)."""
    centre = index * PHASE_WIDTH_DEG
    return Entry(
        topic=Topic.LUNAR_PHASE,
        key=key,
        name=name,
        symbol="",
        summary=meaning,
        summary_evidence=Evidence.CULTURAL_TRADITION,
        keywords=tuple(word.strip() for word in energy.split(",")),
        sections=(
            tradition("Energy", energy, sources=(CCW_COMPILATION, RUDHYAR_1967)),
            tradition("Suggested activities", activities),
            THE_LUNAR_CYCLE,
            ASTROLOGY_TESTS,
        ),
        facts=(
            Fact(
                "Elongation in the Moon view",
                _range(centre - PHASE_WIDTH_DEG / 2.0, centre + PHASE_WIDTH_DEG / 2.0),
                Evidence.ASTRONOMY,
            ),
            Fact("Disc illuminated", _illumination_range(index), Evidence.ASTRONOMY),
            Fact(
                "Mean duration",
                f"{SYNODIC_MONTH_DAYS / 8:.2f} days",
                Evidence.ASTRONOMY,
                (MEEUS_1998,),
            ),
            Fact(
                "Elongation in Rudhyar's cycle",
                _range(centre, centre + PHASE_WIDTH_DEG),
                Evidence.CULTURAL_TRADITION,
                (RUDHYAR_1967,),
            ),
        ),
        related=("planet:moon",),
    )


LUNAR_PHASE_ENTRIES: tuple[Entry, ...] = (
    _phase(
        0,
        "new_moon",
        "New Moon",
        "New beginnings, setting intentions, planting seeds",
        "Introspective, potential, darkness before dawn",
        "Start new projects, set goals, meditate on intentions",
    ),
    _phase(
        1,
        "waxing_crescent",
        "Waxing Crescent",
        "Taking first steps, building momentum",
        "Emerging, hopeful, gaining clarity",
        "Take action on intentions, gather resources",
    ),
    _phase(
        2,
        "first_quarter",
        "First Quarter",
        "Challenges and decisions, taking action",
        "Dynamic, decisive, crisis point",
        "Overcome obstacles, make commitments",
    ),
    _phase(
        3,
        "waxing_gibbous",
        "Waxing Gibbous",
        "Refinement, adjustment, almost there",
        "Analytical, perfectionist, anticipation",
        "Refine projects, analyse progress",
    ),
    _phase(
        4,
        "full_moon",
        "Full Moon",
        "Culmination, illumination, completion",
        "Heightened emotions, clarity, revelation",
        "Celebrate achievements, release what doesn't serve",
    ),
    _phase(
        5,
        "waning_gibbous",
        "Waning Gibbous (Disseminating)",
        "Sharing wisdom, gratitude, teaching",
        "Generous, communicative, sharing",
        "Share knowledge, express gratitude",
    ),
    _phase(
        6,
        "last_quarter",
        "Last Quarter",
        "Letting go, releasing, re-evaluation",
        "Releasing, reviewing, crisis of consciousness",
        "Let go of what's complete, clear space",
    ),
    _phase(
        7,
        "waning_crescent",
        "Waning Crescent (Balsamic)",
        "Rest, surrender, preparation for renewal",
        "Quiet, reflective, endings",
        "Rest, meditate, prepare for new cycle",
    ),
)
