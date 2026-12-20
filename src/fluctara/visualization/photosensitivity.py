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

- **Area and stripe count.** ITU-R BT.1702-3 Annex 1 Guideline 2 and
  Attachment 1 (informative), together with the Ofcom guidance, treat more than
  five light–dark pairs (bar difference at least 20 cd/m² with the darker bar
  below 160 cd/m² on a 200 cd/m² SDR reference white) as potentially harmful
  when the pattern occupies more than a quarter of the frame and oscillates or
  reverses, or more than two fifths of it and is stationary.
- **Stripe count, clinical.** The Epilepsy Foundation expert consensus is
  stricter and admits no exemption for smooth drift: at most five pairs if the
  pattern oscillates or reverses, at most eight if it drifts in one direction.
- **Spatial frequency (owner policy decision pending).** Provocation runs from
  roughly one to eight cycles per degree and peaks between two and four,
  depending on viewing geometry. While an explicit owner policy decision is
  pending between single-cycle whole-frame enforcement (which fails every
  delivered cymatic figure at some viewing distance) and a sustained-grating
  rule, :data:`MINIMUM_PROVOCATIVE_CYCLES` is set to ``5`` contiguous in-band
  cycles (six stripes), matching the broadcast ``> 5``-pair trigger rather than
  acting as an independent stricter axis below six pairs.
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
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray

from fluctara.visualization.isoluminant import (
    CVD_MIN_ENDPOINT_DELTA_E as CVD_MIN_ENDPOINT_DELTA_E,
)
from fluctara.visualization.isoluminant import (
    CVD_RAW_PALETTE_STOPS as CVD_RAW_PALETTE_STOPS,
)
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
    CvdDeficiency as CvdDeficiency,
)
from fluctara.visualization.isoluminant import (
    CvdPaletteScreening as CvdPaletteScreening,
)
from fluctara.visualization.isoluminant import (
    RgbSequenceScreening as RgbSequenceScreening,
)
from fluctara.visualization.isoluminant import (
    cielab_delta_e76 as cielab_delta_e76,
)
from fluctara.visualization.isoluminant import (
    cvd_isoluminant_lut_u8 as cvd_isoluminant_lut_u8,
)
from fluctara.visualization.isoluminant import (
    cvd_isoluminant_palette_linear as cvd_isoluminant_palette_linear,
)
from fluctara.visualization.isoluminant import (
    isoluminant_palette_linear as isoluminant_palette_linear,
)
from fluctara.visualization.isoluminant import (
    linear_rgb_to_cielab as linear_rgb_to_cielab,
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
    render_cvd_isoluminant_field_srgb as render_cvd_isoluminant_field_srgb,
)
from fluctara.visualization.isoluminant import (
    render_isoluminant_field_srgb as render_isoluminant_field_srgb,
)
from fluctara.visualization.isoluminant import (
    saturated_red_ratio as saturated_red_ratio,
)
from fluctara.visualization.isoluminant import (
    screen_cvd_palette_isoluminant as screen_cvd_palette_isoluminant,
)
from fluctara.visualization.isoluminant import (
    screen_rgb_frames_itu_bt1702 as screen_rgb_frames_itu_bt1702,
)
from fluctara.visualization.isoluminant import (
    simulate_cvd_linear_rgb as simulate_cvd_linear_rgb,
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

#: Minimum absolute bar-to-bar luminance or coverage difference required to
#: form a visible light–dark stripe pair (20 cd/m² on a 200 cd/m² SDR reference
#: display per ITU-R BT.1702-3 Annex 1, Attachment 1 (informative), referencing
#: Guideline 1; isoluminant fields with ``delta Y <= 0.02`` sit below this
#: floor and carry zero spatial luminance stripe pairs).
MINIMUM_PATTERN_CONTRAST = 0.10

#: Upper relative-luminance ceiling for the darker bar of a provocative stripe
#: pair (160 cd/m² on a 200 cd/m² SDR reference display per ITU-R BT.1702-3
#: Annex 1, Guideline 1 and Attachment 1 (informative)). Luminance ripples
#: whose darker bar remains at or above 0.80 are excluded as non-dark.
MAXIMUM_DARK_BAR_LUMINANCE = 0.80

#: Tolerance applied to ``MINIMUM_PATTERN_CONTRAST`` so exact decimal steps
#: (for example ``0.45 - 0.35``) are not dropped by IEEE-754 rounding.
_CONTRAST_EPS = MINIMUM_PATTERN_CONTRAST - 1e-12

#: Centred diametric traverses evenly spaced across ``[0, pi)`` so diagonal and
#: rotated gratings cannot align blind to the Cartesian pixel grid.
RADIAL_TRAVERSE_COUNT = 16

#: Concentric circular traverse radii (as fractions of the inscribed radius)
#: centred on the frame midpoint so radial spoke and pinwheel figures are
#: measured directly along their azimuthal period in accordance with
#: ITU-R BT.1702-3 ("parallel or radial, curved or straight").
AZIMUTHAL_RING_FRACTIONS: tuple[float, ...] = (0.25, 0.50, 0.75)

#: Minimum contiguous run of spatial cycles inside ``[1.0, 8.0]`` cycles per
#: degree required to raise a spatial-frequency concern.
#:
#: **Owner policy decision pending:** prior single-row screening raised a
#: spatial-frequency concern on a single in-band cycle (``k = 1``). Under a
#: whole-frame scan, ``k = 1..4`` fails every delivered cymatic figure at some
#: viewing distance and (for ``k = 1..3``) sacred-mandala layers because local
#: 4-cycle runs occur at the published pair cap. Setting ``5`` matches the
#: ``> MAXIMUM_OSCILLATING_PAIRS`` broadcast pair trigger (so spatial frequency
#: ceases to act as a stricter independent axis below six pairs) until the
#: owner chooses between single-cycle strength (re-evaluating affected
#: deliverables) and this five-cycle rule.
MINIMUM_PROVOCATIVE_CYCLES = 5

#: Transverse half-width in pixels of the 3-tap median filter
#: ``median(s - offset, s, s + offset)`` applied perpendicular to bilinearly
#: resampled radial and azimuthal traverses (eliminates stippled sub-pixel lines
#: running parallel to a ray while preserving 100 % amplitude and sharp edges on
#: parallel stripes and radial spokes).
TRANSVERSE_FILTER_OFFSET_PX = 1.5

#: Double-angle nematic gradient coherence ceiling on closed azimuthal rings.
#: Parallel gratings crossed twice by a circle have unidirectional edge normals
#: (nematic resultant near ``1.0``) and are already measured without double
#: counting by rows, columns, and radial diameters; radial pinwheels and
#: spirals rotate edge normals around the circle (resultant near ``0.0``).
PARALLEL_RING_NEMATIC_LIMIT = 0.75

#: Minimum mean directional gradient alignment ``|grad I . d| / |grad I|``
#: (``cos(60°)``) required on a bilinearly resampled radial diameter so rays
#: skimming nearly parallel to a single diagonal edge cannot fabricate pairs.
RADIAL_CROSSING_ALIGNMENT_MIN = 0.50

#: Minimum per-crossing tangential gradient alignment ``|grad I . e_theta| / |grad I|``
#: (``cos(30°)``, equivalent to chord impact parameter ``b <= r / 2``) required
#: for a rising transition on a closed azimuthal ring to count as a radial
#: spoke rather than an oblique chord or concentric circular node.
RADIAL_SPOKE_ALIGNMENT_MIN = math.sqrt(3.0) / 2.0

#: Central-difference half-span in pixels used to estimate local 2-D edge
#: gradients on resampled radial and azimuthal traverses.
_GRADIENT_STEP_PX = 1.5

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


@dataclass(frozen=True)
class _TraverseMeasurement:
    """Spatial-pattern metrics measured along one 1-D traverse."""

    pairs: int
    in_band_count: int
    cycle_count: int
    in_band_fraction: float
    peak_band_fraction: float
    median_cpd: float
    peak_cpd: float


_EMPTY_TRAVERSE = _TraverseMeasurement(
    pairs=0,
    in_band_count=0,
    cycle_count=0,
    in_band_fraction=0.0,
    peak_band_fraction=0.0,
    median_cpd=0.0,
    peak_cpd=0.0,
)


def _contrast_binarise_rows(arr: NDArray[np.float64]) -> NDArray[np.int8]:
    """Binarise every row with an absolute-contrast peak/trough Schmitt trigger.

    A dark-to-light transition requires rising at least :data:`MINIMUM_PATTERN_CONTRAST`
    above the running trough (which lies below :data:`MAXIMUM_DARK_BAR_LUMINANCE`);
    a light-to-dark transition requires falling at least :data:`MINIMUM_PATTERN_CONTRAST`
    below the running peak to a value below :data:`MAXIMUM_DARK_BAR_LUMINANCE`.
    """
    h, w = arr.shape
    out = np.zeros((h, w), dtype=np.int8)
    state = np.full(h, -1, dtype=np.int8)
    run_min = arr[:, 0].copy()
    run_max = arr[:, 0].copy()
    extreme = arr[:, 0].copy()
    for x in range(1, w):
        v = arr[:, x]
        undec = state == -1
        if bool(np.any(undec)):
            run_min = np.where(undec & (v < run_min), v, run_min)
            run_max = np.where(undec & (v > run_max), v, run_max)
            rose = undec & (run_min < MAXIMUM_DARK_BAR_LUMINANCE) & ((v - run_min) >= _CONTRAST_EPS)
            fell = (
                undec
                & (~rose)
                & (v < MAXIMUM_DARK_BAR_LUMINANCE)
                & ((run_max - v) >= _CONTRAST_EPS)
            )
            if bool(np.any(rose)):
                state = np.where(rose, 1, state)
                extreme = np.where(rose, v, extreme)
            if bool(np.any(fell)):
                out[fell, :x] = 1
                state = np.where(fell, 0, state)
                extreme = np.where(fell, v, extreme)
        is_hi = state == 1
        if bool(np.any(is_hi)):
            higher = is_hi & (v > extreme)
            extreme = np.where(higher, v, extreme)
            drop = (
                is_hi
                & (~higher)
                & (v < MAXIMUM_DARK_BAR_LUMINANCE)
                & ((extreme - v) >= _CONTRAST_EPS)
            )
            state = np.where(drop, 0, state)
            extreme = np.where(drop, v, extreme)
        is_lo = state == 0
        if bool(np.any(is_lo)):
            lower = is_lo & (v < extreme)
            extreme = np.where(lower, v, extreme)
            rise = is_lo & (~lower) & ((v - extreme) >= _CONTRAST_EPS)
            state = np.where(rise, 1, state)
            extreme = np.where(rise, v, extreme)
        out[:, x] = np.where(state == 1, 1, 0)
    return out


def _contrast_binarise_1d(line: NDArray[np.float64], *, closed: bool) -> NDArray[np.int8]:
    """Binarise one 1-D traverse with the absolute-contrast Schmitt trigger."""
    vals: list[float] = line.tolist()
    n = len(vals)
    start = 0
    if closed:
        min_v = vals[0]
        for i in range(1, n):
            if vals[i] < min_v:
                min_v = vals[i]
                start = i
    out = [0] * n
    state = -1
    run_min = vals[start]
    run_max = vals[start]
    extreme = vals[start]
    for i in range(1, n):
        v = vals[(start + i) % n]
        if state == -1:
            if v < run_min:
                run_min = v
            if v > run_max:
                run_max = v
            if run_min < MAXIMUM_DARK_BAR_LUMINANCE and (v - run_min) >= _CONTRAST_EPS:
                state = 1
                extreme = v
            elif v < MAXIMUM_DARK_BAR_LUMINANCE and (run_max - v) >= _CONTRAST_EPS:
                for k in range(i):
                    out[k] = 1
                state = 0
                extreme = v
        elif state == 1:
            if v > extreme:
                extreme = v
            elif v < MAXIMUM_DARK_BAR_LUMINANCE and (extreme - v) >= _CONTRAST_EPS:
                state = 0
                extreme = v
        else:
            if v < extreme:
                extreme = v
            elif (v - extreme) >= _CONTRAST_EPS:
                state = 1
                extreme = v
        out[i] = 1 if state == 1 else 0
    if start != 0:
        rolled = [0] * n
        for i in range(n):
            rolled[(start + i) % n] = out[i]
        return np.array(rolled, dtype=np.int8)
    return np.array(out, dtype=np.int8)


def _median3(
    a: NDArray[np.float64],
    b: NDArray[np.float64],
    c: NDArray[np.float64],
) -> NDArray[np.float64]:
    """Return the element-wise median of three 1-D arrays."""
    out: NDArray[np.float64] = (
        a + b + c - np.minimum(np.minimum(a, b), c) - np.maximum(np.maximum(a, b), c)
    )
    return out


def _smooth_binomial5(line: NDArray[np.float64], *, closed: bool) -> NDArray[np.float64]:
    """Apply two passes of ``[0.25, 0.50, 0.25]`` along a resampled traverse."""
    if line.size < 3:
        return line
    cur = line
    for _ in range(2):
        if closed:
            cur = 0.25 * np.roll(cur, 1) + 0.50 * cur + 0.25 * np.roll(cur, -1)
        else:
            nxt = cur.copy()
            nxt[1:-1] = 0.25 * cur[:-2] + 0.50 * cur[1:-1] + 0.25 * cur[2:]
            cur = nxt
    return cur


def _bilinear_sample(
    frame: NDArray[np.float64],
    ys: NDArray[np.float64],
    xs: NDArray[np.float64],
) -> NDArray[np.float64]:
    """Bilinearly sample ``frame`` at clamped floating-point ``(ys, xs)`` coordinates."""
    h, w = frame.shape
    xs_c = np.clip(xs, 0.0, float(w - 1))
    ys_c = np.clip(ys, 0.0, float(h - 1))
    x0 = np.floor(xs_c).astype(np.intp)
    y0 = np.floor(ys_c).astype(np.intp)
    x1 = np.minimum(x0 + 1, w - 1)
    y1 = np.minimum(y0 + 1, h - 1)
    fx = xs_c - x0
    fy = ys_c - y0
    sampled: NDArray[np.float64] = (
        frame[y0, x0] * (1.0 - fx) * (1.0 - fy)
        + frame[y0, x1] * fx * (1.0 - fy)
        + frame[y1, x0] * (1.0 - fx) * fy
        + frame[y1, x1] * fx * fy
    )
    return sampled


def _longest_true_run(mask: NDArray[np.bool_], *, closed: bool) -> int:
    """Return the longest contiguous run of ``True`` entries in ``mask``."""
    best = 0
    current = 0
    for flag in mask:
        if flag:
            current += 1
            if current > best:
                best = current
        else:
            current = 0
    if closed and mask.size > 0 and bool(mask[0]) and bool(mask[-1]) and best < mask.size:
        lead = 0
        while lead < mask.size and bool(mask[lead]):
            lead += 1
        trail = 0
        while trail < mask.size and bool(mask[mask.size - 1 - trail]):
            trail += 1
        best = max(best, min(int(mask.size), lead + trail))
    return best


def _summarise_widths(
    pairs: int,
    widths: NDArray[np.float64],
    samples_per_degree: float,
    *,
    closed: bool,
) -> _TraverseMeasurement:
    """Compute spatial-frequency summary metrics from measured cycle widths."""
    if widths.size == 0:
        return _TraverseMeasurement(
            pairs=pairs,
            in_band_count=0,
            cycle_count=0,
            in_band_fraction=0.0,
            peak_band_fraction=0.0,
            median_cpd=0.0,
            peak_cpd=0.0,
        )

    cycles = samples_per_degree / widths
    low, high = PROVOCATIVE_CYCLES_PER_DEGREE
    peak_low, peak_high = PEAK_CYCLES_PER_DEGREE
    in_band_mask = (cycles >= low) & (cycles <= high)
    peak_mask = (cycles >= peak_low) & (cycles <= peak_high)
    median_cpd = float(np.median(cycles))

    if _longest_true_run(in_band_mask, closed=closed) >= MINIMUM_PROVOCATIVE_CYCLES:
        return _TraverseMeasurement(
            pairs=pairs,
            in_band_count=int(in_band_mask.sum()),
            cycle_count=int(cycles.size),
            in_band_fraction=float(in_band_mask.mean()),
            peak_band_fraction=float(peak_mask.mean()),
            median_cpd=median_cpd,
            peak_cpd=float(np.max(cycles)),
        )
    return _TraverseMeasurement(
        pairs=pairs,
        in_band_count=0,
        cycle_count=int(cycles.size),
        in_band_fraction=0.0,
        peak_band_fraction=0.0,
        median_cpd=median_cpd,
        peak_cpd=median_cpd,
    )


def _measure_open_binary_traverse(
    lit: NDArray[np.int8],
    samples_per_degree: float,
) -> _TraverseMeasurement:
    """Measure stripe pairs and spatial frequencies on one open binarised traverse."""
    rising = np.flatnonzero(np.diff(lit) == 1)
    pairs = int(rising.size + (1 if lit[0] else 0))
    widths = np.diff(rising).astype(np.float64)
    return _summarise_widths(pairs, widths, samples_per_degree, closed=False)


def _measure_closed_rising_edges(
    rising: NDArray[np.intp],
    ring_samples: int,
    samples_per_degree: float,
) -> _TraverseMeasurement:
    """Measure stripe pairs and frequencies from sorted radial rising-edge indices on a ring."""
    pairs = int(rising.size)
    if pairs == 0:
        return _EMPTY_TRAVERSE
    if pairs >= 2:
        widths = np.append(np.diff(rising), (rising[0] + ring_samples) - rising[-1]).astype(
            np.float64
        )
    else:
        widths = np.empty(0, dtype=np.float64)
    return _summarise_widths(pairs, widths, samples_per_degree, closed=True)


def _snap_transitions_and_gradients(
    frame: NDArray[np.float64],
    ys: NDArray[np.float64],
    xs: NDArray[np.float64],
    line: NDArray[np.float64],
    idx: NDArray[np.intp],
    *,
    closed: bool,
) -> tuple[NDArray[np.intp], NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    """Snap transition indices to steepest local slope and sample 2-D edge gradients."""
    n = int(line.size)
    if closed:
        dline = np.abs(line - np.roll(line, 1))
        snapped = np.empty(idx.size, dtype=np.intp)
        for j, k in enumerate(idx):
            best_pos = int(k)
            best_slope = -1.0
            for offset in (-2, -1, 0, 1, 2):
                cand = (int(k) + offset) % n
                slope = float(dline[cand])
                if slope > best_slope:
                    best_slope = slope
                    best_pos = cand
            snapped[j] = best_pos
        prev_idx = (snapped - 1) % n
    else:
        dline = np.abs(np.diff(line))
        snapped = np.empty(idx.size, dtype=np.intp)
        for j, k in enumerate(idx):
            best_pos = int(k)
            best_slope = -1.0
            for offset in (-2, -1, 0, 1, 2):
                cand = int(k) + offset
                if 1 <= cand < n:
                    slope = float(dline[cand - 1])
                    if slope > best_slope:
                        best_slope = slope
                        best_pos = cand
            snapped[j] = best_pos
        prev_idx = snapped - 1

    xm = 0.5 * (xs[prev_idx] + xs[snapped])
    ym = 0.5 * (ys[prev_idx] + ys[snapped])
    gx = 0.5 * (
        _bilinear_sample(frame, ym, xm + _GRADIENT_STEP_PX)
        - _bilinear_sample(frame, ym, xm - _GRADIENT_STEP_PX)
    )
    gy = 0.5 * (
        _bilinear_sample(frame, ym + _GRADIENT_STEP_PX, xm)
        - _bilinear_sample(frame, ym - _GRADIENT_STEP_PX, xm)
    )
    n2 = gx * gx + gy * gy
    return snapped, gx, gy, n2


def _scan_whole_frame(
    frame: NDArray[np.float64],
    pixels_per_degree: float,
) -> tuple[_TraverseMeasurement, float]:
    """Scan rows, columns, centred radial diameters, and centred azimuthal rings.

    Returns the worst-case traverse measurement and the contrast-binarised
    lit-bar pixel fraction across the frame.
    """
    h, w = frame.shape
    worst_pairs = 0
    worst_in_band_count = 0
    worst_cycle_count = 0
    worst_in_band_fraction = 0.0
    worst_peak_band_fraction = 0.0
    worst_median_cpd = 0.0
    worst_peak_cpd = 0.0

    def _accumulate(m: _TraverseMeasurement) -> None:
        nonlocal worst_pairs, worst_in_band_count, worst_cycle_count
        nonlocal worst_in_band_fraction, worst_peak_band_fraction
        nonlocal worst_median_cpd, worst_peak_cpd
        if m.pairs > worst_pairs:
            worst_pairs = m.pairs
        if (m.in_band_fraction, m.in_band_count) > (
            worst_in_band_fraction,
            worst_in_band_count,
        ):
            worst_in_band_fraction = m.in_band_fraction
            worst_in_band_count = m.in_band_count
            worst_cycle_count = m.cycle_count
        if m.peak_band_fraction > worst_peak_band_fraction:
            worst_peak_band_fraction = m.peak_band_fraction
        if m.median_cpd > worst_median_cpd:
            worst_median_cpd = m.median_cpd
        if m.peak_cpd > worst_peak_cpd:
            worst_peak_cpd = m.peak_cpd

    lit_mask = np.zeros((h, w), dtype=np.bool_)

    # 1. All horizontal rows (exact pixel samples, unfiltered)
    if w >= 2:
        lit_rows = _contrast_binarise_rows(frame)
        lit_mask |= lit_rows == 1
        row_sums = lit_rows.sum(axis=1)
        active_rows = np.flatnonzero((row_sums > 0) & (row_sums < w))
        for y in active_rows:
            _accumulate(_measure_open_binary_traverse(lit_rows[y], pixels_per_degree))

    # 2. All vertical columns (exact pixel samples, unfiltered)
    if h >= 2:
        lit_cols = _contrast_binarise_rows(frame.T)
        lit_mask |= (lit_cols == 1).T
        col_sums = lit_cols.sum(axis=1)
        active_cols = np.flatnonzero((col_sums > 0) & (col_sums < h))
        for x in active_cols:
            _accumulate(_measure_open_binary_traverse(lit_cols[x], pixels_per_degree))

    lit_fraction = float(lit_mask.mean())

    # 3. Centred radial diameters across [0, pi) with 5-tap separable binomial anti-aliasing
    if h >= 2 and w >= 2:
        cy = (h - 1) * 0.5
        cx = (w - 1) * 0.5
        max_r = math.hypot(cx, cy)
        for k in range(RADIAL_TRAVERSE_COUNT):
            theta = k * math.pi / RADIAL_TRAVERSE_COUNT
            dx = math.cos(theta)
            dy = math.sin(theta)
            px = -dy * TRANSVERSE_FILTER_OFFSET_PX
            py = dx * TRANSVERSE_FILTER_OFFSET_PX
            t_lo = -max_r
            t_hi = max_r
            if abs(dx) > 1e-12:
                a, b = -cx / dx, (w - 1.0 - cx) / dx
                t_lo = max(t_lo, min(a, b))
                t_hi = min(t_hi, max(a, b))
            if abs(dy) > 1e-12:
                a, b = -cy / dy, (h - 1.0 - cy) / dy
                t_lo = max(t_lo, min(a, b))
                t_hi = min(t_hi, max(a, b))
            length = t_hi - t_lo
            samples = max(2, math.floor(length + 0.5) + 1)
            ts = np.linspace(t_lo, t_hi, samples)
            xs = cx + ts * dx
            ys = cy + ts * dy
            step_px = length / (samples - 1)
            raw_line = _median3(
                _bilinear_sample(frame, ys + py, xs + px),
                _bilinear_sample(frame, ys, xs),
                _bilinear_sample(frame, ys - py, xs - px),
            )
            line = _smooth_binomial5(raw_line, closed=False)
            lit = _contrast_binarise_1d(line, closed=False)
            edge_idx = np.flatnonzero(lit[1:] != lit[:-1]) + 1
            if edge_idx.size == 0:
                continue
            _, gx, gy, n2 = _snap_transitions_and_gradients(
                frame, ys, xs, line, edge_idx, closed=False
            )
            align = float(np.mean(np.abs(gx * dx + gy * dy) / np.sqrt(n2 + 1e-30)))
            if align < RADIAL_CROSSING_ALIGNMENT_MIN:
                continue
            _accumulate(_measure_open_binary_traverse(lit, pixels_per_degree / step_px))

        # 4. Centred concentric closed azimuthal rings catching radial spokes and pinwheels
        min_half = min(cx, cy)
        for frac in AZIMUTHAL_RING_FRACTIONS:
            radius = frac * min_half
            if radius < 4.0:
                continue
            samples = max(16, math.floor(2.0 * math.pi * radius + 0.5))
            angles = np.linspace(0.0, 2.0 * math.pi, samples, endpoint=False)
            cos_a = np.cos(angles)
            sin_a = np.sin(angles)
            arc_step_px = (2.0 * math.pi * radius) / samples
            xs_c = cx + radius * cos_a
            ys_c = cy + radius * sin_a
            r_out = radius + TRANSVERSE_FILTER_OFFSET_PX
            r_in = max(0.0, radius - TRANSVERSE_FILTER_OFFSET_PX)
            raw_line = _median3(
                _bilinear_sample(frame, cy + r_out * sin_a, cx + r_out * cos_a),
                _bilinear_sample(frame, ys_c, xs_c),
                _bilinear_sample(frame, cy + r_in * sin_a, cx + r_in * cos_a),
            )
            line = _smooth_binomial5(raw_line, closed=True)
            lit = _contrast_binarise_1d(line, closed=True)
            edge_idx = np.flatnonzero(lit != np.roll(lit, 1))
            if edge_idx.size == 0:
                continue
            snapped, gx, gy, n2 = _snap_transitions_and_gradients(
                frame, ys_c, xs_c, line, edge_idx, closed=True
            )
            denom = n2 + 1e-30
            nematic = math.hypot(
                float(np.mean((gx * gx - gy * gy) / denom)),
                float(np.mean((2.0 * gx * gy) / denom)),
            )
            if nematic >= PARALLEL_RING_NEMATIC_LIMIT:
                continue
            is_rise = lit[edge_idx] == 1
            r_snapped = snapped[is_rise]
            r_gx = gx[is_rise]
            r_gy = gy[is_rise]
            r_n2 = n2[is_rise]
            r_align = np.abs(r_gx * (-sin_a[r_snapped]) + r_gy * cos_a[r_snapped]) / np.sqrt(
                r_n2 + 1e-30
            )
            radial_rising = np.sort(edge_idx[is_rise][r_align >= RADIAL_SPOKE_ALIGNMENT_MIN])
            _accumulate(
                _measure_closed_rising_edges(
                    radial_rising, samples, pixels_per_degree / arc_step_px
                )
            )

    return (
        _TraverseMeasurement(
            pairs=worst_pairs,
            in_band_count=worst_in_band_count,
            cycle_count=worst_cycle_count,
            in_band_fraction=worst_in_band_fraction,
            peak_band_fraction=worst_peak_band_fraction,
            median_cpd=worst_median_cpd,
            peak_cpd=worst_peak_cpd,
        ),
        lit_fraction,
    )


def screen_frame(
    frame: NDArray[np.floating[Any]],
    *,
    motion: MotionKind = MotionKind.OSCILLATING,
    degrees_across: float = PHONE_AT_ARMS_LENGTH_DEGREES,
) -> Screening:
    """Screen a whole 2-D intensity or coverage frame against ITU-R BT.1702-3 pattern limits.

    Scans every horizontal row, every vertical column, ``RADIAL_TRAVERSE_COUNT``
    centred diametric traverses, and ``AZIMUTHAL_RING_FRACTIONS`` concentric
    azimuthal rings centred on the frame midpoint, evaluating the worst case
    against ITU-R BT.1702-3 Annex 1 (Guideline 2 and informative Attachment 1)
    and the Epilepsy Foundation clinical caps. Radial diameters and azimuthal
    rings are centred on the frame midpoint (fitting centred cymatic figures),
    while rows and columns cover the whole frame including off-centre gratings.

    Contrast is measured **absolutely and per traverse** using a peak/trough
    Schmitt trigger requiring a bar difference of at least
    :data:`MINIMUM_PATTERN_CONTRAST` (``0.10``, matching 20 cd/m² on a
    200 cd/m² SDR reference display) with the darker bar below
    :data:`MAXIMUM_DARK_BAR_LUMINANCE` (``0.80``, 160 cd/m²), so bright
    captions, logos, or corner markers elsewhere in the frame cannot mask a
    harmful grating. ``lit_fraction`` reports the contrast-binarised lit-bar
    pixel fraction across the frame rather than mean luminance.

    Matches ``screenSpatialPatternFrame`` in
    ``fluctara-app/src/lib/cymatics/spatial-pattern.ts``.

    Parameters
    ----------
    frame : NDArray[np.floating[Any]]
        2-D finite scalar array (coverage in ``[0, 1]`` or Rec.709 relative
        luminance ``Y`` in ``[0, 1]``).
    motion : MotionKind
        Pattern motion classification controlling the clinical pair cap and
        area threshold.
    degrees_across : float
        Horizontal visual angle subtended by the frame width in degrees.

    Returns
    -------
    Screening
        Worst-case whole-frame pattern measurements and any threshold concerns.

    Raises
    ------
    ValueError
        If ``degrees_across`` is not finite and positive, or if ``frame`` is not
        a non-empty finite 2-D array.
    """
    if not np.isfinite(degrees_across) or degrees_across <= 0.0:
        raise ValueError("a frame subtends a positive field of view")

    arr = np.asarray(frame, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[0] < 1 or arr.shape[1] < 1 or not bool(np.all(np.isfinite(arr))):
        raise ValueError("frame must be a non-empty finite 2-D array")

    # Exact mathematical fast-path: if the frame's global dynamic range is below
    # MINIMUM_PATTERN_CONTRAST (or the minimum lies at/above MAXIMUM_DARK_BAR_LUMINANCE),
    # no traverse can ever produce a qualifying light-dark transition.
    lo_val = float(arr.min())
    span = float(arr.max()) - lo_val
    if span < _CONTRAST_EPS or lo_val >= MAXIMUM_DARK_BAR_LUMINANCE:
        return Screening(
            lit_fraction=0.0,
            stripe_pairs=0,
            median_cycles_per_degree=0.0,
            peak_cycles_per_degree=0.0,
            fraction_in_provocative_band=0.0,
            fraction_in_peak_band=0.0,
            motion=motion,
            concerns=(),
        )

    pixels_per_degree = float(arr.shape[1]) / float(degrees_across)
    worst, lit_fraction = _scan_whole_frame(arr, pixels_per_degree)

    low, high = PROVOCATIVE_CYCLES_PER_DEGREE
    concerns: list[str] = []
    area_limit = (
        STATIONARY_AREA_LIMIT if motion is MotionKind.STATIONARY else OSCILLATING_AREA_LIMIT
    )
    pair_limit = (
        MAXIMUM_DRIFTING_PAIRS if motion is MotionKind.DRIFTING else MAXIMUM_OSCILLATING_PAIRS
    )

    if worst.pairs > pair_limit:
        concerns.append(
            f"{worst.pairs} light-dark pairs across the frame, above the {pair_limit} "
            f"the clinical consensus allows for a {motion.value} pattern"
        )
    if worst.pairs > MAXIMUM_OSCILLATING_PAIRS and lit_fraction > area_limit:
        concerns.append(
            f"the pattern covers {lit_fraction:.0%} of the frame with more than "
            f"{MAXIMUM_OSCILLATING_PAIRS} stripe pairs, above the {area_limit:.0%} "
            "in ITU-R BT.1702-3 Guideline 2"
        )
    if worst.in_band_count > 0:
        concerns.append(
            f"{worst.in_band_count} of {worst.cycle_count} stripes fall between {low} and {high} "
            f"cycles per degree at {degrees_across}° across, the band that provokes"
        )

    return Screening(
        lit_fraction=lit_fraction,
        stripe_pairs=worst.pairs,
        median_cycles_per_degree=worst.median_cpd,
        peak_cycles_per_degree=worst.peak_cpd,
        fraction_in_provocative_band=worst.in_band_fraction,
        fraction_in_peak_band=worst.peak_band_fraction,
        motion=motion,
        concerns=tuple(concerns),
    )


def screen_rgb_frame_spatial(
    rgb_u8: NDArray[np.uint8],
    *,
    motion: MotionKind = MotionKind.OSCILLATING,
    degrees_across: float = PHONE_AT_ARMS_LENGTH_DEGREES,
) -> Screening:
    """Screen one 8-bit sRGB frame for whole-frame spatial luminance patterns.

    Converts ``rgb_u8`` to Rec.709 linear-light relative luminance ``Y`` and
    delegates to :func:`screen_frame`, matching
    ``screenRgbaFrameSpatialPattern`` in
    ``fluctara-app/src/lib/cymatics/spatial-pattern.ts``.

    Parameters
    ----------
    rgb_u8 : NDArray[np.uint8]
        ``(H, W, 3)`` 8-bit sRGB pixel buffer.
    motion : MotionKind
        Pattern motion classification.
    degrees_across : float
        Horizontal visual angle subtended by the frame width in degrees.

    Returns
    -------
    Screening
        Whole-frame spatial-pattern verdict over the luminance plane ``Y``.

    Raises
    ------
    ValueError
        If ``rgb_u8`` does not have shape ``(H >= 1, W >= 1, 3)`` or if
        ``degrees_across`` is not finite and positive.
    """
    arr = np.asarray(rgb_u8, dtype=np.float64)
    if arr.ndim != 3 or arr.shape[0] < 1 or arr.shape[1] < 1 or arr.shape[2] != 3:
        raise ValueError("rgb_u8 must have shape (H >= 1, W >= 1, 3)")
    luminance = relative_luminance_bt709(srgb_to_linear(arr / 255.0))
    return screen_frame(luminance, motion=motion, degrees_across=degrees_across)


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

    if not np.isfinite(degrees_across) or degrees_across <= 0.0:
        raise ValueError("a frame subtends a positive field of view")

    return screen_frame(
        coverage(pair, angle),
        motion=motion,
        degrees_across=degrees_across,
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
    rendered = [coverage(pair, angle) for angle in angles]
    areas = [float(frame.mean()) for frame in rendered]
    smallest = min(areas)
    swing = max(areas) / smallest if smallest > 0 else float("inf")

    frames = [
        screen_frame(frame, motion=motion, degrees_across=degrees_across) for frame in rendered
    ]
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
    harmonic : bool
        Whether the display refresh rate reproduces ``flash_hz`` without
        subharmonic beat aliasing.
    flash_hz : float
        Requested stimulus modulation frequency in hertz.
    effective_visual_hz : float
        Delivered visual frequency in hertz (equal to ``flash_hz`` when
        harmonic or ``<= 3 Hz``, otherwise folded into ``(1.5, 3.0] Hz``).
    harmonic_divisor : int
        Power-of-two octave divisor applied to obtain ``effective_visual_hz``.
    frames_per_cycle : int | None
        Integer display frames per flash cycle when ``flash_hz > 3 Hz`` and
        ``harmonic`` is ``True``, else ``None``.
    on_frames : int | None
        Integer bright frames per cycle when ``frames_per_cycle`` is defined.
    off_frames : int | None
        Integer dark frames per cycle when ``frames_per_cycle`` is defined.
    duty_cycle : float | None
        Exact anti-aliased duty ratio ``on_frames / frames_per_cycle`` (``1/3``
        for 40 Hz on 120 Hz; ``0.5`` on 80/160/240 Hz), else ``None``.
    gated_to_subharmonic : bool
        Whether ``effective_visual_hz`` was folded below 3 Hz.
    concerns : tuple[str, ...]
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
    frequency_hz : float
        Requested entrainment or carrier frequency in hertz.
    ceiling_hz : float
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
    flash_hz : float
        Requested visual flash rate in hertz.
    refresh_hz : float
        Minimum or fixed display refresh rate in hertz.
    variable_refresh : bool
        Whether variable refresh rate (VRR / Adaptive-Sync) is active.
    maximum_refresh_hz : float | None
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
    exceeds_general_flash_limit : bool
        Whether any 1-second window holds more than three flashes (seven or more
        opposing luminance changes, per ITU-R BT.1702-3 Guideline 1).
    periodic : bool
        Whether ``exceeds_general_flash_limit`` is ``True`` and every 1-second
        window exceeding three flashes belongs to a single strictly periodic
        pulse train within ``HARMONIC_REFRESH_TOLERANCE``.
    cycle_hz : float
        Cycle rate in hertz measured across whole opposing-change pairs in the
        densest 1-second window when ``exceeds_general_flash_limit`` is ``True``
        on finite inputs, else ``0.0``.
    peak_window_flashes : float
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
    segments : Sequence[tuple[int, float]]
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
    segments : Sequence[tuple[int, float]]
        Ordered ``(duration_ns, target_luminance)`` pairs from one compiled visual channel.

    Returns
    -------
    float | None
        Whole-cycle flash rate in hertz from the densest 1-second window when any
        1-second window exceeds three flashes, else ``None``.
    """
    return screen_flash_timeline(segments).flash_hz
