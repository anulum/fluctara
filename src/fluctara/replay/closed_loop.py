# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-Loop Replay Validation
"""Drive the live entrainment controller from a recording and check the loop behaves.

With no live hardware yet, a recording stands in for the sensor so the *whole* loop
can be exercised end to end: read a window → map it into the control space
(:func:`~fluctara.normalisation.normalise_stream`, so any device rate/montage works)
→ read a fast quality-weighted coherence order parameter → feed it to the same
:class:`~fluctara.closedloop.frequency_controller.FrequencyController` the live loop
uses. It answers the questions a live trial would, minus the subject: does the beat
frequency stay inside the safe band, does it track coherence, is each iteration
inside a latency budget, and does a rule-driven protocol switch stay clamped?

The coherence read here is the *fast* live path — an instantaneous Kuramoto order
parameter, quality-weighted so a dead channel does not drag the loop — distinct from
the offline surrogate-null auditor in :mod:`fluctara.replay.coherence`, which is for
honest efficacy scoring, not per-window control.
"""

from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter

import numpy as np
import numpy.typing as npt

from fluctara.closedloop.frequency_controller import FrequencyController
from fluctara.normalisation import normalise_stream
from fluctara.replay.edf import EdfReader
from fluctara.replay.stream import window_starts
from fluctara.replay.tcbo import _instantaneous_phase

_STD_FLOOR = 1e-9


@dataclass(frozen=True)
class ClosedLoopStep:
    """One control iteration: the coherence read, the resulting beat, and its latency."""

    window_index: int
    coherence: float
    beat_hz: float
    adjusted: bool
    latency_ms: float


@dataclass(frozen=True)
class ClosedLoopValidationReport:
    """Aggregated closed-loop behaviour over a replayed recording plus verdicts."""

    source: str
    n_channels: int
    control_rate_hz: float
    window_size: int
    n_windows: int
    n_adjustments: int
    n_protocol_switches: int
    coherence_mean: float
    beat_min_hz: float
    beat_max_hz: float
    in_band: bool
    coherence_beat_correlation: float
    tracks_coherence: bool
    mean_latency_ms: float
    p95_latency_ms: float
    latency_within_budget: bool
    steps: tuple[ClosedLoopStep, ...]


def _weighted_order_parameter(
    phase: npt.NDArray[np.float64], weights: npt.NDArray[np.float64]
) -> npt.NDArray[np.float64]:
    """Per-sample quality-weighted Kuramoto ``R`` over the channels' phase, in ``[0, 1]``."""
    total = float(np.sum(weights))
    if total < _STD_FLOOR:
        weights = np.ones(phase.shape[0])
        total = float(phase.shape[0])
    resultant = np.sum(weights[:, np.newaxis] * np.exp(1j * phase), axis=0) / total
    magnitude: npt.NDArray[np.float64] = np.abs(resultant)
    return magnitude


def validate_closed_loop(
    reader: EdfReader,
    *,
    channels: tuple[int, ...] | None = None,
    control_rate_hz: float = 128.0,
    window_seconds: float = 2.0,
    hop_seconds: float | None = None,
    max_windows: int | None = None,
    max_samples: int | None = None,
    controller: FrequencyController | None = None,
    latency_budget_ms: float = 100.0,
    protocol_switches: dict[int, float] | None = None,
) -> ClosedLoopValidationReport:
    """Replay ``reader`` through the closed-loop controller and report its behaviour.

    Parameters
    ----------
    reader : EdfReader
        Open :class:`EdfReader` over a multi-channel recording.
    channels : tuple[int, ...] | None
        Channels fused into the coherence read; defaults to the first
        ``min(2, n_signals)``. All chosen channels must share one sample rate.
    control_rate_hz : float
        Rate every channel is normalised to before the loop runs (device-agnostic).
    window_seconds : float
        Control window each iteration reads.
    hop_seconds : float | None
        Advance between iterations; defaults to ``window_seconds``.
    max_windows : int | None
        Cap on iterations (``None`` = the whole recording); at least 1 when given.
    max_samples : int | None
        Cap on native samples read (``None`` = the whole recording).
    controller : FrequencyController | None
        Injected controller; defaults to one with ``min_interval_s=0`` so every
        replayed window drives an update.
    latency_budget_ms : float
        Per-iteration budget; ``latency_within_budget`` checks the 95th percentile.
    protocol_switches : dict[int, float] | None
        Optional ``{window_index: delta_hz}`` rule-driven switches applied through
        :meth:`FrequencyController.apply_delta` at those iterations.

    Returns
    -------
    ClosedLoopValidationReport

    Raises
    ------
    ValueError
        If fewer than two channels are chosen, the channels differ in sample rate,
        ``max_windows`` is below one, or no full control window is available.
    """
    if max_windows is not None and max_windows < 1:
        # A cap of zero leaves no control iteration to summarise, and the latency
        # percentile over an empty run raised IndexError from numpy rather than
        # saying so.
        raise ValueError("max_windows must be at least 1 when given")
    if channels is None:
        channels = tuple(range(min(2, reader.n_signals)))
    if len(channels) < 2:
        raise ValueError("closed-loop coherence needs at least two channels")
    fs = reader.sample_rate(channels[0])
    if any(reader.sample_rate(channel) != fs for channel in channels):
        raise ValueError("selected channels must share one sample rate")

    total = reader.n_samples(channels[0])
    count = total if max_samples is None else min(total, max_samples)
    raw = [reader.read_physical(channel, 0, count) for channel in channels]
    stream = normalise_stream(raw, fs, target_rate=control_rate_hz)
    signals = stream.signals
    weights = np.asarray(stream.quality_weights, dtype=np.float64)

    window_size = int(window_seconds * control_rate_hz)
    hop = window_size if hop_seconds is None else int(hop_seconds * control_rate_hz)
    starts = window_starts(signals.shape[1], window_size, hop)
    if len(starts) == 0:
        raise ValueError("recording is shorter than one control window")

    if controller is None:
        controller = FrequencyController(min_interval_s=0.0)
    switches = protocol_switches or {}

    steps: list[ClosedLoopStep] = []
    n_adjustments = 0
    n_switches = 0
    for index, start in enumerate(starts):
        if max_windows is not None and index >= max_windows:
            break
        began = perf_counter()
        window = signals[:, start : start + window_size]
        coherence = float(np.mean(_weighted_order_parameter(_instantaneous_phase(window), weights)))
        adjustment = controller.update(coherence)
        latency_ms = (perf_counter() - began) * 1000.0
        if index in switches:
            controller.apply_delta(switches[index])
            n_switches += 1
        steps.append(
            ClosedLoopStep(
                window_index=index,
                coherence=coherence,
                beat_hz=controller.current_beat_hz,
                adjusted=adjustment is not None,
                latency_ms=latency_ms,
            )
        )
        if adjustment is not None:
            n_adjustments += 1

    coherences = np.array([step.coherence for step in steps])
    beats = np.array([step.beat_hz for step in steps])
    latencies = np.array([step.latency_ms for step in steps])
    if coherences.std() < _STD_FLOOR or beats.std() < _STD_FLOOR:
        correlation = 0.0
        tracks = True
    else:
        correlation = float(np.corrcoef(coherences, beats)[0, 1])
        tracks = correlation >= 0.0
    p95 = float(np.percentile(latencies, 95.0))

    return ClosedLoopValidationReport(
        source=str(reader.header.recording_id or "recording"),
        n_channels=len(channels),
        control_rate_hz=control_rate_hz,
        window_size=window_size,
        n_windows=len(steps),
        n_adjustments=n_adjustments,
        n_protocol_switches=n_switches,
        coherence_mean=float(coherences.mean()),
        beat_min_hz=float(beats.min()),
        beat_max_hz=float(beats.max()),
        in_band=bool(
            np.all(
                (beats >= FrequencyController.MIN_BEAT_HZ)
                & (beats <= FrequencyController.MAX_BEAT_HZ)
            )
        ),
        coherence_beat_correlation=correlation,
        tracks_coherence=tracks,
        mean_latency_ms=float(latencies.mean()),
        p95_latency_ms=p95,
        latency_within_budget=p95 <= latency_budget_ms,
        steps=tuple(steps),
    )
