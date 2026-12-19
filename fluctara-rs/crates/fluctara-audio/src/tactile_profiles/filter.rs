// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Deterministic biquad filters and ISO weighting sections

//! Deterministic biquad filters and ISO weighting sections.

use super::VibrationWeighting;
use core::f64::consts::{SQRT_2, TAU};

/// Second-order Direct Form II Transposed biquad section with `libm` determinism.
#[derive(Debug, Clone, Copy, PartialEq)]
pub(super) struct Biquad64 {
    b0: f64,
    b1: f64,
    b2: f64,
    a1: f64,
    a2: f64,
    z1: f64,
    z2: f64,
}

impl Biquad64 {
    /// Create a unity section with no stored samples.
    pub(super) const fn identity() -> Self {
        Self {
            b0: 1.0,
            b1: 0.0,
            b2: 0.0,
            a1: 0.0,
            a2: 0.0,
            z1: 0.0,
            z2: 0.0,
        }
    }

    const fn from_coeffs(b0: f64, b1: f64, b2: f64, a1: f64, a2: f64) -> Self {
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

    /// Design the high-pass section for the lower profile cutoff.
    pub(super) fn rbj_highpass(sample_rate_hz: f64, cutoff_hz: f64, q: f64) -> Self {
        let w0 = TAU * cutoff_hz / sample_rate_hz;
        let cos_w0 = libm::cos(w0);
        let alpha = libm::sin(w0) / (2.0 * q);
        let a0 = 1.0 + alpha;
        let b0 = (1.0 + cos_w0) * 0.5 / a0;
        let b1 = -(1.0 + cos_w0) / a0;
        let b2 = b0;
        let a1 = (-2.0 * cos_w0) / a0;
        let a2 = (1.0 - alpha) / a0;
        Self::from_coeffs(b0, b1, b2, a1, a2)
    }

    /// Design one low-pass section for the upper profile cutoff.
    pub(super) fn rbj_lowpass(sample_rate_hz: f64, cutoff_hz: f64, q: f64) -> Self {
        let w0 = TAU * cutoff_hz / sample_rate_hz;
        let cos_w0 = libm::cos(w0);
        let alpha = libm::sin(w0) / (2.0 * q);
        let a0 = 1.0 + alpha;
        let b0 = (1.0 - cos_w0) * 0.5 / a0;
        let b1 = (1.0 - cos_w0) / a0;
        let b2 = b0;
        let a1 = (-2.0 * cos_w0) / a0;
        let a2 = (1.0 - alpha) / a0;
        Self::from_coeffs(b0, b1, b2, a1, a2)
    }

    /// Design the passive notch for a published in-band resonance.
    pub(super) fn rbj_peaking_attenuating(
        sample_rate_hz: f64,
        centre_hz: f64,
        q: f64,
        gain_db: f64,
    ) -> Self {
        let clamped_db = if gain_db > 0.0 { 0.0 } else { gain_db };
        if clamped_db == 0.0 {
            return Self::identity();
        }
        let a_lin = libm::pow(10.0, clamped_db / 40.0);
        let w0 = TAU * centre_hz / sample_rate_hz;
        let cos_w0 = libm::cos(w0);
        let alpha = libm::sin(w0) / (2.0 * q);
        let a0 = 1.0 + alpha / a_lin;
        let b0 = (1.0 + alpha * a_lin) / a0;
        let b1 = (-2.0 * cos_w0) / a0;
        let b2 = (1.0 - alpha * a_lin) / a0;
        let a1 = (-2.0 * cos_w0) / a0;
        let a2 = (1.0 - alpha / a_lin) / a0;
        Self::from_coeffs(b0, b1, b2, a1, a2)
    }

    /// Bilinear transform of `s^2 / (s^2 + (w1/Q1)*s + w1^2)`.
    fn iso_highpass(sample_rate_hz: f64, f1_hz: f64, q1: f64) -> Self {
        let c = 2.0 * sample_rate_hz;
        let c2 = c * c;
        let w1 = TAU * f1_hz;
        let w1_2 = w1 * w1;
        let w1_c_q = (w1 / q1) * c;
        let a0 = c2 + w1_c_q + w1_2;
        Self::from_coeffs(
            c2 / a0,
            (-2.0 * c2) / a0,
            c2 / a0,
            (2.0 * (w1_2 - c2)) / a0,
            (c2 - w1_c_q + w1_2) / a0,
        )
    }

    /// Bilinear transform of `w2^2 / (s^2 + (w2/Q2)*s + w2^2)`.
    fn iso_lowpass(sample_rate_hz: f64, f2_hz: f64, q2: f64) -> Self {
        let c = 2.0 * sample_rate_hz;
        let c2 = c * c;
        let w2 = TAU * f2_hz;
        let w2_2 = w2 * w2;
        let w2_c_q = (w2 / q2) * c;
        let a0 = c2 + w2_c_q + w2_2;
        Self::from_coeffs(
            w2_2 / a0,
            (2.0 * w2_2) / a0,
            w2_2 / a0,
            (2.0 * (w2_2 - c2)) / a0,
            (c2 - w2_c_q + w2_2) / a0,
        )
    }

    /// Bilinear transform of `(1 + s/w3) / (1 + s/(Q4*w4) + (s/w4)^2)`.
    fn iso_av_transition(sample_rate_hz: f64, f3_hz: f64, f4_hz: f64, q4: f64) -> Self {
        let c = 2.0 * sample_rate_hz;
        let c2 = c * c;
        let w3 = TAU * f3_hz;
        let w4 = TAU * f4_hz;
        let w4_2 = w4 * w4;
        let w4_c_q = (w4 / q4) * c;
        let k = (w4_2 / w3) * c;
        let a0 = c2 + w4_c_q + w4_2;
        Self::from_coeffs(
            (w4_2 + k) / a0,
            (2.0 * w4_2) / a0,
            (w4_2 - k) / a0,
            (2.0 * (w4_2 - c2)) / a0,
            (c2 - w4_c_q + w4_2) / a0,
        )
    }

    /// Bilinear transform of `(s^2 + (w5/Q5)*s + w5^2) / (s^2 + (w6/Q6)*s + w6^2)` (ISO 2631-1 `W_k` upward step).
    fn iso_upward_step(sample_rate_hz: f64, f5_hz: f64, q5: f64, f6_hz: f64, q6: f64) -> Self {
        let c = 2.0 * sample_rate_hz;
        let c2 = c * c;
        let w5 = TAU * f5_hz;
        let w5_2 = w5 * w5;
        let w5_c_q = (w5 / q5) * c;
        let w6 = TAU * f6_hz;
        let w6_2 = w6 * w6;
        let w6_c_q = (w6 / q6) * c;
        let a0 = c2 + w6_c_q + w6_2;
        Self::from_coeffs(
            (c2 + w5_c_q + w5_2) / a0,
            (2.0 * (w5_2 - c2)) / a0,
            (c2 - w5_c_q + w5_2) / a0,
            (2.0 * (w6_2 - c2)) / a0,
            (c2 - w6_c_q + w6_2) / a0,
        )
    }

    /// Filter one sample and advance the two delay elements.
    #[inline(always)]
    pub(super) fn process(&mut self, x: f64) -> f64 {
        let y = self.b0 * x + self.z1;
        self.z1 = self.b1 * x - self.a1 * y + self.z2;
        self.z2 = self.b2 * x - self.a2 * y;
        y
    }

    /// Evaluate the amplitude response without advancing the filter state.
    pub(super) fn magnitude_at(&self, freq_hz: f64, sample_rate_hz: f64) -> f64 {
        let w = TAU * freq_hz / sample_rate_hz;
        let c1 = libm::cos(w);
        let s1 = -libm::sin(w);
        let c2 = libm::cos(2.0 * w);
        let s2 = -libm::sin(2.0 * w);
        let nr = self.b0 + self.b1 * c1 + self.b2 * c2;
        let ni = self.b1 * s1 + self.b2 * s2;
        let dr = 1.0 + self.a1 * c1 + self.a2 * c2;
        let di = self.a1 * s1 + self.a2 * s2;
        libm::sqrt((nr * nr + ni * ni) / (dr * dr + di * di))
    }

    /// Clear both delay elements while preserving the coefficients.
    pub(super) fn reset(&mut self) {
        self.z1 = 0.0;
        self.z2 = 0.0;
    }
}

/// Build the ordered weighting cascade, using unity for unused sections.
pub(super) fn design_iso_weighting_sections(
    sample_rate_hz: f64,
    weighting: VibrationWeighting,
) -> (Biquad64, Biquad64, Biquad64, Biquad64) {
    let q_butterworth = 1.0 / SQRT_2;
    match weighting {
        // ISO 2631-1:1997 Annex A Table A.1 — W_k (vertical whole-body)
        VibrationWeighting::Iso2631Wk => (
            Biquad64::iso_highpass(sample_rate_hz, 0.4, q_butterworth),
            Biquad64::iso_lowpass(sample_rate_hz, 100.0, q_butterworth),
            Biquad64::iso_av_transition(sample_rate_hz, 12.5, 12.5, 0.63),
            Biquad64::iso_upward_step(sample_rate_hz, 2.37, 0.91, 3.35, 0.91),
        ),
        // ISO 2631-1:1997 Annex A Table A.1 — W_d (horizontal whole-body)
        VibrationWeighting::Iso2631Wd => (
            Biquad64::iso_highpass(sample_rate_hz, 0.4, q_butterworth),
            Biquad64::iso_lowpass(sample_rate_hz, 100.0, q_butterworth),
            Biquad64::iso_av_transition(sample_rate_hz, 2.0, 2.0, 0.63),
            Biquad64::identity(),
        ),
        // ISO 5349-1:2001 Annex A Table A.1 — W_h (hand-arm / localized peripheral)
        VibrationWeighting::Iso5349Wh => (
            Biquad64::iso_highpass(sample_rate_hz, 6.310, q_butterworth),
            Biquad64::iso_lowpass(sample_rate_hz, 1_258.9, q_butterworth),
            Biquad64::iso_av_transition(sample_rate_hz, 15.915, 15.915, 0.64),
            Biquad64::identity(),
        ),
    }
}
