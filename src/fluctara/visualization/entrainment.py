# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Entrainment
"""Visual entrainment controller with ITU-R BT.1702-3 sub-3 Hz and harmonic gating."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

from fluctara.visualization.photosensitivity import (
    MAXIMUM_GENERAL_FLASH_HZ,
    PHOTOPAROXYSMAL_BAND_HZ,
    assess_refresh_harmonicity,
    safe_subharmonic_hz,
)

PHOTOSENSITIVE_DANGER_LOW, PHOTOSENSITIVE_DANGER_HIGH = PHOTOPAROXYSMAL_BAND_HZ
MAX_VISUAL_FREQ = MAXIMUM_GENERAL_FLASH_HZ


class VisualPattern(StrEnum):
    """Supported visual modulation waveforms."""

    SINE_PULSE = "sine_pulse"
    SQUARE_FLASH = "square_flash"
    GAMMA_FLICKER = "gamma_flicker"
    COLOR_CYCLE = "color_cycle"
    BILATERAL = "bilateral"


class ColorMode(StrEnum):
    """Palette temperature presets."""

    WARM = "warm"
    COOL = "cool"
    NEUTRAL = "neutral"
    THERAPEUTIC = "therapeutic"


_BAND_COLORS: dict[str, str] = {
    "delta": "#1a0a3e",
    "theta": "#2d1b69",
    "alpha": "#4a90d9",
    "beta": "#f5a623",
    # Below the BT.1702-3 saturated-red ratio, at the original luminance (was #e74c3c).
    "gamma": "#ca645d",
}


@dataclass
class VisualConfig:
    """Validated visual modulation configuration."""

    frequency_hz: float
    pattern: VisualPattern = VisualPattern.SINE_PULSE
    brightness: float = 0.7
    duty_cycle: float = 0.5
    color_hex: str = "#4a90d9"
    fade_in_s: float = 30.0
    fade_out_s: float = 30.0
    is_safe: bool = True
    safety_warnings: list[str] | None = None


class VisualEntrainmentController:
    """Configure visual modulation parameters under ITU-R BT.1702-3 flash constraints."""

    def configure(
        self,
        frequency_hz: float,
        pattern: str = "sine_pulse",
        brightness: float = 0.7,
        band: str | None = None,
        has_epilepsy: bool = False,
        qualified_refresh_hz: float | None = None,
    ) -> VisualConfig:
        """Build a ``VisualConfig`` gated against flash and refresh-aliasing hazards."""
        warnings: list[str] = []
        safe = True
        duty = 0.5

        if PHOTOSENSITIVE_DANGER_LOW <= frequency_hz <= PHOTOSENSITIVE_DANGER_HIGH:
            warnings.append(
                f"Frequency {frequency_hz} Hz falls in the 15-25 Hz photoparoxysmal band"
            )
            if has_epilepsy:
                safe = False

        if has_epilepsy and frequency_hz > MAX_VISUAL_FREQ:
            safe = False

        if qualified_refresh_hz is not None and not has_epilepsy:
            screening = assess_refresh_harmonicity(frequency_hz, qualified_refresh_hz)
            if screening.harmonic:
                effective_hz = screening.effective_visual_hz
                if screening.duty_cycle is not None:
                    duty = round(screening.duty_cycle, 6)
            else:
                warnings.extend(screening.concerns)
                effective_hz = screening.effective_visual_hz
                safe = False
        else:
            effective_hz, divisor, gated = safe_subharmonic_hz(frequency_hz, MAX_VISUAL_FREQ)
            if gated:
                warnings.append(
                    f"Frequency {frequency_hz} Hz folded by 1:{divisor} to {effective_hz:.3f} Hz "
                    f"(<= {MAX_VISUAL_FREQ} Hz ITU-R BT.1702-3 limit without calibrated "
                    "harmonic display)"
                )

        brightness = 0.0 if not math.isfinite(brightness) else min(max(brightness, 0.0), 0.8)
        color = _BAND_COLORS.get(band or "", "#4a90d9")

        return VisualConfig(
            frequency_hz=effective_hz,
            pattern=VisualPattern(pattern),
            brightness=round(brightness, 2),
            duty_cycle=duty,
            color_hex=color,
            is_safe=safe,
            safety_warnings=warnings or None,
        )

    def sync_params(self, audio_beat_hz: float, band: str) -> VisualConfig:
        """Return sub-3 Hz gated visual configuration for an audio beat rate."""
        return self.configure(audio_beat_hz, band=band)
