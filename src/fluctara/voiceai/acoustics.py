# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice acoustic biomarker extraction
"""Real acoustic biomarker extraction from a raw audio buffer.

Pure NumPy/SciPy implementations of the voice biomarkers that the voiceai
engine previously synthesised with ``np.random``. These are genuine
measurements computed from the signal:

- **pitch** — short-time fundamental frequency via normalised autocorrelation
  (Boersma-style), median-aggregated over voiced frames.
- **jitter** — mean absolute period-to-period F0 perturbation, relative to the
  mean period (local jitter, dimensionless 0..1).
- **shimmer** — mean absolute cycle-to-cycle amplitude perturbation, relative to
  the mean amplitude (local shimmer, dimensionless 0..1).
- **HNR** — harmonics-to-noise ratio in dB from the autocorrelation peak,
  ``10·log10(r / (1 - r))``.
- **pause ratio** — fraction of frames whose energy sits below an adaptive
  silence threshold (energy-based voice-activity detection).
- **speaking rate** — syllable-nucleus rate from peaks of the smoothed amplitude
  envelope (an envelope-based syllable estimator), in syllables per second.

This is the portable Python floor of the analysis; the compiled Rust extension
(`fluctara_engine.py_analyze_voice`) is the fast path for pitch/jitter/shimmer/
HNR. Both compute the same quantities — neither fabricates.

The functions never raise on degenerate input: silence, DC, or buffers too short
to contain a pitch period yield zeros (an honest "no measurement"), never a
plausible-looking invented value.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt
from scipy.signal import find_peaks

# Human voice fundamental frequency search band (Hz). Covers low male to high
# female/child phonation; lags outside this band are ignored for pitch.
_F0_MIN_HZ = 60.0
_F0_MAX_HZ = 500.0

# Short-time framing for F0 / amplitude tracking.
_FRAME_MS = 40.0
_HOP_MS = 20.0

# A frame is "voiced" when its peak normalised autocorrelation clears this.
_VOICING_THRESHOLD = 0.45


@dataclass(frozen=True)
class VoiceAcoustics:
    """Measured acoustic biomarkers. Relative jitter/shimmer are dimensionless."""

    pitch_hz: float
    pitch_std_hz: float
    jitter_rel: float
    shimmer_rel: float
    hnr_db: float
    voiced_fraction: float


def _as_float_array(
    samples: list[float] | npt.NDArray[np.floating[Any]],
) -> npt.NDArray[np.float64]:
    arr = np.asarray(samples, dtype=np.float64)
    if arr.ndim != 1:
        arr = arr.reshape(-1)
    # Remove DC so autocorrelation reflects periodicity, not offset.
    if arr.size:
        arr = arr - float(np.mean(arr))
    return arr


def _frame_signal(arr: npt.NDArray[np.float64], frame: int, hop: int) -> npt.NDArray[np.float64]:
    """Return a (n_frames, frame) view-like matrix; empty if signal too short."""
    if arr.size < frame or frame <= 0 or hop <= 0:
        return np.empty((0, max(frame, 1)), dtype=np.float64)
    n_frames = 1 + (arr.size - frame) // hop
    idx = np.arange(frame)[None, :] + hop * np.arange(n_frames)[:, None]
    framed: npt.NDArray[np.float64] = arr[idx]
    return framed


def _autocorr_pitch(frame: npt.NDArray[np.float64], sr: float) -> tuple[float, float]:
    """F0 (Hz) and peak normalised autocorrelation for one frame.

    Returns (0.0, 0.0) when the frame is unvoiced or too short for the band.
    """
    n = frame.size
    energy = float(np.dot(frame, frame))
    if energy <= 1e-12 or n < 8:
        return 0.0, 0.0
    # Full autocorrelation via FFT; keep non-negative lags.
    spec = np.fft.rfft(frame, n=2 * n)
    acf = np.fft.irfft(spec * np.conj(spec))[:n]
    r0 = acf[0]
    if r0 <= 1e-12:
        return 0.0, 0.0
    min_lag = max(1, int(sr / _F0_MAX_HZ))
    max_lag = min(n - 1, int(sr / _F0_MIN_HZ))
    if max_lag <= min_lag:
        return 0.0, 0.0
    band = acf[min_lag : max_lag + 1]
    k = int(np.argmax(band))
    lag = min_lag + k
    r_peak = float(acf[lag] / r0)
    if r_peak < _VOICING_THRESHOLD or lag <= 0:
        return 0.0, 0.0
    return sr / lag, r_peak


def analyze(samples: list[float] | npt.NDArray[np.floating[Any]], sr: float) -> VoiceAcoustics:
    """Compute pitch / jitter / shimmer / HNR from a raw mono audio buffer."""
    arr = _as_float_array(samples)
    frame = int(sr * _FRAME_MS / 1000.0)
    hop = int(sr * _HOP_MS / 1000.0)
    frames = _frame_signal(arr, frame, hop)
    if frames.shape[0] == 0:
        return VoiceAcoustics(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    # Light Hann window per frame to reduce edge leakage in the autocorrelation.
    window = np.hanning(frame)
    f0s: list[float] = []
    rpeaks: list[float] = []
    amps: list[float] = []
    for i in range(frames.shape[0]):
        f0, rpk = _autocorr_pitch(frames[i] * window, sr)
        if f0 > 0.0:
            f0s.append(f0)
            rpeaks.append(rpk)
            amps.append(float(np.sqrt(np.mean(frames[i] ** 2))))

    n_total = frames.shape[0]
    voiced_fraction = len(f0s) / n_total if n_total else 0.0
    if len(f0s) < 2:
        # Not enough voiced frames to derive perturbation measures honestly.
        pitch = float(np.median(f0s)) if f0s else 0.0
        hnr = _hnr_from_rpeaks(rpeaks)
        return VoiceAcoustics(
            round(pitch, 2), 0.0, 0.0, 0.0, round(hnr, 2), round(voiced_fraction, 3)
        )

    f0_arr = np.asarray(f0s)
    periods = 1.0 / f0_arr
    amp_arr = np.asarray(amps)
    pitch = float(np.median(f0_arr))
    pitch_std = float(np.std(f0_arr))
    jitter = _relative_perturbation(periods)
    shimmer = _relative_perturbation(amp_arr)
    hnr = _hnr_from_rpeaks(rpeaks)
    return VoiceAcoustics(
        round(pitch, 2),
        round(pitch_std, 2),
        round(jitter, 5),
        round(shimmer, 5),
        round(hnr, 2),
        round(voiced_fraction, 3),
    )


def _relative_perturbation(series: npt.NDArray[np.float64]) -> float:
    """Mean absolute first-difference relative to the mean (local jitter/shimmer)."""
    mean = float(np.mean(series))
    if mean <= 1e-12 or series.size < 2:
        return 0.0
    return float(np.mean(np.abs(np.diff(series))) / mean)


def _hnr_from_rpeaks(rpeaks: list[float]) -> float:
    """HNR (dB) from the median voiced autocorrelation peak: 10·log10(r/(1-r))."""
    if not rpeaks:
        return 0.0
    r = float(np.median(rpeaks))
    r = min(max(r, 1e-6), 1.0 - 1e-6)
    return 10.0 * float(np.log10(r / (1.0 - r)))


def _amplitude_envelope(
    arr: npt.NDArray[np.float64], sr: float
) -> tuple[npt.NDArray[np.float64], float]:
    """Smoothed RMS envelope (per-hop) and the hop duration in seconds."""
    frame = max(1, int(sr * _FRAME_MS / 1000.0))
    hop = max(1, int(sr * _HOP_MS / 1000.0))
    frames = _frame_signal(arr, frame, hop)
    if frames.shape[0] == 0:
        return np.empty(0), hop / sr
    env = np.sqrt(np.mean(frames**2, axis=1))
    return env, hop / sr


def pause_ratio(samples: list[float] | npt.NDArray[np.floating[Any]], sr: float) -> float:
    """Fraction of the signal below an adaptive silence threshold (energy VAD)."""
    arr = _as_float_array(samples)
    env, _ = _amplitude_envelope(arr, sr)
    if env.size == 0:
        return 0.0
    peak = float(np.percentile(env, 95))
    if peak <= 1e-9:
        return 1.0  # effectively silent
    # Silence = below 15% of the robust peak (a conventional VAD floor).
    threshold = 0.15 * peak
    return round(float(np.mean(env < threshold)), 3)


def speaking_rate_sps(samples: list[float] | npt.NDArray[np.floating[Any]], sr: float) -> float:
    """Syllable-nucleus rate (syllables/second) from envelope peaks.

    An envelope-based syllable estimator: count prominent peaks in the smoothed
    amplitude envelope, separated by at least ~120 ms (no human sustains >~8
    syllables/s), above an adaptive prominence floor.
    """
    arr = _as_float_array(samples)
    env, hop_s = _amplitude_envelope(arr, sr)
    if env.size < 3 or hop_s <= 0:
        return 0.0
    duration_s = env.size * hop_s
    if duration_s <= 0:
        return 0.0
    peak = float(np.percentile(env, 95))
    if peak <= 1e-9:
        return 0.0
    min_distance = max(1, int(round(0.120 / hop_s)))  # >=120 ms between nuclei
    peaks, _ = find_peaks(
        env,
        height=0.20 * peak,
        prominence=0.10 * peak,
        distance=min_distance,
    )
    return round(len(peaks) / duration_s, 2)
