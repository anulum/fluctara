# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Iaf
"""Individual Alpha Frequency — EEG-based personalization of entrainment bands.

Population IAF ~10 Hz (Klimesch 1999). Age decline ~0.015 Hz/year after 20
(Grandy et al. 2013). Band boundaries scale relative to IAF.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import numpy as np
import numpy.typing as npt

try:
    from fluctara_engine import py_detect_iaf as _rust_detect_iaf

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False

POPULATION_IAF = 10.0  # Hz — Klimesch 1999
IAF_MIN, IAF_MAX = 7.5, 13.0
AGE_DECLINE = 0.015  # Hz/year after age 20 — Grandy et al. 2013

TRAIT_ADJUSTMENTS = {
    "meditation_experienced": 0.3,
    "athlete": 0.2,
    "anxiety_prone": -0.3,
    "adhd": -0.5,
    "high_cognitive": 0.4,
}

BAND_RATIOS = {
    "theta": (0.4, 0.8),
    "lower_alpha": (0.8, 1.0),
    "upper_alpha": (1.0, 1.2),
    "beta": (1.2, 3.0),
}


class CognitiveState(StrEnum):
    RELAXATION = "relaxation"
    MEDITATION = "meditation"
    FOCUS = "focus"
    CREATIVITY = "creativity"
    SLEEP = "sleep"
    MEMORY = "memory"


STATE_OFFSETS: dict[CognitiveState, float] = {
    CognitiveState.RELAXATION: 0.0,
    CognitiveState.MEDITATION: -2.0,
    CognitiveState.FOCUS: 2.0,
    CognitiveState.CREATIVITY: -1.0,
    CognitiveState.SLEEP: -7.0,
    CognitiveState.MEMORY: 1.0,
}


@dataclass
class IAFProfile:
    iaf_hz: float
    confidence: float
    source: str
    age: int | None = None

    @property
    def bands(self) -> dict[str, tuple[float, float]]:
        return {
            name: (round(self.iaf_hz * lo, 2), round(self.iaf_hz * hi, 2))
            for name, (lo, hi) in BAND_RATIOS.items()
        }


@dataclass
class EntrainmentTarget:
    frequency_hz: float
    state: CognitiveState
    carrier_hz: float
    duration_min: int
    rationale: str


def estimate_iaf(age: int, traits: list[str] | None = None) -> IAFProfile:
    if age < 6:
        iaf = 6.0 + age * 0.5
    elif age < 20:
        iaf = 8.0 + (age - 6) * 0.15
    else:
        iaf = POPULATION_IAF - AGE_DECLINE * (age - 20)
    adjustment = sum(TRAIT_ADJUSTMENTS.get(t, 0) for t in (traits or []))
    iaf = max(IAF_MIN, min(IAF_MAX, iaf + adjustment))
    confidence = 0.6 if traits else 0.5
    return IAFProfile(round(iaf, 2), confidence, "estimated", age)


def detect_iaf_from_eeg(
    eeg_data: npt.NDArray[np.floating[Any]], sample_rate: float = 256.0
) -> IAFProfile:
    """Peak frequency in 7–13 Hz via windowed FFT.

    Delegates to Rust ``py_detect_iaf`` when the compiled extension is
    available, falling back to numpy otherwise.
    """
    if _HAS_RUST:
        peak_hz, confidence, detected = _rust_detect_iaf(eeg_data.tolist(), sample_rate)
        source = "eeg_measured" if detected else "default"
        return IAFProfile(peak_hz, confidence, source)
    freqs = np.fft.rfftfreq(len(eeg_data), d=1.0 / sample_rate)
    power = np.abs(np.fft.rfft(eeg_data * np.hanning(len(eeg_data)))) ** 2
    alpha_mask = (freqs >= 7.0) & (freqs <= 13.0)
    if not np.any(alpha_mask):
        return IAFProfile(POPULATION_IAF, 0.3, "default")
    alpha_power = power[alpha_mask]
    peak_freq = float(freqs[alpha_mask][np.argmax(alpha_power)])
    prominence = float(alpha_power.max() / (alpha_power.mean() + 1e-10))
    confidence = min(0.95, 0.5 + 0.1 * prominence)
    return IAFProfile(round(peak_freq, 2), round(confidence, 3), "eeg_measured")


def recommend(profile: IAFProfile, state: CognitiveState) -> EntrainmentTarget:
    offset = STATE_OFFSETS[state]
    target = max(0.5, profile.iaf_hz + offset)
    return EntrainmentTarget(
        frequency_hz=round(target, 2),
        state=state,
        carrier_hz=200 if target > 5 else 100,
        duration_min=30 if state == CognitiveState.SLEEP else 20,
        rationale=f"IAF {profile.iaf_hz} Hz {'+' if offset >= 0 else ''}{offset} for {state.value}",
    )
