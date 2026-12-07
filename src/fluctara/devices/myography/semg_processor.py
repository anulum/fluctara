# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Surface Electromyography (sEMG) RMS, MDF/MNF & Advisory Jaw-Clench Flag
"""Surface sEMG envelope, MDF/MNF fatigue metrics, and advisory jaw-clench flag.

Processes caller-supplied ``500–4000 Hz`` surface electromyography streams to
compute windowed RMS envelopes, spectral median frequency (``MDF``) and mean
frequency (``MNF``), whose downward shift indicates muscle fatigue, and an
advisory broadband high-frequency masseter/temporalis jaw-clench contamination
flag that a caller may use to discard concurrent cranial EEG epochs. This flag
is a standalone classification returned by :func:`analyse_semg` and its REST
route; it is **not** wired into the closed-loop EEG controller.

No direct sEMG hardware transport driver is integrated yet; all device
reference profiles therefore carry ``qualification_status="NOT_INTEGRATED"``.

References
----------
- R. Merletti and L. R. Lo Conte, *Surface EMG signal processing during
  isometric contractions*, Journal of Electromyography and Kinesiology
  7(4):241–250 (1997) (spectral median frequency ``MDF`` and mean frequency
  ``MNF`` downward shift as indicators of localised muscle fatigue).
- I. I. Goncharova, D. J. McFarland, T. M. Vaughan, and J. R. Wolpaw, *EMG
  contamination of EEG: spectral and topographical characteristics*, Clinical
  Neurophysiology 114(9):1580–1593 (2003) (frontalis/temporalis/masseter
  broadband cranial EMG spectral contamination above 35 Hz).
- S. D. Muthukumaraswamy, *High-frequency brain activity and muscle artifacts
  in MEG/EEG: a review and recommendations*, Frontiers in Human Neuroscience
  7:138 (2013) (broadband myogenic artifact amplitude and high-frequency power
  ratio separation relative to cortical EEG).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

MIN_SEMG_RATE_HZ = 500.0
"""Minimum permitted sEMG sampling frequency in hertz."""

MAX_SEMG_RATE_HZ = 4000.0
"""Maximum permitted sEMG sampling frequency in hertz."""

DEFAULT_JAW_CLENCH_RMS_UV = 45.0
"""Default demeaned sEMG RMS amplitude threshold (microvolts) for the advisory jaw-clench flag.

Set above typical relaxed facial/masseter baseline (~5–20 µV RMS) and within
the active cranial EMG contamination regime documented by Goncharova et al.
(2003) and Muthukumaraswamy (2013).
"""

DEFAULT_JAW_CLENCH_HF_RATIO = 0.35
"""Minimum ``[35, 250] Hz`` power fraction required for the advisory jaw-clench flag.

Separates broadband cranial myogenic activity (Goncharova et al., 2003;
Muthukumaraswamy, 2013) from high-amplitude low-frequency motion drift.
"""


@dataclass(frozen=True)
class SemgDeviceProfile:
    """Reference hardware descriptor for an open surface sEMG sensor family.

    Attributes
    ----------
    profile_id : str
        Stable lowercase identifier.
    display_name : str
        Human-readable sEMG sensor family name.
    nominal_rate_hz : float
        Nominal sEMG sampling frequency in hertz.
    transport : str
        Target local acquisition transport (caller-supplied analysis only until integrated).
    qualification_status : str
        Honest integration status (``"NOT_INTEGRATED"`` for analysis-only contracts).
    """

    profile_id: str
    display_name: str
    nominal_rate_hz: float
    transport: str
    qualification_status: str = "NOT_INTEGRATED"


SEMG_DEVICE_PROFILES: tuple[SemgDeviceProfile, ...] = (
    SemgDeviceProfile(
        profile_id="delsys_trigno",
        display_name="Delsys Trigno Wireless Biofeedback sEMG",
        nominal_rate_hz=2000.0,
        transport="caller_supplied_samples_only",
    ),
    SemgDeviceProfile(
        profile_id="cometa_waveplus",
        display_name="Cometa Wave Plus Wireless sEMG",
        nominal_rate_hz=2000.0,
        transport="caller_supplied_samples_only",
    ),
    SemgDeviceProfile(
        profile_id="noraxon_ultium",
        display_name="Noraxon Ultium Wireless sEMG",
        nominal_rate_hz=2000.0,
        transport="caller_supplied_samples_only",
    ),
    SemgDeviceProfile(
        profile_id="myoware_2_ble_serial",
        display_name="MyoWare 2.0 Surface EMG (WebSerial / BLE)",
        nominal_rate_hz=1000.0,
        transport="caller_supplied_samples_only",
    ),
    SemgDeviceProfile(
        profile_id="plux_shimmer_emg",
        display_name="PLUX biosignalsplux / Shimmer3 EMG",
        nominal_rate_hz=1000.0,
        transport="caller_supplied_samples_only",
    ),
)
"""Open surface sEMG hardware reference profiles (caller-supplied analysis only)."""


@dataclass(frozen=True)
class SemgAnalysisResult:
    """Computed sEMG RMS envelope, MDF/MNF fatigue metrics, and advisory jaw-clench flag.

    Attributes
    ----------
    rms_uv : float
        Overall demeaned sEMG root-mean-square amplitude in microvolts.
    envelope_rms_uv : tuple[float, ...]
        Chunked windowed RMS envelope in microvolts.
    median_frequency_hz : float
        Spectral median frequency (``MDF``) dividing ``[20, 500] Hz`` power in half.
    mean_frequency_hz : float
        Spectral mean frequency (``MNF``), i.e. power-weighted mean frequency across
        ``[20, 500] Hz``.
    jaw_clench_veto : bool
        Advisory jaw-clench contamination flag: ``True`` when RMS amplitude and
        broadband high-frequency power ratio exceed masseter/temporalis clench
        thresholds so callers may discard concurrent cranial EEG epochs. Not wired
        into the closed-loop EEG controller.
    high_freq_power_ratio : float
        Ratio of ``[35, 250] Hz`` myogenic band power to ``[1, 250] Hz`` total power.
    veto_reason : str
        Stable machine-readable classification label for the advisory jaw-clench flag.
    """

    rms_uv: float
    envelope_rms_uv: tuple[float, ...]
    median_frequency_hz: float
    mean_frequency_hz: float
    jaw_clench_veto: bool
    high_freq_power_ratio: float
    veto_reason: str


def analyse_semg(
    samples_uv: Sequence[float],
    *,
    sampling_rate_hz: float,
    window_ms: float = 50.0,
    jaw_clench_rms_threshold_uv: float = DEFAULT_JAW_CLENCH_RMS_UV,
) -> SemgAnalysisResult:
    """Compute sEMG RMS envelope, MDF/MNF frequencies, and advisory jaw-clench flag.

    Computes median frequency (``MDF``) and mean frequency (``MNF``), whose
    downward shift indicates muscle fatigue, together with a standalone advisory
    jaw-clench contamination flag that a caller may use to discard concurrent
    cranial EEG epochs (not wired into the closed-loop EEG controller).

    Parameters
    ----------
    samples_uv : Sequence[float]
        Surface EMG waveform in microvolts (at least 64 finite samples).
    sampling_rate_hz : float
        Sampling rate in hertz within ``[500.0, 4000.0]``.
    window_ms : float
        Positive finite RMS envelope window length in milliseconds (default ``50.0``).
    jaw_clench_rms_threshold_uv : float
        Positive finite RMS threshold in microvolts for the advisory jaw-clench flag.

    Returns
    -------
    SemgAnalysisResult
        RMS amplitude, windowed envelope, MDF/MNF frequencies, and advisory flag.

    Raises
    ------
    ValueError
        When inputs have fewer than 64 samples, non-finite values, out-of-range
        sampling rate, non-positive thresholds, or zero signal variance.
    """
    n = len(samples_uv)
    if n < 64:
        raise ValueError("sEMG waveform must contain at least 64 samples.")
    if not math.isfinite(sampling_rate_hz) or not (
        MIN_SEMG_RATE_HZ <= sampling_rate_hz <= MAX_SEMG_RATE_HZ
    ):
        raise ValueError("sampling_rate_hz must be finite and within [500.0, 4000.0] Hz.")
    if not math.isfinite(window_ms) or window_ms <= 0.0:
        raise ValueError("window_ms must be positive and finite.")
    if not math.isfinite(jaw_clench_rms_threshold_uv) or jaw_clench_rms_threshold_uv <= 0.0:
        raise ValueError("jaw_clench_rms_threshold_uv must be positive and finite.")

    arr = np.asarray(samples_uv, dtype=np.float64)
    if not np.all(np.isfinite(arr)):
        raise ValueError("sEMG waveform samples must be finite numbers.")
    x = arr - float(np.mean(arr))
    if float(np.std(x)) <= 1e-12:
        raise ValueError("sEMG waveform must exhibit non-zero variance.")

    rms_uv = float(np.sqrt(np.mean(x * x)))
    chunk = max(4, min(n, int(round(window_ms * sampling_rate_hz / 1000.0))))
    envelope = tuple(
        float(np.sqrt(np.mean(x[start : start + chunk] ** 2))) for start in range(0, n, chunk)
    )

    windowed = x * np.hanning(n)
    freqs = np.fft.rfftfreq(n, d=1.0 / sampling_rate_hz)
    psd = np.abs(np.fft.rfft(windowed)) ** 2

    upper_emg = min(500.0, 0.45 * sampling_rate_hz)
    emg_mask = (freqs >= 20.0) & (freqs <= upper_emg)
    emg_freqs = freqs[emg_mask]
    emg_psd = psd[emg_mask]
    total_emg = max(float(np.sum(emg_psd)), 1e-30)
    mean_freq = float(np.sum(emg_freqs * emg_psd) / total_emg)
    cum = np.cumsum(emg_psd)
    median_freq = float(np.interp(0.5 * total_emg, cum, emg_freqs))

    upper_hf = min(250.0, 0.45 * sampling_rate_hz)
    hf_power = float(np.sum(psd[(freqs >= 35.0) & (freqs <= upper_hf)]))
    ref_power = max(float(np.sum(psd[(freqs >= 1.0) & (freqs <= upper_hf)])), 1e-30)
    hf_ratio = min(1.0, hf_power / ref_power)

    clench_flag = rms_uv >= jaw_clench_rms_threshold_uv and hf_ratio >= DEFAULT_JAW_CLENCH_HF_RATIO
    flag_reason = (
        "masseter_temporalis_jaw_clench_detected" if clench_flag else "no_myogenic_clench_veto"
    )

    return SemgAnalysisResult(
        rms_uv=rms_uv,
        envelope_rms_uv=envelope,
        median_frequency_hz=median_freq,
        mean_frequency_hz=mean_freq,
        jaw_clench_veto=clench_flag,
        high_freq_power_ratio=hf_ratio,
        veto_reason=flag_reason,
    )
