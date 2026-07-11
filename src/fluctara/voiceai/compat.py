# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice AI Compatibility
"""Standalone-compatible Phase 37 AI voice service."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import numpy as np
import numpy.typing as npt

from fluctara.audio.synthesizer import mono_to_wav_bytes
from fluctara.voiceai.engine import VoiceAIEngine

try:
    from fluctara_engine import RustBiquadFilter, RustNoiseGenerator

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


class AnalysisType(StrEnum):
    MOOD = "mood"
    STRESS = "stress"
    FATIGUE = "fatigue"
    DEPRESSION_INDICATORS = "depression_indicators"
    ANXIETY_INDICATORS = "anxiety_indicators"


class SoundscapeStyle(StrEnum):
    AMBIENT = "ambient"
    NATURE = "nature"
    COSMIC = "cosmic"
    MINIMAL = "minimal"
    DRONE = "drone"
    GENERATIVE = "generative"


class SoundscapeMood(StrEnum):
    CALM = "calm"
    FOCUS = "focus"
    ENERGIZE = "energize"
    MEDITATIVE = "meditative"
    DREAMY = "dreamy"


@dataclass
class TwinProfile:
    twin_id: str
    created_at: str
    updated_at: str
    profile_type: str = "general"
    stated_goal: str = "balance"
    preferences: dict[str, Any] = field(default_factory=dict)
    protocol_effectiveness: dict[str, float] = field(default_factory=dict)
    owner: str | None = None


_MOOD_TEMPLATES: dict[SoundscapeMood, dict[str, float]] = {
    SoundscapeMood.CALM: {"carrier": 136.1, "beat": 6.0, "tempo": 0.04},
    SoundscapeMood.FOCUS: {"carrier": 180.0, "beat": 14.0, "tempo": 0.07},
    SoundscapeMood.ENERGIZE: {"carrier": 220.0, "beat": 18.0, "tempo": 0.09},
    SoundscapeMood.MEDITATIVE: {"carrier": 110.0, "beat": 7.5, "tempo": 0.03},
    SoundscapeMood.DREAMY: {"carrier": 96.0, "beat": 4.5, "tempo": 0.02},
}

_STYLE_PROTOCOLS: dict[SoundscapeStyle, dict[str, float]] = {
    SoundscapeStyle.AMBIENT: {"texture_cutoff": 280.0, "harmonic_mix": 0.28},
    SoundscapeStyle.NATURE: {"texture_cutoff": 220.0, "harmonic_mix": 0.20},
    SoundscapeStyle.COSMIC: {"texture_cutoff": 420.0, "harmonic_mix": 0.36},
    SoundscapeStyle.MINIMAL: {"texture_cutoff": 180.0, "harmonic_mix": 0.14},
    SoundscapeStyle.DRONE: {"texture_cutoff": 260.0, "harmonic_mix": 0.32},
    SoundscapeStyle.GENERATIVE: {"texture_cutoff": 340.0, "harmonic_mix": 0.30},
}


def _seed(*parts: object) -> int:
    digest = hashlib.sha256("::".join(str(part) for part in parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def _fade(n_samples: int, sample_rate: int, ramp_seconds: float) -> npt.NDArray[np.float32]:
    envelope = np.ones(n_samples, dtype=np.float32)
    ramp = min(n_samples // 2, max(1, int(sample_rate * ramp_seconds)))
    curve = np.linspace(0.0, 1.0, ramp, dtype=np.float32)
    envelope[:ramp] = curve
    envelope[-ramp:] = curve[::-1]
    return envelope


def _normalise(audio: npt.NDArray[np.floating[Any]], peak: float = 0.85) -> npt.NDArray[np.float32]:
    scale = peak / max(float(np.max(np.abs(audio))), 1e-6)
    return (audio * scale).astype(np.float32)


def _lowpass(
    signal: npt.NDArray[np.floating[Any]], cutoff_hz: float, sample_rate: int
) -> npt.NDArray[np.float32]:
    nyquist = sample_rate / 2.0
    if cutoff_hz >= nyquist:
        return signal.astype(np.float32)
    if _HAS_RUST:
        biquad = RustBiquadFilter("lowpass", float(sample_rate), float(cutoff_hz), 0.707)
        return np.asarray(biquad.filter(signal.astype(np.float64).tolist()), dtype=np.float32)
    spectrum = np.fft.rfft(signal)
    freqs = np.fft.rfftfreq(len(signal), d=1.0 / sample_rate)
    spectrum[freqs > cutoff_hz] = 0
    return np.fft.irfft(spectrum, len(signal)).astype(np.float32)


def _pink_noise(n_samples: int, seed: int) -> npt.NDArray[np.float32]:
    if _HAS_RUST:
        ng = RustNoiseGenerator(seed=seed)
        return np.asarray(ng.generate("pink", 1.0, n_samples), dtype=np.float32)
    rng = np.random.default_rng(seed)
    white = rng.normal(0.0, 1.0, n_samples).astype(np.float32)
    spectrum = np.fft.rfft(white)
    freqs = np.fft.rfftfreq(n_samples, d=1.0)
    freqs[0] = 1.0
    spectrum /= np.sqrt(freqs)
    pink = np.fft.irfft(spectrum, n_samples).astype(np.float32)
    return pink / max(float(np.max(np.abs(pink))), 1e-6)


class AIVoiceCompatService:
    def __init__(self, sample_rate: int = 2_000) -> None:
        self._sample_rate = sample_rate
        self._engine = VoiceAIEngine(sample_rate=16_000)
        self._profiles: dict[str, TwinProfile] = {}

    def get_status(self) -> dict[str, Any]:
        return {
            "phase": 37,
            "name": "AI & Voice",
            "version": "1.0.0",
            "components": {
                "voice_biomarkers": True,
                "generative_soundscapes": True,
                "digital_twin": True,
            },
            "features": [
                "mood_detection",
                "stress_analysis",
                "depression_indicators",
                "anxiety_indicators",
                "infinite_composition",
                "personalized_modeling",
            ],
        }

    def analyze_voice(self, audio_data: bytes, analysis_type: str) -> dict[str, Any]:
        samples = self._decode_audio(audio_data)
        result = self._engine.analyze_voice(
            samples.tolist() if samples.size else None,
            user_id="phase37_ai_voice",
        )

        stress = float(result.stress_indicator)
        energy = float(max(0.0, min(1.0, 1.0 - result.fatigue_indicator * 0.9)))
        depression = float(
            max(
                0.0,
                min(
                    1.0,
                    0.55 * result.fatigue_indicator
                    + 0.25 * max(0.0, (150.0 - result.pitch_mean_hz) / 150.0)
                    + 0.20 * (1.0 - energy),
                ),
            )
        )
        anxiety = float(
            max(
                0.0,
                min(
                    1.0,
                    0.65 * stress
                    + 0.20 * min(result.jitter_pct / 4.0, 1.0)
                    + 0.15 * min(result.shimmer_pct / 6.0, 1.0),
                ),
            )
        )
        mood = self._detect_mood(result.mood_estimate, stress, energy, anxiety, depression)
        confidence = self._estimate_confidence(analysis_type, stress, energy, anxiety, depression)

        return {
            "timestamp": result.analyzed_at,
            "duration_seconds": round(samples.size / 16_000.0, 3),
            "detected_mood": mood,
            "confidence": confidence,
            "features": {
                "pitch_mean": round(result.pitch_mean_hz, 2),
                "pitch_variability": round(result.pitch_std_hz, 2),
                "speech_rate": round(result.speaking_rate_sps, 2),
                "pause_frequency": round(result.pause_ratio * 4.0, 3),
                "pause_duration": round(result.pause_ratio, 3),
                "energy": round(energy, 3),
                "jitter": round(result.jitter_pct / 100.0, 4),
                "shimmer": round(result.shimmer_pct / 100.0, 4),
                "harmonics_to_noise_ratio": round(result.hnr_db, 2),
            },
            "depression_indicator": round(depression, 3),
            "anxiety_indicator": round(anxiety, 3),
            "stress_indicator": round(stress, 3),
            "energy_level": round(energy, 3),
            "recommendations": self._recommendations(
                analysis_type,
                mood,
                stress,
                energy,
                depression,
                anxiety,
            ),
        }

    def generate_soundscape_wav(
        self,
        duration_minutes: float,
        style: str,
        mood: str,
        evolution_rate: float,
    ) -> bytes:
        audio = self._render_soundscape(
            duration_minutes,
            SoundscapeStyle(style),
            SoundscapeMood(mood),
            evolution_rate,
        )
        return mono_to_wav_bytes(audio, self._sample_rate, 16)

    @staticmethod
    def _scoped(twin_id: str, owner: str | None) -> str:
        """Owner-scope the internal twin key so one caller can never address
        another's twin. ``owner=None`` keeps the legacy plain key for direct
        callers; a route always supplies the authenticated owner, so a
        client-chosen ``twin_id`` is resolved only within the caller's namespace.
        """
        return twin_id if owner is None else f"{owner}\x1f{twin_id}"

    def create_twin(self, user_profile: dict[str, Any], owner: str | None = None) -> str:
        twin_id = str(user_profile.get("user_id") or f"twin_{uuid.uuid4().hex[:12]}")
        key = self._scoped(twin_id, owner)
        now = datetime.now(UTC).isoformat()
        profile = TwinProfile(
            twin_id=twin_id,
            created_at=now,
            updated_at=now,
            profile_type=str(user_profile.get("profile_type", "general")),
            stated_goal=str(user_profile.get("goal", user_profile.get("profile_type", "balance"))),
            preferences=dict(user_profile),
            owner=owner,
        )
        self._profiles[key] = profile
        self._engine.update_twin(
            key,
            stress=self._coerce_level(user_profile.get("stress"), default=0.5),
            energy=self._coerce_level(user_profile.get("energy"), default=0.5),
            focus=self._coerce_level(user_profile.get("focus"), default=0.5),
            sleep_quality=self._coerce_level(user_profile.get("sleep_quality"), default=0.5),
            coherence=self._coerce_level(user_profile.get("coherence"), default=0.5),
        )
        return twin_id

    def recommend(
        self, twin_id: str, context: dict[str, Any], owner: str | None = None
    ) -> dict[str, Any]:
        key = self._scoped(twin_id, owner)
        profile = self._profiles.get(key)
        if profile is None:
            self.create_twin({"user_id": twin_id}, owner=owner)
            profile = self._profiles[key]

        state = self._engine.get_twin(key) or {}
        current_state = self._normalise_current_state(context)
        goal = str(context.get("goal", current_state.get("goal", profile.stated_goal))).lower()
        available_protocols = context.get(
            "available_protocols",
            [
                "binaural_focus",
                "binaural_relaxation",
                "gamma_40hz",
                "theta_meditation",
            ],
        )

        scored: list[tuple[str, float]] = []
        for protocol in available_protocols:
            score = 0.5 + profile.protocol_effectiveness.get(protocol, 0.0) * 0.35
            score += self._score_protocol(protocol, goal, current_state, state)
            scored.append((protocol, score))

        scored.sort(key=lambda item: item[1], reverse=True)
        best_protocol, raw_confidence = scored[0]

        profile.protocol_effectiveness[best_protocol] = min(
            1.0,
            profile.protocol_effectiveness.get(best_protocol, 0.5) + 0.05,
        )
        profile.updated_at = datetime.now(UTC).isoformat()

        parameters = {
            "carrier_frequency": round(
                float(self._carrier_for_protocol(best_protocol, current_state)),
                1,
            ),
            "beat_frequency": round(float(self._beat_for_protocol(best_protocol, goal, state)), 1),
        }

        return {
            "protocol": best_protocol,
            "confidence": round(min(raw_confidence, 0.99), 3),
            "parameters": parameters,
            "reasoning": self._reasoning(best_protocol, goal, current_state, state),
        }

    def _decode_audio(self, audio_data: bytes) -> npt.NDArray[np.float32]:
        if not audio_data:
            return np.array([], dtype=np.float32)
        if len(audio_data) % 4 == 0:
            return np.frombuffer(audio_data, dtype=np.float32).astype(np.float32)
        usable = len(audio_data) - (len(audio_data) % 2)
        if usable == 0:
            return np.array([], dtype=np.float32)
        pcm = np.frombuffer(audio_data[:usable], dtype=np.int16).astype(np.float32)
        return pcm / 32768.0

    def _detect_mood(
        self,
        raw_mood: str,
        stress: float,
        energy: float,
        anxiety: float,
        depression: float,
    ) -> str:
        if depression > 0.7 and energy < 0.35:
            return "depressed"
        if anxiety > 0.7:
            return "anxious"
        if stress > 0.68:
            return "stressed"
        if energy < 0.28:
            return "fatigued"
        if energy > 0.72 and stress < 0.35:
            return "energized"
        if stress < 0.22 and anxiety < 0.3:
            return "calm"
        mapping = {"relaxed": "calm", "neutral": "neutral", "stressed": "stressed"}
        return mapping.get(raw_mood, "neutral")

    def _estimate_confidence(
        self,
        analysis_type: str,
        stress: float,
        energy: float,
        anxiety: float,
        depression: float,
    ) -> float:
        focus_value = {
            AnalysisType.MOOD.value: max(stress, anxiety, depression, abs(energy - 0.5) * 1.6),
            AnalysisType.STRESS.value: stress,
            AnalysisType.FATIGUE.value: 1.0 - energy,
            AnalysisType.DEPRESSION_INDICATORS.value: depression,
            AnalysisType.ANXIETY_INDICATORS.value: anxiety,
        }.get(analysis_type, max(stress, anxiety, depression))
        return round(max(0.52, min(0.97, 0.55 + focus_value * 0.4)), 3)

    def _recommendations(
        self,
        analysis_type: str,
        mood: str,
        stress: float,
        energy: float,
        depression: float,
        anxiety: float,
    ) -> list[str]:
        recs: list[str] = []
        if mood in {"stressed", "anxious"} or analysis_type == AnalysisType.STRESS.value:
            recs.append("Shift toward alpha-theta relaxation soundscapes.")
        if mood == "fatigued" or analysis_type == AnalysisType.FATIGUE.value:
            recs.append("Use shorter energising sessions with higher carrier frequencies.")
        if mood == "depressed" or analysis_type == AnalysisType.DEPRESSION_INDICATORS.value:
            recs.append("Prioritise daylight-timed energising protocols and check-ins.")
        if stress > 0.7:
            recs.append("Reduce stimulation complexity and favour slow-evolving textures.")
        if energy < 0.35:
            recs.append("Increase rhythmic definition and brighten the harmonic bed.")
        if anxiety > 0.65:
            recs.append("Prefer predictable cadence over highly chaotic generative motion.")
        if not recs:
            recs.append("Current biomarkers are balanced; maintain a neutral adaptive profile.")
        return recs[:3]

    def _render_soundscape(
        self,
        duration_minutes: float,
        style: SoundscapeStyle,
        mood: SoundscapeMood,
        evolution_rate: float,
    ) -> npt.NDArray[np.float32]:
        duration_seconds = duration_minutes * 60.0
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        t = np.arange(n_samples, dtype=np.float32) / self._sample_rate
        mood_cfg = _MOOD_TEMPLATES[mood]
        style_cfg = _STYLE_PROTOCOLS[style]
        seed = _seed(style.value, mood.value, duration_minutes, evolution_rate)
        rng = np.random.default_rng(seed)

        carrier = mood_cfg["carrier"]
        beat = mood_cfg["beat"]
        tempo = mood_cfg["tempo"] * (0.8 + evolution_rate * 1.2)

        harmonic_bed = np.sin(2 * np.pi * carrier * t) * 0.20
        harmonic_bed += np.sin(2 * np.pi * carrier * 1.5 * t) * style_cfg["harmonic_mix"] * 0.22
        harmonic_bed += np.sin(2 * np.pi * carrier * 2.0 * t) * style_cfg["harmonic_mix"] * 0.12

        entrainment = ((np.sin(2 * np.pi * beat * t) + 1.0) / 2.0) * 0.16
        harmonic_bed *= 0.75 + entrainment

        texture = self._style_texture(style, t, rng, evolution_rate, style_cfg["texture_cutoff"])
        motion = np.sin(2 * np.pi * tempo * t) * 0.08
        audio: npt.NDArray[np.floating[Any]] = harmonic_bed + texture + motion

        if style in {SoundscapeStyle.MINIMAL, SoundscapeStyle.GENERATIVE}:
            audio += self._bell_motifs(t, rng, carrier, evolution_rate)
        if style in {SoundscapeStyle.COSMIC, SoundscapeStyle.GENERATIVE}:
            audio += self._cosmic_sweeps(t, carrier, evolution_rate)
        if style == SoundscapeStyle.NATURE:
            audio += self._nature_accents(t, rng)

        fade = _fade(n_samples, self._sample_rate, min(4.0, duration_seconds / 10.0))
        audio = _lowpass(audio, style_cfg["texture_cutoff"], self._sample_rate)
        return _normalise(audio * fade, peak=0.72)

    def _style_texture(
        self,
        style: SoundscapeStyle,
        t: npt.NDArray[np.floating[Any]],
        rng: np.random.Generator,
        evolution_rate: float,
        cutoff_hz: float,
    ) -> npt.NDArray[np.floating[Any]]:
        noise = _pink_noise(len(t), int(rng.integers(0, 2**32 - 1)))
        mod = 0.65 + 0.35 * np.sin(2 * np.pi * (0.01 + evolution_rate * 0.05) * t)
        texture: npt.NDArray[np.floating[Any]] = (
            _lowpass(noise * mod.astype(np.float32), cutoff_hz, self._sample_rate) * 0.12
        )

        if style == SoundscapeStyle.DRONE:
            drone: npt.NDArray[np.floating[Any]] = np.sin(2 * np.pi * 64.0 * t) * 0.18
            drone += np.sin(2 * np.pi * 96.0 * t) * 0.10
            return texture * 0.5 + drone
        if style == SoundscapeStyle.MINIMAL:
            return texture * 0.35
        if style == SoundscapeStyle.COSMIC:
            shimmer: npt.NDArray[np.floating[Any]] = (
                np.sin(2 * np.pi * 0.03 * t) * np.sin(2 * np.pi * 240.0 * t) * 0.08
            )
            return texture * 0.7 + shimmer
        if style == SoundscapeStyle.NATURE:
            return texture * 0.9
        return texture

    def _bell_motifs(
        self,
        t: npt.NDArray[np.floating[Any]],
        rng: np.random.Generator,
        carrier: float,
        evolution_rate: float,
    ) -> npt.NDArray[np.floating[Any]]:
        motif = np.zeros_like(t)
        step_seconds = max(2.5, 9.0 - evolution_rate * 5.0)
        step = max(1, int(step_seconds * self._sample_rate))
        burst_n = max(1, int(0.3 * self._sample_rate))
        burst_t = np.arange(burst_n, dtype=np.float32) / self._sample_rate
        for start in range(0, max(1, len(t) - burst_n), step):
            freq = carrier * float(rng.choice([0.75, 1.0, 1.25, 1.5]))
            burst = np.sin(2 * np.pi * freq * burst_t) * np.exp(-np.linspace(0.0, 4.0, burst_n))
            stop = min(start + burst_n, len(t))
            motif[start:stop] += burst[: stop - start] * 0.10
        return motif

    def _cosmic_sweeps(
        self, t: npt.NDArray[np.floating[Any]], carrier: float, evolution_rate: float
    ) -> npt.NDArray[np.float32]:
        sweep: npt.NDArray[np.floating[Any]] = np.sin(2 * np.pi * (carrier * 0.5) * t) * 0.04
        sweep += np.sin(2 * np.pi * (carrier * (1.8 + 0.1 * evolution_rate)) * t) * (
            0.04 * (1.0 + np.sin(2 * np.pi * 0.02 * t))
        )
        return sweep.astype(np.float32)

    def _nature_accents(
        self, t: npt.NDArray[np.floating[Any]], rng: np.random.Generator
    ) -> npt.NDArray[np.floating[Any]]:
        accents = np.zeros_like(t)
        chirp_n = max(1, int(0.18 * self._sample_rate))
        chirp_t = np.arange(chirp_n, dtype=np.float32) / self._sample_rate
        for start in range(0, max(1, len(t) - chirp_n), max(1, int(11 * self._sample_rate))):
            if rng.random() < 0.5:
                continue
            chirp = np.sin(2 * np.pi * (420.0 + 80.0 * chirp_t) * chirp_t) * np.hanning(chirp_n)
            stop = min(start + chirp_n, len(t))
            accents[start:stop] += chirp[: stop - start] * 0.05
        return accents

    def _coerce_level(self, value: Any, default: float) -> float:
        if value is None:
            return default
        try:
            return max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            return default

    def _normalise_current_state(self, context: dict[str, Any]) -> dict[str, Any]:
        current_state = context.get("current_state", {})
        if isinstance(current_state, str):
            return {"mood": current_state.lower(), "goal": context.get("goal", "")}
        if isinstance(current_state, dict):
            normalised = {str(k): v for k, v in current_state.items()}
            if "mood" in normalised:
                normalised["mood"] = str(normalised["mood"]).lower()
            return normalised
        return {"goal": context.get("goal", "")}

    def _score_protocol(
        self,
        protocol: str,
        goal: str,
        current_state: dict[str, Any],
        state: dict[str, Any],
    ) -> float:
        protocol_l = protocol.lower()
        mood = str(current_state.get("mood", "")).lower()
        stress = float(state.get("stress_level", 0.5))
        energy = float(state.get("energy_level", 0.5))
        focus = float(state.get("focus_level", 0.5))

        score = 0.0
        if any(term in goal for term in ("relax", "calm", "sleep")) and any(
            term in protocol_l for term in ("relax", "theta", "sleep", "meditation")
        ):
            score += 0.28
            if "relax" in goal and "relax" in protocol_l:
                score += 0.04
            if "sleep" in goal and "sleep" in protocol_l:
                score += 0.04
        if any(term in goal for term in ("focus", "clarity", "work")) and any(
            term in protocol_l for term in ("focus", "gamma", "beta")
        ):
            score += 0.28
            if "focus" in protocol_l:
                score += 0.04
        if any(term in goal for term in ("energ", "motivation", "activation")) and any(
            term in protocol_l for term in ("gamma", "focus", "beta", "energy")
        ):
            score += 0.24
            if any(term in protocol_l for term in ("energy", "gamma")):
                score += 0.03

        if mood in {"stressed", "anxious"} and any(
            term in protocol_l for term in ("relax", "theta", "meditation")
        ):
            score += 0.22
        if mood in {"fatigued", "depressed"} and any(
            term in protocol_l for term in ("gamma", "focus", "beta")
        ):
            score += 0.18

        if stress > 0.7 and any(term in protocol_l for term in ("relax", "theta", "sleep")):
            score += 0.18
        if energy < 0.35 and any(term in protocol_l for term in ("focus", "gamma", "beta")):
            score += 0.15
        if focus < 0.4 and "focus" in protocol_l:
            score += 0.12
        return score

    def _carrier_for_protocol(self, protocol: str, current_state: dict[str, Any]) -> float:
        protocol_l = protocol.lower()
        if "gamma" in protocol_l:
            return 220.0
        if "focus" in protocol_l:
            return 180.0
        if any(term in protocol_l for term in ("theta", "meditation", "relax")):
            return 136.1
        mood = str(current_state.get("mood", "neutral"))
        return {
            "stressed": 136.1,
            "anxious": 132.0,
            "fatigued": 196.0,
        }.get(mood, 160.0)

    def _beat_for_protocol(self, protocol: str, goal: str, state: dict[str, Any]) -> float:
        protocol_l = protocol.lower()
        if "gamma" in protocol_l:
            return 40.0
        if "focus" in protocol_l:
            return 14.0
        if "theta" in protocol_l or "meditation" in protocol_l:
            return 6.0
        if "sleep" in protocol_l:
            return 2.5
        if "relax" in protocol_l or "calm" in goal:
            return 8.0
        if float(state.get("stress_level", 0.5)) > 0.7:
            return 7.0
        return 10.0

    def _reasoning(
        self,
        protocol: str,
        goal: str,
        current_state: dict[str, Any],
        state: dict[str, Any],
    ) -> str:
        mood = str(current_state.get("mood", "neutral"))
        stress = float(state.get("stress_level", 0.5))
        if any(term in goal for term in ("relax", "calm")):
            return f"Goal favours down-regulation and {protocol} scored highest for calm induction."
        if any(term in goal for term in ("focus", "work")):
            return (
                f"Goal favours cognitive activation and {protocol} best matches "
                "the requested focus state."
            )
        if mood in {"stressed", "anxious"} or stress > 0.7:
            return (
                f"Current state indicates elevated stress, so {protocol} ranks "
                "highest for stabilisation."
            )
        return f"{protocol} best fits the stored twin state and current context."


_service: AIVoiceCompatService | None = None


def get_ai_voice_compat_service() -> AIVoiceCompatService:
    global _service
    if _service is None:
        _service = AIVoiceCompatService()
    return _service
