# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Channel film timelines
"""Deterministic timelines for the oscillator film and app-first trailer."""

from __future__ import annotations

from dataclasses import dataclass
from math import cos, sin, sqrt

BASE_PHASES = (0.0, 1.8, 3.6, 5.2)
BASE_FREQUENCIES = (0.70, 1.10, 0.90, 1.30)


class TimelineError(ValueError):
    """A film profile or frame request that cannot be rendered."""


@dataclass(frozen=True)
class CaptionCue:
    """One timed text or non-speech cue.

    Parameters
    ----------
    start_s:
        Cue start in seconds from the first frame.
    end_s:
        Cue end in seconds from the first frame.
    text:
        Edited English caption text.
    """

    start_s: float
    end_s: float
    text: str

    def __post_init__(self) -> None:
        if self.start_s < 0 or self.end_s <= self.start_s:
            raise TimelineError("a caption must occupy a positive time interval")
        if not self.text.strip():
            raise TimelineError("a caption must contain text")


@dataclass(frozen=True)
class FilmProfile:
    """Dimensions, timing, identity and editorial cues for one local film."""

    slug: str
    title: str
    status_label: str
    width: int
    height: int
    frame_rate: int
    duration_s: float
    captions: tuple[CaptionCue, ...]
    vertical: bool = False

    def __post_init__(self) -> None:
        if not self.slug or any(char.isspace() for char in self.slug):
            raise TimelineError("a film slug must be non-empty and contain no spaces")
        if not self.title.strip() or not self.status_label.strip():
            raise TimelineError("a film needs a title and status label")
        if self.width < 64 or self.height < 64:
            raise TimelineError("a film frame must be at least 64 pixels on each axis")
        if self.frame_rate not in (24, 25, 30, 50, 60):
            raise TimelineError("a film must use a permitted native frame rate")
        if self.duration_s <= 0:
            raise TimelineError("a film duration must be positive")
        if bool(self.height > self.width) != self.vertical:
            raise TimelineError("the vertical flag must match the frame orientation")
        if any(cue.end_s > self.duration_s for cue in self.captions):
            raise TimelineError("a caption cannot extend beyond the film")
        if any(
            current.end_s > following.start_s
            for current, following in zip(self.captions, self.captions[1:], strict=False)
        ):
            raise TimelineError("captions must be chronological and non-overlapping")

    @property
    def frame_count(self) -> int:
        """Return the exact number of progressive frames."""

        return int(round(self.duration_s * self.frame_rate))


@dataclass(frozen=True)
class OscillatorFrame:
    """Mathematical state shown in one rendered frame."""

    time_s: float
    phases: tuple[float, float, float, float]
    order_parameter: float
    coherence_control: float


def _cue(
    start_s: float,
    end_s: float,
    text: str,
    duration_s: float,
    source_duration_s: float,
) -> CaptionCue:
    scale = duration_s / source_duration_s
    return CaptionCue(start_s * scale, end_s * scale, text)


def four_oscillator_profile(
    *,
    width: int = 1920,
    height: int = 1080,
    frame_rate: int = 30,
    duration_s: float = 180.0,
) -> FilmProfile:
    """Return the public oscillator-film profile or a shorter verification profile."""

    if duration_s < 2.0:
        raise TimelineError("the oscillator film needs at least two seconds")
    cues = (
        _cue(
            0.0,
            8.0,
            "[Soft generated tone] Four oscillators, one order parameter.",
            duration_s,
            180.0,
        ),
        _cue(
            8.0,
            28.0,
            "R is the magnitude of the mean phase vector. It ranges from zero to one.",
            duration_s,
            180.0,
        ),
        _cue(
            28.0,
            70.0,
            "Separated phases point in different directions, so their vectors largely cancel.",
            duration_s,
            180.0,
        ),
        _cue(
            70.0,
            145.0,
            "The illustrative control moves the four phases toward one another. "
            "R is recomputed from the phases in every frame.",
            duration_s,
            180.0,
        ),
        _cue(
            145.0,
            174.0,
            "When the phase vectors align, their mean has a larger magnitude.",
            duration_s,
            180.0,
        ),
        _cue(
            174.0,
            180.0,
            "This is a mathematical illustration, not EEG and not a brain measurement.",
            duration_s,
            180.0,
        ),
    )
    return FilmProfile(
        slug="four-oscillators-one-order-parameter",
        title="Four Oscillators, One Order Parameter",
        status_label="MATHEMATICAL ILLUSTRATION",
        width=width,
        height=height,
        frame_rate=frame_rate,
        duration_s=duration_s,
        captions=tuple(dict.fromkeys(cues)),
    )


def app_trailer_profile(
    *,
    vertical: bool = False,
    frame_rate: int = 30,
    duration_s: float | None = None,
) -> FilmProfile:
    """Return the app-first trailer profile for 16:9 or a distinct 9:16 cut."""

    resolved_duration = duration_s if duration_s is not None else (45.0 if vertical else 60.0)
    if resolved_duration < 2.0:
        raise TimelineError("the trailer needs at least two seconds")
    width, height = (1080, 1920) if vertical else (1920, 1080)
    cues = (
        _cue(
            0.0,
            6.0,
            "[Soft generated tone] Fluctara makes a signal inspectable.",
            resolved_duration,
            60.0,
        ),
        _cue(
            6.0,
            28.0,
            "Choose a session, inspect its phases and declared limits, "
            "then run it in the application.",
            resolved_duration,
            60.0,
        ),
        _cue(
            28.0,
            43.0,
            "Mathematical and computational forms show how parameters become visible structure.",
            resolved_duration,
            60.0,
        ),
        _cue(
            43.0,
            54.0,
            "Prebuilt programmes are the simpler supplementary path, not the main product.",
            resolved_duration,
            60.0,
        ),
        _cue(
            54.0,
            60.0,
            "Open the application. Inspect the evidence. Keep the boundary visible.",
            resolved_duration,
            60.0,
        ),
    )
    return FilmProfile(
        slug=("what-fluctara-actually-is-short" if vertical else "what-fluctara-actually-is"),
        title="What Fluctara Actually Is",
        status_label="APPLICATION DEMONSTRATION",
        width=width,
        height=height,
        frame_rate=frame_rate,
        duration_s=resolved_duration,
        captions=tuple(dict.fromkeys(cues)),
        vertical=vertical,
    )


def coherence_control(time_s: float, duration_s: float) -> float:
    """Return the landing-model control value for a film time."""

    if time_s < 0 or time_s > duration_s:
        raise TimelineError("frame time must lie within the film")
    start = duration_s * 0.20
    end = duration_s * 0.82
    if time_s <= start:
        return 0.12
    if time_s >= end:
        return 0.92
    x = (time_s - start) / (end - start)
    eased = x * x * (3.0 - 2.0 * x)
    return 0.12 + 0.80 * eased


def order_parameter(phases: tuple[float, ...]) -> float:
    """Return the magnitude of the mean phase vector for non-empty phases."""

    if not phases:
        raise TimelineError("the order parameter needs at least one phase")
    real = sum(cos(value) for value in phases) / len(phases)
    imaginary = sum(sin(value) for value in phases) / len(phases)
    return sqrt(real * real + imaginary * imaginary)


def oscillator_frame(frame_index: int, profile: FilmProfile) -> OscillatorFrame:
    """Return the exact mathematical state for one progressive frame."""

    if frame_index < 0 or frame_index >= profile.frame_count:
        raise TimelineError("frame index lies outside the film")
    time_s = frame_index / profile.frame_rate
    control = coherence_control(time_s, profile.duration_s)
    shared = time_s * BASE_FREQUENCIES[0]
    phases = tuple(
        shared + (1.0 - control) * (BASE_PHASES[index] + time_s * (frequency - BASE_FREQUENCIES[0]))
        for index, frequency in enumerate(BASE_FREQUENCIES)
    )
    typed_phases = (phases[0], phases[1], phases[2], phases[3])
    return OscillatorFrame(
        time_s=time_s,
        phases=typed_phases,
        order_parameter=order_parameter(typed_phases),
        coherence_control=control,
    )


def srt_timestamp(seconds: float) -> str:
    """Return an SRT timestamp without reading the system clock."""

    if seconds < 0:
        raise TimelineError("an SRT timestamp cannot be negative")
    milliseconds = int(round(seconds * 1000.0))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d},{millis:03d}"


def captions_as_srt(profile: FilmProfile) -> str:
    """Return the edited UTF-8 SRT file for a film profile."""

    blocks = [
        f"{index}\n{srt_timestamp(cue.start_s)} --> {srt_timestamp(cue.end_s)}\n{cue.text}"
        for index, cue in enumerate(profile.captions, start=1)
    ]
    return "\n\n".join(blocks) + "\n"


def captions_as_transcript(profile: FilmProfile) -> str:
    """Return a plain English transcript with status and timing."""

    lines = [
        profile.title,
        "=" * len(profile.title),
        "",
        f"Status: {profile.status_label}",
        "",
    ]
    lines.extend(f"[{srt_timestamp(cue.start_s)[:-4]}] {cue.text}" for cue in profile.captions)
    lines.extend(
        (
            "",
            "Platform note: video-platform transcoding and the viewer's "
            "playback chain change the delivered signal.",
            "",
        )
    )
    return "\n".join(lines)
