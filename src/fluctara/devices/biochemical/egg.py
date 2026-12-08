# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Epigastric 0.05 Hz (3 cpm) Electrogastrography (EGG) Extractor
"""Epigastric 0.05 Hz (3 cycles/min) gastric slow-wave EGG spectral analysis.

Extracts dominant slow-wave frequency and bradygastria / normogastria /
tachygastria spectral power fractions across gastric slow-wave bands
``[0.5, 9.0] cpm`` over recordings of at least ``240.0 s`` (4 minutes, providing
``0.25 cpm`` native Rayleigh spectral resolution so Hann main-lobe leakage stays
well below 15 % near the ``2.0`` and ``4.0 cpm`` normogastria edges).

Notes
-----
This module analyses caller-supplied numeric waveforms only and implements no
hardware transport reader, so :data:`EGG_DEVICE_PROFILE` carries
``qualification_status="NOT_INTEGRATED"``.

References
----------
- J. Yin and J. D. Z. Chen, *Electrogastrography: Methodology, Validation and
  Applications*, Journal of Neurogastroenterology and Motility 19(1):5–17 (2013),
  doi:10.5056/jnm.2013.19.1.5 (standard 4-minute running-spectrum window and
  2.0–4.0 cpm normogastria / < 2.0 cpm bradygastria / > 4.0 cpm tachygastria bands).
- H. P. Parkman et al., *Electrogastrography: a document prepared by the gastric
  section of the American Motility Society Clinical GI Motility Testing Task Force*,
  Neurogastroenterology & Motility 15(Suppl. 2):89–102 (2003).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

MIN_EGG_DURATION_S = 240.0
"""Minimum recording duration (240 s = 4 min, 12 normogastric cycles; Yin & Chen, 2013)."""

BRADYGASTRIA_MIN_CPM = 0.5
"""Lower gastric slow-wave spectral bound in cycles per minute."""

NORMOGASTRIA_MIN_CPM = 2.0
"""Lower normogastria boundary in cycles per minute (0.0333 Hz)."""

NORMOGASTRIA_MAX_CPM = 4.0
"""Upper normogastria boundary in cycles per minute (0.0667 Hz)."""

TACHYGASTRIA_MAX_CPM = 9.0
"""Upper gastric slow-wave spectral bound in cycles per minute (0.15 Hz)."""


@dataclass(frozen=True)
class EggDeviceProfile:
    """Reference descriptor for epigastric surface Electrogastrography (EGG)."""

    profile_id: str = "epigastric_egg_3cpm"
    display_name: str = "Epigastric Surface EGG Slow-Wave Acquisition (3 cpm)"
    nominal_rate_hz: float = 4.0
    transport: str = "caller_supplied_waveform_only"
    qualification_status: str = "NOT_INTEGRATED"


EGG_DEVICE_PROFILE = EggDeviceProfile()
"""Hardware reference descriptor for surface epigastric EGG (analysis-only)."""


@dataclass(frozen=True)
class EggAnalysisResult:
    """Gastric slow-wave dominant frequency and band-power regime summary.

    Attributes
    ----------
    dominant_hz : float
        Dominant gastric slow-wave frequency in hertz within ``[0.5/60, 9.0/60] Hz``.
    dominant_cpm : float
        Dominant gastric slow-wave frequency in cycles per minute (``dominant_hz * 60``).
    bradygastria_power_fraction : float
        Normalised spectral power fraction in ``[0.5, 2.0) cpm``.
    normogastria_power_fraction : float
        Normalised spectral power fraction in ``[2.0, 4.0] cpm``.
    tachygastria_power_fraction : float
        Normalised spectral power fraction in ``(4.0, 9.0] cpm``.
    rhythm_regime : str
        Dominant regime classification (``"bradygastria"``, ``"normogastria"``,
        or ``"tachygastria"``).
    """

    dominant_hz: float
    dominant_cpm: float
    bradygastria_power_fraction: float
    normogastria_power_fraction: float
    tachygastria_power_fraction: float
    rhythm_regime: str


def analyse_egg(
    egg_uv: Sequence[float],
    *,
    sampling_rate_hz: float,
) -> EggAnalysisResult:
    """Extract dominant gastric slow-wave frequency and rhythm regime from epigastric EGG.

    Parameters
    ----------
    egg_uv : Sequence[float]
        Epigastric surface EGG waveform in microvolts (at least 240 samples spanning
        at least ``240.0`` seconds for adequate spectral resolution near band edges).
    sampling_rate_hz : float
        Finite sampling rate ``>= 1.0 Hz``.

    Returns
    -------
    EggAnalysisResult
        Dominant frequency (Hz and cpm), band power fractions, and regime label.

    Raises
    ------
    ValueError
        When inputs have fewer than 240 samples, span under 240.0 s, have invalid rate,
        contain non-finite samples, or exhibit zero variance.
    """
    n = len(egg_uv)
    if n < 240:
        raise ValueError("egg_uv waveform must contain at least 240 samples.")
    if not math.isfinite(sampling_rate_hz) or sampling_rate_hz < 1.0:
        raise ValueError("sampling_rate_hz must be finite and >= 1.0 Hz.")
    if n / sampling_rate_hz < MIN_EGG_DURATION_S:
        raise ValueError("egg_uv recording must span at least 240.0 seconds (4 minutes).")

    arr = np.asarray(egg_uv, dtype=np.float64)
    if not np.all(np.isfinite(arr)):
        raise ValueError("egg_uv samples must be finite numbers.")
    x = arr - float(np.mean(arr))
    if float(np.std(x)) <= 1e-12:
        raise ValueError("egg_uv waveform must exhibit non-zero variance.")

    n_fft = 1 << (n * 8 - 1).bit_length()
    windowed = x * np.hanning(n)
    freqs_hz = np.fft.rfftfreq(n_fft, d=1.0 / sampling_rate_hz)
    freqs_cpm = freqs_hz * 60.0
    psd = np.abs(np.fft.rfft(windowed, n=n_fft)) ** 2

    gastric_mask = (freqs_cpm >= BRADYGASTRIA_MIN_CPM) & (freqs_cpm <= TACHYGASTRIA_MAX_CPM)
    g_freqs_hz = freqs_hz[gastric_mask]
    g_freqs_cpm = freqs_cpm[gastric_mask]
    g_psd = psd[gastric_mask]

    peak_idx = int(np.argmax(g_psd))
    dom_hz = float(g_freqs_hz[peak_idx])
    dom_cpm = float(g_freqs_cpm[peak_idx])

    total_power = max(float(np.sum(g_psd)), 1e-30)
    brady_frac = float(np.sum(g_psd[g_freqs_cpm < NORMOGASTRIA_MIN_CPM]) / total_power)
    normo_frac = float(
        np.sum(g_psd[(g_freqs_cpm >= NORMOGASTRIA_MIN_CPM) & (g_freqs_cpm <= NORMOGASTRIA_MAX_CPM)])
        / total_power
    )
    tachy_frac = float(np.sum(g_psd[g_freqs_cpm > NORMOGASTRIA_MAX_CPM]) / total_power)

    if NORMOGASTRIA_MIN_CPM <= dom_cpm <= NORMOGASTRIA_MAX_CPM:
        regime = "normogastria"
    elif dom_cpm < NORMOGASTRIA_MIN_CPM:
        regime = "bradygastria"
    else:
        regime = "tachygastria"

    return EggAnalysisResult(
        dominant_hz=dom_hz,
        dominant_cpm=dom_cpm,
        bradygastria_power_fraction=brady_frac,
        normogastria_power_fraction=normo_frac,
        tachygastria_power_fraction=tachy_frac,
        rhythm_regime=regime,
    )
