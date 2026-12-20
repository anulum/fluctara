# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frozen audiovisual scene clocks and delivery settings
"""Bind reviewed server figures to exact original audio-frame coordinates.

These scenes use the existing programme field renderer. They do not stand in
for the live canvas analyser or its artistic point model. Field turns describe
decorative geometry, never a calibrated brightness or neurological rate.
"""

from __future__ import annotations

from fractions import Fraction
from itertools import pairwise
from math import gcd, pi
from typing import Annotated, Literal, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from fluctara.audiovisual.programme_video_visuals import FIGURE_COLOURS
from fluctara.visualization.vocabulary import RenderPath, SaleState, figure

AUDIOVISUAL_MANIFEST_SCHEMA = "fluctara.studio-audiovisual-export.v1"
AUDIOVISUAL_RECEIPT_SCHEMA = "fluctara.studio-audiovisual-export-receipt.v1"
AUDIOVISUAL_RENDERER = "fluctara.studio-field-video-renderer.v1"
FIELD_TURN_SECONDS = 16
MINIMUM_VIDEO_WIDTH = 640
MINIMUM_VIDEO_HEIGHT = 360
AAC_SAMPLE_RATES = frozenset(
    {8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000, 64000, 88200, 96000}
)


def _integer(value: object) -> object:
    """Require a whole-number literal before a precision comparison can coerce it."""
    if type(value) is not int:
        raise ValueError("Audiovisual master precision must be an integer")
    return value


class VideoFrameRate(BaseModel):
    """Reduced rational progressive frames per second, between one and sixty."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    numerator: Annotated[int, Field(ge=1, le=60000)] = 30
    denominator: Annotated[int, Field(ge=1, le=1001)] = 1

    @model_validator(mode="after")
    def reduced_rate(self) -> Self:
        """Refuse duplicate rational encodings and rates outside the rendering bound."""
        if (
            gcd(self.numerator, self.denominator) != 1
            or not self.denominator <= self.numerator <= 60 * self.denominator
        ):
            raise ValueError("Choose a reduced video rate between 1 and 60 frames per second")
        return self


class VideoSceneCue(BaseModel):
    """One reviewed figure and deterministic phase origin on the original audio clock.

    The unsigned seed supplies an initial turn fraction, seed / 2**32. It
    does not select a random drawing or qualify a live-only figure for sale.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    start_audio_frame: Annotated[int, Field(ge=0, le=192000 * 21600)] = 0
    figure: Annotated[str, Field(min_length=1, max_length=64)] = "spiral-right"
    seed: Annotated[int, Field(ge=0, le=2**32 - 1)] = 0

    @model_validator(mode="after")
    def supported_figure(self) -> Self:
        """Admit only an existing deliverable field with the exact reviewed palette."""
        item = figure(self.figure)
        if item.sale_state is not SaleState.DELIVERABLE:
            raise ValueError("This figure is not eligible for an audiovisual file")
        if item.render_path is not RenderPath.SERVER or self.figure not in FIGURE_COLOURS:
            raise ValueError("This figure has no equivalent audiovisual export preview")
        return self


class StudioVideoSettings(BaseModel):
    """Finite video dimensions, exact frame clock and ordered saved-input cues."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    width: Annotated[int, Field(ge=MINIMUM_VIDEO_WIDTH, le=1920)] = 1280
    height: Annotated[int, Field(ge=MINIMUM_VIDEO_HEIGHT, le=1080)] = 720
    frame_rate: VideoFrameRate = Field(default_factory=VideoFrameRate)
    scenes: Annotated[list[VideoSceneCue], Field(min_length=1, max_length=64)] = Field(
        default_factory=lambda: [VideoSceneCue()]
    )

    @model_validator(mode="after")
    def ordered_even_frames(self) -> Self:
        """Require codec-compatible dimensions and unambiguous increasing cue boundaries."""
        if self.width % 2 or self.height % 2:
            raise ValueError("Audiovisual dimensions must be even")
        if self.scenes[0].start_audio_frame != 0 or any(
            left.start_audio_frame >= right.start_audio_frame
            for left, right in pairwise(self.scenes)
        ):
            raise ValueError("Visual cues must start at frame zero and strictly increase")
        return self

    def validate_audio(self, frame_count: int, sample_rate_hz: int) -> None:
        """Refuse cues outside the original master or a rate requiring AAC resampling.

        Parameters
        ----------
        frame_count : int
            Positive original stereo PCM frame count, at most six hours at 192 kHz.
        sample_rate_hz : int
            Original integer PCM samples per second, supported without resampling.

        Raises
        ------
        ValueError
            A cue is past the original master or the master clock is unsupported.
        """
        if (
            type(frame_count) is not int
            or not 1 <= frame_count <= 192000 * 21600
            or type(sample_rate_hz) is not int
            or sample_rate_hz not in AAC_SAMPLE_RATES
            or self.scenes[-1].start_audio_frame >= frame_count
        ):
            raise ValueError("Visual cues or codec sample rate differ from the original master")
        span = sample_rate_hz * self.frame_rate.denominator
        for index, cue in enumerate(self.scenes):
            first = (cue.start_audio_frame * self.frame_rate.numerator + span - 1) // span
            mapped = first * span // self.frame_rate.numerator
            end = (
                self.scenes[index + 1].start_audio_frame
                if index + 1 < len(self.scenes)
                else frame_count
            )
            if mapped >= end:
                raise ValueError("Every visual cue must reach an actual video frame")

    def video_frame_count(self, audio_frame_count: int, sample_rate_hz: int) -> int:
        """Return ceil(N*p/(R*q)) frames without rounding a rational clock to a float.

        Parameters
        ----------
        audio_frame_count : int
            Validated original stereo PCM frame count N.
        sample_rate_hz : int
            Validated original sample rate R in Hz.

        Returns
        -------
        int
            Progressive frame count spanning the entire original audio duration.

        Notes
        -----
        ``ValueError`` — The audio declaration or cue boundaries are unsupported.
        """
        self.validate_audio(audio_frame_count, sample_rate_hz)
        divisor = sample_rate_hz * self.frame_rate.denominator
        return (audio_frame_count * self.frame_rate.numerator + divisor - 1) // divisor

    def audio_frame(self, video_frame: int, audio_frame_count: int, sample_rate_hz: int) -> int:
        """Map an output frame to floor(k*R*q/p) on the immutable original audio clock.

        Parameters
        ----------
        video_frame : int
            Zero-based progressive output-frame index k.
        audio_frame_count : int
            Original stereo PCM frame count N.
        sample_rate_hz : int
            Original PCM samples per second R.

        Returns
        -------
        int
            Nonnegative original audio-frame index, bounded below N.

        Raises
        ------
        ValueError
            The output frame or original declaration lies outside the frozen plan.
        """
        count = self.video_frame_count(audio_frame_count, sample_rate_hz)
        if type(video_frame) is not int or not 0 <= video_frame < count:
            raise ValueError("Video frame lies outside the frozen audiovisual plan")
        return min(
            audio_frame_count - 1,
            video_frame * sample_rate_hz * self.frame_rate.denominator // self.frame_rate.numerator,
        )

    def scene_position(
        self, video_frame: int, audio_frame_count: int, sample_rate_hz: int
    ) -> tuple[VideoSceneCue, float]:
        """Reconstruct the exact selected cue and decorative field angle after any seek.

        Parameters
        ----------
        video_frame : int
            Zero-based output frame to reconstruct, independent of render history.
        audio_frame_count : int
            Immutable original stereo PCM frame count.
        sample_rate_hz : int
            Immutable original PCM sample rate in Hz.

        Returns
        -------
        VideoSceneCue
            Original cue selected at this position.
        float
            Field angle in radians modulo one turn.

        Notes
        -----
        ``ValueError`` — The requested frame or audio declaration is outside this plan.
        """
        audio_frame = self.audio_frame(video_frame, audio_frame_count, sample_rate_hz)
        cue = next(cue for cue in reversed(self.scenes) if cue.start_audio_frame <= audio_frame)
        turns = Fraction(cue.seed, 2**32) + Fraction(
            audio_frame - cue.start_audio_frame, sample_rate_hz * FIELD_TURN_SECONDS
        )
        return cue, float(turns % 1) * 2 * pi


class StudioAudiovisualSettings(BaseModel):
    """A complete review package, distinct from each existing standalone audio format."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    format: Literal["audiovisual"] = "audiovisual"
    bit_depth: Annotated[Literal[16, 24, 32], BeforeValidator(_integer)] = 24
    cycles: Annotated[int, Field(ge=1, le=32)] = 1
    video: StudioVideoSettings = Field(default_factory=StudioVideoSettings)


class AudiovisualFigureCapability(BaseModel):
    """An actual export renderer identifier and its owning vocabulary title."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    id: Annotated[str, Field(min_length=1, max_length=64)]
    title: Annotated[str, Field(min_length=1, max_length=160)]


class StudioAudiovisualCapabilities(BaseModel):
    """Current operator admission and actual server scenes, without execution rights."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    schema_version: Literal["fluctara.studio-audiovisual-capabilities.v1"] = (
        "fluctara.studio-audiovisual-capabilities.v1"
    )
    available: bool
    reason: Annotated[str, Field(min_length=1, max_length=256)]
    figures: Annotated[list[AudiovisualFigureCapability], Field(min_length=1, max_length=32)]
    minimum_width: int = MINIMUM_VIDEO_WIDTH
    minimum_height: int = MINIMUM_VIDEO_HEIGHT
    maximum_width: int = 1920
    maximum_height: int = 1080
    field_turn_seconds: int = FIELD_TURN_SECONDS
    maximum_package_bytes: Annotated[int, Field(ge=2**20, le=256 * 2**20)] = 256 * 2**20
