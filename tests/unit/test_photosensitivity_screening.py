# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Photosensitivity screening tests
"""That the screening measures what the published thresholds actually say.

The figures were drawn before anyone measured them against pattern guidance.
Seven of the eight carry at least one concern, and these tests pin that state so
it is a recorded fact rather than something rediscovered later.
"""

from __future__ import annotations

import numpy as np
import pytest

from fluctara.cymatics.fields import FIELD_BUILDERS, Style, tunnel_pair
from fluctara.visualization.photosensitivity import (
    MAXIMUM_DRIFTING_PAIRS,
    MAXIMUM_OSCILLATING_PAIRS,
    OSCILLATING_AREA_LIMIT,
    PEAK_CYCLES_PER_DEGREE,
    PROVOCATIVE_CYCLES_PER_DEGREE,
    MotionKind,
    Screening,
    screen,
)

WIDE = 16 / 9

#: How each figure actually moves. The spirals and the tunnel flow steadily in
#: one direction; the plate and drumhead figures exchange orientation, which is
#: a reversal.
MOTION = {
    "spiral-right": MotionKind.DRIFTING,
    "spiral-left": MotionKind.DRIFTING,
    "double-spiral": MotionKind.DRIFTING,
    "tunnel": MotionKind.DRIFTING,
}


def screening(name: str, angle: float = 0.3) -> Screening:
    return screen(
        FIELD_BUILDERS[name](resolution=256, aspect=WIDE),
        angle,
        motion=MOTION.get(name, MotionKind.OSCILLATING),
    )


# --- the thresholds are the published ones ------------------------------------


def test_the_thresholds_are_the_numbers_the_sources_give() -> None:
    """Transcribed, not chosen. Changing one is changing which source is cited."""

    assert MAXIMUM_OSCILLATING_PAIRS == 5
    assert MAXIMUM_DRIFTING_PAIRS == 8
    assert OSCILLATING_AREA_LIMIT == 0.25
    assert PROVOCATIVE_CYCLES_PER_DEGREE == (1.0, 8.0)
    assert PEAK_CYCLES_PER_DEGREE == (2.0, 4.0)


# --- what our own figures measure ---------------------------------------------


def test_the_band_figures_cover_more_of_the_frame_than_the_area_rule_allows() -> None:
    """Painting the positive half is half the frame, and the rule is a quarter."""

    for name in ("spiral-right", "spiral-left", "double-spiral", "tunnel"):
        assert screening(name).lit_fraction > OSCILLATING_AREA_LIMIT, name


def test_the_nodal_figures_stay_well_under_the_area_rule() -> None:
    """Thin nodal lines, so area is not where these are in difficulty."""

    for name in ("chladni", "faraday", "membrane", "concentric"):
        assert screening(name).lit_fraction < 0.10, name


def test_the_tunnel_is_the_one_figure_whose_stripes_land_in_the_provoking_band() -> None:
    """A logarithmic radial phase compresses rings toward the centre, and that
    is where cycles per degree climbs into the range clinicians name."""

    tunnel = screening("tunnel")
    assert tunnel.fraction_in_provocative_band > 0.5
    assert tunnel.peak_cycles_per_degree > PROVOCATIVE_CYCLES_PER_DEGREE[0]

    for name in ("chladni", "faraday", "membrane", "concentric", "double-spiral"):
        assert screening(name).fraction_in_provocative_band == 0.0, name


def test_only_one_figure_screens_clear_today() -> None:
    """Recorded as the measured state, so an improvement is visible as one."""

    clear = sorted(name for name in FIELD_BUILDERS if screening(name).passes)
    assert clear == ["chladni"]


def test_the_log_offset_is_what_bounds_the_tunnel_centre() -> None:
    """The lever, identified by measurement: widening the offset stops the rings
    compressing without limit toward the middle."""

    tight = screen(tunnel_pair(resolution=256, aspect=WIDE), 0.3, motion=MotionKind.DRIFTING)
    import fluctara.cymatics.fields as fields

    original = fields.TUNNEL_LOG_OFFSET
    try:
        fields.TUNNEL_LOG_OFFSET = 0.30
        loose = screen(tunnel_pair(resolution=256, aspect=WIDE), 0.3, motion=MotionKind.DRIFTING)
    finally:
        fields.TUNNEL_LOG_OFFSET = original

    assert loose.peak_cycles_per_degree < tight.peak_cycles_per_degree
    assert loose.stripe_pairs < tight.stripe_pairs


# --- the measurement depends on viewing geometry, and says so -----------------


def test_the_same_figure_screens_differently_at_a_different_viewing_distance() -> None:
    """Cycles per degree is not a property of the file. A figure cannot be
    cleared once for every display."""

    pair = FIELD_BUILDERS["tunnel"](resolution=256, aspect=WIDE)
    near = screen(pair, 0.3, motion=MotionKind.DRIFTING, degrees_across=40.6)
    far = screen(pair, 0.3, motion=MotionKind.DRIFTING, degrees_across=10.9)
    assert far.peak_cycles_per_degree > near.peak_cycles_per_degree


def test_a_frame_that_subtends_nothing_is_refused() -> None:
    pair = FIELD_BUILDERS["chladni"](resolution=64, aspect=WIDE)
    with pytest.raises(ValueError, match="positive field"):
        screen(pair, 0.0, degrees_across=0.0)


# --- the limits of the screening are part of it -------------------------------


def test_passing_is_reported_as_nothing_measured_failing_not_as_safety() -> None:
    """The regulatory thresholds are in candelas and a downloaded file plays on
    an unmeasured display, so luminance is outside what this can check."""

    from fluctara.visualization import photosensitivity

    doc = photosensitivity.__doc__ or ""
    assert "cannot screen luminance" in doc
    assert "has not been shown to be safe" in doc
    assert photosensitivity.screen.__doc__


def test_a_drifting_pattern_is_held_to_the_clinical_cap_not_the_broadcast_exemption() -> None:
    """ITU-R and Ofcom exempt smoothly flowing patterns outright; the Epilepsy
    Foundation consensus does not, and the stricter reading is the one applied."""

    pair = FIELD_BUILDERS["tunnel"](resolution=256, aspect=WIDE)
    drifting = screen(pair, 0.3, motion=MotionKind.DRIFTING)
    assert any("drifting pattern" in concern for concern in drifting.concerns)


def test_the_reported_numbers_are_the_ones_the_concerns_are_drawn_from() -> None:
    """A report whose prose disagrees with its own measurements is worse than
    no report."""

    result = screening("tunnel")
    assert f"{result.stripe_pairs} light-dark pairs" in result.concerns[0]
    assert 0.0 <= result.fraction_in_peak_band <= 1.0
    assert result.median_cycles_per_degree <= result.peak_cycles_per_degree


def test_a_figure_with_no_stripes_reports_zero_rather_than_failing() -> None:
    """An empty traverse must not divide by nothing."""

    from fluctara.cymatics.fields import FieldPair

    blank = FieldPair(a=np.zeros((32, 32)), b=np.zeros((32, 32)), style=Style.BANDS)
    result = screen(blank, 0.0)
    assert result.peak_cycles_per_degree == 0.0
    assert result.stripe_pairs <= 1
