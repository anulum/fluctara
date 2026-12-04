// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Voice Analysis

//! Framed YIN pitch (`55–600 Hz`), Boersma (1993) autocorrelation HNR, and
//! multi-stretch cycle-locked local jitter/shimmer voice descriptors.

use fluctara_dsp_core::RealFftPlan64;
use std::f64::consts::TAU;

/// Lower fundamental-frequency bound (Hz) for human voice analysis (covers bass/low humming).
pub const VOICE_F0_MIN_HZ: f64 = 55.0;

/// Upper fundamental-frequency bound (Hz) for human voice analysis (covers soprano/child phonation).
pub const VOICE_F0_MAX_HZ: f64 = 600.0;

/// Analysis frame length in milliseconds (`80 ms` ≈ `4.4` periods at `55 Hz`), matching
/// Boersma (1993) §2 (`>= 3–4.5` periods of the lowest fundamental frequency).
pub const VOICE_HNR_FRAME_MS: f64 = 80.0;

/// Frame hop in milliseconds for multi-frame pitch, HNR, and voiced-stretch tracking.
pub const VOICE_HNR_HOP_MS: f64 = 20.0;

/// YIN absolute threshold on the cumulative-mean-normalised difference
/// (de Cheveigné & Kawahara 2002, *JASA* 111(4):1917–1930, §III.D): the first dip
/// below this is taken as the period, biasing towards the fundamental over sub-octaves.
const YIN_THRESHOLD: f64 = 0.15;

/// Above this CMNDF value even the best candidate is too aperiodic to be a
/// voiced pitch; [`detect_pitch`] returns `None`.
const YIN_UNVOICED_CUTOFF: f64 = 0.5;

/// Minimum local span threshold separating voiced audio from silent gaps.
const MIN_LOCAL_SPAN: f64 = 1e-6;

/// Lower multiplier of the local fundamental period `T0` for next-peak search.
const PEAK_SEARCH_LO_RATIO: f64 = 0.75;

/// Upper multiplier of the local fundamental period `T0` for next-peak search.
const PEAK_SEARCH_HI_RATIO: f64 = 1.25;

/// Fraction of local peak-to-peak span above the local midpoint required to seed a peak chain.
const CHAIN_START_SPAN_FRAC: f64 = 0.30;

/// Fraction of local peak-to-peak span above the local midpoint required to continue a peak chain.
const CHAIN_CONT_SPAN_FRAC: f64 = 0.15;

/// Sub-audio zero-phase high-pass cutoff (Hz) removing DC offset and slow breath/mic wander
/// well below [`VOICE_F0_MIN_HZ`] (`55 Hz`) before period peak-amplitude measurement.
const SUBAUDIO_HPF_HZ: f64 = 12.0;

/// Refine a 1-D discrete extremum at `idx` using 3-point parabolic interpolation.
///
/// When `find_max` is `true`, only concave curvature (`s0 + s2 - 2*s1 < -1e-15`) is
/// refined; when `find_max` is `false`, only convex curvature (`s0 + s2 - 2*s1 > 1e-15`)
/// is refined. Opposite-curvature or flat triplets return `(idx as f64, y[idx])` unchanged.
/// The refined value evaluates the fitted quadratic directly at the clamped offset
/// `delta ∈ [-0.5, 0.5]` so boundary clamping yields the exact parabola value `p(delta)`.
fn parabolic_extremum(y: &[f64], idx: usize, find_max: bool) -> (f64, f64) {
    if idx == 0 || idx + 1 >= y.len() {
        return (idx as f64, y[idx]);
    }
    let (s0, s1, s2) = (y[idx - 1], y[idx], y[idx + 1]);
    let denom = s0 + s2 - 2.0 * s1;
    let valid_curvature = if find_max {
        denom < -1e-15
    } else {
        denom > 1e-15
    };
    if !valid_curvature {
        return (idx as f64, s1);
    }
    let delta = (0.5 * (s0 - s2) / denom).clamp(-0.5, 0.5);
    let val = s1 + 0.5 * (s2 - s0) * delta + 0.5 * denom * delta * delta;
    (idx as f64 + delta, val)
}

/// Compute median of a non-empty slice of finite values.
fn median_finite(values: &[f64]) -> Option<f64> {
    if values.is_empty() {
        return None;
    }
    let mut sorted = values.to_vec();
    sorted.sort_by(|a, b| a.total_cmp(b));
    let mid = sorted.len() / 2;
    if sorted.len().is_multiple_of(2) {
        Some(0.5 * (sorted[mid - 1] + sorted[mid]))
    } else {
        Some(sorted[mid])
    }
}

/// Reusable FFT plan and scratch buffers for framed YIN pitch detection.
struct YinWorkspace {
    frame_len: usize,
    min_lag: usize,
    max_lag: usize,
    window: usize,
    plan: RealFftPlan64,
    csum: Vec<f64>,
    a_time: Vec<f64>,
    b_time: Vec<f64>,
    a_re: Vec<f64>,
    a_im: Vec<f64>,
    b_re: Vec<f64>,
    b_im: Vec<f64>,
    sc_re: Vec<f64>,
    sc_im: Vec<f64>,
    d: Vec<f64>,
    cmnd: Vec<f64>,
}

impl YinWorkspace {
    fn new(frame_len: usize, sample_rate: f64, min_hz: f64, max_hz: f64) -> Option<Self> {
        if frame_len < 2
            || !sample_rate.is_finite()
            || sample_rate <= 0.0
            || !min_hz.is_finite()
            || !max_hz.is_finite()
            || min_hz <= 0.0
            || max_hz <= min_hz
        {
            return None;
        }
        let min_lag = ((sample_rate / max_hz).floor() as usize).max(1);
        let max_lag = (sample_rate / min_hz).ceil() as usize;
        if max_lag >= frame_len || min_lag > max_lag {
            return None;
        }
        let window = frame_len - max_lag;
        if window < 2 {
            return None;
        }
        let fft_n = (frame_len + window - 1).next_power_of_two().max(4);
        let plan = RealFftPlan64::new(fft_n);
        let spec_len = plan.spectrum_len();
        let sc_len = plan.scratch_len();
        Some(Self {
            frame_len,
            min_lag,
            max_lag,
            window,
            plan,
            csum: vec![0.0_f64; frame_len + 1],
            a_time: vec![0.0_f64; fft_n],
            b_time: vec![0.0_f64; fft_n],
            a_re: vec![0.0_f64; spec_len],
            a_im: vec![0.0_f64; spec_len],
            b_re: vec![0.0_f64; spec_len],
            b_im: vec![0.0_f64; spec_len],
            sc_re: vec![0.0_f64; sc_len],
            sc_im: vec![0.0_f64; sc_len],
            d: vec![0.0_f64; max_lag + 1],
            cmnd: vec![1.0_f64; max_lag + 1],
        })
    }

    fn detect_pitch(&mut self, samples: &[f64], sample_rate: f64) -> Option<f64> {
        if samples.len() != self.frame_len || !samples.iter().all(|v| v.is_finite()) {
            return None;
        }
        let n = self.frame_len;
        let window = self.window;
        let min_lag = self.min_lag;
        let max_lag = self.max_lag;

        // 1. Exact squared difference d(tau) = E_0 + E_tau - 2 * cross(tau) via prefix sums + FFT.
        self.csum[0] = 0.0;
        for (i, &s) in samples.iter().enumerate() {
            self.csum[i + 1] = self.csum[i] + s * s;
        }
        let e0 = self.csum[window];

        self.a_time[..n].copy_from_slice(samples);
        self.a_time[n..].fill(0.0);
        self.b_time[..window].copy_from_slice(&samples[..window]);
        self.b_time[window..].fill(0.0);

        self.plan.rfft_split(
            &self.a_time,
            &mut self.a_re,
            &mut self.a_im,
            &mut self.sc_re,
            &mut self.sc_im,
        );
        self.plan.rfft_split(
            &self.b_time,
            &mut self.b_re,
            &mut self.b_im,
            &mut self.sc_re,
            &mut self.sc_im,
        );
        for k in 0..self.a_re.len() {
            let ar = self.a_re[k];
            let ai = self.a_im[k];
            let br = self.b_re[k];
            let bi = self.b_im[k];
            self.a_re[k] = ar * br + ai * bi;
            self.a_im[k] = ai * br - ar * bi;
        }
        self.plan.irfft_split(
            &self.a_re,
            &self.a_im,
            &mut self.a_time,
            &mut self.sc_re,
            &mut self.sc_im,
        );

        self.d[0] = 0.0;
        for tau in 1..=max_lag {
            let e_tau = self.csum[tau + window] - self.csum[tau];
            self.d[tau] = (e0 + e_tau - 2.0 * self.a_time[tau]).max(0.0);
        }

        // 2. Cumulative mean normalised difference function (CMNDF).
        self.cmnd[0] = 1.0;
        let mut running = 0.0_f64;
        for tau in 1..=max_lag {
            running += self.d[tau];
            self.cmnd[tau] = if running > 1e-15 {
                self.d[tau] * tau as f64 / running
            } else {
                1.0
            };
        }

        // 3. First local minimum below YIN_THRESHOLD; else global minimum <= YIN_UNVOICED_CUTOFF.
        let mut best_tau = None;
        let mut tau = min_lag;
        while tau <= max_lag {
            if self.cmnd[tau] < YIN_THRESHOLD {
                while tau < max_lag && self.cmnd[tau + 1] < self.cmnd[tau] {
                    tau += 1;
                }
                best_tau = Some(tau);
                break;
            }
            tau += 1;
        }

        let tau = match best_tau {
            Some(t) => t,
            None => {
                let mut min_t = min_lag;
                let mut min_v = self.cmnd[min_lag];
                for (t, &v) in self
                    .cmnd
                    .iter()
                    .enumerate()
                    .take(max_lag + 1)
                    .skip(min_lag + 1)
                {
                    if v < min_v {
                        min_v = v;
                        min_t = t;
                    }
                }
                if min_v > YIN_UNVOICED_CUTOFF {
                    return None;
                }
                min_t
            }
        };

        let (refined, _) = parabolic_extremum(&self.cmnd, tau, false);
        if refined <= 0.0 || !refined.is_finite() {
            return None;
        }
        Some(sample_rate / refined)
    }
}

/// Estimate one-frame fundamental frequency in Hz with FFT-accelerated YIN.
///
/// Implements de Cheveigné & Kawahara (2002): fixed-window squared difference
/// function computed via prefix energy and radix-2 FFT cross-correlation,
/// cumulative mean normalisation, first local dip below `0.15` (with
/// global-minimum fallback when `<= 0.5`), and parabolic minimum refinement.
///
/// Returns `None` for `< 2` samples, non-finite inputs, `sample_rate <= 0`,
/// `min_hz <= 0`, `max_hz <= min_hz`, a lag interval that does not fit the frame,
/// a difference window `< 2` samples, silence, or aperiodic unvoiced frames.
/// This is single-frame YIN without HMM/pYIN smoothing.
///
/// ```
/// use fluctara_signal::voice_analysis::detect_pitch;
/// let samples: Vec<_> = (0..2000)
///     .map(|i| (std::f64::consts::TAU * 220.0 * i as f64 / 8000.0).sin())
///     .collect();
/// let hz = detect_pitch(&samples, 8000.0, 55.0, 600.0).unwrap();
/// assert!((hz - 220.0).abs() < 1.0);
/// assert!(detect_pitch(&vec![0.0; 2000], 8000.0, 55.0, 600.0).is_none());
/// ```
pub fn detect_pitch(samples: &[f64], sample_rate: f64, min_hz: f64, max_hz: f64) -> Option<f64> {
    let mut workspace = YinWorkspace::new(samples.len(), sample_rate, min_hz, max_hz)?;
    workspace.detect_pitch(samples, sample_rate)
}

/// Mean adjacent absolute period difference divided by mean period (Praat local jitter).
///
/// Periods are seconds (any consistent positive scale cancels).
/// Fewer than two values or mean `< 1e-15` returns `0.0`. The dimensionless ratio is
/// not clamped to `0..1`; callers supply finite positive cycle periods.
pub fn jitter(periods: &[f64]) -> f64 {
    if periods.len() < 2 {
        return 0.0;
    }
    let mean_period: f64 = periods.iter().sum::<f64>() / periods.len() as f64;
    if mean_period < 1e-15 {
        return 0.0;
    }
    let abs_diffs: f64 = periods.windows(2).map(|w| (w[1] - w[0]).abs()).sum();
    abs_diffs / ((periods.len() - 1) as f64 * mean_period)
}

/// Mean adjacent absolute cycle-amplitude difference divided by mean amplitude (Praat local shimmer).
///
/// Supply finite positive cycle amplitudes in consistent units. Fewer than
/// two values or mean `< 1e-15` returns `0.0`. The dimensionless ratio is not clamped to `0..1`.
pub fn shimmer(amplitudes: &[f64]) -> f64 {
    if amplitudes.len() < 2 {
        return 0.0;
    }
    let mean_amp: f64 = amplitudes.iter().sum::<f64>() / amplitudes.len() as f64;
    if mean_amp < 1e-15 {
        return 0.0;
    }
    let abs_diffs: f64 = amplitudes.windows(2).map(|w| (w[1] - w[0]).abs()).sum();
    abs_diffs / ((amplitudes.len() - 1) as f64 * mean_amp)
}

/// Precomputed Hann window, normalised autocorrelation, and shared real FFT plan
/// with reusable scratch buffers so framed HNR avoids per-frame heap allocations.
struct HannAutocorr {
    window: Vec<f64>,
    rw_norm: Vec<f64>,
    plan: RealFftPlan64,
    time_buf: Vec<f64>,
    spec_re: Vec<f64>,
    spec_im: Vec<f64>,
    sc_re: Vec<f64>,
    sc_im: Vec<f64>,
    rx_band: Vec<f64>,
}

impl HannAutocorr {
    fn new(frame_len: usize) -> Self {
        let denom_n = (frame_len.saturating_sub(1)).max(1) as f64;
        let window: Vec<f64> = (0..frame_len)
            .map(|i| 0.5 - 0.5 * (TAU * i as f64 / denom_n).cos())
            .collect();
        let fft_n = (2 * frame_len - 1).next_power_of_two().max(4);
        let plan = RealFftPlan64::new(fft_n);
        let mut time_buf = vec![0.0_f64; fft_n];
        time_buf[..frame_len].copy_from_slice(&window);
        let mut spec_re = vec![0.0_f64; plan.spectrum_len()];
        let mut spec_im = vec![0.0_f64; plan.spectrum_len()];
        let mut sc_re = vec![0.0_f64; plan.scratch_len()];
        let mut sc_im = vec![0.0_f64; plan.scratch_len()];
        plan.rfft_split(
            &time_buf,
            &mut spec_re,
            &mut spec_im,
            &mut sc_re,
            &mut sc_im,
        );
        for (re_v, im_v) in spec_re.iter_mut().zip(spec_im.iter_mut()) {
            *re_v = *re_v * *re_v + *im_v * *im_v;
            *im_v = 0.0;
        }
        plan.irfft_split(&spec_re, &spec_im, &mut time_buf, &mut sc_re, &mut sc_im);
        let rw0 = time_buf[0].max(1e-30);
        let rw_norm = time_buf[..frame_len].iter().map(|&v| v / rw0).collect();
        Self {
            window,
            rw_norm,
            plan,
            time_buf,
            spec_re,
            spec_im,
            sc_re,
            sc_im,
            rx_band: Vec::with_capacity(frame_len / 2 + 1),
        }
    }

    /// Boersma (1993) window-corrected normalised autocorrelation peak around `sr / f0`.
    fn boersma_r_peak(&mut self, frame: &[f64], sample_rate: f64, f0: f64) -> Option<f64> {
        let n = frame.len();
        if n < 8 || n != self.window.len() || !f0.is_finite() || f0 <= 0.0 {
            return None;
        }
        let t0 = sample_rate / f0;
        let lo = ((0.85 * t0).round() as usize).max(1);
        let hi = ((1.15 * t0).round() as usize).min(n / 2);
        if hi < lo {
            return None;
        }

        let mean = frame.iter().sum::<f64>() / n as f64;
        for (dst, (&s, &w)) in self
            .time_buf
            .iter_mut()
            .zip(frame.iter().zip(self.window.iter()))
        {
            *dst = (s - mean) * w;
        }
        self.time_buf[n..].fill(0.0);
        self.plan.rfft_split(
            &self.time_buf,
            &mut self.spec_re,
            &mut self.spec_im,
            &mut self.sc_re,
            &mut self.sc_im,
        );
        for (re_v, im_v) in self.spec_re.iter_mut().zip(self.spec_im.iter_mut()) {
            *re_v = *re_v * *re_v + *im_v * *im_v;
            *im_v = 0.0;
        }
        self.plan.irfft_split(
            &self.spec_re,
            &self.spec_im,
            &mut self.time_buf,
            &mut self.sc_re,
            &mut self.sc_im,
        );

        let ra0 = self.time_buf[0];
        if ra0 <= 1e-15 {
            return None;
        }

        self.rx_band.clear();
        for (&r_val, &rw) in self.time_buf[lo..=hi].iter().zip(&self.rw_norm[lo..=hi]) {
            let ra_norm = r_val / ra0;
            let rx = if rw > 1e-6 { ra_norm / rw } else { 0.0 };
            self.rx_band.push(rx);
        }
        let mut best_k = 0_usize;
        let mut best_val = f64::NEG_INFINITY;
        for (k, &v) in self.rx_band.iter().enumerate() {
            if v > best_val {
                best_val = v;
                best_k = k;
            }
        }
        let (_, r_refined) = parabolic_extremum(&self.rx_band, best_k, true);
        if r_refined <= 0.0 || !r_refined.is_finite() {
            return None;
        }
        Some(r_refined.min(1.0 - 1e-6))
    }
}

/// Convert median Boersma autocorrelation peaks into HNR in dB (`0.0` if none).
fn hnr_from_rpeaks(rpeaks: &[f64]) -> f64 {
    let Some(r_med) = median_finite(rpeaks) else {
        return 0.0;
    };
    let r_clamped = r_med.clamp(1e-6, 1.0 - 1e-6);
    10.0 * (r_clamped / (1.0 - r_clamped)).log10()
}

/// Return `(midpoint, span)` over `slice[lo..hi]`, or `(0.0, 0.0)` when empty.
fn slice_mid_span(slice: &[f64], lo: usize, hi: usize) -> (f64, f64) {
    if lo >= hi || hi > slice.len() {
        return (0.0, 0.0);
    }
    let mut x_max = f64::NEG_INFINITY;
    let mut x_min = f64::INFINITY;
    for &v in &slice[lo..hi] {
        if v > x_max {
            x_max = v;
        }
        if v < x_min {
            x_min = v;
        }
    }
    (0.5 * (x_max + x_min), x_max - x_min)
}

/// Apply one zero-initial-state causal 2nd-order RBJ biquad pass over `input` after mean removal.
fn biquad_pass_zero_mean(input: &[f64], b0: f64, b1: f64, b2: f64, a1: f64, a2: f64) -> Vec<f64> {
    let mean = if input.is_empty() {
        0.0
    } else {
        input.iter().sum::<f64>() / input.len() as f64
    };
    let mut out = Vec::with_capacity(input.len());
    let (mut x1, mut x2, mut y1, mut y2) = (0.0_f64, 0.0_f64, 0.0_f64, 0.0_f64);
    for &raw_x0 in input {
        let x0 = raw_x0 - mean;
        let y0 = b0 * x0 + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2;
        out.push(y0);
        x2 = x1;
        x1 = x0;
        y2 = y1;
        y1 = y0;
    }
    out
}

/// Zero-phase 2nd-order Butterworth high-pass filter at [`SUBAUDIO_HPF_HZ`] (`12 Hz`).
///
/// Removes DC offset and sub-audio breath/microphone baseline wander below the `55 Hz`
/// pitch floor using period-matched linear-detrended boundary extension so finite-clip
/// start/end phase does not excite edge ringing into boundary pulse amplitudes.
fn hpf_subaudio(slice: &[f64], sample_rate: f64, f0_start: f64, f0_end: f64) -> Vec<f64> {
    let n = slice.len();
    if n < 4 || !sample_rate.is_finite() || sample_rate <= 2.5 * SUBAUDIO_HPF_HZ {
        return slice.to_vec();
    }
    let w0 = TAU * SUBAUDIO_HPF_HZ / sample_rate;
    let cos_w = w0.cos();
    let alpha = w0.sin() / std::f64::consts::SQRT_2;
    let a0 = 1.0 + alpha;
    let b0 = (0.5 * (1.0 + cos_w)) / a0;
    let b1 = -(1.0 + cos_w) / a0;
    let b2 = b0;
    let a1 = (-2.0 * cos_w) / a0;
    let a2 = (1.0 - alpha) / a0;

    let p0 = ((sample_rate / f0_start.max(20.0)).round() as usize).clamp(2, n - 1);
    let p1 = ((sample_rate / f0_end.max(20.0)).round() as usize).clamp(2, n - 1);
    let pad = ((0.25 * sample_rate).round() as usize).max(4 * p0.max(p1));
    let mut padded = Vec::with_capacity(n + 2 * pad);

    let left_jump = slice[p0] - slice[0];
    let p0_f = p0 as f64;
    for dist in (1..=pad).rev() {
        let rem = dist % p0;
        let idx = if rem == 0 { 0 } else { p0 - rem };
        padded.push(slice[idx] - (idx as f64 / p0_f) * left_jump);
    }
    padded.extend_from_slice(slice);
    let right_jump = slice[n - 1] - slice[n - 1 - p1];
    let p1_f = p1 as f64;
    for step in 1..=pad {
        let rem = step % p1;
        let u = if rem == 0 { p1 } else { rem };
        padded.push(slice[n - 1 - p1 + u] - ((u as f64 - p1_f) / p1_f) * right_jump);
    }

    let mut fwd = biquad_pass_zero_mean(&padded, b0, b1, b2, a1, a2);
    fwd.reverse();
    let mut bwd = biquad_pass_zero_mean(&fwd, b0, b1, b2, a1, a2);
    bwd.reverse();
    bwd[pad..pad + n].to_vec()
}

/// Extract Praat-style local jitter and local shimmer across all contiguous voiced
/// frame stretches, tracking with local per-frame `T0(t)` and local continuation thresholds.
///
/// Periods and DC-free dominant-excursion cycle peak amplitudes (after zero-phase `12 Hz`
/// sub-audio baseline removal) are pooled across all contiguous voiced chains without ever
/// pairing across unvoiced pauses or loudness-step chain re-seeds.
fn cycle_jitter_shimmer_voiced(
    x: &[f64],
    sample_rate: f64,
    frame_len: usize,
    hop: usize,
    frame_f0: &[Option<f64>],
) -> (f64, f64) {
    let n = x.len();
    if n < 8 || frame_f0.is_empty() {
        return (0.0, 0.0);
    }

    let mut sum_t = 0.0_f64;
    let mut count_t = 0_usize;
    let mut sum_dt = 0.0_f64;
    let mut count_dt = 0_usize;

    let (_, global_span) = slice_mid_span(x, 0, n);
    let min_voiced_span = (0.04 * global_span).max(MIN_LOCAL_SPAN);

    let mut weighted_shimmer_sum = 0.0_f64;
    let mut count_da = 0_usize;

    // Identify every maximal contiguous run of voiced frames.
    let mut fi = 0_usize;
    while fi < frame_f0.len() {
        if frame_f0[fi].is_none() {
            fi += 1;
            continue;
        }
        let fi_start = fi;
        while fi + 1 < frame_f0.len() && frame_f0[fi + 1].is_some() {
            fi += 1;
        }
        let fi_end = fi;
        fi += 1;

        // 5-frame median smoothing within the voiced stretch removes isolated octave
        // outliers under high jitter while tracking smooth pitch glides verbatim.
        let stretch_len = fi_end - fi_start + 1;
        let mut smooth_f0 = Vec::with_capacity(stretch_len);
        for rel_i in 0..stretch_len {
            let w_lo = fi_start + rel_i.saturating_sub(2);
            let w_hi = (fi_start + rel_i + 2).min(fi_end);
            let vals: Vec<f64> = frame_f0[w_lo..=w_hi].iter().flatten().copied().collect();
            smooth_f0.push(median_finite(&vals).unwrap_or(VOICE_F0_MIN_HZ));
        }

        let s_start = fi_start * hop;
        let s_end = (fi_end * hop + frame_len).min(n);
        let f0_start = smooth_f0[0];
        let f0_end = *smooth_f0.last().unwrap_or(&f0_start);
        let filtered = hpf_subaudio(&x[s_start..s_end], sample_rate, f0_start, f0_end);

        // Choose analysis polarity per voiced stretch: if negative excursions are strictly
        // more prominent than positive excursions relative to stretch mean, invert the stretch
        // so glottal-flow asymmetry is invariant under microphone/pre-amp polarity inversion.
        let mut st_max = f64::NEG_INFINITY;
        let mut st_min = f64::INFINITY;
        let mut st_sum = 0.0_f64;
        for &v in &filtered {
            if v > st_max {
                st_max = v;
            }
            if v < st_min {
                st_min = v;
            }
            st_sum += v;
        }
        let st_len = filtered.len().max(1) as f64;
        let st_mean = st_sum / st_len;
        let st_span = st_max - st_min;
        let sign = if (st_mean - st_min) > (st_max - st_mean) + 1e-6 * st_span {
            -1.0_f64
        } else {
            1.0_f64
        };
        let stretch: Vec<f64> = filtered.iter().map(|&v| (v - st_mean) * sign).collect();
        let seg_len = stretch.len();

        let local_t0 = |pos: f64| -> f64 {
            let abs_pos = pos + s_start as f64;
            let rel = ((abs_pos - 0.5 * frame_len as f64) / hop as f64).round() as isize;
            let idx = rel.clamp(fi_start as isize, fi_end as isize) as usize;
            sample_rate / smooth_f0[idx - fi_start]
        };

        let mut cursor = 0_usize;
        while cursor < seg_len {
            let t0_seed = local_t0(cursor as f64);
            let min_remaining = (2.5 * t0_seed).ceil() as usize;
            if seg_len - cursor < min_remaining {
                break;
            }

            let seed_end = (cursor + (1.5 * t0_seed).ceil() as usize).min(seg_len);
            let (seed_mid, seed_span) = slice_mid_span(&stretch, cursor, seed_end);
            if !seed_span.is_finite() || seed_span <= min_voiced_span {
                cursor += (t0_seed.floor() as usize).max(1);
                continue;
            }
            let start_thresh = seed_mid + CHAIN_START_SPAN_FRAC * seed_span;
            let Some(rel_start) = stretch[cursor..seed_end]
                .iter()
                .position(|&v| v >= start_thresh)
            else {
                cursor += ((0.75 * t0_seed).floor() as usize).max(1);
                continue;
            };
            let first_above = cursor + rel_start;
            let init_end = (first_above + (0.75 * t0_seed).ceil() as usize).min(seg_len);
            let mut best_idx = first_above;
            let mut best_val = stretch[first_above];
            for (idx, &v) in stretch
                .iter()
                .enumerate()
                .take(init_end)
                .skip(first_above + 1)
            {
                if v > best_val {
                    best_val = v;
                    best_idx = idx;
                }
            }
            if best_idx == cursor || best_idx == 0 || best_idx + 1 >= seg_len {
                if let Some(rel_below) = stretch[first_above..seed_end]
                    .iter()
                    .position(|&v| v < start_thresh)
                {
                    cursor = (cursor + 1).max(first_above + rel_below);
                } else {
                    cursor += ((0.5 * t0_seed).floor() as usize).max(1);
                }
                continue;
            }
            let (first_pos, first_val) = parabolic_extremum(&stretch, best_idx, true);
            let mut chain_t = vec![first_pos];
            let mut chain_a = vec![first_val.max(0.0)];
            let next_cursor;

            loop {
                let last = *chain_t.last().expect("chain_t non-empty");
                let t0 = local_t0(last);
                let lo = (last + PEAK_SEARCH_LO_RATIO * t0).floor() as usize;
                let hi = (last + PEAK_SEARCH_HI_RATIO * t0).ceil() as usize;
                if hi >= seg_len.saturating_sub(1) || lo >= hi {
                    next_cursor = seg_len;
                    break;
                }
                let loc_lo = (last - 0.25 * t0).floor().max(0.0) as usize;
                let loc_hi = (hi + 1).min(seg_len);
                let (loc_mid, loc_span) = slice_mid_span(&stretch, loc_lo, loc_hi);
                let cont_thresh = loc_mid + CHAIN_CONT_SPAN_FRAC * loc_span;

                let mut pk_idx = lo;
                let mut pk_val = stretch[lo];
                for (idx, &v) in stretch.iter().enumerate().take(hi + 1).skip(lo + 1) {
                    if v > pk_val {
                        pk_val = v;
                        pk_idx = idx;
                    }
                }
                if !loc_span.is_finite() || loc_span <= min_voiced_span || pk_val < cont_thresh {
                    next_cursor = lo.max(last.ceil() as usize + 1);
                    break;
                }
                let (pos, val) = parabolic_extremum(&stretch, pk_idx, true);
                chain_t.push(pos);
                chain_a.push(val.max(0.0));
            }

            if chain_t.len() >= 3 {
                let m = chain_t.len() - 1;
                let mut periods = Vec::with_capacity(m);
                for k in 0..m {
                    periods.push((chain_t[k + 1] - chain_t[k]) / sample_rate);
                }
                sum_t += periods.iter().sum::<f64>();
                count_t += m;
                sum_dt += periods.windows(2).map(|w| (w[1] - w[0]).abs()).sum::<f64>();
                count_dt += m - 1;

                let chain_mean_a = chain_a.iter().sum::<f64>() / chain_a.len() as f64;
                if chain_mean_a > 1e-12 {
                    let chain_da: f64 = chain_a.windows(2).map(|w| (w[1] - w[0]).abs()).sum();
                    weighted_shimmer_sum += chain_da / chain_mean_a;
                    count_da += chain_a.len() - 1;
                }
            }

            cursor = next_cursor.max(cursor + 1);
        }
    }

    let jitter_val = if count_dt >= 1 && count_t >= 2 {
        let mean_t = sum_t / count_t as f64;
        if mean_t > 1e-12 {
            (sum_dt / count_dt as f64) / mean_t
        } else {
            0.0
        }
    } else {
        0.0
    };

    let shimmer_val = if count_da >= 1 {
        weighted_shimmer_sum / count_da as f64
    } else {
        0.0
    };

    (jitter_val, shimmer_val)
}

/// Internal framed analysis shared by [`analyze_voice`] and [`hnr`].
struct FramedAnalysis {
    x: Vec<f64>,
    frame_len: usize,
    hop: usize,
    frame_f0: Vec<Option<f64>>,
    voiced_f0s: Vec<f64>,
    rpeaks: Vec<f64>,
}

fn analyze_frames(samples: &[f64], sample_rate: f64) -> Option<FramedAnalysis> {
    let n = samples.len();
    if n < 8
        || !sample_rate.is_finite()
        || sample_rate <= 0.0
        || !samples.iter().all(|v| v.is_finite())
    {
        return None;
    }
    let mean = samples.iter().sum::<f64>() / n as f64;
    let x: Vec<f64> = samples.iter().map(|&s| s - mean).collect();

    let mut frame_len = ((sample_rate * VOICE_HNR_FRAME_MS / 1000.0).round() as usize).max(8);
    let hop = ((sample_rate * VOICE_HNR_HOP_MS / 1000.0).round() as usize).max(1);

    let starts: Vec<usize> = if n < frame_len {
        frame_len = n;
        vec![0]
    } else {
        let mut s = Vec::new();
        let mut pos = 0_usize;
        while pos + frame_len <= n {
            s.push(pos);
            pos += hop;
        }
        s
    };

    let mut hann = HannAutocorr::new(frame_len);
    let mut yin = YinWorkspace::new(frame_len, sample_rate, VOICE_F0_MIN_HZ, VOICE_F0_MAX_HZ);
    let mut frame_f0 = Vec::with_capacity(starts.len());
    let mut voiced_f0s = Vec::new();
    let mut rpeaks = Vec::new();
    for &start in &starts {
        let frame = &x[start..start + frame_len];
        let f0 = yin
            .as_mut()
            .and_then(|ws| ws.detect_pitch(frame, sample_rate));
        frame_f0.push(f0);
        if let Some(hz) = f0 {
            voiced_f0s.push(hz);
            if let Some(rpk) = hann.boersma_r_peak(frame, sample_rate, hz) {
                rpeaks.push(rpk);
            }
        }
    }

    Some(FramedAnalysis {
        x,
        frame_len,
        hop,
        frame_f0,
        voiced_f0s,
        rpeaks,
    })
}

/// Boersma (1993) window-corrected autocorrelation Harmonics-to-Noise Ratio in dB.
///
/// Runs framed YIN (`55–600 Hz`, `80 ms` frames, `20 ms` hop) and evaluates the
/// Hann window-corrected autocorrelation peak $r_x(\tau) = r_a(\tau) / r_w(\tau)$
/// around each voiced frame's fundamental period, reporting
/// `10 * log10(r / (1 - r))` from the median voiced peak. Returns `0.0` for
/// unvoiced, silent, non-finite, or too-short inputs. This is an acoustic
/// feature, not a clinical vocal pathology assessment.
pub fn hnr(samples: &[f64], sample_rate: f64) -> f64 {
    match analyze_frames(samples, sample_rate) {
        Some(f) => hnr_from_rpeaks(&f.rpeaks),
        None => 0.0,
    }
}

/// Descriptive voice features, without disease or identity inference.
///
/// Pitch uses framed YIN across `55–600 Hz` (`80 ms` frames, `20 ms` hop); HNR
/// uses Boersma (1993) window-corrected autocorrelation over voiced frames;
/// jitter and shimmer pool fundamental-period-locked parabolic cycle periods and
/// DC-free dominant-excursion cycle peak amplitudes across all contiguous voiced stretches.
pub struct VoiceBiomarkers {
    /// Median voiced YIN fundamental frequency in Hz (`55–600 Hz`), or `None` when unvoiced.
    pub pitch_hz: Option<f64>,
    /// Population standard deviation of voiced YIN fundamental frequencies in Hz (`0.0` with `< 2` voiced frames).
    pub pitch_std_hz: f64,
    /// Local relative cycle-to-cycle period jitter (dimensionless ratio).
    pub jitter_relative: f64,
    /// Local relative cycle-to-cycle dominant-excursion shimmer (dimensionless ratio).
    pub shimmer_relative: f64,
    /// Boersma (1993) autocorrelation Harmonics-to-Noise Ratio in dB (`0.0` when unvoiced).
    pub hnr_db: f64,
}

/// Compute pitch, HNR, local jitter, and local shimmer on `80 ms` frames (`20 ms` hop).
///
/// `sample_rate` is in Hz. Matches `fluctara.voiceai.acoustics.analyze` across
/// stationary vowels, multi-syllable speech with pauses or loudness steps, and
/// gliding pitch trajectories (`55–600 Hz`). When no voiced frame is detected
/// (`pitch_hz == None`), jitter, shimmer, and HNR are reported as `0.0`. There is
/// no HMM smoothing, speaker identification, or clinical calibration.
///
/// ```
/// use fluctara_signal::voice_analysis::analyze_voice;
/// let samples: Vec<_> = (0..16000)
///     .map(|i| (std::f64::consts::TAU * 150.0 * i as f64 / 16000.0).sin())
///     .collect();
/// let features = analyze_voice(&samples, 16000.0);
/// assert!((features.pitch_hz.unwrap() - 150.0).abs() < 1.0);
/// assert!(features.jitter_relative < 0.005);
/// assert!(features.hnr_db > 25.0);
/// ```
pub fn analyze_voice(samples: &[f64], sample_rate: f64) -> VoiceBiomarkers {
    let Some(frames) = analyze_frames(samples, sample_rate) else {
        return VoiceBiomarkers {
            pitch_hz: None,
            pitch_std_hz: 0.0,
            jitter_relative: 0.0,
            shimmer_relative: 0.0,
            hnr_db: 0.0,
        };
    };
    let Some(pitch_hz) = median_finite(&frames.voiced_f0s) else {
        return VoiceBiomarkers {
            pitch_hz: None,
            pitch_std_hz: 0.0,
            jitter_relative: 0.0,
            shimmer_relative: 0.0,
            hnr_db: 0.0,
        };
    };
    let pitch_std_hz = if frames.voiced_f0s.len() >= 2 {
        let n = frames.voiced_f0s.len() as f64;
        let mean = frames.voiced_f0s.iter().sum::<f64>() / n;
        let var = frames
            .voiced_f0s
            .iter()
            .map(|&v| (v - mean) * (v - mean))
            .sum::<f64>()
            / n;
        if var.is_finite() && var > 0.0 {
            var.sqrt()
        } else {
            0.0
        }
    } else {
        0.0
    };
    let hnr_db = hnr_from_rpeaks(&frames.rpeaks);
    let (jitter_relative, shimmer_relative) = cycle_jitter_shimmer_voiced(
        &frames.x,
        sample_rate,
        frames.frame_len,
        frames.hop,
        &frames.frame_f0,
    );
    VoiceBiomarkers {
        pitch_hz: Some(pitch_hz),
        pitch_std_hz,
        jitter_relative,
        shimmer_relative,
        hnr_db,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn synthetic_harmonic_voice(
        sr: f64,
        seconds: f64,
        f0_fn: impl Fn(f64) -> f64,
        jitter_target: f64,
        shimmer_target: f64,
        amp: f64,
        seed: u64,
    ) -> Vec<f64> {
        // Deterministic LCG + Box-Muller for reproducible cycle-by-cycle synthesis.
        let mut state = seed;
        let mut next_u01 = || -> f64 {
            state = state
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            (((state >> 11) as f64) + 0.5) / ((1_u64 << 53) as f64)
        };
        let mut next_norm = || -> f64 {
            let u1 = next_u01().max(1e-12);
            let u2 = next_u01();
            (-2.0 * u1.ln()).sqrt() * (TAU * u2).cos()
        };

        let sigma_j = jitter_target * std::f64::consts::PI.sqrt() / 2.0;
        let sigma_s = shimmer_target * std::f64::consts::PI.sqrt() / 2.0;
        let mut out = Vec::with_capacity((sr * seconds) as usize + 1024);
        let mut t_total = 0.0_f64;
        while t_total < seconds {
            let f0 = f0_fn(t_total);
            let period = (1.0 / f0) * (1.0 + sigma_j * next_norm()).max(0.5);
            let a = amp * (1.0 + sigma_s * next_norm()).max(0.2);
            let n_cyc = (period * sr).round().max(4.0) as usize;
            for i in 0..n_cyc {
                let tt = i as f64 / n_cyc as f64;
                let mut v = 0.0_f64;
                for h in 1..=12 {
                    if (h as f64) * f0 < 0.45 * sr {
                        v += (TAU * (h as f64) * tt).sin() / (h as f64);
                    }
                }
                out.push(0.5 * a * v);
            }
            t_total += n_cyc as f64 / sr;
        }
        out
    }

    #[test]
    fn yin_detects_full_human_range_55_to_600_hz_without_octave_errors() {
        let sr = 44_100.0;
        for &target_hz in &[55.0, 60.0, 80.0, 120.0, 220.0, 440.0, 550.0, 600.0] {
            let n = (sr * 0.25) as usize;
            let samples: Vec<f64> = (0..n)
                .map(|i| {
                    let t = i as f64 / sr;
                    0.6 * (TAU * target_hz * t).sin() + 0.3 * (TAU * 2.0 * target_hz * t).sin()
                })
                .collect();
            let got = detect_pitch(&samples, sr, VOICE_F0_MIN_HZ, VOICE_F0_MAX_HZ)
                .expect("voiced tone must detect pitch");
            let rel_err = (got - target_hz).abs() / target_hz;
            assert!(
                rel_err < 0.01,
                "target={target_hz} Hz got={got:.3} Hz rel_err={rel_err:.4}"
            );
        }
    }

    #[test]
    fn boersma_hnr_matches_calibrated_synthetic_snr_across_range() {
        let sr = 44_100.0;
        let n = (sr * 0.6) as usize;
        let clean: Vec<f64> = (0..n)
            .map(|i| {
                let t = i as f64 / sr;
                (TAU * 150.0 * t).sin() + 0.4 * (TAU * 300.0 * t).sin()
            })
            .collect();
        let sig_power = clean.iter().map(|v| v * v).sum::<f64>() / n as f64;
        let mut state = 0x5EED_CAFE_1234_5678_u64;
        let mut noise_unit = Vec::with_capacity(n);
        for _ in 0..n {
            state = state
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            let u1 = ((((state >> 11) as f64) + 0.5) / ((1_u64 << 53) as f64)).max(1e-12);
            state = state
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            let u2 = (((state >> 11) as f64) + 0.5) / ((1_u64 << 53) as f64);
            noise_unit.push((-2.0 * u1.ln()).sqrt() * (TAU * u2).cos());
        }
        let noise_power = noise_unit.iter().map(|v| v * v).sum::<f64>() / n as f64;
        for &target_db in &[5.0_f64, 10.0, 20.0, 30.0] {
            let scale = (sig_power / (noise_power * 10.0_f64.powf(target_db / 10.0))).sqrt();
            let mixed: Vec<f64> = clean
                .iter()
                .zip(noise_unit.iter())
                .map(|(s, w)| s + scale * w)
                .collect();
            let got = hnr(&mixed, sr);
            assert!(
                (got - target_db).abs() < 2.0,
                "target={target_db} dB got={got:.2} dB"
            );
        }
    }

    #[test]
    fn hpf_subaudio_strips_dc_and_low_frequency_drift_without_edge_ringing() {
        use std::f64::consts::PI;
        let sr = 16_000.0_f64;
        let n = 16_000;
        let signal: Vec<f64> = (0..n)
            .map(|i| {
                let t = i as f64 / sr;
                0.8 + 0.4 * (2.0 * PI * 2.0 * t).sin() + 1.9 * (2.0 * PI * 150.0 * t).cos()
            })
            .collect();
        let filtered = hpf_subaudio(&signal, sr, 150.0, 150.0);
        assert_eq!(filtered.len(), n);
        let mean: f64 = filtered.iter().sum::<f64>() / n as f64;
        assert!(mean.abs() < 1e-2, "residual mean {mean} too large");
        let early_peak = filtered[..500]
            .iter()
            .fold(0.0_f64, |acc, &v| acc.max(v.abs()));
        assert!(
            (early_peak - 1.9).abs() < 0.08,
            "even-reflection edge peak {early_peak} drifted from 1.9"
        );
    }

    #[test]
    fn two_lobe_bipolar_shimmer_is_accurate_and_polarity_symmetric() {
        use std::f64::consts::PI;
        let sr = 44_100.0_f64;
        let f0 = 150.0_f64;
        let period = (sr / f0).round() as usize;
        let mut x = Vec::with_capacity(period * 160);
        for c in 0..160 {
            let amp = if c % 2 == 0 { 1.03 } else { 0.97 };
            for i in 0..period {
                let theta = 2.0 * PI * (i as f64) / (period as f64);
                x.push(amp * (0.6 * theta.sin() + 0.15 * (2.0 * theta).sin()));
            }
        }
        let inv: Vec<f64> = x.iter().map(|v| -v).collect();
        let r_pos = analyze_voice(&x, sr);
        let r_neg = analyze_voice(&inv, sr);
        assert!(
            (r_pos.shimmer_relative - r_neg.shimmer_relative).abs() < 1e-12,
            "polarity asymmetry: pos={} neg={}",
            r_pos.shimmer_relative,
            r_neg.shimmer_relative
        );
        assert!(
            (r_pos.shimmer_relative - 0.06).abs() < 0.004,
            "two-lobe shimmer {} drifted from expected 0.06",
            r_pos.shimmer_relative
        );
    }

    #[test]
    fn sawtooth_source_shimmer_is_accurate_not_halved() {
        let sr = 44_100.0;
        for &(j_t, s_t) in &[(0.005, 0.02), (0.01, 0.03), (0.02, 0.05), (0.05, 0.10)] {
            let x = synthetic_harmonic_voice(sr, 2.0, |_| 120.0, j_t, s_t, 0.5, 42);
            let f = analyze_voice(&x, sr);
            assert!(
                (f.shimmer_relative - s_t).abs() <= s_t * 0.30,
                "target shimmer={s_t} got={:.4}",
                f.shimmer_relative
            );
            assert!(
                (f.jitter_relative - j_t).abs() <= (j_t * 0.35).max(0.003),
                "target jitter={j_t} got={:.4}",
                f.jitter_relative
            );
        }
    }

    #[test]
    fn paused_speech_clean_first_pools_subsequent_jittered_syllables() {
        let sr = 44_100.0;
        let sil = vec![0.0_f64; (0.25 * sr) as usize];
        let seg_clean = synthetic_harmonic_voice(sr, 0.4, |_| 120.0, 0.0, 0.0, 0.5, 101);
        let seg_pert1 = synthetic_harmonic_voice(sr, 0.4, |_| 120.0, 0.03, 0.06, 0.5, 202);
        let seg_pert2 = synthetic_harmonic_voice(sr, 0.4, |_| 120.0, 0.03, 0.06, 0.5, 303);
        let mut clean_first = Vec::new();
        clean_first.extend_from_slice(&seg_clean);
        clean_first.extend_from_slice(&sil);
        clean_first.extend_from_slice(&seg_pert1);
        clean_first.extend_from_slice(&sil);
        clean_first.extend_from_slice(&seg_pert2);
        let r1 = analyze_voice(&clean_first, sr);
        assert!(
            r1.jitter_relative > 0.012 && r1.jitter_relative < 0.032,
            "clean_first jitter={:.4}",
            r1.jitter_relative
        );
        assert!(
            r1.shimmer_relative > 0.025 && r1.shimmer_relative < 0.060,
            "clean_first shimmer={:.4}",
            r1.shimmer_relative
        );
    }

    #[test]
    fn paused_speech_jittered_first_pools_subsequent_clean_syllables() {
        let sr = 44_100.0;
        let sil = vec![0.0_f64; (0.25 * sr) as usize];
        let seg_clean = synthetic_harmonic_voice(sr, 0.4, |_| 120.0, 0.0, 0.0, 0.5, 101);
        let seg_pert1 = synthetic_harmonic_voice(sr, 0.4, |_| 120.0, 0.03, 0.06, 0.5, 202);
        let mut pert_first = Vec::new();
        pert_first.extend_from_slice(&seg_pert1);
        pert_first.extend_from_slice(&sil);
        pert_first.extend_from_slice(&seg_clean);
        pert_first.extend_from_slice(&sil);
        pert_first.extend_from_slice(&seg_clean);
        let r2 = analyze_voice(&pert_first, sr);
        assert!(
            r2.jitter_relative > 0.005 && r2.jitter_relative < 0.018,
            "pert_first jitter={:.4}",
            r2.jitter_relative
        );
    }

    #[test]
    fn loud_clean_followed_by_quiet_jittered_syllables_without_pause_pools_all_cycles() {
        let sr = 44_100.0;
        let seg_clean = synthetic_harmonic_voice(sr, 0.4, |_| 120.0, 0.0, 0.0, 0.5, 101);
        let seg_quiet1 = synthetic_harmonic_voice(sr, 0.4, |_| 120.0, 0.03, 0.06, 0.12, 404);
        let seg_quiet2 = synthetic_harmonic_voice(sr, 0.4, |_| 120.0, 0.03, 0.06, 0.12, 505);
        let mut loud_quiet = Vec::new();
        loud_quiet.extend_from_slice(&seg_clean);
        loud_quiet.extend_from_slice(&seg_quiet1);
        loud_quiet.extend_from_slice(&seg_quiet2);
        let r3 = analyze_voice(&loud_quiet, sr);
        assert!(
            r3.jitter_relative > 0.012 && r3.jitter_relative < 0.032,
            "loud_quiet jitter={:.4}",
            r3.jitter_relative
        );
        assert!(
            r3.shimmer_relative > 0.025 && r3.shimmer_relative < 0.065,
            "loud_quiet shimmer={:.4}",
            r3.shimmer_relative
        );
    }

    #[test]
    fn pitch_glides_100_to_180_and_250hz_preserve_pitch_hnr_and_jitter() {
        let sr = 44_100.0;
        let glide180 = synthetic_harmonic_voice(sr, 1.0, |t| 100.0 + 80.0 * t, 0.01, 0.0, 0.5, 606);
        let r4 = analyze_voice(&glide180, sr);
        let p4 = r4.pitch_hz.expect("100->180 Hz glide must detect pitch");
        assert!(p4 > 125.0 && p4 < 155.0, "glide180 pitch={p4:.2}");
        assert!(r4.hnr_db > 15.0, "glide180 hnr={:.2}", r4.hnr_db);
        assert!(
            r4.jitter_relative > 0.005 && r4.jitter_relative < 0.025,
            "glide180 jitter={:.4}",
            r4.jitter_relative
        );

        let glide250 =
            synthetic_harmonic_voice(sr, 1.0, |t| 100.0 + 150.0 * t, 0.01, 0.0, 0.5, 707);
        let r5 = analyze_voice(&glide250, sr);
        let p5 = r5.pitch_hz.expect("100->250 Hz glide must detect pitch");
        assert!(p5 > 155.0 && p5 < 195.0, "glide250 pitch={p5:.2}");
        assert!(
            r5.jitter_relative > 0.005 && r5.jitter_relative < 0.030,
            "glide250 jitter={:.4}",
            r5.jitter_relative
        );
    }

    #[test]
    fn peak_search_window_rejects_secondary_harmonic_spike_at_058_t0() {
        let sr = 44_100.0;
        let f0 = 120.0;
        let n = (sr * 0.6) as usize;
        let t0_s = 1.0 / f0;
        let bimodal: Vec<f64> = (0..n)
            .map(|i| {
                let t = i as f64 / sr;
                let base = 0.6 * (TAU * f0 * t).sin() + 0.25 * (TAU * 2.0 * f0 * t).sin();
                let cyc = (t / t0_s).floor() as usize;
                let phase = (t / t0_s).fract();
                let spike = if cyc % 3 == 1 {
                    2.20 * (-((phase - 0.78) / 0.015).powi(2)).exp()
                } else {
                    0.0
                };
                base + spike
            })
            .collect();
        let rb = analyze_voice(&bimodal, sr);
        assert!(
            rb.pitch_hz.is_some(),
            "bimodal harmonic waveform must remain voiced"
        );
        assert!(
            rb.jitter_relative < 0.005,
            "bimodal harmonic waveform jitter={:.4} (expected < 0.005)",
            rb.jitter_relative
        );
    }

    #[test]
    fn continuation_threshold_stops_chain_before_low_level_tail_noise() {
        // An abrupt drop from amplitude 1.0 to 0.12
        // keeps `loc_span = 2.0 >> min_voiced_span (0.08)` across the boundary, so ONLY
        // `pk_val < cont_thresh` stops the chain before it walks across the step cliff.
        let sr = 16_000.0;
        let f0 = 150.0;
        let n_voiced = (0.35 * sr) as usize;
        let n_quiet = (0.20 * sr) as usize;
        let mut x = Vec::with_capacity(n_voiced + n_quiet);
        for i in 0..n_voiced {
            let t = i as f64 / sr;
            x.push((TAU * f0 * t).sin() + 0.35 * (2.0 * TAU * f0 * t).sin());
        }
        for i in 0..n_quiet {
            let t = (n_voiced + i) as f64 / sr;
            x.push(0.12 * ((TAU * f0 * t).sin() + 0.35 * (2.0 * TAU * f0 * t).sin()));
        }
        let res = analyze_voice(&x, sr);
        assert!(
            res.shimmer_relative < 0.015,
            "continuation threshold must break chain at 1.0 -> 0.12 cliff (shimmer={:.5})",
            res.shimmer_relative
        );
    }

    #[test]
    fn shimmer_is_polarity_invariant_and_rejects_subaudio_baseline_wander() {
        // Verifies polarity invariance (x vs -x) on symmetric sawtooth, asymmetric glottal
        // impulse, and Rosenberg glottal-flow derivative (pinning stretch polarity inversion
        // directly in `fluctara-signal`), plus 2 Hz sub-audio baseline wander rejection.
        let sr = 44_100.0;
        let target_s = 0.03;
        let synth = |asymmetric_glottal: bool| -> Vec<f64> {
            let mut state: u64 = 0x5EED_1143;
            let mut next_u = || -> f64 {
                state = state
                    .wrapping_mul(6364136223846793005)
                    .wrapping_add(1442695040888963407);
                let u = ((state >> 11) as f64) / ((1_u64 << 53) as f64);
                2.0 * u - 1.0
            };
            let mut out = Vec::with_capacity((0.9 * sr) as usize);
            let mut t_cur = 0.0_f64;
            while t_cur < 0.9 {
                let per = (1.0 / 150.0) * (1.0 + 0.01 * next_u());
                let amp = 1.0 + 1.5 * target_s * next_u();
                let n_cyc = (per * sr).round().max(8.0) as usize;
                for k in 0..n_cyc {
                    let phi = (k as f64) / (n_cyc as f64);
                    let w = if asymmetric_glottal {
                        // Strongly asymmetric glottal-like impulse (narrow positive peak, broad base)
                        (-7.0 * phi).exp() * (TAU * phi).sin()
                    } else {
                        // -6 dB/oct bandlimited sawtooth (odd-symmetric)
                        let mut s = 0.0;
                        for h in 1..=12 {
                            s += (TAU * (h as f64) * phi).sin() / (h as f64);
                        }
                        s
                    };
                    out.push(amp * w);
                }
                t_cur += per;
            }
            out
        };

        for asymmetric in [false, true] {
            let pos = synth(asymmetric);
            let neg: Vec<f64> = pos.iter().map(|&v| -v).collect();
            let r_pos = analyze_voice(&pos, sr);
            let r_neg = analyze_voice(&neg, sr);
            assert!(
                r_pos.shimmer_relative > 0.022 && r_pos.shimmer_relative < 0.042,
                "asymmetric={asymmetric} pos shimmer {:.5} outside ~3% target",
                r_pos.shimmer_relative
            );
            assert!(
                r_neg.shimmer_relative > 0.022 && r_neg.shimmer_relative < 0.042,
                "asymmetric={asymmetric} neg shimmer {:.5} outside ~3% target",
                r_neg.shimmer_relative
            );
            let rel_diff = (r_pos.shimmer_relative - r_neg.shimmer_relative).abs()
                / r_pos.shimmer_relative.max(1e-9);
            assert!(
                rel_diff < 0.10,
                "asymmetric={asymmetric}: polarity x vs -x shimmer diverged by {:.1}% ({:.5} vs {:.5})",
                100.0 * rel_diff,
                r_pos.shimmer_relative,
                r_neg.shimmer_relative
            );
            // DC offset invariance.
            let dc_shifted: Vec<f64> = pos.iter().map(|&v| v + 2.5).collect();
            let r_dc = analyze_voice(&dc_shifted, sr);
            assert!(
                (r_dc.shimmer_relative - r_pos.shimmer_relative).abs() < 1e-4,
                "asymmetric={asymmetric}: DC offset altered shimmer ({:.5} vs {:.5})",
                r_dc.shimmer_relative,
                r_pos.shimmer_relative
            );
        }
        // Slow sub-audio 2 Hz breath/mic baseline drift on a clean 150 Hz voice must not inject
        // spurious shimmer under peak-to-trough amplitude (verifies sub-audio baseline rejection).
        let n_clean = (0.9 * sr) as usize;
        let clean_drift: Vec<f64> = (0..n_clean)
            .map(|i| {
                let t = i as f64 / sr;
                (TAU * 150.0 * t).sin()
                    + 0.35 * (2.0 * TAU * 150.0 * t).sin()
                    + 0.45 * (TAU * 2.0 * t).sin()
            })
            .collect();
        let r_drift = analyze_voice(&clean_drift, sr);
        assert!(
            r_drift.shimmer_relative < 0.005,
            "2 Hz baseline wander must be suppressed by sub-audio HPF (got {:.5})",
            r_drift.shimmer_relative
        );

        // Asymmetric Rosenberg glottal-flow derivative (sharp negative closure spike vs broad
        // positive opening lobe): negating the waveform must yield identical jitter and shimmer.
        let mut r_state: u64 = 0xA1B2_C3D4_E5F6_0708;
        let mut r_u01 = || -> f64 {
            r_state = r_state
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            (((r_state >> 11) as f64) + 0.5) / ((1_u64 << 53) as f64)
        };
        let mut r_norm = || -> f64 {
            let u1 = r_u01().max(1e-12);
            let u2 = r_u01();
            (-2.0 * u1.ln()).sqrt() * (TAU * u2).cos()
        };
        let sj = 0.01 * std::f64::consts::PI.sqrt() / 2.0;
        let ss = 0.03 * std::f64::consts::PI.sqrt() / 2.0;
        let mut rosen = Vec::with_capacity((1.2 * sr) as usize);
        let mut t_acc = 0.0_f64;
        while t_acc < 1.2 {
            let per = (1.0 / 150.0) * (1.0 + sj * r_norm()).max(0.5);
            let amp = 0.5 * (1.0 + ss * r_norm()).max(0.2);
            let n_cyc = (per * sr).round().max(16.0) as usize;
            let (tp, tn) = (0.4_f64, 0.16_f64);
            let g: Vec<f64> = (0..n_cyc)
                .map(|i| {
                    let tt = i as f64 / n_cyc as f64;
                    if tt < tp {
                        0.5 * (1.0 - (std::f64::consts::PI * tt / tp).cos())
                    } else if tt < tp + tn {
                        (std::f64::consts::PI * (tt - tp) / (2.0 * tn)).cos()
                    } else {
                        0.0
                    }
                })
                .collect();
            for i in 0..n_cyc {
                let dg = if i == 0 {
                    g[1] - g[0]
                } else if i + 1 == n_cyc {
                    g[n_cyc - 1] - g[n_cyc - 2]
                } else {
                    0.5 * (g[i + 1] - g[i - 1])
                };
                rosen.push(amp * dg);
            }
            t_acc += n_cyc as f64 / sr;
        }
        let rosen_neg: Vec<f64> = rosen.iter().map(|&v| -v).collect();
        let rp = analyze_voice(&rosen, sr);
        let rn = analyze_voice(&rosen_neg, sr);
        assert!(
            rp.shimmer_relative > 0.022 && rp.shimmer_relative < 0.040,
            "Rosenberg pos shimmer {:.5} must track ~3% nominal",
            rp.shimmer_relative
        );
        assert!(
            (rp.shimmer_relative - rn.shimmer_relative).abs() < 1e-9,
            "Rosenberg x vs -x shimmer must match exactly ({:.6} vs {:.6})",
            rp.shimmer_relative,
            rn.shimmer_relative
        );
        assert!(
            (rp.jitter_relative - rn.jitter_relative).abs() < 1e-9,
            "Rosenberg x vs -x jitter must match exactly ({:.6} vs {:.6})",
            rp.jitter_relative,
            rn.jitter_relative
        );
    }
    #[test]
    fn silence_and_non_finite_return_honest_zeros() {
        let silent = vec![0.0_f64; 4096];
        let s = analyze_voice(&silent, 16_000.0);
        assert!(s.pitch_hz.is_none());
        assert_eq!(s.jitter_relative, 0.0);
        assert_eq!(s.shimmer_relative, 0.0);
        assert_eq!(s.hnr_db, 0.0);

        let mut bad = vec![0.1_f64; 4096];
        bad[100] = f64::NAN;
        let b = analyze_voice(&bad, 16_000.0);
        assert!(b.pitch_hz.is_none());
        assert_eq!(b.hnr_db, 0.0);
        assert_eq!(hnr(&bad, 16_000.0), 0.0);
    }

    #[test]
    fn stationary_sine_shimmer_and_jitter_are_phase_invariant_across_clip_lengths() {
        let sr = 44_100.0;
        for &(f0, periods, max_shim, max_jit) in &[
            (60.0_f64, 12_usize, 1e-4_f64, 1e-4_f64),
            (60.0_f64, 48_usize, 1e-4_f64, 1e-4_f64),
            (55.3_f64, 12_usize, 5e-4_f64, 5e-4_f64),
            (123.7_f64, 12_usize, 5e-4_f64, 5e-4_f64),
        ] {
            let n = ((periods as f64) * sr / f0).round() as usize;
            for k in 0..16 {
                let phi = TAU * (k as f64) / 16.0;
                let samples: Vec<f64> = (0..n)
                    .map(|i| 0.4 * (TAU * f0 * (i as f64) / sr + phi).sin())
                    .collect();
                let res = analyze_voice(&samples, sr);
                let pitch = res.pitch_hz.expect("stationary sine must be voiced");
                assert!(
                    (pitch - f0).abs() < 0.5,
                    "f0={f0} periods={periods} k={k}: pitch={pitch}"
                );
                assert!(
                    res.shimmer_relative < max_shim,
                    "f0={f0} periods={periods} k={k} phi={phi:.3}: shimmer={}",
                    res.shimmer_relative
                );
                assert!(
                    res.jitter_relative < max_jit,
                    "f0={f0} periods={periods} k={k} phi={phi:.3}: jitter={}",
                    res.jitter_relative
                );
            }
        }
    }

    #[test]
    fn parabolic_extremum_repro_wrong_curvature_and_clamped_delta() {
        // 1. Clamped delta maximum: s0=0.0, s1=0.80, s2=0.90 -> denom=-0.70 < 0 (concave max),
        //    raw delta = 0.5*(-0.90)/(-0.70) = +0.6429 -> clamped to +0.5.
        //    Exact parabola value at x=+0.5: p(0.5) = 0.80 + 0.5*(0.90)*0.5 + 0.5*(-0.70)*0.25 = 0.9375.
        let y_clamped_max = [0.0, 0.80, 0.90];
        let (pos, val) = parabolic_extremum(&y_clamped_max, 1, true);
        assert!((pos - 1.5).abs() < 1e-12);
        assert!(
            (val - 0.9375).abs() < 1e-12,
            "clamped-delta parabola value must equal p(0.5)=0.9375, got {val}"
        );

        // 2. Clamped delta minimum: s0=1.0, s1=0.20, s2=0.10 -> denom=+0.70 > 0 (convex min),
        //    raw delta = 0.5*(0.90)/0.70 = +0.6429 -> clamped to +0.5.
        //    Exact parabola value at x=+0.5: p(0.5) = 0.20 + 0.5*(-0.90)*0.5 + 0.5*(0.70)*0.25 = 0.0625.
        let y_clamped_min = [1.0, 0.20, 0.10];
        let (pos_min, val_min) = parabolic_extremum(&y_clamped_min, 1, false);
        assert!((pos_min - 1.5).abs() < 1e-12);
        assert!(
            (val_min - 0.0625).abs() < 1e-12,
            "clamped-delta minimum must equal p(0.5)=0.0625, got {val_min}"
        );

        // 3. Wrong curvature must return unrefined (idx, y[idx]):
        //    convex triplet queried for maximum -> unrefined; concave triplet queried for minimum -> unrefined.
        let y_convex = [0.9, 0.5, 0.8];
        assert_eq!(parabolic_extremum(&y_convex, 1, true), (1.0, 0.5));
        let y_concave = [0.2, 0.8, 0.3];
        assert_eq!(parabolic_extremum(&y_concave, 1, false), (1.0, 0.8));

        // 4. Unclamped symmetric/asymmetric extrema match vertex formula:
        //    p(x) = -2*(x - 0.25)^2 + 1.0 -> s0=-2.125, s1=0.875, s2=-0.125 -> (1.25, 1.0).
        let y_exact_max = [-2.125, 0.875, -0.125];
        let (p_ex, v_ex) = parabolic_extremum(&y_exact_max, 1, true);
        assert!((p_ex - 1.25).abs() < 1e-12 && (v_ex - 1.0).abs() < 1e-12);

        // 5. Boundary and flat triplets return unrefined.
        assert_eq!(parabolic_extremum(&y_concave, 0, true), (0.0, 0.2));
        assert_eq!(parabolic_extremum(&y_concave, 2, true), (2.0, 0.3));
        assert_eq!(parabolic_extremum(&[0.5, 0.5, 0.5], 1, true), (1.0, 0.5));
    }
}
