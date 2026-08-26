# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Experimental Lab contracts
"""Strict contracts for private, explicitly exploratory COSMIC work."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.cosmic.sonification import SonificationCompileRequest

LAB_SCHEMA = "fluctara.cosmic-lab-exploration.v1"
LAB_EVIDENCE_LABEL = "exploratory_not_validated"
LAB_MAX_POINTS = 64
LAB_MAX_RENDER_FRAMES = 480_000

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]*$"),
]


class StrictModel(BaseModel):
    """Reject undeclared fields across the Lab write surface."""

    model_config = ConfigDict(extra="forbid")


class LabAnnotationKind(StrEnum):
    """User-authored exploratory annotation categories."""

    NOTE = "note"
    OBSERVATION = "observation"
    LIMITATION = "limitation"


class LabHypothesis(StrictModel):
    """A falsifiable question with an explicit uncertainty boundary."""

    question: str = Field(min_length=1, max_length=500)
    rationale: str = Field(min_length=1, max_length=2_000)
    falsification: str = Field(min_length=1, max_length=1_000)
    limitations: str = Field(min_length=1, max_length=2_000)

    @field_validator("question", "rationale", "falsification", "limitations")
    @classmethod
    def normalise_text(cls, value: str) -> str:
        """Trim text and reject values that contain only whitespace."""

        value = value.strip()
        if not value:
            raise ValueError("hypothesis text cannot be blank")
        return value


class LabAnnotation(StrictModel):
    """One bounded note retained inside an immutable exploration revision."""

    annotation_id: Identifier
    kind: LabAnnotationKind
    text: str = Field(min_length=1, max_length=2_000)
    observed_at: datetime

    @field_validator("text")
    @classmethod
    def normalise_text(cls, value: str) -> str:
        """Trim annotation text and reject whitespace-only notes."""

        value = value.strip()
        if not value:
            raise ValueError("annotation text cannot be blank")
        return value


class LabExplorationContent(StrictModel):
    """Exact user content retained in each immutable Lab revision."""

    title: str = Field(min_length=1, max_length=160)
    hypothesis: LabHypothesis
    sonification_request: SonificationCompileRequest
    annotations: tuple[LabAnnotation, ...] = Field(default_factory=tuple, max_length=32)

    @field_validator("title")
    @classmethod
    def normalise_title(cls, value: str) -> str:
        """Trim the title and reject whitespace-only labels."""

        value = value.strip()
        if not value:
            raise ValueError("title cannot be blank")
        return value

    @model_validator(mode="after")
    def enforce_lab_resource_budget(self) -> Self:
        """Apply the Lab-specific point and render ceilings."""

        point_count = len(self.sonification_request.dataset.points)
        if point_count > LAB_MAX_POINTS:
            raise ValueError(f"Lab datasets may contain at most {LAB_MAX_POINTS} points")
        frames = point_count * self.sonification_request.config.frames_per_point
        if frames > LAB_MAX_RENDER_FRAMES:
            raise ValueError(f"Lab audition exceeds {LAB_MAX_RENDER_FRAMES} frames")
        return self


class LabExplorationCreate(StrictModel):
    """Idempotent creation input for one private exploration."""

    idempotency_key: Identifier
    content: LabExplorationContent


class LabExplorationRevise(StrictModel):
    """Idempotent replacement content appended as a new revision."""

    idempotency_key: Identifier
    content: LabExplorationContent


class LabExplorationSnapshot(StrictModel):
    """Encrypted immutable payload for one exact exploration revision."""

    schema_id: Literal["fluctara.cosmic-lab-exploration.v1"] = "fluctara.cosmic-lab-exploration.v1"
    evidence_label: Literal["exploratory_not_validated"] = "exploratory_not_validated"
    content: LabExplorationContent


class LabExploration(StrictModel):
    """Owner-visible current exploration without its internal owner identifier."""

    exploration_id: Identifier
    revision: int = Field(ge=1)
    revision_count: int = Field(ge=1)
    snapshot: LabExplorationSnapshot
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: datetime
    updated_at: datetime
    promotion_allowed: Literal[False] = False
    public_sharing_allowed: Literal[False] = False
    authority: Literal[
        "private exploration only; review is required before any claim or product use"
    ] = "private exploration only; review is required before any claim or product use"


class LabExplorationPage(StrictModel):
    """Bounded owner-only exploration list."""

    items: tuple[LabExploration, ...]
    count: int = Field(ge=0)


class LabDeletionRequest(StrictModel):
    """Idempotent optimistic deletion input."""

    idempotency_key: Identifier
    expected_revision: int = Field(ge=1)


class LabDeletionResult(StrictModel):
    """Value-free confirmation that encrypted Lab content was erased."""

    exploration_id: Identifier
    deleted: Literal[True] = True
    deleted_revisions: int = Field(ge=1)
    final_content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    deleted_at: datetime
    retained_boundary: Literal[
        "value-free deletion evidence only; no hypothesis, dataset, mapping or annotation retained"
    ] = "value-free deletion evidence only; no hypothesis, dataset, mapping or annotation retained"


__all__ = [
    "LAB_EVIDENCE_LABEL",
    "LAB_MAX_POINTS",
    "LAB_MAX_RENDER_FRAMES",
    "LAB_SCHEMA",
    "LabAnnotation",
    "LabAnnotationKind",
    "LabDeletionRequest",
    "LabDeletionResult",
    "LabExploration",
    "LabExplorationContent",
    "LabExplorationCreate",
    "LabExplorationPage",
    "LabExplorationRevise",
    "LabExplorationSnapshot",
    "LabHypothesis",
]
