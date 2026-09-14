# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Learn Entries
"""Types of the Learn library: evidence classes, sources, sections, facts and entries."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Evidence(StrEnum):
    """How a statement is supported; every section and fact carries one.

    ``astronomy`` and ``mathematics`` are computed or provable here; ``established_science``
    rests on replicated findings in the cited literature; ``history`` is the documented record
    of artefacts, texts and names; ``contested_research`` names claims that studies dispute or
    have only begun to test; ``cultural_tradition`` reports what a historical practice holds;
    ``esoteric_tradition`` reports modern esoteric teaching.
    """

    ASTRONOMY = "astronomy"
    MATHEMATICS = "mathematics"
    ESTABLISHED_SCIENCE = "established_science"
    HISTORY = "history"
    CONTESTED_RESEARCH = "contested_research"
    CULTURAL_TRADITION = "cultural_tradition"
    ESOTERIC_TRADITION = "esoteric_tradition"


class Topic(StrEnum):
    """The kinds of entry the library holds."""

    PLANET = "planet"
    SIGN = "sign"
    HOUSE = "house"
    ASPECT = "aspect"
    LUNAR_PHASE = "lunar_phase"
    SACRED_GEOMETRY = "sacred_geometry"
    RHYTHM = "rhythm"
    BRAIN_WAVE = "brain_wave"
    STATISTICS = "statistics"


@dataclass(frozen=True, slots=True)
class Source:
    """A work a statement rests on; ``url`` is a stable link such as a DOI when one exists."""

    key: str
    citation: str
    url: str = ""


@dataclass(frozen=True, slots=True)
class Section:
    """A block of text, a list, or both, under one heading and one evidence class."""

    heading: str
    evidence: Evidence
    text: str = ""
    items: tuple[str, ...] = ()
    sources: tuple[Source, ...] = ()


@dataclass(frozen=True, slots=True)
class Fact:
    """A short labelled value, such as an angle, a period or a date window."""

    label: str
    value: str
    evidence: Evidence
    sources: tuple[Source, ...] = ()


@dataclass(frozen=True, slots=True)
class Entry:
    """One library entry.

    ``related`` holds the ids of other entries. ``corrections`` records each change made to the
    text this entry was ported from, so the port can be audited against its origin.
    """

    topic: Topic
    key: str
    name: str
    symbol: str
    summary: str
    summary_evidence: Evidence
    keywords: tuple[str, ...]
    sections: tuple[Section, ...] = ()
    facts: tuple[Fact, ...] = ()
    related: tuple[str, ...] = ()
    corrections: tuple[str, ...] = ()

    @property
    def id(self) -> str:
        """Library-wide identifier, ``topic:key``."""
        return f"{self.topic.value}:{self.key}"

    @property
    def evidence(self) -> tuple[Evidence, ...]:
        """Every evidence class used in the entry, in the order of :class:`Evidence`."""
        used = {self.summary_evidence}
        used.update(section.evidence for section in self.sections)
        used.update(fact.evidence for fact in self.facts)
        return tuple(level for level in Evidence if level in used)

    @property
    def sources(self) -> tuple[Source, ...]:
        """Every source cited in the entry, once each, in order of first citation."""
        seen: dict[str, Source] = {}
        for group in (
            *(section.sources for section in self.sections),
            *(fact.sources for fact in self.facts),
        ):
            for source in group:
                seen.setdefault(source.key, source)
        return tuple(seen.values())

    def text_blocks(self) -> tuple[str, ...]:
        """All searchable text of the entry."""
        blocks = [self.name, self.summary, *self.keywords]
        for section in self.sections:
            blocks.extend((section.heading, section.text, *section.items))
        blocks.extend(f"{fact.label} {fact.value}" for fact in self.facts)
        return tuple(blocks)
