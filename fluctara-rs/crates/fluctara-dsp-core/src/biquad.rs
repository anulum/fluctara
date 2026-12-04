// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Real-Time Biquad and ITU-R BS.1770-5 K-Weighting Kernels

//! Second-order Direct Form II Transposed biquad filters and ITU-R BS.1770-5 K-weighting.
//!
//! ### References
//!
//! - ITU-R Recommendation BS.1770-5 (2023). *Algorithms to measure audio programme loudness
//!   and true-peak audio level*.
//! - Bristow-Johnson, R. (2005). *Cookbook formulae for audio EQ biquad filter coefficients*.
//! - Oppenheim, A. V., & Schafer, R. W. (2010). *Discrete-Time Signal Processing* (3rd ed.).

use core::f64::consts::{PI, TAU};

use crate::processor::StereoBlockProcessor;

/// Minimum admitted sampling frequency ($\text{Hz}$) for ITU-R BS.1770-5 K-weighting.
///
/// Below `8_000 Hz`, the bilinear Stage-1 high-shelf approaches Nyquist (`1.682 kHz`) and
/// becomes severely warped or unstable.
pub const MIN_K_WEIGHTING_SAMPLE_RATE_HZ: u32 = 8_000;

/// Threshold below which internal filter delay states are flushed to zero to prevent
/// IEEE-754 subnormal CPU stalls during silence tails.
const DENORMAL_FLUSH_THRESHOLD: f64 = 1.0e-25;

#[inline]
fn flush_denormal(value: f64) -> f64 {
    if libm::fabs(value) < DENORMAL_FLUSH_THRESHOLD {
        0.0
    } else {
        value
    }
}

/// Second-order Direct Form II Transposed IIR biquad section in `f64` precision.
///
/// Implements the difference equation
///
/// ```text
/// y[n] = b_0 x[n] + b_1 x[n-1] + b_2 x[n-2] - a_1 y[n-1] - a_2 y[n-2]
/// ```
///
/// using transposed Direct Form II state variables `z_1` and `z_2` for superior fixed/floating-point
/// dynamic range (Oppenheim & Schafer 2010).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Biquad {
    /// Feedforward tap $b_0$.
    pub b0: f64,
    /// Feedforward tap $b_1$.
    pub b1: f64,
    /// Feedforward tap $b_2$.
    pub b2: f64,
    /// Feedback tap $a_1$ (normalised by $a_0 = 1$).
    pub a1: f64,
    /// Feedback tap $a_2$ (normalised by $a_0 = 1$).
    pub a2: f64,
    /// First Direct Form II Transposed delay state $z_1$.
    pub z1: f64,
    /// Second Direct Form II Transposed delay state $z_2$.
    pub z2: f64,
}

impl Biquad {
    /// Construct a zero-state biquad from normalised transfer-function coefficients.
    #[must_use]
    pub const fn new(b0: f64, b1: f64, b2: f64, a1: f64, a2: f64) -> Self {
        Self {
            b0,
            b1,
            b2,
            a1,
            a2,
            z1: 0.0,
            z2: 0.0,
        }
    }

    /// Construct a unity pass-through biquad section.
    #[must_use]
    pub const fn identity() -> Self {
        Self::new(1.0, 0.0, 0.0, 0.0, 0.0)
    }

    /// Process a single `f64` sample in place with zero heap allocation.
    ///
    /// Flushes subnormal delay states below `1e-25` to zero and resets internal state
    /// to zero if a non-finite input or state is encountered.
    #[inline]
    pub fn step(&mut self, input: f64) -> f64 {
        if !input.is_finite() {
            self.reset();
            return 0.0;
        }
        let out = self.b0 * input + self.z1;
        let next_z1 = self.b1 * input - self.a1 * out + self.z2;
        let next_z2 = self.b2 * input - self.a2 * out;
        if !out.is_finite() || !next_z1.is_finite() || !next_z2.is_finite() {
            self.reset();
            return 0.0;
        }
        self.z1 = flush_denormal(next_z1);
        self.z2 = flush_denormal(next_z2);
        out
    }

    /// Clear internal delay states $(z_1, z_2)$ to zero without altering coefficients.
    #[inline]
    pub fn reset(&mut self) {
        self.z1 = 0.0;
        self.z2 = 0.0;
    }

    /// Evaluate the exact digital transfer-function magnitude $|H(e^{\mathrm{i}\omega})|$
    /// at normalised angular frequency `omega_rad` ($\text{rad}\,\text{sample}^{-1}$).
    #[must_use]
    pub fn magnitude_at(self, omega_rad: f64) -> f64 {
        let c1 = libm::cos(omega_rad);
        let s1 = libm::sin(-omega_rad);
        let c2 = libm::cos(2.0 * omega_rad);
        let s2 = libm::sin(-2.0 * omega_rad);
        let nr = self.b0 + self.b1 * c1 + self.b2 * c2;
        let ni = self.b1 * s1 + self.b2 * s2;
        let dr = 1.0 + self.a1 * c1 + self.a2 * c2;
        let di = self.a1 * s1 + self.a2 * s2;
        libm::sqrt((nr * nr + ni * ni) / (dr * dr + di * di))
    }

    /// Process a mono `f32` buffer in place with zero heap allocation.
    pub fn process_mono(&mut self, samples: &mut [f32]) {
        for s in samples.iter_mut() {
            *s = self.step(f64::from(*s)) as f32;
        }
    }
}

/// Validate parameters and design a constant-skirt / constant-0 dB-peak resonant bandpass
/// [`Biquad`] (Bristow-Johnson 2005 Audio EQ Cookbook).
///
/// Returns `None` unless `sample_rate_hz > 0`, `center_hz` is finite and strictly inside
/// `(0, 0.495 * sample_rate_hz)`, and `q_factor` is finite and strictly positive.
#[must_use]
pub fn try_bandpass_biquad(sample_rate_hz: u32, center_hz: f64, q_factor: f64) -> Option<Biquad> {
    if sample_rate_hz == 0 {
        return None;
    }
    let fs = f64::from(sample_rate_hz);
    if !center_hz.is_finite() || center_hz <= 0.0 || center_hz >= 0.495 * fs {
        return None;
    }
    if !q_factor.is_finite() || q_factor <= 0.0 {
        return None;
    }
    let omega = TAU * center_hz / fs;
    let alpha = libm::sin(omega) / (2.0 * q_factor);
    let a0 = 1.0 + alpha;
    if !a0.is_finite() || a0 <= 0.0 {
        return None;
    }
    Some(Biquad::new(
        alpha / a0,
        0.0,
        -alpha / a0,
        (-2.0 * libm::cos(omega)) / a0,
        (1.0 - alpha) / a0,
    ))
}

/// Design a constant-skirt / constant-0 dB-peak resonant bandpass [`Biquad`]
/// (Bristow-Johnson 2005 Audio EQ Cookbook).
///
/// `sample_rate_hz` and `center_hz` are in hertz ($\text{Hz}$); `q_factor` is dimensionless.
/// Returns [`Biquad::identity`] if `sample_rate_hz == 0`, `center_hz` is outside
/// `(0, 0.495 * sample_rate_hz)`, or `q_factor <= 0` / non-finite so unstable poles cannot arise.
#[must_use]
pub fn bandpass_biquad(sample_rate_hz: u32, center_hz: f64, q_factor: f64) -> Biquad {
    try_bandpass_biquad(sample_rate_hz, center_hz, q_factor).unwrap_or_else(Biquad::identity)
}

/// Stereo pair of matched [`Biquad`] sections implementing [`StereoBlockProcessor`].
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct StereoBiquad {
    left: Biquad,
    right: Biquad,
}

impl StereoBiquad {
    /// Construct a matched stereo biquad pair from one [`Biquad`] template.
    #[must_use]
    pub const fn new(template: Biquad) -> Self {
        Self {
            left: template,
            right: template,
        }
    }
}

impl StereoBlockProcessor for StereoBiquad {
    fn process_block(&mut self, left: &mut [f32], right: &mut [f32]) {
        for (l, r) in left.iter_mut().zip(right.iter_mut()) {
            *l = self.left.step(f64::from(*l)) as f32;
            *r = self.right.step(f64::from(*r)) as f32;
        }
    }

    fn reset(&mut self) {
        self.left.reset();
        self.right.reset();
    }
}

/// Convolve two 3-tap second-order polynomials into one 5-tap fourth-order polynomial.
const fn convolve_three(left: [f64; 3], right: [f64; 3]) -> [f64; 5] {
    [
        left[0] * right[0],
        left[0] * right[1] + left[1] * right[0],
        left[0] * right[2] + left[1] * right[1] + left[2] * right[0],
        left[1] * right[2] + left[2] * right[1],
        left[2] * right[2],
    ]
}

/// Compute the two cascaded ITU-R BS.1770-5 K-weighting biquad sections (Stage 1 pre-filter
/// head-effect high-shelf + Stage 2 RLB high-pass) at `sample_rate_hz` ($\text{Hz}$).
///
/// Uses the bilinear-transformed analytical parameters specified in ITU-R BS.1770-5 with
/// Stage-2 numerator scaled by `hp_denominator(48_000) / hp_denominator(sample_rate_hz)` so
/// `48 kHz` retains the exact ITU-R BS.1770-5 Table 2 coefficients (`[1.0, -2.0, 1.0]`, 0 ULP)
/// while all other sample rates (`>= 8 kHz`) reproduce the exact `48 kHz` passband gain
/// without rate-dependent drift. Returns `None` when `sample_rate_hz < 8_000`.
#[must_use]
pub fn k_weighting_biquads(sample_rate_hz: u32) -> Option<(Biquad, Biquad)> {
    if sample_rate_hz < MIN_K_WEIGHTING_SAMPLE_RATE_HZ {
        return None;
    }
    let frequency_hz = 1_681.974_450_955_533;
    let gain_db = 3.999_843_853_973_347;
    let q = 0.707_175_236_955_419_6;
    let tangent = libm::tan(PI * frequency_hz / f64::from(sample_rate_hz));
    let high_gain = libm::pow(10.0, gain_db / 20.0);
    let middle_gain = libm::pow(high_gain, 0.499_666_774_154_541_6);
    let denominator = 1.0 + tangent / q + tangent * tangent;
    let stage1 = Biquad::new(
        (high_gain + middle_gain * tangent / q + tangent * tangent) / denominator,
        2.0 * (tangent * tangent - high_gain) / denominator,
        (high_gain - middle_gain * tangent / q + tangent * tangent) / denominator,
        2.0 * (tangent * tangent - 1.0) / denominator,
        (1.0 - tangent / q + tangent * tangent) / denominator,
    );

    let hp_frequency_hz = 38.135_470_876_024_44;
    let hp_q = 0.500_327_037_323_877_3;
    let hp_tangent = libm::tan(PI * hp_frequency_hz / f64::from(sample_rate_hz));
    let hp_denominator = 1.0 + hp_tangent / hp_q + hp_tangent * hp_tangent;
    let stage2_scale = if sample_rate_hz == 48_000 {
        1.0
    } else {
        let ref_tangent = libm::tan(PI * hp_frequency_hz / 48_000.0);
        let ref_denominator = 1.0 + ref_tangent / hp_q + ref_tangent * ref_tangent;
        ref_denominator / hp_denominator
    };
    let stage2 = Biquad::new(
        stage2_scale,
        -2.0 * stage2_scale,
        stage2_scale,
        2.0 * (hp_tangent * hp_tangent - 1.0) / hp_denominator,
        (1.0 - hp_tangent / hp_q + hp_tangent * hp_tangent) / hp_denominator,
    );

    Some((stage1, stage2))
}

/// Compute the combined 4th-order ITU-R BS.1770-5 K-weighting numerator and denominator
/// polynomials `([b0..b4], [a0..a4])` at `sample_rate_hz` ($\text{Hz}$).
///
/// Returns `None` when `sample_rate_hz < 8_000`.
#[must_use]
pub fn k_weighting_coefficients(sample_rate_hz: u32) -> Option<([f64; 5], [f64; 5])> {
    let (s1, s2) = k_weighting_biquads(sample_rate_hz)?;
    let num = convolve_three([s1.b0, s1.b1, s1.b2], [s2.b0, s2.b1, s2.b2]);
    let den = convolve_three([1.0, s1.a1, s1.a2], [1.0, s2.a1, s2.a2]);
    Some((num, den))
}

/// Single-channel ITU-R BS.1770-5 K-weighting cascade (`stage1` high-shelf followed by `stage2` RLB high-pass).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct KWeightingFilter {
    stage1: Biquad,
    stage2: Biquad,
}

impl KWeightingFilter {
    /// Construct a zero-state K-weighting cascade for `sample_rate_hz` ($\text{Hz}$).
    ///
    /// Returns `None` when `sample_rate_hz == 0`.
    #[must_use]
    pub fn new(sample_rate_hz: u32) -> Option<Self> {
        let (stage1, stage2) = k_weighting_biquads(sample_rate_hz)?;
        Some(Self { stage1, stage2 })
    }

    /// Filter one sample through Stage 1 (pre-filter) and Stage 2 (RLB high-pass).
    #[inline]
    pub fn step(&mut self, input: f64) -> f64 {
        let mid = self.stage1.step(input);
        self.stage2.step(mid)
    }

    /// Clear internal biquad states to zero.
    #[inline]
    pub fn reset(&mut self) {
        self.stage1.reset();
        self.stage2.reset();
    }
}

/// Stereo ITU-R BS.1770-5 K-weighting filter implementing [`StereoBlockProcessor`].
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct KWeightingStereo {
    left: KWeightingFilter,
    right: KWeightingFilter,
}

impl KWeightingStereo {
    /// Construct a stereo K-weighting processor for `sample_rate_hz` ($\text{Hz}$).
    ///
    /// Returns `None` when `sample_rate_hz == 0`.
    #[must_use]
    pub fn new(sample_rate_hz: u32) -> Option<Self> {
        let template = KWeightingFilter::new(sample_rate_hz)?;
        Some(Self {
            left: template,
            right: template,
        })
    }
}

impl StereoBlockProcessor for KWeightingStereo {
    fn process_block(&mut self, left: &mut [f32], right: &mut [f32]) {
        for (l, r) in left.iter_mut().zip(right.iter_mut()) {
            *l = self.left.step(f64::from(*l)) as f32;
            *r = self.right.step(f64::from(*r)) as f32;
        }
    }

    fn reset(&mut self) {
        self.left.reset();
        self.right.reset();
    }
}
