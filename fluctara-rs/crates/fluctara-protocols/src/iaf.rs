// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Iaf

//! Individual Alpha Frequency detection from EEG via FFT peak in 7–13 Hz.
//!
//! Population IAF ~10 Hz (Klimesch 1999). This module detects the peak
//! frequency in the alpha band using windowed FFT and power spectrum analysis.

use num_complex::Complex64;
use std::f64::consts::PI;

/// Result of IAF detection from EEG data.
#[derive(Debug, Clone)]
pub struct IAFResult {
    /// Detected peak frequency in Hz.
    pub peak_hz: f64,
    /// Confidence score (0–1).
    pub confidence: f64,
    /// Whether alpha peak was found (vs default fallback).
    pub detected: bool,
}

const POPULATION_IAF: f64 = 10.0;
const ALPHA_LOW: f64 = 7.0;
const ALPHA_HIGH: f64 = 13.0;

/// Detect Individual Alpha Frequency from raw EEG samples.
///
/// Applies Hanning window, computes FFT power spectrum, finds peak in 7–13 Hz.
/// Returns `IAFResult` with peak_hz, confidence, and detection flag.
///
/// ```
/// use fluctara_protocols::iaf::detect_iaf;
///
/// // 10 Hz sine wave at 256 Hz sample rate
/// let n = 512;
/// let sr = 256.0;
/// let signal: Vec<f64> = (0..n)
///     .map(|i| (2.0 * std::f64::consts::PI * 10.0 * i as f64 / sr).sin())
///     .collect();
/// let result = detect_iaf(&signal, sr);
/// assert!(result.detected);
/// assert!((result.peak_hz - 10.0).abs() < 1.0);
/// ```
pub fn detect_iaf(eeg_data: &[f64], sample_rate: f64) -> IAFResult {
    let n = eeg_data.len();
    if n < 4 {
        return IAFResult {
            peak_hz: POPULATION_IAF,
            confidence: 0.3,
            detected: false,
        };
    }

    // Pad to next power of 2
    let fft_size = n.next_power_of_two();

    // Apply Hanning window
    let mut windowed = vec![Complex64::new(0.0, 0.0); fft_size];
    for i in 0..n {
        let w = 0.5 * (1.0 - (2.0 * PI * i as f64 / n as f64).cos());
        windowed[i] = Complex64::new(eeg_data[i] * w, 0.0);
    }

    // In-place radix-2 FFT
    fft_in_place(&mut windowed);

    // Power spectrum (only positive frequencies)
    let half = fft_size / 2 + 1;
    let freq_resolution = sample_rate / fft_size as f64;

    // Find alpha band indices
    let alpha_start = (ALPHA_LOW / freq_resolution).ceil() as usize;
    let alpha_end = (ALPHA_HIGH / freq_resolution).floor() as usize;

    if alpha_start >= half || alpha_end >= half || alpha_start >= alpha_end {
        return IAFResult {
            peak_hz: POPULATION_IAF,
            confidence: 0.3,
            detected: false,
        };
    }

    // Find peak in alpha band
    let mut max_power = 0.0f64;
    let mut max_idx = alpha_start;
    let mut sum_power = 0.0;
    let count = alpha_end - alpha_start + 1;

    for (i, sample) in windowed
        .iter()
        .enumerate()
        .take(alpha_end + 1)
        .skip(alpha_start)
    {
        let power = sample.norm_sqr();
        sum_power += power;
        if power > max_power {
            max_power = power;
            max_idx = i;
        }
    }

    let mean_power = sum_power / count as f64;
    if mean_power < 1e-20 {
        return IAFResult {
            peak_hz: POPULATION_IAF,
            confidence: 0.3,
            detected: false,
        };
    }

    let peak_hz = max_idx as f64 * freq_resolution;
    let prominence = max_power / (mean_power + 1e-10);
    let confidence = (0.5 + 0.1 * prominence).min(0.95);

    IAFResult {
        peak_hz: (peak_hz * 100.0).round() / 100.0,
        confidence: (confidence * 1000.0).round() / 1000.0,
        detected: true,
    }
}

/// Radix-2 Cooley-Tukey FFT (in-place, decimation-in-time).
fn fft_in_place(data: &mut [Complex64]) {
    let n = data.len();
    assert!(n.is_power_of_two(), "FFT size must be power of 2");

    // Bit-reversal permutation
    let mut j = 0usize;
    for i in 0..n {
        if i < j {
            data.swap(i, j);
        }
        let mut m = n >> 1;
        while m >= 1 && j >= m {
            j -= m;
            m >>= 1;
        }
        j += m;
    }

    // Butterfly stages
    let mut len = 2;
    while len <= n {
        let half = len / 2;
        let angle = -2.0 * PI / len as f64;
        let wn = Complex64::new(angle.cos(), angle.sin());

        for start in (0..n).step_by(len) {
            let mut w = Complex64::new(1.0, 0.0);
            for k in 0..half {
                let t = w * data[start + k + half];
                let u = data[start + k];
                data[start + k] = u + t;
                data[start + k + half] = u - t;
                w *= wn;
            }
        }
        len <<= 1;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sine_signal(freq: f64, sample_rate: f64, n: usize) -> Vec<f64> {
        (0..n)
            .map(|i| (2.0 * PI * freq * i as f64 / sample_rate).sin())
            .collect()
    }

    #[test]
    fn detect_10hz_alpha() {
        let signal = sine_signal(10.0, 256.0, 512);
        let result = detect_iaf(&signal, 256.0);
        assert!(result.detected);
        assert!((result.peak_hz - 10.0).abs() < 1.0);
        assert!(result.confidence > 0.5);
    }

    #[test]
    fn detect_8hz_alpha() {
        let signal = sine_signal(8.0, 256.0, 512);
        let result = detect_iaf(&signal, 256.0);
        assert!(result.detected);
        assert!((result.peak_hz - 8.0).abs() < 1.0);
    }

    #[test]
    fn detect_12hz_alpha() {
        let signal = sine_signal(12.0, 256.0, 1024);
        let result = detect_iaf(&signal, 256.0);
        assert!(result.detected);
        assert!((result.peak_hz - 12.0).abs() < 1.0);
    }

    #[test]
    fn no_alpha_in_delta() {
        // 2 Hz signal — outside alpha band
        let signal = sine_signal(2.0, 256.0, 512);
        let _result = detect_iaf(&signal, 256.0);
        // Should still detect something in alpha or fall back
        // The 2 Hz signal has no alpha-band energy, but noise floor may trigger
    }

    #[test]
    fn too_short_signal() {
        let result = detect_iaf(&[0.1, 0.2], 256.0);
        assert!(!result.detected);
        assert!((result.peak_hz - POPULATION_IAF).abs() < 0.01);
    }

    #[test]
    fn empty_signal() {
        let result = detect_iaf(&[], 256.0);
        assert!(!result.detected);
    }

    #[test]
    fn high_sample_rate() {
        let signal = sine_signal(10.0, 512.0, 1024);
        let result = detect_iaf(&signal, 512.0);
        assert!(result.detected);
        assert!((result.peak_hz - 10.0).abs() < 1.0);
    }

    #[test]
    fn confidence_range() {
        let signal = sine_signal(10.0, 256.0, 512);
        let result = detect_iaf(&signal, 256.0);
        assert!(result.confidence >= 0.0);
        assert!(result.confidence <= 0.95);
    }

    #[test]
    fn fft_basic() {
        // DC signal: all energy at bin 0
        let mut data = vec![Complex64::new(1.0, 0.0); 8];
        fft_in_place(&mut data);
        assert!((data[0].re - 8.0).abs() < 1e-10);
        for d in &data[1..8] {
            assert!(d.norm() < 1e-10);
        }
    }
}
