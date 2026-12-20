# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Learn Catalogue
"""The whole Learn library: lookup, search, learning paths and the gaps still to write.

Search matches every whitespace-separated term, case-insensitively, anywhere in an entry's
text, and ranks entries whose name contains the query first. Unlike the compilation's search it
covers every topic. :func:`gaps` lists chart vocabulary that has no entry yet, so the views can
say so instead of linking nowhere.
"""

from __future__ import annotations

from dataclasses import dataclass

from fluctara.cosmic.astrology import ASPECT_DEFS, Planet
from fluctara.learn.aspects import ASPECT_ENTRIES
from fluctara.learn.brain_waves import BRAIN_WAVE_ENTRIES
from fluctara.learn.entries import Entry, Evidence, Topic
from fluctara.learn.geometry import SACRED_GEOMETRY_ENTRIES
from fluctara.learn.houses import HOUSE_ENTRIES
from fluctara.learn.lunar import LUNAR_PHASE_ENTRIES
from fluctara.learn.planets import PLANET_ENTRIES
from fluctara.learn.rhythms import RHYTHM_ENTRIES
from fluctara.learn.signs import SIGN_ENTRIES
from fluctara.learn.statistics import STATISTICS_ENTRIES
from fluctara.learn.zodiac import PLANET_NAMES

DISCLAIMER = (
    "Every statement carries its evidence class. Astrology and sacred geometry are reported "
    "as cultural and esoteric tradition for reflection and openly exploratory research, not "
    "as findings, and nothing here is medical advice."
)

EVIDENCE_DESCRIPTIONS: dict[Evidence, str] = {
    Evidence.ASTRONOMY: "Computed from the ephemeris or taken from astronomical references.",
    Evidence.MATHEMATICS: "Follows from definitions and can be checked by calculation.",
    Evidence.ESTABLISHED_SCIENCE: "Replicated findings in the cited literature.",
    Evidence.HISTORY: "The documented record of artefacts, texts and names.",
    Evidence.CONTESTED_RESEARCH: "Claims that studies dispute or have only begun to test.",
    Evidence.CULTURAL_TRADITION: "What a historical practice such as astrology holds.",
    Evidence.ESOTERIC_TRADITION: "What modern esoteric teaching holds.",
}

ENTRIES: tuple[Entry, ...] = (
    *PLANET_ENTRIES,
    *SIGN_ENTRIES,
    *HOUSE_ENTRIES,
    *ASPECT_ENTRIES,
    *LUNAR_PHASE_ENTRIES,
    *SACRED_GEOMETRY_ENTRIES,
    *RHYTHM_ENTRIES,
    *BRAIN_WAVE_ENTRIES,
    *STATISTICS_ENTRIES,
)
_BY_ID: dict[str, Entry] = {item.id: item for item in ENTRIES}
_ASPECT_NAMES = {"semisextile": "Semi-sextile"}


@dataclass(frozen=True, slots=True)
class LearningStep:
    """One step of a path: a whole topic when ``key`` is ``None``, otherwise one entry."""

    topic: Topic
    key: str | None = None


@dataclass(frozen=True, slots=True)
class LearningPath:
    """A suggested order through part of the library."""

    key: str
    name: str
    description: str
    steps: tuple[LearningStep, ...]


@dataclass(frozen=True, slots=True)
class Gap:
    """Chart vocabulary with no entry yet."""

    topic: Topic
    key: str
    name: str


LEARNING_PATHS: tuple[LearningPath, ...] = (
    LearningPath(
        "astrology_fundamentals",
        "Astrology fundamentals",
        "The planets, signs, houses and aspects a chart is built from.",
        (
            LearningStep(Topic.PLANET),
            LearningStep(Topic.SIGN),
            LearningStep(Topic.HOUSE),
            LearningStep(Topic.ASPECT),
        ),
    ),
    LearningPath(
        "sacred_geometry",
        "Sacred geometry",
        "The figures of sacred geometry, their teaching and their mathematics.",
        (
            LearningStep(Topic.SACRED_GEOMETRY, "golden_ratio"),
            LearningStep(Topic.SACRED_GEOMETRY, "fibonacci_spiral"),
            LearningStep(Topic.SACRED_GEOMETRY, "vesica_piscis"),
            LearningStep(Topic.SACRED_GEOMETRY, "flower_of_life"),
        ),
    ),
    LearningPath(
        "brain_waves",
        "Brain waves and states",
        "The EEG bands, the states they accompany and what entrainment studies show.",
        tuple(LearningStep(Topic.BRAIN_WAVE, band.key) for band in BRAIN_WAVE_ENTRIES),
    ),
    LearningPath(
        "lunar_cycle",
        "The lunar cycle",
        "The Moon in tradition, its phases in the sky and the sign it rules.",
        (
            LearningStep(Topic.PLANET, "moon"),
            LearningStep(Topic.LUNAR_PHASE),
            LearningStep(Topic.SIGN, "cancer"),
        ),
    ),
    LearningPath(
        "correlations",
        "Understanding correlations",
        "How relationships between signals are measured and what they do not show.",
        tuple(LearningStep(Topic.STATISTICS, concept.key) for concept in STATISTICS_ENTRIES),
    ),
)


def normalise_key(key: str) -> str:
    """Lower-case a key and turn spaces and hyphens into underscores."""
    return key.strip().lower().replace(" ", "_").replace("-", "_")


def entry(topic: Topic, key: str) -> Entry | None:
    """Return the entry ``topic:key``, accepting keys with spaces, hyphens or capitals."""
    return _BY_ID.get(f"{topic.value}:{normalise_key(key)}")


def entry_by_id(entry_id: str) -> Entry | None:
    """Return the entry with a library-wide id such as ``sign:leo``."""
    return _BY_ID.get(entry_id)


def search(query: str | None = None, topic: Topic | None = None) -> tuple[Entry, ...]:
    """Entries of ``topic`` (all topics when ``None``) matching every term of ``query``."""
    pool = [item for item in ENTRIES if topic is None or item.topic is topic]
    if query is None or not query.strip():
        return tuple(pool)
    needle = query.strip().lower()
    terms = needle.split()
    matches = [
        item for item in pool if all(term in " ".join(item.text_blocks()).lower() for term in terms)
    ]
    return tuple(sorted(matches, key=lambda item: needle not in item.name.lower()))


def topic_counts() -> dict[Topic, int]:
    """Return number of entries per topic, in the order of :class:`Topic`."""
    return {topic: sum(1 for item in ENTRIES if item.topic is topic) for topic in Topic}


def gaps() -> tuple[Gap, ...]:
    """Chart bodies and aspects that charts draw but the library does not yet explain."""
    missing = [
        Gap(Topic.PLANET, planet.value, PLANET_NAMES[planet])
        for planet in Planet
        if entry(Topic.PLANET, planet.value) is None
    ]
    missing.extend(
        Gap(Topic.ASPECT, aspect, _ASPECT_NAMES.get(aspect, aspect.capitalize()))
        for aspect in ASPECT_DEFS
        if entry(Topic.ASPECT, aspect) is None
    )
    return tuple(missing)
