# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Photosensitivity screening
"""Measure a figure against the published thresholds for provoking seizures.

Every figure this project draws is a pattern, and patterns are regulated in
their own right — not as an afterthought to flashing. ITU-R BT.1702-3 names
stripes that may be *"parallel or radial, curved or straight"*, which is exactly
what a spiral, a ring family and a tunnel are. Passing a flash test says nothing
about them.

Three thresholds are checked here because three sources give numbers:

- **Area and stripe count.** ITU-R BT.1702-3 Guideline 2 and the Ofcom guidance
  treat more than five light–dark pairs as potentially harmful when the pattern
  occupies more than a quarter of the frame and oscillates or reverses, or more
  than two fifths of it and is stationary.
- **Stripe count, clinical.** The Epilepsy Foundation expert consensus is
  stricter and admits no exemption for smooth drift: at most five pairs if the
  pattern oscillates or reverses, at most eight if it drifts in one direction.
- **Spatial frequency.** The parameter the broadcast standards omit and the
  clinical work treats as decisive. Provocation runs from roughly one to eight
  cycles per degree and peaks between two and four. No published tool measures
  it, and it depends on how far away the viewer sits, so it cannot be settled in
  pixels — it has to be evaluated for an intended viewing geometry.
- **Area held still while the figure moves.** Not from a published threshold;
  from a hole this module had. Screening one frame cannot see a figure whose lit
  area grows and shrinks as it advances, and a figure that lights a fifth of the
  frame at one moment and three fifths at the next is a full-field brightness
  change no matter how well each single frame scores. Measured over a whole
  exchange, the tunnel swung by six times in configurations that passed every
  other threshold, and the emblematic Chladni figure by 1.5. See
  :func:`screen_cycle`, which is the function a deliverable must clear.

**What this cannot do, stated rather than implied.** The regulatory thresholds
are written in candelas per square metre, and a downloaded file plays on a
display nobody measured. This screens geometry — how much of the frame, how many
stripes, how fine — and it cannot screen luminance. A figure that passes here
has not been shown to be safe; it has been shown not to fail on the axes that
can be measured without knowing the display. Screening the delivered encode with
an instrument that implements the luminance rules remains necessary, and the
tooling literature is explicit that automated analysis alone is not treated as
sufficient by the clinical consensus.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

import numpy as np

from fluctara.visualization.isoluminant import (
    ISOLUMINANT_TARGET_Y as ISOLUMINANT_TARGET_Y,
)
from fluctara.visualization.isoluminant import (
    MAX_ISOLUMINANT_DELTA_Y as MAX_ISOLUMINANT_DELTA_Y,
)
from fluctara.visualization.isoluminant import (
    MAX_SAFE_RED_RATIO as MAX_SAFE_RED_RATIO,
)
from fluctara.visualization.isoluminant import (
    SATURATED_RED_DELTA_LIMIT as SATURATED_RED_DELTA_LIMIT,
)
from fluctara.visualization.isoluminant import (
    SATURATED_RED_RATIO_LIMIT as SATURATED_RED_RATIO_LIMIT,
)
from fluctara.visualization.isoluminant import (
    RgbSequenceScreening as RgbSequenceScreening,
)
from fluctara.visualization.isoluminant import (
    isoluminant_palette_linear as isoluminant_palette_linear,
)
from fluctara.visualization.isoluminant import (
    linear_to_srgb as linear_to_srgb,
)
from fluctara.visualization.isoluminant import (
    project_isoluminant_linear as project_isoluminant_linear,
)
from fluctara.visualization.isoluminant import (
    project_isoluminant_srgb as project_isoluminant_srgb,
)
from fluctara.visualization.isoluminant import (
    relative_luminance_bt709 as relative_luminance_bt709,
)
from fluctara.visualization.isoluminant import (
    render_isoluminant_field_srgb as render_isoluminant_field_srgb,
)
from fluctara.visualization.isoluminant import (
    saturated_red_ratio as saturated_red_ratio,
)
from fluctara.visualization.isoluminant import (
    screen_rgb_frames_itu_bt1702 as screen_rgb_frames_itu_bt1702,
)
from fluctara.visualization.isoluminant import (
    srgb_to_linear as srgb_to_linear,
)

if TYPE_CHECKING:
    from fluctara.cymatics.fields import FieldPair

#: More than five light–dark pairs is the broadcast trigger, and also the
#: clinical cap for a pattern that oscillates or reverses.
MAXIMUM_OSCILLATING_PAIRS = 5

#: The clinical cap for a pattern drifting steadily in one direction. The
#: broadcast standards exempt smooth drift entirely; the clinical consensus does
#: not, so the stricter of the two is what is applied here.
MAXIMUM_DRIFTING_PAIRS = 8

#: Fraction of the frame above which an oscillating pattern is in scope.
OSCILLATING_AREA_LIMIT = 0.25

#: And the looser limit that applies when the pattern does not move.
STATIONARY_AREA_LIMIT = 0.40

#: Cycles per degree over which patterns provoke, and the worst-case band.
PROVOCATIVE_CYCLES_PER_DEGREE = (1.0, 8.0)
PEAK_CYCLES_PER_DEGREE = (2.0, 4.0)

#: Below this a pattern is reported as having effectively no pattern-glare
#: effect, so it is worth naming rather than leaving as an unlabelled small
#: number.
NEGLIGIBLE_CYCLES_PER_DEGREE = 0.3

#: How far the lit area of a figure may swing across one full exchange before
#: the movement is itself a brightness change. Total emitted light is what a
#: photosensitive response follows, and a pattern that moves without changing
#: how much of the frame it lights leaves that quantity alone; one that does not
#: is a slow full-field modulation wearing a pattern's clothes. Ten percent is
#: below the contrast step the standards treat as a flash and leaves room for
#: the discretisation of a curved figure on a square grid.
MAXIMUM_AREA_SWING = 1.10

#: Mixing angles sampled across one exchange. Twenty-four resolves the swing to
#: better than a percent on every figure in the catalogue; the measurement is
#: stable from 256 samples per side upward, so it is not a sampling artefact.
SCREENED_ANGLES = 24

#: Horizontal field of view in degrees for the geometry a figure is screened
#: against. A phone held close is the least forgiving common case and is the
#: default, because designing for a television and shipping a file is how the
#: area rules come to be applied to the wrong viewing distance.
PHONE_AT_ARMS_LENGTH_DEGREES = 40.6

#: ITU-R BT.1702-3 Guideline 1 upper flash-rate threshold in hertz. Modulation
#: above three flashes per second requires either octave-subharmonic folding
#: below 3 Hz or an instrument-calibrated harmonic refresh display.
MAXIMUM_GENERAL_FLASH_HZ = 3.0

#: Peak photoparoxysmal provocation band in hertz reported in clinical consensus.
PHOTOPAROXYSMAL_BAND_HZ = (15.0, 25.0)

#: Lower bound in hertz for investigational gamma flicker on calibrated harmonic
#: displays. Direct repetitive flashes in ``(3.0, 30.0) Hz`` fall in the primary
#: photoparoxysmal provocation band reported by the Epilepsy Foundation Working
#: Group consensus (Fisher et al., *Epilepsia* 46(9):1426-1441, 2005) and are
#: refused even when harmonically divisible. Because clinical photosensitivity
#: extends up to 60-65 Hz in a subset of individuals (Harding & Jeavons, 1994;
#: ITU-R BT.1702-3, 2023), clearing ``>= 30.0 Hz`` is not a safety guarantee:
#: gamma protocols remain investigational and require user screening, reduced-
#: motion opt-out, and instrument-qualified harmonic refresh gating.
MINIMUM_QUALIFIED_GAMMA_HZ = 30.0

#: Relative tolerance when checking integer display-refresh divisibility.
HARMONIC_REFRESH_TOLERANCE = 0.02

#: Sliding window length in nanoseconds (1 s) for ITU-R BT.1702-3 flash counting.
FLASH_WINDOW_NS = 1_000_000_000

#: Maximum opposing luminance transitions permitted in any 1 s window without
#: triggering flash rules (3 flashes = 6 opposing luminance changes).
MAXIMUM_FLASH_TRANSITIONS_PER_WINDOW = 6


class MotionKind(StrEnum):
    """How the pattern changes, because the thresholds differ by that."""

    #: Reverses contrast, oscillates, or changes direction.
    OSCILLATING = "oscillating"
    #: Flows steadily across, into, or out of the frame.
    DRIFTING = "drifting"
    #: Does not move.
    STATIONARY = "stationary"


@dataclass(frozen=True)
class Screening:
    """What a figure measures, and what it fails."""

    lit_fraction: float
    stripe_pairs: int
    median_cycles_per_degree: float
    peak_cycles_per_degree: float
    fraction_in_provocative_band: float
    fraction_in_peak_band: float
    motion: MotionKind
    #: Ratio of the largest lit area to the smallest across the angles screened.
    #: One when the figure moves without changing how much of the frame it
    #: lights. Exactly one for a single frame, which is the reason
    #: :func:`screen_cycle` exists.
    area_swing: float = 1.0
    concerns: tuple[str, ...] = field(default_factory=tuple)

    @property
    def passes(self) -> bool:
        """Whether nothing measurable here was exceeded.

        Not a safety claim. See the module docstring: luminance is not measured
        and cannot be, for a file that plays on an unknown display.
        """

        return not self.concerns


def _stripe_pairs(line: np.ndarray) -> tuple[int, np.ndarray]:
    """Return the pair count along a traverse and the per-cycle widths."""

    lit = (line > 0.5).astype(np.int8)
    rising = np.flatnonzero(np.diff(lit) == 1)
    pairs = int(len(rising) + (1 if lit[0] else 0))
    return pairs, np.diff(rising).astype(float)


def screen(
    pair: FieldPair,
    angle: float = 0.0,
    *,
    motion: MotionKind = MotionKind.OSCILLATING,
    degrees_across: float = PHONE_AT_ARMS_LENGTH_DEGREES,
) -> Screening:
    """Measure one rendered frame of a figure against the published thresholds.

    ``degrees_across`` is the horizontal field the frame subtends. It is the
    parameter that turns a count of pixels into a count of cycles per degree,
    and it is the reason a figure cannot be cleared once for all displays.
    """

    from fluctara.cymatics.fields import coverage

    if degrees_across <= 0:
        raise ValueError("a frame subtends a positive field of view")

    frame = coverage(pair, angle)
    lit_fraction = float(frame.mean())
    traverse = frame[frame.shape[0] // 2, :]
    pairs, cycle_widths = _stripe_pairs(traverse)

    pixels_per_degree = traverse.size / degrees_across
    cycles = pixels_per_degree / cycle_widths if cycle_widths.size else np.array([])
    low, high = PROVOCATIVE_CYCLES_PER_DEGREE
    peak_low, peak_high = PEAK_CYCLES_PER_DEGREE

    concerns: list[str] = []
    area_limit = (
        STATIONARY_AREA_LIMIT if motion is MotionKind.STATIONARY else OSCILLATING_AREA_LIMIT
    )
    pair_limit = (
        MAXIMUM_DRIFTING_PAIRS if motion is MotionKind.DRIFTING else MAXIMUM_OSCILLATING_PAIRS
    )

    if pairs > pair_limit:
        concerns.append(
            f"{pairs} light-dark pairs across the frame, above the {pair_limit} "
            f"the clinical consensus allows for a {motion.value} pattern"
        )
    if pairs > MAXIMUM_OSCILLATING_PAIRS and lit_fraction > area_limit:
        concerns.append(
            f"the pattern covers {lit_fraction:.0%} of the frame with more than "
            f"{MAXIMUM_OSCILLATING_PAIRS} stripe pairs, above the {area_limit:.0%} "
            "in ITU-R BT.1702-3 Guideline 2"
        )
    in_band = int(((cycles >= low) & (cycles <= high)).sum()) if cycles.size else 0
    if in_band:
        concerns.append(
            f"{in_band} of {cycles.size} stripes fall between {low} and {high} cycles "
            f"per degree at {degrees_across}° across, the band that provokes"
        )

    return Screening(
        lit_fraction=lit_fraction,
        stripe_pairs=pairs,
        median_cycles_per_degree=float(np.median(cycles)) if cycles.size else 0.0,
        peak_cycles_per_degree=float(np.max(cycles)) if cycles.size else 0.0,
        fraction_in_provocative_band=(
            float(((cycles >= low) & (cycles <= high)).mean()) if cycles.size else 0.0
        ),
        fraction_in_peak_band=(
            float(((cycles >= peak_low) & (cycles <= peak_high)).mean()) if cycles.size else 0.0
        ),
        motion=motion,
        concerns=tuple(concerns),
    )


def screen_cycle(
    pair: FieldPair,
    *,
    motion: MotionKind = MotionKind.DRIFTING,
    degrees_across: float = PHONE_AT_ARMS_LENGTH_DEGREES,
    samples: int = SCREENED_ANGLES,
) -> Screening:
    """Screen a figure across a whole exchange rather than at one angle.

    :func:`screen` measures a still. A delivered figure is not a still, and the
    difference is not a refinement: measured this way the tunnel reaches six
    times its own smallest lit area while passing every threshold :func:`screen`
    knows about, and Chladni — which passes :func:`screen` outright — modulates
    the frame by half. Both are brightness changes across the whole picture,
    which is precisely what the delivered envelope forbids.

    The scalars reported are the worst angle for each, so a figure clears this
    only if it clears it everywhere. ``motion`` defaults to
    :attr:`MotionKind.DRIFTING` because a figure screened over its whole cycle
    is by construction one that moves.
    """

    from fluctara.cymatics.fields import coverage

    if samples < 2:
        raise ValueError("an exchange has to be sampled at more than one angle")

    angles = [2.0 * np.pi * index / samples for index in range(samples)]
    areas = [float(coverage(pair, angle).mean()) for angle in angles]
    smallest = min(areas)
    swing = max(areas) / smallest if smallest > 0 else float("inf")

    frames = [screen(pair, angle, motion=motion, degrees_across=degrees_across) for angle in angles]
    worst = max(frames, key=lambda frame: (frame.stripe_pairs, frame.lit_fraction))

    concerns = list(dict.fromkeys(concern for frame in frames for concern in frame.concerns))
    if swing > MAXIMUM_AREA_SWING:
        concerns.append(
            f"the lit area swings by {swing:.2f}× across one exchange, above the "
            f"{MAXIMUM_AREA_SWING:.2f}× a figure may move within: the whole frame "
            "changes brightness, which is the flicker the pairing exists to avoid"
        )

    return Screening(
        lit_fraction=max(areas),
        stripe_pairs=worst.stripe_pairs,
        median_cycles_per_degree=max(frame.median_cycles_per_degree for frame in frames),
        peak_cycles_per_degree=max(frame.peak_cycles_per_degree for frame in frames),
        fraction_in_provocative_band=max(frame.fraction_in_provocative_band for frame in frames),
        fraction_in_peak_band=max(frame.fraction_in_peak_band for frame in frames),
        motion=motion,
        area_swing=swing,
        concerns=tuple(concerns),
    )


@dataclass(frozen=True)
class TemporalFlashScreening:
    """Temporal flash-rate and display-refresh harmonicity decision.

    Attributes
    ----------
    harmonic
        Whether the display refresh rate reproduces ``flash_hz`` without
        subharmonic beat aliasing.
    flash_hz
        Requested stimulus modulation frequency in hertz.
    effective_visual_hz
        Delivered visual frequency in hertz (equal to ``flash_hz`` when
        harmonic or ``<= 3 Hz``, otherwise folded into ``(1.5, 3.0] Hz``).
    harmonic_divisor
        Power-of-two octave divisor applied to obtain ``effective_visual_hz``.
    frames_per_cycle
        Integer display frames per flash cycle when ``flash_hz > 3 Hz`` and
        ``harmonic`` is ``True``, else ``None``.
    on_frames
        Integer bright frames per cycle when ``frames_per_cycle`` is defined.
    off_frames
        Integer dark frames per cycle when ``frames_per_cycle`` is defined.
    duty_cycle
        Exact anti-aliased duty ratio ``on_frames / frames_per_cycle`` (``1/3``
        for 40 Hz on 120 Hz; ``0.5`` on 80/160/240 Hz), else ``None``.
    gated_to_subharmonic
        Whether ``effective_visual_hz`` was folded below 3 Hz.
    concerns
        Reasons a direct flash presentation was refused.
    """

    harmonic: bool
    flash_hz: float
    effective_visual_hz: float
    harmonic_divisor: int
    frames_per_cycle: int | None = None
    on_frames: int | None = None
    off_frames: int | None = None
    duty_cycle: float | None = None
    gated_to_subharmonic: bool = False
    concerns: tuple[str, ...] = field(default_factory=tuple)

    @property
    def passes(self) -> bool:
        """Whether direct presentation cleared the temporal harmonicity checks."""
        return not self.concerns


def safe_subharmonic_hz(
    frequency_hz: float,
    ceiling_hz: float = MAXIMUM_GENERAL_FLASH_HZ,
) -> tuple[float, int, bool]:
    """Fold ``frequency_hz`` by powers of two until at or below ``ceiling_hz``.

    Parameters
    ----------
    frequency_hz
        Requested entrainment or carrier frequency in hertz.
    ceiling_hz
        Maximum unqualified breathing rate in hertz (defaults to 3.0 Hz per
        ITU-R BT.1702-3 Guideline 1).

    Returns
    -------
    tuple[float, int, bool]
        ``(effective_hz, octave_divisor, was_gated)``. Non-positive or
        non-finite frequencies return ``(0.0, 1, True)``.

    Raises
    ------
    ValueError
        If ``ceiling_hz`` is not finite and positive.
    """
    if not np.isfinite(ceiling_hz) or ceiling_hz <= 0.0:
        raise ValueError("ceiling_hz must be finite and positive")
    if not np.isfinite(frequency_hz) or frequency_hz <= 0.0:
        return 0.0, 1, True
    if frequency_hz <= ceiling_hz:
        return float(frequency_hz), 1, False
    # Exact IEEE-754 octave difference via frexp/ldexp avoids both ratio overflow
    # (frequency_hz / ceiling_hz -> inf) and float(1 << octaves) OverflowError.
    fm, fe = math.frexp(frequency_hz)
    cm, ce = math.frexp(ceiling_hz)
    octaves = (fe - ce) + (1 if fm > cm else 0)
    divisor = 1 << octaves
    return float(math.ldexp(frequency_hz, -octaves)), divisor, True


def assess_refresh_harmonicity(
    flash_hz: float,
    refresh_hz: float,
    *,
    variable_refresh: bool = False,
    maximum_refresh_hz: float | None = None,
) -> TemporalFlashScreening:
    """Assess whether ``refresh_hz`` can present ``flash_hz`` without beat aliasing.

    Matches ``assessRefreshHarmonicity`` in ``fluctara-app/src/lib/visual-dose.ts``:
    for ``flash_hz > 3.0 Hz``, requires a fixed display refresh rate that is an
    integer multiple ``M >= 2`` of ``flash_hz`` (for 40 Hz: 80, 120, 160, or 240 Hz,
    with ``1/3`` duty on 120 Hz and ``50 %`` duty on even multiples), refusing
    60 Hz (20 Hz subharmonic), 144 Hz (24 Hz beat), and variable refresh rates.

    Parameters
    ----------
    flash_hz
        Requested visual flash rate in hertz.
    refresh_hz
        Minimum or fixed display refresh rate in hertz.
    variable_refresh
        Whether variable refresh rate (VRR / Adaptive-Sync) is active.
    maximum_refresh_hz
        Upper VRR bound in hertz when ``variable_refresh`` is ``True``.

    Returns
    -------
    TemporalFlashScreening
        Harmonicity decision, integer frame partition, and sub-3 Hz fallback.
    """
    sub_hz, sub_div, _ = safe_subharmonic_hz(flash_hz)
    if (
        not np.isfinite(flash_hz)
        or flash_hz <= 0.0
        or not np.isfinite(refresh_hz)
        or refresh_hz <= 0.0
    ):
        return TemporalFlashScreening(
            harmonic=False,
            flash_hz=flash_hz,
            effective_visual_hz=0.0,
            harmonic_divisor=1,
            gated_to_subharmonic=True,
            concerns=("positive finite flash and display refresh frequencies are required",),
        )
    if flash_hz <= MAXIMUM_GENERAL_FLASH_HZ:
        return TemporalFlashScreening(
            harmonic=True,
            flash_hz=float(flash_hz),
            effective_visual_hz=float(flash_hz),
            harmonic_divisor=1,
            gated_to_subharmonic=False,
        )
    if flash_hz < MINIMUM_QUALIFIED_GAMMA_HZ:
        return TemporalFlashScreening(
            harmonic=False,
            flash_hz=float(flash_hz),
            effective_visual_hz=sub_hz,
            harmonic_divisor=sub_div,
            gated_to_subharmonic=True,
            concerns=(
                f"direct flicker at {flash_hz:.1f} Hz falls inside the (3, 30) Hz "
                "photoparoxysmal provocation band and is refused even on a harmonic display",
            ),
        )
    if variable_refresh and (
        maximum_refresh_hz is None
        or not np.isfinite(maximum_refresh_hz)
        or abs(maximum_refresh_hz - refresh_hz) > 0.5
    ):
        return TemporalFlashScreening(
            harmonic=False,
            flash_hz=float(flash_hz),
            effective_visual_hz=sub_hz,
            harmonic_divisor=sub_div,
            gated_to_subharmonic=True,
            concerns=(
                "variable refresh rates drift across non-harmonic frame intervals and can "
                "alias flicker into the 15-25 Hz photoparoxysmal band",
            ),
        )
    ratio = refresh_hz / flash_hz
    frames_per_cycle = round(ratio)
    if (
        frames_per_cycle < 2
        or abs(ratio - frames_per_cycle) / frames_per_cycle > HARMONIC_REFRESH_TOLERANCE
    ):
        return TemporalFlashScreening(
            harmonic=False,
            flash_hz=float(flash_hz),
            effective_visual_hz=sub_hz,
            harmonic_divisor=sub_div,
            gated_to_subharmonic=True,
            concerns=(
                f"{refresh_hz:.0f} Hz display refresh is not an integer multiple of "
                f"{flash_hz:.1f} Hz and would alias into subharmonic beats",
            ),
        )
    on_frames = frames_per_cycle // 2
    off_frames = frames_per_cycle - on_frames
    return TemporalFlashScreening(
        harmonic=True,
        flash_hz=float(flash_hz),
        effective_visual_hz=float(flash_hz),
        harmonic_divisor=1,
        frames_per_cycle=frames_per_cycle,
        on_frames=on_frames,
        off_frames=off_frames,
        duty_cycle=on_frames / frames_per_cycle,
        gated_to_subharmonic=False,
    )


@dataclass(frozen=True)
class FlashTimelineScreening:
    """Sliding 1-second opposing-luminance-change screening for a segment timeline.

    Attributes
    ----------
    exceeds_general_flash_limit
        Whether any 1-second window holds more than three flashes (seven or more
        opposing luminance changes, per ITU-R BT.1702-3 Guideline 1).
    periodic
        Whether ``exceeds_general_flash_limit`` is ``True`` and every 1-second
        window exceeding three flashes belongs to a single strictly periodic
        pulse train within ``HARMONIC_REFRESH_TOLERANCE``.
    cycle_hz
        Cycle rate in hertz measured across whole opposing-change pairs in the
        densest 1-second window when ``exceeds_general_flash_limit`` is ``True``
        on finite inputs, else ``0.0``.
    peak_window_flashes
        Maximum opposing-change pair count observed in any 1-second window.
    """

    exceeds_general_flash_limit: bool
    periodic: bool
    cycle_hz: float
    peak_window_flashes: float

    @property
    def flash_hz(self) -> float | None:
        """Detected flash frequency above 3 Hz, or ``None`` when sub-threshold or invalid."""
        return self.cycle_hz if self.cycle_hz > 0.0 else None


def _is_periodic_window(win: Sequence[int]) -> bool:
    """Return whether opposing transition timestamps form one periodic pulse train."""
    even_half = win[1] - win[0]
    odd_half = win[2] - win[1]
    for idx in range(len(win) - 1):
        half = win[idx + 1] - win[idx]
        ref = even_half if idx % 2 == 0 else odd_half
        if abs(half - ref) / ref > HARMONIC_REFRESH_TOLERANCE:
            return False
    return True


def screen_flash_timeline(segments: Sequence[tuple[int, float]]) -> FlashTimelineScreening:
    """Screen ordered ``(duration_ns, luminance)`` segments over all 1-second windows.

    A flash is a pair of opposing luminance changes (ITU-R BT.1702-3 Annex 1).
    Adjacent equal-luminance segments are coalesced and monotonic multi-step
    ramps in the same direction collapse to their reversal boundaries, so
    staircase waveforms, slow lead-in pairs, and bimodal cycle periods cannot
    mask repetitive flashes inside any 1-second window.

    Parameters
    ----------
    segments
        Ordered ``(duration_ns, target_luminance)`` pairs for one visual channel.

    Returns
    -------
    FlashTimelineScreening
        Sliding 1-second flash-density and periodicity verdict.
    """
    plateaus: list[tuple[int, float]] = []
    for duration_ns, value in segments:
        if not np.isfinite(duration_ns) or not np.isfinite(value):
            return FlashTimelineScreening(
                exceeds_general_flash_limit=True,
                periodic=False,
                cycle_hz=0.0,
                peak_window_flashes=float("inf"),
            )
        if duration_ns <= 0:
            continue
        if plateaus and plateaus[-1][1] == value:
            prev_dur, prev_val = plateaus[-1]
            plateaus[-1] = (prev_dur + int(duration_ns), prev_val)
        else:
            plateaus.append((int(duration_ns), float(value)))

    transitions_ns: list[int] = []
    elapsed_ns = 0
    direction = 0
    for idx in range(len(plateaus) - 1):
        elapsed_ns += plateaus[idx][0]
        step_dir = 1 if plateaus[idx + 1][1] > plateaus[idx][1] else -1
        if step_dir != direction:
            transitions_ns.append(elapsed_ns)
            direction = step_dir

    if not transitions_ns:
        return FlashTimelineScreening(
            exceeds_general_flash_limit=False,
            periodic=False,
            cycle_hz=0.0,
            peak_window_flashes=0.0,
        )

    total = len(transitions_ns)
    right = 0
    peak_flashes = 0.0
    exceeds = False
    all_windows_periodic = True
    reference_periodic_hz: float | None = None
    best_count = 0
    best_hz = 0.0

    for left in range(total):
        limit_ns = transitions_ns[left] + FLASH_WINDOW_NS
        while right < total and transitions_ns[right] < limit_ns:
            right += 1
        count = right - left
        flashes = count / 2.0
        if flashes > peak_flashes:
            peak_flashes = flashes
        if count > MAXIMUM_FLASH_TRANSITIONS_PER_WINDOW:
            exceeds = True
            win = transitions_ns[left:right]
            full_cycles = (count - 1) // 2
            span_ns = win[2 * full_cycles] - win[0]
            win_hz = (full_cycles * 1_000_000_000.0) / float(span_ns)
            if not _is_periodic_window(win):
                all_windows_periodic = False
            elif reference_periodic_hz is None:
                reference_periodic_hz = win_hz
            elif (
                abs(win_hz - reference_periodic_hz) / reference_periodic_hz
                > HARMONIC_REFRESH_TOLERANCE
            ):
                all_windows_periodic = False
            if count > best_count or (count == best_count and win_hz > best_hz):
                best_count = count
                best_hz = win_hz

    if not exceeds:
        return FlashTimelineScreening(
            exceeds_general_flash_limit=False,
            periodic=False,
            cycle_hz=0.0,
            peak_window_flashes=peak_flashes,
        )
    return FlashTimelineScreening(
        exceeds_general_flash_limit=True,
        periodic=all_windows_periodic,
        cycle_hz=best_hz,
        peak_window_flashes=peak_flashes,
    )


def detect_repetitive_flash_hz(segments: Sequence[tuple[int, float]]) -> float | None:
    """Return the cycle flash rate above 3 Hz in ``segments``, or ``None`` if <= 3 flashes/s.

    Parameters
    ----------
    segments
        Ordered ``(duration_ns, target_luminance)`` pairs from one compiled visual channel.

    Returns
    -------
    float | None
        Whole-cycle flash rate in hertz from the densest 1-second window when any
        1-second window exceeds three flashes, else ``None``.
    """
    return screen_flash_timeline(segments).flash_hz
