# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — TCBO Persistent-Homology Validation Harness
"""Validate FLUCTARA's TCBO persistent-homology observer against recorded EEG.

The topological-consciousness (TCBO) observer computes the H1 persistence of the
network's phase trajectory — the flagship "consciousness topology" metric, pinned in
the Rust crate against synthetic point clouds. This harness feeds it *real* EEG:
each channel's instantaneous phase (Hilbert transform) becomes one component of the
phase vector the observer accumulates, and the resulting ``p_h1`` (persistence
mapped to a probability) is checked to stay finite and within ``[0, 1]``.

The observer is injected through the :class:`TcboObserver` protocol so the framing
logic is testable without the Rust engine; the default :class:`_RustTcboObserver`
adapter is Rust-gated.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

import numpy as np
import numpy.typing as npt

from fluctara.biometrics.processing import _require_rust
from fluctara.replay.edf import EdfReader


class TcboObserver(Protocol):
    """The TCBO observer surface the validation harness depends on."""

    def push(self, theta: list[float]) -> None:
        """Append one phase vector to the observer window."""

    def compute(self) -> float:
        """Compute ``p_h1`` for the current window."""
        ...

    @property
    def is_conscious(self) -> bool:
        """Whether the latest ``p_h1`` crossed the consciousness threshold."""
        ...


class _RustTcboObserver:
    """Thin Rust-backed adapter over ``RustTCBOObserver``."""

    def __init__(self, n: int, window_size: int) -> None:
        from fluctara_engine import RustTCBOObserver

        self._obs = RustTCBOObserver(n=n, window_size=window_size)

    def push(self, theta: list[float]) -> None:
        self._obs.push(theta)

    def compute(self) -> float:
        return float(self._obs.compute())

    @property
    def is_conscious(self) -> bool:
        return bool(self._obs.is_conscious)


@dataclass(frozen=True)
class TcboValidationReport:
    """Aggregated TCBO ``p_h1`` over a replayed EEG recording plus sanity verdicts."""

    source: str
    n_channels: int
    n_computes: int
    window_size: int
    p_h1_mean: float
    p_h1_min: float
    p_h1_max: float
    conscious_fraction: float
    all_finite: bool
    within_bounds: bool


def _instantaneous_phase(channels: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    """Hilbert instantaneous phase (radians) per channel, shape ``(n_channels, n_samples)``."""
    from scipy.signal import hilbert

    analytic = np.asarray(hilbert(channels, axis=1), dtype=np.complex128)
    phase: npt.NDArray[np.float64] = np.angle(analytic)
    return phase


def validate_tcbo(
    reader: EdfReader,
    *,
    n_channels: int = 8,
    window_size: int = 50,
    hop: int | None = None,
    max_samples: int | None = None,
    observer: TcboObserver | None = None,
) -> TcboValidationReport:
    """Replay ``reader`` through the TCBO observer and aggregate ``p_h1``.

    Parameters
    ----------
    reader : EdfReader
        Open :class:`EdfReader` over an EEG recording.
    n_channels : int
        Channels fused into the phase vector (capped at the file's channel count).
    window_size : int
        Observer window; ``p_h1`` is computed once at least this many phase vectors
        have been pushed.
    hop : int | None
        Samples between successive ``compute`` calls; defaults to ``window_size``.
    max_samples : int | None
        Cap on samples read (``None`` = the whole recording).
    observer : TcboObserver | None
        Injected observer; defaults to the Rust-backed one.

    Returns
    -------
    TcboValidationReport

    Raises
    ------
    ValueError
        If fewer than ``window_size`` samples are available.

    Notes
    -----
    ``RuntimeError`` — If the default (Rust) observer is requested but the engine is
    not built.
    """
    n = min(n_channels, reader.n_signals)
    total = reader.n_samples(0)
    count = total if max_samples is None else min(total, max_samples)
    if count < window_size:
        raise ValueError(f"need at least {window_size} samples, have {count}")
    hop_ = window_size if hop is None else hop

    channels = np.array([reader.read_physical(c, 0, count) for c in range(n)])
    phase = _instantaneous_phase(channels)

    if observer is None:
        _require_rust("validate_tcbo")
        observer = _RustTcboObserver(n, window_size)

    p_values: list[float] = []
    conscious = 0
    all_finite = True
    within_bounds = True
    for sample in range(count):
        observer.push(list(phase[:, sample]))
        if sample + 1 >= window_size and (sample + 1) % hop_ == 0:
            p_h1 = observer.compute()
            p_values.append(p_h1)
            if observer.is_conscious:
                conscious += 1
            if not math.isfinite(p_h1):
                all_finite = False
            if not 0.0 <= p_h1 <= 1.0:
                within_bounds = False

    if not p_values:
        raise ValueError("no p_h1 computed; widen the window or read more samples")

    return TcboValidationReport(
        source=str(reader.header.recording_id or "recording"),
        n_channels=n,
        n_computes=len(p_values),
        window_size=window_size,
        p_h1_mean=sum(p_values) / len(p_values),
        p_h1_min=min(p_values),
        p_h1_max=max(p_values),
        conscious_fraction=conscious / len(p_values),
        all_finite=all_finite,
        within_bounds=within_bounds,
    )
