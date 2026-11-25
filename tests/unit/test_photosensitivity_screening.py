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


def test_whole_frame_spatial_screening_matches_shared_parity_vectors() -> None:
    """Whole-frame row, column, radial, and azimuthal scanning matches shared fixtures."""
    import json
    from pathlib import Path

    from fluctara.visualization.photosensitivity import screen_frame

    fixture_path = (
        Path(__file__).resolve().parents[1] / "fixtures" / "photosensitivity_spatial_vectors.json"
    )
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert payload["schema"] == "fluctara.photosensitivity-spatial-parity-vectors.v1"
    assert len(payload["cases"]) >= 10

    by_name: dict[str, Screening] = {}
    for case in payload["cases"]:
        palette: dict[str, float] = case["palette"]
        arr = np.array(
            [[palette[ch] for ch in row] for row in case["rows"]],
            dtype=np.float64,
        )
        assert arr.shape == (case["height"], case["width"])
        res = screen_frame(
            arr,
            motion=MotionKind(case["motion"]),
            degrees_across=float(case["degrees_across"]),
        )
        exp = case["expected"]
        assert res.passes is exp["passes"], case["name"]
        assert res.stripe_pairs == exp["stripe_pairs"], case["name"]
        assert res.lit_fraction == pytest.approx(exp["lit_fraction"], abs=1e-9), case["name"]
        assert res.median_cycles_per_degree == pytest.approx(
            exp["median_cycles_per_degree"], abs=1e-6
        ), case["name"]
        assert res.peak_cycles_per_degree == pytest.approx(
            exp["peak_cycles_per_degree"], abs=1e-6
        ), case["name"]
        assert res.fraction_in_provocative_band == pytest.approx(
            exp["fraction_in_provocative_band"], abs=1e-6
        ), case["name"]
        assert res.fraction_in_peak_band == pytest.approx(exp["fraction_in_peak_band"], abs=1e-6), (
            case["name"]
        )
        by_name[case["name"]] = res

    # Vertical grating (exact 12, never ring-double-counted), pinwheel, diagonal,
    # off-centre column-only strip, and all four absolute-contrast overlay witnesses are refused:
    assert not by_name["vertical_grating_12_pairs"].passes
    assert by_name["vertical_grating_12_pairs"].stripe_pairs == 12
    assert not by_name["radial_pinwheel_10_spokes"].passes
    assert by_name["radial_pinwheel_10_spokes"].stripe_pairs == 10
    assert not by_name["diagonal_grating_10_pairs"].passes
    assert not by_name["offcentre_top_third_grating"].passes
    assert not by_name["offcentre_provocative_2_4cpd_patch"].passes
    assert by_name["offcentre_provocative_2_4cpd_patch"].fraction_in_provocative_band == 1.0
    assert by_name["offcentre_provocative_2_4cpd_patch"].fraction_in_peak_band == 1.0
    assert not by_name["radial_wrapped_provocative_sector"].passes
    assert not by_name["dim_grating_12_pairs_y000_020"].passes
    assert not by_name["dim_grating_12_pairs_with_white_caption"].passes
    assert not by_name["mid_grating_12_pairs_with_corner_dots"].passes
    assert not by_name["srgb_63_137_grating_with_white_caption"].passes
    assert not by_name["dim_drifting_6_pairs_area_refusal"].passes
    assert by_name["dim_drifting_6_pairs_area_refusal"].stripe_pairs == 6
    assert by_name["dim_drifting_6_pairs_area_refusal"].lit_fraction == pytest.approx(0.5)
    assert not by_name["offcentre_left_edge_column_only_10_pairs"].passes
    assert by_name["offcentre_left_edge_column_only_10_pairs"].stripe_pairs == 10

    # Orientation-invariant 4-pair gratings, isoluminant fields, and sparse bars pass:
    assert by_name["safe_4_pair_vertical_stripes"].passes
    assert by_name["safe_4_pair_vertical_stripes"].stripe_pairs == 4
    assert by_name["safe_4_pair_horizontal_stripes"].passes
    assert by_name["safe_4_pair_horizontal_stripes"].stripe_pairs == 4
    assert by_name["isoluminant_y018_jitter"].passes
    assert by_name["isoluminant_y018_jitter"].stripe_pairs == 0
    assert by_name["isoluminant_y050_jitter"].passes
    assert by_name["isoluminant_y050_jitter"].stripe_pairs == 0
    assert by_name["safe_sparse_bars_4_pairs"].passes


def test_whole_frame_refuses_vertical_and_radial_pairs_and_passes_isoluminant_rgb() -> None:
    """Vertical and radial FieldPairs are refused via screen(), while isoluminant sRGB passes."""
    from fluctara.cymatics.fields import FieldPair, coverage
    from fluctara.visualization.isoluminant import render_isoluminant_field_srgb
    from fluctara.visualization.photosensitivity import screen_frame, screen_rgb_frame_spatial

    h, w = 64, 64
    yy, xx = np.mgrid[0:h, 0:w]

    # Vertical grating (horizontal stripes -> centre row is completely constant):
    vert_field = np.sin(2.0 * np.pi * 10.0 * yy / h)
    vert_pair = FieldPair(a=vert_field, b=vert_field, style=Style.BANDS)
    vert_screen = screen(vert_pair, 0.0, motion=MotionKind.OSCILLATING)
    assert not vert_screen.passes
    assert vert_screen.stripe_pairs > MAXIMUM_OSCILLATING_PAIRS

    # Radial 10-spoke pinwheel (centre row only sees 2 spokes):
    th = np.arctan2(yy - (h - 1) * 0.5, xx - (w - 1) * 0.5)
    rr = np.hypot(yy - (h - 1) * 0.5, xx - (w - 1) * 0.5)
    radial_field = np.where(rr >= 6.0, np.cos(10.0 * th), -1.0)
    radial_pair = FieldPair(a=radial_field, b=radial_field, style=Style.BANDS)
    radial_screen = screen(radial_pair, 0.0, motion=MotionKind.DRIFTING)
    assert not radial_screen.passes
    assert radial_screen.stripe_pairs >= 10

    # Isoluminant sRGB renders across all 6 cymatics palettes stay flat in Y and pass:
    faraday_cov = coverage(deliverable_pair("faraday", resolution=64, aspect=WIDE), 0.3)
    for scheme in ("classic", "water", "golden", "thermal", "chakra", "scpn"):
        iso_rgb = render_isoluminant_field_srgb(faraday_cov, scheme)
        iso_screen = screen_rgb_frame_spatial(iso_rgb, motion=MotionKind.OSCILLATING)
        assert iso_screen.passes, scheme
        assert iso_screen.stripe_pairs == 0, scheme

    # Non-isoluminant high-contrast RGB vertical grating is refused:
    bw_vert = np.where(vert_field[..., None] > 0.0, 255, 0).astype(np.uint8)
    bw_rgb = np.repeat(bw_vert, 3, axis=2)
    bw_screen = screen_rgb_frame_spatial(bw_rgb, motion=MotionKind.OSCILLATING)
    assert not bw_screen.passes
    assert bw_screen.stripe_pairs > MAXIMUM_OSCILLATING_PAIRS

    # Edge cases and input validation:
    with pytest.raises(ValueError, match="positive field"):
        screen_frame(np.zeros((4, 4)), degrees_across=0.0)
    with pytest.raises(ValueError, match="non-empty finite 2-D"):
        screen_frame(np.zeros((4,)))
    with pytest.raises(ValueError, match="non-empty finite 2-D"):
        screen_frame(np.array([[0.0, float("nan")], [1.0, 0.0]]))
    with pytest.raises(ValueError, match="rgb_u8"):
        screen_rgb_frame_spatial(np.zeros((4, 4), dtype=np.uint8))

    # Tiny 1x8, 8x1, 6x6 (skipping small azimuthal radii), single-bar, and stationary area limit:
    row_only = np.array([[0.0, 1.0, 0.0, 1.0, 0.0, 1.0, 0.0, 1.0]])
    assert screen_frame(row_only, motion=MotionKind.OSCILLATING).passes
    col_only = row_only.T
    assert screen_frame(col_only, motion=MotionKind.OSCILLATING).passes
    tiny_2d = np.zeros((6, 6), dtype=np.float64)
    tiny_2d[:, :3] = 1.0
    assert screen_frame(tiny_2d, motion=MotionKind.STATIONARY).stripe_pairs == 1
    # Single-spoke closed azimuthal ring (pairs == 1 on circular traverse):
    one_spoke = np.where((rr >= 6.0) & (np.cos(th) > 0.5), 1.0, 0.0)
    assert screen_frame(one_spoke, motion=MotionKind.OSCILLATING).passes
    # All-lit closed azimuthal ring + dark corner (uniform closed ring returns empty traverse):
    mostly_lit = np.ones((40, 40), dtype=np.float64)
    mostly_lit[0, 0] = 0.0
    assert screen_frame(mostly_lit, motion=MotionKind.OSCILLATING).stripe_pairs <= 1
    # Closed ring with provocative run wrapped across angle 0 where not all cycles are in-band:
    half_ring_prov = np.zeros((64, 64), dtype=np.float64)
    half_ring_prov[rr >= 6.0] = np.where(
        (np.abs(th[rr >= 6.0]) < 0.5 * np.pi) & (np.cos(16.0 * th[rr >= 6.0]) > 0.0),
        1.0,
        0.0,
    )
    wrap_res = screen_frame(half_ring_prov, degrees_across=2.5)
    assert not wrap_res.passes
    assert wrap_res.fraction_in_provocative_band > 0.0
    # 1x1 and 2x2 frames (2x2 exercises the <3 sample short-traverse branch):
    assert screen_frame(np.array([[1.0]])).passes
    assert screen_frame(np.array([[0.0, 1.0], [1.0, 0.0]])).stripe_pairs == 1
    # All-bright high-luminance ripple (>= 0.80 = 160 cd/m^2) has no dark bar:
    assert screen_frame(np.where((yy // 2) % 2 == 0, 1.0, 0.85)).stripe_pairs == 0
    # Off-centre disc touches azimuthal rings with non-radial boundaries (radial_rising == 0):
    off_disc = np.where(np.hypot(xx - 44.0, yy - 31.5) <= 10.0, 1.0, 0.0)
    assert screen_frame(off_disc, motion=MotionKind.OSCILLATING).passes
    # Stationary grating covering >40% area triggers ITU-R BT.1702-3 Guideline 2:
    stat_bars = np.where((yy // 2) % 2 == 0, 1.0, 0.0)
    stat_res = screen_frame(stat_bars, motion=MotionKind.STATIONARY)
    assert not stat_res.passes
    assert any("ITU-R BT.1702-3 Guideline 2" in c for c in stat_res.concerns)


def test_absolute_contrast_orientation_invariance_dim_drifting_area_and_frequency_policy() -> None:
    """Pin 256x256 absolute-contrast overlays, 4-pair orientation invariance, dim drifting RGB
    area refusal, and the current five-cycle spatial-frequency rule (pending owner decision)."""
    from fluctara.visualization.photosensitivity import (
        MINIMUM_PROVOCATIVE_CYCLES,
        screen_frame,
        screen_rgb_frame_spatial,
    )

    n = 256
    yy, xx = np.mgrid[0:n, 0:n]

    # 1. Absolute per-traverse contrast: bright captions / corner dots cannot mask a grating.
    g12_dim = np.where((np.floor(xx * 24.0 / n).astype(int) % 2) == 0, 0.20, 0.00)
    g12_dim_cap = g12_dim.copy()
    g12_dim_cap[:8, :] = 1.0
    assert not screen_frame(g12_dim).passes
    assert not screen_frame(g12_dim_cap).passes

    g12_mid_dots = np.where((np.floor(xx * 24.0 / n).astype(int) % 2) == 0, 0.65, 0.35)
    g12_mid_dots[:6, :6] = 0.0
    g12_mid_dots[-6:, -6:] = 1.0
    assert not screen_frame(g12_mid_dots).passes

    rgb_12 = np.repeat(
        np.where((np.floor(xx * 24.0 / n).astype(int) % 2)[:, :, None] == 0, 137, 63).astype(
            np.uint8
        ),
        3,
        axis=2,
    )
    rgb_12_cap = rgb_12.copy()
    rgb_12_cap[:8, :, :] = 255
    assert not screen_rgb_frame_spatial(rgb_12).passes
    assert not screen_rgb_frame_spatial(rgb_12_cap).passes

    # 2. Orientation-invariant parallel pair count: 4-pair grating scores 4 and passes both ways.
    g4_vert = np.where(((xx // 32) % 2) == 0, 1.0, 0.0)
    g4_horiz = np.where(((yy // 32) % 2) == 0, 1.0, 0.0)
    res_4v = screen_frame(g4_vert, motion=MotionKind.OSCILLATING)
    res_4h = screen_frame(g4_horiz, motion=MotionKind.OSCILLATING)
    assert res_4v.passes and res_4v.stripe_pairs == 4
    assert res_4h.passes and res_4h.stripe_pairs == 4

    # 3. Full-frame dim drifting 6-pair sRGB grating (63/137 -> Y~0.05/0.25) is within the
    # drifting pair cap (8) yet refused through screen_rgb_frame_spatial by the 25% area rule.
    rgb_6_dim = np.repeat(
        np.where((np.floor(xx * 12.0 / n).astype(int) % 2)[:, :, None] == 0, 137, 63).astype(
            np.uint8
        ),
        3,
        axis=2,
    )
    res_6_drift = screen_rgb_frame_spatial(rgb_6_dim, motion=MotionKind.DRIFTING)
    assert not res_6_drift.passes
    assert res_6_drift.stripe_pairs == 6
    assert res_6_drift.lit_fraction == pytest.approx(0.5, abs=0.02)
    assert any("ITU-R BT.1702-3 Guideline 2" in c for c in res_6_drift.concerns)

    # 4. Current spatial-frequency rule (MINIMUM_PROVOCATIVE_CYCLES = 5, pending owner policy
    # decision): 3-pair and 5-pair patches at 3.2 cpd (8 px period, 10 deg across) pass, while
    # a 6-pair patch at 3.2 cpd triggers both the pair limit and the provocative-band concern.
    assert MINIMUM_PROVOCATIVE_CYCLES == 5
    for pair_count, expected_pass in ((3, True), (5, True), (6, False)):
        patch = np.zeros((n, n), dtype=np.float64)
        span_px = pair_count * 8
        x0 = (n - span_px) // 2
        for x in range(x0, x0 + span_px):
            if ((x - x0) // 4) % 2 == 0:
                patch[112:144, x] = 1.0
        patch_res = screen_frame(patch, motion=MotionKind.OSCILLATING, degrees_across=10.0)
        assert patch_res.passes is expected_pass, pair_count
        if not expected_pass:
            assert patch_res.fraction_in_provocative_band > 0.0

    # 5. Oblique diameter-alignment guard (RADIAL_CROSSING_ALIGNMENT_MIN): a single gently
    # rippling 45-degree boundary splitting the frame into one dark half and one bright half
    # (zero grating) is crossed repeatedly at shallow oblique angles by the 45-degree radial
    # diameter. Without the alignment guard that skimming ray fabricates >= 10 phantom pairs
    # and falsely refuses the frame; with the guard active the frame holds at <= 1 pair.
    cx = (n - 1) / 2.0
    cy = (n - 1) / 2.0
    inv_s2 = 1.0 / np.sqrt(2.0)
    u_diag = (xx - cx) * inv_s2 + (yy - cy) * inv_s2
    v_diag = -(xx - cx) * inv_s2 + (yy - cy) * inv_s2
    wavy_split = np.where(v_diag > 3.0 * np.sin(2.0 * np.pi * u_diag / 40.0), 0.90, 0.10)
    res_wavy = screen_frame(wavy_split, motion=MotionKind.OSCILLATING)
    assert res_wavy.passes is True
    assert res_wavy.stripe_pairs <= 1
