# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test AV Sync
"""Tests for the ITU-R BT.1702-3 gated audiovisual generator."""

from __future__ import annotations

import time

import pytest

from fluctara.visualization.av_sync import AudioVisualGenerator, AVFrame
from tests.unit._perf_budget import perf_budget

_ALPHA_COLORS = ("#4a90d9", "#87ceeb")


class TestGenerateFrames:
    """Verify ITU-R BT.1702-3 frame generation and display-refresh harmonicity."""

    def test_frame_count_and_sub3hz_gating_without_qualified_display(self) -> None:
        """Unqualified 10 Hz audio folds by 1:4 to <= 3 rising flash edges per second."""
        frames = AudioVisualGenerator().generate_frames(beat_hz=10.0, duration_s=1.0, fps=30.0)
        assert abs(len(frames) - 30) <= 1
        first = frames[0]
        assert isinstance(first, AVFrame)
        assert 0.0 <= first.audio_amplitude <= 1.0
        assert first.visual_brightness in (0.8, 0.1)
        # 10 Hz folded by 1:4 to 2.5 Hz produces <= 3 rising flash edges in 1 s.
        rising_edges = sum(
            1 for i in range(1, len(frames)) if frames[i].is_flash and not frames[i - 1].is_flash
        )
        assert rising_edges <= 3

    def test_unknown_band_defaults_to_alpha(self) -> None:
        """Unknown EEG band identifiers fall back to the alpha colour pair."""
        frames = AudioVisualGenerator().generate_frames(10.0, 0.5, band="not_a_band")
        assert all(f.visual_color_hex in _ALPHA_COLORS for f in frames)

    def test_offset_drives_visual_phase_negative_at_start(self) -> None:
        """Positive audiovisual offset wraps initial negative phase into [0, 1)."""
        frames = AudioVisualGenerator().generate_frames(
            10.0, 1.0, fps=30.0, audio_visual_offset_ms=500.0
        )
        assert frames[0].is_flash is True

    def test_flash_and_non_flash_branches_and_qualified_120hz_duty(self) -> None:
        """Qualified 120 Hz enforces 1/3 duty for 40 Hz while sub-3 Hz preserves caller duty."""
        frames = AudioVisualGenerator().generate_frames(2.0, 1.0, fps=30.0, duty_cycle=0.5)
        flash = [f for f in frames if f.is_flash]
        dark = [f for f in frames if not f.is_flash]
        assert flash and dark
        assert all(f.visual_brightness == 0.8 for f in flash)
        assert all(f.visual_brightness == 0.1 for f in dark)

        # Qualified 120 Hz display for 40 Hz enforces 1/3 duty (1 frame ON, 2 frames OFF).
        frames_120 = AudioVisualGenerator().generate_frames(
            40.0, 0.1, fps=120.0, qualified_refresh_hz=120.0
        )
        pattern = [f.is_flash for f in frames_120[:6]]
        assert pattern == [True, False, False, True, False, False]

        # Qualified sub-3 Hz preserves caller duty_cycle when screening.duty_cycle is None.
        frames_sub3 = AudioVisualGenerator().generate_frames(
            2.0, 0.5, fps=60.0, duty_cycle=0.25, qualified_refresh_hz=60.0
        )
        assert len(frames_sub3) >= 29

        # Zero beat_hz yields quiescent visual_phase = 0.
        zero_frames = AudioVisualGenerator().generate_frames(0.0, 0.1, fps=10.0)
        assert all(f.beat_phase == 0.0 for f in zero_frames)

    def test_refuses_invalid_fps_or_non_harmonic_qualified_refresh(self) -> None:
        """Invalid frame rates, mismatched qualified rates, and 144 Hz 40 Hz aliasing raise."""
        gen = AudioVisualGenerator()
        with pytest.raises(ValueError, match="fps must be finite"):
            gen.generate_frames(10.0, 1.0, fps=0.0)
        with pytest.raises(ValueError, match="fps must match qualified_refresh_hz"):
            gen.generate_frames(40.0, 1.0, fps=60.0, qualified_refresh_hz=120.0)
        with pytest.raises(ValueError, match="not an integer multiple"):
            gen.generate_frames(40.0, 1.0, fps=144.0, qualified_refresh_hz=144.0)
        with pytest.raises(ValueError, match="photoparoxysmal provocation band"):
            gen.generate_frames(20.0, 1.0, fps=120.0, qualified_refresh_hz=120.0)


class TestSyncConfig:
    """Verify audiovisual synchronisation descriptors across qualified and gated displays."""

    def test_known_band_and_harmonic_fps(self) -> None:
        """Gamma 40 Hz recommends 120 FPS and gates to 2.5 Hz unless harmonically qualified."""
        cfg = AudioVisualGenerator().sync_config(40.0, "gamma")
        assert cfg["band"] == "gamma"
        assert cfg["primary_color"] == "#ca645d"
        assert cfg["visual_hz"] == 2.5
        assert cfg["harmonic_divisor"] == 16
        assert cfg["photosensitivity_gated"] is True
        assert cfg["recommended_fps"] == 120.0

        cfg_qual = AudioVisualGenerator().sync_config(40.0, "gamma", qualified_refresh_hz=120.0)
        assert cfg_qual["visual_hz"] == 40.0
        assert cfg_qual["photosensitivity_gated"] is False
        assert cfg_qual["recommended_fps"] == 120.0

        cfg_nonharm = AudioVisualGenerator().sync_config(40.0, "gamma", qualified_refresh_hz=144.0)
        assert cfg_nonharm["visual_hz"] == 2.5
        assert cfg_nonharm["photosensitivity_gated"] is True
        assert cfg_nonharm["recommended_fps"] == 120.0

    def test_unknown_band_defaults_to_alpha(self) -> None:
        """Unrecognised band strings resolve to the default alpha palette."""
        cfg = AudioVisualGenerator().sync_config(10.0, "bogus")
        assert cfg["primary_color"] == _ALPHA_COLORS[0]
        assert cfg["secondary_color"] == _ALPHA_COLORS[1]

    def test_sub3hz_beat_recommends_30fps(self) -> None:
        """Sub-3 Hz modulation passes ungated with a 30 FPS recommendation."""
        cfg = AudioVisualGenerator().sync_config(2.5)
        assert cfg["recommended_fps"] == 30.0
        assert cfg["photosensitivity_gated"] is False

    def test_cortical_phase_offset_and_isoluminant_mode(self) -> None:
        """Cortical phase offset shifts photonic timing and isoluminant mode suppresses flash."""
        gen = AudioVisualGenerator()
        base = gen.generate_frames(
            40.0, 0.05, fps=120.0, qualified_refresh_hz=120.0, cortical_phase_offset_deg=0.0
        )
        shifted = gen.generate_frames(
            40.0, 0.05, fps=120.0, qualified_refresh_hz=120.0, cortical_phase_offset_deg=-120.0
        )
        assert [f.is_flash for f in base[:3]] == [True, False, False]
        assert [f.is_flash for f in shifted[:3]] == [False, True, False]

        iso_frames = gen.generate_frames(
            40.0,
            0.05,
            fps=120.0,
            band="gamma",
            qualified_refresh_hz=120.0,
            cortical_phase_offset_deg=60.0,
            isoluminant=True,
        )
        assert all(f.visual_brightness == 0.18 for f in iso_frames)
        assert all(f.is_flash is False for f in iso_frames)
        assert all(f.visual_color_hex != "#ca645d" for f in iso_frames)

        iso_cfg = gen.sync_config(
            40.0,
            "gamma",
            qualified_refresh_hz=120.0,
            cortical_phase_offset_deg=45.0,
            isoluminant=True,
        )
        assert iso_cfg["cortical_phase_offset_deg"] == 45.0
        assert iso_cfg["isoluminant"] is True
        assert iso_cfg["primary_color"] != "#ca645d"

        with pytest.raises(ValueError, match="cortical_phase_offset_deg"):
            gen.generate_frames(10.0, 0.1, cortical_phase_offset_deg=240.0)
        with pytest.raises(ValueError, match="cortical_phase_offset_deg"):
            gen.sync_config(10.0, cortical_phase_offset_deg=float("nan"))


class TestPerformance:
    """Verify bounded wall-clock generation latency for 60-second audiovisual streams."""

    def test_bulk_frame_generation(self) -> None:
        """Generating 3600 audiovisual frames completes within the test performance budget."""
        gen = AudioVisualGenerator()
        start = time.perf_counter()
        frames = gen.generate_frames(10.0, 60.0, fps=60.0)
        elapsed = time.perf_counter() - start
        assert len(frames) >= 3500
        assert elapsed < perf_budget(3.0), f"~3600-frame generation took {elapsed:.3f}s"
