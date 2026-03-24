# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.visualization.entrainment import VisualEntrainmentController


def _ctrl():
    return VisualEntrainmentController()


def test_basic_config():
    cfg = _ctrl().configure(10.0, band="alpha")
    assert cfg.frequency_hz == 10.0
    assert cfg.is_safe is True
    assert cfg.color_hex == "#4a90d9"


def test_brightness_capped():
    cfg = _ctrl().configure(10.0, brightness=1.0)
    assert cfg.brightness <= 0.8


def test_epilepsy_danger_zone():
    cfg = _ctrl().configure(20.0, has_epilepsy=True)
    assert cfg.is_safe is False
    assert cfg.safety_warnings is not None


def test_epilepsy_safe_frequency():
    cfg = _ctrl().configure(10.0, has_epilepsy=True)
    assert cfg.is_safe is True


def test_exceeds_max_clamped():
    cfg = _ctrl().configure(50.0)
    assert cfg.frequency_hz == 30.0


def test_sync_params():
    cfg = _ctrl().sync_params(6.0, "theta")
    assert cfg.frequency_hz == 6.0
    assert cfg.color_hex == "#2d1b69"
