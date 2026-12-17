# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Theta Gamma
"""Theta-gamma coupling — phase-amplitude coupling for memory and cognition.

Theta (4–8 Hz) temporal organisation; gamma (30–100 Hz) local computation.
PAC is measured via the scale-invariant Tort et al. (2010) 18-bin
Kullback–Leibler Modulation Index alongside the raw Canolty et al. (2006)
Mean Vector Length (``raw_mvl``). Coupling supports memory encoding/retrieval
(Lisman & Jensen, Neuron 2013).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from fluctara_engine import py_measure_pac as _rust_measure_pac
else:
    try:
        from fluctara_engine import py_measure_pac as _rust_measure_pac
    except ImportError:
        _rust_measure_pac = None

_HAS_RUST = _rust_measure_pac is not None


class CouplingMode(StrEnum):
    """Cognitive aim of a theta–gamma protocol; each has its own frequency configuration."""

    MEMORY_ENCODING = "memory_encoding"
    MEMORY_RETRIEVAL = "memory_retrieval"
    WORKING_MEMORY = "working_memory"
    ATTENTION = "attention"
    CREATIVITY = "creativity"


CONFIGS: dict[CouplingMode, dict[str, Any]] = {
    CouplingMode.MEMORY_ENCODING: {
        "theta_hz": 6.0,
        "gamma_hz": 40.0,
        "strength": 0.8,
        "carrier_hz": 250,
        "duration_min": 30,
    },
    CouplingMode.MEMORY_RETRIEVAL: {
        "theta_hz": 5.0,
        "gamma_hz": 35.0,
        "strength": 0.7,
        "carrier_hz": 240,
        "duration_min": 20,
    },
    CouplingMode.WORKING_MEMORY: {
        "theta_hz": 6.5,
        "gamma_hz": 45.0,
        "strength": 0.85,
        "carrier_hz": 260,
        "duration_min": 25,
    },
    CouplingMode.ATTENTION: {
        "theta_hz": 7.0,
        "gamma_hz": 40.0,
        "strength": 0.6,
        "carrier_hz": 250,
        "duration_min": 20,
    },
    CouplingMode.CREATIVITY: {
        "theta_hz": 5.5,
        "gamma_hz": 30.0,
        "strength": 0.5,
        "carrier_hz": 200,
        "duration_min": 25,
    },
}


TORT_MI_PHASE_BINS = 18
"""Number of equal-width (20 deg) phase bins for Tort et al. (2010) Modulation Index."""


@dataclass
class PACResult:
    """Theta-phase to gamma-amplitude coupling of a signal, with the two band powers."""

    modulation_index: float
    preferred_phase: float
    coupling_strength: float
    theta_power: float
    gamma_power: float
    raw_mvl: float = 0.0


def _raised_cosine_band_weights(
    freqs: npt.NDArray[np.float64], lo: float, hi: float
) -> npt.NDArray[np.float64]:
    """Smooth raised-cosine band-pass weights matching ``fluctara-protocols/src/pac.rs``."""
    if hi <= lo:
        return np.zeros_like(freqs, dtype=float)
    bw = hi - lo
    base_tw = min(0.10 * bw, 2.0)
    tw_lo = min(base_tw, 0.5 * lo) if lo > 0.0 else 0.0
    tw_hi = base_tw

    if tw_lo <= 0.0:
        low_gain = np.where(freqs >= lo, 1.0, 0.0)
    else:
        t_lo = np.clip((freqs - (lo - tw_lo)) / (2.0 * tw_lo), 0.0, 1.0)
        low_gain = 0.5 * (1.0 - np.cos(math.pi * t_lo))

    t_hi = np.clip((freqs - (hi - tw_hi)) / (2.0 * tw_hi), 0.0, 1.0)
    high_gain = 0.5 * (1.0 + np.cos(math.pi * t_hi))
    result: npt.NDArray[np.float64] = low_gain * high_gain
    return result


def measure_pac(
    eeg_data: npt.NDArray[np.floating[Any]],
    sample_rate: float = 256.0,
    theta_band: tuple[float, float] = (4, 8),
    gamma_band: tuple[float, float] = (30, 100),
) -> PACResult:
    """Phase-amplitude coupling via Tort et al. (2010) MI and Canolty et al. (2006) raw MVL.

    Delegates to Rust ``py_measure_pac`` when the compiled extension is
    available, falling back to a bit-compatible NumPy implementation otherwise.
    ``modulation_index`` and ``coupling_strength`` report the scale-invariant
    Tort et al. (2010) 18-bin Kullback-Leibler Modulation Index in ``[0, 1]``
    rounded to six decimals; ``raw_mvl`` preserves the amplitude-unnormalised
    Canolty et al. (2006) Mean Vector Length. Because finite-length uncoupled
    noise carries a small positive bias (e.g. 1024-sample white noise has median
    MI around 0.0014 and 95th percentile around 0.0027; 4096 samples fall to
    median ~0.0004 and 95th percentile ~0.0006), values near 0.001 on short
    windows should not be taken as coupling without a longer window or surrogate
    control. Fewer than eight samples, a non-positive or non-finite
    ``sample_rate``, or any non-finite sample or band edge return an all-zero
    :class:`PACResult`.
    """
    if _HAS_RUST:
        mi, pref, cs, tp, gp, raw_mvl = _rust_measure_pac(
            eeg_data.tolist(), sample_rate, theta_band, gamma_band
        )
        return PACResult(mi, pref, cs, tp, gp, raw_mvl)

    samples = np.asarray(eeg_data, dtype=float)
    n = len(samples)
    if (
        n < 8
        or not math.isfinite(sample_rate)
        or sample_rate <= 0.0
        or not bool(np.all(np.isfinite(samples)))
        or not all(math.isfinite(v) for v in (*theta_band, *gamma_band))
    ):
        return PACResult(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    fft_size = 1 << (n - 1).bit_length()
    padded = np.zeros(fft_size, dtype=float)
    padded[:n] = samples
    freqs = np.fft.fftfreq(fft_size, d=1.0 / sample_rate)
    spectrum = np.fft.fft(padded)

    def _analytic_band(lo: float, hi: float) -> npt.NDArray[np.complex128]:
        analytic = np.zeros_like(spectrum)
        weights = _raised_cosine_band_weights(freqs, lo, hi)
        pos_mask = (freqs > 0.0) & (weights > 0.0)
        analytic[pos_mask] = 2.0 * weights[pos_mask] * spectrum[pos_mask]
        if lo <= 0.0 <= hi and weights[0] > 0.0:
            analytic[0] = weights[0] * spectrum[0]
        return np.fft.ifft(analytic)[:n]

    theta_analytic = _analytic_band(*theta_band)
    gamma_analytic = _analytic_band(*gamma_band)

    theta_norm = np.abs(theta_analytic)
    gamma_amp = np.abs(gamma_analytic)
    theta_power = float(np.mean(theta_norm**2))
    gamma_power = float(np.mean(gamma_amp**2))
    theta_floor = max(1e-12 * math.sqrt(theta_power), 1e-30)

    valid = theta_norm > theta_floor
    z_sum = (
        complex(np.sum((theta_analytic[valid] / theta_norm[valid]) * gamma_amp[valid]))
        if bool(np.any(valid))
        else 0j
    )
    raw_mvl = float(abs(z_sum) / n)
    preferred_phase = float(np.angle(z_sum))

    tort_mi = 0.0
    if theta_power > 0.0 and gamma_power > 1e-24 * theta_power and bool(np.any(valid)):
        phases = np.angle(theta_analytic[valid])
        bins = np.clip(
            np.floor((phases + math.pi) / (2.0 * math.pi) * TORT_MI_PHASE_BINS).astype(int),
            0,
            TORT_MI_PHASE_BINS - 1,
        )
        counts = np.bincount(bins, minlength=TORT_MI_PHASE_BINS)
        if bool(np.all(counts > 0)):
            amp_sums = np.bincount(bins, weights=gamma_amp[valid], minlength=TORT_MI_PHASE_BINS)
            mean_amps = amp_sums / counts
            amp_total = float(np.sum(mean_amps))
            probs = mean_amps / max(amp_total, 1e-30)
            nz = probs[probs > 0.0]
            entropy = -float(np.sum(nz * np.log(nz)))
            max_entropy = math.log(TORT_MI_PHASE_BINS)
            tort_mi = max(0.0, min(1.0, (max_entropy - entropy) / max_entropy))

    mi_rounded = round(tort_mi, 6)
    return PACResult(
        modulation_index=mi_rounded,
        preferred_phase=round(preferred_phase, 4),
        coupling_strength=mi_rounded,
        theta_power=theta_power,
        gamma_power=gamma_power,
        raw_mvl=raw_mvl,
    )


def get_config(mode: CouplingMode) -> dict[str, Any]:
    """Return a copy of a coupling mode's frequency configuration."""
    return dict(CONFIGS[mode])
