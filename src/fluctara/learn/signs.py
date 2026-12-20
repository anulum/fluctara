# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Learn Signs
"""Entries for the twelve tropical signs.

Traits, shadow and growth are the compilation's. Element, modality and rulers are derived from
the chart scheme, and the calendar dates are the Sun ingress windows computed in
:mod:`fluctara.learn.sky_facts` instead of the compilation's fixed dates.
"""

from __future__ import annotations

from fluctara.cosmic.astrology import RULERSHIPS, SIGN_LIST, ZodiacSign
from fluctara.learn.entries import Entry, Evidence, Fact, Section, Topic
from fluctara.learn.sections import ASTROLOGY_TESTS, tradition
from fluctara.learn.sky_facts import INGRESS_WINDOWS, INGRESS_YEARS
from fluctara.learn.sources import FLUCTARA_CHART, FLUCTARA_EPHEMERIS, MEEUS_1998
from fluctara.learn.zodiac import (
    PLANET_NAMES,
    SIGN_NAMES,
    TRADITIONAL_RULERSHIPS,
    element,
    modality,
)

_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)

TROPICAL_SIGNS = Section(
    "Signs are not constellations",
    Evidence.ASTRONOMY,
    "A tropical sign is a 30° sector of the ecliptic counted from the point where the Sun "
    "crosses the celestial equator in March. That point drifts westward against the stars by "
    "about 1° every 72 years (the precession of the equinoxes), so the signs no longer line "
    "up with the constellations that gave them their names, which are also of unequal size. "
    "The dates on which the Sun enters a sign shift by a day or two between years because the "
    "calendar year and the tropical year differ in length.",
    sources=(MEEUS_1998, FLUCTARA_EPHEMERIS),
)


def _month_day(month_day: tuple[int, int]) -> str:
    """``(3, 21)`` as ``21 March``."""
    month, day = month_day
    return f"{day} {_MONTHS[month - 1]}"


def _sign(
    sign: ZodiacSign,
    symbol: str,
    keywords: tuple[str, ...],
    summary: str,
    traits: tuple[str, ...],
    shadow: str,
    growth: str,
    compiled_dates: str,
) -> Entry:
    """Return a sign entry: the compilation's portrait with derived scheme and computed dates."""
    earliest, latest = INGRESS_WINDOWS[sign]
    modern = RULERSHIPS[sign]
    traditional = TRADITIONAL_RULERSHIPS[sign]
    rulers = PLANET_NAMES[modern]
    if traditional != modern:
        rulers = f"{rulers} (modern); traditionally {PLANET_NAMES[traditional]}"
    following = SIGN_LIST[(SIGN_LIST.index(sign) + 1) % 12]
    index = SIGN_LIST.index(sign)
    return Entry(
        topic=Topic.SIGN,
        key=sign.value,
        name=SIGN_NAMES[sign],
        symbol=symbol,
        summary=summary,
        summary_evidence=Evidence.CULTURAL_TRADITION,
        keywords=keywords,
        sections=(
            tradition(f"{SIGN_NAMES[sign]} traits", items=traits),
            tradition("Shadow", shadow),
            tradition("Growth", growth),
            TROPICAL_SIGNS,
            ASTROLOGY_TESTS,
        ),
        facts=(
            Fact(
                "Ecliptic longitude",
                f"{index * 30}°–{index * 30 + 30}° from the equinox of date",
                Evidence.ASTRONOMY,
                (MEEUS_1998,),
            ),
            Fact(
                "Sun enters (UTC)",
                f"between {_month_day(earliest)} and {_month_day(latest)} in "
                f"{INGRESS_YEARS[0]}–{INGRESS_YEARS[1]}",
                Evidence.ASTRONOMY,
                (FLUCTARA_EPHEMERIS,),
            ),
            Fact("Element", element(sign).value, Evidence.CULTURAL_TRADITION, (FLUCTARA_CHART,)),
            Fact("Modality", modality(sign).value, Evidence.CULTURAL_TRADITION, (FLUCTARA_CHART,)),
            Fact("Ruler", rulers, Evidence.CULTURAL_TRADITION, (FLUCTARA_CHART,)),
        ),
        related=(
            f"planet:{modern.value}",
            *((f"planet:{traditional.value}",) if traditional != modern else ()),
            f"sign:{following.value}",
        ),
        corrections=(
            f"The compilation's fixed dates “{compiled_dates}” are replaced by the Sun ingress "
            "window computed for 1950–2050 in UTC; a local calendar can differ by a day.",
        ),
    )


ARIES = _sign(
    ZodiacSign.ARIES,
    "♈",
    ("Initiative", "Courage", "Action", "Independence", "Leadership"),
    "Aries is the first sign of the zodiac, representing new beginnings, initiative and the "
    "pioneering spirit. As a cardinal fire sign ruled by Mars, Aries energy is bold, direct and "
    "action-oriented.",
    (
        "Courageous and confident",
        "Independent and self-reliant",
        "Enthusiastic and energetic",
        "Direct and honest (sometimes blunt)",
        "Competitive and ambitious",
        "Impatient and impulsive",
        "Natural leaders and pioneers",
    ),
    "Impatience, aggression, selfishness, recklessness",
    "Learning patience, considering others, channelling energy constructively",
    "March 21 - April 19",
)

TAURUS = _sign(
    ZodiacSign.TAURUS,
    "♉",
    ("Stability", "Sensuality", "Patience", "Values", "Security"),
    "Taurus is the builder of the zodiac, representing stability, material security and the "
    "pleasures of the senses. As a fixed earth sign ruled by Venus, Taurus energy is grounded, "
    "patient and appreciative of beauty.",
    (
        "Reliable and dependable",
        "Patient and persistent",
        "Practical and grounded",
        "Sensual and appreciative of beauty",
        "Security-oriented",
        "Stubborn and resistant to change",
        "Loyal and devoted",
    ),
    "Stubbornness, possessiveness, materialism, resistance to change",
    "Flexibility, non-attachment, embracing change as growth",
    "April 20 - May 20",
)

GEMINI = _sign(
    ZodiacSign.GEMINI,
    "♊",
    ("Communication", "Curiosity", "Adaptability", "Duality", "Learning"),
    "Gemini is the communicator of the zodiac, representing curiosity, versatility and the "
    "exchange of ideas. As a mutable air sign ruled by Mercury, Gemini energy is quick, "
    "adaptable and intellectually stimulating.",
    (
        "Curious and quick-minded",
        "Adaptable and versatile",
        "Communicative and social",
        "Witty and entertaining",
        "Restless and easily bored",
        "Sometimes superficial or scattered",
        "Natural networkers and connectors",
    ),
    "Superficiality, inconsistency, nervousness, gossip",
    "Depth, focus, follow-through, meaningful communication",
    "May 21 - June 20",
)

CANCER = _sign(
    ZodiacSign.CANCER,
    "♋",
    ("Nurturing", "Emotion", "Home", "Protection", "Intuition"),
    "Cancer is the nurturer of the zodiac, representing emotional depth, home and family, and "
    "protective instincts. As a cardinal water sign ruled by the Moon, Cancer energy is "
    "sensitive, intuitive and caring.",
    (
        "Nurturing and protective",
        "Emotionally intelligent",
        "Home and family oriented",
        "Intuitive and empathic",
        "Moody and sensitive",
        "Tenacious when protecting loved ones",
        "Connected to the past and tradition",
    ),
    "Moodiness, clinginess, over-sensitivity, living in the past",
    "Emotional boundaries, letting go, self-nurturing",
    "June 21 - July 22",
)

LEO = _sign(
    ZodiacSign.LEO,
    "♌",
    ("Creativity", "Leadership", "Expression", "Generosity", "Pride"),
    "Leo is the performer of the zodiac, representing creativity, self-expression and the "
    "desire to shine. As a fixed fire sign ruled by the Sun, Leo energy is warm, dramatic and "
    "generous.",
    (
        "Creative and expressive",
        "Warm and generous",
        "Confident and charismatic",
        "Natural leaders",
        "Dramatic and attention-seeking",
        "Proud and sometimes arrogant",
        "Loyal and big-hearted",
    ),
    "Arrogance, need for constant admiration, drama, stubbornness",
    "Humility, sharing the spotlight, authentic confidence",
    "July 23 - August 22",
)

VIRGO = _sign(
    ZodiacSign.VIRGO,
    "♍",
    ("Analysis", "Service", "Health", "Perfection", "Practicality"),
    "Virgo is the analyst of the zodiac, representing discernment, service and the pursuit of "
    "perfection. As a mutable earth sign ruled by Mercury, Virgo energy is practical, "
    "detail-oriented and helpful.",
    (
        "Analytical and detail-oriented",
        "Practical and efficient",
        "Health-conscious",
        "Service-oriented",
        "Perfectionist",
        "Critical of self and others",
        "Modest and hardworking",
    ),
    "Over-criticism, anxiety, perfectionism, being overly picky",
    "Self-acceptance, seeing the big picture, embracing imperfection",
    "August 23 - September 22",
)

LIBRA = _sign(
    ZodiacSign.LIBRA,
    "♎",
    ("Balance", "Partnership", "Harmony", "Justice", "Beauty"),
    "Libra is the diplomat of the zodiac, representing balance, partnership and the pursuit of "
    "harmony. As a cardinal air sign ruled by Venus, Libra energy is graceful, "
    "relationship-oriented and fair-minded.",
    (
        "Diplomatic and fair-minded",
        "Partnership-oriented",
        "Aesthetic and refined",
        "Peace-loving",
        "Indecisive",
        "People-pleasing",
        "Charming and social",
    ),
    "Indecision, people-pleasing, avoiding conflict, superficiality",
    "Decisiveness, authentic self-expression, healthy confrontation",
    "September 23 - October 22",
)

SCORPIO = _sign(
    ZodiacSign.SCORPIO,
    "♏",
    ("Transformation", "Intensity", "Power", "Depth", "Mystery"),
    "Scorpio is the transformer of the zodiac, representing depth, intensity and the power of "
    "regeneration. As a fixed water sign ruled by Pluto, Scorpio energy is passionate, "
    "penetrating and transformative.",
    (
        "Intense and passionate",
        "Deeply perceptive",
        "Resourceful and strategic",
        "Loyal and protective",
        "Secretive and private",
        "Jealous and possessive",
        "Transformative and regenerative",
    ),
    "Jealousy, manipulation, obsession, holding grudges",
    "Trust, letting go, vulnerability, constructive use of power",
    "October 23 - November 21",
)

SAGITTARIUS = _sign(
    ZodiacSign.SAGITTARIUS,
    "♐",
    ("Adventure", "Philosophy", "Freedom", "Optimism", "Truth"),
    "Sagittarius is the explorer of the zodiac, representing adventure, philosophy and the "
    "search for meaning. As a mutable fire sign ruled by Jupiter, Sagittarius energy is "
    "expansive, optimistic and freedom-loving.",
    (
        "Adventurous and freedom-loving",
        "Optimistic and enthusiastic",
        "Philosophical and truth-seeking",
        "Honest and direct",
        "Restless and commitment-phobic",
        "Tactless at times",
        "Generous and jovial",
    ),
    "Tactlessness, over-promising, restlessness, preachiness",
    "Commitment, diplomacy, depth over breadth",
    "November 22 - December 21",
)

CAPRICORN = _sign(
    ZodiacSign.CAPRICORN,
    "♑",
    ("Ambition", "Discipline", "Structure", "Achievement", "Responsibility"),
    "Capricorn is the achiever of the zodiac, representing ambition, discipline and the climb "
    "to success. As a cardinal earth sign ruled by Saturn, Capricorn energy is pragmatic, "
    "hardworking and goal-oriented.",
    (
        "Ambitious and goal-oriented",
        "Disciplined and responsible",
        "Practical and realistic",
        "Patient and persistent",
        "Reserved and serious",
        "Status-conscious",
        "Reliable and mature",
    ),
    "Workaholism, pessimism, coldness, rigidity",
    "Work-life balance, emotional expression, playfulness",
    "December 22 - January 19",
)

AQUARIUS = _sign(
    ZodiacSign.AQUARIUS,
    "♒",
    ("Innovation", "Humanity", "Independence", "Originality", "Progress"),
    "Aquarius is the visionary of the zodiac, representing innovation, humanitarianism and the "
    "collective future. As a fixed air sign ruled by Uranus, Aquarius energy is progressive, "
    "independent and unconventional.",
    (
        "Innovative and original",
        "Humanitarian and idealistic",
        "Independent and freedom-loving",
        "Intellectual and objective",
        "Detached and aloof",
        "Rebellious and unconventional",
        "Future-oriented and progressive",
    ),
    "Emotional detachment, stubbornness, aloofness, contrarianism",
    "Emotional connection, flexibility, balancing individual and collective",
    "January 20 - February 18",
)

PISCES = _sign(
    ZodiacSign.PISCES,
    "♓",
    ("Intuition", "Compassion", "Dreams", "Spirituality", "Transcendence"),
    "Pisces is the mystic of the zodiac, representing intuition, compassion and the dissolution "
    "of boundaries. As a mutable water sign ruled by Neptune, Pisces energy is sensitive, "
    "imaginative and spiritually attuned.",
    (
        "Intuitive and psychic",
        "Compassionate and empathic",
        "Imaginative and creative",
        "Spiritual and transcendent",
        "Escapist tendencies",
        "Easily overwhelmed",
        "Selfless and sacrificing",
    ),
    "Escapism, victimhood, boundary issues, addiction",
    "Healthy boundaries, grounding, discernment",
    "February 19 - March 20",
)

SIGN_ENTRIES: tuple[Entry, ...] = (
    ARIES,
    TAURUS,
    GEMINI,
    CANCER,
    LEO,
    VIRGO,
    LIBRA,
    SCORPIO,
    SAGITTARIUS,
    CAPRICORN,
    AQUARIUS,
    PISCES,
)
