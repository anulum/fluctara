# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unified Causal N2/N3 Sleep Authenticity & Micro-Arousal Veto Gate

"""Shared causal N2/N3 sleep authenticity, micro-arousal veto, and ONNX weight integrity facade.

Consumed identically by Slow-Wave Sleep Phase-Locked Acoustic Stimulation
(``SwsPlas``), Targeted Memory Reactivation (TMR), Targeted Dream Incubation
(TDI), and environmental sleep-cue actuators so every overnight stimulus obeys
one deterministic causal hysteresis and arousal-protection contract.

Scope boundary: outputs are deterministic DSP gating decisions for acoustic
and sensory cue safety and do not constitute clinical polysomnography,
medical sleep staging, or therapeutic efficacy claims.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

NON_CLINICAL_SLEEP_GATE_BOUNDARY = (
    "Deterministic causal EEG/IMU gating signal for acoustic and sensory cue safety only; "
    "not clinical polysomnography, medical sleep staging, or therapeutic efficacy."
)

DEFAULT_SAMPLE_RATE_HZ: float = 256.0
DEFAULT_MIN_SUSTAINED_N2_N3_SECONDS: float = 60.0
DEFAULT_AROUSAL_COOLDOWN_SECONDS: float = 30.0
DEFAULT_MIN_DELTA_TOTAL_RATIO: float = 0.45
DEFAULT_MIN_SLOW_WAVE_RMS_UV: float = 18.0
DEFAULT_ALPHA_AROUSAL_RATIO_THRESHOLD: float = 0.25
DEFAULT_HIGH_BETA_AROUSAL_RATIO_THRESHOLD: float = 0.18
DEFAULT_IMU_MOVEMENT_THRESHOLD_G: float = 0.15
DEFAULT_MIN_AROUSAL_RMS_UV: float = 5.0


def _load_native_engine() -> Any:
    """Import the compiled Rust PyO3 extension module."""
    import fluctara_engine

    return fluctara_engine


@dataclass(frozen=True, slots=True)
class SleepCueGateConfig:
    """Configuration for the unified causal N2/N3 sleep authenticity and micro-arousal veto gate."""

    sample_rate_hz: float = DEFAULT_SAMPLE_RATE_HZ
    min_sustained_n2_n3_seconds: float = DEFAULT_MIN_SUSTAINED_N2_N3_SECONDS
    arousal_cooldown_seconds: float = DEFAULT_AROUSAL_COOLDOWN_SECONDS
    min_delta_total_ratio: float = DEFAULT_MIN_DELTA_TOTAL_RATIO
    min_slow_wave_rms_uv: float = DEFAULT_MIN_SLOW_WAVE_RMS_UV
    alpha_arousal_ratio_threshold: float = DEFAULT_ALPHA_AROUSAL_RATIO_THRESHOLD
    high_beta_arousal_ratio_threshold: float = DEFAULT_HIGH_BETA_AROUSAL_RATIO_THRESHOLD
    imu_movement_threshold_g: float = DEFAULT_IMU_MOVEMENT_THRESHOLD_G
    min_arousal_rms_uv: float = DEFAULT_MIN_AROUSAL_RMS_UV

    def to_param_vector(self) -> list[float]:
        """Serialise configuration into the canonical 9-element numeric ABI vector."""
        return [
            float(self.sample_rate_hz),
            float(self.min_sustained_n2_n3_seconds),
            float(self.arousal_cooldown_seconds),
            float(self.min_delta_total_ratio),
            float(self.min_slow_wave_rms_uv),
            float(self.alpha_arousal_ratio_threshold),
            float(self.high_beta_arousal_ratio_threshold),
            float(self.imu_movement_threshold_g),
            float(self.min_arousal_rms_uv),
        ]


@dataclass(frozen=True, slots=True)
class SleepCueGateSnapshot:
    """Point-in-time non-clinical telemetry snapshot emitted by :class:`UnifiedSleepCueGate`."""

    stage: str
    stage_code: int
    veto_reason: str
    veto_reason_code: int
    cues_admitted: bool
    cooldown_remaining_s: float
    sustained_n2_n3_s: float
    delta_total_ratio: float
    slow_wave_rms_uv: float
    alpha_fast_ratio: float
    high_beta_fast_ratio: float
    arousal_veto_count: int
    non_clinical_boundary: str = NON_CLINICAL_SLEEP_GATE_BOUNDARY

    @classmethod
    def from_native_dict(cls, raw: dict[str, Any]) -> SleepCueGateSnapshot:
        """Convert a native PyO3 snapshot dictionary into a typed dataclass."""
        return cls(
            stage=str(raw["stage"]),
            stage_code=int(raw["stage_code"]),
            veto_reason=str(raw["veto_reason"]),
            veto_reason_code=int(raw["veto_reason_code"]),
            cues_admitted=bool(raw["cues_admitted"]),
            cooldown_remaining_s=float(raw["cooldown_remaining_s"]),
            sustained_n2_n3_s=float(raw["sustained_n2_n3_s"]),
            delta_total_ratio=float(raw["delta_total_ratio"]),
            slow_wave_rms_uv=float(raw["slow_wave_rms_uv"]),
            alpha_fast_ratio=float(raw["alpha_fast_ratio"]),
            high_beta_fast_ratio=float(raw["high_beta_fast_ratio"]),
            arousal_veto_count=int(raw["arousal_veto_count"]),
        )


class UnifiedSleepCueGate:
    """Shared causal N2/N3 sleep authenticity and micro-arousal veto gate backed by Rust DSP."""

    def __init__(self, config: SleepCueGateConfig | None = None) -> None:
        """Initialise sleep-stage admission and the micro-arousal veto."""
        self._config = config or SleepCueGateConfig()
        engine = _load_native_engine()
        self._native = engine.RustSleepCueGate.from_params(self._config.to_param_vector())

    @property
    def config(self) -> SleepCueGateConfig:
        """Return the immutable gate configuration."""
        return self._config

    @property
    def cues_admitted(self) -> bool:
        """Return ``True`` only when N2/N3 hysteresis is met and no arousal veto is active."""
        return bool(self._native.cues_admitted())

    def update_sample(self, eeg_uv: float, imu_delta_g: float = 0.0) -> SleepCueGateSnapshot:
        """Ingest one causal EEG sample (microvolts) and optional dynamic IMU magnitude (g)."""
        raw = self._native.update_sample(float(eeg_uv), float(imu_delta_g))
        return SleepCueGateSnapshot.from_native_dict(raw)

    def update_block(
        self,
        eeg_uv: Sequence[float],
        imu_delta_g: Sequence[float] | None = None,
    ) -> SleepCueGateSnapshot:
        """Ingest a contiguous block of EEG samples and optional aligned IMU magnitudes."""
        eeg_list = [float(v) for v in eeg_uv]
        imu_list = [float(v) for v in imu_delta_g] if imu_delta_g is not None else None
        raw = self._native.update_block(eeg_list, imu_list)
        return SleepCueGateSnapshot.from_native_dict(raw)

    def observe_imu_motion(self, imu_delta_g: float) -> SleepCueGateSnapshot:
        """Observe asynchronous dynamic IMU acceleration (g) without stepping EEG filters."""
        raw = self._native.observe_imu_motion(float(imu_delta_g))
        return SleepCueGateSnapshot.from_native_dict(raw)

    def snapshot(self) -> SleepCueGateSnapshot:
        """Return the current gate snapshot without advancing internal filter state."""
        return SleepCueGateSnapshot.from_native_dict(self._native.snapshot())

    def reset(self) -> None:
        """Reset all filter memory, entry hysteresis, and arousal cooldown state."""
        self._native.reset()


def verify_onnx_model_sha256(model_path: str | Path, expected_sha256_hex: str) -> str:
    """Verify an ONNX model file against a pinned 64-hex SHA-256 digest fail-closed.

    Raises ``ValueError`` if the path is invalid, unreadable, oversized, or has
    any single-byte tamper relative to ``expected_sha256_hex``.
    """
    engine = _load_native_engine()
    return str(engine.py_verify_onnx_model_sha256(str(model_path), expected_sha256_hex))


def resolve_biosignal_backend(
    model_path: str | Path | None = None,
    expected_sha256_hex: str | None = None,
) -> str:
    """Resolve biosignal runtime backend (``onnx_verified`` or ``rule_based_fallback``).

    When ``model_path`` is ``None``, returns ``"rule_based_fallback"``. When a
    model path is supplied, ``expected_sha256_hex`` must be provided and match
    the file's SHA-256 digest; any missing digest or tamper raises ``ValueError``
    rather than silently falling back.
    """
    engine = _load_native_engine()
    path_arg = str(model_path) if model_path is not None else None
    return str(engine.py_resolve_biosignal_backend(path_arg, expected_sha256_hex))


__all__ = [
    "DEFAULT_ALPHA_AROUSAL_RATIO_THRESHOLD",
    "DEFAULT_AROUSAL_COOLDOWN_SECONDS",
    "DEFAULT_HIGH_BETA_AROUSAL_RATIO_THRESHOLD",
    "DEFAULT_IMU_MOVEMENT_THRESHOLD_G",
    "DEFAULT_MIN_AROUSAL_RMS_UV",
    "DEFAULT_MIN_DELTA_TOTAL_RATIO",
    "DEFAULT_MIN_SLOW_WAVE_RMS_UV",
    "DEFAULT_MIN_SUSTAINED_N2_N3_SECONDS",
    "DEFAULT_SAMPLE_RATE_HZ",
    "NON_CLINICAL_SLEEP_GATE_BOUNDARY",
    "SleepCueGateConfig",
    "SleepCueGateSnapshot",
    "UnifiedSleepCueGate",
    "resolve_biosignal_backend",
    "verify_onnx_model_sha256",
]
