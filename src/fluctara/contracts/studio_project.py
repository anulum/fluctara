# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Portable Studio project content contracts
"""Describe retained Studio settings without granting rendering or source access."""

import hashlib
import json
import math
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from fluctara.contracts.studio_timeline import PortableStudioTimeline, StudioTimelineContent
from fluctara.contracts.workspace_reference import WorkspaceReference

Generator = Literal[
    "binaural", "isochronic", "noise", "chaos", "binaural/chaos", "isochronic/chaos"
]


def _json_vector(value: object) -> object:
    """Accept a JSON vector without coercing its strict scalar coordinates."""
    return tuple(value) if isinstance(value, list) else value


Coordinate = StrictInt | StrictFloat
InitialState = Annotated[tuple[Coordinate, Coordinate, Coordinate], BeforeValidator(_json_vector)]
Parameter = StrictInt | StrictFloat | StrictStr | InitialState
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
RequestKey = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")]


class StudioSettings(BaseModel):
    """Retain scalar parameters and an optional three-coordinate initial state.

    The API must validate these values against the actual generator request model
    before saving or rendering. This storage contract does not duplicate its limits.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    generator_schema: Literal["audio-generators.v1"] = "audio-generators.v1"
    generator: Generator
    parameters: Annotated[dict[str, Parameter], Field(min_length=1, max_length=64)]

    @field_validator("parameters")
    @classmethod
    def finite_parameters(cls, values: dict[str, Parameter]) -> dict[str, Parameter]:
        """Reject nonportable values; only initial_state can carry three coordinates."""
        for key, value in values.items():
            if not key or len(key) > 128:
                raise ValueError("invalid generator parameter name")
            try:
                key.encode("utf-8")
                if isinstance(value, str):
                    value.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise ValueError("generator text must be valid UTF-8") from exc
            if isinstance(value, tuple) and key != "initial_state":
                raise ValueError("only initial_state accepts a coordinate vector")
            scalars = value if isinstance(value, tuple) else (value,)
            for scalar in scalars:
                if isinstance(scalar, str):
                    if len(scalar) > 256:
                        raise ValueError("generator parameter string is too long")
                elif (
                    isinstance(scalar, int) or (isinstance(scalar, float) and scalar.is_integer())
                ) and abs(scalar) > 9_007_199_254_740_991:
                    raise ValueError(
                        "generator integer must be exactly representable in the browser"
                    )
                elif isinstance(scalar, float) and not math.isfinite(scalar):
                    raise ValueError("generator parameter must be finite")
        return values


class StudioProjectContent(BaseModel):
    """Project content, independent of owner, mutable head and render-attempt number."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    schema_version: Literal["fluctara.studio-project.v1"] = "fluctara.studio-project.v1"
    title: Annotated[str, Field(min_length=1, max_length=160)]
    settings: StudioSettings
    source_refs: Annotated[tuple[WorkspaceReference, ...], Field(max_length=32)] = ()

    @field_validator("source_refs", mode="before")
    @classmethod
    def json_source_refs(cls, value: object) -> object:
        """Accept JSON arrays while retaining immutable, strictly validated references."""
        return tuple(value) if isinstance(value, list) else value

    @field_validator("title")
    @classmethod
    def visible_title(cls, value: str) -> str:
        """Store a trimmed, nonempty title without control characters."""
        value = value.strip()
        if not value or any(ord(character) < 32 for character in value):
            raise ValueError("project title must contain visible text")
        return value


def studio_content_json(content: StudioProjectContent) -> str:
    """Serialize exact portable UTF-8 content; clients hash this text without reencoding.

    Parameters
    ----------
    content : StudioProjectContent
        Studio document to serialise.

    Returns
    -------
    str
        Sorted compact JSON. Keeping the serialized text in the envelope avoids
        differences between Python and JavaScript numeric formatting.
    """
    return json.dumps(
        content.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


class PortableStudioProject(BaseModel):
    """Versioned exact content envelope; its digest is integrity, never ownership."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    schema_version: Literal["fluctara.studio-export.v1"] = "fluctara.studio-export.v1"
    content_json: Annotated[str, Field(min_length=1, max_length=65536)]
    sha256: Digest

    @model_validator(mode="after")
    def validate_content(self) -> Self:
        """Reject altered, unsupported or noncanonical content before import."""
        if hashlib.sha256(self.content_json.encode("utf-8")).hexdigest() != self.sha256:
            raise ValueError("project content digest does not match")
        content = StudioProjectContent.model_validate_json(self.content_json)
        if studio_content_json(content) != self.content_json:
            raise ValueError("project content is not canonical")
        return self

    @classmethod
    def from_content(cls, content: StudioProjectContent) -> PortableStudioProject:
        """Create an envelope from validated content without embedding account identity."""
        serialized = studio_content_json(content)
        return cls(
            content_json=serialized,
            sha256=hashlib.sha256(serialized.encode("utf-8")).hexdigest(),
        )

    def content(self) -> StudioProjectContent:
        """Decode previously verified content for validation by the domain owner."""
        return StudioProjectContent.model_validate_json(self.content_json)


def _content_version(value: object) -> object:
    """Preserve historical v1 requests that relied on the original default version."""
    if isinstance(value, dict) and "schema_version" not in value:
        return {**value, "schema_version": "fluctara.studio-project.v1"}
    return value


def _portable_version(value: object) -> object:
    """Preserve the original envelope default while refusing explicit unknown versions."""
    if isinstance(value, dict) and "schema_version" not in value:
        return {**value, "schema_version": "fluctara.studio-export.v1"}
    return value


StudioDocument = Annotated[
    StudioProjectContent | StudioTimelineContent,
    Field(discriminator="schema_version"),
    BeforeValidator(_content_version),
]
PortableStudioDocument = Annotated[
    PortableStudioProject | PortableStudioTimeline,
    Field(discriminator="schema_version"),
    BeforeValidator(_portable_version),
]


class CreateStudioProject(BaseModel):
    """Create one caller-owned project with a replay-safe client operation identity."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    idempotency_key: RequestKey
    content: StudioDocument


class ReviseStudioProject(CreateStudioProject):
    """Append a revision only if the caller's observed mutable head still matches."""

    expected_revision: Annotated[int, Field(ge=1, le=9_007_199_254_740_991)]


class DeleteStudioProject(BaseModel):
    """Delete only the observed revision; replay identity is scoped to this project."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    idempotency_key: RequestKey
    expected_revision: Annotated[int, Field(ge=1, le=9_007_199_254_740_991)]


class ImportStudioProject(BaseModel):
    """Import a verified portable document as a new owner-scoped project."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    idempotency_key: RequestKey
    portable: PortableStudioDocument


def portable_studio_document(
    content: StudioProjectContent | StudioTimelineContent,
) -> PortableStudioProject | PortableStudioTimeline:
    """Export content under its matching integrity envelope.

    Parameters
    ----------
    content : StudioProjectContent | StudioTimelineContent
        Supported generator project or independent carrier composition.

    Returns
    -------
    PortableStudioProject | PortableStudioTimeline
        Matching versioned envelope containing canonical text and its digest.

    Notes
    -----
    ``ValueError`` — Content violates its portable serialization or byte-budget
    contract.
    """
    if isinstance(content, StudioTimelineContent):
        return PortableStudioTimeline.from_content(content)
    return PortableStudioProject.from_content(content)
