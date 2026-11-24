# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Theta Gamma
"""Theta-gamma coupling — phase-amplitude coupling for memory and cognition.

Theta (4–8 Hz) temporal organisation; gamma (30–100 Hz) local computation.
PAC measured via mean vector length (Canolty et al., Nature Neuroscience 2006).
Coupling supports memory encoding/retrieval (Lisman & Jensen, Neuron 2013).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import numpy as np
import numpy.typing as npt

try:
    from fluctara_engine import py_measure_pac as _rust_measure_pac

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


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


@dataclass
class PACResult:
    """Theta-phase to gamma-amplitude coupling of a signal, with the two band powers."""

    modulation_index: float
    preferred_phase: float
    coupling_strength: float
    theta_power: float
    gamma_power: float


def measure_pac(
    eeg_data: npt.NDArray[np.floating[Any]],
    sample_rate: float = 256.0,
    theta_band: tuple[float, float] = (4, 8),
    gamma_band: tuple[float, float] = (30, 100),
) -> PACResult:
    """Phase-amplitude coupling via mean vector length (Canolty et al. 2006).

    Delegates to Rust ``py_measure_pac`` when the compiled extension is
    available, falling back to numpy otherwise. Fewer than eight samples, a
    non-positive or non-finite ``sample_rate``, or any non-finite sample or
    band edge return an all-zero :class:`PACResult`.
    """
    if _HAS_RUST:
        mi, pref, cs, tp, gp = _rust_measure_pac(
            eeg_data.tolist(), sample_rate, theta_band, gamma_band
        )
        return PACResult(mi, pref, cs, tp, gp)

    samples = np.asarray(eeg_data, dtype=float)
    n = len(samples)
    if (
        n < 8
        or not math.isfinite(sample_rate)
        or sample_rate <= 0.0
        or not bool(np.all(np.isfinite(samples)))
        or not all(math.isfinite(v) for v in (*theta_band, *gamma_band))
    ):
        return PACResult(0.0, 0.0, 0.0, 0.0, 0.0)

    freqs = np.fft.fftfreq(n, d=1.0 / sample_rate)
    spectrum = np.fft.fft(samples)

    def _analytic_band(lo: float, hi: float) -> npt.NDArray[np.complex128]:
        mask = (np.abs(freqs) >= lo) & (np.abs(freqs) <= hi)
        filtered = np.zeros_like(spectrum)
        filtered[mask] = spectrum[mask]
        pos_mask = mask & (freqs >= 0)
        analytic = np.zeros_like(spectrum)
        analytic[pos_mask] = 2 * filtered[pos_mask]
        analytic[0] = filtered[0]
        return np.fft.ifft(analytic)

    theta_analytic = _analytic_band(*theta_band)
    gamma_analytic = _analytic_band(*gamma_band)

    theta_phase = np.angle(theta_analytic)
    gamma_amp = np.abs(gamma_analytic)

    z = np.mean(gamma_amp * np.exp(1j * theta_phase))
    mi = float(np.abs(z))

    theta_power = float(np.mean(np.abs(theta_analytic) ** 2))
    gamma_power = float(np.mean(np.abs(gamma_analytic) ** 2))

    return PACResult(
        modulation_index=round(mi, 4),
        preferred_phase=round(float(np.angle(z)), 4),
        coupling_strength=round(min(1.0, mi * 10), 3),
        theta_power=round(theta_power, 2),
        gamma_power=round(gamma_power, 2),
    )


def get_config(mode: CouplingMode) -> dict[str, Any]:
    """Return a copy of a coupling mode's frequency configuration."""
    return dict(CONFIGS[mode])
