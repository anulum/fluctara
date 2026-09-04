# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ambient binary playback contracts
"""Bounded mono float32 packets; JSON metadata precedes raw PCM bytes."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SafeFrame = Annotated[int, Field(strict=True, ge=0, le=2**53 - 1)]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
AMBIENT_CHUNK_PATH = "/api/v1/audio/ambient/chunks"
MAX_HEADER_BYTES = 65_536


class AmbientInterval(BaseModel):
    """Immutable source interval and browser-owned correlation identity."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        json_schema_extra={
            "allOf": [
                {
                    "if": {"properties": {"sample_rate_hz": {"const": 44100}}},
                    "then": {"properties": {"frame_count": {"maximum": 88200}}},
                }
            ],
        },
    )
    source_id: str = Field(min_length=1, max_length=80, pattern=r"^[a-z0-9-]+$")
    source_version: str = Field(min_length=1, max_length=32, pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    sample_rate_hz: int = Field(json_schema_extra={"enum": [44_100, 48_000]})
    start_frame: SafeFrame
    frame_count: int = Field(ge=1, le=96_000)
    request_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    playback_epoch: SafeFrame
    selection_revision: SafeFrame

    @model_validator(mode="after")
    def validate_interval(self) -> Self:
        """Reject unsupported rates and allocations exceeding two seconds."""
        if self.sample_rate_hz not in (44_100, 48_000):
            raise ValueError("unsupported ambient sample rate")
        if self.frame_count > 2 * self.sample_rate_hz:
            raise ValueError("ambient interval exceeds two seconds")
        if self.start_frame + self.frame_count > 2**53 - 1:
            raise ValueError("ambient interval exceeds safe frame range")
        return self


class AmbientChunkRequest(AmbientInterval):
    """Versioned request; clients cannot override the source seed."""

    schema_version: Literal["fluctara.ambient-chunk-request.v1"]


class AmbientChunkHeader(AmbientInterval):
    """Wire metadata bound to one native mono interval and raw payload hash."""

    schema_version: Literal["fluctara.ambient-chunk.v1"]
    kind: Literal["rain", "forest", "stream", "ocean", "wind", "fire", "night"]
    seed: str = Field(pattern=r"^[0-9]{1,20}$")
    generator_version: str = Field(min_length=1, max_length=80)
    approved_use_window_seconds: int = Field(ge=1)
    channels: Literal[1]
    encoding: Literal["f32le"]
    pcm_sha256: Digest
    source_manifest_sha256: Digest
