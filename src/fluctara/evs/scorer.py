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

if TYPE_CHECKING:
    from fluctara_engine import RustEVSScorer
else:
    try:
        from fluctara_engine import RustEVSScorer
    except ImportError:
        RustEVSScorer = None

_HAS_RUST = RustEVSScorer is not None

WINDOW_SECONDS_RANGE = (0.5, 30.0)
"""Shortest and longest scoring window, in seconds."""
UPDATE_INTERVAL_MS_RANGE = (100, 60_000)
"""Shortest and longest time between two scores, in milliseconds."""
ARTIFACT_THRESHOLD_UV_RANGE = (1.0, 10_000.0)
"""Lowest and highest amplitude that can mark a window as an artefact, in microvolts."""
MAX_WINDOW_SAMPLES = 131_072
"""Longest window in samples: 30 s at 4096 Hz, rounded up to the power of two of the FFT."""
MAX_BATCH_SAMPLES = 65_536
"""Most voltages that one request or one socket message may carry."""
MAX_BASELINE_SECONDS = 600
"""Longest resting baseline; it is kept whole in memory until it is finalised."""


def _require_rust(name: str) -> None:
    if not _HAS_RUST:
        raise RuntimeError(f"{name} requires the compiled Rust extension")


def _within(name: str, value: object, limits: tuple[float, float], unit: str) -> None:
    """Refuse a setting that is no number or lies outside ``limits``.

    The engine reserves memory for the whole window when it is built, and a request it cannot
    serve ends the process, so the limits are checked before it is called.
    """
    low, high = limits
    # The comparison refuses NaN too, and a whole number that no float can hold.
    if isinstance(value, bool) or not isinstance(value, int | float) or not low <= value <= high:
        raise ValueError(f"{name} must be a number from {low:g} to {high:g} {unit}")


class EVSScorer:
    """Streaming EVS scorer: EEG samples in, scored windows out.

    A snapshot appears only when the window is full, the update interval has elapsed, a
    target is set and the window is not rejected as an artifact. A target between 13 and
    15 Hz is scored against the 12–15 Hz SMR sub-band, which overlaps alpha and beta.
    Calls are serialised by an internal lock, so one scorer may be shared across threads.

    The sample rate is fixed when the scorer is built. :meth:`retune` rebuilds it for another
    rate, but only while it holds no sample, so a baseline or a scored window is never
    silently discarded.
    """

    def __init__(
        self,
        sample_rate: float = 256.0,
        window_seconds: float = 5.0,
        update_interval_ms: int = 500,
        artifact_threshold_uv: float = 150.0,
    ):
        """Build a scorer; the configuration is fixed for its lifetime.

        Parameters
        ----------
        sample_rate : float
            Sampling frequency in hertz.
        window_seconds : float
            Length of the scoring window in seconds, within :data:`WINDOW_SECONDS_RANGE`.
        update_interval_ms : int
            Time between score updates in milliseconds, within :data:`UPDATE_INTERVAL_MS_RANGE`.
        artifact_threshold_uv : float
            Amplitude threshold for artefact detection in microvolts, within
            :data:`ARTIFACT_THRESHOLD_UV_RANGE`.

        Notes
        -----
        ``RuntimeError`` — If the compiled Rust extension is not installed.
        ``ValueError`` — If a setting lies outside its range, or the window would hold more
        than :data:`MAX_WINDOW_SAMPLES` samples at this rate.
        """
        _require_rust("EVSScorer")
        _within("window_seconds", window_seconds, WINDOW_SECONDS_RANGE, "s")
        _within("update_interval_ms", update_interval_ms, UPDATE_INTERVAL_MS_RANGE, "ms")
        _within("artifact_threshold_uv", artifact_threshold_uv, ARTIFACT_THRESHOLD_UV_RANGE, "µV")
        # One account's scorer is shared across request threads, and batch scoring
        # releases the GIL in Rust, so every engine call is serialised here.
        self._lock = threading.RLock()
        self._window_seconds = window_seconds
        self._update_interval_ms = update_interval_ms
        self._artifact_threshold_uv = artifact_threshold_uv
        self._sample_rate = float(sample_rate)
        self._samples_added = 0
        self._collecting_baseline = False
        self._baseline_samples = 0
        self._engine = self._build_engine(sample_rate)

    def _build_engine(self, sample_rate: float) -> RustEVSScorer:
        """Build a compiled scorer at ``sample_rate`` with this scorer's settings."""
        if sample_rate * self._window_seconds > MAX_WINDOW_SAMPLES:
            raise ValueError(
                f"a window of {self._window_seconds:g} s holds more than {MAX_WINDOW_SAMPLES} "
                "samples at this sample rate"
            )
        return RustEVSScorer(
            sample_rate=sample_rate,
            window_seconds=self._window_seconds,
            update_interval_ms=self._update_interval_ms,
            artifact_threshold_uv=self._artifact_threshold_uv,
        )

    @property
    def sample_rate(self) -> float:
        """Return the sample rate, in hertz, the scorer reads its samples at."""
        with self._lock:
            return self._sample_rate

    @property
    def samples_added(self) -> int:
        """Return how many samples (baseline and scored) were added since the last reset."""
        with self._lock:
            return self._samples_added

    @property
    def window_seconds(self) -> float:
        """Return the scored window length in seconds."""
        return self._window_seconds

    @property
    def update_interval_ms(self) -> int:
        """Return the minimum interval between snapshots in milliseconds."""
        return self._update_interval_ms

    @property
    def artifact_threshold_uv(self) -> float:
        """Return the peak amplitude, in microvolts, above which a window is an artifact."""
        return self._artifact_threshold_uv

    def sibling(self, sample_rate: float) -> EVSScorer:
        """Build an independent scorer with these settings and target at ``sample_rate``.

        The new scorer holds no sample and no baseline: a baseline belongs to the stream it
        was measured on, so another stream must not be scored against it.

        Parameters
        ----------
        sample_rate : float
            The rate, in hertz, of the stream the new scorer reads.

        Returns
        -------
        EVSScorer
            A fresh scorer; feeding it never touches this one.
        """
        with self._lock:
            target = self._engine.target_hz
        scorer = EVSScorer(
            sample_rate=sample_rate,
            window_seconds=self._window_seconds,
            update_interval_ms=self._update_interval_ms,
            artifact_threshold_uv=self._artifact_threshold_uv,
        )
        if target is not None:
            scorer.set_target(target)
        return scorer

    def retune(self, sample_rate: float) -> None:
        """Rebuild the scorer for ``sample_rate``, keeping its target and baseline collection.

        Parameters
        ----------
        sample_rate : float
            Sampling frequency in hertz.

        Raises
        ------
        RuntimeError
            If the scorer holds any sample: changing the rate would discard it silently.
        """
        rate = float(sample_rate)
        with self._lock:
            if rate == self._sample_rate:
                return
            if self._samples_added:
                raise RuntimeError("an EVS scorer that holds samples cannot change its sample rate")
            target = self._engine.target_hz
            engine = self._build_engine(rate)
            if target is not None:
                engine.set_target(target)
            if self._collecting_baseline:
                engine.start_baseline()
            self._engine = engine
            self._sample_rate = rate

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
            self._collecting_baseline = True
            self._baseline_samples = 0

    def add_baseline_sample(self, voltage: float) -> None:
        """Add one sample to the baseline buffer.

        It is ignored unless collection is running, and once the baseline holds
        :data:`MAX_BASELINE_SECONDS`; :meth:`add_baseline_samples` tells the two apart.
        """
        self.add_baseline_samples([voltage])

    def add_baseline_samples(self, voltages: list[float]) -> bool:
        """Add a batch to the baseline buffer, the whole of it or nothing.

        Parameters
        ----------
        voltages : list[float]
            EEG voltages in arrival order; ignored unless collection is running.

        Returns
        -------
        bool
            False when the baseline would become longer than :data:`MAX_BASELINE_SECONDS`.
        """
        with self._lock:
            if self._collecting_baseline:
                total = self._baseline_samples + len(voltages)
                if total > MAX_BASELINE_SECONDS * self._sample_rate:
                    return False
                self._baseline_samples = total
            for voltage in voltages:
                self._engine.add_baseline_sample(voltage)
            self._samples_added += len(voltages)
        return True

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
            self._collecting_baseline = False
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
            if self._collecting_baseline:
                self.add_baseline_samples([voltage])
                return None
            result: _EVSSnapshot | None = self._engine.add_sample(voltage)
            self._samples_added += 1
        return result

    def add_samples(self, voltages: list[float]) -> list[_EVSSnapshot]:
        """Feed a batch of samples and return every snapshot it produced.

        While a baseline is being collected the batch belongs to it, as in
        :meth:`add_baseline_samples`, and there is no snapshot.
        """
        with self._lock:
            if self._collecting_baseline:
                self.add_baseline_samples(voltages)
                return []
            result: list[_EVSSnapshot] = self._engine.add_samples(voltages)
            self._samples_added += len(voltages)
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
            self._samples_added = 0
            self._collecting_baseline = False
            self._baseline_samples = 0
