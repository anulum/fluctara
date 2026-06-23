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

from fluctara.voiceai import acoustics

try:
    from fluctara_engine import (
        py_analyze_voice as _rust_analyze_voice,
    )
    from fluctara_engine import (
        py_generate_soundscape as _rust_generate_soundscape,
    )

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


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
        """Analyze real voice biomarkers from a raw audio buffer.

        Pitch/jitter/shimmer/HNR are measured by the compiled Rust extension
        (autocorrelation) when available, else by the NumPy/SciPy floor in
        ``acoustics`` — both are genuine measurements, neither fabricates.
        Pitch variability, pause ratio and speaking rate are always measured
        from the envelope via ``acoustics``. Input too short to contain a pitch
        period yields zeros (an honest "no measurement"), never invented values.
        """
        aid = uuid.uuid4().hex[:12]
        if not audio_samples or len(audio_samples) <= 100:
            result = VoiceBiomarkerResult(
                analysis_id=aid,
                mood_estimate="neutral",
                analyzed_at=datetime.now(UTC).isoformat(),
            )
            self._biomarkers.setdefault(user_id, []).append(result)
            return result

        arr = np.asarray(audio_samples, dtype=np.float64)
        rms = float(np.sqrt(np.mean(arr**2)))
        zcr = float(np.mean(np.abs(np.diff(np.sign(arr)))) / 2)

        # Envelope-derived measures (no Rust equivalent) — always measured.
        ac = acoustics.analyze(arr, float(self._sr))
        pause = acoustics.pause_ratio(arr, float(self._sr))
        rate = acoustics.speaking_rate_sps(arr, float(self._sr))

        if _HAS_RUST:
            # Fast path: Rust autocorrelation for pitch/jitter/shimmer/HNR.
            pitch_hz, jitter_rel, shimmer_rel, hnr_val = _rust_analyze_voice(
                audio_samples, float(self._sr)
            )
            pitch_mean = float(pitch_hz) if pitch_hz is not None else ac.pitch_hz
            jitter_pct = round(jitter_rel * 100, 2)
            shimmer_pct = round(shimmer_rel * 100, 2)
            hnr_db = round(hnr_val, 1)
        else:
            pitch_mean = ac.pitch_hz
            jitter_pct = round(ac.jitter_rel * 100, 2)
            shimmer_pct = round(ac.shimmer_rel * 100, 2)
            hnr_db = round(ac.hnr_db, 1)

        # Perturbation of a non-existent fundamental is undefined: when no voiced
        # pitch is found (silence / noise / non-speech), report zero voice
        # biomarkers rather than a meaningless large jitter/shimmer.
        if pitch_mean <= 0.0:
            pitch_mean = jitter_pct = shimmer_pct = hnr_db = 0.0

        result = VoiceBiomarkerResult(
            analysis_id=aid,
            pitch_mean_hz=round(pitch_mean, 1),
            pitch_std_hz=round(ac.pitch_std_hz, 1),
            jitter_pct=jitter_pct,
            shimmer_pct=shimmer_pct,
            hnr_db=hnr_db,
            speaking_rate_sps=rate,
            pause_ratio=pause,
            stress_indicator=round(min(1.0, zcr * 2), 2),
            fatigue_indicator=round(min(1.0, max(0, 1 - rms * 5)), 2),
            mood_estimate="stressed" if zcr > 0.3 else "relaxed" if zcr < 0.15 else "neutral",
            analyzed_at=datetime.now(UTC).isoformat(),
        )
        self._biomarkers.setdefault(user_id, []).append(result)
        return result

    def get_biomarker_history(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        return [asdict(b) for b in self._biomarkers.get(user_id, [])[-limit:]]

    def generate_soundscape(self, config: SoundscapeConfig | None = None) -> dict[str, Any]:
        cfg = config or SoundscapeConfig()
        if _HAS_RUST:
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
