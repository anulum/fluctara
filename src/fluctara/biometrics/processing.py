# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Biometrics Processing
"""Biometric signal analysis + closed-loop control (thin Rust wrappers).

All DSP and PID control runs in Rust via PyO3.

Rust path: py_permutation_entropy (Bandt & Pompe 2002),
py_classify_artifact (EEG artifact classification),
py_heart_brain_coherence (Park et al. 2014)."""

from __future__ import annotations

from typing import Any

try:
    from fluctara_engine import (
        RustAdaptationRuleEvaluator,
        RustBiquadFilter,
        RustCoherenceAnalyzer,
        RustEEGProcessor,
        RustHRVAnalyzer,
        RustPidController,
        RustSessionStateMachine,
    )
    from fluctara_engine import (
        py_classify_artifact as _rust_classify_artifact,
    )
    from fluctara_engine import (
        py_heart_brain_coherence as _rust_heart_brain_coherence,
    )
    from fluctara_engine import (
        py_permutation_entropy as _rust_permutation_entropy,
    )

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


def _require_rust(name: str) -> None:
    if not _HAS_RUST:
        raise RuntimeError(
            f"{name} requires the Rust engine. "
            "Install with: pip install -e '.[dev]' after maturin develop."
        )


class BiometricsAnalyzer:
    """HRV + EEG + coherence signal processing facade."""

    def __init__(
        self,
        hrv_capacity: int = 300,
        eeg_sample_rate: float = 256.0,
        eeg_window: int = 256,
    ):
        _require_rust("BiometricsAnalyzer")
        self._hrv = RustHRVAnalyzer(capacity=hrv_capacity)
        self._eeg = RustEEGProcessor(sample_rate=eeg_sample_rate, window_size=eeg_window)

    def add_rr_interval(self, rr_ms: float) -> None:
        self._hrv.add_rr_interval(rr_ms)

    def hrv_buffer_len(self) -> int:
        return self._hrv.buffer_len()  # type: ignore[no-any-return]

    def analyze_hrv(self) -> dict[str, Any] | None:
        return self._hrv.analyze()  # type: ignore[no-any-return]

    def eeg_band_powers(self, signal: list[float]) -> dict[str, Any]:
        return self._eeg.band_powers(signal)  # type: ignore[no-any-return]

    def eeg_peak_frequency(self, signal: list[float]) -> float | None:
        return self._eeg.peak_frequency(signal)  # type: ignore[no-any-return]

    def eeg_has_artifact(self, signal: list[float]) -> bool:
        return self._eeg.has_artifact(signal)  # type: ignore[no-any-return]

    @staticmethod
    def coherence_index(hrv: list[float], eeg: list[float]) -> float:
        _require_rust("coherence_index")
        return RustCoherenceAnalyzer.coherence_index(hrv, eeg)  # type: ignore[no-any-return]

    @staticmethod
    def pearson_correlation(x: list[float], y: list[float]) -> float:
        _require_rust("pearson_correlation")
        return RustCoherenceAnalyzer.pearson_correlation(x, y)  # type: ignore[no-any-return]

    @staticmethod
    def phi_approximation(channels: list[list[float]]) -> float:
        _require_rust("phi_approximation")
        return RustCoherenceAnalyzer.phi_approximation(channels)  # type: ignore[no-any-return]

    @staticmethod
    def biquad_filter(
        filter_type: str,
        sample_rate: float,
        freq: float,
        q: float = 0.707,
    ) -> RustBiquadFilter:
        _require_rust("biquad_filter")
        return RustBiquadFilter(filter_type, sample_rate, freq, q)

    @staticmethod
    def permutation_entropy(signal: list[float], order: int = 3, delay: int = 1) -> float:
        """Ordinal pattern complexity (Bandt & Pompe 2002). Rust path: py_permutation_entropy."""
        _require_rust("permutation_entropy")
        return float(_rust_permutation_entropy(signal, order, delay))

    @staticmethod
    def classify_artifact(signal: list[float], sample_rate: float = 256.0) -> str:
        """EEG artifact classification. Rust path: py_classify_artifact(signal, sr)."""
        _require_rust("classify_artifact")
        return str(_rust_classify_artifact(signal, sample_rate))

    @staticmethod
    def heart_brain_coherence(hrv: list[float], eeg_alpha: list[float]) -> float:
        """HRV × EEG alpha coupling (Park et al. 2014). Rust path: py_heart_brain_coherence."""
        _require_rust("heart_brain_coherence")
        return float(_rust_heart_brain_coherence(hrv, eeg_alpha))


class ClosedLoopController:
    """Session state machine + PID + adaptation rules."""

    def __init__(
        self,
        calibration_s: float = 30.0,
        cooldown_s: float = 10.0,
    ):
        _require_rust("ClosedLoopController")
        self._state = RustSessionStateMachine(calibration_s=calibration_s, cooldown_s=cooldown_s)
        self._adaptation = RustAdaptationRuleEvaluator()

    @property
    def session_state(self) -> str:
        return self._state.state  # type: ignore[no-any-return]

    def tick(self, dt_s: float) -> None:
        self._state.tick(dt_s)

    def start(self) -> None:
        self._state.start()

    def stop(self) -> None:
        self._state.stop()

    def pause(self) -> None:
        self._state.pause()

    def resume(self) -> None:
        self._state.resume()

    def begin_adaptation(self) -> None:
        self._state.begin_adaptation()

    def finish_adaptation(self) -> None:
        self._state.finish_adaptation()

    def reset(self) -> None:
        self._state.reset()

    def evaluate_rules(self, metrics: list[float], time_s: float) -> list[dict[str, Any]]:
        return self._adaptation.evaluate(metrics, time_s)  # type: ignore[no-any-return]

    def rule_count(self) -> int:
        return self._adaptation.rule_count()  # type: ignore[no-any-return]

    @staticmethod
    def pid_controller(
        kp: float,
        ki: float,
        kd: float,
        output_min: float = -100.0,
        output_max: float = 100.0,
    ) -> RustPidController:
        """Return a native PID controller with output range ``output_min..=output_max``.

        A negative ``ki`` (a reverse-acting controller) is allowed. Raises ``ValueError`` when
        ``output_min`` exceeds ``output_max`` or either is NaN.
        """
        _require_rust("pid_controller")
        return RustPidController(kp, ki, kd, output_min, output_max)
