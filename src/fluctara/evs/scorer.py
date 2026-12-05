# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EVS Scorer
"""Entrainment Verification Score (EVS) scorer — thin wrapper around the Rust EVSScorer.

Baseline capture, per-sample streaming scoring, snapshots/history and the
session summary all run in Rust; this class only marshals types.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fluctara_engine import _BaselineReport, _EVSBaseline, _EVSSessionSummary, _EVSSnapshot

try:
    from fluctara_engine import RustEVSScorer

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


def _require_rust(name: str) -> None:
    if not _HAS_RUST:
        raise RuntimeError(f"{name} requires the compiled Rust extension")


class EVSScorer:
    """Streaming EVS scorer: EEG samples in, scored windows out.

    A snapshot appears only when the window is full, the update interval has elapsed, a
    target is set and the window is not rejected as an artifact. A target between 13 and
    15 Hz is scored against the 12–15 Hz SMR sub-band, which overlaps alpha and beta.
    Calls are serialised by an internal lock, so one scorer may be shared across threads.
    """

    def __init__(
        self,
        sample_rate: float = 256.0,
        window_seconds: float = 5.0,
        update_interval_ms: int = 500,
        artifact_threshold_uv: float = 150.0,
    ):
        """Build a scorer; the configuration is fixed for its lifetime.

        Raises
        ------
        RuntimeError
            If the compiled Rust extension is not installed.
        """
        _require_rust("EVSScorer")
        # One account's scorer is shared across request threads, and batch scoring
        # releases the GIL in Rust, so every engine call is serialised here.
        self._lock = threading.RLock()
        self._engine = RustEVSScorer(
            sample_rate=sample_rate,
            window_seconds=window_seconds,
            update_interval_ms=update_interval_ms,
            artifact_threshold_uv=artifact_threshold_uv,
        )

    def set_target(self, hz: float) -> None:
        """Set the target frequency and clear snapshots and counters, keeping the baseline."""
        with self._lock:
            self._engine.set_target(hz)

    @property
    def target_hz(self) -> float | None:
        """Return the target frequency, or ``None`` before one is set."""
        with self._lock:
            result: float | None = self._engine.target_hz
        return result

    def start_baseline(self) -> None:
        """Begin collecting a resting baseline, discarding any previous buffer."""
        with self._lock:
            self._engine.start_baseline()

    def add_baseline_sample(self, voltage: float) -> None:
        """Add one sample to the baseline buffer; ignored unless collection is running."""
        with self._lock:
            self._engine.add_baseline_sample(voltage)

    def finalize_baseline(self) -> _EVSBaseline | None:
        """End baseline collection and return its band powers on a session window's scale.

        Each baseline window is checked against non-finite samples, the configured
        peak-to-peak amplitude threshold, and excess kurtosis (> 5.0); only clean
        windows are averaged. Returns ``None`` (keeping any earlier baseline) when
        fewer than one second of samples was collected or fewer than half of the
        evaluated windows are clean; inspect :meth:`last_baseline_report` for window
        counts and the caller-safe refusal reason.
        """
        with self._lock:
            result: _EVSBaseline | None = self._engine.finalize_baseline()
        return result

    def last_baseline_report(self) -> _BaselineReport | None:
        """Return window acceptance/rejection counts and refusal reason from the last baseline."""
        with self._lock:
            result: _BaselineReport | None = self._engine.last_baseline_report()
        return result

    @property
    def has_baseline(self) -> bool:
        """Return whether a baseline has been finalised."""
        with self._lock:
            result: bool = self._engine.has_baseline
        return result

    def add_sample(self, voltage: float) -> _EVSSnapshot | None:
        """Feed one sample and return a snapshot when it completes a scored window.

        ``None`` also covers baseline collection, an unelapsed interval, a partial window,
        a missing target and an artifact; only an artifact raises :attr:`artifact_count`.
        """
        with self._lock:
            result: _EVSSnapshot | None = self._engine.add_sample(voltage)
        return result

    def add_samples(self, voltages: list[float]) -> list[_EVSSnapshot]:
        """Feed a batch of samples and return every snapshot it produced."""
        with self._lock:
            result: list[_EVSSnapshot] = self._engine.add_samples(voltages)
        return result

    def latest_snapshot(self) -> _EVSSnapshot | None:
        """Return the most recent snapshot, or ``None`` before any was produced."""
        with self._lock:
            result: _EVSSnapshot | None = self._engine.latest_snapshot()
        return result

    def history(self, n: int = 50) -> list[_EVSSnapshot]:
        """Return the last ``n`` retained snapshots (at least the most recent 7,200 are kept)."""
        with self._lock:
            result: list[_EVSSnapshot] = self._engine.history(n)
        return result

    @property
    def snapshot_count(self) -> int:
        """Return how many snapshots the session has produced, retained or not."""
        with self._lock:
            result: int = self._engine.snapshot_count
        return result

    @property
    def artifact_count(self) -> int:
        """Return how many windows were rejected as artifacts."""
        with self._lock:
            result: int = self._engine.artifact_count
        return result

    def session_summary(self, duration_s: float) -> _EVSSessionSummary:
        """Summarise the session over a caller-supplied duration, recorded unchecked.

        With no snapshots the summary is all zeros and grade ``F``.
        """
        with self._lock:
            result: _EVSSessionSummary = self._engine.session_summary(duration_s)
        return result

    def reset(self) -> None:
        """Clear everything, including the target and the baseline."""
        with self._lock:
            self._engine.reset()
