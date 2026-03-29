# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Av Sync
"""Audiovisual generator: synchronized audio + visual parameter streams."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any


@dataclass
class AVFrame:
    timestamp_s: float
    audio_amplitude: float
    visual_brightness: float
    visual_color_hex: str
    beat_phase: float
    is_flash: bool


_BAND_COLORS: dict[str, tuple[str, str]] = {
    "delta": ("#1a0a3e", "#2d1b69"),
    "theta": ("#2d1b69", "#4a3a9e"),
    "alpha": ("#4a90d9", "#87ceeb"),
    "beta": ("#f5a623", "#ffd700"),
    "gamma": ("#e74c3c", "#ff6b6b"),
}


class AudioVisualGenerator:
    """Generate synchronized audio+visual parameter frames."""

    def generate_frames(
        self,
        beat_hz: float,
        duration_s: float,
        fps: float = 30.0,
        band: str = "alpha",
        audio_visual_offset_ms: float = 0.0,
        duty_cycle: float = 0.5,
    ) -> list[AVFrame]:
        frames = []
        dt = 1.0 / fps
        colors = _BAND_COLORS.get(band, _BAND_COLORS["alpha"])
        offset_s = audio_visual_offset_ms / 1000.0

        t = 0.0
        while t < duration_s:
            phase = (t * beat_hz) % 1.0
            audio_amp = 0.5 + 0.5 * math.sin(2 * math.pi * phase)

            visual_t = t - offset_s
            visual_phase = (visual_t * beat_hz) % 1.0 if visual_t >= 0 else 0.0
            is_flash = visual_phase < duty_cycle
            brightness = 0.8 if is_flash else 0.1

            color_idx = 0 if is_flash else 1
            color = colors[color_idx]

            frames.append(
                AVFrame(
                    timestamp_s=round(t, 4),
                    audio_amplitude=round(audio_amp, 3),
                    visual_brightness=round(brightness, 3),
                    visual_color_hex=color,
                    beat_phase=round(phase, 3),
                    is_flash=is_flash,
                )
            )
            t += dt

        return frames

    def sync_config(
        self, beat_hz: float, band: str = "alpha", offset_ms: float = 0.0
    ) -> dict[str, Any]:
        colors = _BAND_COLORS.get(band, _BAND_COLORS["alpha"])
        return {
            "beat_hz": beat_hz,
            "band": band,
            "audio_visual_offset_ms": offset_ms,
            "primary_color": colors[0],
            "secondary_color": colors[1],
            "recommended_fps": 30.0 if beat_hz <= 15 else 60.0,
        }
