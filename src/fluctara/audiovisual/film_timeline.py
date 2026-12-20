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
from math import cos, isfinite, sin, sqrt

BASE_PHASES = (0.0, 1.8, 3.6, 5.2)
BASE_FREQUENCIES = (0.70, 1.10, 0.90, 1.30)


class TimelineError(ValueError):
    """A film profile or frame request that cannot be rendered."""


def _finite_number(value: float, label: str) -> float:
    """Require ``value`` to be a finite real number and not a ``bool``."""
    if isinstance(value, bool) or not isinstance(value, int | float) or not isfinite(value):
        raise TimelineError(f"{label} must be a finite number")
    return float(value)


def _strict_int(value: int, label: str) -> int:
    """Require ``value`` to be an integer and not a ``bool``."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TimelineError(f"{label} must be an integer")
    return value


@dataclass(frozen=True)
class CaptionCue:
    """One timed text or non-speech cue.

    Attributes
    ----------
    start_s : float
        Cue start in seconds from the first frame.
    end_s : float
        Cue end in seconds from the first frame.
    text : str
        Edited English caption text.
    """

    start_s: float
    end_s: float
    text: str

    def __post_init__(self) -> None:
        """Validate positive finite cue interval bounds and non-blank text."""
        start = _finite_number(self.start_s, "caption start_s")
        end = _finite_number(self.end_s, "caption end_s")
        if start < 0.0 or end <= start:
            raise TimelineError("a caption must occupy a positive time interval")
        if not isinstance(self.text, str) or not self.text.strip():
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
        """Validate film identity, dimensions, frame rate, orientation, and cues."""
        if (
            not isinstance(self.slug, str)
            or not self.slug
            or any(char.isspace() for char in self.slug)
        ):
            raise TimelineError("a film slug must be non-empty and contain no spaces")
        if (
            not isinstance(self.title, str)
            or not isinstance(self.status_label, str)
            or not self.title.strip()
            or not self.status_label.strip()
        ):
            raise TimelineError("a film needs a title and status label")
        width = _strict_int(self.width, "film width")
        height = _strict_int(self.height, "film height")
        if width < 64 or height < 64:
            raise TimelineError("a film frame must be at least 64 pixels on each axis")
        rate = _strict_int(self.frame_rate, "film frame_rate")
        if rate not in (24, 25, 30, 50, 60):
            raise TimelineError("a film must use a permitted native frame rate")
        duration = _finite_number(self.duration_s, "film duration_s")
        if duration <= 0.0:
            raise TimelineError("a film duration must be positive")
        if not isinstance(self.vertical, bool) or bool(height > width) != self.vertical:
            raise TimelineError("the vertical flag must match the frame orientation")
        if not isinstance(self.captions, tuple) or not all(
            isinstance(cue, CaptionCue) for cue in self.captions
        ):
            raise TimelineError("captions must be a tuple of CaptionCue entries")
        if any(cue.end_s > duration for cue in self.captions):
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
    """Scale one reference cue interval proportionally to ``duration_s``."""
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
    checked_duration = _finite_number(duration_s, "duration_s")
    if checked_duration < 2.0:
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
    if not isinstance(vertical, bool):
        raise TimelineError("vertical must be a boolean")
    resolved_duration = (
        _finite_number(duration_s, "duration_s")
        if duration_s is not None
        else (45.0 if vertical else 60.0)
    )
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
    checked_time = _finite_number(time_s, "time_s")
    checked_duration = _finite_number(duration_s, "duration_s")
    if checked_duration <= 0.0:
        raise TimelineError("film duration must be positive")
    if checked_time < 0.0 or checked_time > checked_duration:
        raise TimelineError("frame time must lie within the film")
    start = checked_duration * 0.20
    end = checked_duration * 0.82
    if checked_time <= start:
        return 0.12
    if checked_time >= end:
        return 0.92
    x = (checked_time - start) / (end - start)
    eased = x * x * (3.0 - 2.0 * x)
    return 0.12 + 0.80 * eased


def order_parameter(phases: tuple[float, ...]) -> float:
    """Return the magnitude of the mean phase vector for non-empty phases."""
    if not phases:
        raise TimelineError("the order parameter needs at least one phase")
    checked = tuple(_finite_number(value, "phase") for value in phases)
    real = sum(cos(value) for value in checked) / len(checked)
    imaginary = sum(sin(value) for value in checked) / len(checked)
    return sqrt(real * real + imaginary * imaginary)


def oscillator_frame(frame_index: int, profile: FilmProfile) -> OscillatorFrame:
    """Return the exact mathematical state for one progressive frame."""
    idx = _strict_int(frame_index, "frame_index")
    if idx < 0 or idx >= profile.frame_count:
        raise TimelineError("frame index lies outside the film")
    time_s = idx / profile.frame_rate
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
    checked = _finite_number(seconds, "seconds")
    if checked < 0.0:
        raise TimelineError("an SRT timestamp cannot be negative")
    milliseconds = int(round(checked * 1000.0))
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
