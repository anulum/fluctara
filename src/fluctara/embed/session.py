# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Regulation Session
"""Embeddable closed-loop regulation session.

:class:`RegulationSession` is the host-facing façade of the SDK: it wraps the
safe-band :class:`~fluctara.closedloop.frequency_controller.FrequencyController`
so a third-party application can run biometric-triggered entrainment in-process
— no HTTP server, database, or hardware. A host feeds a
:class:`~fluctara.embed.contract.BiometricReading` and receives a
:class:`~fluctara.embed.contract.RegulationDecision` carrying the next safe beat
frequency and a plain-language rationale. Dose-response guidance from
:class:`~fluctara.intelligence.dose_response_advisor.DoseResponseAdvisor` is
surfaced through the same object so an app has one regulation entry point.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import numpy as np

from fluctara.closedloop.frequency_controller import FrequencyController
from fluctara.embed.contract import BiometricReading, RegulationDecision
from fluctara.intelligence.dose_response_advisor import Advisory, DoseResponseAdvisor

if TYPE_CHECKING:
    from fluctara.intelligence.dose_response import DoseResponseModel

#: Real-valued samples for one stream channel.
type ChannelSamples = (
    Sequence[float] | np.ndarray[tuple[int, ...], np.dtype[np.floating[Any] | np.integer[Any]]]
)

#: Tolerance for reporting a beat as resting on a safe-band bound.
_BAND_EPS = 1e-9
#: Change below this magnitude is reported as "held" rather than a shift.
_HELD_EPS = 1e-6
#: Bounded decision history retained for host telemetry.
_MAX_DECISIONS = 200
#: Floor below which the total channel-quality weight is treated as degenerate.
_STD_FLOOR = 1e-9


class RegulationSession:
    """Run safe-band biometric regulation for one embedded host session."""

    def __init__(
        self,
        *,
        base_beat_hz: float = 10.0,
        target_coherence: float = 0.6,
        min_interval_s: float = 5.0,
        controller: FrequencyController | None = None,
        advisor: DoseResponseAdvisor | None = None,
    ) -> None:
        """Configure the beat controller and regulation session limits.

        Parameters
        ----------
        base_beat_hz : float
            Baseline entrainment beat frequency in hertz.
        target_coherence : float
            Biometric coherence the controller steers toward.
        min_interval_s : float
            Minimum seconds between accepted biometric adjustments. Readings that
            arrive sooner are acknowledged but hold the current beat.
        controller : FrequencyController | None
            Pre-built controller to adopt instead of constructing one. When given,
            ``base_beat_hz``, ``target_coherence``, and ``min_interval_s`` are
            ignored so the injected controller stays authoritative.
        advisor : DoseResponseAdvisor | None
            Dose-response advisor used by :meth:`guidance`. Defaults to a standard
            :class:`~fluctara.intelligence.dose_response_advisor.DoseResponseAdvisor`.
        """
        self._controller = controller or FrequencyController(
            base_beat_hz=base_beat_hz,
            target_coherence=target_coherence,
            min_interval_s=min_interval_s,
        )
        self._advisor = advisor if advisor is not None else DoseResponseAdvisor()
        self._decisions: list[RegulationDecision] = []

    @property
    def beat_hz(self) -> float:
        """Return the current entrainment beat frequency in hertz."""
        return self._controller.current_beat_hz

    @property
    def target_coherence(self) -> float:
        """Return the coherence target the controller steers toward."""
        return self._controller.target_coherence

    def observe(self, reading: BiometricReading) -> RegulationDecision:
        """Feed one biometric reading and return the resulting regulation.

        Parameters
        ----------
        reading : BiometricReading
            The biometric coherence sample to regulate on.

        Returns
        -------
        RegulationDecision
            The next safe beat frequency and its rationale. ``adjusted`` is
            ``False`` when the reading arrived inside the update interval.
        """
        previous = self._controller.current_beat_hz
        adjustment = self._controller.update(reading.coherence)
        new_beat = self._controller.current_beat_hz
        decision = self._decision(
            coherence=reading.coherence,
            previous=previous,
            new_beat=new_beat,
            delta_hz=new_beat - previous,
            adjusted=adjustment is not None,
        )
        return self._record(decision)

    def observe_stream(
        self, channels: Sequence[ChannelSamples], sample_rate: float
    ) -> RegulationDecision:
        """Regulate on raw multi-channel EEG rather than a precomputed coherence.

        Conditions the channels, derives a quality-weighted phase-coherence in
        ``[0, 1]``, and feeds it through :meth:`observe`. The signal-processing
        dependencies (scipy and the normalisation layer) are imported lazily, so
        importing the SDK stays light for hosts that supply coherence directly.

        Parameters
        ----------
        channels : Sequence[ChannelSamples]
            One sequence or NumPy array per channel, all sharing ``sample_rate``.
        sample_rate : float
            Sampling rate of the channels in hertz.

        Returns
        -------
        RegulationDecision
            Control decision based on the latest stream observation.
        """
        return self.observe(BiometricReading(coherence=_stream_coherence(channels, sample_rate)))

    def apply_protocol_shift(self, delta_hz: float) -> RegulationDecision:
        """Apply a rule-driven beat shift outside the biometric loop.

        Parameters
        ----------
        delta_hz : float
            Requested beat change in hertz, clamped so the beat stays inside the
            controller's safe band.

        Returns
        -------
        RegulationDecision
            The regulation after the shift, with ``coherence`` set to ``None``.
        """
        previous = self._controller.current_beat_hz
        adjustment = self._controller.apply_delta(delta_hz)
        new_beat = self._controller.current_beat_hz
        rationale = (
            f"protocol shift {adjustment.delta_hz:+.2f} Hz → beat {previous:.2f}→{new_beat:.2f} Hz"
        )
        decision = RegulationDecision(
            target_beat_hz=new_beat,
            delta_hz=adjustment.delta_hz,
            coherence=None,
            adjusted=True,
            at_floor=new_beat <= FrequencyController.MIN_BEAT_HZ + _BAND_EPS,
            at_ceiling=new_beat >= FrequencyController.MAX_BEAT_HZ - _BAND_EPS,
            rationale=rationale,
        )
        return self._record(decision)

    def guidance(self, model: DoseResponseModel) -> list[Advisory]:
        """Return prior-labelled exposure advisories for the host's observations.

        Parameters
        ----------
        model : DoseResponseModel
            The user's observed exposure with an unfitted
            :class:`~fluctara.intelligence.dose_response.DoseResponseModel`.

        Returns
        -------
        list[Advisory]
            Evidence-cited observations and population-prior projections.
        """
        return self._advisor.advise(model)

    def recent(self, n: int = 20) -> tuple[RegulationDecision, ...]:
        """Return up to the last ``n`` decisions, oldest first.

        Parameters
        ----------
        n : int
            Maximum number of decisions to return. Non-positive values yield an
            empty tuple.

        Returns
        -------
        tuple[RegulationDecision, ...]
            Recent regulation decisions in the retained history.
        """
        if n <= 0:
            return ()
        return tuple(self._decisions[-n:])

    def reset(self) -> None:
        """Reset controller state and clear the decision history."""
        self._controller.reset()
        self._decisions.clear()

    def _decision(
        self,
        *,
        coherence: float,
        previous: float,
        new_beat: float,
        delta_hz: float,
        adjusted: bool,
    ) -> RegulationDecision:
        """Build a biometric-driven decision with a rationale."""
        return RegulationDecision(
            target_beat_hz=new_beat,
            delta_hz=delta_hz,
            coherence=coherence,
            adjusted=adjusted,
            at_floor=new_beat <= FrequencyController.MIN_BEAT_HZ + _BAND_EPS,
            at_ceiling=new_beat >= FrequencyController.MAX_BEAT_HZ - _BAND_EPS,
            rationale=self._rationale(coherence, previous, new_beat, adjusted),
        )

    @staticmethod
    def _rationale(coherence: float, previous: float, new_beat: float, adjusted: bool) -> str:
        """Render a plain-language explanation of a biometric decision."""
        if not adjusted:
            return (
                f"coherence {coherence:.2f} acknowledged within the update "
                f"interval; beat held at {new_beat:.2f} Hz"
            )
        delta = new_beat - previous
        if delta < -_HELD_EPS:
            return (
                f"coherence {coherence:.2f} below target → beat lowered "
                f"{previous:.2f}→{new_beat:.2f} Hz (calming)"
            )
        if delta > _HELD_EPS:
            return (
                f"coherence {coherence:.2f} above target → beat raised "
                f"{previous:.2f}→{new_beat:.2f} Hz (activating)"
            )
        return f"coherence {coherence:.2f} near target → beat held at {new_beat:.2f} Hz"

    def _record(self, decision: RegulationDecision) -> RegulationDecision:
        """Append a decision and enforce the bounded-history cap."""
        self._decisions.append(decision)
        if len(self._decisions) > _MAX_DECISIONS:
            self._decisions = self._decisions[-_MAX_DECISIONS:]
        return decision


def _stream_coherence(channels: Sequence[ChannelSamples], sample_rate: float) -> float:
    """Return the quality-weighted phase-coherence of raw channels in ``[0, 1]``.

    Conditions the channels with
    :func:`~fluctara.normalisation.normalise_stream`, then averages a per-sample
    quality-weighted Kuramoto order parameter over the channels' instantaneous
    (Hilbert) phase. Imports are local so the SDK's core stays free of scipy.
    """
    from scipy.signal import hilbert

    from fluctara.normalisation import normalise_stream

    stream = normalise_stream(
        [np.asarray(c, dtype=np.float64) for c in channels],
        sample_rate,
        target_rate=sample_rate,
    )
    weights = np.asarray(stream.quality_weights, dtype=np.float64)
    phase = np.angle(np.asarray(hilbert(stream.signals, axis=1), dtype=np.complex128))
    total = float(weights.sum())
    if total < _STD_FLOOR:
        weights = np.ones(phase.shape[0])
        total = float(phase.shape[0])
    resultant = np.sum(weights[:, np.newaxis] * np.exp(1j * phase), axis=0) / total
    coherence = float(np.mean(np.abs(resultant)))
    return min(1.0, max(0.0, coherence))
