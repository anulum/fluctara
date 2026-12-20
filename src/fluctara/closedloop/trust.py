# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop control admission
"""Decide whether acquired data may drive a closed-loop command.

The closed loop must not act on data it cannot trust. This module turns the
continuity and quality outcome the acquisition monitor already produces for each
frame — :class:`~fluctara.devices.acquisition.AcquisitionState` — into one of
three control admissions, and nothing else. It classifies no physiology, reads no
sample values, and never decides what a command should be.

Admissions
----------
``ADMIT``
    The frame is contiguous and may drive one command.
``HOLD``
    Recoverable loss of trust. No command is emitted; the next admitted frame
    resumes control. A restart of the producer lands here, because the loop must
    re-establish a baseline before commanding again.
``OFF``
    Latched refusal. Reached when untrusted frames persist past
    :attr:`TrustPolicy.max_consecutive_untrusted`, or when nothing has been
    admitted for :attr:`TrustPolicy.max_stale_ns`, which is how the loss of a
    device presents when frames simply stop arriving. Only
    :meth:`ControlTrustGate.reset` clears it.

``HOLD`` and ``OFF`` are both refusals; the distinction is recoverability, so a
transient artefact does not end a session and a vanished device does not leave
the loop waiting forever.

This is a data-admission gate, not a safety mechanism for a physical device. It
makes no claim about human safety, and nothing here authorises live output.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from fluctara.devices.acquisition import AcquisitionObservation, AcquisitionState

SCHEMA_ID: Final = "fluctara.control-admission.v1"
"""Versioned identity of the admission contract this module implements."""

DEFAULT_MAX_PHASE_VARIANCE_RAD2: Final[float] = (math.pi / 6.0) ** 2
"""Default posterior circular phase-variance ceiling (rad^2) matching the pi/6 rad Tier-1 bound."""


class ControlAdmission(StrEnum):
    """Whether acquired data may drive a closed-loop command."""

    ADMIT = "admit"
    HOLD = "hold"
    OFF = "off"


#: The only acquisition outcome that admits a command. Every other outcome means
#: the frame's place in the stream, its clock, or its quality is not established,
#: and a controller acting on it would be acting on an unknown.
ADMITTING_STATES: Final[frozenset[AcquisitionState]] = frozenset({AcquisitionState.CONTIGUOUS})


@dataclass(frozen=True)
class TrustPolicy:
    """Frozen bounds that decide admission. Values are policy, not measurements.

    Attributes
    ----------
    max_consecutive_untrusted : int
        Consecutive non-admitting frames tolerated before the gate latches
        ``OFF``. One is too eager for a stream that drops an occasional frame;
        an unbounded count would let a loop hold forever while a producer
        degrades.
    max_stale_ns : int
        Host-monotonic age of the last admitted frame past which the gate latches
        ``OFF`` even if no frame arrives to be judged. This is the only path that
        detects a producer that has stopped rather than degraded.
    max_phase_variance_rad2 : float | None
        Optional ceiling on predicted posterior circular phase variance
        (in rad^2) supplied by a causal phase forecaster. When ``evaluate``
        receives a ``phase_variance_rad2`` reading exceeding this ceiling (or
        ``DEFAULT_MAX_PHASE_VARIANCE_RAD2`` when left ``None``), admission
        transitions to ``HOLD`` rather than emitting an inaccurate pulse.
    """

    max_consecutive_untrusted: int = 3
    max_stale_ns: int = 2_000_000_000
    max_phase_variance_rad2: float | None = None

    def __post_init__(self) -> None:
        """Reject a policy that cannot refuse.

        Raises
        ------
        ValueError
            If any bound is non-positive or non-finite, which would disable that path.
        """
        if self.max_consecutive_untrusted < 1:
            raise ValueError("max_consecutive_untrusted must be at least 1")
        if self.max_stale_ns < 1:
            raise ValueError("max_stale_ns must be positive")
        if self.max_phase_variance_rad2 is not None and (
            not math.isfinite(self.max_phase_variance_rad2) or self.max_phase_variance_rad2 <= 0.0
        ):
            raise ValueError("max_phase_variance_rad2 must be finite and positive")


@dataclass(frozen=True)
class TrustDecision:
    """One admission decision, with the evidence it was taken on.

    Attributes
    ----------
    admission : ControlAdmission
        The decision itself.
    reason : str
        Stable machine-readable cause, suitable for a receipt.
    state : AcquisitionState | None
        The acquisition outcome the decision was taken from, or ``None`` when the
        decision came from staleness rather than from a frame.
    consecutive_untrusted : int
        Count of consecutive non-admitting frames including this one.
    stale_ns : int | None
        Age of the last admitted frame at decision time, or ``None`` when nothing
        has been admitted yet.
    """

    admission: ControlAdmission
    reason: str
    state: AcquisitionState | None
    consecutive_untrusted: int
    stale_ns: int | None

    @property
    def admits_command(self) -> bool:
        """Return whether a command may be emitted for this decision."""
        return self.admission is ControlAdmission.ADMIT


@dataclass
class ControlTrustGate:
    """Track stream trust across frames and admit or refuse each command.

    The gate is stateful because both refusal paths are: escalation counts
    consecutive failures, and staleness measures elapsed time since the last
    admitted frame.

    Attributes
    ----------
    policy : TrustPolicy
        Bounds to apply. The default is the frozen policy above.
    """

    policy: TrustPolicy = field(default_factory=TrustPolicy)
    _consecutive_untrusted: int = field(default=0, init=False)
    _last_admitted_ns: int | None = field(default=None, init=False)
    _latched_off: bool = field(default=False, init=False)
    _ring_overflow_slots: int = field(default=0, init=False)

    @property
    def is_off(self) -> bool:
        """Return whether the gate has latched ``OFF`` and needs a reset."""
        return self._latched_off

    @property
    def ring_overflow_slots(self) -> int:
        """Return the cumulative dropped sensor ring slots observed since reset."""
        return self._ring_overflow_slots

    def reset(self) -> None:
        """Clear all trust state, including a latched ``OFF``.

        A caller resets when it has re-established the stream deliberately. The
        gate never clears itself, so an operator decision is always required to
        leave ``OFF``.
        """
        self._consecutive_untrusted = 0
        self._last_admitted_ns = None
        self._latched_off = False
        self._ring_overflow_slots = 0

    def report_ring_overflow(self, dropped_slots: int, now_ns: int) -> TrustDecision:
        """Latch ``OFF`` when a lock-free sensor ring drops one or more slots.

        Parameters
        ----------
        dropped_slots : int
            Non-negative delta of dropped slots observed since the previous drain.
            Any positive count signals a real-time stream discontinuity and latches
            ``OFF`` until :meth:`reset` is invoked. A zero count carries no frame
            and delegates to :meth:`evaluate_silence` at ``now_ns``, latching
            ``OFF`` if the stream has gone stale and never admitting on its own.
        now_ns : int
            Current host-monotonic timestamp in nanoseconds used for staleness
            enforcement and to populate :attr:`TrustDecision.stale_ns`.

        Returns
        -------
        TrustDecision
            ``OFF`` with reason ``"ring_overflow"`` when ``dropped_slots > 0``, or
            the :meth:`evaluate_silence` decision at ``now_ns`` when
            ``dropped_slots == 0``.

        Raises
        ------
        ValueError
            If ``dropped_slots`` is negative.
        """
        if dropped_slots < 0:
            raise ValueError("dropped_slots must be non-negative")
        if dropped_slots > 0:
            self._ring_overflow_slots += dropped_slots
            self._latched_off = True
            return self._decision(ControlAdmission.OFF, "ring_overflow", None, now_ns)
        return self.evaluate_silence(now_ns)

    def evaluate(
        self,
        observation: AcquisitionObservation,
        *,
        phase_variance_rad2: float | None = None,
    ) -> TrustDecision:
        """Decide admission for one observed frame.

        Parameters
        ----------
        observation : AcquisitionObservation
            The acquisition monitor's sidecar for the frame under judgement. Its
            ``arrival_time.ticks_ns`` supplies the host-monotonic reference used
            for staleness; no wall clock is read here.
        phase_variance_rad2 : float | None
            Optional predicted posterior circular phase variance (rad^2) from a
            causal phase forecaster. When supplied and exceeding
            :attr:`TrustPolicy.max_phase_variance_rad2` (or
            :data:`DEFAULT_MAX_PHASE_VARIANCE_RAD2`), contiguous frames hold
            rather than firing an inaccurate pulse.

        Returns
        -------
        TrustDecision
            The admission, its reason, and the state it was taken on.
        """
        now_ns = observation.arrival_time.ticks_ns
        if self._latched_off:
            return self._decision(ControlAdmission.OFF, "latched_off", observation.state, now_ns)

        if observation.state in ADMITTING_STATES:
            self._consecutive_untrusted = 0
            self._last_admitted_ns = now_ns
            if phase_variance_rad2 is not None:
                ceiling = (
                    self.policy.max_phase_variance_rad2
                    if self.policy.max_phase_variance_rad2 is not None
                    else DEFAULT_MAX_PHASE_VARIANCE_RAD2
                )
                if (
                    not math.isfinite(phase_variance_rad2)
                    or phase_variance_rad2 < 0.0
                    or phase_variance_rad2 > ceiling
                ):
                    return TrustDecision(
                        admission=ControlAdmission.HOLD,
                        reason="phase_uncertainty_exceeded",
                        state=observation.state,
                        consecutive_untrusted=0,
                        stale_ns=0,
                    )
            return TrustDecision(
                admission=ControlAdmission.ADMIT,
                reason="contiguous",
                state=observation.state,
                consecutive_untrusted=0,
                stale_ns=0,
            )

        self._consecutive_untrusted += 1
        if self._consecutive_untrusted > self.policy.max_consecutive_untrusted:
            self._latched_off = True
            return self._decision(
                ControlAdmission.OFF, "untrusted_run_exceeded", observation.state, now_ns
            )
        if self._is_stale(now_ns):
            self._latched_off = True
            return self._decision(
                ControlAdmission.OFF, "stale_beyond_bound", observation.state, now_ns
            )
        return self._decision(
            ControlAdmission.HOLD, f"untrusted:{observation.state.value}", observation.state, now_ns
        )

    def evaluate_silence(self, now_ns: int) -> TrustDecision:
        """Decide admission when no frame has arrived to be judged.

        A producer that stops sending yields no observation at all, so the caller
        polls this with its own host-monotonic reading to detect the stop.

        Parameters
        ----------
        now_ns : int
            Current host-monotonic reading in nanoseconds.

        Returns
        -------
        TrustDecision
            ``OFF`` once the last admitted frame is older than the bound, else
            ``HOLD``. Silence never admits.
        """
        if self._latched_off:
            return self._decision(ControlAdmission.OFF, "latched_off", None, now_ns)
        if self._is_stale(now_ns):
            self._latched_off = True
            return self._decision(ControlAdmission.OFF, "stale_beyond_bound", None, now_ns)
        return self._decision(ControlAdmission.HOLD, "awaiting_frame", None, now_ns)

    def _is_stale(self, now_ns: int) -> bool:
        """Return whether the last admitted frame is older than the bound."""
        if self._last_admitted_ns is None:
            return False
        return now_ns - self._last_admitted_ns > self.policy.max_stale_ns

    def _decision(
        self,
        admission: ControlAdmission,
        reason: str,
        state: AcquisitionState | None,
        now_ns: int,
    ) -> TrustDecision:
        """Build a refusal decision, filling in the current trust counters."""
        stale = None if self._last_admitted_ns is None else now_ns - self._last_admitted_ns
        return TrustDecision(
            admission=admission,
            reason=reason,
            state=state,
            consecutive_untrusted=self._consecutive_untrusted,
            stale_ns=stale,
        )
