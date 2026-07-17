// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Filters

//! Biquad IIR digital filters: lowpass, highpass, bandpass, notch.
//!
//! Standard second-order sections (SOS) using the Audio EQ Cookbook
//! (Robert Bristow-Johnson).

use std::f64::consts::PI;

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum FilterType {
    Lowpass,
    Highpass,
    Bandpass,
    Notch,
}

/// Second-order IIR (biquad) filter.
///
/// Transfer function: H(z) = (b0 + b1*z^-1 + b2*z^-2) / (1 + a1*z^-1 + a2*z^-2)
#[derive(Debug, Clone)]
pub struct BiquadFilter {
    b0: f64,
    b1: f64,
    b2: f64,
    a1: f64,
    a2: f64,
    // State (direct form II transposed)
    z1: f64,
    z2: f64,
}

impl BiquadFilter {
    /// Design a biquad filter.
    /// - `filter_type`: lowpass, highpass, bandpass, or notch
    /// - `sample_rate`: sample rate in Hz
    /// - `freq`: center/cutoff frequency in Hz
    /// - `q`: quality factor (higher = narrower bandwidth)
    pub fn new(filter_type: FilterType, sample_rate: f64, freq: f64, q: f64) -> Self {
        let w0 = 2.0 * PI * freq / sample_rate;
        let cos_w0 = w0.cos();
        let sin_w0 = w0.sin();
        let alpha = sin_w0 / (2.0 * q);

        let (b0, b1, b2, a0, a1, a2) = match filter_type {
            FilterType::Lowpass => {
                let b1 = 1.0 - cos_w0;
                let b0 = b1 / 2.0;
                let b2 = b0;
                (b0, b1, b2, 1.0 + alpha, -2.0 * cos_w0, 1.0 - alpha)
            }
            FilterType::Highpass => {
                let b1 = -(1.0 + cos_w0);
                let b0 = (1.0 + cos_w0) / 2.0;
                let b2 = b0;
                (b0, b1, b2, 1.0 + alpha, -2.0 * cos_w0, 1.0 - alpha)
            }
            FilterType::Bandpass => {
                let b0 = alpha;
                let b1 = 0.0;
                let b2 = -alpha;
                (b0, b1, b2, 1.0 + alpha, -2.0 * cos_w0, 1.0 - alpha)
            }
            FilterType::Notch => {
                let b0 = 1.0;
                let b1 = -2.0 * cos_w0;
                let b2 = 1.0;
                (b0, b1, b2, 1.0 + alpha, -2.0 * cos_w0, 1.0 - alpha)
            }
        };

        // Normalize by a0
        Self {
            b0: b0 / a0,
            b1: b1 / a0,
            b2: b2 / a0,
            a1: a1 / a0,
            a2: a2 / a0,
            z1: 0.0,
            z2: 0.0,
        }
    }

    /// Process a single sample. Returns filtered output.
    pub fn process_sample(&mut self, input: f64) -> f64 {
        let output = self.b0 * input + self.z1;
        self.z1 = self.b1 * input - self.a1 * output + self.z2;
        self.z2 = self.b2 * input - self.a2 * output;
        output
    }

    /// Process an entire buffer in-place.
    pub fn process_buffer(&mut self, buffer: &mut [f64]) {
        for sample in buffer.iter_mut() {
            *sample = self.process_sample(*sample);
        }
    }

    /// Process a buffer, returning a new filtered vector.
    pub fn filter(&mut self, input: &[f64]) -> Vec<f64> {
        input.iter().map(|&s| self.process_sample(s)).collect()
    }

    /// Reset filter state to zero.
    pub fn reset(&mut self) {
        self.z1 = 0.0;
        self.z2 = 0.0;
    }
}

/// Butterworth Q for a maximally-flat second-order section (1/√2).
const BUTTERWORTH_Q: f64 = std::f64::consts::FRAC_1_SQRT_2;

/// Butterworth band-pass built from a high-pass then a low-pass biquad.
///
/// A band-pass with independently specified edges is realised as a cascade of
/// a Butterworth high-pass at `low_hz` and a Butterworth low-pass at `high_hz`
/// (each a second-order section at `Q = 1/√2`, so the −3 dB points sit at the
/// two edges). Used for the HRV high-frequency band (0.15–0.40 Hz, Task Force
/// 1996) in place of a moving-average difference. Prefer [`Self::filtfilt`] for
/// offline amplitude estimates — it is zero-phase, so the filtered envelope is
/// not smeared in time and the standard deviation is an unbiased band amplitude.
#[derive(Debug, Clone)]
pub struct ButterworthBandpass {
    highpass: BiquadFilter,
    lowpass: BiquadFilter,
}

impl ButterworthBandpass {
    /// Design a band-pass for `[low_hz, high_hz]` at `sample_rate` (Hz).
    ///
    /// `high_hz` is clamped just below the Nyquist frequency so the low-pass
    /// section stays well-defined.
    pub fn new(sample_rate: f64, low_hz: f64, high_hz: f64) -> Self {
        let nyquist = sample_rate / 2.0;
        let high = high_hz.min(nyquist * 0.999);
        Self {
            highpass: BiquadFilter::new(FilterType::Highpass, sample_rate, low_hz, BUTTERWORTH_Q),
            lowpass: BiquadFilter::new(FilterType::Lowpass, sample_rate, high, BUTTERWORTH_Q),
        }
    }

    /// Reset both sections to zero state.
    pub fn reset(&mut self) {
        self.highpass.reset();
        self.lowpass.reset();
    }

    /// One forward pass through the cascade (has the usual IIR phase lag).
    pub fn filter(&mut self, input: &[f64]) -> Vec<f64> {
        let hp = self.highpass.filter(input);
        self.lowpass.filter(&hp)
    }

    /// Zero-phase forward–backward filtering (Gustafsson-style, reflection
    /// padded). Doubles the effective order and cancels phase, so a band
    /// amplitude read off the result (e.g. its standard deviation) is not
    /// time-smeared. Signals shorter than the pad fall back to a single
    /// forward pass.
    pub fn filtfilt(&mut self, input: &[f64]) -> Vec<f64> {
        let n = input.len();
        // Reflection pad on each end to absorb the start-up transient.
        let pad = (3 * 2).min(n.saturating_sub(1));
        if pad == 0 {
            return self.filter(input);
        }
        let mut padded = Vec::with_capacity(n + 2 * pad);
        for i in (1..=pad).rev() {
            padded.push(2.0 * input[0] - input[i]);
        }
        padded.extend_from_slice(input);
        for i in 1..=pad {
            padded.push(2.0 * input[n - 1] - input[n - 1 - i]);
        }

        self.reset();
        let forward = self.filter(&padded);
        let mut reversed: Vec<f64> = forward.into_iter().rev().collect();
        self.reset();
        let back = self.filter(&reversed);
        reversed = back.into_iter().rev().collect();

        reversed[pad..pad + n].to_vec()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_lowpass_attenuates_high_freq() {
        let sr = 256.0;
        let mut lp = BiquadFilter::new(FilterType::Lowpass, sr, 10.0, 0.707);

        // 5 Hz signal (below cutoff) → passes through
        let low: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 5.0 * i as f64 / sr).sin())
            .collect();
        let filtered_low = lp.filter(&low);
        let power_low: f64 = filtered_low.iter().map(|x| x * x).sum::<f64>();

        lp.reset();

        // 50 Hz signal (above cutoff) → attenuated
        let high: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 50.0 * i as f64 / sr).sin())
            .collect();
        let filtered_high = lp.filter(&high);
        let power_high: f64 = filtered_high.iter().map(|x| x * x).sum::<f64>();

        assert!(
            power_low > power_high * 5.0,
            "lowpass should pass 5Hz more than 50Hz"
        );
    }

    #[test]
    fn test_highpass_attenuates_low_freq() {
        let sr = 256.0;
        let mut hp = BiquadFilter::new(FilterType::Highpass, sr, 20.0, 0.707);

        let low: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 2.0 * i as f64 / sr).sin())
            .collect();
        let filtered_low = hp.filter(&low);
        let power_low: f64 = filtered_low.iter().map(|x| x * x).sum::<f64>();

        hp.reset();

        let high: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 50.0 * i as f64 / sr).sin())
            .collect();
        let filtered_high = hp.filter(&high);
        let power_high: f64 = filtered_high.iter().map(|x| x * x).sum::<f64>();

        assert!(
            power_high > power_low * 3.0,
            "highpass should pass 50Hz more than 2Hz"
        );
    }

    #[test]
    fn test_notch_rejects_target() {
        let sr = 256.0;
        let notch_freq = 50.0;
        let mut notch = BiquadFilter::new(FilterType::Notch, sr, notch_freq, 10.0);

        let target: Vec<f64> = (0..512)
            .map(|i| (2.0 * PI * notch_freq * i as f64 / sr).sin())
            .collect();
        let filtered = notch.filter(&target);
        // Skip transient (first 100 samples)
        let power_in: f64 = target[100..].iter().map(|x| x * x).sum::<f64>();
        let power_out: f64 = filtered[100..].iter().map(|x| x * x).sum::<f64>();

        assert!(
            power_out < power_in * 0.2,
            "notch should reject target freq"
        );
    }

    #[test]
    fn test_bandpass_passes_center() {
        let sr = 256.0;
        let mut bp = BiquadFilter::new(FilterType::Bandpass, sr, 10.0, 2.0);

        let center: Vec<f64> = (0..512)
            .map(|i| (2.0 * PI * 10.0 * i as f64 / sr).sin())
            .collect();
        let filtered = bp.filter(&center);
        let power_out: f64 = filtered[100..].iter().map(|x| x * x).sum::<f64>();
        assert!(power_out > 0.0);
    }

    #[test]
    fn test_filter_reset() {
        let mut f = BiquadFilter::new(FilterType::Lowpass, 256.0, 10.0, 0.707);
        f.process_sample(1.0);
        assert!(f.z1 != 0.0 || f.z2 != 0.0);
        f.reset();
        assert_eq!(f.z1, 0.0);
        assert_eq!(f.z2, 0.0);
    }

    fn tone(sr: f64, hz: f64, n: usize) -> Vec<f64> {
        (0..n)
            .map(|i| (2.0 * PI * hz * i as f64 / sr).sin())
            .collect()
    }

    fn power(x: &[f64]) -> f64 {
        // Skip the settling transient before measuring band power.
        x[x.len() / 4..].iter().map(|v| v * v).sum::<f64>()
    }

    #[test]
    fn butterworth_bandpass_passes_centre_rejects_out_of_band() {
        let sr = 4.0;
        // Band 0.15–0.40 Hz: 0.25 Hz is inside, 0.05 Hz and 1.0 Hz are outside.
        let inside = ButterworthBandpass::new(sr, 0.15, 0.40).filtfilt(&tone(sr, 0.25, 1024));
        let below = ButterworthBandpass::new(sr, 0.15, 0.40).filtfilt(&tone(sr, 0.05, 1024));
        let above = ButterworthBandpass::new(sr, 0.15, 0.40).filtfilt(&tone(sr, 1.0, 1024));
        let (p_in, p_below, p_above) = (power(&inside), power(&below), power(&above));
        assert!(p_in > 8.0 * p_below, "in-band {p_in} vs below {p_below}");
        assert!(p_in > 8.0 * p_above, "in-band {p_in} vs above {p_above}");
    }

    #[test]
    fn butterworth_bandpass_filtfilt_is_zero_phase() {
        // A zero-phase filter leaves an in-band tone's peaks aligned with the
        // input (no time lag): the cross-correlation at lag 0 is near maximal.
        let sr = 4.0;
        let x = tone(sr, 0.25, 512);
        let y = ButterworthBandpass::new(sr, 0.15, 0.40).filtfilt(&x);
        let mid = 128..384; // steady-state window
        let dot: f64 = mid.clone().map(|i| x[i] * y[i]).sum();
        let nx: f64 = mid.clone().map(|i| x[i] * x[i]).sum::<f64>().sqrt();
        let ny: f64 = mid.map(|i| y[i] * y[i]).sum::<f64>().sqrt();
        let corr = dot / (nx * ny);
        assert!(corr > 0.95, "zero-phase alignment expected, got {corr}");
    }

    #[test]
    fn butterworth_bandpass_short_signal_falls_back_to_forward() {
        // Shorter than the reflection pad: must not panic, returns same length.
        let sr = 4.0;
        let out = ButterworthBandpass::new(sr, 0.15, 0.40).filtfilt(&[1.0]);
        assert_eq!(out.len(), 1);
    }
}
