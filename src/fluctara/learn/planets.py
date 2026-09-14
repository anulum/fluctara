# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Learn Planets
"""Entries for the Sun, the Moon and the planets.

The traditional meanings are the compilation's. Rulerships, exaltations, detriments and falls
are derived from the scheme the charts use, so an entry can never disagree with the dignity a
chart shows; the Mercury retrograde and Saturn return figures come from
:mod:`fluctara.learn.sky_facts`.
"""

from __future__ import annotations

from fluctara.cosmic.astrology import EXALTATIONS, Planet
from fluctara.learn.entries import Entry, Evidence, Fact, Section, Topic
from fluctara.learn.sections import ASTROLOGY_TESTS, tradition
from fluctara.learn.sky_facts import (
    MERCURY_RETROGRADES,
    SATURN_RETURN_AGES,
    SATURN_RETURN_BIRTHS,
    SATURN_SIDEREAL_PERIOD_YEARS,
)
from fluctara.learn.sources import (
    FLUCTARA_CHART,
    FLUCTARA_EPHEMERIS,
    LILLY_1647,
    NASA_FACT_SHEET,
    PTOLEMY_TETRABIBLOS,
)
from fluctara.learn.zodiac import (
    PLANET_NAMES,
    SIGN_NAMES,
    domiciles,
    element,
    exaltation_text,
    names,
    opposite,
    rulership_text,
)

_RULERSHIP_CORRECTION = (
    "The compilation wrote the traditional rulership as a replacement (for example “Aries "
    "(traditional: Scorpio)”). Tradition gives the planet both signs; the modern scheme moved "
    "the second sign to an outer planet. The rulership fact now says so."
)
_ELEMENT_CORRECTION = (
    "The compilation gave each planet an element. Planets have none of their own in the "
    "tradition; the values were the elements of the modern domiciles, and the entry now "
    "derives and labels them that way."
)


def _dignity_facts(planet: Planet) -> tuple[Fact, ...]:
    """Rulership, elements of the domiciles, and the dignities the charts assign."""
    modern = domiciles(planet)
    detriments = tuple(opposite(sign) for sign in modern)
    facts = [
        Fact(
            "Rules",
            rulership_text(planet),
            Evidence.CULTURAL_TRADITION,
            (FLUCTARA_CHART, LILLY_1647),
        ),
        Fact(
            "Elements of its signs",
            " and ".join(dict.fromkeys(element(sign).value for sign in modern)),
            Evidence.CULTURAL_TRADITION,
            (FLUCTARA_CHART,),
        ),
        Fact("Detriment", names(detriments), Evidence.CULTURAL_TRADITION, (FLUCTARA_CHART,)),
    ]
    exaltation = exaltation_text(planet)
    if exaltation is not None:
        fall = SIGN_NAMES[opposite(EXALTATIONS[planet][0])]
        facts.append(
            Fact(
                "Exaltation",
                exaltation,
                Evidence.CULTURAL_TRADITION,
                (FLUCTARA_CHART, LILLY_1647, PTOLEMY_TETRABIBLOS),
            )
        )
        facts.append(Fact("Fall", fall, Evidence.CULTURAL_TRADITION, (FLUCTARA_CHART,)))
    return tuple(facts)


def _planet(
    planet: Planet,
    symbol: str,
    keywords: tuple[str, ...],
    summary: str,
    heading: str,
    items: tuple[str, ...],
    sections: tuple[Section, ...] = (),
    facts: tuple[Fact, ...] = (),
    related: tuple[str, ...] = (),
    corrections: tuple[str, ...] = (),
) -> Entry:
    """A planet entry: summary, the compilation's list, extra sections, dignities and tests."""
    signs = tuple(f"sign:{sign.value}" for sign in domiciles(planet))
    element_corrections: tuple[str, ...] = (_ELEMENT_CORRECTION,)
    if domiciles(planet, traditional=True) not in ((), domiciles(planet)):
        element_corrections = (_RULERSHIP_CORRECTION, _ELEMENT_CORRECTION)
    return Entry(
        topic=Topic.PLANET,
        key=planet.value,
        name=PLANET_NAMES[planet],
        symbol=symbol,
        summary=summary,
        summary_evidence=Evidence.CULTURAL_TRADITION,
        keywords=keywords,
        sections=(tradition(heading, items=items), *sections, ASTROLOGY_TESTS),
        facts=(*_dignity_facts(planet), *facts),
        related=(*signs, *related),
        corrections=(*element_corrections, *corrections),
    )


_SUN_IN_HOUSES = (
    "1st house: strong sense of self, natural leader, focused on personal identity",
    "2nd house: identity tied to values and resources, self-worth through possessions",
    "3rd house: expresses self through communication, learning and local connections",
    "4th house: identity rooted in home and family, private nature, emotional foundations",
    "5th house: creative self-expression, joy through children and romance, natural performer",
    "6th house: identity through service and work, health-conscious, perfectionist",
    "7th house: identity through relationships, needs partnership, diplomatic nature",
    "8th house: transformative nature, interested in mysteries, shared resources matter",
    "9th house: philosophical nature, seeks meaning through travel and higher learning",
    "10th house: career-focused identity, public reputation matters, ambitious",
    "11th house: identity through groups and causes, humanitarian, future-oriented",
    "12th house: private identity, spiritual nature, works behind the scenes",
)

SUN = _planet(
    Planet.SUN,
    "☉",
    ("Identity", "Ego", "Vitality", "Self-expression", "Purpose"),
    "The Sun represents your core identity, ego and life force: who you are at your most "
    "fundamental level. The Sun sign shows how you express yourself, what gives you vitality "
    "and your basic approach to life.",
    "In a birth chart, the Sun indicates",
    (
        "Your conscious self and ego",
        "Your basic personality and character",
        "What makes you feel alive and vital",
        "Your creative self-expression",
        "Father figures and authority",
        "Your life purpose and direction",
    ),
    sections=(
        tradition("The Sun through the houses", items=_SUN_IN_HOUSES),
        tradition(
            "The Sun's dignities",
            items=(
                "Domicile, Leo: the Sun is at home, expressing its full radiance and creative "
                "power",
                "Exaltation, Aries (19°): the Sun's vital force is elevated through action and "
                "initiative",
                "Detriment, Aquarius: the Sun struggles with detachment and group dynamics",
                "Fall, Libra: the Sun's self-focus conflicts with partnership energy",
            ),
        ),
    ),
    related=("house:1", "house:5", "house:10"),
)

MOON = _planet(
    Planet.MOON,
    "☽",
    ("Emotions", "Instincts", "Nurturing", "Memory", "Security"),
    "The Moon represents your emotional nature, instincts and unconscious patterns. It shows "
    "how you feel, what you need for emotional security, and your relationship with "
    "nurturing, both receiving and giving.",
    "The Moon governs",
    (
        "Your emotional responses and moods",
        "Instinctive reactions and habits",
        "Need for security and comfort",
        "Relationship with mother and nurturing figures",
        "Memory and the past",
        "Your inner child",
        "How you nurture others",
    ),
    related=(
        "lunar_phase:new_moon",
        "lunar_phase:first_quarter",
        "lunar_phase:full_moon",
        "lunar_phase:last_quarter",
    ),
    corrections=(
        "The compilation kept the eight lunar phases inside the Moon; they are now entries of "
        "their own, each with its elongation range and illuminated fraction.",
    ),
)

_MERCURY_STATION_YEARS = MERCURY_RETROGRADES.years_by_station_count
_FOUR_STATION_YEARS = ", ".join(str(year) for year in MERCURY_RETROGRADES.years_with_most_stations)
MERCURY = _planet(
    Planet.MERCURY,
    "☿",
    ("Communication", "Intellect", "Learning", "Travel", "Commerce"),
    "Mercury governs the mind, communication and how we process information. It rules both "
    "how we think and how we express those thoughts to others.",
    "Mercury represents",
    (
        "Mental processes and learning style",
        "Communication and self-expression",
        "Short trips and local travel",
        "Siblings and neighbours",
        "Commerce and trade",
        "Technology and gadgets",
        "Writing and speaking",
    ),
    sections=(
        Section(
            "Why Mercury turns retrograde",
            Evidence.ASTRONOMY,
            "Mercury never moves backwards. Seen from Earth it appears to reverse for a few "
            "weeks around each inferior conjunction, when it passes between Earth and the Sun "
            "and its faster orbital motion carries it across our line of sight the other way. "
            "The loops recur once every synodic period of about 116 days.",
            sources=(NASA_FACT_SHEET, FLUCTARA_EPHEMERIS),
        ),
        tradition(
            "Mercury retrograde in popular astrology",
            "Popular astrology treats the retrograde weeks as a time of communication "
            "mishaps, technology glitches and travel delays, good for reviewing, revising and "
            "reconnecting, and advises double-checking messages, backing up files, allowing "
            "extra travel time, reviewing rather than starting projects, and contacting old "
            "friends. These effects are reported as belief; they have not been demonstrated in "
            "controlled studies.",
        ),
    ),
    facts=(
        Fact(
            f"Retrograde loops {MERCURY_RETROGRADES.first_year}–{MERCURY_RETROGRADES.last_year}",
            f"{MERCURY_RETROGRADES.count} loops lasting {MERCURY_RETROGRADES.shortest_days:.1f}–"
            f"{MERCURY_RETROGRADES.longest_days:.1f} days (mean "
            f"{MERCURY_RETROGRADES.mean_days:.1f})",
            Evidence.ASTRONOMY,
            (FLUCTARA_EPHEMERIS,),
        ),
        Fact(
            "Retrograde stations per calendar year",
            f"3 in {_MERCURY_STATION_YEARS[3]} years and 4 in {_MERCURY_STATION_YEARS[4]} "
            f"years ({_FOUR_STATION_YEARS})",
            Evidence.ASTRONOMY,
            (FLUCTARA_EPHEMERIS,),
        ),
    ),
    corrections=(
        "“About 3 weeks, occurring 3-4 times per year” is replaced by the loops computed for "
        "2000–2050, and the retrograde effects are reported as popular belief rather than as "
        "effects.",
    ),
)

VENUS = _planet(
    Planet.VENUS,
    "♀",
    ("Love", "Beauty", "Harmony", "Values", "Pleasure"),
    "Venus represents love, beauty and what we value. It governs our relationships, aesthetic "
    "preferences, and how we attract and appreciate.",
    "Venus rules",
    (
        "Romantic love and affection",
        "Beauty and aesthetics",
        "Personal values and worth",
        "Money and possessions (what we value)",
        "Harmony and peace",
        "Art and creativity",
        "Pleasure and comfort",
    ),
)

MARS = _planet(
    Planet.MARS,
    "♂",
    ("Action", "Energy", "Desire", "Courage", "Assertion"),
    "Mars represents our drive, energy and how we assert ourselves. It is the planet of "
    "action, showing how we pursue what we want and defend what we have.",
    "Mars governs",
    (
        "Physical energy and vitality",
        "Courage and assertiveness",
        "Sexual desire and passion",
        "Anger and aggression",
        "Competition and ambition",
        "How we fight and defend",
        "Physical activity and sports",
    ),
)

JUPITER = _planet(
    Planet.JUPITER,
    "♃",
    ("Expansion", "Wisdom", "Luck", "Growth", "Abundance"),
    "Jupiter is the great benefic, representing expansion, growth and good fortune. It shows "
    "where we seek meaning and how we grow.",
    "Jupiter represents",
    (
        "Expansion and growth",
        "Luck and opportunity",
        "Higher education and philosophy",
        "Long-distance travel",
        "Spirituality and religion",
        "Optimism and faith",
        "Abundance and generosity",
    ),
)

_RETURN_FIRST, _RETURN_LAST = SATURN_RETURN_BIRTHS
SATURN = _planet(
    Planet.SATURN,
    "♄",
    ("Structure", "Discipline", "Responsibility", "Time", "Mastery"),
    "Saturn represents structure, discipline and the lessons we must learn. Though sometimes "
    "challenging, Saturn ultimately brings mastery and achievement.",
    "Saturn governs",
    (
        "Structure and boundaries",
        "Discipline and hard work",
        "Responsibility and duty",
        "Time and ageing",
        "Authority and career",
        "Karma and life lessons",
        "Mastery through effort",
    ),
    sections=(
        tradition(
            "The Saturn return",
            "The Saturn return, when Saturn comes back to its birth position, is treated as "
            "one of the most significant astrological events: a coming of age when we are "
            "called to grow up and take responsibility. The first return, in the late "
            "twenties, is said to bring major changes such as career shifts, relationship "
            "changes or a new sense of maturity.",
        ),
        Section(
            "When the returns happen",
            Evidence.ASTRONOMY,
            f"Saturn circles the Sun in {SATURN_SIDEREAL_PERIOD_YEARS} years. Its speed along "
            "the ecliptic changes with its elliptical orbit and Earth's position, and a "
            "retrograde loop can carry it across the birth position three times, so the age at "
            "a return varies from person to person.",
            sources=(NASA_FACT_SHEET, FLUCTARA_EPHEMERIS),
        ),
    ),
    facts=tuple(
        Fact(
            f"Return {cycle} age",
            f"{low:.1f}–{high:.1f} years (first to last exact pass, births "
            f"{_RETURN_FIRST}–{_RETURN_LAST})",
            Evidence.ASTRONOMY,
            (FLUCTARA_EPHEMERIS,),
        )
        for cycle, (low, high) in SATURN_RETURN_AGES.items()
    ),
    corrections=(
        "“Ages 28-30, 57-60, 86-88” is replaced by the ages computed for births 1900–1999: "
        "the second and third returns come about a year later than the compilation said.",
    ),
)

URANUS = _planet(
    Planet.URANUS,
    "♅",
    ("Revolution", "Innovation", "Freedom", "Awakening", "Uniqueness"),
    "Uranus represents sudden change, innovation and the urge for freedom. It is the planet "
    "of awakening and revolution.",
    "Uranus governs",
    (
        "Sudden changes and breakthroughs",
        "Innovation and technology",
        "Independence and freedom",
        "Rebellion and revolution",
        "Originality and eccentricity",
        "Higher consciousness",
        "Collective movements",
    ),
)

NEPTUNE = _planet(
    Planet.NEPTUNE,
    "♆",
    ("Dreams", "Intuition", "Spirituality", "Illusion", "Compassion"),
    "Neptune represents the dissolving of boundaries, spirituality, and the realm of dreams "
    "and imagination. It can bring inspiration or confusion.",
    "Neptune governs",
    (
        "Dreams and imagination",
        "Spirituality and mysticism",
        "Intuition and psychic ability",
        "Illusion and deception",
        "Compassion and sacrifice",
        "Art, music and film",
        "The unconscious and the collective",
    ),
)

PLUTO = _planet(
    Planet.PLUTO,
    "♇",
    ("Transformation", "Power", "Rebirth", "Depth", "Intensity"),
    "Pluto represents deep transformation, power, and the cycle of death and rebirth. It "
    "shows where we must face our shadows and transform.",
    "Pluto governs",
    (
        "Transformation and rebirth",
        "Power and empowerment",
        "Death and regeneration",
        "The unconscious and shadows",
        "Obsession and compulsion",
        "Hidden things and secrets",
        "Collective transformation",
    ),
)

PLANET_ENTRIES: tuple[Entry, ...] = (
    SUN,
    MOON,
    MERCURY,
    VENUS,
    MARS,
    JUPITER,
    SATURN,
    URANUS,
    NEPTUNE,
    PLUTO,
)
