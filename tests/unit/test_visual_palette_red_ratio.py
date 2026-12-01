# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — No visual palette carries a saturated red; no default rate exceeds 3 Hz
"""Gate every visual palette on the ITU-R BT.1702-3 saturated-red ratio and the rates on 3 Hz.

The A/V sync and entrainment band colours, the sacred-geometry mode colours and the cymatics
colour stops all stay at or below :data:`MAX_SAFE_RED_RATIO` (linear ``R / (R + G + B)``),
below the 0.80 the standard calls saturated red. The sacred-geometry rates start and stay at
or below the 3 Hz general flash ceiling.
"""

from __future__ import annotations

import numpy as np
import pytest

from fluctara.cymatics.catalogue import PALETTES
from fluctara.sacredgeometry.visualizer import (
    MODE_COLORS,
    MODE_FREQUENCIES,
    SacredGeometryState,
    SacredGeometryVisualizer,
)
from fluctara.visualization import av_sync, entrainment
from fluctara.visualization.isoluminant import (
    MAX_SAFE_RED_RATIO,
    saturated_red_ratio,
    srgb_to_linear,
)
from fluctara.visualization.photosensitivity import MAXIMUM_GENERAL_FLASH_HZ


def _hex_rgb(colour: str) -> tuple[int, int, int]:
    """Decode ``#rrggbb``."""
    digits = colour.lstrip("#")
    return (int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16))


def _red_ratio(rgb: tuple[int, int, int]) -> float:
    """Linear-light red ratio of one 8-bit sRGB colour."""
    return float(saturated_red_ratio(srgb_to_linear(np.asarray(rgb, dtype=np.float64) / 255.0)))


def _every_palette_colour() -> list[tuple[str, tuple[int, int, int]]]:
    """Every colour of every visual palette, labelled by where it lives."""
    colours: list[tuple[str, tuple[int, int, int]]] = []
    for band, pair in av_sync._BAND_COLORS.items():
        colours += [(f"av_sync {band}", _hex_rgb(colour)) for colour in pair]
    for band, colour in entrainment._BAND_COLORS.items():
        colours.append((f"entrainment {band}", _hex_rgb(colour)))
    for mode, roles in MODE_COLORS.items():
        for role, colour in roles.items():
            colours.append((f"sacred geometry {mode.value} {role}", _hex_rgb(colour)))
    for scheme, stops in PALETTES.items():
        colours += [(f"cymatics {scheme.value}", stop) for stop in stops]
    return colours


@pytest.mark.parametrize(("where", "rgb"), _every_palette_colour())
def test_no_palette_colour_is_a_saturated_red(where: str, rgb: tuple[int, int, int]) -> None:
    """Each colour stays at or below the conservative red-ratio ceiling."""
    assert _red_ratio(rgb) <= MAX_SAFE_RED_RATIO, f"{where} {rgb}"


def test_the_gate_recognises_the_former_reds() -> None:
    """The colours this gate replaced would fail it, so the gate is not vacuous."""
    for former in ("#e74c3c", "#ff6b6b", "#FF4500", "#FF6347", "#FF6B35"):
        assert _red_ratio(_hex_rgb(former)) > MAX_SAFE_RED_RATIO, former
    for former_rgb in ((153, 75, 8), (245, 45, 20), (235, 25, 20)):
        assert _red_ratio(former_rgb) > MAX_SAFE_RED_RATIO, former_rgb


def test_sacred_geometry_rates_start_and_stay_at_or_below_three_hertz() -> None:
    """Defaults and every configured mode keep the visual rates under the flash ceiling."""
    state = SacredGeometryState()
    assert state.pulse_rate == 3.0
    assert state.sync_frequency == 2.5
    visualizer = SacredGeometryVisualizer()
    for mode in MODE_FREQUENCIES:
        configured = visualizer.configure(mode=mode.value)
        assert 0.0 < configured.sync_frequency <= MAXIMUM_GENERAL_FLASH_HZ, mode
        assert configured.pulse_rate <= MAXIMUM_GENERAL_FLASH_HZ, mode
