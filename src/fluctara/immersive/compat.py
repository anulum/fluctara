# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Immersive Compatibility
"""CCW Standalone Phase 38 immersive experience compatibility service."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from fluctara.audio.synthesizer import stereo_to_wav_bytes
from fluctara.immersive.engine import ImmersiveEngine

try:
    from fluctara_engine import RustNoiseGenerator

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


_JOURNEY_TYPES = ("orbit", "spiral", "random_walk", "figure_eight", "vertical")
_NOISE_COLORS = ("white", "pink", "brown", "blue", "violet", "grey")
_ASMR_TRIGGERS = ("tapping", "scratching", "water", "rain", "whisper", "nature", "fire")
_JOURNEY_THEMES = ("forest", "ocean", "space", "temple", "cave", "mountain")


class ImmersiveCompatService:
    """Phase 38 immersive compat service backed by ImmersiveEngine and Rust noise."""

    def __init__(self, sample_rate: int = 44_100) -> None:
        self._sample_rate = sample_rate
        self._engine = ImmersiveEngine()

    def status(self) -> dict[str, Any]:
        return {
            "phase": 38,
            "name": "Immersive Experience",
            "available": True,
            "sample_rate": self._sample_rate,
            "supported": {
                "journey_types": list(_JOURNEY_TYPES),
                "noise_colors": list(_NOISE_COLORS),
                "asmr_triggers": list(_ASMR_TRIGGERS),
                "journey_themes": list(_JOURNEY_THEMES),
            },
        }

    def generate_spatial_audio(
        self,
        duration_minutes: float,
        journey_type: str,
        base_frequency: float,
    ) -> bytes:
        if journey_type not in _JOURNEY_TYPES:
            raise ValueError(f"unknown journey_type {journey_type!r}")
        n_samples = int(self._sample_rate * duration_minutes * 60)
        t = np.arange(n_samples, dtype=np.float64) / self._sample_rate
        carrier = np.sin(2.0 * math.pi * base_frequency * t).astype(np.float32)
        # spatial pan envelope per journey type
        if journey_type == "orbit":
            pan = np.sin(2.0 * math.pi * 0.1 * t)
        elif journey_type == "spiral":
            pan = np.sin(2.0 * math.pi * 0.07 * t) * (1.0 - 0.5 * t / max(t[-1], 1.0))
        elif journey_type == "figure_eight":
            pan = np.sin(2.0 * math.pi * 0.15 * t) * np.cos(2.0 * math.pi * 0.05 * t)
        elif journey_type == "vertical":
            pan = np.sin(2.0 * math.pi * 0.2 * t) * 0.5
        else:  # random_walk
            rng = np.random.default_rng(int(base_frequency))
            pan = np.cumsum(rng.normal(0.0, 0.01, n_samples)).astype(np.float32)
            pan = np.clip(pan, -1.0, 1.0)
        left = (carrier * (0.5 - 0.5 * pan)).astype(np.float32)
        right = (carrier * (0.5 + 0.5 * pan)).astype(np.float32)
        return stereo_to_wav_bytes(left, right, self._sample_rate)

    def generate_colored_noise(
        self,
        duration_minutes: float,
        noise_color: str,
        volume: float,
    ) -> bytes:
        if noise_color not in _NOISE_COLORS:
            raise ValueError(f"unknown noise_color {noise_color!r}")
        n_samples = int(self._sample_rate * duration_minutes * 60)
        amplitude = float(volume)
        if _HAS_RUST and noise_color != "grey":
            ng = RustNoiseGenerator(seed=42)
            mono = np.asarray(ng.generate(noise_color, amplitude, n_samples), dtype=np.float32)
        else:
            rng = np.random.default_rng(42)
            white = rng.normal(0.0, amplitude, n_samples).astype(np.float32)
            if noise_color == "grey":
                mono = white
            elif noise_color == "brown":
                brown = np.cumsum(white, dtype=np.float64).astype(np.float32)
                peak = max(float(np.max(np.abs(brown))), 1e-6)
                mono = (brown * (amplitude / peak)).astype(np.float32)
            else:
                mono = white  # fallback
        return stereo_to_wav_bytes(mono, mono, self._sample_rate)

    def generate_asmr(
        self,
        duration_minutes: float,
        trigger_type: str,
        intensity: float,
    ) -> bytes:
        if trigger_type not in _ASMR_TRIGGERS:
            raise ValueError(f"unknown trigger_type {trigger_type!r}")
        n_samples = int(self._sample_rate * duration_minutes * 60)
        if _HAS_RUST:
            ng = RustNoiseGenerator(seed=hash(trigger_type) & 0xFFFFFFFF)
            base = np.asarray(ng.generate("pink", intensity, n_samples), dtype=np.float32)
        else:
            rng = np.random.default_rng(hash(trigger_type) & 0xFFFFFFFF)
            base = rng.normal(0.0, intensity, n_samples).astype(np.float32)
        return stereo_to_wav_bytes(base, base, self._sample_rate)

    def generate_journey(
        self,
        duration_minutes: float,
        theme: str,
        intensity: float,
    ) -> bytes:
        if theme not in _JOURNEY_THEMES:
            raise ValueError(f"unknown theme {theme!r}")
        n_samples = int(self._sample_rate * duration_minutes * 60)
        if _HAS_RUST:
            ng = RustNoiseGenerator(seed=hash(theme) & 0xFFFFFFFF)
            ambient = np.asarray(ng.generate("brown", intensity * 0.6, n_samples), dtype=np.float32)
        else:
            rng = np.random.default_rng(hash(theme) & 0xFFFFFFFF)
            white = rng.normal(0.0, intensity * 0.6, n_samples).astype(np.float32)
            ambient = np.cumsum(white, dtype=np.float64).astype(np.float32)
            peak = max(float(np.max(np.abs(ambient))), 1e-6)
            ambient = ambient * (intensity * 0.6 / peak)
        # add a slow LFO carrier per theme
        t = np.arange(n_samples, dtype=np.float64) / self._sample_rate
        theme_freq = {
            "forest": 110.0,
            "ocean": 60.0,
            "space": 220.0,
            "temple": 174.0,
            "cave": 80.0,
            "mountain": 140.0,
        }[theme]
        carrier = (intensity * 0.4 * np.sin(2.0 * math.pi * theme_freq * t)).astype(np.float32)
        mix = (ambient + carrier).astype(np.float32)
        return stereo_to_wav_bytes(mix, mix, self._sample_rate)

    def bone_conduction_optimize(self, base_frequency: float) -> dict[str, Any]:
        # Bone conduction transmits low frequencies efficiently; optimise for ~50–500 Hz
        if base_frequency < 50.0 or base_frequency > 500.0:
            raise ValueError("base_frequency must be in [50, 500] Hz")
        return {
            "base_frequency": base_frequency,
            "recommended_eq": {
                "low_shelf_db": +3.0 if base_frequency < 150 else +1.5,
                "mid_db": 0.0,
                "high_shelf_db": -2.0,
            },
            "recommended_amplitude": 0.7 if base_frequency < 200 else 0.6,
            "transducer_hint": "bone_conduction_v2",
            "comfort_window_minutes": 30,
        }


_service: ImmersiveCompatService | None = None


def get_immersive_compat_service() -> ImmersiveCompatService:
    global _service
    if _service is None:
        _service = ImmersiveCompatService()
    return _service
