# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice acoustic biomarker extraction
"""Real acoustic biomarker extraction from a raw audio buffer.

Pure NumPy/SciPy implementations matching ``fluctara-signal/src/voice_analysis.rs``:

- **pitch** — framed YIN (de Cheveigné & Kawahara 2002, *JASA*
  111(4):1917–1930) across ``55–600 Hz`` on ``80 ms`` frames (``20 ms`` hop,
  ``~4.4`` periods at ``55 Hz``), median-aggregated over voiced frames.
- **HNR** — Boersma (1993, *Proc. IFA* 17:97–110) Hann window-corrected
  normalised autocorrelation ``r_x(τ) = r_a(τ) / r_w(τ)`` evaluated around each
  voiced frame's YIN fundamental period, reporting ``10·log10(r / (1 - r))``
  from the median voiced frame peak.
- **jitter / shimmer** — local relative cycle-to-cycle period jitter and
  DC-free dominant-excursion cycle peak shimmer (after zero-phase ``12 Hz``
  sub-audio baseline removal), pooled across all contiguous voiced stretches
  via local-``T0(t)`` parabolic pulse tracking (Farrús et al. 2007), never
  pairing across unvoiced pauses or re-seeds. Matches Praat 6.1.38
  ``Get shimmer (local)`` closely on sine, Rosenberg glottal-flow derivative,
  two-lobe, and formant-filtered vowel waveforms while tracking true per-cycle
  amplitude directly on discontinuous sawtooth stitches.
- **pause ratio** — fraction of frames whose energy sits below an adaptive
  silence threshold (energy-based voice-activity detection).
- **speaking rate** — syllable-nucleus rate from peaks of the smoothed amplitude
  envelope (an envelope-based syllable estimator), in syllables per second.

Degenerate inputs (silence, DC, non-finite values, or buffers too short to
contain a pitch period) yield honest zeros, never invented values.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt
from scipy.signal import find_peaks, lfilter

# Human voice fundamental frequency search band (Hz), covering low bass humming
# (55 Hz) through soprano / child phonation (600 Hz).
_F0_MIN_HZ = 55.0
_F0_MAX_HZ = 600.0

# Analysis framing: 80 ms holds ~4.4 periods at 55 Hz (Boersma 1993 §2 >= 3-4.5 periods).
_FRAME_MS = 80.0
_HOP_MS = 20.0

# Envelope framing for pause ratio and syllable-nucleus speaking rate.
_ENV_FRAME_MS = 40.0
_ENV_HOP_MS = 20.0

# YIN CMNDF thresholds (de Cheveigné & Kawahara 2002 §III.D).
_YIN_THRESHOLD = 0.15
_YIN_UNVOICED_CUTOFF = 0.5

# Voiced-stretch cycle tracker parameters matching fluctara-signal/src/voice_analysis.rs.
_MIN_LOCAL_SPAN = 1e-6
_PEAK_SEARCH_LO_RATIO = 0.75
_PEAK_SEARCH_HI_RATIO = 1.25
_CHAIN_START_SPAN_FRAC = 0.30
_CHAIN_CONT_SPAN_FRAC = 0.15
_SUBAUDIO_HPF_HZ = 12.0


@dataclass(frozen=True)
class VoiceAcoustics:
    """Acoustic features extracted from one audio buffer."""

    pitch_hz: float
    pitch_std_hz: float
    jitter_rel: float
    shimmer_rel: float
    hnr_db: float
    voiced_fraction: float


def _as_float_array(
    samples: list[float] | npt.NDArray[np.floating[Any]],
) -> npt.NDArray[np.float64]:
    arr = np.asarray(samples, dtype=np.float64).reshape(-1)
    if arr.size and bool(np.all(np.isfinite(arr))):
        arr = arr - float(np.mean(arr))
    return arr


def _frame_signal(arr: npt.NDArray[np.float64], frame: int, hop: int) -> npt.NDArray[np.float64]:
    """Split a 1-D signal into overlapping (n_frames, frame) views."""
    if arr.size < frame or frame <= 0 or hop <= 0:
        return np.empty((0, max(frame, 0)), dtype=np.float64)
    n_frames = 1 + (arr.size - frame) // hop
    stride = arr.strides[0]
    framed: npt.NDArray[np.float64] = np.lib.stride_tricks.as_strided(
        arr, shape=(n_frames, frame), strides=(hop * stride, stride)
    )
    return framed


def _parabolic_extremum(
    y: npt.NDArray[np.float64], idx: int, *, find_max: bool
) -> tuple[float, float]:
    """Refine extremum location and value around ``idx`` via curvature-checked 3-point parabola."""
    if idx <= 0 or idx + 1 >= y.size:
        return float(idx), float(y[idx])
    s0 = float(y[idx - 1])
    s1 = float(y[idx])
    s2 = float(y[idx + 1])
    denom = s0 + s2 - 2.0 * s1
    valid_curvature = denom < -1e-15 if find_max else denom > 1e-15
    if not valid_curvature:
        return float(idx), s1
    delta = max(-0.5, min(0.5, 0.5 * (s0 - s2) / denom))
    val = s1 + 0.5 * (s2 - s0) * delta + 0.5 * denom * delta * delta
    return float(idx) + delta, val


def _yin_pitch(frame: npt.NDArray[np.float64], sr: float) -> float:
    """Single-frame YIN fundamental frequency in Hz across ``[_F0_MIN_HZ, _F0_MAX_HZ]``."""
    n = frame.size
    min_lag = max(1, int(math.floor(sr / _F0_MAX_HZ)))
    max_lag = int(math.ceil(sr / _F0_MIN_HZ))
    window = n - max_lag
    if window < 2 or min_lag > max_lag:
        return 0.0

    # Exact squared difference function d(τ) via prefix energy + FFT cross-correlation.
    sq = frame * frame
    csum = np.empty(n + 1, dtype=np.float64)
    csum[0] = 0.0
    np.cumsum(sq, out=csum[1:])
    e0 = float(csum[window])
    taus = np.arange(1, max_lag + 1)
    e_tau = csum[taus + window] - csum[taus]

    fft_n = 1 << (n + window - 1).bit_length()
    x_win = frame[:window]
    spec_a = np.fft.rfft(frame, n=fft_n)
    spec_b = np.fft.rfft(x_win, n=fft_n)
    cross = np.fft.irfft(spec_a * np.conj(spec_b), n=fft_n)[1 : max_lag + 1]
    d = np.maximum(0.0, e0 + e_tau - 2.0 * cross)

    running = np.cumsum(d)
    cmnd = np.ones(max_lag + 1, dtype=np.float64)
    valid = running > 1e-15
    cmnd[1:] = np.where(valid, d * taus / np.where(valid, running, 1.0), 1.0)

    best_tau = 0
    tau = min_lag
    while tau <= max_lag:
        if cmnd[tau] < _YIN_THRESHOLD:
            while tau < max_lag and cmnd[tau + 1] < cmnd[tau]:
                tau += 1
            best_tau = tau
            break
        tau += 1

    if best_tau == 0:
        sub = cmnd[min_lag : max_lag + 1]
        cand = min_lag + int(np.argmin(sub))
        if float(cmnd[cand]) > _YIN_UNVOICED_CUTOFF:
            return 0.0
        best_tau = cand

    refined, _ = _parabolic_extremum(cmnd, best_tau, find_max=False)
    return sr / refined


def _boersma_hnr_peak(
    frame: npt.NDArray[np.float64],
    window: npt.NDArray[np.float64],
    rw_norm: npt.NDArray[np.float64],
    fft_n: int,
    sr: float,
    f0: float,
) -> float:
    """Boersma (1993) window-corrected normalised autocorrelation peak around ``sr / f0``."""
    n = frame.size
    t0 = sr / f0
    lo = max(1, int(round(0.85 * t0)))
    hi = min(n // 2, int(round(1.15 * t0)))
    if hi < lo:
        return 0.0

    xw = (frame - float(np.mean(frame))) * window
    spec = np.fft.rfft(xw, n=fft_n)
    ra = np.fft.irfft(spec * np.conj(spec), n=fft_n)[: hi + 1]
    ra0 = float(ra[0])
    if ra0 <= 1e-15:
        return 0.0
    ra_norm = ra[lo : hi + 1] / ra0
    rw_band = rw_norm[lo : hi + 1]
    rx_band = np.where(rw_band > 1e-6, ra_norm / np.where(rw_band > 1e-6, rw_band, 1.0), 0.0)
    k = int(np.argmax(rx_band))
    _, r_peak = _parabolic_extremum(rx_band, k, find_max=True)
    return min(r_peak, 1.0 - 1e-6) if r_peak > 0.0 else 0.0


def _hpf_subaudio(
    raw: npt.NDArray[np.float64],
    sr: float,
    f0_start: float,
    f0_end: float,
) -> npt.NDArray[np.float64]:
    """Zero-phase 2nd-order Butterworth HPF at ``12 Hz`` with period-matched boundary padding."""
    n = raw.size
    if n < 4 or not math.isfinite(sr) or sr <= 2.5 * _SUBAUDIO_HPF_HZ:
        return raw.copy()
    w0 = 2.0 * math.pi * _SUBAUDIO_HPF_HZ / sr
    cos_w = math.cos(w0)
    alpha = math.sin(w0) / math.sqrt(2.0)
    a0 = 1.0 + alpha
    b0 = (0.5 * (1.0 + cos_w)) / a0
    b = np.array([b0, -(1.0 + cos_w) / a0, b0], dtype=np.float64)
    a = np.array([1.0, (-2.0 * cos_w) / a0, (1.0 - alpha) / a0], dtype=np.float64)

    p0 = max(2, min(n - 1, int(round(sr / max(f0_start, 20.0)))))
    p1 = max(2, min(n - 1, int(round(sr / max(f0_end, 20.0)))))
    pad = max(int(round(0.25 * sr)), 4 * max(p0, p1))

    left_jump = float(raw[p0] - raw[0])
    dist = np.arange(pad, 0, -1, dtype=np.int64)
    rem_l = dist % p0
    idx_l = np.where(rem_l == 0, 0, p0 - rem_l)
    left = raw[idx_l] - (idx_l.astype(np.float64) / float(p0)) * left_jump

    right_jump = float(raw[n - 1] - raw[n - 1 - p1])
    step_r = np.arange(1, pad + 1, dtype=np.int64)
    rem_r = step_r % p1
    u_r = np.where(rem_r == 0, p1, rem_r)
    right = raw[n - 1 - p1 + u_r] - ((u_r.astype(np.float64) - float(p1)) / float(p1)) * right_jump

    padded = np.concatenate((left, raw, right))
    fwd_in = padded - float(np.mean(padded))
    fwd: npt.NDArray[np.float64] = np.asarray(lfilter(b, a, fwd_in), dtype=np.float64)
    rev = fwd[::-1]
    bwd_in = rev - float(np.mean(rev))
    bwd: npt.NDArray[np.float64] = np.asarray(lfilter(b, a, bwd_in), dtype=np.float64)[::-1]
    return bwd[pad : pad + n]


def _cycle_jitter_shimmer_voiced(
    arr: npt.NDArray[np.float64],
    sr: float,
    frame_len: int,
    hop: int,
    frame_f0: list[float],
) -> tuple[float, float]:
    """Pool local jitter and DC-free cycle peak shimmer across voiced stretches."""
    n = arr.size
    if n < 8 or not frame_f0:
        return 0.0, 0.0

    sum_t = 0.0
    count_t = 0
    sum_dt = 0.0
    count_dt = 0

    global_span = float(np.max(arr) - np.min(arr))
    min_voiced_span = max(0.04 * global_span, _MIN_LOCAL_SPAN)

    weighted_shimmer_sum = 0.0
    count_da = 0

    n_frames = len(frame_f0)
    fi = 0
    while fi < n_frames:
        if frame_f0[fi] <= 0.0:
            fi += 1
            continue
        fi_start = fi
        while fi + 1 < n_frames and frame_f0[fi + 1] > 0.0:
            fi += 1
        fi_end = fi
        fi += 1

        stretch_len = fi_end - fi_start + 1
        smooth_f0 = [
            float(np.median(frame_f0[fi_start + max(0, r - 2) : min(fi_end, fi_start + r + 2) + 1]))
            for r in range(stretch_len)
        ]

        s_start = fi_start * hop
        s_end = min(n, fi_end * hop + frame_len)
        filtered = _hpf_subaudio(arr[s_start:s_end], sr, smooth_f0[0], smooth_f0[-1])
        st_max = float(np.max(filtered))
        st_min = float(np.min(filtered))
        st_mean = float(np.mean(filtered))
        st_span = st_max - st_min
        sign = -1.0 if (st_mean - st_min) > (st_max - st_mean) + 1e-6 * st_span else 1.0
        stretch = (filtered - st_mean) * sign
        seg_len = stretch.size

        def _local_t0(
            pos: float,
            start_s: int = s_start,
            start_f: int = fi_start,
            end_f: int = fi_end,
            sm: list[float] = smooth_f0,
        ) -> float:
            idx = max(start_f, min(end_f, int(round((pos + start_s - 0.5 * frame_len) / hop))))
            return sr / sm[idx - start_f]

        cursor = 0
        while cursor < seg_len:
            t0_seed = _local_t0(float(cursor))
            if seg_len - cursor < int(math.ceil(2.5 * t0_seed)):
                break

            seed_end = min(seg_len, cursor + int(math.ceil(1.5 * t0_seed)))
            seg_seed = stretch[cursor:seed_end]
            seed_max = float(np.max(seg_seed))
            seed_min = float(np.min(seg_seed))
            seed_span = seed_max - seed_min
            if seed_span <= min_voiced_span:
                cursor += max(1, int(math.floor(t0_seed)))
                continue

            seed_mid = 0.5 * (seed_max + seed_min)
            start_thresh = seed_mid + _CHAIN_START_SPAN_FRAC * seed_span
            above = np.flatnonzero(seg_seed >= start_thresh)
            if above.size == 0:
                cursor += max(1, int(math.floor(0.75 * t0_seed)))
                continue
            first_above = cursor + int(above[0])
            init_end = min(seg_len, first_above + int(math.ceil(0.75 * t0_seed)))
            best_idx = first_above + int(np.argmax(stretch[first_above:init_end]))
            if best_idx == cursor or best_idx == 0 or best_idx + 1 >= seg_len:
                below = np.flatnonzero(stretch[first_above:seed_end] < start_thresh)
                if below.size > 0:
                    cursor = max(cursor + 1, first_above + int(below[0]))
                else:
                    cursor += max(1, int(math.floor(0.5 * t0_seed)))
                continue
            first_pos, first_val = _parabolic_extremum(stretch, best_idx, find_max=True)
            chain_t = [first_pos]
            chain_a = [max(0.0, first_val)]
            next_cursor = seg_len

            while True:
                last = chain_t[-1]
                t0 = _local_t0(last)
                lo = int(math.floor(last + _PEAK_SEARCH_LO_RATIO * t0))
                hi = int(math.ceil(last + _PEAK_SEARCH_HI_RATIO * t0))
                if hi >= seg_len - 1 or lo >= hi:
                    next_cursor = seg_len
                    break
                loc_lo = int(math.floor(max(0.0, last - 0.25 * t0)))
                loc_hi = min(seg_len, hi + 1)
                loc_seg = stretch[loc_lo:loc_hi]
                loc_max = float(np.max(loc_seg))
                loc_min = float(np.min(loc_seg))
                loc_span = loc_max - loc_min
                cont_thresh = 0.5 * (loc_max + loc_min) + _CHAIN_CONT_SPAN_FRAC * loc_span

                rel_pk = int(np.argmax(stretch[lo : hi + 1]))
                pk_idx = lo + rel_pk
                if loc_span <= min_voiced_span or float(stretch[pk_idx]) < cont_thresh:
                    next_cursor = max(lo, int(math.ceil(last)) + 1)
                    break
                pos, val = _parabolic_extremum(stretch, pk_idx, find_max=True)
                chain_t.append(pos)
                chain_a.append(max(0.0, val))

            if len(chain_t) >= 3:
                m = len(chain_t) - 1
                periods = np.diff(np.asarray(chain_t, dtype=np.float64)) / sr
                amps = np.asarray(chain_a, dtype=np.float64)
                sum_t += float(np.sum(periods))
                count_t += m
                sum_dt += float(np.sum(np.abs(np.diff(periods))))
                count_dt += m - 1

                chain_mean_a = float(np.mean(amps))
                if chain_mean_a > 1e-12:
                    weighted_shimmer_sum += float(np.sum(np.abs(np.diff(amps)))) / chain_mean_a
                    count_da += amps.size - 1
            cursor = max(next_cursor, cursor + 1)

    jitter_val = 0.0
    if count_dt >= 1 and count_t >= 2:
        mean_t = max(sum_t / count_t, 1e-12)
        jitter_val = (sum_dt / count_dt) / mean_t

    shimmer_val = weighted_shimmer_sum / count_da if count_da >= 1 else 0.0

    return jitter_val, shimmer_val


def analyze(samples: list[float] | npt.NDArray[np.floating[Any]], sr: float) -> VoiceAcoustics:
    """Compute pitch, jitter, shimmer and Boersma HNR from a raw mono audio buffer."""
    arr = _as_float_array(samples)
    if arr.size < 8 or not math.isfinite(sr) or sr <= 0.0 or not bool(np.all(np.isfinite(arr))):
        return VoiceAcoustics(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    frame_len = max(8, int(round(sr * _FRAME_MS / 1000.0)))
    hop = max(1, int(round(sr * _HOP_MS / 1000.0)))
    frames = _frame_signal(arr, frame_len, hop)
    if frames.shape[0] == 0:
        frames = arr[None, :]
        frame_len = arr.size

    # Precompute Hann window and its normalised autocorrelation once per call.
    window = np.hanning(frame_len)
    fft_n = 1 << (2 * frame_len - 1).bit_length()
    wspec = np.fft.rfft(window, n=fft_n)
    rw = np.fft.irfft(wspec * np.conj(wspec), n=fft_n)[:frame_len]
    rw_norm = rw / float(rw[0])

    frame_f0: list[float] = []
    f0s: list[float] = []
    rpeaks: list[float] = []
    for i in range(frames.shape[0]):
        f0 = _yin_pitch(frames[i], sr)
        frame_f0.append(f0)
        if f0 > 0.0:
            f0s.append(f0)
            rpk = _boersma_hnr_peak(frames[i], window, rw_norm, fft_n, sr, f0)
            if rpk > 0.0:
                rpeaks.append(rpk)

    voiced_fraction = len(f0s) / frames.shape[0]
    if not f0s:
        return VoiceAcoustics(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    f0_arr = np.asarray(f0s, dtype=np.float64)
    pitch = float(np.median(f0_arr))
    pitch_std = float(np.std(f0_arr)) if len(f0s) >= 2 else 0.0
    jitter, shimmer = _cycle_jitter_shimmer_voiced(arr, sr, frame_len, hop, frame_f0)
    hnr = _hnr_from_rpeaks(rpeaks)
    return VoiceAcoustics(
        round(pitch, 2),
        round(pitch_std, 2),
        round(jitter, 5),
        round(shimmer, 5),
        round(hnr, 2),
        round(voiced_fraction, 3),
    )


def _hnr_from_rpeaks(rpeaks: list[float]) -> float:
    """Convert autocorrelation peaks ``r`` into HNR in dB; 0 when none exist."""
    if not rpeaks:
        return 0.0
    r_med = float(np.median(rpeaks))
    r_clamped = min(max(r_med, 1e-6), 1.0 - 1e-6)
    return float(10.0 * np.log10(r_clamped / (1.0 - r_clamped)))


def _amplitude_envelope(
    arr: npt.NDArray[np.float64], sr: float
) -> tuple[npt.NDArray[np.float64], float]:
    """Smoothed RMS envelope (per-hop) and the hop duration in seconds."""
    frame = max(1, int(sr * _ENV_FRAME_MS / 1000.0))
    hop = max(1, int(sr * _ENV_HOP_MS / 1000.0))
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
