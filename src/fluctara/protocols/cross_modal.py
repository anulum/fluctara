# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cross Modal
"""Cross-modal synchronisation — digital PLL, multi-modal phase coherence.

Phase-locked loop (PI controller) maintains phase coherence across modalities
(audio, visual, haptic, EEG neurofeedback). 50 Hz update rate.

Rust path: py_phase_locking_value (stimulus-brain synchronisation, 0–1 scale).
"""

from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import numpy as np

from fluctara.protocols.schumann import SCHUMANN_HARMONICS_HZ

if TYPE_CHECKING:
    from fluctara_engine import (
        RustFrequencyTracker,
        RustPhaseLockLoop,
    )
    from fluctara_engine import (
        py_phase_locking_value as _rust_plv,
    )
else:
    try:
        from fluctara_engine import (
            RustFrequencyTracker,
            RustPhaseLockLoop,
        )
        from fluctara_engine import (
            py_phase_locking_value as _rust_plv,
        )
    except ImportError:
        RustFrequencyTracker = None
        RustPhaseLockLoop = None
        _rust_plv = None

_HAS_RUST = RustFrequencyTracker is not None

PHI = 1.6180339887498949


def _wrap_to_pi(angle: float) -> float:
    """Wrap a phase difference into ``(-π, π]`` — the shortest signed error."""
    return (angle + math.pi) % (2 * math.pi) - math.pi


class SyncMode(StrEnum):
    """How the modalities follow the master clock; changing it resets every loop."""

    PHASE_LOCKED = "phase_locked"
    FREQUENCY_LOCKED = "frequency_locked"
    HARMONIC = "harmonic"
    ADAPTIVE = "adaptive"


@dataclass
class ModalityState:
    """One modality's target and measured frequency (Hz) and phase (rad), offset and ratio."""

    modality_id: str
    target_frequency: float
    actual_frequency: float = 0.0
    target_phase: float = 0.0
    actual_phase: float = 0.0
    phase_offset: float = 0.0
    harmonic_ratio: float = 1.0


class PhaseLockLoop:
    """Digital PLL with PI controller and bandwidth limiting.

    Delegates to Rust ``RustPhaseLockLoop`` when the compiled extension
    is available, falling back to pure-Python otherwise.
    """

    def __init__(self, kp: float = 0.3, ki: float = 0.05, bandwidth: float = 1.0):
        """Build a loop with gains ``kp``, ``ki`` and a correction limited to ``±bandwidth``."""
        if not math.isfinite(kp):
            raise ValueError("kp must be finite")
        if not math.isfinite(ki):
            raise ValueError("ki must be finite")
        if not math.isfinite(bandwidth) or bandwidth < 0.0:
            raise ValueError("bandwidth must be finite and non-negative")
        self.kp = kp
        self.ki = ki
        self.bandwidth = bandwidth
        if _HAS_RUST:
            self._rust: RustPhaseLockLoop | None = RustPhaseLockLoop(kp, ki, bandwidth)
        else:
            self._rust = None
        self._integral = 0.0

    def update(self, target_phase: float, actual_phase: float, dt: float) -> float:
        """Return the correction for the wrapped phase error; the integral is clamped to ``±π``."""
        if not math.isfinite(target_phase):
            raise ValueError("target_phase must be finite")
        if not math.isfinite(actual_phase):
            raise ValueError("actual_phase must be finite")
        if not math.isfinite(dt) or dt < 0.0:
            raise ValueError("dt must be finite and non-negative")
        if self._rust is not None:
            result: float = self._rust.update(target_phase, actual_phase, dt)
            self._integral = float(self._rust.integral)
            return result
        error = target_phase - actual_phase
        error = (error + math.pi) % (2 * math.pi) - math.pi
        next_integral = self._integral + error * dt
        if math.isfinite(next_integral):
            self._integral = max(-math.pi, min(math.pi, next_integral))
        else:
            self._integral = math.pi if error * dt >= 0.0 else -math.pi
        correction = self.kp * error + self.ki * self._integral
        if not math.isfinite(correction):
            return self.bandwidth if correction >= 0.0 else -self.bandwidth
        return max(-self.bandwidth, min(self.bandwidth, correction))

    def reset(self) -> None:
        """Clear the integral."""
        if self._rust is not None:
            self._rust.reset()
        self._integral = 0.0


class FrequencyTracker:
    """Frequency estimator via phase unwrapping over a sliding window.

    Delegates to Rust ``RustFrequencyTracker`` when available.
    """

    def __init__(self, window: int = 20):
        """Track over the last ``window`` phase samples."""
        if window < 1:
            raise ValueError("window must be >= 1")
        if _HAS_RUST:
            self._rust: RustFrequencyTracker | None = RustFrequencyTracker(window)
        else:
            self._rust = None
        self._phases: deque[tuple[float, float]] = deque(maxlen=window)

    def add(self, phase: float, timestamp: float) -> None:
        """Record a phase (rad) at a monotonic timestamp (s)."""
        if not math.isfinite(phase):
            raise ValueError("phase must be finite")
        if not math.isfinite(timestamp):
            raise ValueError("timestamp must be finite")
        if self._rust is not None:
            self._rust.add(phase, timestamp)
        self._phases.append((timestamp, phase))

    def estimate(self) -> float | None:
        """Frequency in Hz of the unwrapped phases; ``None`` under 3 samples or a sub-µs span."""
        if self._rust is not None:
            val: float | None = self._rust.estimate()
            return val
        if len(self._phases) < 3:
            return None
        times = [t for t, _ in self._phases]
        phases = [p for _, p in self._phases]
        unwrapped = [phases[0]]
        for i in range(1, len(phases)):
            diff = phases[i] - phases[i - 1]
            diff = (diff + math.pi) % (2 * math.pi) - math.pi
            unwrapped.append(unwrapped[-1] + diff)
        dt = times[-1] - times[0]
        if dt < 1e-6:
            return None
        return (unwrapped[-1] - unwrapped[0]) / (2 * math.pi * dt)


class CrossModalSynchronizer:
    """PLL-based phase coherence across audio/visual/haptic/EEG modalities."""

    UPDATE_RATE = 50.0  # Hz

    def __init__(self) -> None:
        """Start with no modalities, a 10 Hz master clock and phase-locked mode."""
        self._modalities: dict[str, ModalityState] = {}
        self._plls: dict[str, PhaseLockLoop] = {}
        self._trackers: dict[str, FrequencyTracker] = {}
        self._master_freq = 10.0
        self._master_phase = 0.0
        self._sync_mode = SyncMode.PHASE_LOCKED
        self._last_update = time.monotonic()

    def register(
        self,
        modality_id: str,
        frequency: float = 10.0,
        phase_offset: float = 0.0,
        harmonic_ratio: float = 1.0,
    ) -> ModalityState:
        """Register a modality with its target frequency, phase offset and harmonic ratio."""
        state = ModalityState(
            modality_id, frequency, phase_offset=phase_offset, harmonic_ratio=harmonic_ratio
        )
        self._modalities[modality_id] = state
        self._plls[modality_id] = PhaseLockLoop()
        self._trackers[modality_id] = FrequencyTracker()
        return state

    def unregister(self, modality_id: str) -> None:
        """Forget a modality; an unknown id is ignored."""
        self._modalities.pop(modality_id, None)
        self._plls.pop(modality_id, None)
        self._trackers.pop(modality_id, None)

    @property
    def master_frequency(self) -> float:
        """Current master clock frequency in hertz (0.1–100 Hz)."""
        return self._master_freq

    @property
    def master_phase(self) -> float:
        """Current master clock phase in radians ``[0, 2π)``."""
        return self._master_phase

    @property
    def sync_mode(self) -> SyncMode:
        """Active cross-modal synchronisation mode."""
        return self._sync_mode

    def set_master_frequency(self, freq: float) -> None:
        """Set the master frequency, clamped to 0.1–100 Hz."""
        self._master_freq = max(0.1, min(100.0, freq))

    def set_sync_mode(self, mode: SyncMode) -> None:
        """Switch the sync mode and reset every phase-lock loop."""
        self._sync_mode = mode
        for pll in self._plls.values():
            pll.reset()

    def update_phase(self, modality_id: str, actual_phase: float) -> None:
        """Record a modality's measured phase and refresh its estimated frequency."""
        state = self._modalities.get(modality_id)
        if not state:
            return
        state.actual_phase = actual_phase
        tracker = self._trackers[modality_id]
        tracker.add(actual_phase, time.monotonic())
        est = tracker.estimate()
        if est is not None:
            state.actual_frequency = est

    def tick(self) -> dict[str, Any]:
        """Advance master clock and compute corrections for all modalities."""
        now = time.monotonic()
        dt = now - self._last_update
        self._last_update = now
        self._master_phase = (self._master_phase + 2 * math.pi * self._master_freq * dt) % (
            2 * math.pi
        )

        corrections = {}
        total_error = 0.0
        for mid, state in self._modalities.items():
            pll = self._plls[mid]
            if self._sync_mode == SyncMode.PHASE_LOCKED:
                target = (self._master_phase + state.phase_offset) % (2 * math.pi)
                corr = pll.update(target, state.actual_phase, dt)
                phase_error = _wrap_to_pi(target - state.actual_phase)
                freq_corr = 0.0
            elif self._sync_mode == SyncMode.HARMONIC:
                target = (self._master_phase * state.harmonic_ratio + state.phase_offset) % (
                    2 * math.pi
                )
                corr = pll.update(target, state.actual_phase, dt)
                phase_error = _wrap_to_pi(target - state.actual_phase)
                freq_corr = self._master_freq * state.harmonic_ratio - state.actual_frequency
            elif self._sync_mode == SyncMode.FREQUENCY_LOCKED:
                # Frequency lock has no phase objective — no phase error to report.
                corr = 0.0
                phase_error = 0.0
                freq_corr = self._master_freq - state.actual_frequency
            else:
                target = (self._master_phase + state.phase_offset) % (2 * math.pi)
                corr = pll.update(target, state.actual_phase, dt)
                phase_error = _wrap_to_pi(target - state.actual_phase)
                freq_corr = 0.0

            abs_error = abs(phase_error)
            total_error += abs_error
            corrections[mid] = {
                "phase_correction": round(corr, 4),
                "frequency_correction": round(freq_corr, 4),
                "phase_error_deg": round(math.degrees(abs_error), 2),
            }

        n = max(len(self._modalities), 1)
        avg_error_deg = math.degrees(total_error / n)
        quality = (
            "excellent"
            if avg_error_deg < 5
            else "good"
            if avg_error_deg < 15
            else "fair"
            if avg_error_deg < 30
            else "poor"
        )

        return {
            "master_frequency": self._master_freq,
            "master_phase": round(self._master_phase, 4),
            "sync_mode": self._sync_mode.value,
            "quality": quality,
            "avg_error_deg": round(avg_error_deg, 2),
            "corrections": corrections,
        }

    @staticmethod
    def phase_locking_value(stimulus: list[float], response: list[float]) -> float:
        """Stimulus-brain phase synchronisation (0–1).

        PLV = ``|⟨exp(i·(φ_stim − φ_resp))⟩|`` — the magnitude of the mean
        phase-difference unit vector (Lachaux et al. 1999). 1.0 is perfect
        phase locking (a constant offset still locks); 0.0 is no consistent
        relationship. Arrays are compared over their shared length; empty
        input yields 0.0. Uses the Rust ``py_phase_locking_value`` when the
        compiled extension is present and a NumPy floor otherwise — both
        evaluate the same estimator, so the result is identical to
        floating-point tolerance.
        """
        if _HAS_RUST:
            return float(_rust_plv(stimulus, response))
        n = min(len(stimulus), len(response))
        if n == 0:
            return 0.0
        diff = np.asarray(stimulus[:n], dtype=np.float64) - np.asarray(
            response[:n], dtype=np.float64
        )
        mean_cos = float(np.mean(np.cos(diff)))
        mean_sin = float(np.mean(np.sin(diff)))
        return float(np.hypot(mean_cos, mean_sin))

    def get_status(self) -> dict[str, Any]:
        """Return the master frequency, the sync mode and each modality's frequencies and offset."""
        return {
            "master_frequency": self._master_freq,
            "sync_mode": self._sync_mode.value,
            "modalities": {
                mid: {
                    "target_freq": s.target_frequency,
                    "actual_freq": round(s.actual_frequency, 3),
                    "phase_offset": round(s.phase_offset, 4),
                    "harmonic_ratio": s.harmonic_ratio,
                }
                for mid, s in self._modalities.items()
            },
        }


# Standard entrainment patterns
PATTERNS: dict[str, dict[str, Any]] = {
    "deep_theta": {
        "base_freq": 6.0,
        "modalities": {
            "audio_binaural": {"ratio": 1.0, "offset": 0},
            "visual_color": {"ratio": 1.0, "offset": math.pi / 4},
            "haptic": {"ratio": 0.5, "offset": 0},
        },
        "sync_mode": "phase_locked",
    },
    "alpha_flow": {
        "base_freq": 10.0,
        "modalities": {
            "audio_binaural": {"ratio": 1.0, "offset": 0},
            "audio_spatial": {"ratio": 1.0, "offset": math.pi / 2},
            "visual_geometry": {"ratio": 1.0, "offset": math.pi / 6},
        },
        "sync_mode": "phase_locked",
    },
    "gamma_40_sync": {
        "base_freq": 40.0,
        "modalities": {
            "audio_isochronic": {"ratio": 1.0, "offset": 0},
            "visual_photic": {"ratio": 1.0, "offset": 0},
            "haptic": {"ratio": 0.25, "offset": 0},
        },
        "sync_mode": "harmonic",
    },
    "harmonic_cascade": {
        "base_freq": 8.0,
        "modalities": {
            "audio_binaural": {"ratio": 1.0, "offset": 0},
            "audio_isochronic": {"ratio": 2.0, "offset": 0},
            "visual": {"ratio": 0.5, "offset": math.pi / 3},
            "haptic": {"ratio": 0.25, "offset": 0},
        },
        "sync_mode": "harmonic",
    },
}

#: The published modes, from the one module that holds them with their spread and source.
SCHUMANN_HARMONICS = list(SCHUMANN_HARMONICS_HZ)
SOLFEGGIO = {"ut": 396, "re": 417, "mi": 528, "fa": 639, "sol": 741, "la": 852}


def golden_ratio_set(base: float, levels: int = 4) -> list[float]:
    """Return ``base·φ^i`` for ``i`` in ``0..levels`` (1–32), rounded to 3 decimals.

    Parameters
    ----------
    base : float
        Starting value for the golden ratio sequence.
    levels : int
        Number of levels in the golden ratio sequence.

    Returns
    -------
    list[float]
        Sequence of frequencies derived from the base by golden ratio scaling.

    Raises
    ------
    ValueError
        If ``base`` is not finite and positive, or ``levels`` is outside ``1..32``.
    """
    if isinstance(base, bool) or not math.isfinite(base) or base <= 0.0:
        raise ValueError("base must be a finite positive frequency")
    if isinstance(levels, bool) or not 1 <= levels <= 32:
        raise ValueError("levels must be between 1 and 32")
    return [round(base * PHI**i, 3) for i in range(levels)]
