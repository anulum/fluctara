# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced Sleep Compatibility
"""Standalone-compatible Phase 39 advanced sleep service."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import numpy as np
import numpy.typing as npt

from fluctara.audio.synthesizer import stereo_to_wav_bytes

try:
    from fluctara_engine import RustNoiseGenerator

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


class SleepStage(StrEnum):
    WAKE = "wake"
    N1 = "n1"
    N2 = "n2"
    N3 = "n3"
    REM = "rem"


class Chronotype(StrEnum):
    LION = "lion"
    BEAR = "bear"
    WOLF = "wolf"
    DOLPHIN = "dolphin"


class PolyphasicSchedule(StrEnum):
    MONOPHASIC = "monophasic"
    BIPHASIC = "biphasic"
    EVERYMAN = "everyman"
    UBERMAN = "uberman"
    DYMAXION = "dymaxion"
    DUAL_CORE = "dual_core"


@dataclass(frozen=True)
class CircadianProfile:
    chronotype: Chronotype
    ideal_wake_time: str
    ideal_sleep_time: str
    melatonin_onset: str
    cortisol_peak: str
    temperature_nadir: str
    alertness_peaks: list[str] = field(default_factory=list)
    alertness_dips: list[str] = field(default_factory=list)


_STAGE_AUDIO_PARAMS: dict[SleepStage, dict[str, Any]] = {
    SleepStage.WAKE: {
        "base_freq": 200.0,
        "binaural_target": 10.0,
        "volume": 0.40,
        "noise_color": "pink",
    },
    SleepStage.N1: {
        "base_freq": 180.0,
        "binaural_target": 6.0,
        "volume": 0.30,
        "noise_color": "pink",
    },
    SleepStage.N2: {
        "base_freq": 150.0,
        "binaural_target": 4.0,
        "volume": 0.25,
        "noise_color": "brown",
    },
    SleepStage.N3: {
        "base_freq": 100.0,
        "binaural_target": 2.0,
        "volume": 0.20,
        "noise_color": "brown",
    },
    SleepStage.REM: {
        "base_freq": 160.0,
        "binaural_target": 8.0,
        "volume": 0.15,
        "noise_color": "pink",
    },
}


def _now() -> datetime:
    return datetime.now(UTC)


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


def _mono_to_stereo(
    signal: npt.NDArray[np.floating[Any]], delay_samples: int = 0
) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
    if delay_samples <= 0:
        return signal.astype(np.float32), signal.astype(np.float32)
    delayed = np.roll(signal, delay_samples).astype(np.float32)
    return signal.astype(np.float32), delayed


def _noise(colour: str, n_samples: int, seed: int) -> npt.NDArray[np.floating[Any]]:
    if _HAS_RUST and colour in ("white", "pink", "brown", "blue", "violet"):
        ng = RustNoiseGenerator(seed=seed)
        return np.asarray(ng.generate(colour, 1.0, n_samples), dtype=np.float32)
    rng = np.random.default_rng(seed)
    white = rng.normal(0.0, 1.0, n_samples).astype(np.float32)
    if colour == "brown":
        brown = np.cumsum(white, dtype=np.float64)
        brown -= np.mean(brown)
        brown = brown.astype(np.float32)
        scale = max(float(np.max(np.abs(brown))), 1e-6)
        return brown / scale

    spectrum = np.fft.rfft(white)
    freqs = np.fft.rfftfreq(n_samples, d=1.0)
    freqs[0] = 1.0
    spectrum /= np.sqrt(freqs)
    pink = np.fft.irfft(spectrum, n_samples).astype(np.float32)
    scale = max(float(np.max(np.abs(pink))), 1e-6)
    return pink / scale


class SleepDebtCalculator:
    def __init__(self, ideal_sleep_hours: float = 8.0) -> None:
        self.ideal_sleep_hours = ideal_sleep_hours
        self.sleep_history: list[dict[str, Any]] = []

    def log_sleep(self, date: str, hours_slept: float, quality_score: float = 1.0) -> None:
        self.sleep_history.append(
            {
                "date": date,
                "hours": hours_slept,
                "quality": quality_score,
                "effective_hours": hours_slept * quality_score,
            }
        )

    def calculate_sleep_debt(self, days: int = 7) -> dict[str, Any]:
        if len(self.sleep_history) >= days:
            recent_sleep = self.sleep_history[-days:]
        else:
            recent_sleep = self.sleep_history
        total_ideal = self.ideal_sleep_hours * len(recent_sleep)
        total_actual = sum(entry["effective_hours"] for entry in recent_sleep)
        debt = max(0.0, total_ideal - total_actual)
        average = total_actual / len(recent_sleep) if recent_sleep else 0.0
        severity = "minimal" if debt < 5 else "moderate" if debt < 10 else "severe"
        return {
            "period_days": len(recent_sleep),
            "ideal_hours": round(total_ideal, 2),
            "actual_hours": round(total_actual, 2),
            "debt_hours": round(debt, 2),
            "average_per_night": round(average, 2),
            "debt_severity": severity,
        }

    def generate_recovery_plan(self, debt_hours: float) -> list[dict[str, Any]]:
        nights: list[dict[str, Any]] = []
        remaining = float(debt_hours)
        day = 1
        while remaining > 1.0 and day <= 14:
            extra_sleep = min(remaining * 0.3, 2.0)
            total_sleep = self.ideal_sleep_hours + extra_sleep
            remaining = max(0.0, remaining - extra_sleep)
            nights.append(
                {
                    "day": day,
                    "recommended_sleep": round(total_sleep, 1),
                    "extra_hours": round(extra_sleep, 1),
                    "remaining_debt_after": round(remaining, 1),
                }
            )
            day += 1
        return nights


class AdvancedSleepCompatService:
    def __init__(self, sample_rate: int = 44_100) -> None:
        self._sample_rate = sample_rate
        self._chronotype_profiles = {
            Chronotype.LION: CircadianProfile(
                chronotype=Chronotype.LION,
                ideal_wake_time="05:30",
                ideal_sleep_time="21:30",
                melatonin_onset="20:00",
                cortisol_peak="06:30",
                temperature_nadir="03:30",
                alertness_peaks=["08:00", "12:00"],
                alertness_dips=["14:00", "19:00"],
            ),
            Chronotype.BEAR: CircadianProfile(
                chronotype=Chronotype.BEAR,
                ideal_wake_time="07:00",
                ideal_sleep_time="23:00",
                melatonin_onset="21:30",
                cortisol_peak="08:00",
                temperature_nadir="04:30",
                alertness_peaks=["10:00", "14:00"],
                alertness_dips=["15:00", "20:00"],
            ),
            Chronotype.WOLF: CircadianProfile(
                chronotype=Chronotype.WOLF,
                ideal_wake_time="09:00",
                ideal_sleep_time="01:00",
                melatonin_onset="23:30",
                cortisol_peak="10:00",
                temperature_nadir="06:00",
                alertness_peaks=["12:00", "18:00"],
                alertness_dips=["08:00", "14:00"],
            ),
            Chronotype.DOLPHIN: CircadianProfile(
                chronotype=Chronotype.DOLPHIN,
                ideal_wake_time="06:30",
                ideal_sleep_time="23:30",
                melatonin_onset="22:00",
                cortisol_peak="07:30",
                temperature_nadir="04:00",
                alertness_peaks=["10:00", "16:00"],
                alertness_dips=["13:00", "21:00"],
            ),
        }

    def get_status(self) -> dict[str, Any]:
        return {
            "phase": 39,
            "name": "Advanced Sleep Technology",
            "version": "1.0.0",
            "components": {
                "closed_loop_sleep": True,
                "circadian_optimizer": True,
                "dream_enhancement": True,
                "sleep_debt_calculator": True,
                "polyphasic_support": True,
            },
            "session_types": [
                "sleep_induction",
                "rem_enhancement",
                "wbtb",
                "power_nap",
                "core_sleep",
                "reality_check",
            ],
            "chronotypes": [item.value for item in Chronotype],
            "polyphasic_schedules": [item.value for item in PolyphasicSchedule],
        }

    def assess_chronotype(self, meq_score: int) -> dict[str, Any]:
        chronotype = self._determine_chronotype(meq_score)
        profile = self._chronotype_profiles[chronotype]
        return {
            "chronotype": chronotype.value,
            "profile": {
                "ideal_wake_time": profile.ideal_wake_time,
                "ideal_sleep_time": profile.ideal_sleep_time,
                "melatonin_onset": profile.melatonin_onset,
                "cortisol_peak": profile.cortisol_peak,
                "alertness_peaks": profile.alertness_peaks,
                "alertness_dips": profile.alertness_dips,
            },
        }

    def get_chronotype_protocol(self, chronotype: str, goal: str = "sleep") -> dict[str, Any]:
        chrono = Chronotype(chronotype)
        profile = self._chronotype_profiles[chrono]
        hour = _now().hour

        if goal == "sleep":
            ideal_hour = int(profile.ideal_sleep_time.split(":")[0])
            hours_until_sleep = (ideal_hour - hour) % 24
            if hours_until_sleep <= 2:
                return {
                    "protocol": "deep_relaxation",
                    "binaural_freq": 4.0,
                    "base_freq": 150,
                    "noise_color": "brown",
                    "volume": 0.3,
                    "duration_minutes": 30,
                    "description": "Pre-sleep deep relaxation",
                }
            if hours_until_sleep <= 4:
                return {
                    "protocol": "wind_down",
                    "binaural_freq": 8.0,
                    "base_freq": 180,
                    "noise_color": "pink",
                    "volume": 0.35,
                    "duration_minutes": 20,
                    "description": "Evening wind-down alpha state",
                }
            return {
                "protocol": "light_relaxation",
                "binaural_freq": 10.0,
                "base_freq": 200,
                "noise_color": "pink",
                "volume": 0.4,
                "duration_minutes": 15,
                "description": "Daytime relaxation",
            }

        if goal == "wake":
            return {
                "protocol": "energize",
                "binaural_freq": 14.0,
                "base_freq": 250,
                "noise_color": "white",
                "volume": 0.5,
                "duration_minutes": 10,
                "description": "Morning energizing protocol",
            }

        if goal == "focus":
            return {
                "protocol": "focus_enhancement",
                "binaural_freq": 40.0,
                "base_freq": 300,
                "noise_color": "pink",
                "volume": 0.4,
                "duration_minutes": 25,
                "description": "Gamma focus enhancement",
            }

        return {"protocol": "default", "description": "Default relaxation"}

    def generate_sleep_induction_wav(
        self,
        duration_minutes: float,
        start_stage: str,
        end_stage: str,
    ) -> bytes:
        start = SleepStage(start_stage)
        end = SleepStage(end_stage)
        duration_seconds = duration_minutes * 60.0
        n_samples = max(1, int(self._sample_rate * duration_seconds))
        start_params = _STAGE_AUDIO_PARAMS[start]
        end_params = _STAGE_AUDIO_PARAMS[end]

        base_freq = np.linspace(
            start_params["base_freq"],
            end_params["base_freq"],
            n_samples,
            dtype=np.float32,
        )
        beat = np.linspace(
            start_params["binaural_target"],
            end_params["binaural_target"],
            n_samples,
            dtype=np.float32,
        )
        volume = np.linspace(
            start_params["volume"],
            end_params["volume"],
            n_samples,
            dtype=np.float32,
        )

        left_phase = 2 * np.pi * np.cumsum(base_freq, dtype=np.float64) / self._sample_rate
        right_phase = 2 * np.pi * np.cumsum(base_freq + beat, dtype=np.float64) / self._sample_rate
        left = np.sin(left_phase).astype(np.float32) * volume
        right = np.sin(right_phase).astype(np.float32) * volume

        noise = _noise(
            end_params["noise_color"],
            n_samples,
            _seed("sleep_induction", duration_minutes, start_stage, end_stage),
        )
        noise_envelope = np.linspace(0.05, 0.15, n_samples, dtype=np.float32)
        left += noise * noise_envelope
        right += noise * noise_envelope

        ramp_seconds = min(5.0, max(0.25, duration_seconds / 6.0))
        fade = _fade(n_samples, self._sample_rate, ramp_seconds)
        left, right = _normalise_stereo(left * fade, right * fade, peak=0.32)
        return stereo_to_wav_bytes(left, right, self._sample_rate, 16)

    def generate_rem_enhancement_wav(self, duration_minutes: float) -> bytes:
        duration_seconds = duration_minutes * 60.0
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        t = np.arange(n_samples, dtype=np.float32) / self._sample_rate

        theta_wave = np.sin(2 * np.pi * 6.0 * t)
        gamma_bursts = np.sin(2 * np.pi * 40.0 * t) * ((theta_wave + 1.0) / 2.0) * 0.3
        left: npt.NDArray[np.floating[Any]] = np.sin(2 * np.pi * 200.0 * t) + gamma_bursts
        right: npt.NDArray[np.floating[Any]] = np.sin(2 * np.pi * 206.0 * t) + gamma_bursts

        fade = _fade(n_samples, self._sample_rate, min(3.0, duration_seconds / 8.0))
        left, right = _normalise_stereo(left * fade, right * fade, peak=0.30)
        return stereo_to_wav_bytes(left, right, self._sample_rate, 16)

    def generate_wake_back_to_bed_wav(
        self,
        wake_duration_minutes: int,
        return_duration_minutes: int,
    ) -> bytes:
        wake_seconds = wake_duration_minutes * 60
        return_seconds = return_duration_minutes * 60

        wake_n = max(1, int(wake_seconds * self._sample_rate))
        return_n = max(1, int(return_seconds * self._sample_rate))
        t_wake = np.arange(wake_n, dtype=np.float32) / self._sample_rate
        t_return = np.arange(return_n, dtype=np.float32) / self._sample_rate

        wake_audio = np.sin(2 * np.pi * 10.0 * t_wake) * 0.2
        theta = np.sin(2 * np.pi * 6.0 * t_return)
        gamma_mod = (np.sin(2 * np.pi * 40.0 * t_return) + 1.0) / 2.0
        return_audio = (theta + gamma_mod * 0.2) * 0.25

        transition_n = min(len(wake_audio), len(return_audio), int(30 * self._sample_rate))
        if transition_n > 0:
            transition = np.linspace(0.0, 1.0, transition_n, dtype=np.float32)
            bridge = (
                wake_audio[-transition_n:] * (1.0 - transition)
                + return_audio[:transition_n] * transition
            )
            full_audio = np.concatenate(
                [wake_audio[:-transition_n], bridge, return_audio[transition_n:]]
            )
        else:
            full_audio = np.concatenate([wake_audio, return_audio])

        left, right = _mono_to_stereo(full_audio, max(1, int(0.001 * self._sample_rate)))
        fade = _fade(len(full_audio), self._sample_rate, 2.0)
        left, right = _normalise_stereo(left * fade, right * fade, peak=0.30)
        return stereo_to_wav_bytes(left, right, self._sample_rate, 16)

    def generate_power_nap_wav(self, duration_minutes: int = 20) -> bytes:
        duration_seconds = duration_minutes * 60
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        t = np.arange(n_samples, dtype=np.float32) / self._sample_rate

        descent_n = max(1, int(n_samples * 0.25))
        plateau_n = max(1, int(n_samples * 0.50))
        arousal_n = max(1, n_samples - descent_n - plateau_n)
        plateau_n = n_samples - descent_n - arousal_n

        plat_t = np.arange(plateau_n, dtype=np.float32) / self._sample_rate

        desc_freq = np.linspace(10.0, 4.0, descent_n, dtype=np.float32)
        arou_freq = np.linspace(4.0, 12.0, arousal_n, dtype=np.float32)
        desc_phase = 2 * np.pi * np.cumsum(desc_freq, dtype=np.float64) / self._sample_rate
        plat_phase = 2 * np.pi * 4.0 * plat_t
        arou_phase = 2 * np.pi * np.cumsum(arou_freq, dtype=np.float64) / self._sample_rate
        binaural = np.concatenate(
            [
                np.sin(desc_phase).astype(np.float32),
                np.sin(plat_phase).astype(np.float32),
                np.sin(arou_phase).astype(np.float32),
            ]
        )

        base = np.sin(2 * np.pi * 200.0 * t)
        volume = np.ones(n_samples, dtype=np.float32) * 0.3
        volume[:descent_n] = np.linspace(0.1, 0.3, descent_n, dtype=np.float32)
        volume[-arousal_n:] = np.linspace(0.3, 0.5, arousal_n, dtype=np.float32)

        left = base * volume
        right = np.sin(2 * np.pi * (200.0 + 4.0) * t) * volume + binaural * 0.12
        fade = _fade(n_samples, self._sample_rate, min(2.0, duration_seconds / 10.0))
        left, right = _normalise_stereo(left * fade, right * fade, peak=0.30)
        return stereo_to_wav_bytes(left, right, self._sample_rate, 16)

    def generate_core_sleep_wav(self, duration_hours: float = 3.5) -> bytes:
        duration_seconds = duration_hours * 3600.0
        n_samples = max(1, int(duration_seconds * self._sample_rate))
        t = np.arange(n_samples, dtype=np.float32) / self._sample_rate

        cycle_seconds = 90 * 60
        pattern = [
            (5 * 60, 6.0),
            (20 * 60, 4.0),
            (30 * 60, 2.0),
            (15 * 60, 4.0),
            (20 * 60, 8.0),
        ]
        freqs: list[npt.NDArray[np.float32]] = []
        generated = 0
        while generated < n_samples:
            for segment_seconds, hz in pattern:
                segment_n = min(int(segment_seconds * self._sample_rate), n_samples - generated)
                if segment_n <= 0:
                    break
                freqs.append(np.full(segment_n, hz, dtype=np.float32))
                generated += segment_n
                if generated >= n_samples:
                    break
            if cycle_seconds <= 0:
                break
        beat = np.concatenate(freqs) if freqs else np.full(n_samples, 6.0, dtype=np.float32)

        left: npt.NDArray[np.floating[Any]] = np.sin(2 * np.pi * 150.0 * t) * 0.25
        right_phase = 2 * np.pi * np.cumsum(beat, dtype=np.float64) / self._sample_rate
        right: npt.NDArray[np.floating[Any]] = np.sin(2 * np.pi * 150.0 * t + right_phase) * 0.25
        fade = _fade(n_samples, self._sample_rate, min(5.0, duration_seconds / 20.0))
        left, right = _normalise_stereo(left * fade, right * fade, peak=0.28)
        return stereo_to_wav_bytes(left, right, self._sample_rate, 16)

    def generate_reality_check_wav(
        self,
        interval_minutes: float = 30.0,
        total_duration_hours: float = 6.0,
    ) -> bytes:
        total_seconds = total_duration_hours * 3600.0
        n_samples = max(1, int(total_seconds * self._sample_rate))
        interval_n = max(1, int(interval_minutes * 60 * self._sample_rate))
        cue_n = max(1, int(3 * self._sample_rate))

        seed = _seed("reality_check", interval_minutes, total_duration_hours)
        base_noise = _noise("pink", n_samples, seed)
        left = base_noise * 0.02
        right = base_noise * 0.02

        cue_t = np.arange(cue_n, dtype=np.float32) / self._sample_rate
        freq_sweep = np.linspace(200.0, 400.0, cue_n, dtype=np.float32)
        envelope = np.sin(np.pi * cue_t / max(cue_t[-1], 1e-6)) ** 2
        cue_left = np.sin(2 * np.pi * freq_sweep * cue_t) * 0.1 * envelope
        cue_right = np.sin(2 * np.pi * (freq_sweep + 10.0) * cue_t) * 0.1 * envelope

        for start in range(0, max(1, n_samples - cue_n), interval_n):
            stop = min(start + cue_n, n_samples)
            sl = slice(start, stop)
            left[sl] += cue_left[: stop - start]
            right[sl] += cue_right[: stop - start]

        fade = _fade(n_samples, self._sample_rate, min(5.0, total_seconds / 30.0))
        left, right = _normalise_stereo(left * fade, right * fade, peak=0.25)
        return stereo_to_wav_bytes(left, right, self._sample_rate, 16)

    def generate_sleep_session_wav(
        self,
        session_type: str,
        duration_minutes: float,
        **kwargs: Any,
    ) -> bytes:
        if session_type == "sleep_induction":
            start_stage = kwargs.get("start_stage", SleepStage.WAKE)
            end_stage = kwargs.get("end_stage", SleepStage.N2)
            start_value = (
                start_stage.value if isinstance(start_stage, SleepStage) else str(start_stage)
            )
            end_value = end_stage.value if isinstance(end_stage, SleepStage) else str(end_stage)
            return self.generate_sleep_induction_wav(duration_minutes, start_value, end_value)

        if session_type == "rem_enhancement":
            return self.generate_rem_enhancement_wav(duration_minutes)

        if session_type == "wbtb":
            return self.generate_wake_back_to_bed_wav(
                int(kwargs.get("wake_duration", 30)),
                int(kwargs.get("return_duration", 60)),
            )

        if session_type == "power_nap":
            return self.generate_power_nap_wav(int(duration_minutes))

        if session_type == "core_sleep":
            return self.generate_core_sleep_wav(duration_minutes / 60.0)

        if session_type == "reality_check":
            return self.generate_reality_check_wav(
                float(kwargs.get("interval", 30)),
                duration_minutes / 60.0,
            )

        raise ValueError(f"Unknown session type: {session_type}")

    def calculate_sleep_debt(self, sleep_history: list[dict[str, Any]]) -> dict[str, Any]:
        tracker = SleepDebtCalculator()
        for entry in sleep_history:
            tracker.log_sleep(
                date=str(entry.get("date", _now().date().isoformat())),
                hours_slept=float(entry.get("hours", 7)),
                quality_score=float(entry.get("quality", 1.0)),
            )
        debt = tracker.calculate_sleep_debt()
        return {
            "debt": debt,
            "recovery_plan": tracker.generate_recovery_plan(float(debt["debt_hours"])),
        }

    def _determine_chronotype(self, meq_score: int) -> Chronotype:
        if meq_score >= 70:
            return Chronotype.LION
        if meq_score >= 50:
            return Chronotype.BEAR
        if meq_score >= 30:
            return Chronotype.WOLF
        return Chronotype.DOLPHIN


_service: AdvancedSleepCompatService | None = None


def get_advanced_sleep_compat_service() -> AdvancedSleepCompatService:
    global _service
    if _service is None:
        _service = AdvancedSleepCompatService()
    return _service
