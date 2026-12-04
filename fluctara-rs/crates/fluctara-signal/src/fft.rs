// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Fft

//! Radix-2 Cooley-Tukey FFT with Hanning window and power spectrum.

use num_complex::Complex64;
use std::f64::consts::PI;

/// Reusable radix-2 FFT plan with a symmetric Hann window.
///
/// Raw transforms do not window samples; `power_spectrum` applies the window.
/// The stored rate labels frequencies and is not validated or inferred.
///
/// ```
/// use fluctara_signal::FFTProcessor;
/// use num_complex::Complex64;
/// let fft = FFTProcessor::new(256.0, 8);
/// let original: Vec<_> = (0..8).map(|i| Complex64::new(i as f64, 0.0)).collect();
/// let mut spectrum = original.clone();
/// fft.fft_in_place(&mut spectrum);
/// assert!((spectrum[0].re - 28.0).abs() < 1e-10);
/// fft.ifft_in_place(&mut spectrum);
/// assert!(spectrum.iter().zip(&original).all(|(a, b)| (*a - *b).norm() < 1e-10));
/// ```
pub struct FFTProcessor {
    sample_rate: f64,
    window: Vec<f64>,
    twiddles: Vec<num_complex::Complex64>,
    bit_rev: Vec<usize>,
}

impl FFTProcessor {
    /// Precompute a transform for `window_size` complex samples.
    ///
    /// `sample_rate` is in Hz; positive finite rates are caller preconditions.
    /// Length one is accepted. Length two has an all-zero symmetric Hann window.
    ///
    /// # Panics
    ///
    /// Panics if `window_size` is zero or not a power of two.
    pub fn new(sample_rate: f64, window_size: usize) -> Self {
        assert!(
            window_size.is_power_of_two(),
            "window_size must be power of 2"
        );
        let window = hanning_window(window_size);

        let mut twiddles = Vec::with_capacity(window_size / 2);
        for k in 0..window_size / 2 {
            let angle = -2.0 * std::f64::consts::PI * k as f64 / window_size as f64;
            twiddles.push(num_complex::Complex64::new(angle.cos(), angle.sin()));
        }

        let mut bit_rev = vec![0; window_size];
        for (i, slot) in bit_rev.iter_mut().enumerate() {
            let mut rev = 0;
            let mut temp_i = i;
            for _ in 0..(window_size.trailing_zeros()) {
                rev = (rev << 1) | (temp_i & 1);
                temp_i >>= 1;
            }
            *slot = rev;
        }

        Self {
            sample_rate,
            window,
            twiddles,
            bit_rev,
        }
    }

    /// Return the stored sample rate in Hz, without validation.
    pub fn sample_rate(&self) -> f64 {
        self.sample_rate
    }

    /// Return the exact complex buffer length expected by raw transforms.
    pub fn window_size(&self) -> usize {
        self.window.len()
    }
    /// Apply the inverse transform by conjugation, then divide by `buf.len()`.
    ///
    /// No window is applied. The buffer must have exactly `window_size()` elements;
    /// the same shape and debug/release boundaries as `fft_in_place` apply.
    pub fn ifft_in_place(&self, buf: &mut [num_complex::Complex64]) {
        let n = buf.len();
        for d in buf.iter_mut() {
            *d = d.conj();
        }
        self.fft_in_place(buf);
        let scale = 1.0 / n as f64;
        for d in buf.iter_mut() {
            *d = d.conj() * scale;
        }
    }

    /// Apply the unnormalised forward transform with negative exponential sign.
    ///
    /// No window or scale is applied. Supply exactly `window_size()` elements.
    ///
    /// # Panics
    ///
    /// A length mismatch panics in debug builds. A short buffer can also panic
    /// during indexing in release; a long buffer's trailing elements are untouched
    /// in release. Mismatched buffers are outside the transform contract.
    pub fn fft_in_place(&self, buf: &mut [num_complex::Complex64]) {
        let n = self.window.len();
        debug_assert_eq!(buf.len(), n);

        // Bit-reversal
        for i in 0..n {
            let j = self.bit_rev[i];
            if i < j {
                buf.swap(i, j);
            }
        }

        // Butterfly passes
        let mut len = 2;
        while len <= n {
            let half = len / 2;
            let step = n / len;
            for start in (0..n).step_by(len) {
                for k in 0..half {
                    let w = self.twiddles[k * step];
                    let u = buf[start + k];
                    let t = w * buf[start + k + half];
                    buf[start + k] = u + t;
                    buf[start + k + half] = u - t;
                }
            }
            len <<= 1;
        }
    }

    /// Return frequencies in Hz and Hann-windowed bin power.
    ///
    /// Only the first `window_size()` samples are used. Both vectors have
    /// `N / 2 + 1` elements, with bins `k * sample_rate / N` and values
    /// `|FFT(signal * Hann)[k]|² / N²`. Interior bins are not doubled and window
    /// energy is not corrected. Values have input-unit squared, not units per Hz;
    /// use `welch_psd` for density. No mean removal or detrending is performed.
    ///
    /// # Panics
    ///
    /// Panics if `signal` is shorter than the configured window.
    pub fn power_spectrum(&self, signal: &[f64]) -> (Vec<f64>, Vec<f64>) {
        let n = self.window.len();
        assert!(signal.len() >= n, "signal shorter than window");

        let mut buf: Vec<Complex64> = signal[..n]
            .iter()
            .zip(self.window.iter())
            .map(|(&s, &w)| Complex64::new(s * w, 0.0))
            .collect();

        self.fft_in_place(&mut buf);

        let half = n / 2 + 1;
        let norm = 1.0 / (n as f64);
        let freqs: Vec<f64> = (0..half)
            .map(|k| k as f64 * self.sample_rate / n as f64)
            .collect();
        let power: Vec<f64> = buf[..half]
            .iter()
            .map(|c| c.norm_sqr() * norm * norm)
            .collect();

        (freqs, power)
    }

    /// Return frequencies and bin power of a signal shorter than the window, on the
    /// full window's scale.
    ///
    /// The `n = signal.len()` samples get their own symmetric Hann window and are
    /// zero-padded to `N = window_size()`; bin power is `|FFT|² / (n·N)`, so the bins
    /// sum to the windowed signal's mean square as they do in [`Self::power_spectrum`],
    /// which this equals when `n = N`. Padding first and windowing the padded frame
    /// would taper the real samples with only part of the window and understate their
    /// power (a quarter-window tone reads about 10 % of its power that way).
    ///
    /// # Panics
    ///
    /// Panics if `signal` is empty or longer than the window.
    pub fn padded_power_spectrum(&self, signal: &[f64]) -> (Vec<f64>, Vec<f64>) {
        let n_fft = self.window.len();
        let n = signal.len();
        assert!(
            n > 0 && n <= n_fft,
            "signal must be non-empty and fit the window"
        );

        let window = hanning_window(n);
        let mut buf = vec![Complex64::new(0.0, 0.0); n_fft];
        for ((slot, &sample), &weight) in buf.iter_mut().zip(signal).zip(&window) {
            *slot = Complex64::new(sample * weight, 0.0);
        }
        self.fft_in_place(&mut buf);

        let half = n_fft / 2 + 1;
        let norm = 1.0 / (n as f64 * n_fft as f64);
        let freqs: Vec<f64> = (0..half)
            .map(|k| k as f64 * self.sample_rate / n_fft as f64)
            .collect();
        let power: Vec<f64> = buf[..half].iter().map(|c| c.norm_sqr() * norm).collect();
        (freqs, power)
    }

    /// Sum paired bin values whose frequency is in the inclusive Hz range.
    ///
    /// Pairs stop at the shorter slice; no shape, sign or finite checks occur.
    /// An empty or reversed range sums to zero. No bin-width factor is applied,
    /// so passing a density does not automatically integrate it.
    pub fn band_power(&self, freqs: &[f64], power: &[f64], freq_lo: f64, freq_hi: f64) -> f64 {
        freqs
            .iter()
            .zip(power.iter())
            .filter(|(f, _)| **f >= freq_lo && **f <= freq_hi)
            .map(|(_, p)| *p)
            .sum()
    }

    /// Return the frequency of the largest paired bin in the inclusive Hz range.
    ///
    /// Pairs stop at the shorter slice; no candidate returns `None`. Equal powers
    /// select the last candidate in input order. NaN comparisons are treated as
    /// equal; callers must supply finite powers for a meaningful peak.
    pub fn peak_frequency(
        &self,
        freqs: &[f64],
        power: &[f64],
        freq_lo: f64,
        freq_hi: f64,
    ) -> Option<f64> {
        freqs
            .iter()
            .zip(power.iter())
            .filter(|(f, _)| **f >= freq_lo && **f <= freq_hi)
            .max_by(|(_, a), (_, b)| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal))
            .map(|(f, _)| *f)
    }
}

/// Average complete overlapping Hann-windowed periodograms as a density.
///
/// Returns `segment_len / 2 + 1` frequencies in Hz and densities in
/// input-unit squared per Hz for a positive finite sample rate. Interior bins
/// are doubled; DC and Nyquist are not. Scale is
/// `1 / (segments * sum(Hann²) * sample_rate)`. There is no detrending.
/// Step is the truncated `(1 - overlap_frac) * segment_len`, at least one
/// sample. An incomplete trailing segment is ignored.
///
/// Require a power-of-two segment of at least four so the symmetric Hann window
/// has nonzero energy and finite density.
///
/// # Panics
///
/// Panics for non-positive or non-finite `sample_rate`, `segment_len < 4` or
/// non-radix-2 length, a signal shorter than one segment, or overlap outside
/// `[0, 1)` (including NaN). Sample finiteness is a caller precondition.
///
/// ```
/// use fluctara_signal::welch_psd;
/// let signal: Vec<_> = (0..512)
///     .map(|i| (std::f64::consts::TAU * 16.0 * i as f64 / 256.0).sin())
///     .collect();
/// let (hz, density) = welch_psd(&signal, 256.0, 256, 0.5);
/// let peak = density.iter().enumerate()
///     .max_by(|a, b| a.1.total_cmp(b.1)).unwrap().0;
/// assert_eq!(hz[peak], 16.0);
/// assert_eq!(density.len(), 129);
/// ```
pub fn welch_psd(
    signal: &[f64],
    sample_rate: f64,
    segment_len: usize,
    overlap_frac: f64,
) -> (Vec<f64>, Vec<f64>) {
    assert!(
        sample_rate.is_finite() && sample_rate > 0.0,
        "sample_rate must be finite and positive"
    );
    assert!(
        segment_len >= 4 && segment_len.is_power_of_two(),
        "segment_len must be a power of 2 and at least 4"
    );
    assert!(signal.len() >= segment_len, "signal shorter than segment");
    assert!(
        (0.0..1.0).contains(&overlap_frac),
        "overlap must be in [0, 1)"
    );

    let proc = FFTProcessor::new(sample_rate, segment_len);
    let win_power: f64 = proc.window.iter().map(|w| w * w).sum::<f64>();

    let step = ((1.0 - overlap_frac) * segment_len as f64) as usize;
    let step = step.max(1);

    let half = segment_len / 2 + 1;
    let mut psd = vec![0.0f64; half];
    let mut n_segments = 0u64;

    let mut buf = vec![num_complex::Complex64::new(0.0, 0.0); segment_len];
    let mut offset = 0;
    while offset + segment_len <= signal.len() {
        for (i, (&s, &w)) in signal[offset..offset + segment_len]
            .iter()
            .zip(proc.window.iter())
            .enumerate()
        {
            buf[i] = num_complex::Complex64::new(s * w, 0.0);
        }

        proc.fft_in_place(&mut buf);

        for i in 0..half {
            psd[i] += buf[i].norm_sqr();
        }
        n_segments += 1;
        offset += step;
    }

    if n_segments == 0 {
        let freqs = (0..half)
            .map(|k| k as f64 * sample_rate / segment_len as f64)
            .collect();
        return (freqs, psd);
    }

    let scale = 1.0 / (n_segments as f64 * win_power * sample_rate);
    for p in psd.iter_mut() {
        *p *= scale;
    }
    // Double one-sided spectrum (except DC and Nyquist)
    for p in psd.iter_mut().skip(1).take(half.saturating_sub(2)) {
        *p *= 2.0;
    }

    let freqs = (0..half)
        .map(|k| k as f64 * sample_rate / segment_len as f64)
        .collect();
    (freqs, psd)
}

/// Return the symmetric Hann window `0.5 * (1 - cos(2πi/(N-1)))`.
///
/// Zero returns an empty vector; one returns `[1.0]`; two returns two zeros.
/// This is the symmetric endpoint convention, not a periodic Hann window.
pub fn hanning_window(n: usize) -> Vec<f64> {
    if n <= 1 {
        return vec![1.0; n];
    }
    (0..n)
        .map(|i| 0.5 * (1.0 - (2.0 * PI * i as f64 / (n - 1) as f64).cos()))
        .collect()
}

/// Apply an unnormalised radix-2 forward FFT with negative exponential sign.
///
/// Length one is unchanged. No window or finite-value validation is applied.
///
/// # Panics
///
/// Panics if the buffer is empty or its length is not a power of two.
pub fn fft_in_place(buf: &mut [Complex64]) {
    let n = buf.len();
    assert!(
        n.is_power_of_two(),
        "FFT length must be power of 2, got {n}"
    );
    if n <= 1 {
        return;
    }

    // Bit-reversal permutation
    let mut j = 0usize;
    for i in 1..n {
        let mut bit = n >> 1;
        while j & bit != 0 {
            j ^= bit;
            bit >>= 1;
        }
        j ^= bit;
        if i < j {
            buf.swap(i, j);
        }
    }

    // Precompute exact root-of-unity twiddles once to avoid iterative complex
    // multiplication drift across large power-of-two transforms.
    let twiddles: Vec<Complex64> = (0..n / 2)
        .map(|k| {
            let (sin, cos) = (-2.0 * PI * k as f64 / n as f64).sin_cos();
            Complex64::new(cos, sin)
        })
        .collect();

    // Butterfly passes
    let mut len = 2;
    while len <= n {
        let half = len / 2;
        let step = n / len;
        for start in (0..n).step_by(len) {
            for k in 0..half {
                let w = twiddles[k * step];
                let u = buf[start + k];
                let t = w * buf[start + k + half];
                buf[start + k] = u + t;
                buf[start + k + half] = u - t;
            }
        }
        len <<= 1;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tone(n: usize, hz: f64, sample_rate: f64) -> Vec<f64> {
        (0..n)
            .map(|i| 20.0 * (2.0 * PI * hz * i as f64 / sample_rate).sin())
            .collect()
    }

    #[test]
    fn test_padded_power_spectrum_equals_power_spectrum_on_a_full_window() {
        let proc = FFTProcessor::new(256.0, 512);
        let signal = tone(512, 10.0, 256.0);
        let (freqs, power) = proc.power_spectrum(&signal);
        let (padded_freqs, padded_power) = proc.padded_power_spectrum(&signal);
        assert_eq!(freqs, padded_freqs);
        for (a, b) in power.iter().zip(&padded_power) {
            assert!((a - b).abs() <= 1e-12 * a.abs().max(1.0));
        }
    }

    #[test]
    fn test_padded_power_spectrum_keeps_a_short_signal_on_scale() {
        let proc = FFTProcessor::new(256.0, 2048);
        let (freqs, full) = proc.power_spectrum(&tone(2048, 10.0, 256.0));
        let full_alpha = proc.band_power(&freqs, &full, 8.0, 13.0);
        for n in [512, 640, 1280] {
            let (freqs, short) = proc.padded_power_spectrum(&tone(n, 10.0, 256.0));
            let alpha = proc.band_power(&freqs, &short, 8.0, 13.0);
            assert!(
                (alpha / full_alpha - 1.0).abs() < 0.05,
                "n={n}: {alpha} vs {full_alpha}"
            );
        }
    }

    #[test]
    #[should_panic(expected = "fit the window")]
    fn test_padded_power_spectrum_rejects_a_longer_signal() {
        FFTProcessor::new(256.0, 64).padded_power_spectrum(&[0.0; 65]);
    }

    #[test]
    fn test_hanning_window_symmetry() {
        let w = hanning_window(64);
        for i in 0..32 {
            assert!((w[i] - w[63 - i]).abs() < 1e-12);
        }
    }

    #[test]
    fn test_hanning_window_endpoints() {
        let w = hanning_window(64);
        assert!(w[0] < 1e-10);
        assert!(w[63] < 1e-10);
    }

    #[test]
    fn test_fft_dc_signal() {
        let mut buf: Vec<Complex64> = vec![Complex64::new(1.0, 0.0); 8];
        let proc = FFTProcessor::new(256.0, 8);
        proc.fft_in_place(&mut buf);
        assert!((buf[0].re - 8.0).abs() < 1e-10);
        for c in &buf[1..] {
            assert!(c.norm() < 1e-10);
        }
    }

    #[test]
    fn test_fft_single_frequency() {
        let n = 256;
        let freq = 10.0;
        let sr = 256.0;
        let mut buf: Vec<Complex64> = (0..n)
            .map(|i| {
                let t = i as f64 / sr;
                Complex64::new((2.0 * PI * freq * t).sin(), 0.0)
            })
            .collect();
        let proc = FFTProcessor::new(sr, n);
        proc.fft_in_place(&mut buf);

        let magnitudes: Vec<f64> = buf.iter().map(|c| c.norm()).collect();
        let peak_bin = magnitudes[..n / 2]
            .iter()
            .enumerate()
            .max_by(|(_, a), (_, b)| a.partial_cmp(b).unwrap())
            .unwrap()
            .0;
        let peak_freq = peak_bin as f64 * sr / n as f64;
        assert!((peak_freq - freq).abs() < sr / n as f64);
    }

    #[test]
    fn test_power_spectrum_length() {
        let proc = FFTProcessor::new(256.0, 256);
        let signal: Vec<f64> = vec![0.0; 256];
        let (freqs, power) = proc.power_spectrum(&signal);
        assert_eq!(freqs.len(), 129);
        assert_eq!(power.len(), 129);
    }

    #[test]
    fn test_band_power_sum() {
        let proc = FFTProcessor::new(256.0, 256);
        let signal: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 10.0 * i as f64 / 256.0).sin())
            .collect();
        let (freqs, power) = proc.power_spectrum(&signal);
        let alpha = proc.band_power(&freqs, &power, 8.0, 13.0);
        let delta = proc.band_power(&freqs, &power, 0.5, 4.0);
        assert!(alpha > delta);
    }

    #[test]
    fn test_peak_frequency_detection() {
        let proc = FFTProcessor::new(256.0, 256);
        let signal: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 10.0 * i as f64 / 256.0).sin())
            .collect();
        let (freqs, power) = proc.power_spectrum(&signal);
        let peak = proc.peak_frequency(&freqs, &power, 8.0, 13.0).unwrap();
        assert!((peak - 10.0).abs() < 1.5);
    }

    #[test]
    fn test_welch_psd_basic() {
        let sr = 256.0;
        let n = 1024;
        let signal: Vec<f64> = (0..n)
            .map(|i| (2.0 * PI * 10.0 * i as f64 / sr).sin())
            .collect();
        let (freqs, psd) = welch_psd(&signal, sr, 256, 0.5);
        assert_eq!(freqs.len(), 129);
        assert_eq!(psd.len(), 129);
        // 10 Hz should have the highest power
        let peak_idx = psd
            .iter()
            .enumerate()
            .skip(1) // skip DC
            .max_by(|(_, a), (_, b)| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal))
            .unwrap()
            .0;
        let peak_hz = freqs[peak_idx];
        assert!(
            (peak_hz - 10.0).abs() < 2.0,
            "peak at {peak_hz} Hz, expected ~10"
        );
    }

    #[test]
    fn test_fftprocessor_accessors() {
        let proc = FFTProcessor::new(512.0, 128);
        assert_eq!(proc.sample_rate(), 512.0);
        assert_eq!(proc.window_size(), 128);
    }

    #[test]
    fn test_ifft_roundtrip() {
        let proc = FFTProcessor::new(256.0, 8);
        let mut data = vec![
            Complex64::new(1.0, 0.0),
            Complex64::new(2.0, 0.0),
            Complex64::new(3.0, 0.0),
            Complex64::new(4.0, 0.0),
            Complex64::new(5.0, 0.0),
            Complex64::new(6.0, 0.0),
            Complex64::new(7.0, 0.0),
            Complex64::new(8.0, 0.0),
        ];
        let original: Vec<Complex64> = data.clone();
        proc.fft_in_place(&mut data);
        proc.ifft_in_place(&mut data);
        for (a, b) in data.iter().zip(original.iter()) {
            assert!(
                (a - b).norm() < 1e-10,
                "FFT→IFFT roundtrip failed: {a} vs {b}"
            );
        }
    }

    #[test]
    fn test_ifft_recovers_sine() {
        let n = 256;
        let sr = 256.0;
        let freq = 10.0;
        let proc = FFTProcessor::new(sr, n);
        let original: Vec<f64> = (0..n)
            .map(|i| (2.0 * PI * freq * i as f64 / sr).sin())
            .collect();
        let mut buf: Vec<Complex64> = original.iter().map(|&v| Complex64::new(v, 0.0)).collect();
        proc.fft_in_place(&mut buf);
        proc.ifft_in_place(&mut buf);
        for (i, (&orig, c)) in original.iter().zip(buf.iter()).enumerate() {
            assert!(
                (c.re - orig).abs() < 1e-10,
                "sample {i}: recovered {}, expected {orig}",
                c.re
            );
        }
    }

    #[test]
    fn test_welch_reduces_variance() {
        // Welch with more segments should have lower variance than single FFT
        let sr = 256.0;
        let signal: Vec<f64> = (0..2048)
            .map(|i| {
                (2.0 * PI * 10.0 * i as f64 / sr).sin()
                    + 0.5 * (2.0 * PI * 25.0 * i as f64 / sr).sin()
            })
            .collect();
        let (_, psd_short) = welch_psd(&signal[..256], sr, 256, 0.0);
        let (_, psd_long) = welch_psd(&signal, sr, 256, 0.5);
        // Welch over longer signal should be smoother (lower max/mean ratio)
        let ratio_short = psd_short.iter().cloned().reduce(f64::max).unwrap_or(0.0)
            / (psd_short.iter().sum::<f64>() / psd_short.len() as f64 + 1e-30);
        let ratio_long = psd_long.iter().cloned().reduce(f64::max).unwrap_or(0.0)
            / (psd_long.iter().sum::<f64>() / psd_long.len() as f64 + 1e-30);
        assert!(
            ratio_long <= ratio_short * 1.5,
            "Welch should smooth spectrum"
        );
    }

    #[test]
    fn test_welch_two_peaks_resolved() {
        let sr = 256.0;
        let n = 4096;
        let signal: Vec<f64> = (0..n)
            .map(|i| {
                let t = i as f64 / sr;
                (2.0 * PI * 10.0 * t).sin() + 0.8 * (2.0 * PI * 30.0 * t).sin()
            })
            .collect();
        let (freqs, psd) = welch_psd(&signal, sr, 512, 0.5);
        // Find top-2 peaks
        let mut indexed: Vec<(usize, f64)> = psd.iter().copied().enumerate().skip(1).collect();
        indexed.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap_or(std::cmp::Ordering::Equal));
        let peak1 = freqs[indexed[0].0];
        let peak2 = freqs[indexed[1].0];
        let (lo, hi) = if peak1 < peak2 {
            (peak1, peak2)
        } else {
            (peak2, peak1)
        };
        assert!(
            (lo - 10.0).abs() < 2.0,
            "first peak at {lo} Hz, expected ~10"
        );
        assert!(
            (hi - 30.0).abs() < 2.0,
            "second peak at {hi} Hz, expected ~30"
        );
    }

    #[test]
    fn test_welch_overlap_zero() {
        let sr = 256.0;
        let signal: Vec<f64> = (0..512)
            .map(|i| (2.0 * PI * 20.0 * i as f64 / sr).sin())
            .collect();
        let (freqs, psd) = welch_psd(&signal, sr, 256, 0.0);
        assert_eq!(freqs.len(), 129);
        let peak_idx = psd
            .iter()
            .enumerate()
            .skip(1)
            .max_by(|(_, a), (_, b)| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal))
            .unwrap()
            .0;
        assert!((freqs[peak_idx] - 20.0).abs() < 2.0);
    }

    #[test]
    fn test_welch_all_positive() {
        let sr = 256.0;
        let signal: Vec<f64> = (0..1024)
            .map(|i| (2.0 * PI * 15.0 * i as f64 / sr).sin())
            .collect();
        let (_, psd) = welch_psd(&signal, sr, 256, 0.5);
        assert!(psd.iter().all(|&p| p >= 0.0), "PSD must be non-negative");
    }

    #[test]
    #[should_panic(expected = "segment_len")]
    fn test_welch_psd_rejects_segment_len_two() {
        let _ = welch_psd(&[1.0, 2.0, 3.0, 4.0], 256.0, 2, 0.5);
    }

    #[test]
    #[should_panic(expected = "segment_len")]
    fn test_welch_psd_rejects_segment_len_one() {
        let _ = welch_psd(&[1.0, 2.0, 3.0, 4.0], 256.0, 1, 0.5);
    }

    #[test]
    #[should_panic(expected = "sample_rate")]
    fn test_welch_psd_rejects_non_positive_sample_rate() {
        let _ = welch_psd(&[1.0, 2.0, 3.0, 4.0], 0.0, 4, 0.5);
    }

    #[test]
    fn test_fft_in_place_matches_planned_twiddles_at_65536_without_drift() {
        let n = 65_536;
        let planned = FFTProcessor::new(48_000.0, n);
        let signal: Vec<Complex64> = (0..n)
            .map(|i| {
                let x = (2.0 * PI * 123.0 * i as f64 / n as f64).sin()
                    + 0.4 * (2.0 * PI * 4091.0 * i as f64 / n as f64).cos();
                Complex64::new(x, 0.0)
            })
            .collect();
        let mut a = signal.clone();
        let mut b = signal;
        planned.fft_in_place(&mut a);
        fft_in_place(&mut b);
        let max_err = a
            .iter()
            .zip(&b)
            .map(|(x, y)| (*x - *y).norm())
            .fold(0.0_f64, f64::max);
        assert!(
            max_err < 1e-10,
            "standalone fft_in_place drifted from planned twiddles at N={n}: max_err={max_err:.3e}"
        );
    }
}
