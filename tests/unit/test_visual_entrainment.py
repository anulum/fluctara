# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Visual Entrainment
"""Unit tests for ITU-R BT.1702-3 gated VisualEntrainmentController."""

from __future__ import annotations

import pytest

from fluctara.visualization.entrainment import VisualEntrainmentController


def _ctrl() -> VisualEntrainmentController:
    return VisualEntrainmentController()


def test_sub3hz_config_passes_unchanged() -> None:
    """Frequencies at or below 3 Hz pass without subharmonic folding."""
    cfg = _ctrl().configure(2.5, band="delta")
    assert cfg.frequency_hz == 2.5
    assert cfg.is_safe is True
    assert cfg.safety_warnings is None
    assert cfg.color_hex == "#1a0a3e"


def test_unqualified_above_3hz_folds_to_octave_subharmonic() -> None:
    """Unqualified frequencies above 3 Hz fold by power-of-two subharmonics into <= 3 Hz."""
    cfg = _ctrl().configure(10.0, band="alpha", brightness=1.0)
    assert cfg.frequency_hz == 2.5
    assert cfg.brightness == 0.8
    assert cfg.is_safe is True
    assert cfg.safety_warnings is not None
    # Non-finite brightness fails closed to dark (0.0) instead of propagating NaN.
    assert _ctrl().configure(10.0, brightness=float("nan")).brightness == 0.0


def test_epilepsy_danger_zone_and_above_3hz_marked_unsafe() -> None:
    """Epilepsy screening flags above-3 Hz output unsafe while recording 15-25 Hz warnings."""
    cfg20 = _ctrl().configure(20.0, has_epilepsy=True)
    assert cfg20.is_safe is False
    assert cfg20.frequency_hz == 2.5
    assert cfg20.safety_warnings is not None
    assert any("15-25 Hz" in w for w in cfg20.safety_warnings)

    cfg2 = _ctrl().configure(2.0, has_epilepsy=True)
    assert cfg2.is_safe is True

    # Non-epilepsy 20 Hz records the 15-25 Hz warning and folds to 2.5 Hz without display cal.
    cfg20_no_ep = _ctrl().configure(20.0, has_epilepsy=False)
    assert cfg20_no_ep.frequency_hz == 2.5
    assert cfg20_no_ep.safety_warnings is not None


def test_qualified_harmonic_and_non_harmonic_refresh() -> None:
    """Harmonic refresh admits 40 Hz at 1/3 duty on 120 Hz and refuses non-harmonic 144 Hz."""
    cfg_120 = _ctrl().configure(40.0, pattern="gamma_flicker", qualified_refresh_hz=120.0)
    assert cfg_120.is_safe is True
    assert cfg_120.frequency_hz == 40.0
    assert cfg_120.duty_cycle == pytest.approx(0.333333)

    cfg_sub3_qual = _ctrl().configure(2.5, qualified_refresh_hz=60.0)
    assert cfg_sub3_qual.is_safe is True
    assert cfg_sub3_qual.frequency_hz == 2.5
    assert cfg_sub3_qual.duty_cycle == 0.5

    cfg_144 = _ctrl().configure(40.0, qualified_refresh_hz=144.0)
    assert cfg_144.is_safe is False
    assert cfg_144.frequency_hz == 2.5
    assert cfg_144.safety_warnings is not None

    # 20 Hz on a harmonic 120 Hz display is still inside (3, 30) Hz -> refused and folded to 2.5 Hz.
    cfg_20_120 = _ctrl().configure(20.0, qualified_refresh_hz=120.0)
    assert cfg_20_120.is_safe is False
    assert cfg_20_120.frequency_hz == 2.5
    assert cfg_20_120.safety_warnings is not None


def test_sync_params() -> None:
    """Audio-synchronised visual parameters fold theta into <= 3 Hz subharmonic breathing."""
    cfg = _ctrl().sync_params(6.0, "theta")
    assert cfg.frequency_hz == 3.0
    assert cfg.color_hex == "#2d1b69"
    assert _ctrl().sync_params(7.0, "theta").frequency_hz == 1.75
