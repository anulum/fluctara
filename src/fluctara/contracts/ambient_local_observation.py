# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded-interval probe observation contracts
"""Say what a bounded interval of a capture observed, and what it could not.

The whole-capture probe scales its own frequency tolerance by the length it is
given, so a short interval passes it against a limit that carries no
information. A transition is short by nature and a beat measured in hertz needs
seconds to be seen at all, so a spectral figure taken from a transition would
assert periods nothing observed.

These models mirror the native `ObservationInterval` and `LocalProbeObservation`
exactly, including the field that makes the refusal legible: `spectral` is absent
when the interval could not carry the estimate, and `required_frames` says how
long it would have had to be.
"""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SafeFrame = Annotated[int, Field(strict=True, ge=0, le=2**53 - 1)]

#: Whole cycles a bounded interval must contain before a cycle-dependent
#: estimate may be reported from it. Mirrors `MIN_OBSERVED_CYCLES` in the native
#: crate; the two must not drift apart, so the value is asserted by test.
MIN_OBSERVED_CYCLES = 4.0


class ObservationInterval(BaseModel):
    """One bounded interval of a capture, named so evidence says where it looked."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    label: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")
    start_frame: SafeFrame
    frame_count: int = Field(ge=1, le=40 * 48_000)

    @model_validator(mode="after")
    def validate_interval(self) -> Self:
        """Keep the interval inside the frame range the engine can address."""
        if self.start_frame + self.frame_count > 2**53 - 1:
            raise ValueError("observation interval exceeds the safe frame range")
        return self


class ProbeObservation(BaseModel):
    """The native probe's own verdict, carried verbatim.

    Extra fields are permitted here alone: this mirrors a native structure that
    may gain measurements, and refusing an unknown one would make a newer engine
    unreadable rather than merely unfamiliar.
    """

    model_config = ConfigDict(extra="allow", frozen=True)
    probe_id: str
    passed: bool
    reconstruction_max_abs_error: float
    spectral_margin_db: float
    required_spectral_margin_db: float


class LocalSignalChecks(BaseModel):
    """Measures that hold at any interval length, because none assumes a period.

    A transition is refused a spectrum, and that must not leave it with nothing
    to say. Peaks bound headroom; the largest per-sample step finds a
    discontinuity, which is what a mis-scheduled crossfade sounds like; and
    `excess_step` says whether the reconstruction introduced one the reference
    does not have.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    peak_abs_carrier: float = Field(ge=0)
    peak_abs_reconstructed: float = Field(ge=0)
    max_sample_step_carrier: float = Field(ge=0)
    max_sample_step_reconstructed: float = Field(ge=0)
    #: Positive means the reconstruction is less smooth than what it reproduces.
    excess_step: float


class LocalProbeObservation(BaseModel):
    """What one probe observed over one bounded interval."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    probe_id: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=64)
    start_frame: SafeFrame
    frame_count: int = Field(ge=1)
    #: Sample-wise, and therefore valid at any interval length.
    reconstruction_max_abs_error: float
    #: The cycle this probe's kind depends on, when it has one.
    cycle_hz: float | None = None
    #: Frames the interval would have needed to carry the spectral estimate.
    required_frames: int = Field(ge=1)
    #: Exact measures that hold at any length, so a refused interval still
    #: reports something true.
    local: LocalSignalChecks
    #: Absent when the interval was too short to have earned it.
    spectral: ProbeObservation | None = None

    @model_validator(mode="after")
    def validate_observation(self) -> Self:
        """Refuse an observation that claims more than its own length allows.

        This is the whole point of the contract. A spectral figure present on an
        interval shorter than `required_frames` is exactly the fabrication the
        native side refuses to produce, and it must not be reachable by writing
        the JSON by hand either.
        """
        if self.spectral is not None and self.frame_count < self.required_frames:
            raise ValueError("spectral observation present on an interval shorter than it requires")
        if self.spectral is None and self.frame_count >= self.required_frames:
            raise ValueError("spectral observation missing from an interval long enough for it")
        return self

    @property
    def carries_spectral_evidence(self) -> bool:
        """Return whether this interval was long enough to observe its cycle."""
        return self.spectral is not None


class LocalObservationReport(BaseModel):
    """One evidence document: the intervals observed and the run they came from.

    Published as `fluctara.ambient-local-observations.v1`, so it carries a
    generated JSON Schema in `schemas/` like every other published version. The
    envelope records whether a bed was present because a spectral margin
    measured against silence is a different claim from one measured against a
    masker, and the observations alone cannot say which happened.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["fluctara.ambient-local-observations.v1"]
    sample_rate_hz: int
    frames: int = Field(ge=1, le=40 * 48_000)
    bed_present: bool
    observations: tuple[LocalProbeObservation, ...] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def validate_report(self) -> Self:
        """Keep every interval inside the run it claims to describe."""
        if self.sample_rate_hz not in (44_100, 48_000):
            raise ValueError("unsupported observation sample rate")
        for observation in self.observations:
            if observation.start_frame + observation.frame_count > self.frames:
                raise ValueError(
                    f"interval {observation.label!r} leaves the {self.frames} captured frames"
                )
        labels = {observation.label for observation in self.observations}
        if len(labels) != len(self.observations):
            raise ValueError("duplicate observation label")
        return self
