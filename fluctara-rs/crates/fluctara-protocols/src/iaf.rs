// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Iaf

//! Individual Alpha Frequency detection from EEG via FFT peak in 7–13 Hz.
//!
//! Population IAF ~10 Hz (Klimesch 1999). This module finds the alpha peak
//! above the aperiodic (1/f) background of a windowed FFT power spectrum, the
//! correction recommended by Donoghue et al. 2020: without it a 1/f spectrum's
//! falling slope puts the "peak" at the band edge and reports alpha that is not
//! there.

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
/// Bins fitted for the aperiodic background: 2–6 Hz and 14–30 Hz, clear of alpha.
const FIT_BANDS: [(f64, f64); 2] = [(2.0, 6.0), (14.0, 30.0)];
/// Fewest background bins a fit is made from.
const MIN_FIT_BINS: usize = 4;
/// Least height of the alpha peak above the background, in dB.
const MIN_PEAK_DB: f64 = 3.0;
/// The peak must also clear this many standard deviations of the fit's residuals.
const SIGMA_FACTOR: f64 = 3.0;
/// Welch segment length in seconds (rounded up to a power-of-two sample count).
const SEGMENT_SECONDS: f64 = 2.0;
/// Bins more than 120 dB below the strongest are raised to that level before
/// taking logarithms: empty bins stay finite, and FFT rounding noise (which
/// differs between implementations) cannot shape the background fit.
const DYNAMIC_RANGE: f64 = 1e-12;

/// Detect Individual Alpha Frequency from raw EEG samples.
///
/// Averages Hann-windowed periodograms of 2-second segments overlapping by half
/// (Welch; a shorter recording is one zero-padded periodogram), then fits the
/// aperiodic background as a line in log-log space over 2–6 and 14–30 Hz. The
/// IAF is the 7–13 Hz bin that rises most above that line, refined by a
/// parabola through it and its neighbours. It counts as detected only when it
/// is a peak inside the band (not an edge bin) rising at least 3 dB, and at
/// least three standard deviations of the fit's residuals, above the
/// background: a single noise spectrum crosses 3 dB in some alpha bin almost
/// every time. Otherwise the result is the population value (10 Hz) with
/// `detected: false` and confidence 0.3. Confidence grows with the peak's
/// height: 0.5 + dB/20, at most 0.95.
///
/// Non-positive or non-finite `sample_rate`, fewer than four samples, or any
/// non-finite sample also return that fallback without panicking.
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
    if eeg_data.len() < 4
        || !sample_rate.is_finite()
        || sample_rate <= 0.0
        || !eeg_data.iter().all(|sample| sample.is_finite())
    {
        return not_detected();
    }
    let (power, freq_resolution) = welch_power(eeg_data, sample_rate);
    if !freq_resolution.is_finite() || freq_resolution <= 0.0 {
        return not_detected();
    }
    let half = power.len();

    // Find alpha band indices
    let alpha_start = (ALPHA_LOW / freq_resolution).ceil() as usize;
    let alpha_end = (ALPHA_HIGH / freq_resolution).floor() as usize;
    if alpha_start >= half || alpha_end >= half || alpha_start >= alpha_end {
        return not_detected();
    }

    // A silent alpha band has nothing to find.
    let alpha = &power[alpha_start..=alpha_end];
    if alpha.iter().sum::<f64>() / (alpha.len() as f64) < 1e-20 {
        return not_detected();
    }

    // Height of every alpha bin above the aperiodic background, in dB.
    let floor = power.iter().copied().fold(0.0, f64::max) * DYNAMIC_RANGE;
    let power: Vec<f64> = power.iter().map(|&p| p.max(floor)).collect();
    let Some(fit) = fit_aperiodic(&power, freq_resolution) else {
        return not_detected();
    };
    let heights: Vec<f64> = (alpha_start..=alpha_end)
        .map(|k| {
            let background = fit.intercept + fit.slope * (k as f64 * freq_resolution).log10();
            10.0 * (power[k].log10() - background)
        })
        .collect();
    let (peak, peak_db) =
        heights
            .iter()
            .copied()
            .enumerate()
            .fold((0, f64::NEG_INFINITY), |best, candidate| {
                if candidate.1 > best.1 {
                    candidate
                } else {
                    best
                }
            });

    // An edge bin is the slope of something outside the band, not a peak in it.
    let threshold = MIN_PEAK_DB.max(SIGMA_FACTOR * fit.residual_sd_db);
    if peak == 0 || peak == heights.len() - 1 || peak_db < threshold {
        return not_detected();
    }

    // Parabola through the peak and its neighbours: offset in bins, within ±0.5.
    let (left, right) = (heights[peak - 1], heights[peak + 1]);
    let curvature = left - 2.0 * peak_db + right;
    let offset = if curvature < 0.0 {
        0.5 * (left - right) / curvature
    } else {
        0.0
    };
    let peak_hz = ((alpha_start + peak) as f64 + offset) * freq_resolution;
    let confidence = (0.5 + peak_db / 20.0).min(0.95);
    IAFResult {
        peak_hz: (peak_hz * 100.0).round() / 100.0,
        confidence: (confidence * 1000.0).round() / 1000.0,
        detected: true,
    }
}

/// The population fallback: no alpha peak above the background.
fn not_detected() -> IAFResult {
    IAFResult {
        peak_hz: POPULATION_IAF,
        confidence: 0.3,
        detected: false,
    }
}

/// Periodic Hann weight of sample `i` in a window of `len` samples.
fn hann(i: usize, len: usize) -> f64 {
    0.5 * (1.0 - (2.0 * PI * i as f64 / len as f64).cos())
}

/// Welch power spectrum (bins 0..=N/2) and its bin width in Hz.
///
/// Segments are `SEGMENT_SECONDS` long, rounded up to a power of two, and step by
/// half a segment; a recording shorter than one segment is a single periodogram,
/// windowed over its own samples and zero-padded to a power of two.
fn welch_power(eeg_data: &[f64], sample_rate: f64) -> (Vec<f64>, f64) {
    let n = eeg_data.len();
    let target_samples = (SEGMENT_SECONDS * sample_rate).round();
    let segment = if !target_samples.is_finite() || target_samples > n as f64 {
        // Avoid casting huge sample rates to usize (which saturates and wraps
        // next_power_of_two() to 0): whenever a 2 s segment exceeds the recording,
        // the single zero-padded periodogram branch below applies directly.
        n.saturating_add(1)
    } else {
        (target_samples as usize).max(4).next_power_of_two()
    };
    if n < segment {
        let size = n.next_power_of_two();
        let mut buf = vec![Complex64::new(0.0, 0.0); size];
        for (i, slot) in buf.iter_mut().take(n).enumerate() {
            *slot = Complex64::new(eeg_data[i] * hann(i, n), 0.0);
        }
        fft_in_place(&mut buf);
        let power = buf[..size / 2 + 1].iter().map(|c| c.norm_sqr()).collect();
        return (power, sample_rate / size as f64);
    }
    let half = segment / 2 + 1;
    let mut sum = vec![0.0; half];
    let mut count = 0usize;
    let mut start = 0;
    while start + segment <= n {
        let mut buf: Vec<Complex64> = (0..segment)
            .map(|i| Complex64::new(eeg_data[start + i] * hann(i, segment), 0.0))
            .collect();
        fft_in_place(&mut buf);
        for (acc, c) in sum.iter_mut().zip(&buf[..half]) {
            *acc += c.norm_sqr();
        }
        count += 1;
        start += segment / 2;
    }
    let power = sum.into_iter().map(|p| p / count as f64).collect();
    (power, sample_rate / segment as f64)
}

/// A least-squares line `log10(power) = intercept + slope·log10(hz)` over the
/// background bins, with the residuals' standard deviation in dB.
struct AperiodicFit {
    intercept: f64,
    slope: f64,
    residual_sd_db: f64,
}

/// Fit the background to a positive spectrum, or `None` with fewer than
/// [`MIN_FIT_BINS`] bins in it.
fn fit_aperiodic(power: &[f64], freq_resolution: f64) -> Option<AperiodicFit> {
    let points: Vec<(f64, f64)> = (1..power.len())
        .filter_map(|k| {
            let hz = k as f64 * freq_resolution;
            FIT_BANDS
                .iter()
                .any(|&(lo, hi)| (lo..=hi).contains(&hz))
                .then(|| (hz.log10(), power[k].log10()))
        })
        .collect();
    if points.len() < MIN_FIT_BINS {
        return None;
    }
    let n = points.len() as f64;
    let mx = points.iter().map(|&(x, _)| x).sum::<f64>() / n;
    let my = points.iter().map(|&(_, y)| y).sum::<f64>() / n;
    let sxx: f64 = points.iter().map(|&(x, _)| (x - mx) * (x - mx)).sum();
    let sxy: f64 = points.iter().map(|&(x, y)| (x - mx) * (y - my)).sum();
    let slope = if sxx > 0.0 { sxy / sxx } else { 0.0 };
    let intercept = my - slope * mx;
    let variance = points
        .iter()
        .map(|&(x, y)| (y - intercept - slope * x).powi(2))
        .sum::<f64>()
        / n;
    Some(AperiodicFit {
        intercept,
        slope,
        residual_sd_db: 10.0 * variance.sqrt(),
    })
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
        // 2 Hz signal — outside alpha band: no peak inside it.
        let signal = sine_signal(2.0, 256.0, 512);
        let result = detect_iaf(&signal, 256.0);
        assert!(!result.detected);
        assert_eq!(result.peak_hz, POPULATION_IAF);
    }

    /// Deterministic xorshift generator of standard normal samples.
    struct Gaussian(u64);

    impl Gaussian {
        fn uniform(&mut self) -> f64 {
            self.0 ^= self.0 << 13;
            self.0 ^= self.0 >> 7;
            self.0 ^= self.0 << 17;
            ((self.0 >> 11) as f64 + 0.5) / (1u64 << 53) as f64
        }

        fn next(&mut self) -> f64 {
            let (u1, u2) = (self.uniform(), self.uniform());
            (-2.0 * u1.ln()).sqrt() * (2.0 * PI * u2).cos()
        }
    }

    /// White (`exponent` 0), pink (1, Kellet's filter) or brown (2, leaky random walk) noise.
    fn noise(exponent: u8, n: usize, seed: u64) -> Vec<f64> {
        let mut rng = Gaussian(seed.wrapping_mul(0x9E37_79B9_7F4A_7C15) | 1);
        let mut b = [0.0f64; 7];
        let mut walk = 0.0;
        (0..n)
            .map(|_| {
                let white = rng.next();
                match exponent {
                    0 => white,
                    1 => {
                        b[0] = 0.99886 * b[0] + white * 0.0555179;
                        b[1] = 0.99332 * b[1] + white * 0.0750759;
                        b[2] = 0.96900 * b[2] + white * 0.1538520;
                        b[3] = 0.86650 * b[3] + white * 0.3104856;
                        b[4] = 0.55000 * b[4] + white * 0.5329522;
                        b[5] = -0.7616 * b[5] - white * 0.0168980;
                        let pink = b.iter().sum::<f64>() + white * 0.5362;
                        b[6] = white * 0.115926;
                        pink
                    }
                    _ => {
                        walk = 0.995 * walk + white;
                        walk
                    }
                }
            })
            .collect()
    }

    fn with_alpha(mut signal: Vec<f64>, hz: f64, amplitude: f64) -> Vec<f64> {
        for (i, sample) in signal.iter_mut().enumerate() {
            *sample += amplitude * (2.0 * PI * hz * i as f64 / 256.0).sin();
        }
        signal
    }

    #[test]
    fn aperiodic_noise_rarely_shows_an_alpha_peak() {
        // 8 s of white, pink and brown noise, 30 recordings each. The uncorrected
        // detector reported alpha in nearly all of them (pink noise: 7.25 Hz at 0.94).
        let mut false_detections = Vec::new();
        for exponent in [0, 1, 2] {
            for seed in 1..=30 {
                let result = detect_iaf(&noise(exponent, 2048, seed), 256.0);
                if result.detected {
                    false_detections.push((exponent, seed, result.peak_hz));
                } else {
                    assert_eq!((result.peak_hz, result.confidence), (POPULATION_IAF, 0.3));
                }
            }
        }
        assert!(false_detections.len() <= 4, "{false_detections:?}");
    }

    #[test]
    fn alpha_on_a_pink_background_is_found() {
        for (seed, hz) in [(3, 9.3), (4, 10.4), (5, 11.6)] {
            let result = detect_iaf(&with_alpha(noise(1, 2048, seed), hz, 1.5), 256.0);
            assert!(result.detected, "{hz} Hz: {result:?}");
            assert!((result.peak_hz - hz).abs() < 0.15, "{hz} Hz: {result:?}");
            assert!(result.confidence > 0.5 && result.confidence <= 0.95);
        }
    }

    #[test]
    fn a_taller_peak_is_more_confident() {
        let confidence = |amplitude: f64| {
            detect_iaf(&with_alpha(noise(1, 2048, 7), 10.0, amplitude), 256.0).confidence
        };
        // 0.6 → 0.84, 0.8 → 0.91; from 1.0 the 0.95 cap applies.
        assert!(confidence(0.6) < confidence(0.8));
    }

    #[test]
    fn a_short_recording_is_one_periodogram() {
        // One second (shorter than a 2-second segment): a clean tone is still found.
        let result = detect_iaf(&with_alpha(vec![0.0; 256], 10.0, 1.0), 256.0);
        assert!(result.detected);
        assert!((result.peak_hz - 10.0).abs() < 0.5);
    }

    #[test]
    fn non_finite_samples_are_not_detected() {
        for bad in [f64::NAN, f64::INFINITY] {
            let mut signal = with_alpha(noise(1, 2048, 3), 10.0, 1.5);
            signal[100] = bad;
            assert!(!detect_iaf(&signal, 256.0).detected);
        }
    }

    #[test]
    fn too_few_background_bins_fall_back() {
        // 16 samples at 30 Hz: three alpha bins but only three background bins.
        let signal = sine_signal(10.0, 30.0, 16);
        assert!(!detect_iaf(&signal, 30.0).detected);
    }

    #[test]
    fn a_silent_alpha_band_falls_back() {
        assert!(!detect_iaf(&[0.0; 512], 256.0).detected);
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
    fn non_positive_and_non_finite_sample_rates_fall_back() {
        let signal = sine_signal(10.0, 256.0, 512);
        for bad_sr in [0.0, -256.0, f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            let result = detect_iaf(&signal, bad_sr);
            assert!(!result.detected, "sr={bad_sr}: {result:?}");
            assert_eq!((result.peak_hz, result.confidence), (POPULATION_IAF, 0.3));
        }
    }

    #[test]
    fn extreme_sample_rates_do_not_panic() {
        let signal = sine_signal(10.0, 256.0, 512);
        // Previously 1e20 / 1e308 overflowed `next_power_of_two()` to 0 and panicked in FFT.
        for extreme_sr in [
            1e20,
            1e308,
            f64::MAX,
            1e-308,
            f64::MIN_POSITIVE,
            f64::from_bits(1),
        ] {
            let result = detect_iaf(&signal, extreme_sr);
            assert!(!result.detected, "sr={extreme_sr}: {result:?}");
            assert!(result.peak_hz.is_finite());
            assert!(result.confidence.is_finite());
        }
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
