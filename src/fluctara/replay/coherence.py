# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Honest Coherence Audit Harness
"""Score inter-channel phase coherence against a phase-randomised null, honestly.

Where :mod:`fluctara.replay.tcbo` asks whether the topological metric behaves on
real EEG, this harness asks a sharper question — *is the observed synchronisation
above chance?* — and answers it with a surrogate null rather than one confident
number. For each labelled window it computes the weighted Kuramoto order parameter
``R`` over the channels' instantaneous phase, then rebuilds the same statistic on
``n_surrogates`` phase-randomised copies (amplitude spectrum preserved, phases
scrambled) and reports the rank ``p`` of the real ``R`` against that null.

The order-parameter and surrogate-rank statistics come from the
`scpn-phase-orchestrator <https://pypi.org/project/scpn-phase-orchestrator/>`_
package, taken as an **optional dev/validation extra** — not a shipped-runtime
dependency. It is injected through the :class:`CoherenceAuditor` protocol so the
windowing, surrogate generation and aggregation are testable without the extra;
the default :class:`_SpoCoherenceAuditor` adapter is gated behind its availability.
"""

from __future__ import annotations

import importlib.util
import math
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import import_module
from typing import Protocol

import numpy as np
import numpy.typing as npt

from fluctara.replay.annotations import Annotation
from fluctara.replay.edf import EdfReader
from fluctara.replay.tcbo import _instantaneous_phase

_HAS_SPO = importlib.util.find_spec("scpn_phase_orchestrator") is not None


def _require_spo(name: str) -> None:
    if not _HAS_SPO:
        raise RuntimeError(
            f"{name} requires the scpn-phase-orchestrator validation extra. "
            "Install with: pip install scpn-phase-orchestrator"
        )


class CoherenceAuditor(Protocol):
    """The coherence + honest-null surface the audit harness depends on."""

    def kuramoto_r(
        self,
        phases: npt.NDArray[np.float64],
        weights: npt.NDArray[np.float64],
        *,
        epoch_seconds: float,
        fs: float,
    ) -> npt.NDArray[np.float64]:
        """Weighted Kuramoto order parameter ``R`` per epoch, in ``[0, 1]``."""
        ...

    def surrogate_pvalue(self, observed: float, surrogates: Sequence[float]) -> float:
        """Rank ``p`` of ``observed`` against the ``surrogates`` null, in ``[0, 1]``."""
        ...


class _SpoCoherenceAuditor:
    """Thin adapter over the ``scpn-phase-orchestrator`` optional validation extra."""

    def kuramoto_r(
        self,
        phases: npt.NDArray[np.float64],
        weights: npt.NDArray[np.float64],
        *,
        epoch_seconds: float,
        fs: float,
    ) -> npt.NDArray[np.float64]:
        # The optional auditor ships no typing and supports only Python < 3.14; import it by name.
        monitor = import_module("scpn_phase_orchestrator.monitor")

        result = monitor.compute_weighted_kuramoto_r(
            np.ascontiguousarray(phases),
            np.ascontiguousarray(weights),
            epoch_seconds=epoch_seconds,
            fs=fs,
        )
        return np.asarray(result, dtype=np.float64)

    def surrogate_pvalue(self, observed: float, surrogates: Sequence[float]) -> float:
        evaluation = import_module("scpn_phase_orchestrator.evaluation")
        surrogate_rank_pvalue = evaluation.surrogate_rank_pvalue

        return float(surrogate_rank_pvalue(observed, list(surrogates)))


@dataclass(frozen=True)
class CoherenceWindowResult:
    """One labelled window's coherence ``R`` and its rank against the surrogate null."""

    label: str
    onset_s: float
    n_channels: int
    n_epochs: int
    coherence_r: float
    null_r_mean: float
    null_r_std: float
    surrogate_p: float
    above_chance: bool


@dataclass(frozen=True)
class CoherenceValidationReport:
    """Per-window coherence audit over a recording plus aggregate sanity verdicts."""

    source: str
    n_channels: int
    epoch_seconds: float
    n_surrogates: int
    alpha: float
    windows: tuple[CoherenceWindowResult, ...]
    n_above_chance: int
    all_finite: bool
    within_bounds: bool


def _phase_surrogate(
    channels: npt.NDArray[np.float64], rng: np.random.Generator
) -> npt.NDArray[np.float64]:
    """Phase-randomised surrogate: keep each channel's amplitude spectrum, scramble phases."""
    n_samples = channels.shape[1]
    out: npt.NDArray[np.float64] = np.empty_like(channels)
    for channel in range(channels.shape[0]):
        spectrum = np.fft.rfft(channels[channel])
        random_phase = np.exp(1j * rng.uniform(0.0, 2.0 * np.pi, spectrum.shape[0]))
        out[channel] = np.fft.irfft(np.abs(spectrum) * random_phase, n=n_samples)
    return out


def _mean_r(
    auditor: CoherenceAuditor,
    phases: npt.NDArray[np.float64],
    weights: npt.NDArray[np.float64],
    *,
    epoch_seconds: float,
    fs: float,
) -> float:
    return float(np.mean(auditor.kuramoto_r(phases, weights, epoch_seconds=epoch_seconds, fs=fs)))


def validate_coherence(
    reader: EdfReader,
    windows: Sequence[Annotation],
    *,
    channels: tuple[int, ...] | None = None,
    window_seconds: float = 120.0,
    epoch_seconds: float = 5.0,
    n_surrogates: int = 200,
    alpha: float = 0.05,
    seed: int = 0,
    channel_weights: Sequence[float] | None = None,
    auditor: CoherenceAuditor | None = None,
) -> CoherenceValidationReport:
    """Audit each window's coherence ``R`` against a phase-randomised surrogate null.

    Parameters
    ----------
    reader : EdfReader
        Open :class:`EdfReader` over a multi-channel recording.
    windows : Sequence[Annotation]
        Labelled slices to score — e.g. the annotations from
        :func:`~fluctara.replay.annotations.read_annotations`. Each is read from its
        onset for up to ``window_seconds`` (never past the annotation's duration or
        the end of the recording).
    channels : tuple[int, ...] | None
        Channels fused into the order parameter; defaults to the first
        ``min(2, n_signals)``. All chosen channels must share one sample rate.
    window_seconds : float
        Maximum span read from each window's onset.
    epoch_seconds : float
        Epoch length the order parameter is averaged over.
    n_surrogates : int
        Phase-randomised surrogates drawn per window for the null.
    alpha : float
        Significance threshold; ``above_chance`` is ``surrogate_p <= alpha``.
    seed : int
        Seeds the surrogate generator for a reproducible null.
    channel_weights : Sequence[float] | None
        Per-channel weights for the order parameter (one per chosen channel); defaults
        to uniform. Pass the usability weights from
        :func:`fluctara.normalisation.normalise_stream` so a dead or hummed channel
        does not vote equally.
    auditor : CoherenceAuditor | None
        Injected coherence auditor; defaults to the scpn-phase-orchestrator adapter,
        which requires the optional validation extra.

    Returns
    -------
    CoherenceValidationReport

    Raises
    ------
    ValueError
        If fewer than two channels are chosen, the channels differ in sample rate,
        ``channel_weights`` does not match the channel count, or no window is long
        enough to yield one epoch.

    Notes
    -----
    ``RuntimeError`` — If the default auditor is requested but the validation extra
    is not installed.
    """
    if channels is None:
        channels = tuple(range(min(2, reader.n_signals)))
    if len(channels) < 2:
        raise ValueError("coherence needs at least two channels")
    fs = reader.sample_rate(channels[0])
    if any(reader.sample_rate(channel) != fs for channel in channels):
        raise ValueError("selected channels must share one sample rate")
    epoch_samples = int(epoch_seconds * fs)
    if epoch_samples < 1:
        raise ValueError("epoch_seconds is shorter than one sample")
    weight_column: npt.NDArray[np.float64]
    if channel_weights is None:
        weight_column = np.ones(len(channels))
    elif len(channel_weights) != len(channels):
        raise ValueError("channel_weights must have one weight per channel")
    else:
        weight_column = np.asarray(channel_weights, dtype=np.float64)

    if auditor is None:
        _require_spo("validate_coherence")
        auditor = _SpoCoherenceAuditor()

    rng = np.random.default_rng(seed)
    window_samples = int(window_seconds * fs)
    available = reader.n_samples(channels[0])

    results: list[CoherenceWindowResult] = []
    all_finite = True
    within_bounds = True
    for annotation in windows:
        start = int(annotation.onset_s * fs)
        span = min(window_samples, int(annotation.duration_s * fs), available - start)
        n_epochs = span // epoch_samples
        if n_epochs < 1:
            continue
        count = n_epochs * epoch_samples
        raw = np.array([reader.read_physical(channel, start, count) for channel in channels])
        weights = np.tile(weight_column[:, np.newaxis], (1, n_epochs))
        observed = _mean_r(
            auditor, _instantaneous_phase(raw), weights, epoch_seconds=epoch_seconds, fs=fs
        )
        null = [
            _mean_r(
                auditor,
                _instantaneous_phase(_phase_surrogate(raw, rng)),
                weights,
                epoch_seconds=epoch_seconds,
                fs=fs,
            )
            for _ in range(n_surrogates)
        ]
        null_array = np.asarray(null, dtype=np.float64)
        p_value = auditor.surrogate_pvalue(observed, null)
        results.append(
            CoherenceWindowResult(
                label=annotation.text,
                onset_s=annotation.onset_s,
                n_channels=len(channels),
                n_epochs=n_epochs,
                coherence_r=observed,
                null_r_mean=float(null_array.mean()),
                null_r_std=float(null_array.std()),
                surrogate_p=p_value,
                above_chance=p_value <= alpha,
            )
        )
        if not all(math.isfinite(value) for value in (observed, float(null_array.mean()), p_value)):
            all_finite = False
        if not (0.0 <= observed <= 1.0 and 0.0 <= p_value <= 1.0):
            within_bounds = False

    if not results:
        raise ValueError("no window long enough to score at the given epoch length")

    return CoherenceValidationReport(
        source=str(reader.header.recording_id or "recording"),
        n_channels=len(channels),
        epoch_seconds=epoch_seconds,
        n_surrogates=n_surrogates,
        alpha=alpha,
        windows=tuple(results),
        n_above_chance=sum(result.above_chance for result in results),
        all_finite=all_finite,
        within_bounds=within_bounds,
    )
