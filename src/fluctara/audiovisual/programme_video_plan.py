# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Paid programme video plans
"""Bind catalogue offers to phase-accurate, loopable visual timelines."""

from __future__ import annotations

from dataclasses import dataclass
from math import pi

from fluctara.cymatics.fields import CYCLES_PER_EXCHANGE, DELIVERABLE_SETTINGS
from fluctara.protocols.templates import ProtocolTemplate

VIDEO_WIDTH = 1920
VIDEO_HEIGHT = 1080
VIDEO_FRAME_RATE = 30
VIDEO_FORMAT_ID = "mp4_1080p30"
MAXIMUM_CYCLE_FRAMES = VIDEO_FRAME_RATE * 16
MAXIMUM_BEAT_ERROR_RATIO = 0.001

#: Curated rather than hashed: every accepted figure family appears three
#: times, and adding or reordering an offer cannot silently change an existing
#: product's visual identity.
FIGURE_BY_SLUG: dict[str, str] = {
    "deep-sleep-induction": "spiral-right",
    "instant-calm": "faraday",
    "deep-focus-and-flow-state": "membrane",
    "zen-meditation": "spiral-left",
    "deep-relaxation-and-recovery": "double-spiral",
    "twenty-minute-power-nap": "faraday",
    "morning-activation": "membrane",
    "study-and-learning-enhancement": "double-spiral",
    "creative-flow-state": "spiral-right",
    "afternoon-energy-recharge": "faraday",
    "528-hz-cellular-healing": "membrane",
    "theta-gateway-deep-meditation": "spiral-left",
    "pre-performance-peak-state": "double-spiral",
    "natural-pain-relief": "spiral-right",
    "sacred-connection": "spiral-left",
}


class ProgrammeVideoPlanError(ValueError):
    """An offer or phase that cannot become the advertised video."""


@dataclass(frozen=True)
class VideoPhase:
    """One audio phase and the closed visual cycle used throughout it.

    Attributes
    ----------
    name : str
        Authored phase name from the protocol template.
    duration_frames : int
        Exact number of progressive output frames in the phase.
    declared_beat_hz : float
        Beat carried by the audio renderer for this phase.
    effective_beat_hz : float
        Nearest loop-closing beat representable by whole 30 fps frames.
    cycle_frames : int
        Frames in the reusable closed visual cycle.
    exchanges_per_cycle : int
        Whole field exchanges completed by that cycle.
    start_angle : float
        Continuous field angle inherited from the preceding phase.
    """

    name: str
    duration_frames: int
    declared_beat_hz: float
    effective_beat_hz: float
    cycle_frames: int
    exchanges_per_cycle: int
    start_angle: float

    @property
    def angle_step(self) -> float:
        """Return the closed-cycle field-angle advance per frame."""
        return 2.0 * pi * self.exchanges_per_cycle / self.cycle_frames

    @property
    def beat_error_ratio(self) -> float:
        """Return the relative visual-beat quantisation error."""
        return abs(self.effective_beat_hz - self.declared_beat_hz) / self.declared_beat_hz


@dataclass(frozen=True)
class ProgrammeVideoPlan:
    """Complete immutable visual plan for one pre-generated programme."""

    slug: str
    title: str
    template_id: str
    minutes: int
    figure: str
    width: int
    height: int
    frame_rate: int
    phases: tuple[VideoPhase, ...]

    @property
    def frame_count(self) -> int:
        """Return the exact number of output frames."""
        return sum(phase.duration_frames for phase in self.phases)

    @property
    def duration_seconds(self) -> float:
        """Return the exact output duration in seconds."""
        return self.frame_count / self.frame_rate


def closed_cycle(beat_hz: float, frame_rate: int = VIDEO_FRAME_RATE) -> tuple[int, int, float]:
    """Return cycle frames, exchanges and representable visual beat.

    A repeated encoded cycle must meet itself at the same field angle. The
    smallest whole-frame cycle below sixteen seconds that stays within 0.1
    percent of the audio beat is selected. The effective value is recorded in
    the manifest rather than pretending a discrete frame clock is continuous.
    """
    if beat_hz <= 0 or frame_rate <= 0:
        raise ProgrammeVideoPlanError("a visual cycle needs a positive beat and frame rate")
    best: tuple[float, int, int, float] | None = None
    for exchanges in range(1, 65):
        frames = round(exchanges * frame_rate * CYCLES_PER_EXCHANGE / beat_hz)
        if frames < 1 or frames > MAXIMUM_CYCLE_FRAMES:
            continue
        effective = exchanges * frame_rate * CYCLES_PER_EXCHANGE / frames
        error = abs(effective - beat_hz) / beat_hz
        candidate = (error, frames, exchanges, effective)
        if best is None or candidate < best:
            best = candidate
        if error <= 1e-12:
            break
    if best is None or best[0] > MAXIMUM_BEAT_ERROR_RATIO:
        raise ProgrammeVideoPlanError(
            f"{beat_hz:g} Hz cannot close within the visual timing tolerance"
        )
    _, frames, exchanges, effective = best
    return frames, exchanges, effective


def build_programme_video_plan(
    *,
    slug: str,
    title: str,
    minutes: int,
    template: ProtocolTemplate,
    width: int = VIDEO_WIDTH,
    height: int = VIDEO_HEIGHT,
    frame_rate: int = VIDEO_FRAME_RATE,
) -> ProgrammeVideoPlan:
    """Resolve one offer against its audio template and continuous phase plan."""
    if slug not in FIGURE_BY_SLUG:
        raise ProgrammeVideoPlanError(f"no reviewed video figure for {slug!r}")
    figure = FIGURE_BY_SLUG[slug]
    if figure not in DELIVERABLE_SETTINGS:
        raise ProgrammeVideoPlanError(f"{figure} has no deliverable figure settings")
    if title != template.name:
        raise ProgrammeVideoPlanError(f"{slug}: offer title does not match its audio template")
    if minutes <= 0 or abs(template.total_duration_minutes - minutes) > 1e-9:
        raise ProgrammeVideoPlanError(f"{slug}: offer duration does not match its audio template")
    if width < 64 or height < 64 or frame_rate <= 0:
        raise ProgrammeVideoPlanError("video dimensions and frame rate must be positive")

    phases: list[VideoPhase] = []
    angle = 0.0
    for phase in template.phases:
        duration_frames = round(phase.duration_minutes * 60.0 * frame_rate)
        cycle_frames, exchanges, effective = closed_cycle(phase.beat_hz, frame_rate)
        planned = VideoPhase(
            name=phase.name,
            duration_frames=duration_frames,
            declared_beat_hz=float(phase.beat_hz),
            effective_beat_hz=effective,
            cycle_frames=cycle_frames,
            exchanges_per_cycle=exchanges,
            start_angle=angle % (2.0 * pi),
        )
        phases.append(planned)
        angle += duration_frames * planned.angle_step
    return ProgrammeVideoPlan(
        slug=slug,
        title=title,
        template_id=template.id,
        minutes=minutes,
        figure=figure,
        width=width,
        height=height,
        frame_rate=frame_rate,
        phases=tuple(phases),
    )
