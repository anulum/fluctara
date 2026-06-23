# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frequency Controller
"""Real-time closed-loop frequency controller.

Adjusts entrainment beat frequency based on measured HRV coherence
using a discrete PID controller. Unprecedented in consumer
entrainment products — no platform dynamically adapts frequency
mid-session from biometric feedback.

Architecture:
  HRV coherence (0–1) → PID error → frequency delta (±max_delta_hz) → audio
"""

from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass
class FrequencyAdjustment:
    """Single adjustment record."""

    timestamp: float
    coherence: float
    error: float
    delta_hz: float
    new_beat_hz: float


class FrequencyController:
    """PID-based frequency adaptation from HRV coherence.

    Target: maintain coherence above `target_coherence` (default 0.6).
    When coherence drops, nudge beat_hz toward lower-alpha (calming).
    When coherence is high, allow current frequency or drift toward intent.
    """

    #: Safe entrainment beat band the adapted frequency is clamped to (Hz) —
    #: matches ClosedLoopCoordinator. The per-step delta is bounded by
    #: ``max_delta_hz``, but the *cumulative* ``base + delta`` must never leave
    #: this band on biometric-driven audio.
    MIN_BEAT_HZ = 0.5
    MAX_BEAT_HZ = 40.0

    def __init__(
        self,
        base_beat_hz: float = 10.0,
        target_coherence: float = 0.6,
        kp: float = 1.5,
        ki: float = 0.1,
        kd: float = 0.3,
        max_delta_hz: float = 2.0,
        min_interval_s: float = 5.0,
    ) -> None:
        self.base_beat_hz = base_beat_hz
        self.target_coherence = target_coherence
        self.kp = kp
        self.ki = ki
        self.kd = kd
        self.max_delta_hz = max_delta_hz
        self.min_interval_s = min_interval_s

        self._integral = 0.0
        self._prev_error = 0.0
        self._last_update = 0.0
        self._current_delta = 0.0
        self._history: list[FrequencyAdjustment] = []

    @property
    def current_beat_hz(self) -> float:
        raw = self.base_beat_hz + self._current_delta
        return max(self.MIN_BEAT_HZ, min(self.MAX_BEAT_HZ, raw))

    @property
    def history(self) -> list[FrequencyAdjustment]:
        return list(self._history)

    def update(self, coherence: float) -> FrequencyAdjustment | None:
        """Feed measured coherence. Returns adjustment if enough time elapsed."""
        now = time.monotonic()
        dt = now - self._last_update if self._last_update > 0 else self.min_interval_s
        if dt < self.min_interval_s:
            return None

        error = self.target_coherence - coherence

        # PID
        self._integral += error * dt
        # Anti-windup
        integral_max = self.max_delta_hz / (self.ki + 1e-10)
        self._integral = max(-integral_max, min(integral_max, self._integral))

        derivative = (error - self._prev_error) / dt if dt > 0 else 0.0

        output = self.kp * error + self.ki * self._integral + self.kd * derivative
        delta = max(-self.max_delta_hz, min(self.max_delta_hz, output))

        # Sign convention: low coherence → positive error → positive PID output.
        # But we want low coherence → lower frequency (calming).
        # Invert: positive error → negative delta → reduced beat_hz.
        delta = -delta

        self._current_delta = delta
        self._prev_error = error
        self._last_update = now

        adj = FrequencyAdjustment(
            timestamp=now,
            coherence=coherence,
            error=error,
            delta_hz=delta,
            new_beat_hz=self.current_beat_hz,
        )
        self._history.append(adj)
        if len(self._history) > 200:
            self._history = self._history[-200:]

        return adj

    def reset(self) -> None:
        self._integral = 0.0
        self._prev_error = 0.0
        self._last_update = 0.0
        self._current_delta = 0.0
        self._history.clear()
