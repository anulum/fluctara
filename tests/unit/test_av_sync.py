# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test AV Sync
"""Tests for the audiovisual generator.

Covers frame generation with the frame count, amplitude and brightness ranges,
the unknown-band fallback to alpha colours, the audio-visual offset that drives
the visual phase negative at the start, both the flash and non-flash brightness
and colour branches, and the sync config across known and unknown bands and the
frame-rate threshold. Pure trigonometric generation with no Rust path. A
wall-clock budget guards bulk frame generation.
"""

from __future__ import annotations

import time

from fluctara.visualization.av_sync import AudioVisualGenerator, AVFrame
from tests.unit._perf_budget import perf_budget

_ALPHA_COLORS = ("#4a90d9", "#87ceeb")


class TestGenerateFrames:
    def test_frame_count_and_structure(self) -> None:
        frames = AudioVisualGenerator().generate_frames(beat_hz=10.0, duration_s=1.0, fps=30.0)
        # Float accumulation on the loop boundary yields 30 or 31 frames.
        assert abs(len(frames) - 30) <= 1
        first = frames[0]
        assert isinstance(first, AVFrame)
        assert 0.0 <= first.audio_amplitude <= 1.0
        assert first.visual_brightness in (0.8, 0.1)

    def test_unknown_band_defaults_to_alpha(self) -> None:
        frames = AudioVisualGenerator().generate_frames(10.0, 0.5, band="not_a_band")
        assert all(f.visual_color_hex in _ALPHA_COLORS for f in frames)

    def test_offset_drives_visual_phase_negative_at_start(self) -> None:
        # A 500 ms offset makes visual_t negative for the first frame, so the
        # visual phase is forced to 0 and the frame flashes.
        frames = AudioVisualGenerator().generate_frames(
            10.0, 1.0, fps=30.0, audio_visual_offset_ms=500.0
        )
        assert frames[0].is_flash is True

    def test_flash_and_non_flash_branches(self) -> None:
        frames = AudioVisualGenerator().generate_frames(2.0, 1.0, fps=30.0, duty_cycle=0.5)
        flash = [f for f in frames if f.is_flash]
        dark = [f for f in frames if not f.is_flash]
        assert flash and dark
        assert all(f.visual_brightness == 0.8 for f in flash)
        assert all(f.visual_brightness == 0.1 for f in dark)


class TestSyncConfig:
    def test_known_band_and_high_fps(self) -> None:
        cfg = AudioVisualGenerator().sync_config(40.0, "gamma")
        assert cfg["band"] == "gamma"
        assert cfg["primary_color"] == "#e74c3c"
        assert cfg["recommended_fps"] == 60.0

    def test_unknown_band_defaults_to_alpha(self) -> None:
        cfg = AudioVisualGenerator().sync_config(10.0, "bogus")
        assert cfg["primary_color"] == _ALPHA_COLORS[0]
        assert cfg["secondary_color"] == _ALPHA_COLORS[1]

    def test_low_beat_recommends_30fps(self) -> None:
        assert AudioVisualGenerator().sync_config(10.0)["recommended_fps"] == 30.0


class TestPerformance:
    def test_bulk_frame_generation(self) -> None:
        gen = AudioVisualGenerator()
        start = time.perf_counter()
        frames = gen.generate_frames(10.0, 60.0, fps=60.0)
        elapsed = time.perf_counter() - start
        assert len(frames) >= 3500  # ~3600, float boundary tolerant
        assert elapsed < perf_budget(3.0), f"~3600-frame generation took {elapsed:.3f}s"
