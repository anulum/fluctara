# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ans
"""ANS targeting — autonomic nervous system protocols via audio entrainment.

LF/HF ratio guides sympathetic/parasympathetic balance.
Parasympathetic activation at 0.1 Hz (6 bpm) resonance frequency
(Lehrer & Gevirtz 2014). Sympathetic engagement via beta-range stimulation.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ANSMode(StrEnum):
    """Autonomic aim of a protocol."""

    PARASYMPATHETIC = "parasympathetic"
    SYMPATHETIC = "sympathetic"
    BALANCED = "balanced"
    VAGAL_TONE = "vagal_tone"
    STRESS_RECOVERY = "stress_recovery"


LF_HF_PARASYMPATHETIC = 0.5  # target LF/HF for parasympathetic dominance


@dataclass
class ANSProtocol:
    """An autonomic protocol: entrainment and carrier in Hz, breaths per minute, minutes."""

    mode: ANSMode
    primary_hz: float
    secondary_hz: float | None
    carrier_hz: float
    breathing_rate_bpm: float
    duration_min: int
    description: str


PROTOCOLS: dict[ANSMode, ANSProtocol] = {
    ANSMode.PARASYMPATHETIC: ANSProtocol(
        ANSMode.PARASYMPATHETIC,
        6.0,
        10.0,
        150,
        6.0,
        20,
        "Low-alpha entrainment + 0.1 Hz breath pacing for vagal activation",
    ),
    ANSMode.SYMPATHETIC: ANSProtocol(
        ANSMode.SYMPATHETIC,
        18.0,
        25.0,
        250,
        12.0,
        15,
        "Beta-range stimulation for alertness and sympathetic engagement",
    ),
    ANSMode.BALANCED: ANSProtocol(
        ANSMode.BALANCED,
        10.0,
        14.0,
        200,
        8.0,
        20,
        "Alpha-SMR band for balanced ANS tone",
    ),
    ANSMode.VAGAL_TONE: ANSProtocol(
        ANSMode.VAGAL_TONE,
        4.0,
        7.83,
        120,
        5.5,
        25,
        "Theta entrainment + Schumann resonance carrier for deep vagal tone",
    ),
    ANSMode.STRESS_RECOVERY: ANSProtocol(
        ANSMode.STRESS_RECOVERY,
        8.0,
        6.0,
        180,
        6.0,
        20,
        "Alpha-theta crossover for post-stress recovery",
    ),
}


@dataclass
class HRVMetrics:
    """HRV inputs to protocol selection: RMSSD and SDNN in ms, LF and HF power."""

    rmssd_ms: float
    sdnn_ms: float
    lf_power: float
    hf_power: float

    @property
    def lf_hf_ratio(self) -> float:
        """LF over HF power, with HF floored at 1e-6."""
        return self.lf_power / max(self.hf_power, 1e-6)

    @property
    def parasympathetic_dominant(self) -> bool:
        """Whether LF/HF is below 0.5."""
        return self.lf_hf_ratio < LF_HF_PARASYMPATHETIC


def select_protocol(hrv: HRVMetrics | None = None, goal: str | None = None) -> ANSProtocol:
    """HRV-guided protocol selection. Falls back to goal if no HRV."""
    if hrv is not None:
        if hrv.lf_hf_ratio > 2.0:
            return PROTOCOLS[ANSMode.STRESS_RECOVERY]
        if hrv.lf_hf_ratio > 1.5:
            return PROTOCOLS[ANSMode.PARASYMPATHETIC]
        if hrv.rmssd_ms < 20:
            return PROTOCOLS[ANSMode.VAGAL_TONE]
        return PROTOCOLS[ANSMode.BALANCED]

    mode_map = {
        "calm": ANSMode.PARASYMPATHETIC,
        "relax": ANSMode.PARASYMPATHETIC,
        "focus": ANSMode.SYMPATHETIC,
        "energy": ANSMode.SYMPATHETIC,
        "balance": ANSMode.BALANCED,
        "recovery": ANSMode.STRESS_RECOVERY,
        "vagal": ANSMode.VAGAL_TONE,
    }
    mode = mode_map.get(goal or "", ANSMode.BALANCED)
    return PROTOCOLS[mode]


def get_protocol(mode: ANSMode) -> ANSProtocol:
    """Return the protocol of an autonomic mode."""
    return PROTOCOLS[mode]
