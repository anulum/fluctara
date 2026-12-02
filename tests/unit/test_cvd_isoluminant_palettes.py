# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Brettel/Viénot CVD Isoluminant Palette Tests
"""Verify Protanopia, Deuteranopia, and Tritanopia isoluminant LUTs and CVD screening."""

from __future__ import annotations

import numpy as np
import pytest

from fluctara.cymatics.fields import coverage, faraday_pair, sacred_mandala_pair
from fluctara.visualization.isoluminant import (
    CVD_MIN_ENDPOINT_DELTA_E,
    ISOLUMINANT_TARGET_Y,
    MAX_ISOLUMINANT_DELTA_Y,
    MAX_SAFE_RED_RATIO,
    CvdDeficiency,
    cielab_delta_e76,
    cvd_isoluminant_lut_u8,
    cvd_isoluminant_palette_linear,
    linear_rgb_to_cielab,
    project_isoluminant_linear,
    relative_luminance_bt709,
    render_cvd_isoluminant_field_srgb,
    saturated_red_ratio,
    screen_cvd_palette_isoluminant,
    screen_rgb_frames_itu_bt1702,
    simulate_cvd_linear_rgb,
    srgb_to_linear,
)


@pytest.mark.parametrize("deficiency", list(CvdDeficiency))
def test_cvd_simulation_preserves_achromatic_grey_and_is_idempotent(
    deficiency: CvdDeficiency,
) -> None:
    """Viénot/Brettel simulation preserves D65 neutrals and is idempotent on in-gamut colours."""

    for level in (0.0, 0.18, 0.5, 1.0):
        grey = np.asarray((level, level, level), dtype=np.float64)
        sim = simulate_cvd_linear_rgb(grey, deficiency)
        assert np.allclose(sim, grey, atol=1e-12)

    mid_colour = np.asarray((0.25, 0.18, 0.30), dtype=np.float64)
    once = simulate_cvd_linear_rgb(mid_colour, deficiency)
    twice = simulate_cvd_linear_rgb(once, deficiency)
    assert np.allclose(twice, once, atol=1e-10)


def test_tritanopia_brettel_half_planes_are_continuous_across_achromatic_seam() -> None:
    """Brettel (1997) tritanopia half-planes join continuously across the L == M boundary."""

    # Construct linear RGB points slightly on either side of the L == M seam near neutral 0.3.
    left_of_seam = np.asarray((0.300001, 0.300000, 0.15), dtype=np.float64)
    right_of_seam = np.asarray((0.299999, 0.300000, 0.15), dtype=np.float64)
    sim_left = simulate_cvd_linear_rgb(left_of_seam, CvdDeficiency.TRITANOPIA)
    sim_right = simulate_cvd_linear_rgb(right_of_seam, CvdDeficiency.TRITANOPIA)
    assert np.allclose(sim_left, sim_right, atol=1e-4)


@pytest.mark.parametrize("deficiency", list(CvdDeficiency))
def test_cvd_isoluminant_palettes_pass_bt1702_and_perceptual_contrast(
    deficiency: CvdDeficiency,
) -> None:
    """All three CVD palettes hold Y == 0.18, rho_red <= 0.72, and high simulated ΔE76."""

    stops = cvd_isoluminant_palette_linear(deficiency)
    assert len(stops) == 3
    for stop in stops:
        assert float(relative_luminance_bt709(stop)) == pytest.approx(
            ISOLUMINANT_TARGET_Y, abs=1e-12
        )
        assert float(saturated_red_ratio(stop)) <= MAX_SAFE_RED_RATIO + 1e-12

    lut = cvd_isoluminant_lut_u8(deficiency, size=256)
    assert lut.shape == (256, 3)
    assert lut.dtype == np.uint8
    lut_lin = srgb_to_linear(lut.astype(np.float64) / 255.0)
    lum = relative_luminance_bt709(lut_lin)
    assert float(np.max(lum) - np.min(lum)) <= MAX_ISOLUMINANT_DELTA_Y
    assert float(np.max(saturated_red_ratio(lut_lin))) <= MAX_SAFE_RED_RATIO + 0.01

    verdict = screen_cvd_palette_isoluminant(stops, deficiency)
    assert verdict.passes, f"{deficiency}: {verdict.concerns}"
    assert verdict.endpoint_delta_e >= CVD_MIN_ENDPOINT_DELTA_E
    assert verdict.midpoint_min_delta_e >= CVD_MIN_ENDPOINT_DELTA_E * 0.35

    # Moving Faraday and sacred-mandala fields rendered via each CVD palette pass ITU-R BT.1702-3.
    for pair in (
        faraday_pair(resolution=48, frequency=45.0, aspect=16 / 9),
        sacred_mandala_pair(resolution=48, layer=1, aspect=16 / 9),
    ):
        frames = [
            render_cvd_isoluminant_field_srgb(coverage(pair, angle), deficiency)
            for angle in np.linspace(0.0, 2.0 * np.pi, 12, endpoint=False)
        ]
        bt_verdict = screen_rgb_frames_itu_bt1702(frames)
        assert bt_verdict.passes, f"{deficiency}: {bt_verdict.concerns}"


def test_screening_catches_red_green_confusion_luminance_swing_and_red_excess() -> None:
    """Naive red-green isoluminant ramp fails Protanopia/Deuteranopia; unsafe ramps fail BT.1702."""

    # Red-green isoluminant ramp at Y=0.18 collapses along the L-M confusion line for protan/deutan.
    rg_stops = (
        project_isoluminant_linear((0.68, 0.32, 0.36)),
        project_isoluminant_linear((0.48, 0.44, 0.36)),
        project_isoluminant_linear((0.26, 0.54, 0.36)),
    )
    protan_verdict = screen_cvd_palette_isoluminant(rg_stops, CvdDeficiency.PROTANOPIA)
    deutan_verdict = screen_cvd_palette_isoluminant(rg_stops, CvdDeficiency.DEUTERANOPIA)
    assert not protan_verdict.passes
    assert not deutan_verdict.passes
    assert any("endpoint contrast" in c for c in protan_verdict.concerns)

    # Non-isoluminant and saturated-red ramp fails luminance & red-ratio checks.
    unsafe = ((0.0, 0.0, 0.0), (0.95, 0.02, 0.02))
    unsafe_verdict = screen_cvd_palette_isoluminant(unsafe, CvdDeficiency.PROTANOPIA)
    assert not unsafe_verdict.passes
    assert any("luminance swings" in c for c in unsafe_verdict.concerns)
    assert any("linear red ratio" in c for c in unsafe_verdict.concerns)

    # Duplicate endpoint collapses midpoint contrast.
    flat_mid = (
        project_isoluminant_linear((0.05, 0.20, 0.85)),
        project_isoluminant_linear((0.05, 0.20, 0.85)),
        project_isoluminant_linear((0.85, 0.65, 0.05)),
    )
    mid_verdict = screen_cvd_palette_isoluminant(flat_mid, CvdDeficiency.PROTANOPIA)
    assert not mid_verdict.passes
    assert any("midpoint contrast" in c for c in mid_verdict.concerns)


def test_cvd_validation_guards_refuse_malformed_inputs() -> None:
    """Validation helpers refuse invalid shapes, NaNs, bad sizes, and unknown deficiencies."""

    with pytest.raises(ValueError, match="trailing channel dimension 3"):
        simulate_cvd_linear_rgb((0.1, 0.2), CvdDeficiency.PROTANOPIA)
    with pytest.raises(ValueError, match="finite"):
        simulate_cvd_linear_rgb((float("nan"), 0.2, 0.3), CvdDeficiency.PROTANOPIA)
    with pytest.raises(ValueError, match="trailing channel dimension 3"):
        linear_rgb_to_cielab((0.1, 0.2))
    assert cielab_delta_e76((0.18, 0.18, 0.18), (0.18, 0.18, 0.18)) == pytest.approx(0.0, abs=1e-12)
    with pytest.raises(ValueError, match="size must be"):
        cvd_isoluminant_lut_u8(CvdDeficiency.PROTANOPIA, size=1)
    with pytest.raises(ValueError, match="2-D scalar field"):
        render_cvd_isoluminant_field_srgb(np.zeros(8), CvdDeficiency.PROTANOPIA)
    with pytest.raises(ValueError, match="at least two"):
        screen_cvd_palette_isoluminant(((0.18, 0.18, 0.18),), CvdDeficiency.PROTANOPIA)
    with pytest.raises(ValueError, match="finite shape"):
        screen_cvd_palette_isoluminant(
            ((float("nan"), 0.1, 0.1), (0.2, 0.2, 0.2)), CvdDeficiency.PROTANOPIA
        )


def test_i18n_profile_persists_validated_language() -> None:
    """AccessibilityProfile leaves unset language as None and persists explicit tags."""
    import pytest

    from fluctara.i18n.suite import (
        AccessibilityProfile,
        I18nAccessibilitySuite,
        I18nValidationError,
    )

    assert AccessibilityProfile(profile_id="p0", user_id="u0").language is None

    suite = I18nAccessibilitySuite()
    # Saving non-language accessibility preferences must not fabricate a default "en" tag.
    unset = suite.set_profile("u-lang-unset", {"reduced_motion": True})
    assert unset.language is None
    loaded_unset = suite.get_profile("u-lang-unset")
    assert loaded_unset is not None
    assert loaded_unset["language"] is None
    assert loaded_unset["reduced_motion"] is True

    # Explicit language saves persist across subsequent partial updates.
    saved = suite.set_profile("u-lang-1", {"language": "sk", "high_contrast": True})
    assert saved.language == "sk"
    partial = suite.set_profile("u-lang-1", {"reduced_motion": True})
    assert partial.language == "sk"
    loaded = suite.get_profile("u-lang-1")
    assert loaded is not None
    assert loaded["language"] == "sk"
    assert loaded["high_contrast"] is True
    assert loaded["reduced_motion"] is True

    # Explicit English and clearing back to None both persist cleanly.
    explicit_en = suite.set_profile("u-lang-1", {"language": "en"})
    assert explicit_en.language == "en"
    cleared = suite.set_profile("u-lang-1", {"language": None})
    assert cleared.language is None

    with pytest.raises(I18nValidationError):
        suite.set_profile("u-lang-1", {"language": "xx-invalid"})
    with pytest.raises(I18nValidationError):
        suite.set_profile("u-lang-1", {"language": 42})
