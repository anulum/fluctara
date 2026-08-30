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

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

import numpy as np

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

#: Horizontal field of view in degrees for the geometry a figure is screened
#: against. A phone held close is the least forgiving common case and is the
#: default, because designing for a television and shipping a file is how the
#: area rules come to be applied to the wrong viewing distance.
PHONE_AT_ARMS_LENGTH_DEGREES = 40.6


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
    if cycles.size and float(np.max(cycles)) >= low:
        inside = float(((cycles >= low) & (cycles <= high)).mean())
        concerns.append(
            f"{inside:.0%} of the stripes fall between {low} and {high} cycles "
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
