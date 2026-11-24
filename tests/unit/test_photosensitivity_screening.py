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

from fluctara.cymatics.fields import (
    DELIVERABLE_SETTINGS,
    FIELD_BUILDERS,
    GATED_FIGURES,
    Style,
    deliverable_pair,
    tunnel_pair,
)
from fluctara.visualization.photosensitivity import (
    MAXIMUM_AREA_SWING,
    MAXIMUM_DRIFTING_PAIRS,
    MAXIMUM_OSCILLATING_PAIRS,
    OSCILLATING_AREA_LIMIT,
    PEAK_CYCLES_PER_DEGREE,
    PROVOCATIVE_CYCLES_PER_DEGREE,
    MotionKind,
    Screening,
    screen,
    screen_cycle,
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


def test_the_band_figures_now_sit_under_the_area_rule_they_used_to_breach() -> None:
    """They painted the positive half of the whole frame, which is half of it.

    The rule is a quarter. Confining each figure to the disc it is actually drawn
    on — rather than to the rectangle it happened to be painted into — brought all
    four under without touching the winding that gives them their character.
    """

    for name in ("spiral-right", "spiral-left", "double-spiral", "tunnel"):
        assert screening(name).lit_fraction < OSCILLATING_AREA_LIMIT, name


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


def test_a_concern_is_never_raised_to_report_that_nothing_is_wrong() -> None:
    """It was: the spatial-frequency concern fired whenever any stripe touched
    the band and then printed the share rounded to a percentage, so a figure with
    one stripe in it was refused by a sentence reading "0% of the stripes fall".
    A refusal has to say what is wrong in the words it says it in."""

    for name in FIELD_BUILDERS:
        for concern in screening(name).concerns:
            assert not concern.startswith("0 of"), f"{name}: {concern}"
            assert "0%" not in concern, f"{name}: {concern}"


def test_a_single_frame_cannot_see_what_a_whole_exchange_shows() -> None:
    """The hole this module had, pinned so it cannot be reopened.

    Screening one frame said Chladni was the one figure that cleared. Screened
    across a whole exchange it is one of the figures that does not: its lit area
    swings by half, which is the entire frame changing brightness. A screening
    function that takes an angle is a measurement of a still, and a delivered
    figure is not a still.
    """

    assert screening("chladni").passes
    assert not screen_cycle(FIELD_BUILDERS["chladni"](resolution=192, aspect=WIDE)).passes


def test_the_swing_bound_is_what_separates_the_sold_set_from_the_gated_one() -> None:
    """And every figure lands on the side the vocabulary says it does."""

    for name in DELIVERABLE_SETTINGS:
        assert screen_cycle(deliverable_pair(name, 192, WIDE)).area_swing <= MAXIMUM_AREA_SWING
    for name in GATED_FIGURES:
        assert not screen_cycle(FIELD_BUILDERS[name](resolution=192, aspect=WIDE)).passes


def test_a_still_frame_reports_no_swing_because_it_cannot_have_one() -> None:
    """So the field is never mistaken for a measurement that was made."""

    assert screening("tunnel").area_swing == 1.0


def test_screening_an_exchange_needs_more_than_one_angle() -> None:
    with pytest.raises(ValueError, match="more than one angle"):
        screen_cycle(FIELD_BUILDERS["membrane"](resolution=32, aspect=1.0), samples=1)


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


def test_temporal_flash_subharmonic_and_refresh_harmonicity() -> None:
    """ITU-R BT.1702-3 temporal flash rules match the frontend visual-dose contract."""
    from fluctara.visualization.photosensitivity import (
        MAXIMUM_GENERAL_FLASH_HZ,
        MINIMUM_QUALIFIED_GAMMA_HZ,
        assess_refresh_harmonicity,
        detect_repetitive_flash_hz,
        safe_subharmonic_hz,
        screen_flash_timeline,
    )

    assert MAXIMUM_GENERAL_FLASH_HZ == 3.0
    assert MINIMUM_QUALIFIED_GAMMA_HZ == 30.0
    assert safe_subharmonic_hz(2.5) == (2.5, 1, False)
    assert safe_subharmonic_hz(40.0) == (2.5, 16, True)
    assert safe_subharmonic_hz(15.0) == (1.875, 8, True)
    assert safe_subharmonic_hz(6.0, 3.0) == (3.0, 2, True)
    # Extreme finite IEEE-754 ratios must never raise OverflowError.
    eff_hi, div_hi, gated_hi = safe_subharmonic_hz(1e308, 0.5)
    assert gated_hi is True and 0.25 < eff_hi <= 0.5 and div_hi == 1 << 1025
    eff_ext, div_ext, gated_ext = safe_subharmonic_hz(1e308, 1e-300)
    assert gated_ext is True and 0.5e-300 < eff_ext <= 1e-300 and div_ext == 1 << 2020
    assert safe_subharmonic_hz(0.0) == (0.0, 1, True)
    assert safe_subharmonic_hz(float("nan")) == (0.0, 1, True)
    with pytest.raises(ValueError, match="ceiling_hz"):
        safe_subharmonic_hz(10.0, 0.0)

    s_sub3 = assess_refresh_harmonicity(2.0, 60.0)
    assert s_sub3.passes is True
    assert s_sub3.frames_per_cycle is None

    # 20 Hz on 120 Hz is harmonically divisible (6 frames/cycle) yet inside (3, 30) Hz -> refused!
    s_provocative = assess_refresh_harmonicity(20.0, 120.0)
    assert s_provocative.passes is False
    assert s_provocative.harmonic is False
    assert s_provocative.gated_to_subharmonic is True
    assert s_provocative.effective_visual_hz == 2.5
    assert "photoparoxysmal provocation band" in s_provocative.concerns[0]

    # Sub-threshold (<= 3 flashes in any 1 s window) returns None.
    assert detect_repetitive_flash_hz([(25_000_000, 45.0), (25_000_000, 0.2)]) is None
    assert detect_repetitive_flash_hz([(0, 45.0), (0, 0.2), (0, 45.0), (0, 0.2)]) is None
    assert detect_repetitive_flash_hz([(10_000_000, 45.0)] * 4) is None
    assert (
        detect_repetitive_flash_hz(
            [(10_000_000, 45.0), (10_000_000, 0.2), (10_000_000, 45.0), (10_000_000, 45.0)]
        )
        is None
    )
    assert (
        detect_repetitive_flash_hz(
            [(10_000_000, 45.0), (10_000_000, 0.2), (30_000_000, 45.0), (30_000_000, 0.2)]
        )
        is None
    )
    assert detect_repetitive_flash_hz([(250_000_000, 45.0), (250_000_000, 0.2)] * 4) is None
    assert detect_repetitive_flash_hz([(166_666_667, 45.0), (166_666_667, 0.2)] * 5) is None

    # Shared cross-language adversarial & periodic fixture set:
    # 1. Standard 20 Hz square wave (40 segments = 1 s).
    std_20 = screen_flash_timeline([(25_000_000, 45.0), (25_000_000, 0.2)] * 20)
    assert std_20.exceeds_general_flash_limit is True
    assert std_20.periodic is True
    assert std_20.flash_hz == pytest.approx(20.0)

    # 2. Alternating 45/55 ms periods (~20 Hz, non-periodic).
    bimodal_20 = screen_flash_timeline(
        [(22_000_000, 45.0), (23_000_000, 0.2), (27_000_000, 45.0), (28_000_000, 0.2)] * 10
    )
    assert bimodal_20.exceeds_general_flash_limit is True
    assert bimodal_20.periodic is False
    assert bimodal_20.flash_hz == pytest.approx(20.0)

    # 3. One slow lead-in pair (500 ms, 10.0), (500 ms, 10.5), then 20 Hz train.
    slow_lead_20 = screen_flash_timeline(
        [(500_000_000, 10.0), (500_000_000, 10.5)] + [(25_000_000, 45.0), (25_000_000, 0.2)] * 20
    )
    assert slow_lead_20.exceeds_general_flash_limit is True
    assert slow_lead_20.periodic is False
    assert slow_lead_20.flash_hz == pytest.approx(20.0)

    # 4. Three-level staircase 45.0 / 20.0 / 0.2 at 16.7 ms each (~20 Hz dark-bright cycle).
    staircase_20 = screen_flash_timeline(
        [(16_700_000, 45.0), (16_700_000, 20.0), (16_700_000, 0.2)] * 20
    )
    assert staircase_20.exceeds_general_flash_limit is True
    assert staircase_20.flash_hz == pytest.approx(1_000_000_000.0 / 50_100_000.0)

    # 5. Periodic 40 Hz 1/3-duty train starting after a 2 s steady dark segment.
    steady_lead_40 = screen_flash_timeline(
        [(2_000_000_000, 0.2)] + [(8_333_333, 45.0), (16_666_667, 0.2)] * 40
    )
    assert steady_lead_40.exceeds_general_flash_limit is True
    assert steady_lead_40.periodic is True
    assert steady_lead_40.flash_hz == pytest.approx(40.0)

    # 6. Bimodal 22.5/27.5 ms periods averaging 40 Hz (aliases to 20 Hz subharmonic).
    bimodal_40 = screen_flash_timeline(
        [(11_000_000, 45.0), (11_500_000, 0.2), (13_500_000, 45.0), (14_000_000, 0.2)] * 20
    )
    assert bimodal_40.exceeds_general_flash_limit is True
    assert bimodal_40.periodic is False
    assert bimodal_40.flash_hz == pytest.approx(40.0)

    # 7. Two separated bursts at different rates (40 Hz then 2 s steady then 50 Hz -> non-periodic).
    multi_rate = screen_flash_timeline(
        [(12_500_000, 45.0), (12_500_000, 0.2)] * 10
        + [(2_000_000_000, 0.2)]
        + [(10_000_000, 45.0), (10_000_000, 0.2)] * 10
    )
    assert multi_rate.exceeds_general_flash_limit is True
    assert multi_rate.periodic is False
    assert multi_rate.flash_hz == pytest.approx(50.0)

    # 8. Non-finite luminance fails closed.
    nan_screen = screen_flash_timeline([(25_000_000, float("nan")), (25_000_000, 0.2)])
    assert nan_screen.exceeds_general_flash_limit is True
    assert nan_screen.periodic is False
    assert nan_screen.flash_hz is None

    s_120 = assess_refresh_harmonicity(40.0, 120.0)
    assert s_120.passes is True
    assert s_120.frames_per_cycle == 3
    assert (s_120.on_frames, s_120.off_frames) == (1, 2)
    assert s_120.duty_cycle == pytest.approx(1.0 / 3.0)

    for hz, frames in ((80.0, 2), (160.0, 4), (240.0, 6)):
        res = assess_refresh_harmonicity(40.0, hz)
        assert res.passes is True
        assert res.frames_per_cycle == frames
        assert res.duty_cycle == 0.5

    s_144 = assess_refresh_harmonicity(40.0, 144.0)
    assert s_144.passes is False
    assert s_144.gated_to_subharmonic is True
    assert s_144.effective_visual_hz == 2.5

    s_vrr = assess_refresh_harmonicity(40.0, 120.0, variable_refresh=True, maximum_refresh_hz=144.0)
    assert s_vrr.passes is False
    assert "variable refresh" in s_vrr.concerns[0]

    s_bad = assess_refresh_harmonicity(-1.0, 120.0)
    assert s_bad.passes is False
    assert s_bad.effective_visual_hz == 0.0
