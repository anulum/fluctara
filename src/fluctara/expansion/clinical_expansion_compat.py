# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Expansion Compatibility
"""Standalone-compatible Phase 40 clinical expansion service."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import numpy as np
import numpy.typing as npt

from fluctara.audio.synthesizer import stereo_to_wav_bytes

try:
    from fluctara_engine import RustBiquadFilter, RustNoiseGenerator

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


class PainType(StrEnum):
    CHRONIC_GENERAL = "chronic_general"
    NEUROPATHIC = "neuropathic"
    INFLAMMATORY = "inflammatory"
    FIBROMYALGIA = "fibromyalgia"
    MIGRAINE = "migraine"
    ACUTE = "acute"
    PHANTOM = "phantom"
    CANCER = "cancer"


class PsychedelicSubstance(StrEnum):
    PSILOCYBIN = "psilocybin"
    MDMA = "mdma"
    LSD = "lsd"
    KETAMINE = "ketamine"
    AYAHUASCA = "ayahuasca"
    DMT = "dmt"


class AddictionType(StrEnum):
    ALCOHOL = "alcohol"
    OPIOIDS = "opioids"
    STIMULANTS = "stimulants"
    NICOTINE = "nicotine"
    CANNABIS = "cannabis"
    BEHAVIORAL = "behavioral"


@dataclass(frozen=True)
class PainProfile:
    pain_type: PainType
    intensity: float
    location: str
    chronicity_months: int
    triggers: list[str] = field(default_factory=list)
    relievers: list[str] = field(default_factory=list)
    medication: str | None = None


@dataclass(frozen=True)
class PsychedelicSession:
    substance: PsychedelicSubstance
    dose_level: str
    duration_hours: float
    setting: str
    therapist_present: bool
    intention: str


_PAIN_PROTOCOLS: dict[PainType, dict[str, Any]] = {
    PainType.CHRONIC_GENERAL: {
        "primary_freq": 10.0,
        "secondary_freq": 4.0,
        "modulation": "alternating",
        "duration_minutes": 30,
    },
    PainType.NEUROPATHIC: {
        "primary_freq": 40.0,
        "secondary_freq": 10.0,
        "modulation": "pulsed",
        "duration_minutes": 20,
    },
    PainType.INFLAMMATORY: {
        "primary_freq": 7.83,
        "secondary_freq": 10.5,
        "modulation": "continuous",
        "duration_minutes": 25,
    },
    PainType.FIBROMYALGIA: {
        "primary_freq": 10.0,
        "secondary_freq": 2.0,
        "modulation": "wave",
        "duration_minutes": 40,
    },
    PainType.MIGRAINE: {
        "primary_freq": 10.0,
        "secondary_freq": 0.5,
        "modulation": "gentle",
        "duration_minutes": 30,
    },
    PainType.ACUTE: {
        "primary_freq": 12.0,
        "secondary_freq": 8.0,
        "modulation": "continuous",
        "duration_minutes": 20,
    },
    PainType.PHANTOM: {
        "primary_freq": 40.0,
        "secondary_freq": 12.0,
        "modulation": "bilateral",
        "duration_minutes": 25,
    },
    PainType.CANCER: {
        "primary_freq": 8.0,
        "secondary_freq": 4.0,
        "modulation": "wave",
        "duration_minutes": 30,
    },
}

_SOLFEGGIO_HEALING = {
    "liberation": 396.0,
    "change": 417.0,
    "transformation": 528.0,
    "connection": 639.0,
    "expression": 741.0,
    "intuition": 852.0,
    "completion": 963.0,
}

_PSYCHEDELIC_PROFILES: dict[PsychedelicSubstance, dict[str, Any]] = {
    PsychedelicSubstance.PSILOCYBIN: {
        "peak_onset_minutes": 60,
        "peak_duration_minutes": 90,
        "total_duration_hours": 5,
        "music_style": "orchestral_ambient",
        "avoid_lyrics": True,
        "frequency_ceiling": 800.0,
    },
    PsychedelicSubstance.MDMA: {
        "peak_onset_minutes": 45,
        "peak_duration_minutes": 120,
        "total_duration_hours": 6,
        "music_style": "warm_electronic",
        "avoid_lyrics": False,
        "frequency_ceiling": 900.0,
    },
    PsychedelicSubstance.KETAMINE: {
        "peak_onset_minutes": 10,
        "peak_duration_minutes": 45,
        "total_duration_hours": 1.5,
        "music_style": "deep_ambient",
        "avoid_lyrics": True,
        "frequency_ceiling": 650.0,
    },
    PsychedelicSubstance.LSD: {
        "peak_onset_minutes": 90,
        "peak_duration_minutes": 180,
        "total_duration_hours": 10,
        "music_style": "progressive_ambient",
        "avoid_lyrics": True,
        "frequency_ceiling": 1000.0,
    },
    PsychedelicSubstance.AYAHUASCA: {
        "peak_onset_minutes": 45,
        "peak_duration_minutes": 120,
        "total_duration_hours": 5,
        "music_style": "ceremonial_icaros",
        "avoid_lyrics": False,
        "frequency_ceiling": 800.0,
    },
    PsychedelicSubstance.DMT: {
        "peak_onset_minutes": 2,
        "peak_duration_minutes": 12,
        "total_duration_hours": 0.5,
        "music_style": "hyper_ambient",
        "avoid_lyrics": True,
        "frequency_ceiling": 1200.0,
    },
}

_ADDICTION_PROTOCOLS: dict[AddictionType, dict[str, Any]] = {
    AddictionType.ALCOHOL: {
        "craving_freq": 10.0,
        "neuroplasticity_freq": 40.0,
    },
    AddictionType.OPIOIDS: {
        "craving_freq": 4.0,
        "neuroplasticity_freq": 40.0,
    },
    AddictionType.STIMULANTS: {
        "craving_freq": 10.0,
        "neuroplasticity_freq": 12.0,
    },
    AddictionType.NICOTINE: {
        "craving_freq": 10.0,
        "neuroplasticity_freq": 14.0,
    },
    AddictionType.CANNABIS: {
        "craving_freq": 8.0,
        "neuroplasticity_freq": 12.0,
    },
    AddictionType.BEHAVIORAL: {
        "craving_freq": 9.0,
        "neuroplasticity_freq": 10.0,
    },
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


def _normalise_stereo(
    left: npt.NDArray[np.floating[Any]],
    right: npt.NDArray[np.floating[Any]],
    peak: float = 0.85,
) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
    max_abs = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)
    scale = peak / max_abs
    return (left * scale).astype(np.float32), (right * scale).astype(np.float32)


def _pink_noise(n_samples: int, seed: int) -> npt.NDArray[np.floating[Any]]:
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
    scale = max(float(np.max(np.abs(pink))), 1e-6)
    return pink / scale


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


class ClinicalExpansionCompatService:
    def __init__(self, sample_rate: int = 2_000) -> None:
        self._sample_rate = sample_rate
        self._session_phases = {
            "onset": 0.15,
            "ascent": 0.15,
            "peak": 0.30,
            "plateau": 0.20,
            "descent": 0.15,
            "integration": 0.05,
        }

    def get_status(self) -> dict[str, Any]:
        return {
            "phase": 40,
            "name": "Clinical Expansion",
            "version": "1.0.0",
            "components": {
                "pain_management": True,
                "psychedelic_therapy": True,
                "addiction_recovery": True,
                "ptsd_support": True,
                "autism_sensory": True,
                "parkinson_gait": True,
            },
            "clinical_types": [
                "pain_management",
                "endorphin_release",
                "psychedelic_session",
                "psychedelic_integration",
                "craving_reduction",
                "neuroplasticity",
                "vagal_toning",
                "grounding",
                "sensory_regulation",
                "social_anxiety_support",
                "gait_entrainment",
                "adaptive_gait",
            ],
            "pain_types": [item.value for item in PainType],
            "psychedelic_substances": [item.value for item in PsychedelicSubstance],
            "addiction_types": [item.value for item in AddictionType],
        }

    def generate_pain_management_wav(
        self,
        duration_minutes: float,
        pain_type: str,
        intensity: float,
        location: str,
    ) -> bytes:
        profile = PainProfile(
            pain_type=PainType(pain_type),
            intensity=float(intensity),
            location=location,
            chronicity_months=6,
        )
        left, right = self._generate_gate_control_audio(profile, duration_minutes)
        return stereo_to_wav_bytes(left, right, self._sample_rate, 16)

    def generate_endorphin_release_wav(self, duration_minutes: float = 20) -> bytes:
        left, right = self._generate_endorphin_release_audio(duration_minutes)
        return stereo_to_wav_bytes(left, right, self._sample_rate, 16)

    def generate_psychedelic_session_wav(
        self,
        substance: str,
        dose_level: str,
        duration_hours: float,
        setting: str,
    ) -> bytes:
        session = PsychedelicSession(
            substance=PsychedelicSubstance(substance),
            dose_level=dose_level,
            duration_hours=duration_hours,
            setting=setting,
            therapist_present=True,
            intention="therapeutic",
        )
        left, right = self._generate_session_soundscape(session)
        return stereo_to_wav_bytes(left, right, self._sample_rate, 16)

    def generate_psychedelic_integration_wav(self, duration_minutes: float = 30) -> bytes:
        left, right = self._generate_integration_audio(duration_minutes)
        return stereo_to_wav_bytes(left, right, self._sample_rate, 16)

    def generate_addiction_support_wav(
        self,
        duration_minutes: float,
        addiction_type: str,
        protocol: str,
    ) -> bytes:
        addiction = AddictionType(addiction_type)
        if protocol == "craving_reduction":
            left, right = self._generate_craving_reduction_audio(addiction, duration_minutes)
        else:
            left, right = self._generate_neuroplasticity_audio(duration_minutes)
        return stereo_to_wav_bytes(left, right, self._sample_rate, 16)

    def generate_ptsd_support_wav(
        self,
        duration_minutes: float,
        protocol: str,
        intensity: str,
    ) -> bytes:
        if protocol == "vagal_toning":
            left, right = self._generate_vagal_toning_audio(duration_minutes, intensity)
        else:
            left, right = self._generate_grounding_audio(duration_minutes)
        return stereo_to_wav_bytes(left, right, self._sample_rate, 16)

    def generate_autism_sensory_wav(
        self,
        state: str = "overstimulated",
        duration_minutes: float = 15,
    ) -> bytes:
        left, right = self._generate_sensory_regulation_audio(state, duration_minutes)
        return stereo_to_wav_bytes(left, right, self._sample_rate, 16)

    def generate_parkinson_gait_wav(
        self,
        duration_minutes: float,
        target_cadence: int,
        cue_type: str,
        adaptive: bool,
        starting_cadence: int,
    ) -> bytes:
        if adaptive:
            left, right = self._generate_adaptive_gait_audio(
                starting_cadence,
                target_cadence,
                duration_minutes,
            )
        else:
            left, right = self._generate_gait_entrainment_audio(
                target_cadence,
                duration_minutes,
                cue_type,
            )
        return stereo_to_wav_bytes(left, right, self._sample_rate, 16)

    def generate_clinical_session_wav(
        self,
        clinical_type: str,
        params: dict[str, Any],
    ) -> bytes:
        if clinical_type == "pain_management":
            return self.generate_pain_management_wav(
                duration_minutes=float(params.get("duration_minutes", 30)),
                pain_type=str(params.get("pain_type", "chronic_general")),
                intensity=float(params.get("intensity", 5)),
                location=str(params.get("location", "general")),
            )
        if clinical_type == "endorphin_release":
            return self.generate_endorphin_release_wav(float(params.get("duration_minutes", 20)))
        if clinical_type == "psychedelic_session":
            return self.generate_psychedelic_session_wav(
                substance=str(params.get("substance", "psilocybin")),
                dose_level=str(params.get("dose_level", "moderate")),
                duration_hours=float(params.get("duration_hours", 5)),
                setting=str(params.get("setting", "clinic")),
            )
        if clinical_type == "psychedelic_integration":
            return self.generate_psychedelic_integration_wav(
                float(params.get("duration_minutes", 30))
            )
        if clinical_type == "craving_reduction":
            return self.generate_addiction_support_wav(
                duration_minutes=float(params.get("duration_minutes", 15)),
                addiction_type=str(params.get("addiction_type", "alcohol")),
                protocol="craving_reduction",
            )
        if clinical_type == "neuroplasticity":
            return self.generate_addiction_support_wav(
                duration_minutes=float(params.get("duration_minutes", 20)),
                addiction_type=str(params.get("addiction_type", "alcohol")),
                protocol="neuroplasticity",
            )
        if clinical_type == "vagal_toning":
            return self.generate_ptsd_support_wav(
                duration_minutes=float(params.get("duration_minutes", 30)),
                protocol="vagal_toning",
                intensity=str(params.get("intensity", "gentle")),
            )
        if clinical_type == "grounding":
            return self.generate_ptsd_support_wav(
                duration_minutes=float(params.get("duration_minutes", 10)),
                protocol="grounding",
                intensity="gentle",
            )
        if clinical_type == "sensory_regulation":
            return self.generate_autism_sensory_wav(
                state=str(params.get("state", "overstimulated")),
                duration_minutes=float(params.get("duration_minutes", 15)),
            )
        if clinical_type == "social_anxiety_support":
            left, right = self._generate_social_anxiety_support(
                float(params.get("duration_minutes", 10))
            )
            return stereo_to_wav_bytes(left, right, self._sample_rate, 16)
        if clinical_type == "gait_entrainment":
            return self.generate_parkinson_gait_wav(
                duration_minutes=float(params.get("duration_minutes", 20)),
                target_cadence=int(params.get("cadence", params.get("target_cadence", 100))),
                cue_type=str(params.get("cue_type", "metronome")),
                adaptive=False,
                starting_cadence=int(params.get("starting_cadence", 80)),
            )
        if clinical_type == "adaptive_gait":
            return self.generate_parkinson_gait_wav(
                duration_minutes=float(params.get("duration_minutes", 15)),
                target_cadence=int(params.get("target_cadence", 100)),
                cue_type=str(params.get("cue_type", "metronome")),
                adaptive=True,
                starting_cadence=int(params.get("starting_cadence", 80)),
            )
        raise ValueError(f"Unknown clinical type: {clinical_type}")

    def _generate_gate_control_audio(
        self,
        pain_profile: PainProfile,
        duration_minutes: float,
    ) -> tuple[npt.NDArray[np.floating[Any]], npt.NDArray[np.floating[Any]]]:
        protocol = _PAIN_PROTOCOLS[pain_profile.pain_type]
        duration_seconds = duration_minutes * 60.0
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        t = np.arange(n_samples, dtype=np.float32) / self._sample_rate
        base_freq = _SOLFEGGIO_HEALING["transformation"]
        primary = float(protocol["primary_freq"])
        secondary = float(protocol["secondary_freq"])
        volume = 0.4 - (pain_profile.intensity / 30.0)
        volume = max(0.07, volume)

        if protocol["modulation"] == "alternating":
            cycle_n = max(1, int(2 * 60 * self._sample_rate))
            modulation: npt.NDArray[np.floating[Any]] = np.empty(n_samples, dtype=np.float32)
            for start in range(0, n_samples, cycle_n * 2):
                first = min(start + cycle_n, n_samples)
                second = min(start + cycle_n * 2, n_samples)
                modulation[start:first] = primary
                modulation[first:second] = secondary
        elif protocol["modulation"] == "pulsed":
            pulse = (np.sin(2 * np.pi * 0.5 * t) + 1.0) / 2.0
            modulation = (primary * pulse + secondary * (1.0 - pulse)).astype(np.float32)
        elif protocol["modulation"] == "wave":
            wave = (np.sin(2 * np.pi * t / 60.0) + 1.0) / 2.0
            modulation = (primary * wave + secondary * (1.0 - wave)).astype(np.float32)
        elif protocol["modulation"] == "gentle":
            modulation = np.full(n_samples, primary, dtype=np.float32)
        elif protocol["modulation"] == "bilateral":
            modulation = np.full(n_samples, primary, dtype=np.float32)
            right_mod = np.full(n_samples, secondary, dtype=np.float32)
        else:
            modulation = np.full(n_samples, primary, dtype=np.float32)

        left: npt.NDArray[np.floating[Any]] = np.sin(2 * np.pi * base_freq * t) * volume
        right: npt.NDArray[np.floating[Any]]
        if protocol["modulation"] == "bilateral":
            right = np.sin(2 * np.pi * (base_freq + right_mod) * t) * volume
        else:
            right = np.sin(2 * np.pi * (base_freq + modulation) * t) * volume

        for harm in (396.0, 528.0, 639.0):
            harmonic = np.sin(2 * np.pi * harm * t) * 0.05
            left += harmonic
            right += harmonic

        fade_seconds = min(max(pain_profile.intensity * 5.0, 1.0), 30.0)
        fade = _fade(n_samples, self._sample_rate, fade_seconds)
        left, right = _normalise_stereo(left * fade, right * fade, peak=0.32)
        return left, right

    def _generate_endorphin_release_audio(
        self,
        duration_minutes: float,
    ) -> tuple[npt.NDArray[np.floating[Any]], npt.NDArray[np.floating[Any]]]:
        duration_seconds = duration_minutes * 60.0
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        t = np.arange(n_samples, dtype=np.float32) / self._sample_rate
        volume = np.linspace(0.3, 0.4, n_samples, dtype=np.float32)
        sub_bass = np.sin(2 * np.pi * 40.0 * t) * 0.1
        healing = np.sin(2 * np.pi * 528.0 * t) * 0.1
        left: npt.NDArray[np.floating[Any]] = (
            np.sin(2 * np.pi * 200.0 * t) * volume + sub_bass + healing
        )
        right: npt.NDArray[np.floating[Any]] = (
            np.sin(2 * np.pi * 204.5 * t) * volume + sub_bass + healing
        )
        fade = _fade(n_samples, self._sample_rate, min(3.0, duration_seconds / 8.0))
        left, right = _normalise_stereo(left * fade, right * fade, peak=0.32)
        return left, right

    def _generate_session_soundscape(
        self,
        session: PsychedelicSession,
    ) -> tuple[npt.NDArray[np.floating[Any]], npt.NDArray[np.floating[Any]]]:
        duration_seconds = session.duration_hours * 3600.0
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        t = np.arange(n_samples, dtype=np.float32) / self._sample_rate
        left: npt.NDArray[np.floating[Any]] = np.zeros(n_samples, dtype=np.float32)
        right: npt.NDArray[np.floating[Any]] = np.zeros(n_samples, dtype=np.float32)
        current = 0

        for phase_name, portion in self._session_phases.items():
            phase_n = int(n_samples * portion)
            if phase_name == "integration":
                phase_n = n_samples - current
            phase_n = max(1, min(phase_n, n_samples - current))
            phase_t = t[current : current + phase_n]
            phase_left, phase_right = self._generate_phase_audio(
                phase_name,
                phase_t,
                current,
                session.substance,
            )
            left[current : current + phase_n] = phase_left
            right[current : current + phase_n] = phase_right
            current += phase_n
            if current >= n_samples:
                break

        profile = _PSYCHEDELIC_PROFILES[session.substance]
        left = _lowpass(left, float(profile["frequency_ceiling"]), self._sample_rate)
        right = _lowpass(right, float(profile["frequency_ceiling"]), self._sample_rate)
        fade = _fade(n_samples, self._sample_rate, min(10.0, duration_seconds / 20.0))
        left, right = _normalise_stereo(left * fade, right * fade, peak=0.30)
        return left, right

    def _generate_phase_audio(
        self,
        phase: str,
        t: npt.NDArray[np.floating[Any]],
        sample_offset: int,
        substance: PsychedelicSubstance,
    ) -> tuple[npt.NDArray[np.floating[Any]], npt.NDArray[np.floating[Any]]]:
        n = len(t)
        profile = _PSYCHEDELIC_PROFILES[substance]
        base: npt.NDArray[np.floating[Any]]
        left: npt.NDArray[np.floating[Any]]
        right: npt.NDArray[np.floating[Any]]

        if phase == "onset":
            volume = np.linspace(0.0, 0.2, n, dtype=np.float32)
            base = (np.sin(2 * np.pi * 200.0 * t) * volume).astype(np.float32)
            heartbeat = ((np.sin(2 * np.pi * 1.0 * t) ** 2) * 0.1).astype(np.float32)
            left = (base + heartbeat).astype(np.float32)
            right = (base + heartbeat).astype(np.float32)
        elif phase == "ascent":
            freq = np.linspace(200.0, 300.0, n, dtype=np.float32)
            phase_acc = 2 * np.pi * np.cumsum(freq, dtype=np.float64) / self._sample_rate
            volume = np.linspace(0.2, 0.35, n, dtype=np.float32)
            base = (np.sin(phase_acc).astype(np.float32) * volume).astype(np.float32)
            shimmer = (np.sin(2 * np.pi * 0.5 * t) * np.sin(2 * np.pi * 180.0 * t) * 0.05).astype(
                np.float32
            )
            left = (base + shimmer).astype(np.float32)
            right = (base - shimmer).astype(np.float32)
        elif phase == "peak":
            base = (np.sin(2 * np.pi * 300.0 * t) * 0.4).astype(np.float32)
            harmonics = np.zeros(n, dtype=np.float32)
            for idx, multiple in enumerate((1.5, 2.0, 2.5, 3.0), start=1):
                hcontrib = np.sin(2 * np.pi * 300.0 * multiple * t) * (0.1 / idx)
                harmonics += hcontrib.astype(np.float32)
            pan = np.sin(2 * np.pi * 0.05 * t)
            left = ((base + harmonics) * (0.5 + 0.3 * pan)).astype(np.float32)
            right = ((base + harmonics) * (0.5 - 0.3 * pan)).astype(np.float32)
        elif phase == "plateau":
            base = np.sin(2 * np.pi * 280.0 * t).astype(np.float32)
            volume = np.linspace(0.4, 0.35, n, dtype=np.float32)
            undulation = (np.sin(2 * np.pi * 0.1 * t) * 0.1).astype(np.float32)
            left = (base * volume * (1.0 + undulation)).astype(np.float32)
            right = (base * volume * (1.0 - undulation)).astype(np.float32)
        elif phase == "descent":
            freq = np.linspace(280.0, 200.0, n, dtype=np.float32)
            phase_acc = 2 * np.pi * np.cumsum(freq, dtype=np.float64) / self._sample_rate
            volume = np.linspace(0.35, 0.2, n, dtype=np.float32)
            left = (np.sin(phase_acc).astype(np.float32) * volume).astype(np.float32)
            right = left.copy()
        else:
            base = np.sin(2 * np.pi * 136.1 * t).astype(np.float32)
            schumann = (np.sin(2 * np.pi * 7.83 * t) * 0.05).astype(np.float32)
            volume = np.linspace(0.2, 0.1, n, dtype=np.float32)
            left = ((base + schumann) * volume).astype(np.float32)
            right = left.copy()

        if profile["music_style"] == "warm_electronic":
            warmth = np.sin(2 * np.pi * 90.0 * t) * 0.03
            left += warmth
            right += warmth
        elif profile["music_style"] == "ceremonial_icaros":
            drone = np.sin(2 * np.pi * 64.0 * t) * 0.04
            left += drone
            right += drone
        elif profile["music_style"] == "hyper_ambient":
            phase_shift = sample_offset / max(self._sample_rate, 1)
            shimmer = (np.sin(2 * np.pi * 220.0 * t + phase_shift) * 0.02).astype(np.float32)
            left += shimmer
            right -= shimmer

        return left.astype(np.float32), right.astype(np.float32)

    def _generate_integration_audio(
        self,
        duration_minutes: float,
    ) -> tuple[npt.NDArray[np.floating[Any]], npt.NDArray[np.floating[Any]]]:
        duration_seconds = duration_minutes * 60.0
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        t = np.arange(n_samples, dtype=np.float32) / self._sample_rate
        base = np.sin(2 * np.pi * 136.1 * t)
        schumann = np.sin(2 * np.pi * 7.83 * t) * 0.2
        volume = np.linspace(0.3, 0.2, n_samples, dtype=np.float32) * 0.4
        left = (base + schumann) * volume
        right = (np.sin(2 * np.pi * (136.1 + 10.0) * t) + schumann) * volume
        fade = _fade(n_samples, self._sample_rate, min(3.0, duration_seconds / 8.0))
        left, right = _normalise_stereo(left * fade, right * fade, peak=0.28)
        return left, right

    def _generate_craving_reduction_audio(
        self,
        addiction_type: AddictionType,
        duration_minutes: float,
    ) -> tuple[npt.NDArray[np.floating[Any]], npt.NDArray[np.floating[Any]]]:
        duration_seconds = duration_minutes * 60.0
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        t = np.arange(n_samples, dtype=np.float32) / self._sample_rate
        protocol = _ADDICTION_PROTOCOLS[addiction_type]
        movement = np.sin(2 * np.pi * 0.1 * t)
        base = np.sin(2 * np.pi * 200.0 * t)
        left: npt.NDArray[np.floating[Any]] = base * (0.5 + 0.2 * movement) * 0.3
        right: npt.NDArray[np.floating[Any]] = np.sin(
            2 * np.pi * (200.0 + protocol["craving_freq"]) * t
        )
        right *= (0.5 - 0.2 * movement) * 0.3
        pink = (
            _pink_noise(
                n_samples,
                _seed("craving", addiction_type.value, duration_minutes),
            )
            * 0.1
        )
        left += pink
        right += pink
        fade = _fade(n_samples, self._sample_rate, min(2.0, duration_seconds / 10.0))
        left, right = _normalise_stereo(left * fade, right * fade, peak=0.30)
        return left, right

    def _generate_neuroplasticity_audio(
        self,
        duration_minutes: float,
    ) -> tuple[npt.NDArray[np.floating[Any]], npt.NDArray[np.floating[Any]]]:
        duration_seconds = duration_minutes * 60.0
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        t = np.arange(n_samples, dtype=np.float32) / self._sample_rate
        pulse = (np.sin(2 * np.pi * 1.0 * t) + 1.0) / 2.0
        left: npt.NDArray[np.floating[Any]] = (
            np.sin(2 * np.pi * 300.0 * t) * 0.3 * (0.5 + 0.5 * pulse)
        )
        right: npt.NDArray[np.floating[Any]] = (
            np.sin(2 * np.pi * 340.0 * t) * 0.3 * (0.5 + 0.5 * pulse)
        )
        fade = _fade(n_samples, self._sample_rate, min(2.0, duration_seconds / 10.0))
        left, right = _normalise_stereo(left * fade, right * fade, peak=0.30)
        return left, right

    def _generate_vagal_toning_audio(
        self,
        duration_minutes: float,
        intensity: str,
    ) -> tuple[npt.NDArray[np.floating[Any]], npt.NDArray[np.floating[Any]]]:
        duration_seconds = duration_minutes * 60.0
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        t = np.arange(n_samples, dtype=np.float32) / self._sample_rate
        volume = 0.2 if intensity == "gentle" else 0.3
        prosody = np.sin(2 * np.pi * 0.3 * t)
        freq_mod = 250.0 + 50.0 * prosody
        phase = 2 * np.pi * np.cumsum(freq_mod, dtype=np.float64) / self._sample_rate
        carrier = np.sin(phase).astype(np.float32) * volume
        harmonic1 = np.sin(2 * np.pi * 500.0 * t) * 0.1
        harmonic2 = np.sin(2 * np.pi * 900.0 * t) * 0.05
        audio = carrier + harmonic1 + harmonic2
        bilateral = (np.sin(2 * np.pi * 1.0 * t) + 1.0) / 2.0
        left: npt.NDArray[np.floating[Any]] = audio * bilateral
        right: npt.NDArray[np.floating[Any]] = audio * (1.0 - bilateral)
        fade = _fade(n_samples, self._sample_rate, min(3.0, duration_seconds / 10.0))
        left, right = _normalise_stereo(left * fade, right * fade, peak=0.28)
        return left, right

    def _generate_grounding_audio(
        self,
        duration_minutes: float,
    ) -> tuple[npt.NDArray[np.floating[Any]], npt.NDArray[np.floating[Any]]]:
        duration_seconds = duration_minutes * 60.0
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        t = np.arange(n_samples, dtype=np.float32) / self._sample_rate
        audio = (
            np.sin(2 * np.pi * 100.0 * t) * 0.25
            + np.sin(2 * np.pi * 7.83 * t) * 0.15
            + (np.sin(2 * np.pi * 1.0 * t) ** 4) * 0.2
        )
        fade = _fade(n_samples, self._sample_rate, min(2.0, duration_seconds / 10.0))
        left, right = _normalise_stereo(audio * fade, audio * fade, peak=0.28)
        return left, right

    def _generate_sensory_regulation_audio(
        self,
        state: str,
        duration_minutes: float,
    ) -> tuple[npt.NDArray[np.floating[Any]], npt.NDArray[np.floating[Any]]]:
        duration_seconds = duration_minutes * 60.0
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        t = np.arange(n_samples, dtype=np.float32) / self._sample_rate
        audio: npt.NDArray[np.floating[Any]]
        if state == "overstimulated":
            audio = (np.sin(2 * np.pi * 150.0 * t) * 0.15).astype(np.float32)
            envelope = ((np.sin(2 * np.pi * 0.05 * t) + 1.0) / 2.0 * 0.5 + 0.5).astype(np.float32)
            audio = (audio * envelope).astype(np.float32)
        elif state == "understimulated":
            rhythm = (np.sin(2 * np.pi * 2.0 * t) > 0).astype(np.float32)
            audio = (np.sin(2 * np.pi * 250.0 * t) * rhythm * 0.25).astype(np.float32)
        else:
            audio = (np.sin(2 * np.pi * 200.0 * t) * 0.2).astype(np.float32)
        fade = _fade(n_samples, self._sample_rate, min(2.0, duration_seconds / 10.0))
        left, right = _normalise_stereo(audio * fade, audio * fade, peak=0.25)
        return left, right

    def _generate_social_anxiety_support(
        self,
        duration_minutes: float,
    ) -> tuple[npt.NDArray[np.floating[Any]], npt.NDArray[np.floating[Any]]]:
        duration_seconds = duration_minutes * 60.0
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        t = np.arange(n_samples, dtype=np.float32) / self._sample_rate
        left: npt.NDArray[np.floating[Any]] = np.sin(2 * np.pi * 200.0 * t) * 0.2
        right: npt.NDArray[np.floating[Any]] = np.sin(2 * np.pi * 210.0 * t) * 0.2
        fade = _fade(n_samples, self._sample_rate, min(2.0, duration_seconds / 10.0))
        left, right = _normalise_stereo(left * fade, right * fade, peak=0.25)
        return left, right

    def _generate_gait_entrainment_audio(
        self,
        target_cadence: int,
        duration_minutes: float,
        cue_type: str,
    ) -> tuple[npt.NDArray[np.floating[Any]], npt.NDArray[np.floating[Any]]]:
        duration_seconds = duration_minutes * 60.0
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        beat_interval = 60.0 / max(target_cadence, 1)
        beat_n = max(1, int(beat_interval * self._sample_rate))
        cue_n = max(1, int(0.05 * self._sample_rate))
        cue_t = np.arange(cue_n, dtype=np.float32) / self._sample_rate

        if cue_type == "metronome":
            cue = np.sin(2 * np.pi * 600.0 * cue_t) * np.exp(-np.linspace(0.0, 5.0, cue_n))
        elif cue_type == "drum":
            cue = (
                np.sin(2 * np.pi * 90.0 * cue_t) + np.sin(2 * np.pi * 180.0 * cue_t) * 0.5
            ) * np.exp(-np.linspace(0.0, 3.0, cue_n))
        else:
            cue = np.sin(2 * np.pi * 440.0 * cue_t) * np.linspace(1.0, 0.0, cue_n)

        audio = np.zeros(n_samples, dtype=np.float32)
        for start in range(0, max(1, n_samples - cue_n), beat_n):
            stop = min(start + cue_n, n_samples)
            audio[start:stop] += cue[: stop - start]

        fade = _fade(n_samples, self._sample_rate, min(1.0, duration_seconds / 20.0))
        left, right = _normalise_stereo(audio * fade, audio * fade, peak=0.50)
        return left, right

    def _generate_adaptive_gait_audio(
        self,
        starting_cadence: int,
        target_cadence: int,
        duration_minutes: float,
    ) -> tuple[npt.NDArray[np.floating[Any]], npt.NDArray[np.floating[Any]]]:
        duration_seconds = duration_minutes * 60.0
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        cadence = np.linspace(float(starting_cadence), float(target_cadence), n_samples)
        cue_n = max(1, int(0.05 * self._sample_rate))
        cue_t = np.arange(cue_n, dtype=np.float32) / self._sample_rate
        cue = np.sin(2 * np.pi * 500.0 * cue_t) * np.exp(-np.linspace(0.0, 5.0, cue_n))
        audio = np.zeros(n_samples, dtype=np.float32)
        pos = 0
        while pos < n_samples - cue_n:
            audio[pos : pos + cue_n] += cue
            interval = int(60.0 / max(cadence[pos], 1.0) * self._sample_rate)
            pos += max(1, interval)

        fade = _fade(n_samples, self._sample_rate, min(1.0, duration_seconds / 20.0))
        left, right = _normalise_stereo(audio * fade, audio * fade, peak=0.50)
        return left, right


_service: ClinicalExpansionCompatService | None = None


def get_clinical_expansion_compat_service() -> ClinicalExpansionCompatService:
    global _service
    if _service is None:
        _service = ClinicalExpansionCompatService()
    return _service
