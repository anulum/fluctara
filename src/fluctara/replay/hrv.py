# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — HRV Validation Harness
"""Validate FLUCTARA's Rust HRV analyser against recorded ECG.

Recover R-R intervals from a WFDB recording and feed the caller's
:class:`HrvDsp` or the same compiled analyser used by the live loop.
:class:`HrvValidationReport` applies the same numeric checks to the
result and to metrics imported from an earlier analysis.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from fluctara.biometrics.processing import BiometricsAnalyzer, _require_rust
from fluctara.replay._numbers import number_at
from fluctara.replay.ecg import detect_rr_intervals
from fluctara.replay.wfdb import WfdbReader

_MIN_BEATS = 20
_MIN_PLAUSIBLE_HR = 20.0
_MAX_PLAUSIBLE_HR = 300.0


class HrvDsp(Protocol):
    """The HRV analyser surface the validation harness depends on."""

    def add_rr_interval(self, rr_ms: float) -> None:
        """Append one R-R interval (ms) to the analyser buffer."""

    def analyze(self) -> Mapping[str, object] | None:
        """Return the current HRV metrics, or ``None`` if under-determined."""


class _RustHrvDsp:
    """Thin Rust-backed adapter over :class:`BiometricsAnalyzer`."""

    def __init__(self) -> None:
        self._analyzer = BiometricsAnalyzer()

    def add_rr_interval(self, rr_ms: float) -> None:
        self._analyzer.add_rr_interval(rr_ms)

    def analyze(self) -> Mapping[str, object] | None:
        return self._analyzer.analyze_hrv()


@dataclass(frozen=True)
class HrvValidationReport:
    """HRV metrics recovered from a recording plus sanity verdicts."""

    source: str
    signal_label: str
    n_beats: int
    sample_rate: float
    mean_hr_bpm: float
    rmssd_ms: float
    sdnn_ms: float
    hf_power: float
    lf_hf_ratio: float
    all_finite: bool
    within_bounds: bool

    @classmethod
    def from_metrics(
        cls,
        metrics: Mapping[str, object],
        *,
        source: str,
        signal_label: str,
        n_beats: int,
        sample_rate: float,
    ) -> HrvValidationReport:
        """Check analyser readings against the replay limits and retain their provenance.

        Parameters
        ----------
        metrics : Mapping[str, object]
            Mean heart rate, RMSSD, SDNN, HF power and LF/HF from an analysis.
        source : str
            Name of the source recording.
        signal_label : str
            ECG channel name.
        n_beats : int
            Number of detected beats in the source window.
        sample_rate : float
            Sampling rate of the recording in hertz.

        Returns
        -------
        HrvValidationReport
            The five readings and their verdicts. A non-finite reading fails both checks.

        Notes
        -----
        A missing reading raises ``KeyError``. Text, booleans and null readings
        raise ``ValueError``. The caller supplies the recording metadata.
        """
        mean_hr = number_at(metrics, "mean_hr_bpm")
        rmssd = number_at(metrics, "rmssd_ms")
        sdnn = number_at(metrics, "sdnn_ms")
        hf_power = number_at(metrics, "hf_power")
        lf_hf = number_at(metrics, "lf_hf_ratio")

        values = (mean_hr, rmssd, sdnn, hf_power, lf_hf)
        all_finite = all(math.isfinite(value) for value in values)
        within_bounds = (
            all_finite
            and rmssd > 0.0
            and sdnn > 0.0
            and hf_power >= 0.0
            and lf_hf >= 0.0
            and _MIN_PLAUSIBLE_HR <= mean_hr <= _MAX_PLAUSIBLE_HR
        )

        return cls(
            source=source,
            signal_label=signal_label,
            n_beats=n_beats,
            sample_rate=sample_rate,
            mean_hr_bpm=mean_hr,
            rmssd_ms=rmssd,
            sdnn_ms=sdnn,
            hf_power=hf_power,
            lf_hf_ratio=lf_hf,
            all_finite=all_finite,
            within_bounds=within_bounds,
        )


def validate_hrv(
    reader: WfdbReader,
    *,
    signal: int = 0,
    max_samples: int | None = None,
    dsp: HrvDsp | None = None,
) -> HrvValidationReport:
    """Recover R-R intervals from ``reader`` and validate the HRV metrics.

    Twenty detected beats supply nineteen intervals. The reported count
    describes the recording window, even when the analyser retains fewer
    intervals in its own buffer.

    Parameters
    ----------
    reader : WfdbReader
        Open :class:`WfdbReader` over an ECG record.
    signal : int
        ECG channel to analyse.
    max_samples : int | None
        Cap on samples read (``None`` = the whole record).
    dsp : HrvDsp | None
        Optional analyser. The default uses the compiled engine.

    Returns
    -------
    HrvValidationReport

    Raises
    ------
    ValueError
        If fewer than ``_MIN_BEATS`` beats are detected or the analyser returns no
        metrics.

    Notes
    -----
    ``RuntimeError`` — If the default (Rust) analyser is requested but the engine is
    not built.
    """
    sample_rate = reader.sample_rate(signal)
    total = reader.n_samples(signal)
    count = total if max_samples is None else min(total, max_samples)
    ecg = reader.read_physical(signal, 0, count)
    rr = detect_rr_intervals(ecg, sample_rate)
    # Each adjacent pair contributes one interval. An empty series cannot
    # distinguish no peaks from a single peak.
    n_beats = int(rr.size) + 1
    if n_beats < _MIN_BEATS:
        count_text = "fewer than 2" if rr.size == 0 else f"only {n_beats}"
        raise ValueError(f"{count_text} beats detected; need at least {_MIN_BEATS}")

    if dsp is None:
        _require_rust("validate_hrv")
        dsp = _RustHrvDsp()
    for interval in rr:
        dsp.add_rr_interval(float(interval))
    metrics = dsp.analyze()
    if metrics is None:
        raise ValueError("HRV analyser returned no metrics")

    return HrvValidationReport.from_metrics(
        metrics,
        source=reader.header.record_name,
        signal_label=reader.signal_labels[signal],
        n_beats=n_beats,
        sample_rate=sample_rate,
    )
