# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — HRV Validation Harness
"""Validate FLUCTARA's Rust HRV analyser against recorded ECG.

Recovers the R-R series from a WFDB ECG recording (via
:func:`~fluctara.replay.ecg.detect_rr_intervals`), feeds it to the same
``RustHRVAnalyzer`` the live loop uses, and checks the metrics (mean HR, RMSSD,
SDNN, HF power, LF/HF) stay in physiological bounds. Like the EEG harness, the
analyser is injected through the :class:`HrvDsp` protocol so the logic is testable
without the Rust engine; the default :class:`_RustHrvDsp` adapter is Rust-gated.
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


def validate_hrv(
    reader: WfdbReader,
    *,
    signal: int = 0,
    max_samples: int | None = None,
    dsp: HrvDsp | None = None,
) -> HrvValidationReport:
    """Recover R-R intervals from ``reader`` and validate the Rust HRV metrics.

    Parameters
    ----------
    reader : WfdbReader
        Open :class:`WfdbReader` over an ECG record.
    signal : int
        ECG channel to analyse.
    max_samples : int | None
        Cap on samples read (``None`` = the whole record).
    dsp : HrvDsp | None
        Injected HRV analyser; defaults to the Rust-backed engine.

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
    if rr.size < _MIN_BEATS:
        raise ValueError(f"only {rr.size} beats detected; need at least {_MIN_BEATS}")

    if dsp is None:
        _require_rust("validate_hrv")
        dsp = _RustHrvDsp()
    for interval in rr:
        dsp.add_rr_interval(float(interval))
    metrics = dsp.analyze()
    if metrics is None:
        raise ValueError("HRV analyser returned no metrics")

    mean_hr = number_at(metrics, "mean_hr_bpm")
    rmssd = number_at(metrics, "rmssd_ms")
    sdnn = number_at(metrics, "sdnn_ms")
    hf_power = number_at(metrics, "hf_power")
    lf_hf = number_at(metrics, "lf_hf_ratio")

    values = (mean_hr, rmssd, sdnn, hf_power, lf_hf)
    all_finite = all(math.isfinite(value) for value in values)
    within_bounds = (
        rmssd > 0.0
        and sdnn > 0.0
        and hf_power >= 0.0
        and lf_hf >= 0.0
        and _MIN_PLAUSIBLE_HR <= mean_hr <= _MAX_PLAUSIBLE_HR
    )

    return HrvValidationReport(
        source=reader.header.record_name,
        signal_label=reader.signal_labels[signal],
        n_beats=int(rr.size) + 1,
        sample_rate=sample_rate,
        mean_hr_bpm=mean_hr,
        rmssd_ms=rmssd,
        sdnn_ms=sdnn,
        hf_power=hf_power,
        lf_hf_ratio=lf_hf,
        all_finite=all_finite,
        within_bounds=within_bounds,
    )
