# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Learn Houses
"""Entries for the twelve houses, with the compilation's life areas."""

from __future__ import annotations

from fluctara.learn.entries import Entry, Evidence, Section, Topic
from fluctara.learn.sections import ASTROLOGY_TESTS, tradition

HOUSE_SYSTEMS = Section(
    "How the houses are drawn",
    Evidence.MATHEMATICS,
    "Houses divide the sky around a place at a moment. Whole-sign houses give each house one "
    "whole sign, starting with the sign rising in the east; equal houses are 30° sectors "
    "measured from the ascendant; Placidus divides into thirds the time each degree of the "
    "ecliptic takes to travel from the horizon to the meridian. In Placidus houses the "
    "ascendant, IC, descendant and midheaven are the cusps of houses 1, 4, 7 and 10. In equal "
    "houses the ascendant and descendant are the cusps of houses 1 and 7, but the midheaven "
    "and IC generally fall inside other houses; in whole-sign houses no angle need fall on a "
    "cusp.",
)

_ANGULAR_CORRECTION = (
    "The compilation named this house after its angle as if the angle were always its cusp. "
    "That depends on the house system, and the entry now explains where the angle falls."
)


def _house(
    number: int,
    name: str,
    keywords: tuple[str, ...],
    summary: str,
    life_areas: tuple[str, ...],
    angle: str = "",
) -> Entry:
    """Return a house entry; ``angle`` names the chart angle quadrant systems place on its cusp."""
    corrections = (_ANGULAR_CORRECTION,) if angle else ()
    return Entry(
        topic=Topic.HOUSE,
        key=str(number),
        name=f"{name} ({angle})" if angle else name,
        symbol=str(number),
        summary=summary,
        summary_evidence=Evidence.CULTURAL_TRADITION,
        keywords=keywords,
        sections=(tradition("Life areas", items=life_areas), HOUSE_SYSTEMS, ASTROLOGY_TESTS),
        related=(f"house:{number % 12 + 1}",),
        corrections=corrections,
    )


HOUSE_ENTRIES: tuple[Entry, ...] = (
    _house(
        1,
        "First House",
        ("Self", "Identity", "Appearance", "First Impressions"),
        "The First House, beginning at the ascendant, represents your self-image, physical "
        "appearance and how you present yourself to the world: the mask you wear and the first "
        "impression you make.",
        (
            "Physical body and appearance",
            "Personal identity and self-expression",
            "How others see you initially",
            "Your approach to new beginnings",
            "Early childhood environment",
        ),
        angle="Ascendant",
    ),
    _house(
        2,
        "Second House",
        ("Values", "Money", "Possessions", "Self-Worth"),
        "The Second House governs your relationship with money, possessions and what you value. "
        "It shows how you earn and spend, and your sense of self-worth.",
        (
            "Personal finances and earning ability",
            "Material possessions",
            "Values and priorities",
            "Self-worth and self-esteem",
            "Relationship with physical security",
        ),
    ),
    _house(
        3,
        "Third House",
        ("Communication", "Learning", "Siblings", "Local Environment"),
        "The Third House rules communication, learning and your immediate environment. It "
        "governs how you think, speak and connect with those nearby.",
        (
            "Communication style",
            "Early education and learning",
            "Siblings and neighbours",
            "Short trips and local travel",
            "Mental processes and curiosity",
        ),
    ),
    _house(
        4,
        "Fourth House",
        ("Home", "Family", "Roots", "Foundation", "Private Life"),
        "The Fourth House, at the IC (Imum Coeli), represents your home, family and "
        "psychological foundations: your private life and emotional base.",
        (
            "Home and living situation",
            "Family of origin",
            "Emotional foundations",
            "Private life and inner world",
            "Connection to ancestry and roots",
            "The parent who nurtures (often mother)",
        ),
        angle="IC",
    ),
    _house(
        5,
        "Fifth House",
        ("Creativity", "Romance", "Children", "Joy", "Self-Expression"),
        "The Fifth House governs creativity, romance, children and pleasure. It is where you "
        "express yourself joyfully and experience life's pleasures.",
        (
            "Creative self-expression",
            "Romance and dating",
            "Children (biological or creative)",
            "Hobbies and recreation",
            "Gambling and speculation",
            "Performance and drama",
        ),
    ),
    _house(
        6,
        "Sixth House",
        ("Health", "Service", "Daily Routine", "Work", "Improvement"),
        "The Sixth House rules daily work, health and service. It shows how you maintain your "
        "health, serve others and handle daily responsibilities.",
        (
            "Health and wellness",
            "Daily work and routine",
            "Service to others",
            "Employees and co-workers",
            "Pets and small animals",
            "Self-improvement practices",
        ),
    ),
    _house(
        7,
        "Seventh House",
        ("Partnership", "Marriage", "Contracts", "Others"),
        "The Seventh House, at the descendant, represents one-to-one partnerships, marriage and "
        "committed relationships. It shows what you seek in others.",
        (
            "Marriage and committed partnerships",
            "Business partnerships",
            "Open enemies and competitors",
            "Contracts and agreements",
            "What you project onto others",
            "Your relationship style",
        ),
        angle="Descendant",
    ),
    _house(
        8,
        "Eighth House",
        ("Transformation", "Shared Resources", "Intimacy", "Death and Rebirth"),
        "The Eighth House governs transformation, shared resources, intimacy, and the cycle of "
        "death and rebirth. It rules the deeper mysteries of life.",
        (
            "Shared finances and resources",
            "Intimacy and sexuality",
            "Death, inheritance and legacy",
            "Psychological transformation",
            "Occult and hidden matters",
            "Crisis and regeneration",
        ),
    ),
    _house(
        9,
        "Ninth House",
        ("Philosophy", "Higher Education", "Travel", "Meaning"),
        "The Ninth House rules higher education, philosophy, long-distance travel and the "
        "search for meaning. It is where you expand your horizons.",
        (
            "Higher education and academia",
            "Philosophy and religion",
            "Long-distance travel",
            "Publishing and broadcasting",
            "Legal matters",
            "Search for meaning and truth",
        ),
    ),
    _house(
        10,
        "Tenth House",
        ("Career", "Public Image", "Achievement", "Authority"),
        "The Tenth House, at the midheaven (MC), represents your career, public image and "
        "highest achievements: your legacy and contribution to society.",
        (
            "Career and profession",
            "Public reputation and status",
            "Authority and achievement",
            "Life direction and goals",
            "The parent who disciplines (often father)",
            "Contribution to society",
        ),
        angle="Midheaven",
    ),
    _house(
        11,
        "Eleventh House",
        ("Friends", "Groups", "Hopes", "Humanity", "Future"),
        "The Eleventh House rules friendships, groups, hopes and your contribution to the "
        "collective. It shows your social circle and future vision.",
        (
            "Friends and social groups",
            "Hopes, wishes and dreams",
            "Humanitarian causes",
            "Technology and innovation",
            "Future orientation",
            "Collective endeavours",
        ),
    ),
    _house(
        12,
        "Twelfth House",
        ("Unconscious", "Spirituality", "Hidden", "Transcendence"),
        "The Twelfth House rules the unconscious, spirituality and hidden realms. It is where "
        "we retreat, heal and connect with the transcendent.",
        (
            "The unconscious mind",
            "Spirituality and transcendence",
            "Hidden enemies and self-undoing",
            "Institutions (hospitals, prisons)",
            "Solitude and retreat",
            "Karma and past lives",
            "Dreams and imagination",
        ),
    ),
)
