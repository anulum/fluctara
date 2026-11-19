# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ITU-R BT.1702-3 isoluminant and saturated-red screening tests
"""Verify constant-luminance and ITU-R BT.1702-3 §2.2 red-flash invariants."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from fluctara.cymatics.catalogue import PALETTES
from fluctara.cymatics.fields import coverage, faraday_pair, sacred_mandala_pair
from fluctara.visualization.photosensitivity import (
    ISOLUMINANT_TARGET_Y,
    MAX_SAFE_RED_RATIO,
    SATURATED_RED_DELTA_LIMIT,
    SATURATED_RED_RATIO_LIMIT,
    isoluminant_palette_linear,
    linear_to_srgb,
    project_isoluminant_linear,
    project_isoluminant_srgb,
    relative_luminance_bt709,
    render_isoluminant_field_srgb,
    saturated_red_ratio,
    screen_rgb_frames_itu_bt1702,
    srgb_to_linear,
)


def test_srgb_linear_roundtrip_covers_toe_and_gamma_segments() -> None:
    """IEC 61966-2-1 forward and inverse transfers invert across [0, 1]."""
    grid = np.linspace(0.0, 1.0, 257)
    recovered = linear_to_srgb(srgb_to_linear(grid))
    assert np.allclose(recovered, grid, atol=1e-12)
    assert float(srgb_to_linear(0.0)) == 0.0
    assert float(linear_to_srgb(0.0)) == 0.0
    assert float(srgb_to_linear(1.0)) == pytest.approx(1.0)
    assert float(linear_to_srgb(1.0)) == pytest.approx(1.0)


def test_project_isoluminant_enforces_exact_luminance_and_red_ratio_ceiling() -> None:
    """Every raw cymatic palette stop projects onto Y == 0.18 with rho_red <= 0.72."""
    for scheme, stops in PALETTES.items():
        linear_stops = isoluminant_palette_linear(scheme.value)
        assert len(linear_stops) == len(stops)
        for stop in linear_stops:
            lum = float(relative_luminance_bt709(stop))
            rho = float(saturated_red_ratio(stop))
            assert lum == pytest.approx(ISOLUMINANT_TARGET_Y, abs=1e-12), scheme
            assert rho <= MAX_SAFE_RED_RATIO + 1e-12, scheme

    # Pure saturated red (255, 0, 0) has raw rho_red == 1.0 and is clamped to <= 0.72.
    projected_red = project_isoluminant_linear((1.0, 0.0, 0.0))
    assert float(relative_luminance_bt709(projected_red)) == pytest.approx(
        ISOLUMINANT_TARGET_Y, abs=1e-12
    )
    assert float(saturated_red_ratio(projected_red)) == pytest.approx(MAX_SAFE_RED_RATIO, abs=1e-12)

    # Pure green (0, 255, 0) hits the channel ceiling or floor cleanly without red excess.
    projected_green = project_isoluminant_srgb((0, 255, 0))
    assert all(0 <= ch <= 255 for ch in projected_green)

    # Neutral grey has zero chrominance delta -> lands directly on (target_y, target_y, target_y).
    projected_grey = project_isoluminant_linear((0.5, 0.5, 0.5))
    assert projected_grey == pytest.approx((ISOLUMINANT_TARGET_Y,) * 3, abs=1e-12)

    # Black has zero total light -> saturated_red_ratio is 0.0 rather than NaN.
    assert float(saturated_red_ratio((0.0, 0.0, 0.0))) == 0.0


@pytest.mark.parametrize("scheme", [key.value for key in PALETTES])
def test_moving_quadrature_renders_pass_itu_bt1702_across_all_palettes(scheme: str) -> None:
    """Full 24-angle exchanges of Faraday and sacred mandala fields stay isoluminant."""
    for pair in (
        faraday_pair(resolution=48, frequency=45.0, aspect=16 / 9),
        sacred_mandala_pair(resolution=48, layer=1, aspect=16 / 9),
    ):
        frames = [
            render_isoluminant_field_srgb(coverage(pair, angle), scheme)
            for angle in np.linspace(0.0, 2.0 * np.pi, 12, endpoint=False)
        ]
        verdict = screen_rgb_frames_itu_bt1702(frames)
        assert verdict.passes, f"{scheme}: {verdict.concerns}"
        assert verdict.max_luminance_swing < 0.01
        assert verdict.max_frame_mean_swing < 0.003
        assert verdict.max_red_ratio < SATURATED_RED_RATIO_LIMIT
        assert verdict.max_red_transition == 0.0


def test_screen_rgb_frames_catches_luminance_flash_and_saturated_red_flash() -> None:
    """Non-isoluminant brightness swings and saturated-red reversals fail screening."""
    dark = np.zeros((8, 8, 3), dtype=np.uint8)
    bright_white = np.full((8, 8, 3), 240, dtype=np.uint8)
    lum_verdict = screen_rgb_frames_itu_bt1702([dark, bright_white])
    assert not lum_verdict.passes
    assert lum_verdict.max_luminance_swing > 0.8
    assert any("luminance swings" in item for item in lum_verdict.concerns)

    saturated_red = np.zeros((8, 8, 3), dtype=np.uint8)
    saturated_red[..., 0] = 250
    saturated_red[..., 1] = 10
    saturated_red[..., 2] = 10
    cyan = np.zeros((8, 8, 3), dtype=np.uint8)
    cyan[..., 1] = 160
    cyan[..., 2] = 160
    red_verdict = screen_rgb_frames_itu_bt1702([saturated_red, cyan])
    assert not red_verdict.passes
    assert red_verdict.max_red_ratio >= SATURATED_RED_RATIO_LIMIT
    assert red_verdict.max_red_transition > SATURATED_RED_DELTA_LIMIT
    assert any("saturated-red threshold" in item for item in red_verdict.concerns)
    assert any("flash threshold" in item for item in red_verdict.concerns)


def test_validation_guards_refuse_malformed_inputs() -> None:
    """Invalid shapes, non-finite parameters, and unknown palettes raise ValueError."""
    with pytest.raises(ValueError, match="trailing channel dimension 3"):
        relative_luminance_bt709([0.1, 0.2])
    with pytest.raises(ValueError, match="trailing channel dimension 3"):
        saturated_red_ratio([0.1, 0.2, 0.3, 0.4])
    with pytest.raises(ValueError, match="three finite channels"):
        project_isoluminant_linear((0.1, 0.2))
    with pytest.raises(ValueError, match="three finite channels"):
        project_isoluminant_linear((float("nan"), 0.2, 0.3))
    with pytest.raises(ValueError, match="target_y"):
        project_isoluminant_linear((0.2, 0.3, 0.4), target_y=0.0)
    with pytest.raises(ValueError, match="target_y"):
        project_isoluminant_linear((0.2, 0.3, 0.4), target_y=1.0)
    with pytest.raises(ValueError, match="max_red_ratio"):
        project_isoluminant_linear((0.2, 0.3, 0.4), max_red_ratio=0.3)
    with pytest.raises(ValueError, match="max_red_ratio"):
        project_isoluminant_linear((0.2, 0.3, 0.4), max_red_ratio=0.9)
    bad_rgb: Any = (10, 20)
    with pytest.raises(ValueError, match="three channels"):
        project_isoluminant_srgb(bad_rgb)
    with pytest.raises(ValueError, match="unknown cymatic colour scheme"):
        isoluminant_palette_linear("neon-rainbow")
    with pytest.raises(ValueError, match="2-D scalar field"):
        render_isoluminant_field_srgb(np.zeros((4,)))
    with pytest.raises(ValueError, match="shape"):
        screen_rgb_frames_itu_bt1702(np.zeros((1, 4, 4, 3), dtype=np.uint8))
    with pytest.raises(ValueError, match="max_luminance_swing"):
        screen_rgb_frames_itu_bt1702(
            np.zeros((2, 4, 4, 3), dtype=np.uint8), max_luminance_swing=0.0
        )
