# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Learn
"""Learn library routes: index, entries, search and traditional readings.

The library is shared reference content (see :mod:`fluctara.learn`), so nothing here is scoped
to the caller. Every entry, fact and section carries its evidence class, and every response
carries the library disclaimer.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from fluctara.cosmic.astrology import Planet, ZodiacSign
from fluctara.learn.catalogue import (
    DISCLAIMER,
    EVIDENCE_DESCRIPTIONS,
    LEARNING_PATHS,
    entry,
    gaps,
    search,
    topic_counts,
)
from fluctara.learn.entries import Entry, Evidence, Fact, Section, Source, Topic
from fluctara.learn.readings import Reading, read_aspect, read_placement
from fluctara.learn.statistics import read_correlation

MAX_QUERY_LENGTH = 100
MAX_SIGNAL_NAME_LENGTH = 80
MAX_LAG = 1.0e6

router = APIRouter(prefix="/api/v1/learn", tags=["learn"])

ReadableBody = Literal[
    "sun", "moon", "mercury", "venus", "mars", "jupiter", "saturn", "uranus", "neptune", "pluto"
]
ReadableAspect = Literal["conjunction", "opposition", "trine", "square", "sextile", "quincunx"]
LagUnit = Literal["samples", "seconds", "minutes", "hours", "days"]


class SourceModel(BaseModel):
    """A cited work."""

    key: str
    citation: str
    url: str


class SectionModel(BaseModel):
    """A block of an entry under one evidence class."""

    heading: str
    evidence: Evidence
    text: str
    items: list[str]
    sources: list[str]


class FactModel(BaseModel):
    """A labelled value under one evidence class."""

    label: str
    value: str
    evidence: Evidence
    sources: list[str]


class EntrySummaryModel(BaseModel):
    """What a list or search shows of an entry."""

    id: str
    topic: Topic
    key: str
    name: str
    symbol: str
    summary: str
    keywords: list[str]
    evidence: list[Evidence]


class EntryModel(EntrySummaryModel):
    """A full entry; section and fact ``sources`` are keys into ``sources``."""

    summary_evidence: Evidence
    sections: list[SectionModel]
    facts: list[FactModel]
    related: list[str]
    corrections: list[str]
    sources: list[SourceModel]
    disclaimer: str


class EntryListModel(BaseModel):
    """Entries matching a topic and query."""

    topic: Topic | None
    query: str | None
    entries: list[EntrySummaryModel]
    disclaimer: str


class TopicCountModel(BaseModel):
    """How many entries a topic has."""

    topic: Topic
    count: int


class EvidenceModel(BaseModel):
    """An evidence class and what it means."""

    evidence: Evidence
    description: str


class LearningStepModel(BaseModel):
    """A path step: a whole topic when ``key`` is ``null``."""

    topic: Topic
    key: str | None


class LearningPathModel(BaseModel):
    """A suggested order through part of the library."""

    key: str
    name: str
    description: str
    steps: list[LearningStepModel]


class GapModel(BaseModel):
    """Chart vocabulary with no entry yet."""

    topic: Topic
    key: str
    name: str


class IndexModel(BaseModel):
    """The library at a glance."""

    topics: list[TopicCountModel]
    evidence: list[EvidenceModel]
    paths: list[LearningPathModel]
    gaps: list[GapModel]
    disclaimer: str


class ReadingModel(BaseModel):
    """A composed reading; always cultural tradition."""

    title: str
    paragraphs: list[str]
    evidence: Evidence
    related: list[str]
    disclaimer: str


class CorrelationReadingModel(BaseModel):
    """A correlation described in words."""

    strength: Literal["none", "weak", "moderate", "strong"]
    direction: Literal["none", "positive", "negative"]
    text: str
    lag_text: str
    evidence: Evidence
    related: list[str]
    disclaimer: str


def _source_keys(sources: tuple[Source, ...]) -> list[str]:
    """Keys of cited sources."""
    return [source.key for source in sources]


def _section(section: Section) -> SectionModel:
    """Serialise a section."""
    return SectionModel(
        heading=section.heading,
        evidence=section.evidence,
        text=section.text,
        items=list(section.items),
        sources=_source_keys(section.sources),
    )


def _fact(fact: Fact) -> FactModel:
    """Serialise a fact."""
    return FactModel(
        label=fact.label,
        value=fact.value,
        evidence=fact.evidence,
        sources=_source_keys(fact.sources),
    )


def _summary(item: Entry) -> EntrySummaryModel:
    """Serialise an entry's summary."""
    return EntrySummaryModel(
        id=item.id,
        topic=item.topic,
        key=item.key,
        name=item.name,
        symbol=item.symbol,
        summary=item.summary,
        keywords=list(item.keywords),
        evidence=list(item.evidence),
    )


def _entry(item: Entry) -> EntryModel:
    """Serialise a full entry."""
    return EntryModel(
        **_summary(item).model_dump(),
        summary_evidence=item.summary_evidence,
        sections=[_section(section) for section in item.sections],
        facts=[_fact(fact) for fact in item.facts],
        related=list(item.related),
        corrections=list(item.corrections),
        sources=[
            SourceModel(key=source.key, citation=source.citation, url=source.url)
            for source in item.sources
        ],
        disclaimer=DISCLAIMER,
    )


def _reading(reading: Reading) -> ReadingModel:
    """Serialise a traditional reading."""
    return ReadingModel(
        title=reading.title,
        paragraphs=list(reading.paragraphs),
        evidence=Evidence.CULTURAL_TRADITION,
        related=list(reading.related),
        disclaimer=DISCLAIMER,
    )


@router.get("", response_model=IndexModel)
def library_index() -> IndexModel:
    """Topics with their entry counts, evidence classes, learning paths and gaps."""
    return IndexModel(
        topics=[
            TopicCountModel(topic=topic, count=count) for topic, count in topic_counts().items()
        ],
        evidence=[
            EvidenceModel(evidence=level, description=description)
            for level, description in EVIDENCE_DESCRIPTIONS.items()
        ],
        paths=[
            LearningPathModel(
                key=path.key,
                name=path.name,
                description=path.description,
                steps=[LearningStepModel(topic=step.topic, key=step.key) for step in path.steps],
            )
            for path in LEARNING_PATHS
        ],
        gaps=[GapModel(topic=gap.topic, key=gap.key, name=gap.name) for gap in gaps()],
        disclaimer=DISCLAIMER,
    )


@router.get("/entries", response_model=EntryListModel)
def list_entries(
    topic: Annotated[Topic | None, Query()] = None,
    q: Annotated[str | None, Query(min_length=2, max_length=MAX_QUERY_LENGTH)] = None,
) -> EntryListModel:
    """Entries of ``topic`` (all topics by default) matching every term of ``q``."""
    return EntryListModel(
        topic=topic,
        query=q,
        entries=[_summary(item) for item in search(q, topic)],
        disclaimer=DISCLAIMER,
    )


@router.get("/entries/{topic}/{key}", response_model=EntryModel)
def get_entry(topic: Topic, key: str) -> EntryModel:
    """One entry in full; keys accept spaces, hyphens and capitals."""
    item = entry(topic, key)
    if item is None:
        raise HTTPException(status_code=404, detail=f"no {topic.value} entry '{key}'")
    return _entry(item)


@router.get("/readings/placement", response_model=ReadingModel)
def placement_reading(
    body: Annotated[ReadableBody, Query()],
    sign: Annotated[ZodiacSign, Query()],
    house: Annotated[int | None, Query(ge=1, le=12)] = None,
) -> ReadingModel:
    """Traditional reading of a body in a sign, and in a house when one is given."""
    return _reading(read_placement(Planet(body), sign, house))


@router.get("/readings/aspect", response_model=ReadingModel)
def aspect_reading(
    body1: Annotated[ReadableBody, Query()],
    body2: Annotated[ReadableBody, Query()],
    aspect: Annotated[ReadableAspect, Query()],
) -> ReadingModel:
    """Traditional reading of an aspect between two different bodies."""
    if body1 == body2:
        raise HTTPException(status_code=422, detail="body1 and body2 must differ")
    return _reading(read_aspect(Planet(body1), Planet(body2), aspect))


@router.get("/readings/correlation", response_model=CorrelationReadingModel)
def correlation_reading(
    signal_a: Annotated[str, Query(min_length=1, max_length=MAX_SIGNAL_NAME_LENGTH)],
    signal_b: Annotated[str, Query(min_length=1, max_length=MAX_SIGNAL_NAME_LENGTH)],
    r: Annotated[float, Query(ge=-1.0, le=1.0, allow_inf_nan=False)],
    lag: Annotated[float, Query(ge=-MAX_LAG, le=MAX_LAG, allow_inf_nan=False)] = 0.0,
    unit: Annotated[LagUnit, Query()] = "seconds",
) -> CorrelationReadingModel:
    """A correlation coefficient between two signals described in words; positive lag means
    ``signal_a`` leads."""
    reading = read_correlation(signal_a, signal_b, r, lag, unit)
    return CorrelationReadingModel(
        strength=reading.strength.value,
        direction=reading.direction.value,
        text=reading.text,
        lag_text=reading.lag_text,
        evidence=Evidence.MATHEMATICS,
        related=list(reading.related),
        disclaimer=DISCLAIMER,
    )
