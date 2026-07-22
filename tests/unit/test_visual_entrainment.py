# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Visual Entrainment

from __future__ import annotations

from typing import Any

from fluctara.visualization.entrainment import VisualEntrainmentController


def _ctrl() -> Any:
    return VisualEntrainmentController()


def test_basic_config() -> None:
    cfg = _ctrl().configure(10.0, band="alpha")
    assert cfg.frequency_hz == 10.0
    assert cfg.is_safe is True
    assert cfg.color_hex == "#4a90d9"


def test_brightness_capped() -> None:
    cfg = _ctrl().configure(10.0, brightness=1.0)
    assert cfg.brightness <= 0.8


def test_epilepsy_danger_zone() -> None:
    cfg = _ctrl().configure(20.0, has_epilepsy=True)
    assert cfg.is_safe is False
    assert cfg.safety_warnings is not None


def test_epilepsy_safe_frequency() -> None:
    cfg = _ctrl().configure(10.0, has_epilepsy=True)
    assert cfg.is_safe is True


def test_exceeds_max_clamped() -> None:
    cfg = _ctrl().configure(50.0)
    assert cfg.frequency_hz == 30.0


def test_sync_params() -> None:
    cfg = _ctrl().sync_params(6.0, "theta")
    assert cfg.frequency_hz == 6.0
    assert cfg.color_hex == "#2d1b69"
