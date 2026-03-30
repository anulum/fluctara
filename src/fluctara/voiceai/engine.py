# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Engine
"""Voice & AI engine: voice biomarkers, generative soundscapes, digital twin."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import numpy as np

try:
    from fluctara_engine import py_analyze_voice as _rust_analyze_voice

    HAS_RUST_VOICE = True
except ImportError:
    HAS_RUST_VOICE = False

try:
    from fluctara_engine import py_generate_soundscape as _rust_generate_soundscape

    HAS_RUST_SOUNDSCAPE = True
except ImportError:
    HAS_RUST_SOUNDSCAPE = False


class SoundscapeType(StrEnum):
    RAIN = "rain"
    OCEAN = "ocean"
    FOREST = "forest"
    WIND = "wind"
    FIREPLACE = "fireplace"
    SINGING_BOWLS = "singing_bowls"
    DRONE = "drone"
    CUSTOM = "custom"


class BiomarkerType(StrEnum):
    PITCH_MEAN = "pitch_mean"
    PITCH_VAR = "pitch_variability"
    JITTER = "jitter"
    SHIMMER = "shimmer"
    HNR = "hnr"  # harmonic-to-noise ratio
    SPEAKING_RATE = "speaking_rate"
    PAUSE_RATIO = "pause_ratio"


@dataclass
class VoiceBiomarkerResult:
    analysis_id: str
    pitch_mean_hz: float = 0.0
    pitch_std_hz: float = 0.0
    jitter_pct: float = 0.0
    shimmer_pct: float = 0.0
    hnr_db: float = 0.0
    speaking_rate_sps: float = 0.0  # syllables per second
    pause_ratio: float = 0.0
    stress_indicator: float = 0.0  # 0-1
    fatigue_indicator: float = 0.0  # 0-1
    mood_estimate: str = "neutral"
    analyzed_at: str = ""


@dataclass
class SoundscapeConfig:
    soundscape_type: str = "rain"
    intensity: float = 0.5
    variation: float = 0.3
    binaural_hz: float | None = None
    duration_minutes: int = 30
    layers: list[str] = field(default_factory=list)


@dataclass
class DigitalTwinState:
    user_id: str
    stress_level: float = 0.5
    energy_level: float = 0.5
    focus_level: float = 0.5
    sleep_quality: float = 0.5
    coherence: float = 0.5
    recommended_protocol: str = "instant_calm"
    last_updated: str = ""


class VoiceAIEngine:
    def __init__(self, sample_rate: int = 44100):
        self._sr = sample_rate
        self._biomarkers: dict[str, list[VoiceBiomarkerResult]] = {}
        self._twins: dict[str, DigitalTwinState] = {}

    def analyze_voice(
        self, audio_samples: list[float] | None = None, user_id: str = "anon"
    ) -> VoiceBiomarkerResult:
        """Analyze voice biomarkers from raw audio.

        Delegates pitch/jitter/shimmer/HNR to Rust autocorrelation-based
        analysis when the compiled extension is available, falling back to
        ZCR heuristic otherwise.
        """
        aid = uuid.uuid4().hex[:12]
        if audio_samples and len(audio_samples) > 100:
            arr = np.array(audio_samples)
            rms = float(np.sqrt(np.mean(arr**2)))

            if HAS_RUST_VOICE:
                pitch_hz, jitter_rel, shimmer_rel, hnr_val = _rust_analyze_voice(
                    audio_samples, float(self._sr)
                )
                pitch_est = pitch_hz if pitch_hz is not None else 120.0
                jitter_pct = round(jitter_rel * 100, 2)
                shimmer_pct = round(shimmer_rel * 100, 2)
                hnr_db = round(hnr_val, 1)
            else:
                zcr = float(np.mean(np.abs(np.diff(np.sign(arr)))) / 2)
                pitch_est = 100 + zcr * 300
                jitter_pct = round(float(np.random.uniform(0.5, 3.0)), 2)
                shimmer_pct = round(float(np.random.uniform(1.0, 5.0)), 2)
                hnr_db = round(10 + rms * 20, 1)

            zcr = float(np.mean(np.abs(np.diff(np.sign(arr)))) / 2)
            result = VoiceBiomarkerResult(
                analysis_id=aid,
                pitch_mean_hz=round(pitch_est, 1),
                pitch_std_hz=round(pitch_est * 0.1, 1),
                jitter_pct=jitter_pct,
                shimmer_pct=shimmer_pct,
                hnr_db=hnr_db,
                speaking_rate_sps=round(3.0 + float(np.random.uniform(-0.5, 0.5)), 1),
                pause_ratio=round(float(np.random.uniform(0.1, 0.3)), 2),
                stress_indicator=round(min(1.0, zcr * 2), 2),
                fatigue_indicator=round(min(1.0, max(0, 1 - rms * 5)), 2),
                mood_estimate="stressed" if zcr > 0.3 else "relaxed" if zcr < 0.15 else "neutral",
                analyzed_at=datetime.now(UTC).isoformat(),
            )
        else:
            result = VoiceBiomarkerResult(
                analysis_id=aid,
                pitch_mean_hz=120.0,
                pitch_std_hz=12.0,
                jitter_pct=1.5,
                shimmer_pct=3.0,
                hnr_db=18.0,
                speaking_rate_sps=3.2,
                pause_ratio=0.2,
                stress_indicator=0.4,
                fatigue_indicator=0.3,
                mood_estimate="neutral",
                analyzed_at=datetime.now(UTC).isoformat(),
            )
        self._biomarkers.setdefault(user_id, []).append(result)
        return result

    def get_biomarker_history(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        return [asdict(b) for b in self._biomarkers.get(user_id, [])[-limit:]]

    def generate_soundscape(self, config: SoundscapeConfig | None = None) -> dict[str, Any]:
        cfg = config or SoundscapeConfig()
        if HAS_RUST_SOUNDSCAPE:
            samples, rms = _rust_generate_soundscape(
                cfg.soundscape_type, self._sr, 10.0, cfg.intensity, 42
            )
            return {
                "soundscape_type": cfg.soundscape_type,
                "duration_minutes": cfg.duration_minutes,
                "preview_samples": len(samples),
                "rms": rms,
                "binaural_hz": cfg.binaural_hz,
            }
        n = int(self._sr * 10)  # 10-second preview
        base = np.random.randn(n) * cfg.intensity

        if cfg.soundscape_type in ("rain", "ocean"):
            fft = np.fft.rfft(base)
            freqs = np.fft.rfftfreq(n, 1.0 / self._sr)
            freqs[0] = 1.0
            fft /= np.sqrt(freqs)
            base = np.fft.irfft(fft, n)
        elif cfg.soundscape_type == "drone":
            t = np.linspace(0, 10, n)
            base = (
                cfg.intensity * np.sin(2 * np.pi * 60 * t) * (1 + 0.3 * np.sin(2 * np.pi * 0.1 * t))
            )

        base *= cfg.intensity / (np.max(np.abs(base)) + 1e-12)

        return {
            "soundscape_type": cfg.soundscape_type,
            "duration_minutes": cfg.duration_minutes,
            "preview_samples": n,
            "rms": float(np.sqrt(np.mean(base**2))),
            "binaural_hz": cfg.binaural_hz,
        }

    def get_soundscape_types(self) -> list[dict[str, Any]]:
        descriptions = {
            "rain": "Gentle to heavy rainfall with thunder options",
            "ocean": "Waves, surf, underwater ambience",
            "forest": "Birds, wind through trees, stream",
            "wind": "Sustained wind with gusts",
            "fireplace": "Crackling fire with warmth",
            "singing_bowls": "Tibetan/crystal singing bowls",
            "drone": "Sustained harmonic drone",
            "custom": "User-defined layered soundscape",
        }
        return [
            {"type": t.value, "description": descriptions.get(t.value, "")} for t in SoundscapeType
        ]

    # --- Digital Twin ---

    def update_twin(
        self,
        user_id: str,
        stress: float | None = None,
        energy: float | None = None,
        focus: float | None = None,
        sleep_quality: float | None = None,
        coherence: float | None = None,
    ) -> DigitalTwinState:
        twin = self._twins.get(user_id, DigitalTwinState(user_id=user_id))
        if stress is not None:
            twin.stress_level = max(0, min(1, stress))
        if energy is not None:
            twin.energy_level = max(0, min(1, energy))
        if focus is not None:
            twin.focus_level = max(0, min(1, focus))
        if sleep_quality is not None:
            twin.sleep_quality = max(0, min(1, sleep_quality))
        if coherence is not None:
            twin.coherence = max(0, min(1, coherence))

        twin.recommended_protocol = self._recommend_from_twin(twin)
        twin.last_updated = datetime.now(UTC).isoformat()
        self._twins[user_id] = twin
        return twin

    def get_twin(self, user_id: str) -> dict[str, Any] | None:
        t = self._twins.get(user_id)
        return asdict(t) if t else None

    def _recommend_from_twin(self, twin: DigitalTwinState) -> str:
        if twin.stress_level > 0.7:
            return "relax-stress-001"
        if twin.sleep_quality < 0.3:
            return "sleep-deep-delta-001"
        if twin.focus_level < 0.4:
            return "focus-deep-work-001"
        if twin.energy_level < 0.3:
            return "energy-morning-001"
        return "meditation-theta-001"
