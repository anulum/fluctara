# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — DSP Validation Harness
"""Validate FLUCTARA's EEG DSP against recorded signals, not just synthetic ones.

The Rust DSP (band powers, peak frequency, artifact classification, IIT Φ_E) is
pinned in its own crate tests against synthetic/oracle inputs. This harness closes
the remaining question — *does it behave on real EEG?* — by replaying a recorded
multi-channel file through the same DSP the live loop uses, aggregating the outputs
and asserting they stay within physical bounds (finite, non-negative band powers;
peak frequency below Nyquist; Φ_E finite and non-negative). It produces a replayable
:class:`DspValidationReport` rather than one confident number.

The DSP is injected through the :class:`EegDsp` protocol so the framing/aggregation
logic is testable without the Rust engine; the default :class:`_RustEegDsp` adapter
(a thin forwarder over :class:`~fluctara.biometrics.processing.BiometricsAnalyzer`)
supplies the real engine and is Rust-gated.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from fluctara.biometrics.processing import BiometricsAnalyzer, _require_rust
from fluctara.replay._numbers import number_at
from fluctara.replay.edf import EdfReader
from fluctara.replay.stream import window_starts

_BANDS = ("delta", "theta", "alpha", "beta", "gamma")


class EegDsp(Protocol):
    """The EEG DSP surface the validation harness depends on."""

    def band_powers(self, window: list[float]) -> Mapping[str, object]:
        """Power per frequency band for a single window."""
        ...

    def peak_frequency(self, window: list[float]) -> float | None:
        """Dominant frequency in hertz, or ``None`` if undefined."""

    def has_artifact(self, window: list[float]) -> bool:
        """Whether the window is flagged as an artifact."""
        ...

    def phi(self, channels: list[list[float]]) -> float:
        """Integrated-information Φ_E over the fused channels."""
        ...


class _RustEegDsp:
    """Thin Rust-backed adapter forwarding to :class:`BiometricsAnalyzer`."""

    def __init__(self, sample_rate: float, window_size: int) -> None:
        self._analyzer = BiometricsAnalyzer(eeg_sample_rate=sample_rate, eeg_window=window_size)

    def band_powers(self, window: list[float]) -> Mapping[str, object]:
        return self._analyzer.eeg_band_powers(window)

    def peak_frequency(self, window: list[float]) -> float | None:
        return self._analyzer.eeg_peak_frequency(window)

    def has_artifact(self, window: list[float]) -> bool:
        return self._analyzer.eeg_has_artifact(window)

    def phi(self, channels: list[list[float]]) -> float:
        return BiometricsAnalyzer.phi_approximation(channels)


@dataclass(frozen=True)
class DspValidationReport:
    """Aggregated DSP outputs over a replayed recording plus sanity verdicts."""

    source: str
    n_windows: int
    window_size: int
    sample_rate: float
    reference_label: str
    phi_labels: tuple[str, ...]
    band_power_means: dict[str, float]
    peak_frequency_mean_hz: float
    peak_frequency_min_hz: float
    peak_frequency_max_hz: float
    artifact_rate: float
    phi_mean: float
    phi_min: float
    phi_max: float
    all_finite: bool
    within_bounds: bool


def validate_eeg(
    reader: EdfReader,
    *,
    reference_signal: int = 0,
    phi_signals: tuple[int, ...] | None = None,
    window_size: int = 256,
    hop: int | None = None,
    max_windows: int | None = None,
    dsp: EegDsp | None = None,
) -> DspValidationReport:
    """Replay ``reader`` through the EEG DSP and aggregate the result.

    Parameters
    ----------
    reader : EdfReader
        Open :class:`EdfReader` over a recording.
    reference_signal : int
        Channel driving band-power / peak / artifact analysis.
    phi_signals : tuple[int, ...] | None
        Channels fused for Φ_E; defaults to the first ``min(4, n_signals)``.
    window_size : int
        Samples per analysis window.
    hop : int | None
        Advance between windows; defaults to ``window_size``.
    max_windows : int | None
        Cap on windows analysed (``None`` = the whole recording).
    dsp : EegDsp | None
        Injected DSP; defaults to the Rust-backed engine (which requires the built
        extension).

    Returns
    -------
    DspValidationReport

    Raises
    ------
    ValueError
        If the reference channel yields no full window.

    Notes
    -----
    ``RuntimeError`` — If the default (Rust) DSP is requested but the engine is not
    built.
    """
    sample_rate = reader.sample_rate(reference_signal)
    hop_ = window_size if hop is None else hop
    starts = window_starts(reader.n_samples(reference_signal), window_size, hop_)
    if len(starts) == 0:
        raise ValueError(
            f"signal {reference_signal} is shorter than one {window_size}-sample window"
        )
    if phi_signals is None:
        phi_signals = tuple(range(min(4, reader.n_signals)))
    if dsp is None:
        _require_rust("validate_eeg")
        dsp = _RustEegDsp(sample_rate, window_size)

    nyquist = sample_rate / 2.0
    band_sums = dict.fromkeys(_BANDS, 0.0)
    peaks: list[float] = []
    phis: list[float] = []
    artifacts = 0
    n_windows = 0
    all_finite = True
    within_bounds = True

    for start in starts:
        if max_windows is not None and n_windows >= max_windows:
            break
        window = reader.read_physical(reference_signal, start, window_size).tolist()
        powers = dsp.band_powers(window)
        for band in _BANDS:
            value = number_at(powers, band)
            band_sums[band] += value
            if not math.isfinite(value):
                all_finite = False
            if value < 0.0:
                within_bounds = False
        peak = dsp.peak_frequency(window)
        if peak is not None:
            peak_value = float(peak)
            peaks.append(peak_value)
            if not math.isfinite(peak_value):
                all_finite = False
            if not 0.0 <= peak_value <= nyquist:
                within_bounds = False
        if dsp.has_artifact(window):
            artifacts += 1
        channels = [reader.read_physical(s, start, window_size).tolist() for s in phi_signals]
        phi = float(dsp.phi(channels))
        phis.append(phi)
        if not math.isfinite(phi):
            all_finite = False
        if phi < 0.0:
            within_bounds = False
        n_windows += 1

    labels = reader.signal_labels
    return DspValidationReport(
        source=str(reader.header.recording_id or "recording"),
        n_windows=n_windows,
        window_size=window_size,
        sample_rate=sample_rate,
        reference_label=labels[reference_signal],
        phi_labels=tuple(labels[s] for s in phi_signals),
        band_power_means={band: band_sums[band] / n_windows for band in _BANDS},
        peak_frequency_mean_hz=(sum(peaks) / len(peaks)) if peaks else 0.0,
        peak_frequency_min_hz=min(peaks) if peaks else 0.0,
        peak_frequency_max_hz=max(peaks) if peaks else 0.0,
        artifact_rate=artifacts / n_windows,
        phi_mean=sum(phis) / len(phis),
        phi_min=min(phis),
        phi_max=max(phis),
        all_finite=all_finite,
        within_bounds=within_bounds,
    )
