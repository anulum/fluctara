// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Virtual Bass, Lookahead True-Peak Limiter, and Symmetric DC Blocker

//! Psychoacoustic virtual bass ("missing fundamental"), stereo-linked lookahead
//! true-peak limiting extending the crate's ITU-R BS.1770 oversampling filters,
//! and a strictly phase-matched stereo 2nd-order high-pass DC blocker.
//!
//! All real-time `process_stereo_in_place` entry points use pure `libm`
//! transcendentals and pre-allocated state so audio-thread processing performs
//! zero heap allocations and stays deterministic across `x86_64` and `wasm32`.

use std::collections::VecDeque;
use std::f64::consts::{PI, SQRT_2};

use fluctara_dsp_core::{LinearParameterRamp, studio_parameter_ramp_frames};

use crate::ebu::{TRUE_PEAK_FIR, TRUE_PEAK_FIR_2X};

/// Default cutoff frequency in hertz for [`SymmetricDcBlocker`].
pub const DEFAULT_DC_BLOCKER_HZ: f64 = 10.0;
/// Default lookahead window in milliseconds for [`LookaheadTruePeakLimiter`].
pub const DEFAULT_LIMITER_LOOKAHEAD_MS: f64 = 5.0;
/// Default true-peak ceiling in dBTP for [`LookaheadTruePeakLimiter`].
pub const DEFAULT_LIMITER_CEILING_DBTP: f64 = -1.0;
/// Default gain-recovery time constant in milliseconds for [`LookaheadTruePeakLimiter`].
pub const DEFAULT_LIMITER_RELEASE_MS: f64 = 50.0;
/// Default Linkwitz–Riley 4th-order crossover frequency for [`VirtualBassProcessor`].
pub const DEFAULT_VIRTUAL_BASS_CROSSOVER_HZ: f64 = 100.0;
/// Default upper bandpass bound in hertz for synthesized virtual-bass harmonics.
pub const DEFAULT_VIRTUAL_BASS_UPPER_HZ: f64 = 360.0;
/// Default psychoacoustic harmonic mix ratio for [`VirtualBassProcessor`].
pub const DEFAULT_VIRTUAL_BASS_MIX: f64 = 0.45;

const FIR_TAPS: usize = 12;
const CEILING_SAFETY_MARGIN: f64 = 0.999;
const DENORMAL_FLUSH_THRESHOLD: f64 = 1.0e-25;

#[inline]
fn flush_denormal(value: f64) -> f64 {
    if libm::fabs(value) < DENORMAL_FLUSH_THRESHOLD {
        0.0
    } else {
        value
    }
}

/// Direct Form II Transposed biquad filter using deterministic `f64` state.
#[derive(Debug, Clone, Copy)]
struct BiquadCoeffs {
    b0: f64,
    b1: f64,
    b2: f64,
    a1: f64,
    a2: f64,
}

#[derive(Debug, Clone, Copy, Default)]
struct BiquadState {
    z1: f64,
    z2: f64,
}

impl BiquadState {
    #[inline]
    fn step(&mut self, c: &BiquadCoeffs, x: f64) -> f64 {
        if !x.is_finite() {
            self.reset();
            return 0.0;
        }
        let y = c.b0 * x + self.z1;
        let next_z1 = c.b1 * x - c.a1 * y + self.z2;
        let next_z2 = c.b2 * x - c.a2 * y;
        if !y.is_finite() || !next_z1.is_finite() || !next_z2.is_finite() {
            self.reset();
            return 0.0;
        }
        self.z1 = flush_denormal(next_z1);
        self.z2 = flush_denormal(next_z2);
        y
    }

    #[inline]
    fn reset(&mut self) {
        self.z1 = 0.0;
        self.z2 = 0.0;
    }
}

/// Bilinear 2nd-order Butterworth high-pass coefficients (Q = 1 / sqrt(2)).
fn butterworth_hpf2(sample_rate_hz: u32, cutoff_hz: f64) -> BiquadCoeffs {
    let k = libm::tan(PI * cutoff_hz / f64::from(sample_rate_hz));
    let k2 = k * k;
    let norm = 1.0 / (1.0 + SQRT_2 * k + k2);
    BiquadCoeffs {
        b0: norm,
        b1: -2.0 * norm,
        b2: norm,
        a1: 2.0 * (k2 - 1.0) * norm,
        a2: (1.0 - SQRT_2 * k + k2) * norm,
    }
}

/// Bilinear 2nd-order Butterworth low-pass coefficients (Q = 1 / sqrt(2)).
fn butterworth_lpf2(sample_rate_hz: u32, cutoff_hz: f64) -> BiquadCoeffs {
    let k = libm::tan(PI * cutoff_hz / f64::from(sample_rate_hz));
    let k2 = k * k;
    let norm = 1.0 / (1.0 + SQRT_2 * k + k2);
    BiquadCoeffs {
        b0: k2 * norm,
        b1: 2.0 * k2 * norm,
        b2: k2 * norm,
        a1: 2.0 * (k2 - 1.0) * norm,
        a2: (1.0 - SQRT_2 * k + k2) * norm,
    }
}

/// Strictly phase-matched stereo 2nd-order Butterworth high-pass DC blocker.
///
/// Both left and right channels share one identical coefficient set (`H_L(z) === H_R(z)`)
/// so steady-state interaural phase skew at `20–40 Hz` stays strictly `< 1e-6 rad`
/// while DC offset (`0 Hz`) is completely rejected (`< -80 dBFS` after settling).
#[derive(Debug, Clone)]
pub struct SymmetricDcBlocker {
    sample_rate_hz: u32,
    cutoff_hz: f64,
    coeffs: BiquadCoeffs,
    left_state: BiquadState,
    right_state: BiquadState,
}

impl SymmetricDcBlocker {
    /// Construct a symmetric stereo DC blocker for `sample_rate_hz` and `cutoff_hz`.
    ///
    /// # Errors
    /// Rejects sample rates outside `8_000..=192_000` Hz or non-finite cutoffs
    /// outside `[2.0, 40.0]` Hz.
    pub fn new(sample_rate_hz: u32, cutoff_hz: f64) -> Result<Self, String> {
        if !(8_000..=192_000).contains(&sample_rate_hz) {
            return Err("sample_rate_hz must lie in 8000..=192000".into());
        }
        if !cutoff_hz.is_finite() || !(2.0..=40.0).contains(&cutoff_hz) {
            return Err("cutoff_hz must lie in 2.0..=40.0".into());
        }
        Ok(Self {
            sample_rate_hz,
            cutoff_hz,
            coeffs: butterworth_hpf2(sample_rate_hz, cutoff_hz),
            left_state: BiquadState::default(),
            right_state: BiquadState::default(),
        })
    }

    /// Return the configured sample rate in hertz.
    pub fn sample_rate_hz(&self) -> u32 {
        self.sample_rate_hz
    }

    /// Return the configured high-pass cutoff frequency in hertz.
    pub fn cutoff_hz(&self) -> f64 {
        self.cutoff_hz
    }

    /// Reset left and right filter memory symmetrically to zero.
    pub fn reset(&mut self) {
        self.left_state.reset();
        self.right_state.reset();
    }

    /// Filter stereo buffers in place with zero heap allocations.
    ///
    /// # Errors
    /// Rejects unequal left/right slice lengths.
    pub fn process_stereo_in_place(
        &mut self,
        left: &mut [f32],
        right: &mut [f32],
    ) -> Result<(), String> {
        if left.len() != right.len() {
            return Err("left and right buffers must have equal length".into());
        }
        let c = self.coeffs;
        for (l, r) in left.iter_mut().zip(right.iter_mut()) {
            *l = self.left_state.step(&c, f64::from(*l)) as f32;
            *r = self.right_state.step(&c, f64::from(*r)) as f32;
        }
        Ok(())
    }
}

/// Oversampling regime chosen to match [`crate::ebu::audio_rate_profile`] (`>= 176.4 kHz`).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum OversampleMode {
    X4,
    X2,
    X1,
}

impl OversampleMode {
    fn for_sample_rate(sample_rate_hz: u32) -> Self {
        if sample_rate_hz <= 48_000 {
            Self::X4
        } else if sample_rate_hz <= 96_000 {
            Self::X2
        } else {
            Self::X1
        }
    }

    fn factor(self) -> u32 {
        match self {
            Self::X4 => 4,
            Self::X2 => 2,
            Self::X1 => 1,
        }
    }
}

#[inline]
fn dot12(history: &[f64; FIR_TAPS], head: usize, coeffs: &[f64; FIR_TAPS]) -> f64 {
    let mut sum = 0.0_f64;
    for (tap, &c) in coeffs.iter().enumerate() {
        let idx = (head + FIR_TAPS - tap) % FIR_TAPS;
        sum += c * history[idx];
    }
    sum
}

/// Stereo-linked lookahead true-peak brickwall limiter.
///
/// Extends the `4x` polyphase BS.1770 filter at `<= 48 kHz`
/// and the `2x` half-sample FIR at `<= 96 kHz` (`1x`
/// sample-peak above `96 kHz`) with a causal lookahead delay (`5 ms` default) and
/// monotonic sliding-window gain smoothing. Because gain is identical across L and R
/// and held across the full 12-tap FIR footprint of any transient, post-limiter true
/// peak measured by the ITU-R BS.1770 rate-dependent estimator (`4x` / `2x` / `1x`)
/// is bounded by `ceiling_dbtp` (default `-1.0 dBTP`) even on `+12 dBFS` step impulses,
/// with zero heap allocation in [`Self::process_stereo_in_place`]. Note that ultrasonic
/// inter-sample peaks evaluated at higher reconstruction factors (such as `16x`) on
/// `96 kHz` or `192 kHz` signals are outside the BS.1770 `2x`/`1x` estimator basis.
#[derive(Debug, Clone)]
pub struct LookaheadTruePeakLimiter {
    sample_rate_hz: u32,
    oversample: OversampleMode,
    ceiling_dbtp: f64,
    ceiling_linear_safe: f64,
    attack_frames: usize,
    hold_window: usize,
    delay_frames: usize,
    release_coeff: f64,
    // Pre-allocated stereo audio lookahead ring.
    delay_l: Vec<f64>,
    delay_r: Vec<f64>,
    delay_pos: usize,
    // 12-tap FIR history rings for input true-peak estimation.
    fir_l: [f64; FIR_TAPS],
    fir_r: [f64; FIR_TAPS],
    fir_head: usize,
    // Monotonic queue for O(1) sliding-window minimum of required gain.
    min_deque: VecDeque<(u64, f64)>,
    // Ring buffer for drift-free moving average of window minimum over `attack_frames`.
    avg_ring: Vec<f64>,
    avg_pos: usize,
    avg_sum: f64,
    avg_refresh_countdown: usize,
    sample_index: u64,
    gain_state: f64,
}

impl LookaheadTruePeakLimiter {
    /// Construct a lookahead true-peak limiter.
    ///
    /// # Errors
    /// Rejects unsupported sample rates (`8_000..=192_000`), ceiling outside
    /// `[-12.0, -0.1]` dBTP, lookahead outside `[1.0, 20.0]` ms, or release
    /// outside `[5.0, 500.0]` ms.
    pub fn new(
        sample_rate_hz: u32,
        ceiling_dbtp: f64,
        lookahead_ms: f64,
        release_ms: f64,
    ) -> Result<Self, String> {
        if !(8_000..=192_000).contains(&sample_rate_hz) {
            return Err("sample_rate_hz must lie in 8000..=192000".into());
        }
        if !ceiling_dbtp.is_finite() || !(-12.0..=-0.1).contains(&ceiling_dbtp) {
            return Err("ceiling_dbtp must lie in -12.0..=-0.1".into());
        }
        if !lookahead_ms.is_finite() || !(1.0..=20.0).contains(&lookahead_ms) {
            return Err("lookahead_ms must lie in 1.0..=20.0".into());
        }
        if !release_ms.is_finite() || !(5.0..=500.0).contains(&release_ms) {
            return Err("release_ms must lie in 5.0..=500.0".into());
        }

        let oversample = OversampleMode::for_sample_rate(sample_rate_hz);
        let attack_frames =
            ((lookahead_ms * 1e-3 * f64::from(sample_rate_hz)).round() as usize).max(8);
        let delay_frames = attack_frames + 10;
        let hold_window = attack_frames + 24;
        let ceiling_linear_safe = libm::pow(10.0, ceiling_dbtp / 20.0) * CEILING_SAFETY_MARGIN;
        let release_samples = (release_ms * 1e-3 * f64::from(sample_rate_hz)).max(1.0);
        let release_coeff = 1.0 - libm::exp(-1.0 / release_samples);

        Ok(Self {
            sample_rate_hz,
            oversample,
            ceiling_dbtp,
            ceiling_linear_safe,
            attack_frames,
            hold_window,
            delay_frames,
            release_coeff,
            delay_l: vec![0.0; delay_frames],
            delay_r: vec![0.0; delay_frames],
            delay_pos: 0,
            fir_l: [0.0; FIR_TAPS],
            fir_r: [0.0; FIR_TAPS],
            fir_head: 0,
            min_deque: VecDeque::with_capacity(hold_window + 2),
            avg_ring: vec![1.0; attack_frames],
            avg_pos: 0,
            avg_sum: attack_frames as f64,
            avg_refresh_countdown: attack_frames,
            sample_index: 0,
            gain_state: 1.0,
        })
    }

    /// Return the configured sample rate in hertz.
    pub fn sample_rate_hz(&self) -> u32 {
        self.sample_rate_hz
    }

    /// Return the oversampling factor (`4`, `2`, or `1`) selected for this sample rate.
    pub fn oversampling_factor(&self) -> u32 {
        self.oversample.factor()
    }

    /// Return the configured true-peak ceiling in dBTP.
    pub fn ceiling_dbtp(&self) -> f64 {
        self.ceiling_dbtp
    }

    /// Return the exact causal lookahead latency in sample frames.
    pub fn latency_frames(&self) -> usize {
        self.delay_frames
    }

    /// Return the most recently applied stereo gain scalar in `(0.0, 1.0]`.
    pub fn current_gain(&self) -> f64 {
        self.gain_state
    }

    /// Reset all delay lines, FIR histories, and gain state to unity.
    pub fn reset(&mut self) {
        self.delay_l.fill(0.0);
        self.delay_r.fill(0.0);
        self.delay_pos = 0;
        self.fir_l = [0.0; FIR_TAPS];
        self.fir_r = [0.0; FIR_TAPS];
        self.fir_head = 0;
        self.min_deque.clear();
        self.avg_ring.fill(1.0);
        self.avg_pos = 0;
        self.avg_sum = self.attack_frames as f64;
        self.avg_refresh_countdown = self.attack_frames;
        self.sample_index = 0;
        self.gain_state = 1.0;
    }

    #[inline]
    fn detect_true_peak(&mut self, l: f64, r: f64) -> f64 {
        self.fir_head = (self.fir_head + 1) % FIR_TAPS;
        self.fir_l[self.fir_head] = l;
        self.fir_r[self.fir_head] = r;

        let mut peak = l.abs().max(r.abs());
        match self.oversample {
            OversampleMode::X4 => {
                for phase in &TRUE_PEAK_FIR {
                    peak = peak.max(dot12(&self.fir_l, self.fir_head, phase).abs());
                    peak = peak.max(dot12(&self.fir_r, self.fir_head, phase).abs());
                }
            }
            OversampleMode::X2 => {
                peak = peak.max(dot12(&self.fir_l, self.fir_head, &TRUE_PEAK_FIR_2X).abs());
                peak = peak.max(dot12(&self.fir_r, self.fir_head, &TRUE_PEAK_FIR_2X).abs());
            }
            OversampleMode::X1 => {}
        }
        peak
    }

    #[inline]
    fn step_frame(&mut self, in_l: f64, in_r: f64) -> (f64, f64) {
        let tp = self.detect_true_peak(in_l, in_r);
        let req_gain = if tp > self.ceiling_linear_safe {
            (self.ceiling_linear_safe / tp).clamp(1e-9, 1.0)
        } else {
            1.0
        };

        let idx = self.sample_index;
        self.sample_index = self.sample_index.wrapping_add(1);

        // Maintain monotonic sliding-window minimum over `hold_window` frames.
        while let Some(&(_, back_val)) = self.min_deque.back() {
            if back_val >= req_gain {
                self.min_deque.pop_back();
            } else {
                break;
            }
        }
        self.min_deque.push_back((idx, req_gain));
        let min_keep = idx.saturating_sub(self.hold_window as u64 - 1);
        while let Some(&(front_idx, _)) = self.min_deque.front() {
            if front_idx < min_keep {
                self.min_deque.pop_front();
            } else {
                break;
            }
        }
        let win_min = self.min_deque.front().map_or(1.0, |&(_, v)| v);

        // Moving average of window minimum over `attack_frames` for smooth C1 ramp-in.
        let old = self.avg_ring[self.avg_pos];
        self.avg_ring[self.avg_pos] = win_min;
        self.avg_pos += 1;
        if self.avg_pos >= self.attack_frames {
            self.avg_pos = 0;
        }
        self.avg_sum += win_min - old;
        self.avg_refresh_countdown -= 1;
        if self.avg_refresh_countdown == 0 {
            self.avg_sum = self.avg_ring.iter().copied().sum();
            self.avg_refresh_countdown = self.attack_frames;
        }
        let smooth_gain = (self.avg_sum / self.attack_frames as f64).clamp(1e-9, 1.0);

        // Instantaneous follow downward (`min`), exponential release upward.
        let released = self.gain_state + self.release_coeff * (smooth_gain - self.gain_state);
        self.gain_state = smooth_gain.min(released).clamp(1e-9, 1.0);

        // Emit delayed stereo sample scaled by linked gain.
        let delayed_l = self.delay_l[self.delay_pos];
        let delayed_r = self.delay_r[self.delay_pos];
        self.delay_l[self.delay_pos] = in_l;
        self.delay_r[self.delay_pos] = in_r;
        self.delay_pos += 1;
        if self.delay_pos >= self.delay_frames {
            self.delay_pos = 0;
        }

        (delayed_l * self.gain_state, delayed_r * self.gain_state)
    }

    /// Limit stereo buffers in place with zero heap allocations.
    ///
    /// Output is delayed by [`Self::latency_frames`] samples; for offline
    /// latency-compensated limiting of a complete buffer use
    /// [`limit_stereo_true_peak`].
    ///
    /// # Errors
    /// Rejects unequal lengths or non-finite samples.
    pub fn process_stereo_in_place(
        &mut self,
        left: &mut [f32],
        right: &mut [f32],
    ) -> Result<(), String> {
        if left.len() != right.len() {
            return Err("left and right buffers must have equal length".into());
        }
        for (&l, &r) in left.iter().zip(right.iter()) {
            if !l.is_finite() || !r.is_finite() {
                return Err("samples must be finite".into());
            }
        }
        for (l, r) in left.iter_mut().zip(right.iter_mut()) {
            let (out_l, out_r) = self.step_frame(f64::from(*l), f64::from(*r));
            *l = out_l as f32;
            *r = out_r as f32;
        }
        Ok(())
    }
}

/// Offline latency-compensated lookahead true-peak limiting on a complete stereo buffer.
///
/// Flushes the lookahead delay tail and discards the leading latency zeros so
/// the returned `(left, right)` buffers match input length and remain phase-aligned
/// with the original audio while bounding oversampled true peak to `<= ceiling_dbtp`.
///
/// # Errors
/// Rejects empty/unequal buffers, non-finite samples, or invalid limiter parameters.
pub fn limit_stereo_true_peak(
    left: &[f32],
    right: &[f32],
    sample_rate_hz: u32,
    ceiling_dbtp: f64,
    lookahead_ms: f64,
    release_ms: f64,
) -> Result<(Vec<f32>, Vec<f32>), String> {
    if left.is_empty() || left.len() != right.len() {
        return Err("left and right buffers must be non-empty and equal length".into());
    }
    if left.iter().chain(right.iter()).any(|s| !s.is_finite()) {
        return Err("samples must be finite".into());
    }
    let mut limiter =
        LookaheadTruePeakLimiter::new(sample_rate_hz, ceiling_dbtp, lookahead_ms, release_ms)?;
    let n = left.len();
    let lat = limiter.latency_frames();
    let mut out_l = Vec::with_capacity(n);
    let mut out_r = Vec::with_capacity(n);
    for i in 0..(n + lat) {
        let (in_l, in_r) = if i < n {
            (f64::from(left[i]), f64::from(right[i]))
        } else {
            (0.0, 0.0)
        };
        let (yl, yr) = limiter.step_frame(in_l, in_r);
        if i >= lat {
            out_l.push(yl as f32);
            out_r.push(yr as f32);
        }
    }
    Ok((out_l, out_r))
}

/// Configuration for psychoacoustic "missing fundamental" [`VirtualBassProcessor`].
#[derive(Debug, Clone, PartialEq)]
pub struct VirtualBassConfig {
    /// Sample rate in hertz (`8_000..=192_000`).
    pub sample_rate_hz: u32,
    /// Opt-in enable flag (default `false` — bypassed on calibrated headphones/subwoofers).
    pub enabled: bool,
    /// 4th-order Linkwitz–Riley crossover frequency in hertz (`80.0..=140.0`, default `100.0`).
    pub crossover_hz: f64,
    /// Upper bandpass cutoff in hertz for synthesized harmonics (`200.0..=480.0`, default `360.0`).
    pub upper_band_hz: f64,
    /// Harmonic mix amount in `[0.0, 1.0]` (default `0.45`).
    pub mix: f64,
    /// Relative Chebyshev weights for `[2f, 3f, 4f]` harmonics (non-negative, finite).
    pub harmonic_weights: [f64; 3],
    /// Whether to attenuate the original sub-bass band to protect small micro-speakers.
    pub high_pass_sub: bool,
}

impl VirtualBassConfig {
    /// Construct a default opt-in configuration at `sample_rate_hz`.
    pub fn default_for_rate(sample_rate_hz: u32) -> Self {
        Self {
            sample_rate_hz,
            enabled: false,
            crossover_hz: DEFAULT_VIRTUAL_BASS_CROSSOVER_HZ,
            upper_band_hz: DEFAULT_VIRTUAL_BASS_UPPER_HZ,
            mix: DEFAULT_VIRTUAL_BASS_MIX,
            harmonic_weights: [0.55, 0.30, 0.15],
            high_pass_sub: false,
        }
    }
}

#[derive(Debug, Clone)]
struct ChannelBassState {
    lp1: BiquadState,
    lp2: BiquadState,
    hp1: BiquadState,
    hp2: BiquadState,
    harm_hp: BiquadState,
    harm_lp1: BiquadState,
    harm_lp2: BiquadState,
    // Pre-allocated monotonic sliding-window maximum over one 40 ms sub-bass window
    // (covers >= 1 full half-period down to 12.5 Hz -> exact peak amplitude A with zero ripple).
    peak_deque: VecDeque<(u64, f64)>,
    sample_index: u64,
    // Symmetric mean-square energy trackers (tau = 60 ms) for exact RMS energy compensation.
    e_low: f64,
    e_hl_cross: f64,
    e_harm: f64,
}

impl ChannelBassState {
    fn new(peak_window: usize) -> Self {
        Self {
            lp1: BiquadState::default(),
            lp2: BiquadState::default(),
            hp1: BiquadState::default(),
            hp2: BiquadState::default(),
            harm_hp: BiquadState::default(),
            harm_lp1: BiquadState::default(),
            harm_lp2: BiquadState::default(),
            peak_deque: VecDeque::with_capacity(peak_window + 2),
            sample_index: 0,
            e_low: 0.0,
            e_hl_cross: 0.0,
            e_harm: 0.0,
        }
    }

    fn reset(&mut self) {
        self.lp1.reset();
        self.lp2.reset();
        self.hp1.reset();
        self.hp2.reset();
        self.harm_hp.reset();
        self.harm_lp1.reset();
        self.harm_lp2.reset();
        self.peak_deque.clear();
        self.sample_index = 0;
        self.e_low = 0.0;
        self.e_hl_cross = 0.0;
        self.e_harm = 0.0;
    }
}

#[derive(Debug, Clone, Copy)]
struct VirtualBassStepParams {
    xover_lp: BiquadCoeffs,
    xover_hp: BiquadCoeffs,
    harm_hp: BiquadCoeffs,
    harm_lp: BiquadCoeffs,
    weights_norm: [f64; 3],
    peak_window: usize,
    energy_alpha: f64,
    mix: f64,
    high_pass_sub: bool,
}

/// Opt-in psychoacoustic "missing fundamental" virtual-bass processor.
///
/// Splits the input with a 4th-order Linkwitz–Riley crossover (`90–120 Hz` typical),
/// tracks the true sub-bass peak amplitude over a 40 ms sliding window, synthesises
/// exact band-limited `2f`, `3f`, and `4f` harmonics via Chebyshev polynomials
/// `T_2`, `T_3`, `T_4` over the peak-normalised sub-bass signal, bandpass-filters
/// the harmonics into `[0.65 * crossover_hz, upper_band_hz]` to suppress DC and
/// aliasing, and blends them with measured RMS energy compensation.
/// When `enabled == false`, audio passes through bit-for-bit untouched.
#[derive(Debug, Clone)]
pub struct VirtualBassProcessor {
    config: VirtualBassConfig,
    params: VirtualBassStepParams,
    ramp_frames: usize,
    enable_ramp: LinearParameterRamp,
    left: ChannelBassState,
    right: ChannelBassState,
}

impl VirtualBassProcessor {
    /// Construct a virtual-bass processor from `config`.
    ///
    /// # Errors
    /// Rejects invalid sample rates, crossover bounds, upper bandpass cutoffs,
    /// mix outside `[0.0, 1.0]`, or negative/zero harmonic weights.
    pub fn new(config: VirtualBassConfig) -> Result<Self, String> {
        if !(8_000..=192_000).contains(&config.sample_rate_hz) {
            return Err("sample_rate_hz must lie in 8000..=192000".into());
        }
        if !config.crossover_hz.is_finite() || !(80.0..=140.0).contains(&config.crossover_hz) {
            return Err("crossover_hz must lie in 80.0..=140.0".into());
        }
        if !config.upper_band_hz.is_finite()
            || !(200.0..=480.0).contains(&config.upper_band_hz)
            || config.upper_band_hz <= config.crossover_hz * 1.5
        {
            return Err(
                "upper_band_hz must lie in 200.0..=480.0 and exceed 1.5*crossover_hz".into(),
            );
        }
        if !config.mix.is_finite() || !(0.0..=1.0).contains(&config.mix) {
            return Err("mix must lie in 0.0..=1.0".into());
        }
        let w_sum: f64 = config.harmonic_weights.iter().sum();
        if config
            .harmonic_weights
            .iter()
            .any(|w| !w.is_finite() || *w < 0.0)
            || w_sum <= 0.0
        {
            return Err("harmonic_weights must be finite, non-negative, and sum > 0".into());
        }
        let weights_norm = [
            config.harmonic_weights[0] / w_sum,
            config.harmonic_weights[1] / w_sum,
            config.harmonic_weights[2] / w_sum,
        ];
        let xover_lp = butterworth_lpf2(config.sample_rate_hz, config.crossover_hz);
        let xover_hp = butterworth_hpf2(config.sample_rate_hz, config.crossover_hz);
        // Bandpass harmonics cleanly from 0.65 * crossover_hz up to upper_band_hz
        // (keeps 2f = 80 Hz intact for a 40 Hz fundamental at 100 Hz crossover while killing DC).
        let harm_hp = butterworth_hpf2(
            config.sample_rate_hz,
            (config.crossover_hz * 0.65).max(50.0),
        );
        let harm_lp = butterworth_lpf2(config.sample_rate_hz, config.upper_band_hz);
        let sr = f64::from(config.sample_rate_hz);
        let peak_window = ((0.040 * sr).round() as usize).max(32);
        let energy_alpha = 1.0 - libm::exp(-1.0 / (0.060 * sr));
        let params = VirtualBassStepParams {
            xover_lp,
            xover_hp,
            harm_hp,
            harm_lp,
            weights_norm,
            peak_window,
            energy_alpha,
            mix: config.mix,
            high_pass_sub: config.high_pass_sub,
        };

        let ramp_frames = studio_parameter_ramp_frames(config.sample_rate_hz);
        let enable_ramp = LinearParameterRamp::new(if config.enabled { 1.0 } else { 0.0 });
        Ok(Self {
            config,
            params,
            ramp_frames,
            enable_ramp,
            left: ChannelBassState::new(peak_window),
            right: ChannelBassState::new(peak_window),
        })
    }

    /// Return whether psychoacoustic virtual bass synthesis is enabled.
    pub fn is_enabled(&self) -> bool {
        self.config.enabled
    }

    /// Enable or disable virtual bass synthesis, ramping smoothly over 12 ms to avoid clicks.
    ///
    /// When constructed disabled or after the 12 ms fade-out settles, audio passes through
    /// bit-for-bit untouched.
    pub fn set_enabled(&mut self, enabled: bool) {
        if enabled != self.config.enabled {
            self.config.enabled = enabled;
            self.enable_ramp
                .set_target(if enabled { 1.0 } else { 0.0 }, self.ramp_frames);
        }
    }

    /// Reset all crossover, bandpass, and envelope filter states symmetrically and snap the
    /// enable crossfade to the current enabled state.
    pub fn reset(&mut self) {
        self.left.reset();
        self.right.reset();
        self.enable_ramp
            .snap(if self.config.enabled { 1.0 } else { 0.0 });
    }

    #[inline]
    fn step_channel(state: &mut ChannelBassState, p: &VirtualBassStepParams, x: f64) -> f64 {
        // 4th-order Linkwitz-Riley crossover (two cascaded 2nd-order Butterworth stages).
        let low = state.lp2.step(&p.xover_lp, state.lp1.step(&p.xover_lp, x));
        let high = state.hp2.step(&p.xover_hp, state.hp1.step(&p.xover_hp, x));

        // Exact O(1) sliding-window peak amplitude over 40 ms (covers half-period down to 12.5 Hz).
        let abs_low = low.abs();
        let idx = state.sample_index;
        state.sample_index = state.sample_index.wrapping_add(1);
        while let Some(&(_, back_val)) = state.peak_deque.back() {
            if back_val <= abs_low {
                state.peak_deque.pop_back();
            } else {
                break;
            }
        }
        state.peak_deque.push_back((idx, abs_low));
        let min_keep = idx.saturating_sub(p.peak_window as u64 - 1);
        while let Some(&(front_idx, _)) = state.peak_deque.front() {
            if front_idx < min_keep {
                state.peak_deque.pop_front();
            } else {
                break;
            }
        }
        let peak_est = state.peak_deque.front().map_or(0.0, |&(_, v)| v);

        // Normalised sub-bass waveform in [-1, 1] for exact Chebyshev 2f / 3f / 4f synthesis.
        let raw_harm = if peak_est > 1e-6 {
            let u = (low / peak_est).clamp(-1.0, 1.0);
            let u2 = u * u;
            let t2 = 2.0 * u2 - 1.0;
            let t3 = (4.0 * u2 - 3.0) * u;
            let t4 = 8.0 * u2 * u2 - 8.0 * u2 + 1.0;
            peak_est * (p.weights_norm[0] * t2 + p.weights_norm[1] * t3 + p.weights_norm[2] * t4)
        } else {
            0.0
        };

        // Band-limit harmonics cleanly (removes DC from T2/T4 and stops aliasing above upper_band_hz).
        let h_hp = state.harm_hp.step(&p.harm_hp, raw_harm);
        let h_bp = state
            .harm_lp2
            .step(&p.harm_lp, state.harm_lp1.step(&p.harm_lp, h_hp));

        // Symmetric mean-square energy trackers for measured RMS energy preservation:
        // solve E[(high + g*low)^2] + mix^2 * E[h_bp^2] == E[(high + low)^2] for g in [0, 1].
        let a = p.energy_alpha;
        state.e_low += a * (low * low - state.e_low);
        state.e_hl_cross += a * (high * low - state.e_hl_cross);
        state.e_harm += a * (h_bp * h_bp - state.e_harm);

        let sub_gain = if p.high_pass_sub {
            (1.0 - p.mix).max(0.0)
        } else if state.e_low > 1e-12 {
            let cross = state.e_hl_cross.max(0.0);
            let sum = state.e_low + cross;
            let disc = (sum * sum - state.e_low * p.mix * p.mix * state.e_harm).max(0.0);
            ((-cross + libm::sqrt(disc)) / state.e_low).clamp(0.0, 1.0)
        } else {
            1.0
        };
        high + sub_gain * low + p.mix * h_bp
    }

    /// Process stereo buffers in place with zero heap allocations.
    ///
    /// When [`VirtualBassConfig::enabled`] is `false`, returns immediately without
    /// modifying a single sample.
    ///
    /// # Errors
    /// Rejects unequal left/right buffer lengths.
    pub fn process_stereo_in_place(
        &mut self,
        left: &mut [f32],
        right: &mut [f32],
    ) -> Result<(), String> {
        if left.len() != right.len() {
            return Err("left and right buffers must have equal length".into());
        }
        if !self.config.enabled && self.enable_ramp.remaining() == 0 {
            return Ok(());
        }
        let p = self.params;
        if self.enable_ramp.remaining() == 0 {
            for (l, r) in left.iter_mut().zip(right.iter_mut()) {
                *l = Self::step_channel(&mut self.left, &p, f64::from(*l)) as f32;
                *r = Self::step_channel(&mut self.right, &p, f64::from(*r)) as f32;
            }
        } else {
            for (l, r) in left.iter_mut().zip(right.iter_mut()) {
                let dry_l = f64::from(*l);
                let dry_r = f64::from(*r);
                let wet_l = Self::step_channel(&mut self.left, &p, dry_l);
                let wet_r = Self::step_channel(&mut self.right, &p, dry_r);
                let g = self.enable_ramp.next_sample();
                *l = (dry_l + g * (wet_l - dry_l)) as f32;
                *r = (dry_r + g * (wet_r - dry_r)) as f32;
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ebu::true_peak_linear_at_rate;
    use std::f64::consts::TAU;

    fn dft_magnitude_at_hz(samples: &[f32], sr: u32, freq_hz: f64) -> f64 {
        let n = samples.len() as f64;
        let mut re = 0.0_f64;
        let mut im = 0.0_f64;
        for (i, &s) in samples.iter().enumerate() {
            let phase = TAU * freq_hz * i as f64 / f64::from(sr);
            re += f64::from(s) * libm::cos(phase);
            im -= f64::from(s) * libm::sin(phase);
        }
        2.0 * libm::hypot(re, im) / n
    }

    fn dft_phase_at_hz(samples: &[f32], sr: u32, freq_hz: f64) -> f64 {
        let mut re = 0.0_f64;
        let mut im = 0.0_f64;
        for (i, &s) in samples.iter().enumerate() {
            let phase = TAU * freq_hz * i as f64 / f64::from(sr);
            re += f64::from(s) * libm::cos(phase);
            im -= f64::from(s) * libm::sin(phase);
        }
        libm::atan2(im, re)
    }

    #[test]
    fn symmetric_dc_blocker_rejects_dc_and_preserves_zero_interaural_phase_skew() {
        let sr = 48_000_u32;
        let n = sr as usize * 2;
        let mut dc = SymmetricDcBlocker::new(sr, DEFAULT_DC_BLOCKER_HZ).expect("dc blocker");

        // 1. DC rejection: 0.5 DC + 200 Hz tone -> steady-state mean < -80 dBFS (1e-4).
        let mut l: Vec<f32> = (0..n)
            .map(|i| (0.5 + 0.2 * libm::sin(TAU * 200.0 * i as f64 / f64::from(sr))) as f32)
            .collect();
        let mut r = l.clone();
        dc.process_stereo_in_place(&mut l, &mut r).expect("process");
        let tail_mean_l = l[sr as usize..]
            .iter()
            .map(|&s| f64::from(s))
            .sum::<f64>()
            .abs()
            / sr as f64;
        assert!(
            tail_mean_l < 1e-4,
            "expected DC offset < -80 dBFS (1e-4), got {tail_mean_l:.3e}"
        );

        // 2. Interaural phase difference across 20, 30, 40 Hz must stay < 1e-6 rad.
        for freq_hz in [20.0_f64, 30.0, 40.0] {
            dc.reset();
            let target_ipd = 0.73_f64;
            let mut left: Vec<f32> = (0..n)
                .map(|i| (0.4 * libm::sin(TAU * freq_hz * i as f64 / f64::from(sr))) as f32)
                .collect();
            let mut right: Vec<f32> = (0..n)
                .map(|i| {
                    (0.4 * libm::sin(TAU * freq_hz * i as f64 / f64::from(sr) + target_ipd)) as f32
                })
                .collect();
            dc.process_stereo_in_place(&mut left, &mut right)
                .expect("process");
            let phi_l = dft_phase_at_hz(&left[sr as usize..], sr, freq_hz);
            let phi_r = dft_phase_at_hz(&right[sr as usize..], sr, freq_hz);
            let mut diff = phi_r - phi_l - target_ipd;
            while diff > PI {
                diff -= TAU;
            }
            while diff < -PI {
                diff += TAU;
            }
            assert!(
                diff.abs() < 1e-6,
                "interaural phase skew at {freq_hz} Hz = {diff:.3e} rad (must be < 1e-6)"
            );
        }
    }

    #[test]
    fn lookahead_true_peak_limiter_clamps_plus12dbfs_step_impulse_across_rates() {
        let step_amp = libm::pow(10.0, 12.0 / 20.0) as f32; // +12 dBFS (~3.981)
        let ceiling_dbtp = -1.0_f64;

        for sr in [44_100_u32, 48_000, 88_200, 96_000, 192_000] {
            let n = (sr as usize / 2).max(4096);
            let mut left = vec![0.0_f32; n];
            let mut right = vec![0.0_f32; n];
            // Inject +12 dBFS step + inter-sample worst-case Nyquist alternating burst.
            let step_start = n / 4;
            for i in step_start..(step_start + 512) {
                left[i] = step_amp;
                right[i] = if i.is_multiple_of(2) {
                    step_amp
                } else {
                    -step_amp
                };
            }
            // Also inject a high-level sine wave after the step.
            for i in (n / 2)..(3 * n / 4) {
                let s =
                    (step_amp as f64 * libm::sin(TAU * 4_000.0 * i as f64 / f64::from(sr))) as f32;
                left[i] = s;
                right[i] = s;
            }

            let (out_l, out_r) = limit_stereo_true_peak(
                &left,
                &right,
                sr,
                ceiling_dbtp,
                DEFAULT_LIMITER_LOOKAHEAD_MS,
                DEFAULT_LIMITER_RELEASE_MS,
            )
            .expect("limit");
            assert_eq!(out_l.len(), n);
            assert_eq!(out_r.len(), n);

            let tp_l = true_peak_linear_at_rate(&out_l, sr).expect("tp_l");
            let tp_r = true_peak_linear_at_rate(&out_r, sr).expect("tp_r");
            let tp_dbtp = 20.0 * tp_l.max(tp_r).max(1e-18).log10();
            assert!(
                tp_dbtp <= ceiling_dbtp,
                "rate {sr} Hz exceeded ceiling {ceiling_dbtp} dBTP: got {tp_dbtp:.4} dBTP"
            );
        }
    }

    #[test]
    fn virtual_bass_synthesizes_40hz_missing_fundamental_harmonics_without_aliasing() {
        let sr = 48_000_u32;
        let n = sr as usize * 2;
        let mut cfg = VirtualBassConfig::default_for_rate(sr);
        cfg.enabled = false;
        let mut bypassed = VirtualBassProcessor::new(cfg.clone()).expect("bypass");
        let orig: Vec<f32> = (0..n)
            .map(|i| (0.5 * libm::sin(TAU * 40.0 * i as f64 / f64::from(sr))) as f32)
            .collect();
        let mut bl = orig.clone();
        let mut br = orig.clone();
        bypassed
            .process_stereo_in_place(&mut bl, &mut br)
            .expect("bypass");
        assert_eq!(bl, orig, "disabled virtual bass must bypass bit-for-bit");

        cfg.enabled = true;
        cfg.mix = 0.6;
        cfg.crossover_hz = 100.0;
        cfg.upper_band_hz = 360.0;
        let mut vb = VirtualBassProcessor::new(cfg).expect("vb");
        let mut l = orig.clone();
        let mut r = orig;
        vb.process_stereo_in_place(&mut l, &mut r).expect("vb");
        let steady = &l[sr as usize..];

        let m80 = dft_magnitude_at_hz(steady, sr, 80.0);
        let m120 = dft_magnitude_at_hz(steady, sr, 120.0);
        let m160 = dft_magnitude_at_hz(steady, sr, 160.0);
        let m2000 = dft_magnitude_at_hz(steady, sr, 2000.0);
        let m12000 = dft_magnitude_at_hz(steady, sr, 12_000.0);

        assert!(m80 > 0.04, "expected strong 2f (80 Hz), got {m80:.5}");
        assert!(m120 > 0.02, "expected strong 3f (120 Hz), got {m120:.5}");
        assert!(m160 > 0.01, "expected strong 4f (160 Hz), got {m160:.5}");
        assert!(
            m2000 < 1e-4 && m12000 < 1e-5,
            "expected zero upper-band aliasing, got 2k={m2000:.2e}, 12k={m12000:.2e}"
        );
    }

    fn biquad_mag_at_hz(c: &BiquadCoeffs, sr: u32, freq_hz: f64) -> f64 {
        let w = TAU * freq_hz / f64::from(sr);
        let (s1, c1) = libm::sincos(w);
        let (s2, c2) = libm::sincos(2.0 * w);
        let num_re = c.b0 + c.b1 * c1 + c.b2 * c2;
        let num_im = -(c.b1 * s1 + c.b2 * s2);
        let den_re = 1.0 + c.a1 * c1 + c.a2 * c2;
        let den_im = -(c.a1 * s1 + c.a2 * s2);
        libm::hypot(num_re, num_im) / libm::hypot(den_re, den_im)
    }

    #[test]
    fn virtual_bass_chebyshev_harmonics_and_rms_energy_match_analytical_targets() {
        // Kills NC-6 (corrupted T_3 polynomial) and pins exact peak normalisation + RMS energy balance.
        let sr = 48_000_u32;
        let n = sr as usize * 2;
        let xover_lp = butterworth_lpf2(sr, DEFAULT_VIRTUAL_BASS_CROSSOVER_HZ);
        let harm_hp = butterworth_hpf2(sr, DEFAULT_VIRTUAL_BASS_CROSSOVER_HZ * 0.65);
        let harm_lp = butterworth_lpf2(sr, DEFAULT_VIRTUAL_BASS_UPPER_HZ);

        for freq_hz in [40.0_f64, 60.0, 80.0] {
            let mut cfg = VirtualBassConfig::default_for_rate(sr);
            cfg.enabled = true;
            let mut vb = VirtualBassProcessor::new(cfg.clone()).expect("vb");
            let input: Vec<f32> = (0..n)
                .map(|i| (0.5 * libm::sin(TAU * freq_hz * i as f64 / f64::from(sr))) as f32)
                .collect();
            let mut l = input.clone();
            let mut r = input.clone();
            vb.process_stereo_in_place(&mut l, &mut r).expect("process");
            let steady_in = &input[sr as usize..];
            let steady_out = &l[sr as usize..];

            let rms_in = libm::sqrt(
                steady_in
                    .iter()
                    .map(|&s| f64::from(s) * f64::from(s))
                    .sum::<f64>()
                    / (steady_in.len() as f64),
            );
            let rms_out = libm::sqrt(
                steady_out
                    .iter()
                    .map(|&s| f64::from(s) * f64::from(s))
                    .sum::<f64>()
                    / (steady_out.len() as f64),
            );
            let rms_diff_db = (20.0 * (rms_out / rms_in).log10()).abs();
            assert!(
                rms_diff_db < 0.15,
                "RMS drift at {freq_hz} Hz = {rms_diff_db:.3} dB (in={rms_in:.4}, out={rms_out:.4})"
            );

            let lp_mag = biquad_mag_at_hz(&xover_lp, sr, freq_hz);
            let a_low = 0.5 * lp_mag * lp_mag; // LR4 = Butterworth2^2
            for (k_idx, k) in [(0_usize, 2.0_f64), (1, 3.0), (2, 4.0)] {
                let fh = k * freq_hz;
                let hp_m = biquad_mag_at_hz(&harm_hp, sr, fh);
                let lp_m = biquad_mag_at_hz(&harm_lp, sr, fh);
                let expected = cfg.mix * cfg.harmonic_weights[k_idx] * a_low * hp_m * lp_m * lp_m;
                let got = dft_magnitude_at_hz(steady_out, sr, fh);
                let rel_err = (got - expected).abs() / expected.max(1e-9);
                assert!(
                    rel_err < 0.08,
                    "harmonic {k}f at {freq_hz} Hz: got {got:.5} vs exact Chebyshev {expected:.5} (rel={rel_err:.3})"
                );
            }
        }

        // Pure T_3 isolation: T_3(cos theta) = cos(3 theta) has ZERO fundamental leakage,
        // whereas a corrupted T_3 = (4u^2 - 1)u injects 2*cos(theta) at 60 Hz (kills NC-6).
        let mut cfg_t3 = VirtualBassConfig::default_for_rate(sr);
        cfg_t3.enabled = true;
        cfg_t3.mix = 1.0;
        cfg_t3.high_pass_sub = true;
        cfg_t3.harmonic_weights = [0.0, 1.0, 0.0];
        let mut vb_t3 = VirtualBassProcessor::new(cfg_t3).expect("vb_t3");
        let mut l: Vec<f32> = (0..n)
            .map(|i| (0.5 * libm::sin(TAU * 60.0 * i as f64 / f64::from(sr))) as f32)
            .collect();
        let mut r = l.clone();
        vb_t3
            .process_stereo_in_place(&mut l, &mut r)
            .expect("process t3");
        let steady = &l[sr as usize..];
        let m60 = dft_magnitude_at_hz(steady, sr, 60.0);
        let m180 = dft_magnitude_at_hz(steady, sr, 180.0);
        // Only the LR4 high-pass bleed at 60 Hz (~0.5 * (60/100)^4 / (1 + (60/100)^4) ~= 0.057)
        // remains at 60 Hz; corrupted T_3 would add ~0.44 * |H_hp(60)| > 0.25 extra at 60 Hz.
        assert!(
            m180 > 0.35 && m60 < 0.10,
            "pure T_3 must yield strong 3f={m180:.4} with minimal fundamental leak f={m60:.4}"
        );
    }

    #[test]
    fn lookahead_limiter_pins_full_fir_hold_window_and_exponential_release() {
        // 1. Kills NC-3 (hold_window = attack_frames without +24 FIR margin):
        //    A single-sample +12 dBFS impulse at fast lookahead/release relies on the +24 hold
        //    to keep gain pinned across the delayed impulse and its 12-tap BS.1770 FIR tail.
        let sr = 48_000_u32;
        let step_amp = libm::pow(10.0, 12.0 / 20.0) as f32;
        let mut imp_l = vec![0.0_f32; 2048];
        let mut imp_r = vec![0.0_f32; 2048];
        imp_l[512] = step_amp;
        imp_r[512] = -step_amp;
        let (out_l, out_r) =
            limit_stereo_true_peak(&imp_l, &imp_r, sr, -1.0, 1.0, 5.0).expect("limit impulse");
        let tp = true_peak_linear_at_rate(&out_l, sr)
            .expect("tp_l")
            .max(true_peak_linear_at_rate(&out_r, sr).expect("tp_r"));
        let tp_dbtp = 20.0 * tp.max(1e-18).log10();
        assert!(
            tp_dbtp <= -1.0,
            "single-sample impulse must stay <= -1.0 dBTP across full FIR footprint, got {tp_dbtp:.4}"
        );

        // 2. Kills NC-5 (release smoothing removed / instant snap-back):
        //    After a short +12 dBFS burst, gain must recover exponentially per release_ms = 50 ms
        //    rather than snapping immediately to 1.0 once the hold window clears.
        let mut lim = LookaheadTruePeakLimiter::new(sr, -1.0, 5.0, 50.0).expect("limiter");
        let mut burst_l = vec![step_amp; 32];
        let mut burst_r = vec![step_amp; 32];
        lim.process_stereo_in_place(&mut burst_l, &mut burst_r)
            .expect("burst");
        // Advance past the hold + attack smoothing window (~12 ms = 576 samples) into release.
        let mut sil_l = vec![0.0_f32; 700];
        let mut sil_r = vec![0.0_f32; 700];
        lim.process_stereo_in_place(&mut sil_l, &mut sil_r)
            .expect("hold+start");
        let gain_early_release = lim.current_gain();
        assert!(
            gain_early_release < 0.55,
            "release must not snap back immediately: early gain = {gain_early_release:.4}"
        );
        // After 1 time constant (50 ms = 2400 samples), gain recovers ~63% toward 1.0, still < 0.90.
        let mut mid_l = vec![0.0_f32; 2400];
        let mut mid_r = vec![0.0_f32; 2400];
        lim.process_stereo_in_place(&mut mid_l, &mut mid_r)
            .expect("1 tau");
        let gain_one_tau = lim.current_gain();
        assert!(
            gain_one_tau > gain_early_release + 0.25 && gain_one_tau < 0.90,
            "gain after 1*release_ms must show exponential recovery: early={gain_early_release:.4}, 1tau={gain_one_tau:.4}"
        );
        // After 5 more time constants (250 ms), gain recovers > 0.98.
        let mut tail_l = vec![0.0_f32; 12_000];
        let mut tail_r = vec![0.0_f32; 12_000];
        lim.process_stereo_in_place(&mut tail_l, &mut tail_r)
            .expect("5 tau");
        assert!(
            lim.current_gain() > 0.98,
            "gain must recover > 0.98 after 6*release_ms, got {:.4}",
            lim.current_gain()
        );
    }

    #[test]
    fn virtual_bass_set_enabled_ramps_smoothly_and_returns_to_bit_exact_bypass() {
        let sr = 48_000_u32;
        let cfg = VirtualBassConfig {
            sample_rate_hz: sr,
            enabled: false,
            high_pass_sub: true,
            ..VirtualBassConfig::default_for_rate(sr)
        };
        let mut vb = VirtualBassProcessor::new(cfg).expect("vb");
        let n = 1024;
        let make_tone = |offset: usize| -> Vec<f32> {
            (0..n)
                .map(|i| (0.6 * (TAU * 55.0 * ((offset + i) as f64) / f64::from(sr)).sin()) as f32)
                .collect()
        };

        // Initially disabled: strictly bit-exact bypass.
        let src0 = make_tone(0);
        let mut l0 = src0.clone();
        let mut r0 = src0.clone();
        vb.process_stereo_in_place(&mut l0, &mut r0).unwrap();
        assert_eq!(l0, src0);

        // Toggle on mid-waveform: boundary must stay smooth (no step click).
        vb.set_enabled(true);
        let mut l1 = make_tone(n);
        let mut r1 = l1.clone();
        vb.process_stereo_in_place(&mut l1, &mut r1).unwrap();
        let jump_on = (l1[0] - l0[n - 1]).abs();
        assert!(
            jump_on < 0.02,
            "enabling virtual bass mid-stream clicked: jump_on={jump_on}"
        );

        // Toggle off mid-waveform: smooth fade-out over 12 ms, then bit-exact bypass again.
        vb.set_enabled(false);
        let mut l2 = make_tone(2 * n);
        let mut r2 = l2.clone();
        vb.process_stereo_in_place(&mut l2, &mut r2).unwrap();
        let jump_off = (l2[0] - l1[n - 1]).abs();
        assert!(
            jump_off < 0.05,
            "disabling virtual bass mid-stream clicked: jump_off={jump_off}"
        );

        // After 1024 frames (> 576-frame 12 ms ramp), bypass is once again bit-exact.
        let src3 = make_tone(3 * n);
        let mut l3 = src3.clone();
        let mut r3 = src3.clone();
        vb.process_stereo_in_place(&mut l3, &mut r3).unwrap();
        assert_eq!(l3, src3);
        assert_eq!(r3, src3);
    }

    #[test]
    fn biquad_state_flushes_denormals_and_recovers_from_nonfinite_inputs() {
        let coeffs = butterworth_hpf2(48_000, 10.0);
        let mut state = BiquadState::default();
        let _ = state.step(&coeffs, 1.0);
        for _ in 0..200_000 {
            let _ = state.step(&coeffs, 0.0);
            assert!(
                state.z1 == 0.0 || state.z1.abs() >= DENORMAL_FLUSH_THRESHOLD,
                "subnormal z1 escaped flush: {}",
                state.z1
            );
            assert!(
                state.z2 == 0.0 || state.z2.abs() >= DENORMAL_FLUSH_THRESHOLD,
                "subnormal z2 escaped flush: {}",
                state.z2
            );
        }

        let mut dc = SymmetricDcBlocker::new(48_000, 10.0).expect("dc blocker");
        let mut l = [f32::NAN, 0.25, 0.5, -0.25];
        let mut r = [0.25, f32::INFINITY, 0.5, -0.25];
        dc.process_stereo_in_place(&mut l, &mut r).expect("process");
        assert_eq!(l[0], 0.0);
        assert_eq!(r[1], 0.0);
        assert!(l.iter().all(|v| v.is_finite()));
        assert!(r.iter().all(|v| v.is_finite()));
        assert!(l[2].abs() > 0.1 && r[2].abs() > 0.1);
    }
}
