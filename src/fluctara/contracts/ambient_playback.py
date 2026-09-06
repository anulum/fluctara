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

from fluctara.contracts.ambient_scene import Milliseconds, SceneBody, TransitionCurve

SafeFrame = Annotated[int, Field(strict=True, ge=0, le=2**53 - 1)]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
AMBIENT_CHUNK_PATH = "/api/v1/audio/ambient/chunks"
MAX_HEADER_BYTES = 65_536

#: Quietest bed level the plan configuration language can express, in decibels.
#: Mirrors ``MIN_BED_GAIN_DB`` in the application's ``bed-adapter.ts``: below it
#: a bed is not quiet, it is off, and the configuration says so by omission.
MIN_BED_GAIN_DB = -60.0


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


class CarrierScene(BaseModel):
    """One scene of the carrier a bed would be mixed under.

    This is the plan as the *client declares it*, and it is the only description
    of the carrier the server gets. It is therefore treated as an assertion to
    reason from, never as a measurement: the request says what will be played,
    and admission answers whether a bed fits under that. A client that declares
    a quieter carrier than it plays gets a bed admitted against a plan it did not
    honour — which is why the declaration, not a client-computed peak, is what
    crosses the wire. There is nothing here for a client to assert about the
    *outcome*; the outcome is derived here, from the declaration, every time.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    duration_ms: Milliseconds = Field(ge=1)
    transition_in_ms: Milliseconds
    transition_curve: TransitionCurve
    body: SceneBody

    @model_validator(mode="after")
    def validate_scene(self) -> Self:
        """Keep the entry ramp inside the scene it belongs to."""
        if self.transition_in_ms > self.duration_ms:
            raise ValueError("scene entry transition exceeds its own duration")
        return self


class AmbientCarrier(BaseModel):
    """The whole carrier schedule a bed's admission is decided against.

    Bounded at 64 scenes rather than the 1,024 a plan window may attest. A window
    is written once for a capture; this rides every two-second chunk request, and
    a bound that costs nothing to a real plan keeps a hostile one from making the
    server walk a schedule far larger than any session it could describe.

    The scene sequence is a list where the plan-window contract uses a tuple. That
    contract is validated from raw bytes and can insist on an immutable sequence;
    this one is validated by the HTTP framework, which parses the body into Python
    objects first, and under strict mode a tuple field will not accept the list a
    JSON array becomes. `frozen` here means the fields cannot be reassigned, which
    is true, and not that the sequence is deeply immutable, which it is not.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    scenes: list[CarrierScene] = Field(min_length=1, max_length=64)
    loop: bool


class AmbientChunkRequestV2(AmbientInterval):
    """A chunk request that also declares what the bed will play under.

    v1 carries only the interval, which is why admission could never be decided
    server-side: nothing in it names the carrier or the level. This version adds
    both, so the peak ceiling is enforced where it cannot be edited out — the
    application's own `headroom.ts` reaches the same verdict, but a client is
    free not to run it.

    `bed_gain_db` is what the plan *asks for*, not what the client concluded it
    may have. The answer comes back in the chunk header.
    """

    schema_version: Literal["fluctara.ambient-chunk-request.v2"]
    carrier: AmbientCarrier
    bed_gain_db: float = Field(le=0, ge=MIN_BED_GAIN_DB, allow_inf_nan=False)


class AmbientChunkHeaderV2(AmbientInterval):
    """A chunk header that also carries the level the bed is admitted at.

    The v1 fields are restated rather than inherited. Narrowing the version
    literal in a subclass is not a subtype relation — a v2 header is not usable
    everywhere a v1 header is, and the type checker says so — while reordering
    v1's fields to share a common base would rewrite a schema that is already
    published for the sake of a private detail.

    Restating invites the copy to drift, so it is pinned:
    `test_the_v2_header_restates_v1_exactly` compares the two field by field,
    annotation and constraints included, and fails on any divergence other than
    the version literal and the one added field.

    `admitted_bed_gain_db` is at most the requested level and never above it.
    A clamp is not advice: the client applies this number, and a client that
    applies its own instead is playing a mix this header does not describe.
    """

    schema_version: Literal["fluctara.ambient-chunk.v2"]
    kind: Literal["rain", "forest", "stream", "ocean", "wind", "fire", "night"]
    seed: str = Field(pattern=r"^[0-9]{1,20}$")
    generator_version: str = Field(min_length=1, max_length=80)
    approved_use_window_seconds: int = Field(ge=1)
    channels: Literal[1]
    encoding: Literal["f32le"]
    pcm_sha256: Digest
    source_manifest_sha256: Digest
    admitted_bed_gain_db: float = Field(le=0, ge=MIN_BED_GAIN_DB, allow_inf_nan=False)


#: Either chunk request, resolved by the version it declares.
#:
#: A discriminated union rather than a permissive parse: an unknown
#: ``schema_version`` is refused outright, so a client one version ahead of the
#: server is told the request is unacceptable instead of having its extra fields
#: quietly dropped and a bed served that nothing enforced a level for.
AmbientChunkRequestVersion = Annotated[
    AmbientChunkRequest | AmbientChunkRequestV2,
    Field(discriminator="schema_version"),
]
