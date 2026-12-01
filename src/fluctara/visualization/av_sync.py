# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Av Sync
"""Audiovisual parameter generator gated by ITU-R BT.1702-3 flash rules."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from fluctara.visualization.photosensitivity import (
    ISOLUMINANT_TARGET_Y,
    MAXIMUM_GENERAL_FLASH_HZ,
    assess_refresh_harmonicity,
    project_isoluminant_srgb,
    safe_subharmonic_hz,
)


@dataclass
class AVFrame:
    """Single audiovisual frame with phase-locked audio envelope and gated visual state."""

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
    # Below the BT.1702-3 saturated-red ratio, at the original luminance (was #e74c3c, #ff6b6b).
    "gamma": ("#ca645d", "#f27575"),
}


def _hex_to_rgb_u8(hex_color: str) -> tuple[int, int, int]:
    """Decode a ``#rrggbb`` hexadecimal colour into an 8-bit RGB tuple."""
    digits = hex_color.lstrip("#")
    return (int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16))


def _isoluminant_hex(hex_color: str) -> str:
    """Project a ``#rrggbb`` colour onto the ITU-R BT.1702-3 isoluminant plane."""
    r, g, b = project_isoluminant_srgb(_hex_to_rgb_u8(hex_color))
    return f"#{r:02x}{g:02x}{b:02x}"


def _validate_phase_offset_deg(cortical_phase_offset_deg: float) -> float:
    """Validate cortical audiovisual phase offset inside ``[-180, 180]`` degrees."""
    if (
        not math.isfinite(cortical_phase_offset_deg)
        or cortical_phase_offset_deg < -180.0
        or cortical_phase_offset_deg > 180.0
    ):
        raise ValueError("cortical_phase_offset_deg must lie inside [-180.0, 180.0]")
    return float(cortical_phase_offset_deg)


class AudioVisualGenerator:
    """Generate synchronised audio and photosensitivity-gated visual frames."""

    def generate_frames(
        self,
        beat_hz: float,
        duration_s: float,
        fps: float = 30.0,
        band: str = "alpha",
        audio_visual_offset_ms: float = 0.0,
        duty_cycle: float = 0.5,
        qualified_refresh_hz: float | None = None,
        *,
        cortical_phase_offset_deg: float = 0.0,
        isoluminant: bool = False,
    ) -> list[AVFrame]:
        """Generate ``AVFrame`` samples with ITU-R BT.1702-3 temporal flash gating.

        When ``qualified_refresh_hz`` is omitted, any ``beat_hz > 3.0 Hz`` is
        folded into a phase-locked sub-3 Hz octave subharmonic on the visual
        channel while the audio envelope tracks ``beat_hz`` directly. When
        ``qualified_refresh_hz`` is supplied, integer display-refresh
        divisibility and matching ``fps`` are enforced so high-rate flicker
        never aliases into the 15-25 Hz photoparoxysmal band.
        """
        if fps <= 0.0 or not math.isfinite(fps):
            raise ValueError("fps must be finite and positive")
        phase_deg = _validate_phase_offset_deg(cortical_phase_offset_deg)
        frames_per_cycle: int | None = None
        on_frames: int | None = None
        if qualified_refresh_hz is not None:
            if abs(fps - qualified_refresh_hz) > 0.5:
                raise ValueError("fps must match qualified_refresh_hz within 0.5 Hz")
            screening = assess_refresh_harmonicity(beat_hz, qualified_refresh_hz)
            if not screening.harmonic:
                raise ValueError(screening.concerns[0])
            visual_hz = screening.effective_visual_hz
            frames_per_cycle = screening.frames_per_cycle
            on_frames = screening.on_frames
            effective_duty = (
                screening.duty_cycle if screening.duty_cycle is not None else duty_cycle
            )
        else:
            visual_hz, _, _ = safe_subharmonic_hz(beat_hz, MAXIMUM_GENERAL_FLASH_HZ)
            effective_duty = duty_cycle

        frames: list[AVFrame] = []
        raw_colors = _BAND_COLORS.get(band, _BAND_COLORS["alpha"])
        colors = (
            (_isoluminant_hex(raw_colors[0]), _isoluminant_hex(raw_colors[1]))
            if isoluminant
            else raw_colors
        )
        offset_s = audio_visual_offset_ms / 1000.0
        phase_shift_s = (phase_deg / 360.0) / visual_hz if visual_hz > 0.0 else 0.0
        total_frames = math.ceil(duration_s * fps - 1e-12) if duration_s > 0.0 else 0

        for idx in range(total_frames):
            t = idx / fps
            phase = (t * beat_hz) % 1.0 if beat_hz > 0.0 else 0.0
            audio_amp = 0.5 + 0.5 * math.sin(2.0 * math.pi * phase)

            visual_t = t - offset_s + phase_shift_s
            if frames_per_cycle is not None and on_frames is not None:
                slot = (
                    int(math.floor(visual_t * fps + 1e-9)) % frames_per_cycle
                    if (t - offset_s) >= 0.0
                    else 0
                )
                is_flash = slot < on_frames
            else:
                visual_phase = (
                    (visual_t * visual_hz) % 1.0
                    if ((t - offset_s) >= 0.0 and visual_hz > 0.0)
                    else 0.0
                )
                is_flash = visual_phase < effective_duty
            brightness = ISOLUMINANT_TARGET_Y if isoluminant else (0.8 if is_flash else 0.1)

            color_idx = 0 if is_flash else 1
            color = colors[color_idx]

            frames.append(
                AVFrame(
                    timestamp_s=round(t, 4),
                    audio_amplitude=round(audio_amp, 3),
                    visual_brightness=round(brightness, 3),
                    visual_color_hex=color,
                    beat_phase=round(phase, 3),
                    is_flash=False if isoluminant else is_flash,
                )
            )

        return frames

    def sync_config(
        self,
        beat_hz: float,
        band: str = "alpha",
        offset_ms: float = 0.0,
        qualified_refresh_hz: float | None = None,
        *,
        cortical_phase_offset_deg: float = 0.0,
        isoluminant: bool = False,
    ) -> dict[str, Any]:
        """Return synchronised audiovisual configuration screened for flash aliasing."""
        phase_deg = _validate_phase_offset_deg(cortical_phase_offset_deg)
        raw_colors = _BAND_COLORS.get(band, _BAND_COLORS["alpha"])
        colors = (
            (_isoluminant_hex(raw_colors[0]), _isoluminant_hex(raw_colors[1]))
            if isoluminant
            else raw_colors
        )
        if qualified_refresh_hz is not None:
            screening = assess_refresh_harmonicity(beat_hz, qualified_refresh_hz)
            visual_hz = screening.effective_visual_hz
            divisor = screening.harmonic_divisor
            gated = screening.gated_to_subharmonic
            recommended_fps = qualified_refresh_hz if screening.harmonic else 120.0
        else:
            visual_hz, divisor, gated = safe_subharmonic_hz(beat_hz, MAXIMUM_GENERAL_FLASH_HZ)
            recommended_fps = 30.0 if beat_hz <= MAXIMUM_GENERAL_FLASH_HZ else 120.0
        return {
            "beat_hz": beat_hz,
            "visual_hz": round(visual_hz, 4),
            "harmonic_divisor": divisor,
            "photosensitivity_gated": gated,
            "band": band,
            "audio_visual_offset_ms": offset_ms,
            "cortical_phase_offset_deg": phase_deg,
            "isoluminant": isoluminant,
            "primary_color": colors[0],
            "secondary_color": colors[1],
            "recommended_fps": recommended_fps,
        }
