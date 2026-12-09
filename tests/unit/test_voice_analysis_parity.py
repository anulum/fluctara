# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice analysis Rust and Python parity tests
"""Real-surface voice biomarker parity tests across Rust, Python acoustics and VoiceAI."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest
from fluctara_engine import py_analyze_voice

from fluctara.db.engine import sqlite_url_for_path
from fluctara.voiceai import acoustics
from fluctara.voiceai.suite import VoiceAI

_SR = 16000.0
_HARM_WEIGHTS = tuple(1.0 / h for h in range(1, 13))


def _harmonic_voice(f0: float, duration_s: float = 0.8, sr: float = _SR) -> np.ndarray:
    """Synthesise a three-harmonic steady voiced signal."""
    t = np.arange(int(sr * duration_s)) / sr
    return (
        np.cos(2.0 * math.pi * f0 * t)
        + 0.6 * np.cos(4.0 * math.pi * f0 * t)
        + 0.3 * np.cos(6.0 * math.pi * f0 * t)
    )


def _sawtooth_cycle_voice(
    sr: float,
    f0_of_t: Callable[[float], float],
    seconds: float,
    jitter: float = 0.0,
    shimmer: float = 0.0,
    amp: float = 0.5,
    seed: int = 14,
) -> np.ndarray:
    """Synthesise a sawtooth-like harmonic source cycle-by-cycle with known jitter and shimmer."""
    rng = np.random.default_rng(seed)
    sigma_j = jitter * math.sqrt(math.pi) / 2.0
    sigma_s = shimmer * math.sqrt(math.pi) / 2.0
    out: list[np.ndarray] = []
    t_total = 0.0
    while t_total < seconds:
        f0 = f0_of_t(t_total)
        period = (1.0 / f0) * (1.0 + sigma_j * float(rng.standard_normal()))
        cycle_amp = amp * (1.0 + sigma_s * float(rng.standard_normal()))
        n = max(4, int(round(period * sr)))
        tt = np.arange(n, dtype=np.float64) / n
        cyc = np.zeros(n, dtype=np.float64)
        for h_idx, weight in enumerate(_HARM_WEIGHTS, start=1):
            if h_idx * f0 < 0.45 * sr:
                cyc += weight * np.sin(2.0 * math.pi * h_idx * tt)
        out.append(0.5 * cycle_amp * cyc)
        t_total += n / sr
    return np.concatenate(out)


def _glottal_pulse_voice(
    f0: float,
    jitter_rel: float,
    shimmer_rel: float,
    duration_s: float = 0.8,
    sr: float = _SR,
) -> np.ndarray:
    """Synthesise a smooth glottal pulse train with known local jitter and shimmer."""
    ts = np.arange(int(sr * duration_s)) / sr
    t_peaks = [0.02]
    amps = [1.0 + 0.5 * shimmer_rel]
    cycle = 0
    while t_peaks[-1] < duration_s - 0.02:
        sign = 1.0 if cycle % 2 == 0 else -1.0
        t_peaks.append(t_peaks[-1] + (1.0 / f0) * (1.0 + 0.5 * jitter_rel * sign))
        amps.append(1.0 - 0.5 * shimmer_rel * sign)
        cycle += 1
    sigma = 0.12 / f0
    sig = np.zeros_like(ts)
    for tk, ak in zip(t_peaks, amps, strict=True):
        u = (ts - tk) / sigma
        # Zero-mean Mexican-hat glottal pulse (exact zero DC, peak ak at tk).
        sig += ak * (1.0 - u * u) * np.exp(-0.5 * u * u)
    return sig


@pytest.mark.parametrize("target_f0", [55.0, 60.0, 120.0, 300.0, 600.0])
def test_rust_and_python_parity_on_full_55_to_600hz_voices(target_f0: float) -> None:
    """Rust py_analyze_voice and Python acoustics agree on pitch, jitter, shimmer and HNR."""
    sr = 44100.0
    rng = np.random.default_rng(20261125)
    clean = _harmonic_voice(target_f0, duration_s=0.8, sr=sr)
    sig_pow = float(np.mean(clean**2))
    noise = rng.standard_normal(clean.size)
    noisy_20db = clean + math.sqrt(sig_pow / 100.0) * noise
    noisy_10db = clean + math.sqrt(sig_pow / 10.0) * noise

    r_f0, r_jit, r_shim, r_hnr = py_analyze_voice(clean.tolist(), sr)
    py_ac = acoustics.analyze(clean, sr)
    assert r_f0 is not None
    assert abs(r_f0 - target_f0) / target_f0 < 0.01
    assert abs(py_ac.pitch_hz - target_f0) / target_f0 < 0.01
    assert abs(round(r_f0, 2) - py_ac.pitch_hz) <= 0.02
    assert r_jit < 0.002 and py_ac.jitter_rel < 0.002
    assert r_shim < 0.002 and py_ac.shimmer_rel < 0.002
    assert r_hnr > 25.0 and py_ac.hnr_db > 25.0

    for target_db, sig in ((20.0, noisy_20db), (10.0, noisy_10db)):
        r_f0_n, _, _, r_hnr_n = py_analyze_voice(sig.tolist(), sr)
        py_n = acoustics.analyze(sig, sr)
        assert r_f0_n is not None
        assert abs(r_hnr_n - target_db) < 2.0, f"Rust HNR={r_hnr_n:.2f} vs {target_db} dB"
        assert abs(py_n.hnr_db - target_db) < 2.0, f"Py HNR={py_n.hnr_db:.2f} vs {target_db} dB"
        assert abs(round(r_hnr_n, 2) - py_n.hnr_db) <= 0.05

    pert = _glottal_pulse_voice(target_f0, jitter_rel=0.02, shimmer_rel=0.05, sr=sr)
    p_f0, p_jit, p_shim, _ = py_analyze_voice(pert.tolist(), sr)
    py_p = acoustics.analyze(pert, sr)
    assert p_f0 is not None
    assert abs(p_f0 - target_f0) / target_f0 < 0.03
    assert abs(p_jit - 0.02) < 0.005, f"Rust jitter={p_jit:.5f}"
    assert abs(p_jit - py_p.jitter_rel) < 0.001
    assert abs(p_shim - 0.05) < 0.01, f"Rust shimmer={p_shim:.5f}"
    assert abs(p_shim - py_p.shimmer_rel) < 0.001


@pytest.mark.parametrize(
    ("target_j", "target_s"),
    [(0.005, 0.02), (0.01, 0.03), (0.02, 0.05), (0.05, 0.10)],
)
def test_sawtooth_source_shimmer_and_jitter_parity(target_j: float, target_s: float) -> None:
    """Single-cycle peak-to-trough shimmer avoids 0.5x under-reporting on sawtooth waveforms."""
    sr = 44100.0
    sig = _sawtooth_cycle_voice(sr, lambda _t: 120.0, 2.0, jitter=target_j, shimmer=target_s)
    r_f0, r_jit, r_shim, r_hnr = py_analyze_voice(sig.tolist(), sr)
    py_res = acoustics.analyze(sig, sr)
    assert r_f0 is not None
    assert abs(round(r_f0, 2) - py_res.pitch_hz) <= 0.02
    assert abs(round(r_jit, 5) - py_res.jitter_rel) <= 1e-4
    assert abs(round(r_shim, 5) - py_res.shimmer_rel) <= 1e-4
    assert abs(round(r_hnr, 2) - py_res.hnr_db) <= 0.05
    assert abs(py_res.shimmer_rel - target_s) <= target_s * 0.25
    assert abs(py_res.jitter_rel - target_j) <= max(target_j * 0.25, 0.002)


def test_paused_speech_loud_quiet_syllables_and_glides_match_across_rust_and_python() -> None:
    """Multi-stretch pooling tracks pauses, loudness steps, and 100->250 Hz glides identically."""
    sr = 44100.0
    sil = np.zeros(int(0.25 * sr), dtype=np.float64)
    seg0 = _sawtooth_cycle_voice(sr, lambda _t: 120.0, 0.4, 0.0, 0.0, amp=0.5, seed=10)
    seg1 = _sawtooth_cycle_voice(sr, lambda _t: 120.0, 0.4, 0.03, 0.06, amp=0.5, seed=20)
    seg2 = _sawtooth_cycle_voice(sr, lambda _t: 120.0, 0.4, 0.03, 0.06, amp=0.5, seed=30)
    quiet1 = _sawtooth_cycle_voice(sr, lambda _t: 120.0, 0.4, 0.03, 0.06, amp=0.12, seed=40)
    quiet2 = _sawtooth_cycle_voice(sr, lambda _t: 120.0, 0.4, 0.03, 0.06, amp=0.12, seed=50)

    # Row 1: clean first, then two 3% syllables with pauses (~2% jitter, ~4% shimmer).
    clean_first = np.concatenate([seg0, sil, seg1, sil, seg2])
    r1_f0, r1_j, r1_s, r1_h = py_analyze_voice(clean_first.tolist(), sr)
    p1 = acoustics.analyze(clean_first, sr)
    assert r1_f0 is not None
    assert 0.014 < p1.jitter_rel < 0.028 and 0.028 < p1.shimmer_rel < 0.055
    assert abs(round(r1_j, 5) - p1.jitter_rel) <= 1e-4
    assert abs(round(r1_s, 5) - p1.shimmer_rel) <= 1e-4
    assert abs(round(r1_h, 2) - p1.hnr_db) <= 0.05

    # Row 2: 3% first, then two clean syllables (~1% jitter, ~2% shimmer).
    pert_first = np.concatenate([seg1, sil, seg0, sil, seg0])
    r2_f0, r2_j, r2_s, _ = py_analyze_voice(pert_first.tolist(), sr)
    p2 = acoustics.analyze(pert_first, sr)
    assert r2_f0 is not None
    assert 0.006 < p2.jitter_rel < 0.016 and 0.010 < p2.shimmer_rel < 0.030
    assert abs(round(r2_j, 5) - p2.jitter_rel) <= 1e-4
    assert abs(round(r2_s, 5) - p2.shimmer_rel) <= 1e-4

    # Row 3: loud clean syllable then two quiet 3% syllables with no pause (~2% jit, ~4% shim).
    loud_quiet = np.concatenate([seg0, quiet1, quiet2])
    r3_f0, r3_j, r3_s, _ = py_analyze_voice(loud_quiet.tolist(), sr)
    p3 = acoustics.analyze(loud_quiet, sr)
    assert r3_f0 is not None
    assert 0.014 < p3.jitter_rel < 0.028 and 0.028 < p3.shimmer_rel < 0.055
    assert abs(round(r3_j, 5) - p3.jitter_rel) <= 1e-4
    assert abs(round(r3_s, 5) - p3.shimmer_rel) <= 1e-4

    # Row 4: gliding voices 100 -> 180 Hz and 100 -> 250 Hz with 1% jitter.
    for span_hz, mid_lo, mid_hi in ((80.0, 130.0, 150.0), (150.0, 160.0, 185.0)):

        def _glide(t: float, slope: float = span_hz) -> float:
            return 100.0 + slope * t

        glide = _sawtooth_cycle_voice(sr, _glide, 1.0, jitter=0.01, shimmer=0.0, seed=77)
        rg_f0, rg_j, rg_s, rg_h = py_analyze_voice(glide.tolist(), sr)
        pg = acoustics.analyze(glide, sr)
        assert rg_f0 is not None
        assert mid_lo < pg.pitch_hz < mid_hi
        assert pg.hnr_db > 14.0
        assert 0.006 < pg.jitter_rel < 0.018
        assert abs(round(rg_f0, 2) - pg.pitch_hz) <= 0.02
        assert abs(round(rg_j, 5) - pg.jitter_rel) <= 1e-4
        assert abs(round(rg_s, 5) - pg.shimmer_rel) <= 1e-4
        assert abs(round(rg_h, 2) - pg.hnr_db) <= 0.05


def test_voiceai_suite_hears_60hz_and_550hz_and_rejects_noise() -> None:
    """VoiceAI.analyze_voice detects low 60 Hz humming, 550 Hz soprano, and rejects noise."""
    engine = VoiceAI(sample_rate=int(_SR))
    low = _harmonic_voice(60.0, duration_s=0.5)
    high = _harmonic_voice(550.0, duration_s=0.3)
    res_low = engine.analyze_voice(audio_samples=low.tolist(), user_id="bass")
    res_high = engine.analyze_voice(audio_samples=high.tolist(), user_id="soprano")
    assert abs(res_low.pitch_mean_hz - 60.0) < 1.0
    assert res_low.hnr_db > 25.0
    assert res_low.jitter_pct < 0.5
    assert abs(res_high.pitch_mean_hz - 550.0) < 2.0

    bad = [0.1, float("nan")] + [0.0] * 1000
    assert acoustics.analyze(bad, _SR) == acoustics.VoiceAcoustics(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    assert py_analyze_voice(bad, _SR) == (None, 0.0, 0.0, 0.0)


def test_acoustics_short_clip_and_degenerate_edge_cases() -> None:
    """Short buffers, flat-topped waves, and 2-3 cycle bursts hit every edge branch cleanly."""
    tiny = _harmonic_voice(200.0, duration_s=0.005)
    assert acoustics.analyze(tiny, _SR) == acoustics.VoiceAcoustics(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    assert acoustics.pause_ratio(tiny, _SR) == 0.0
    assert acoustics.speaking_rate_sps(tiny, _SR) == 0.0

    # 20 ms 60 Hz clip fits YIN (320 samples > 291 lag) but has < 2.5 periods and n/2 < 0.85*T0.
    short_bass = _harmonic_voice(60.0, duration_s=0.020)
    res_short = acoustics.analyze(short_bass, _SR)
    assert abs(res_short.pitch_hz - 60.0) < 3.0
    assert res_short.hnr_db == 0.0
    assert res_short.jitter_rel == 0.0 and res_short.shimmer_rel == 0.0

    # Soft-clipped flat-top periodic wave exercises flat-extremum parabolic refinement guard.
    t = np.arange(int(_SR * 0.25)) / _SR
    phase = (200.0 * t) % 1.0
    flat_top = 1.0 - np.abs(2.0 * phase - 1.0) ** 12
    res_sq = acoustics.analyze(flat_top, _SR)
    assert abs(res_sq.pitch_hz - 200.0) < 2.0

    # 2-cycle voiced burst surrounded by silence exercises seed skip over leading silence
    # and < 3 tracked peaks returning zero jitter/shimmer.
    two_cycles = np.zeros(int(_SR * 0.2), dtype=np.float64)
    burst2 = _harmonic_voice(200.0, duration_s=0.008)
    start_off = int(_SR * 0.02)
    two_cycles[start_off : start_off + burst2.size] = burst2
    res_two = acoustics.analyze(two_cycles, _SR)
    assert res_two.jitter_rel == 0.0 and res_two.shimmer_rel == 0.0

    # Direct helper guard coverage for empty frame list and degenerate zero-energy frame.
    assert acoustics._cycle_jitter_shimmer_voiced(np.zeros(16), _SR, 128, 32, []) == (0.0, 0.0)
    win = np.hanning(128)
    assert acoustics._boersma_hnr_peak(np.zeros(128), win, np.ones(128), 256, _SR, 300.0) == 0.0

    # Degenerate sample rates and non-finite buffers return honest zeros without raising.
    valid_tone = _harmonic_voice(200.0, duration_s=0.2)
    for bad_sr in (0.0, -16000.0, float("nan"), float("inf")):
        assert acoustics.pause_ratio(valid_tone, bad_sr) == 0.0
        assert acoustics.speaking_rate_sps(valid_tone, bad_sr) == 0.0
    nan_buf = [0.2, float("nan")] + [0.3] * 1600
    assert acoustics.pause_ratio(nan_buf, _SR) == 0.0
    assert acoustics.speaking_rate_sps(nan_buf, _SR) == 0.0

    # Below the 12 Hz HPF Nyquist margin (sr <= 30 Hz), _hpf_subaudio returns an unmodified copy
    # and the boundary-peak advance branch completes cleanly without cycling.
    arr_nyq = np.array([1.2, -1.0, -1.0, -1.0, -1.0, 0.9, 0.95, 1.5], dtype=np.float64)
    filtered_nyq = acoustics._hpf_subaudio(arr_nyq, 27.0, 10.0, 10.0)
    assert np.array_equal(filtered_nyq, arr_nyq) and filtered_nyq is not arr_nyq
    assert acoustics._cycle_jitter_shimmer_voiced(arr_nyq, 27.0, 8, 8, [10.0]) == (0.0, 0.0)

    # Sub-55 Hz baseline-modulated gated 500 Hz harmonic train exercises zero-amplitude chains
    # alongside positive chains and matches the compiled Rust extractor.
    t_sub = np.arange(int(0.40 * _SR), dtype=np.float64) / _SR
    p25 = (t_sub * 25.0) % 1.0
    amp500 = np.where(p25 < 0.50, 0.60, np.where((p25 >= 0.65) & (p25 < 0.84), 0.12, 0.0))
    sig_sub = 0.50 * np.sin(2.0 * math.pi * 25.0 * t_sub) + amp500 * np.sin(
        2.0 * math.pi * 500.0 * t_sub
    )
    py_sub = acoustics.analyze(sig_sub, _SR)
    r_sub_f0, r_sub_j, r_sub_s, r_sub_h = py_analyze_voice(sig_sub.tolist(), _SR)
    assert r_sub_f0 is not None
    assert abs(round(r_sub_f0, 2) - py_sub.pitch_hz) <= 0.02
    assert abs(round(r_sub_j, 5) - py_sub.jitter_rel) <= 1e-4
    assert abs(round(r_sub_s, 5) - py_sub.shimmer_rel) <= 1e-4
    assert abs(round(r_sub_h, 2) - py_sub.hnr_db) <= 0.05


def test_shimmer_polarity_invariance_rust_and_python_parity() -> None:
    """Verify x vs -x shimmer agrees within 10% for sawtooth and glottal waves in Rust & Python."""
    sr = 44_100.0

    def _const_150(_t: float) -> float:
        return 150.0

    saw = _sawtooth_cycle_voice(sr, _const_150, 0.9, jitter=0.01, shimmer=0.03, seed=42)

    # Strongly asymmetric glottal-like pulse (narrow positive peak, broad negative base)
    rng = np.random.default_rng(1143)
    chunks: list[np.ndarray] = []
    t_cur = 0.0
    while t_cur < 0.9:
        per = (1.0 / 150.0) * (1.0 + 0.01 * float(rng.uniform(-1.0, 1.0)))
        amp = 1.0 + 0.045 * float(rng.uniform(-1.0, 1.0))
        n_cyc = max(8, int(round(per * sr)))
        phi = np.arange(n_cyc, dtype=np.float64) / n_cyc
        wave = amp * (np.exp(-7.0 * phi) * np.sin(2.0 * np.pi * phi))
        chunks.append(wave)
        t_cur += per
    glottal = np.concatenate(chunks)

    for label, sig in (("sawtooth", saw), ("glottal", glottal)):
        neg = -sig
        rp_f0, rp_j, rp_s, rp_h = py_analyze_voice(sig.tolist(), sr)
        rn_f0, rn_j, rn_s, rn_h = py_analyze_voice(neg.tolist(), sr)
        pp = acoustics.analyze(sig, sr)
        pn = acoustics.analyze(neg, sr)
        assert rp_f0 is not None and rn_f0 is not None
        assert abs(round(rp_s, 5) - pp.shimmer_rel) <= 1e-4, label
        assert abs(round(rn_s, 5) - pn.shimmer_rel) <= 1e-4, label
        assert abs(round(rp_j, 5) - pp.jitter_rel) <= 1e-4, label
        assert abs(round(rn_j, 5) - pn.jitter_rel) <= 1e-4, label
        assert abs(round(rp_h, 2) - pp.hnr_db) <= 0.05, label
        assert abs(round(rn_h, 2) - pn.hnr_db) <= 0.05, label
        assert 0.022 < pp.shimmer_rel < 0.042, (label, pp.shimmer_rel)
        assert 0.022 < pn.shimmer_rel < 0.042, (label, pn.shimmer_rel)
        dc_shifted = sig + 0.3
        rd_f0, _, rd_s, _ = py_analyze_voice(dc_shifted.tolist(), sr)
        pd = acoustics.analyze(dc_shifted, sr)
        assert rd_f0 is not None
        assert abs(round(rd_s, 5) - pd.shimmer_rel) <= 1e-4, label
        assert abs(pd.shimmer_rel - pp.shimmer_rel) / max(pp.shimmer_rel, 1e-9) < 0.02, (
            label,
            pd.shimmer_rel,
            pp.shimmer_rel,
        )
        assert abs(pp.shimmer_rel - pn.shimmer_rel) / max(pp.shimmer_rel, 1e-9) < 0.10, (
            label,
            pp.shimmer_rel,
            pn.shimmer_rel,
        )


def _w11_shaped(
    f0: float,
    seconds: float,
    shape_fn: Any,
    jitter: float,
    shimmer: float,
    seed: int,
    sr: float = 44_100.0,
) -> npt.NDArray[np.float64]:
    """Synthesise a band-limited cycle-scaled waveform for the Praat 6.1.38 harness."""
    rng = np.random.default_rng(seed)
    chunks: list[npt.NDArray[np.float64]] = []
    t_cur = 0.0
    sj = jitter * math.sqrt(math.pi) / 2.0
    ss = shimmer * math.sqrt(math.pi) / 2.0
    while t_cur < seconds:
        period = (1.0 / f0) * (1.0 + sj * float(rng.standard_normal()))
        amp = 0.5 * (1.0 + ss * float(rng.standard_normal()))
        n_cyc = int(round(period * sr))
        tt = np.arange(n_cyc, dtype=np.float64) / n_cyc
        cyc = np.asarray(shape_fn(tt), dtype=np.float64)
        spec = np.fft.rfft(cyc)
        keep = int(0.45 * sr / f0)
        spec[keep + 1 :] = 0.0
        spec[0] = 0.0
        cyc = np.fft.irfft(spec, n_cyc)
        chunks.append(amp * cyc / max(1e-12, float(np.max(np.abs(cyc)))))
        t_cur += n_cyc / sr
    return np.concatenate(chunks)


def _w11_rosenberg(tt: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    """Return the Rosenberg glottal-flow derivative on one normalised period."""
    tp, tn = 0.4, 0.16
    g = np.where(
        tt < tp,
        0.5 * (1.0 - np.cos(math.pi * tt / tp)),
        np.where(tt < tp + tn, np.cos(math.pi * (tt - tp) / (2.0 * tn)), 0.0),
    )
    return np.asarray(np.gradient(g), dtype=np.float64)


def _w11_vowel_a(
    f0: float,
    shimmer: float,
    sr: float = 44_100.0,
) -> npt.NDArray[np.float64]:
    """Synthesise a source-filter vowel /a/ (F1=730, F2=1090, F3=2440 Hz) from Rosenberg pulses."""
    rng = np.random.default_rng(int(f0) + int(shimmer * 100))
    sj = 0.01 * math.sqrt(math.pi) / 2.0
    ss = shimmer * math.sqrt(math.pi) / 2.0
    chunks: list[npt.NDArray[np.float64]] = []
    t_cur = 0.0
    while t_cur < 2.0:
        period = (1.0 / f0) * (1.0 + sj * float(rng.standard_normal()))
        amp = 1.0 + ss * float(rng.standard_normal())
        n_cyc = int(round(period * sr))
        tt = np.arange(n_cyc, dtype=np.float64) / n_cyc
        chunks.append(amp * _w11_rosenberg(tt))
        t_cur += n_cyc / sr
    sig = np.concatenate(chunks)
    for freq, bw in ((730.0, 90.0), (1090.0, 110.0), (2440.0, 160.0)):
        rad = math.exp(-math.pi * bw / sr)
        coeff = 2.0 * rad * math.cos(2.0 * math.pi * freq / sr)
        gain = 1.0 - rad
        y = np.zeros_like(sig)
        y1 = 0.0
        y2 = 0.0
        for i, val in enumerate(sig):
            y0 = gain * float(val) + coeff * y1 - rad * rad * y2
            y[i] = y0
            y2 = y1
            y1 = y0
        sig = y
    return np.asarray(0.5 * sig / float(np.max(np.abs(sig))), dtype=np.float64)


def test_shimmer_matches_praat_6_1_38_references_and_exact_polarity_symmetry() -> None:
    """Pin local shimmer against Praat 6.1.38 (parselmouth 0.4.7) across 4 source shapes.

    Reference values were recorded with Praat 6.1.38 (`To PointProcess (periodic, cc)` 75-600 Hz,
    `Get shimmer (local)` 0, 0, 0.0001, 0.02, 1.3, 1.6) on identical fixed-seed fixtures.
    """
    sr = 44_100.0

    def _sine(tt: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        return np.sin(2.0 * math.pi * tt)

    def _two_lobe_06_015(tt: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        dp = (tt - 0.6 + 0.5) % 1.0 - 0.5
        dq = (tt - 0.15 + 0.5) % 1.0 - 0.5
        return np.exp(-0.5 * (dp / 0.06) ** 2) - np.exp(-0.5 * (dq / 0.06) ** 2)

    fixtures: list[tuple[str, npt.NDArray[np.float64], float]] = [
        ("sine_150_S3", _w11_shaped(150.0, 2.0, _sine, 0.01, 0.03, 91, sr), 0.02941),
        ("sine_150_S10", _w11_shaped(150.0, 2.0, _sine, 0.01, 0.10, 91, sr), 0.10001),
        ("rosenberg_150_S3", _w11_shaped(150.0, 2.0, _w11_rosenberg, 0.01, 0.03, 91, sr), 0.02982),
        ("rosenberg_150_S10", _w11_shaped(150.0, 2.0, _w11_rosenberg, 0.01, 0.10, 91, sr), 0.09779),
        (
            "two_lobe_06_015_S3",
            _w11_shaped(150.0, 2.0, _two_lobe_06_015, 0.01, 0.03, 91, sr),
            0.02991,
        ),
        ("vowel_a_110_S3", _w11_vowel_a(110.0, 0.03, sr), 0.03557),
        ("vowel_a_110_S10", _w11_vowel_a(110.0, 0.10, sr), 0.10963),
    ]
    for label, sig, praat_ref in fixtures:
        neg = -sig
        rp_f0, rp_j, rp_s, _ = py_analyze_voice(sig.tolist(), sr)
        rn_f0, rn_j, rn_s, _ = py_analyze_voice(neg.tolist(), sr)
        pp = acoustics.analyze(sig, sr)
        pn = acoustics.analyze(neg, sr)
        assert rp_f0 is not None and rn_f0 is not None, label
        assert abs(round(rp_s, 5) - pp.shimmer_rel) <= 1e-4, (label, rp_s, pp.shimmer_rel)
        assert abs(round(rn_s, 5) - pn.shimmer_rel) <= 1e-4, (label, rn_s, pn.shimmer_rel)
        assert abs(round(rp_j, 5) - pp.jitter_rel) <= 1e-4, (label, rp_j, pp.jitter_rel)
        assert abs(rp_s - rn_s) < 1e-6, (label, rp_s, rn_s)
        assert abs(pp.shimmer_rel - pn.shimmer_rel) <= 1e-5, (label, pp.shimmer_rel, pn.shimmer_rel)
        ratio = rp_s / praat_ref
        hi_bound = 1.25 if label == "rosenberg_150_S3" else 1.08
        assert 0.90 <= ratio <= hi_bound, (
            f"{label}: rust={rp_s:.5f} praat={praat_ref:.5f} ratio={ratio:.3f}"
        )


def test_stationary_sine_phase_and_length_invariance_rust_and_python() -> None:
    """Verify stationary sine shimmer and jitter stay near zero across start phases and lengths."""
    sr = 44_100.0
    cases = (
        (60.0, 12, 1e-4, 1e-4),
        (60.0, 48, 1e-4, 1e-4),
        (55.3, 12, 5e-4, 5e-4),
        (123.7, 12, 5e-4, 5e-4),
    )
    for f0, periods, max_shim, max_jit in cases:
        n = int(round(periods * sr / f0))
        t = np.arange(n, dtype=np.float64) / sr
        for k in range(16):
            phi = 2.0 * math.pi * k / 16.0
            sig = 0.4 * np.sin(2.0 * math.pi * f0 * t + phi)
            py_res = acoustics.analyze(sig, sr)
            r_f0, r_jit, r_shim, _ = py_analyze_voice(sig.tolist(), sr)
            assert r_f0 is not None
            assert abs(py_res.pitch_hz - f0) < 0.5, (f0, periods, k, py_res.pitch_hz)
            assert abs(r_f0 - f0) < 0.5, (f0, periods, k, r_f0)
            assert py_res.shimmer_rel < max_shim, (f0, periods, k, py_res.shimmer_rel)
            assert r_shim < max_shim, (f0, periods, k, r_shim)
            assert py_res.jitter_rel < max_jit, (f0, periods, k, py_res.jitter_rel)
            assert r_jit < max_jit, (f0, periods, k, r_jit)
            assert abs(round(r_shim, 5) - py_res.shimmer_rel) <= 1e-4, (f0, periods, k)
            assert abs(round(r_jit, 5) - py_res.jitter_rel) <= 1e-4, (f0, periods, k)


def test_voiceai_suite_compiled_path_runs_single_pass_without_python_yin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Compiled VoiceAI.analyze_voice runs one native pass and zero Python acoustics.analyze/YIN."""
    from fluctara.voiceai import acoustics as acoustics_mod
    from fluctara.voiceai import suite as suite_mod

    assert suite_mod._HAS_RUST, "compiled fluctara_engine must be installed for single-pass check"
    assert suite_mod._rust_analyze_voice_with_dispersion is not None

    sr = 16_000
    t = np.arange(int(0.4 * sr), dtype=np.float64) / sr
    phase = 2.0 * np.pi * (110.0 * t + 0.5 * (35.0 / 0.4) * t * t)
    fm_clip = (0.6 * np.sin(phase) + 0.25 * np.sin(2.0 * phase)).tolist()

    py_calls = 0
    orig_analyze = acoustics_mod.analyze

    def _count_py_analyze(samples: Any, rate: float) -> Any:
        nonlocal py_calls
        py_calls += 1
        return orig_analyze(samples, rate)

    monkeypatch.setattr(acoustics_mod, "analyze", _count_py_analyze)
    monkeypatch.setattr(suite_mod, "_HAS_RUST", False)
    py_res = suite_mod.VoiceAI(sample_rate=sr).analyze_voice(fm_clip, user_id="u-py")
    assert py_calls == 1
    assert py_res.pitch_mean_hz > 110.0
    assert py_res.pitch_std_hz > 2.0

    monkeypatch.setattr(suite_mod, "_HAS_RUST", True)
    rust_calls = 0
    orig_rust = suite_mod._rust_analyze_voice_with_dispersion

    def _count_rust(
        samples: list[float], rate: float
    ) -> tuple[float | None, float, float, float, float]:
        nonlocal rust_calls
        rust_calls += 1
        return orig_rust(samples, rate)

    def _forbid_py_analyze(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("compiled VoiceAI must not call acoustics.analyze")

    def _forbid_py_yin(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("compiled VoiceAI must not call acoustics._yin_pitch")

    monkeypatch.setattr(suite_mod, "_rust_analyze_voice_with_dispersion", _count_rust)
    monkeypatch.setattr(acoustics_mod, "analyze", _forbid_py_analyze)
    monkeypatch.setattr(acoustics_mod, "_yin_pitch", _forbid_py_yin)

    rust_res = suite_mod.VoiceAI(sample_rate=sr).analyze_voice(fm_clip, user_id="u-rs")
    assert rust_calls == 1
    assert abs(rust_res.pitch_mean_hz - py_res.pitch_mean_hz) <= 0.5
    assert abs(rust_res.pitch_std_hz - py_res.pitch_std_hz) <= 0.5
    assert abs(rust_res.jitter_pct - py_res.jitter_pct) <= 0.1
    assert abs(rust_res.shimmer_pct - py_res.shimmer_pct) <= 0.1
    assert abs(rust_res.hnr_db - py_res.hnr_db) <= 0.5
    assert rust_res.pause_ratio == py_res.pause_ratio
    assert rust_res.speaking_rate_sps == py_res.speaking_rate_sps

    silence = [0.0] * int(0.25 * sr)
    silent_res = suite_mod.VoiceAI(sample_rate=sr).analyze_voice(silence, user_id="u-silent")
    assert silent_res.pitch_mean_hz == 0.0
    assert silent_res.pitch_std_hz == 0.0
    assert silent_res.jitter_pct == 0.0
    assert silent_res.shimmer_pct == 0.0
    assert silent_res.hnr_db == 0.0


def test_voiceai_http_route_compiled_single_pass_60hz(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real authenticated POST /api/v1/voiceai/voice/analyze runs single-pass compiled 60 Hz."""
    from fastapi.testclient import TestClient

    from fluctara.db import engine as engine_mod
    from fluctara.db.models import Base
    from fluctara.platform.auth import create_token, get_auth_secret
    from fluctara.server import create_app
    from fluctara.voiceai import acoustics as acoustics_mod
    from fluctara.voiceai import suite as suite_mod

    db_file = tmp_path / "voiceai_single_pass.db"
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(db_file))
    monkeypatch.setenv("FLUCTARA_PRIVACY_DB_PATH", str(tmp_path / "privacy.db"))
    engine_mod.init_db(sqlite_url_for_path(db_file))
    Base.metadata.create_all(engine_mod.get_engine())

    def _forbid_py_analyze(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("compiled HTTP route must not call acoustics.analyze")

    def _forbid_py_yin(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("compiled HTTP route must not call acoustics._yin_pitch")

    rust_calls = 0
    orig_rust = suite_mod._rust_analyze_voice_with_dispersion
    assert orig_rust is not None

    def _count_rust(
        samples: list[float], rate: float
    ) -> tuple[float | None, float, float, float, float]:
        nonlocal rust_calls
        rust_calls += 1
        return orig_rust(samples, rate)

    monkeypatch.setattr(acoustics_mod, "analyze", _forbid_py_analyze)
    monkeypatch.setattr(acoustics_mod, "_yin_pitch", _forbid_py_yin)
    monkeypatch.setattr(suite_mod, "_rust_analyze_voice_with_dispersion", _count_rust)

    app = create_app()
    user_id = "voice-single-pass-user"
    token = create_token(user_id, get_auth_secret())

    sr = 44_100
    t = np.arange(int(0.20 * sr), dtype=np.float64) / sr
    samples = (0.7 * np.sin(2.0 * np.pi * 60.0 * t)).tolist()

    with TestClient(app) as client:
        consent_resp = client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-BIOMETRIC", "granted": True},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert consent_resp.status_code in (200, 201), consent_resp.text
        resp = client.post(
            "/api/v1/voiceai/voice/analyze",
            json={"audio_samples": samples},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert abs(float(body["pitch_mean_hz"]) - 60.0) <= 0.5
    assert rust_calls == 1


def test_voiceai_older_wheel_fallback_preserves_measured_pitch_dispersion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An older compiled wheel lacking py_analyze_voice_with_dispersion still measures pitch_std."""
    from fluctara.voiceai import acoustics
    from fluctara.voiceai import suite as suite_mod

    sr = 16_000.0
    n = int(2.0 * sr)
    t_sec = np.arange(n, dtype=np.float64) / sr
    # 2 s 16 kHz synthetic 100 Hz tone with 18 Hz pitch modulation (~12 Hz dispersion).
    phase = (
        2.0
        * math.pi
        * (100.0 * t_sec - (18.0 / (2.0 * math.pi * 1.5)) * np.cos(2.0 * math.pi * 1.5 * t_sec))
    )
    samples = (0.7 * np.sin(phase)).tolist()

    expected = acoustics.analyze(np.asarray(samples, dtype=np.float64), sr)
    assert expected.pitch_hz == pytest.approx(100.0, abs=8.0)
    assert expected.pitch_std_hz > 8.0

    # Simulate an installed older native wheel (_HAS_RUST=True, no combined dispersion symbol).
    monkeypatch.setattr(suite_mod, "_HAS_RUST", True)
    monkeypatch.setattr(suite_mod, "_rust_analyze_voice_with_dispersion", None)

    voice_ai = suite_mod.VoiceAI(sample_rate=int(sr))
    legacy_res = voice_ai.analyze_voice(samples)
    assert legacy_res.pitch_mean_hz == pytest.approx(round(expected.pitch_hz, 1), abs=0.2)
    assert legacy_res.pitch_std_hz == pytest.approx(round(expected.pitch_std_hz, 1), abs=0.2)
    assert legacy_res.pitch_std_hz > 8.0


def test_parabolic_extremum_curvature_and_clamped_delta_parity_with_rust() -> None:
    """Python _parabolic_extremum matches Rust on clamped-delta and wrong-curvature cases."""
    # Exact analytical reference cases mirrored in fluctara-signal/src/voice_analysis.rs.
    cases: list[tuple[list[float], int, bool, float, float]] = [
        # Clamped +0.5 maximum: p(0.5) = 0.80 + 0.5*0.90*0.5 + 0.5*(-0.70)*0.25 = 0.9375.
        ([0.0, 0.80, 0.90], 1, True, 1.5, 0.9375),
        # Clamped +0.5 minimum: p(0.5) = 0.20 + 0.5*(-0.90)*0.5 + 0.5*(0.70)*0.25 = 0.0625.
        ([1.0, 0.20, 0.10], 1, False, 1.5, 0.0625),
        # Wrong curvature returns unrefined (idx, y[idx]): convex queried for max, concave for min.
        ([0.9, 0.5, 0.8], 1, True, 1.0, 0.5),
        ([0.2, 0.8, 0.3], 1, False, 1.0, 0.8),
        # Unclamped exact vertex: p(x) = -2*(x - 0.25)^2 + 1.0.
        ([-2.125, 0.875, -0.125], 1, True, 1.25, 1.0),
        # Boundary and flat triplets return unrefined.
        ([0.2, 0.8, 0.3], 0, True, 0.0, 0.2),
        ([0.2, 0.8, 0.3], 2, True, 2.0, 0.3),
        ([0.5, 0.5, 0.5], 1, True, 1.0, 0.5),
    ]
    for arr_list, idx, find_max, exp_pos, exp_val in cases:
        pos, val = acoustics._parabolic_extremum(
            np.asarray(arr_list, dtype=np.float64), idx, find_max=find_max
        )
        assert pos == pytest.approx(exp_pos, abs=1e-12)
        assert val == pytest.approx(exp_val, abs=1e-12)

    # Full-pipeline Rust vs Python parity on a skewed asymmetric harmonic pulse train where
    # discrete peaks sit near half-sample offsets and exercise parabolic peak refinement.
    sr = 16_000.0
    t = np.arange(int(0.6 * sr), dtype=np.float64) / sr
    skewed = (
        np.sin(2.0 * math.pi * 173.3 * t)
        + 0.45 * np.sin(4.0 * math.pi * 173.3 * t + 0.6)
        + 0.20 * np.sin(6.0 * math.pi * 173.3 * t + 1.1)
    )
    r_f0, r_jit, r_shim, r_hnr = py_analyze_voice(skewed.tolist(), sr)
    py_res = acoustics.analyze(skewed, sr)
    assert r_f0 is not None
    assert abs(round(r_f0, 2) - py_res.pitch_hz) <= 0.02
    assert abs(round(r_jit, 5) - py_res.jitter_rel) <= 1e-4
    assert abs(round(r_shim, 5) - py_res.shimmer_rel) <= 1e-4
    assert abs(round(r_hnr, 2) - py_res.hnr_db) <= 0.05
