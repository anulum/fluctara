# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Entrainment
"""Visual entrainment controller: photic driving, color therapy, safety limits."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

PHOTOSENSITIVE_DANGER_LOW = 15.0
PHOTOSENSITIVE_DANGER_HIGH = 25.0
MAX_VISUAL_FREQ = 30.0


class VisualPattern(StrEnum):
    SINE_PULSE = "sine_pulse"
    SQUARE_FLASH = "square_flash"
    GAMMA_FLICKER = "gamma_flicker"
    COLOR_CYCLE = "color_cycle"
    BILATERAL = "bilateral"


class ColorMode(StrEnum):
    WARM = "warm"
    COOL = "cool"
    NEUTRAL = "neutral"
    THERAPEUTIC = "therapeutic"


_BAND_COLORS: dict[str, str] = {
    "delta": "#1a0a3e",
    "theta": "#2d1b69",
    "alpha": "#4a90d9",
    "beta": "#f5a623",
    "gamma": "#e74c3c",
}


@dataclass
class VisualConfig:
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
    def configure(
        self,
        frequency_hz: float,
        pattern: str = "sine_pulse",
        brightness: float = 0.7,
        band: str | None = None,
        has_epilepsy: bool = False,
    ) -> VisualConfig:
        warnings = []
        safe = True

        if has_epilepsy and PHOTOSENSITIVE_DANGER_LOW <= frequency_hz <= PHOTOSENSITIVE_DANGER_HIGH:
            warnings.append(f"Frequency {frequency_hz} Hz in photosensitive danger zone (15-25 Hz)")
            safe = False
        if frequency_hz > MAX_VISUAL_FREQ:
            warnings.append(f"Frequency {frequency_hz} Hz exceeds visual max ({MAX_VISUAL_FREQ})")
            frequency_hz = MAX_VISUAL_FREQ
        brightness = min(brightness, 0.8)

        color = _BAND_COLORS.get(band or "", "#4a90d9")

        return VisualConfig(
            frequency_hz=frequency_hz,
            pattern=VisualPattern(pattern),
            brightness=round(brightness, 2),
            color_hex=color,
            is_safe=safe,
            safety_warnings=warnings or None,
        )

    def sync_params(self, audio_beat_hz: float, band: str) -> VisualConfig:
        return self.configure(audio_beat_hz, band=band)
