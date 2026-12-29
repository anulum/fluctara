# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frequency Controller
"""Closed-loop entrainment frequency controller.

The controller keeps biometric and rule-driven frequency adaptation inside the
same safe beat band. HRV coherence updates use a discrete PID controller, while
external closed-loop rule outputs can apply explicit deltas through the same
clamping and history path.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass
class FrequencyAdjustment:
    """Single frequency adjustment emitted by the controller.

    Attributes
    ----------
    timestamp : float
        Monotonic timestamp at which the controller accepted the adjustment.
    coherence : float | None
        HRV coherence sample that drove a PID update, or ``None`` when the
        adjustment came from an external closed-loop rule.
    error : float | None
        PID target error for biometric updates, or ``None`` for external rule
        deltas.
    delta_hz : float
        Effective beat-frequency change applied by this adjustment in hertz.
    new_beat_hz : float
        Clamped entrainment beat frequency after the adjustment.
    """

    timestamp: float
    coherence: float | None
    error: float | None
    delta_hz: float
    new_beat_hz: float


@dataclass(frozen=True, slots=True)
class FrequencyPlan:
    """A rule decision and the frequency status to publish if the session accepts it.

    Attributes
    ----------
    action : str
        Command receipt for the winning rule, including report-only actions.
    delta_hz : float | None
        Requested change in hertz. None means there is no frequency adjustment.
    target_hz : float
        Projected beat in hertz, rounded to three decimal places for status.
    adjustment_count : int
        Number of adjustments retained after accepting this decision.
    """

    action: str
    delta_hz: float | None
    target_hz: float
    adjustment_count: int


class FrequencyController:
    """Clamp and record closed-loop entrainment frequency adaptation.

    Attributes
    ----------
    MIN_BEAT_HZ
        Lower bound on the controlled beat frequency in hertz.
    MAX_BEAT_HZ
        Upper bound on the controlled beat frequency in hertz.
    MAX_HISTORY
        Number of adjustments kept in the history.
    """

    #: Safe entrainment beat band the adapted frequency is clamped to (Hz) —
    #: matches ClosedLoopCoordinator. The per-step delta is bounded by
    #: ``max_delta_hz``, but the *cumulative* ``base + delta`` must never leave
    #: this band on biometric-driven audio.
    MIN_BEAT_HZ = 0.5
    MAX_BEAT_HZ = 40.0
    MAX_HISTORY = 200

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
        """Initialise PID gains, target coherence, and entrainment frequency bounds.

        Parameters
        ----------
        base_beat_hz : float
            Baseline entrainment beat frequency in hertz.
        target_coherence : float
            HRV coherence target used by PID updates.
        kp : float
            Proportional gain for PID updates.
        ki : float
            Integral gain for PID updates.
        kd : float
            Derivative gain for PID updates.
        max_delta_hz : float
            Maximum single PID output magnitude in hertz.
        min_interval_s : float
            Minimum seconds between PID updates.
        """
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
        """Return the current beat frequency clamped to the safe band."""
        raw = self.base_beat_hz + self._current_delta
        return self._clamp_beat(raw)

    @property
    def history(self) -> list[FrequencyAdjustment]:
        """Return a copy of accepted biometric and rule-driven adjustments."""
        return list(self._history)

    def update(self, coherence: float) -> FrequencyAdjustment | None:
        """Apply one HRV coherence sample through the PID controller.

        Parameters
        ----------
        coherence : float
            Normalised HRV coherence sample in the range expected by the
            biometric engine.

        Returns
        -------
        FrequencyAdjustment | None
            Adjustment record when the minimum update interval has elapsed,
            otherwise ``None``.
        """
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

        return self._record_adjustment(
            timestamp=now,
            coherence=coherence,
            error=error,
            delta_hz=delta,
        )

    def plan_outcomes(self, outcomes: Sequence[Mapping[str, Any]]) -> FrequencyPlan:
        """Preview the action and beat for one set of rule outcomes without applying it.

        Parameters
        ----------
        outcomes : Sequence[Mapping[str, Any]]
            Ordered decisions from one tick. A legacy named action takes precedence
            and is reported verbatim. Otherwise the most confident adjustment to
            parameter zero wins, with the first rule winning a tie.

        Returns
        -------
        FrequencyPlan
            The receipt and projected status. The coordinator checks the session
            before committing the decision with ``apply_plan``.
        """
        current = self.current_beat_hz
        count = len(self._history)
        for outcome in outcomes:
            if outcome.get("action") == "adjust_frequency":
                action = f"adjust_frequency:{outcome.get('value', 0)}"
                return FrequencyPlan(action, None, round(current, 3), count)
            if outcome.get("action") == "switch_protocol":
                protocol = outcome.get("protocol_id", "unknown")
                return FrequencyPlan(f"switch_protocol:{protocol}", None, round(current, 3), count)
        changes = [
            rule for rule in outcomes if rule.get("param_index") == 0 and "adjustment" in rule
        ]
        if not changes:
            return FrequencyPlan("no_action", None, round(current, 3), count)
        best = max(changes, key=lambda rule: rule.get("confidence", 0.0))
        delta = float(best["adjustment"])
        target = round(self._clamp_beat(current + delta), 3)
        return FrequencyPlan(
            f"adjust_frequency:{target}", delta, target, min(count + 1, self.MAX_HISTORY)
        )

    def apply_plan(self, plan: FrequencyPlan) -> bool:
        """Record a permitted decision and report whether the scorer needs a new target.

        Parameters
        ----------
        plan : FrequencyPlan
            Decision calculated for the current beat. The caller owns the session
            lock and its admission checks between planning and application.

        Returns
        -------
        bool
            True only when the beat changed. A clamped or zero delta still counts
            as an adjustment, while a report-only decision leaves history intact.
        """
        if plan.delta_hz is None:
            return False
        previous = self.current_beat_hz
        return self.apply_delta(plan.delta_hz).new_beat_hz != previous

    def apply_delta(self, delta_hz: float) -> FrequencyAdjustment:
        """Apply an external rule-driven frequency delta.

        Parameters
        ----------
        delta_hz : float
            Requested change in beat frequency in hertz. The effective change is
            clamped so the resulting beat stays inside ``MIN_BEAT_HZ`` and
            ``MAX_BEAT_HZ``.

        Returns
        -------
        FrequencyAdjustment
            Adjustment record containing the effective applied delta and the
            clamped beat frequency.
        """
        now = time.monotonic()
        previous = self.current_beat_hz
        target = self._clamp_beat(previous + delta_hz)
        effective_delta = target - previous
        self._current_delta = target - self.base_beat_hz
        return self._record_adjustment(
            timestamp=now,
            coherence=None,
            error=None,
            delta_hz=effective_delta,
        )

    def reset(self) -> None:
        """Reset PID state, external deltas, and adjustment history."""
        self._integral = 0.0
        self._prev_error = 0.0
        self._last_update = 0.0
        self._current_delta = 0.0
        self._history.clear()

    @classmethod
    def _clamp_beat(cls, beat_hz: float) -> float:
        """Clamp a beat frequency to the supported entrainment band."""
        return max(cls.MIN_BEAT_HZ, min(cls.MAX_BEAT_HZ, beat_hz))

    def _record_adjustment(
        self,
        *,
        timestamp: float,
        coherence: float | None,
        error: float | None,
        delta_hz: float,
    ) -> FrequencyAdjustment:
        """Append one adjustment record and enforce the history cap."""
        adjustment = FrequencyAdjustment(
            timestamp=timestamp,
            coherence=coherence,
            error=error,
            delta_hz=delta_hz,
            new_beat_hz=self.current_beat_hz,
        )
        self._history.append(adjustment)
        if len(self._history) > self.MAX_HISTORY:
            self._history = self._history[-self.MAX_HISTORY :]
        return adjustment
