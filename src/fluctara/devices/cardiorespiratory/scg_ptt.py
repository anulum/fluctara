# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sternal SCG R–AO Interval, PPG Pulse Arrival Time (PAT) & True Vascular PTT
"""Sternal Seismocardiography (SCG) ``R–AO`` interval, PPG ``PAT``, and true vascular ``PTT``.

Distinguishes the three systolic time intervals rigorously:

- **``R–AO`` interval (PEP surrogate):** ``t_AO − t_R`` from ECG R-peak to sternal
  dorsoventral MEMS aortic-valve opening peak (shorter than conventional ECG
  Q-onset Pre-Ejection Period by the electromechanical Q–R interval).
- **Pulse Arrival Time (``PAT``):** ``t_PPG_foot − t_R`` from ECG R-peak to
  distal photoplethysmography intersecting-tangent systolic foot
  (``PAT = PEP + PTT``).
- **True vascular Pulse Transit Time (``PTT``):** ``t_PPG_foot − t_AO`` computed
  beat-by-beat when simultaneous sternal SCG and distal PPG waveforms are supplied,
  isolating arterial wave transit from pre-ejection sympathetic timing.

References
----------
- Mukkamala, R., Hahn, J.-O., Inan, O. T., Mestha, L. K., Kim, C.-S., Töreyin, H.,
  & Kyal, S. (2015). Toward ubiquitous blood pressure monitoring via pulse transit
  time: Theory and practice. *IEEE Transactions on Biomedical Engineering*, 62(8),
  1879–1901. doi:10.1109/TBME.2015.2441951
- Sherwood, A., Allen, M. T., Fahrenberg, J., Kelsey, R. M., Lovallo, W. R., &
  van Doornen, L. J. P. (1990). Methodological guidelines for impedance
  cardiography. *Psychophysiology*, 27(1), 1–23.
  doi:10.1111/j.1469-8986.1990.tb02171.x
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

MIN_R_AO_MS = 30.0
"""Minimum physiological ECG R-peak to sternal SCG AO peak interval in milliseconds."""

MAX_R_AO_MS = 220.0
"""Maximum physiological ECG R-peak to sternal SCG AO peak interval in milliseconds."""

MIN_PAT_MS = 50.0
"""Minimum physiological Pulse Arrival Time (ECG R-peak to distal PPG foot) in milliseconds."""

MAX_PAT_MS = 500.0
"""Maximum physiological Pulse Arrival Time (ECG R-peak to distal PPG foot) in milliseconds."""

MIN_PTT_MS = 20.0
"""Minimum physiological true vascular Pulse Transit Time (SCG AO to PPG foot) in milliseconds."""

MAX_PTT_MS = 450.0
"""Maximum physiological true vascular Pulse Transit Time (SCG AO to PPG foot) in milliseconds."""


@dataclass(frozen=True)
class ScgRAoResult:
    """Beat-by-beat sternal SCG ``R–AO`` interval (PEP surrogate) extraction summary.

    Notes
    -----
    Conventional Pre-Ejection Period (PEP) is measured from ECG Q-wave onset to
    aortic-valve opening (Sherwood et al., 1990). Measuring from the ECG R-peak
    yields the ``R–AO`` interval, which is shorter than Q-onset PEP by the
    electromechanical Q–R duration.

    Attributes
    ----------
    r_ao_ms_per_beat : tuple[float, ...]
        Valid ``R–AO = (t_AO − t_R) * 1000`` intervals in milliseconds.
    median_r_ao_ms : float
        Median ``R–AO`` interval across paired beats in milliseconds.
    paired_beats : int
        Count of R-peaks successfully paired with a sternal SCG ``AO`` peak.
    rejected_beats : int
        Count of R-peaks rejected (out-of-bounds window or flat SCG segment).
    """

    r_ao_ms_per_beat: tuple[float, ...]
    median_r_ao_ms: float
    paired_beats: int
    rejected_beats: int


@dataclass(frozen=True)
class PatResult:
    """Beat-by-beat ECG R-peak to distal PPG Pulse Arrival Time (``PAT``) summary.

    Notes
    -----
    ``PAT = t_PPG_foot − t_R`` includes pre-ejection mechanical delay as well as
    arterial wave transit (``PAT = PEP + PTT``; Mukkamala et al., 2015).

    Attributes
    ----------
    pat_ms_per_beat : tuple[float, ...]
        Valid ``PAT = (t_PPG_foot − t_R) * 1000`` intervals in milliseconds.
    median_pat_ms : float
        Median ``PAT`` across paired beats in milliseconds.
    paired_beats : int
        Count of R-peaks successfully paired with a distal PPG systolic foot.
    rejected_beats : int
        Count of R-peaks rejected (out-of-bounds window or missing systolic upstroke).
    """

    pat_ms_per_beat: tuple[float, ...]
    median_pat_ms: float
    paired_beats: int
    rejected_beats: int


@dataclass(frozen=True)
class TruePttResult:
    """Beat-by-beat sternal SCG ``AO`` to distal PPG foot true vascular ``PTT`` summary.

    Notes
    -----
    Removes the pre-ejection interval by timing arterial pulse transit directly
    from sternal aortic-valve opening (``t_AO``) to distal PPG intersecting-tangent
    systolic foot (``t_PPG_foot``): ``PTT = t_PPG_foot − t_AO`` (Mukkamala et al.,
    2015).

    Attributes
    ----------
    ptt_ms_per_beat : tuple[float, ...]
        Valid ``PTT = (t_PPG_foot − t_AO) * 1000`` intervals in milliseconds.
    median_ptt_ms : float
        Median true vascular ``PTT`` across jointly paired beats in milliseconds.
    paired_beats : int
        Count of beats yielding valid paired ``t_AO`` and ``t_PPG_foot`` within
        ``[MIN_PTT_MS, MAX_PTT_MS]``.
    rejected_beats : int
        Count of beats rejected because either landmark failed or ``t_PPG_foot − t_AO``
        fell outside physiological bounds.
    """

    ptt_ms_per_beat: tuple[float, ...]
    median_ptt_ms: float
    paired_beats: int
    rejected_beats: int


def _validate_r_peaks_and_signal(
    ecg_r_peak_times_s: Sequence[float],
    waveform: Sequence[float],
    *,
    sampling_rate_hz: float,
    signal_name: str,
) -> tuple[tuple[float, ...], np.ndarray]:
    """Validate strictly increasing non-negative R-peaks and finite waveform samples."""
    if not math.isfinite(sampling_rate_hz) or sampling_rate_hz <= 0.0:
        raise ValueError("sampling_rate_hz must be positive and finite.")
    if not ecg_r_peak_times_s:
        raise ValueError("At least one ECG R-peak timestamp is required.")
    r_peaks: list[float] = []
    prev_t = -math.inf
    for t_val in ecg_r_peak_times_s:
        t_f = float(t_val)
        if not math.isfinite(t_f) or t_f < 0.0 or t_f <= prev_t:
            raise ValueError(
                "ecg_r_peak_times_s must be finite, non-negative, and strictly increasing."
            )
        r_peaks.append(t_f)
        prev_t = t_f
    if len(waveform) < 4:
        raise ValueError(f"{signal_name} must contain at least 4 samples.")
    arr = np.asarray(waveform, dtype=np.float64)
    if not np.all(np.isfinite(arr)):
        raise ValueError(f"{signal_name} samples must be finite numbers.")
    return tuple(r_peaks), arr


def _locate_beat_ao_time_s(
    t_r: float,
    scg_arr: np.ndarray,
    sampling_rate_hz: float,
) -> float | None:
    """Return sternal SCG aortic-opening peak timestamp ``t_AO`` for one R-peak, or ``None``."""
    n = len(scg_arr)
    start_idx = int(math.ceil((t_r + MIN_R_AO_MS / 1000.0) * sampling_rate_hz))
    end_idx = int(math.floor((t_r + MAX_R_AO_MS / 1000.0) * sampling_rate_hz))
    if start_idx < 0 or end_idx >= n or end_idx <= start_idx:
        return None
    window = scg_arr[start_idx : end_idx + 1]
    peak_offset = int(np.argmax(window))
    if float(window[peak_offset]) <= float(np.mean(window)) + 1e-12:
        return None
    return (start_idx + peak_offset) / sampling_rate_hz


def _locate_beat_ppg_foot_time_s(
    t_r: float,
    ppg_arr: np.ndarray,
    sampling_rate_hz: float,
) -> float | None:
    """Return distal PPG intersecting-tangent systolic foot timestamp ``t_foot``, or ``None``."""
    n = len(ppg_arr)
    start_idx = int(math.floor(t_r * sampling_rate_hz))
    end_idx = int(math.floor((t_r + MAX_PAT_MS / 1000.0) * sampling_rate_hz))
    if start_idx < 0 or end_idx >= n or (end_idx - start_idx) < 2:
        return None
    window = ppg_arr[start_idx : end_idx + 1]
    slopes = np.diff(window) * sampling_rate_hz
    max_slope_rel = int(np.argmax(slopes))
    max_slope = float(slopes[max_slope_rel])
    if max_slope <= 1e-12:
        return None
    y_min = float(np.min(window[: max_slope_rel + 1]))
    t_slope = (start_idx + max_slope_rel + 0.5) / sampling_rate_hz
    y_mid = 0.5 * float(window[max_slope_rel] + window[max_slope_rel + 1])
    t_foot = t_slope - (y_mid - y_min) / max_slope
    pat_ms = (t_foot - t_r) * 1000.0
    if not (MIN_PAT_MS <= pat_ms <= MAX_PAT_MS):
        return None
    return t_foot


def extract_scg_r_ao_interval(
    ecg_r_peak_times_s: Sequence[float],
    scg_z_g: Sequence[float],
    *,
    sampling_rate_hz: float,
) -> ScgRAoResult:
    """Extract sternal SCG aortic-valve opening ``R–AO`` interval (PEP surrogate).

    Parameters
    ----------
    ecg_r_peak_times_s : Sequence[float]
        Strictly increasing ECG R-peak timestamps in seconds.
    scg_z_g : Sequence[float]
        Dorsoventral sternal MEMS acceleration waveform in ``g``.
    sampling_rate_hz : float
        Positive finite sampling frequency in hertz.

    Returns
    -------
    ScgRAoResult
        Beat-by-beat and median ``R–AO`` interval in milliseconds.

    Raises
    ------
    ValueError
        When inputs are malformed or zero R-peaks yield a valid SCG ``AO`` pairing.
    """
    r_peaks, arr = _validate_r_peaks_and_signal(
        ecg_r_peak_times_s, scg_z_g, sampling_rate_hz=sampling_rate_hz, signal_name="scg_z_g"
    )
    r_ao_ms_list: list[float] = []
    rejected = 0

    for t_r in r_peaks:
        t_ao = _locate_beat_ao_time_s(t_r, arr, sampling_rate_hz)
        if t_ao is None:
            rejected += 1
            continue
        r_ao_ms_list.append((t_ao - t_r) * 1000.0)

    if not r_ao_ms_list:
        raise ValueError("No valid sternal SCG AO peak could be paired to the supplied R-peaks.")

    return ScgRAoResult(
        r_ao_ms_per_beat=tuple(r_ao_ms_list),
        median_r_ao_ms=float(np.median(np.asarray(r_ao_ms_list, dtype=np.float64))),
        paired_beats=len(r_ao_ms_list),
        rejected_beats=rejected,
    )


def extract_pulse_arrival_time(
    ecg_r_peak_times_s: Sequence[float],
    ppg_signal: Sequence[float],
    *,
    sampling_rate_hz: float,
) -> PatResult:
    """Compute ECG R-peak to distal PPG intersecting-tangent foot Pulse Arrival Time (``PAT``).

    Parameters
    ----------
    ecg_r_peak_times_s : Sequence[float]
        Strictly increasing ECG R-peak timestamps in seconds.
    ppg_signal : Sequence[float]
        Distal photoplethysmography waveform (finger, ear, or wrist).
    sampling_rate_hz : float
        Positive finite sampling frequency in hertz.

    Returns
    -------
    PatResult
        Beat-by-beat and median ``PAT = t_PPG_foot − t_R`` in milliseconds.

    Raises
    ------
    ValueError
        When inputs are malformed or zero beats pair inside ``[50.0, 500.0] ms``.
    """
    r_peaks, arr = _validate_r_peaks_and_signal(
        ecg_r_peak_times_s, ppg_signal, sampling_rate_hz=sampling_rate_hz, signal_name="ppg_signal"
    )
    pats: list[float] = []
    rejected = 0

    for t_r in r_peaks:
        t_foot = _locate_beat_ppg_foot_time_s(t_r, arr, sampling_rate_hz)
        if t_foot is None:
            rejected += 1
            continue
        pats.append((t_foot - t_r) * 1000.0)

    if not pats:
        raise ValueError("No valid PPG systolic foot could be paired to the supplied R-peaks.")

    return PatResult(
        pat_ms_per_beat=tuple(pats),
        median_pat_ms=float(np.median(np.asarray(pats, dtype=np.float64))),
        paired_beats=len(pats),
        rejected_beats=rejected,
    )


def extract_scg_ppg_pulse_transit_time(
    ecg_r_peak_times_s: Sequence[float],
    scg_z_g: Sequence[float],
    ppg_signal: Sequence[float],
    *,
    sampling_rate_hz: float,
) -> TruePttResult:
    """Compute true vascular Pulse Transit Time ``PTT = t_PPG_foot − t_AO`` beat-by-beat.

    Pairs each ECG R-peak simultaneously with its sternal SCG aortic-opening peak
    (``t_AO``) and distal PPG intersecting-tangent systolic foot (``t_PPG_foot``)
    to remove pre-ejection delay from the arterial transit measurement.

    Parameters
    ----------
    ecg_r_peak_times_s : Sequence[float]
        Strictly increasing ECG R-peak timestamps in seconds.
    scg_z_g : Sequence[float]
        Dorsoventral sternal MEMS acceleration waveform in ``g``.
    ppg_signal : Sequence[float]
        Simultaneously sampled distal PPG waveform matching ``scg_z_g`` length.
    sampling_rate_hz : float
        Positive finite common sampling frequency in hertz.

    Returns
    -------
    TruePttResult
        Beat-by-beat and median true vascular ``PTT`` in milliseconds.

    Raises
    ------
    ValueError
        When inputs are malformed, waveforms differ in length, or zero beats
        yield a valid paired ``PTT = t_PPG_foot − t_AO`` in ``[20.0, 450.0] ms``.
    """
    r_peaks, scg_arr = _validate_r_peaks_and_signal(
        ecg_r_peak_times_s, scg_z_g, sampling_rate_hz=sampling_rate_hz, signal_name="scg_z_g"
    )
    _, ppg_arr = _validate_r_peaks_and_signal(
        ecg_r_peak_times_s, ppg_signal, sampling_rate_hz=sampling_rate_hz, signal_name="ppg_signal"
    )
    if len(scg_arr) != len(ppg_arr):
        raise ValueError("scg_z_g and ppg_signal must have equal length for joint PTT pairing.")

    ptts: list[float] = []
    rejected = 0
    for t_r in r_peaks:
        t_ao = _locate_beat_ao_time_s(t_r, scg_arr, sampling_rate_hz)
        t_foot = _locate_beat_ppg_foot_time_s(t_r, ppg_arr, sampling_rate_hz)
        if t_ao is None or t_foot is None:
            rejected += 1
            continue
        ptt_ms = (t_foot - t_ao) * 1000.0
        if not (MIN_PTT_MS <= ptt_ms <= MAX_PTT_MS):
            rejected += 1
            continue
        ptts.append(ptt_ms)

    if not ptts:
        raise ValueError(
            "No beat yielded both a valid SCG AO peak and distal PPG foot within PTT bounds."
        )

    return TruePttResult(
        ptt_ms_per_beat=tuple(ptts),
        median_ptt_ms=float(np.median(np.asarray(ptts, dtype=np.float64))),
        paired_beats=len(ptts),
        rejected_beats=rejected,
    )
