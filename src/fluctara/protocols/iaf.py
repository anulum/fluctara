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

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from fluctara_engine import py_detect_iaf as _rust_detect_iaf
else:
    try:
        from fluctara_engine import py_detect_iaf as _rust_detect_iaf
    except ImportError:
        _rust_detect_iaf = None

_HAS_RUST = _rust_detect_iaf is not None

POPULATION_IAF = 10.0  # Hz — Klimesch 1999
IAF_MIN, IAF_MAX = 7.5, 13.0
AGE_DECLINE = 0.015  # Hz/year after age 20 — Grandy et al. 2013

#: Alpha search band, aperiodic-fit bands, fewest fit bins, minimum peak height (dB), the
#: residual standard deviations the peak must clear, the Welch segment length (s) and the
#: dynamic range below the strongest bin kept before logarithms. Identical to
#: ``fluctara-protocols/src/iaf.rs``.
_ALPHA_LOW, _ALPHA_HIGH = 7.0, 13.0
_FIT_BANDS = ((2.0, 6.0), (14.0, 30.0))
_MIN_FIT_BINS = 4
_MIN_PEAK_DB = 3.0
_SIGMA_FACTOR = 3.0
_SEGMENT_SECONDS = 2.0
_DYNAMIC_RANGE = 1e-12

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
    """Target states; each shifts the entrainment frequency from the IAF by a fixed offset."""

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
    """An individual alpha frequency (Hz) with its confidence and where it came from."""

    iaf_hz: float
    confidence: float
    source: str
    age: int | None = None

    @property
    def bands(self) -> dict[str, tuple[float, float]]:
        """Theta, lower and upper alpha and beta bands in Hz, as fixed ratios of the IAF."""
        return {
            name: (round(self.iaf_hz * lo, 2), round(self.iaf_hz * hi, 2))
            for name, (lo, hi) in BAND_RATIOS.items()
        }


@dataclass
class EntrainmentTarget:
    """A recommended entrainment frequency and carrier (Hz) and duration for a target state."""

    frequency_hz: float
    state: CognitiveState
    carrier_hz: float
    duration_min: int
    rationale: str


def estimate_iaf(age: int, traits: list[str] | None = None) -> IAFProfile:
    """Estimate the IAF from age (rising in childhood, declining after 20) and trait adjustments.

    The result is clamped to the IAF range; confidence is 0.6 with traits and 0.5 without.
    """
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


def _round_half_away(value: float, digits: int) -> float:
    """Round like Rust's ``f64::round`` (halves away from zero) at ``digits`` decimals."""
    scale = 10.0**digits
    return math.copysign(math.floor(abs(value) * scale + 0.5), value) / scale


def _hann(length: int) -> npt.NDArray[np.float64]:
    """Periodic Hann window of ``length`` samples."""
    return 0.5 * (1.0 - np.cos(2.0 * np.pi * np.arange(length) / length))


def _welch_power(
    eeg: npt.NDArray[np.float64], sample_rate: float
) -> tuple[npt.NDArray[np.float64], float]:
    """Welch power spectrum and bin width, as ``welch_power`` in the compiled engine."""
    n = len(eeg)
    raw_segment = _SEGMENT_SECONDS * sample_rate
    if not math.isfinite(raw_segment) or raw_segment > n:
        segment = n + 1
    else:
        samples_per_segment = int(_round_half_away(raw_segment, 0))
        segment = 1 << (max(4, samples_per_segment) - 1).bit_length()
    if n < segment:
        size = 1 << (n - 1).bit_length()
        padded = np.zeros(size)
        padded[:n] = eeg * _hann(n)
        return np.abs(np.fft.rfft(padded)) ** 2, sample_rate / size
    window = _hann(segment)
    total = np.zeros(segment // 2 + 1)
    count = 0
    for start in range(0, n - segment + 1, segment // 2):
        total += np.abs(np.fft.rfft(eeg[start : start + segment] * window)) ** 2
        count += 1
    return total / count, sample_rate / segment


def _detect_iaf_python(
    eeg: npt.NDArray[np.floating[Any]], sample_rate: float
) -> tuple[float, float, bool]:
    """Pure-numpy mirror of ``detect_iaf`` in the compiled engine."""
    default = (POPULATION_IAF, 0.3, False)
    samples = np.asarray(eeg, dtype=float)
    if (
        len(samples) < 4
        or not math.isfinite(sample_rate)
        or sample_rate <= 0.0
        or not bool(np.all(np.isfinite(samples)))
    ):
        return default
    power, resolution = _welch_power(samples, sample_rate)
    if not math.isfinite(resolution) or resolution <= 0.0:
        return default
    half = len(power)
    alpha_start_f = _ALPHA_LOW / resolution
    alpha_end_f = _ALPHA_HIGH / resolution
    if not math.isfinite(alpha_start_f) or not math.isfinite(alpha_end_f):
        return default
    start = math.ceil(alpha_start_f)
    end = math.floor(alpha_end_f)
    if start >= half or end >= half or start >= end:
        return default
    if float(np.mean(power[start : end + 1])) < 1e-20:
        return default
    power = np.fmax(power, float(power.max()) * _DYNAMIC_RANGE)
    freqs = np.arange(half) * resolution
    fit = np.zeros(half, dtype=bool)
    for lo, hi in _FIT_BANDS:
        fit |= (freqs >= lo) & (freqs <= hi)
    fit[0] = False
    if int(fit.sum()) < _MIN_FIT_BINS:
        return default
    x = np.log10(freqs[fit])
    y = np.log10(power[fit])
    mx, my = float(x.mean()), float(y.mean())
    sxx = float(np.sum((x - mx) ** 2))
    slope = float(np.sum((x - mx) * (y - my))) / sxx if sxx > 0 else 0.0
    intercept = my - slope * mx
    residual_sd_db = 10.0 * math.sqrt(float(np.mean((y - intercept - slope * x) ** 2)))
    bins = np.arange(start, end + 1)
    background = intercept + slope * np.log10(bins * resolution)
    heights = 10.0 * (np.log10(power[start : end + 1]) - background)
    peak = int(np.argmax(heights))
    peak_db = float(heights[peak])
    threshold = max(_MIN_PEAK_DB, _SIGMA_FACTOR * residual_sd_db)
    if peak in (0, len(bins) - 1) or peak_db < threshold:
        return default
    left, right = float(heights[peak - 1]), float(heights[peak + 1])
    curvature = left - 2.0 * peak_db + right
    offset = 0.5 * (left - right) / curvature if curvature < 0.0 else 0.0
    confidence = min(0.95, 0.5 + peak_db / 20.0)
    return (
        _round_half_away((start + peak + offset) * resolution, 2),
        _round_half_away(confidence, 3),
        True,
    )


def detect_iaf_from_eeg(
    eeg_data: npt.NDArray[np.floating[Any]], sample_rate: float = 256.0
) -> IAFProfile:
    """Alpha peak above the aperiodic (1/f) background in 7–13 Hz.

    The spectrum averages 2-second Hann-windowed segments (Welch); the background is a
    log-log line fitted over 2–6 and 14–30 Hz; the IAF is the alpha bin rising most
    above it, refined by a parabola, and counts only as a peak inside the band at least
    3 dB and three residual standard deviations high. Without one — or when
    ``sample_rate`` is non-positive/non-finite or any sample is non-finite — the result
    is the population 10 Hz, source ``"default"``. Delegates to Rust ``py_detect_iaf``
    when the compiled extension is available, falling back to an identical numpy
    implementation.
    """
    if _HAS_RUST:
        peak_hz, confidence, detected = _rust_detect_iaf(eeg_data.tolist(), sample_rate)
    else:
        peak_hz, confidence, detected = _detect_iaf_python(eeg_data, sample_rate)
    return IAFProfile(peak_hz, confidence, "eeg_measured" if detected else "default")


def recommend(profile: IAFProfile, state: CognitiveState) -> EntrainmentTarget:
    """Recommend IAF plus the state's offset (at least 0.5 Hz), a carrier and a duration."""
    offset = STATE_OFFSETS[state]
    target = max(0.5, profile.iaf_hz + offset)
    return EntrainmentTarget(
        frequency_hz=round(target, 2),
        state=state,
        carrier_hz=200 if target > 5 else 100,
        duration_min=30 if state == CognitiveState.SLEEP else 20,
        rationale=f"IAF {profile.iaf_hz} Hz {'+' if offset >= 0 else ''}{offset} for {state.value}",
    )
