// SPDX-License-Identifier: AGPL-3.0-or-later
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// Fluctara — Temporal Intelligence

//! FFT-based cycle detection, trend analysis, cross-correlation, trajectory prediction.

use std::f64::consts::PI;

use fluctara_dsp_core::{Radix2FftPlan64, RealFftPlan64};

/// Detect dominant cycles in a signal via FFT with Hann windowing.
/// Returns Vec of (frequency_hz, amplitude, phase, power).
pub fn detect_cycles(
    data: &[f64],
    sample_rate: f64,
    min_freq: f64,
    max_freq: f64,
) -> Vec<(f64, f64, f64, f64)> {
    let n = data.len();
    if n < 64 {
        return vec![];
    }

    let mean = data.iter().sum::<f64>() / n as f64;
    let windowed: Vec<f64> = data
        .iter()
        .enumerate()
        .map(|(i, &v)| {
            let w = 0.5 * (1.0 - (2.0 * PI * i as f64 / (n - 1) as f64).cos());
            (v - mean) * w
        })
        .collect();

    let (re, im) = rfft(&windowed);
    let n_bins = re.len();
    let freq_step = sample_rate / n as f64;

    let mut peaks = Vec::new();
    let power: Vec<f64> = re
        .iter()
        .zip(im.iter())
        .map(|(r, i)| r * r + i * i)
        .collect();
    let mean_power = power.iter().sum::<f64>() / power.len() as f64;
    let threshold = mean_power * 2.0;

    for i in 1..n_bins.saturating_sub(1) {
        let freq = i as f64 * freq_step;
        if freq < min_freq || freq > max_freq {
            continue;
        }
        if power[i] > power[i - 1] && power[i] > power[i + 1] && power[i] > threshold {
            let amplitude = (2.0 * power[i] / n as f64).sqrt();
            let phase = im[i].atan2(re[i]);
            peaks.push((freq, amplitude, phase, power[i]));
        }
    }
    peaks.sort_by(|a, b| b.3.partial_cmp(&a.3).unwrap_or(std::cmp::Ordering::Equal));
    peaks.truncate(10);
    peaks
}

/// Linear trend detection: returns (slope, strength, direction).
/// Direction: 0=stable, 1=rising, -1=falling, 2=volatile.
pub fn detect_trend(data: &[f64]) -> (f64, f64, i32) {
    let n = data.len();
    if n < 10 {
        return (0.0, 0.0, 0);
    }
    let n_f = n as f64;
    let x_mean = (n_f - 1.0) / 2.0;
    let y_mean = data.iter().sum::<f64>() / n_f;

    let mut num = 0.0;
    let mut den = 0.0;
    for (i, &v) in data.iter().enumerate() {
        let dx = i as f64 - x_mean;
        num += dx * (v - y_mean);
        den += dx * dx;
    }
    let slope = if den.abs() < 1e-15 { 0.0 } else { num / den };

    let std_dev = (data.iter().map(|&v| (v - y_mean).powi(2)).sum::<f64>() / n_f).sqrt();
    let strength = (slope.abs() / (std_dev + 1e-10) * n_f).min(1.0);
    let volatility = std_dev / (y_mean.abs() + 1e-10);

    let direction = if volatility > 0.3 && strength < 0.3 {
        2
    } else if slope.abs() < 1e-6 {
        0
    } else if slope > 0.0 {
        1
    } else {
        -1
    };

    (slope, strength, direction)
}

/// Cross-correlate two signals. Returns (best_correlation, best_lag).
pub fn cross_correlate(a: &[f64], b: &[f64], max_lag: usize) -> (f64, i32) {
    let n = a.len().min(b.len());
    if n < 50 {
        return (0.0, 0);
    }

    let a_mean = a[..n].iter().sum::<f64>() / n as f64;
    let b_mean = b[..n].iter().sum::<f64>() / n as f64;
    let a_std = (a[..n].iter().map(|&v| (v - a_mean).powi(2)).sum::<f64>() / n as f64).sqrt();
    let b_std = (b[..n].iter().map(|&v| (v - b_mean).powi(2)).sum::<f64>() / n as f64).sqrt();

    if a_std < 1e-10 || b_std < 1e-10 {
        return (0.0, 0);
    }

    let mut best_corr = 0.0f64;
    let mut best_lag: i32 = 0;
    let ml = max_lag.min(n / 2);

    for lag_i in 0..=(2 * ml) {
        let lag = lag_i as i32 - ml as i32;
        let mut sum = 0.0;
        let mut count = 0usize;
        for (i, a_val) in a[..n].iter().enumerate() {
            let j = i as i32 + lag;
            if j >= 0 && (j as usize) < n {
                sum += (a_val - a_mean) * (b[j as usize] - b_mean);
                count += 1;
            }
        }
        if count > 0 {
            let corr = sum / (count as f64 * a_std * b_std);
            if corr.abs() > best_corr.abs() {
                best_corr = corr;
                best_lag = lag;
            }
        }
    }
    (best_corr, best_lag)
}

/// Real-valued forward FFT returning `(real_coeffs, imag_coeffs)` of length `n / 2 + 1`.
///
/// Power-of-two lengths route directly through the shared packed [`RealFftPlan64`];
/// arbitrary non-power-of-two lengths use exact `O(N log N)` Bluestein chirp-z convolution
/// backed by [`Radix2FftPlan64`].
fn rfft(data: &[f64]) -> (Vec<f64>, Vec<f64>) {
    let n = data.len();
    if n == 0 {
        return (Vec::new(), Vec::new());
    }
    if n == 1 {
        return (vec![data[0]], vec![0.0]);
    }
    if n == 2 {
        return (vec![data[0] + data[1], data[0] - data[1]], vec![0.0, 0.0]);
    }
    if n.is_power_of_two() {
        let plan = RealFftPlan64::new(n);
        let mut out_re = vec![0.0_f64; plan.spectrum_len()];
        let mut out_im = vec![0.0_f64; plan.spectrum_len()];
        let mut sc_re = vec![0.0_f64; plan.scratch_len()];
        let mut sc_im = vec![0.0_f64; plan.scratch_len()];
        plan.rfft_split(data, &mut out_re, &mut out_im, &mut sc_re, &mut sc_im);
        return (out_re, out_im);
    }

    // Bluestein chirp-z transform: exact O(N log N) DFT for arbitrary non-power-of-two `n`.
    let m = (2 * n - 1).next_power_of_two();
    let plan = Radix2FftPlan64::new(m);
    let two_n = (2 * n) as u128;

    let mut chirp_re = Vec::with_capacity(n);
    let mut chirp_im = Vec::with_capacity(n);
    for k in 0..n {
        let k_u128 = k as u128;
        let rem = ((k_u128 * k_u128) % two_n) as f64;
        let angle = -PI * rem / (n as f64);
        let (s, c) = libm::sincos(angle);
        chirp_re.push(c);
        chirp_im.push(s);
    }

    let mut a_re = vec![0.0_f64; m];
    let mut a_im = vec![0.0_f64; m];
    for j in 0..n {
        a_re[j] = data[j] * chirp_re[j];
        a_im[j] = data[j] * chirp_im[j];
    }

    let mut b_re = vec![0.0_f64; m];
    let mut b_im = vec![0.0_f64; m];
    b_re[0] = chirp_re[0];
    b_im[0] = -chirp_im[0];
    for k in 1..n {
        let cr = chirp_re[k];
        let ci = -chirp_im[k];
        b_re[k] = cr;
        b_im[k] = ci;
        b_re[m - k] = cr;
        b_im[m - k] = ci;
    }

    plan.fft_split_in_place(&mut a_re, &mut a_im);
    plan.fft_split_in_place(&mut b_re, &mut b_im);
    for k in 0..m {
        let ar = a_re[k];
        let ai = a_im[k];
        let br = b_re[k];
        let bi = b_im[k];
        a_re[k] = ar * br - ai * bi;
        a_im[k] = ar * bi + ai * br;
    }
    plan.ifft_split_in_place(&mut a_re, &mut a_im);

    let n_bins = n / 2 + 1;
    let mut out_re = Vec::with_capacity(n_bins);
    let mut out_im = Vec::with_capacity(n_bins);
    for k in 0..n_bins {
        let ar = a_re[k];
        let ai = a_im[k];
        let cr = chirp_re[k];
        let ci = chirp_im[k];
        out_re.push(ar * cr - ai * ci);
        out_im.push(ar * ci + ai * cr);
    }
    (out_re, out_im)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_detect_trend_rising() {
        let data: Vec<f64> = (0..100).map(|i| i as f64 * 0.1).collect();
        let (slope, strength, dir) = detect_trend(&data);
        assert!(slope > 0.0);
        assert!(strength > 0.5);
        assert_eq!(dir, 1);
    }

    #[test]
    fn test_detect_trend_stable() {
        let data = vec![5.0; 100];
        let (slope, _strength, dir) = detect_trend(&data);
        assert!(slope.abs() < 1e-6);
        assert_eq!(dir, 0);
    }

    #[test]
    fn test_cross_correlate_identity() {
        let a: Vec<f64> = (0..100).map(|i| (i as f64 * 0.1).sin()).collect();
        let (corr, lag) = cross_correlate(&a, &a, 10);
        assert!(corr > 0.99);
        assert_eq!(lag, 0);
    }

    #[test]
    fn test_detect_cycles_pure_sine() {
        let sr = 100.0;
        let data: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 5.0 * i as f64 / sr).sin())
            .collect();
        let cycles = detect_cycles(&data, sr, 1.0, 50.0);
        assert!(!cycles.is_empty());
        assert!((cycles[0].0 - 5.0).abs() < 1.0);
    }

    #[test]
    fn rfft_matches_direct_dft_for_power_of_two_and_arbitrary_lengths() {
        for n in [4_usize, 16, 65, 100, 256, 300] {
            let data: Vec<f64> = (0..n)
                .map(|j| {
                    let x = j as f64 / n as f64;
                    0.8 * (2.0 * PI * 3.0 * x).sin() - 0.35 * (2.0 * PI * 7.0 * x).cos() + 0.1 * x
                })
                .collect();
            let (got_re, got_im) = rfft(&data);
            assert_eq!(got_re.len(), n / 2 + 1);
            assert_eq!(got_im.len(), n / 2 + 1);
            for k in 0..=n / 2 {
                let mut ref_re = 0.0;
                let mut ref_im = 0.0;
                for (j, &val) in data.iter().enumerate() {
                    let angle = -2.0 * PI * (k as f64) * (j as f64) / (n as f64);
                    ref_re += val * angle.cos();
                    ref_im += val * angle.sin();
                }
                assert!(
                    (got_re[k] - ref_re).abs() < 1e-10,
                    "n={n} k={k} re: {} vs {ref_re}",
                    got_re[k]
                );
                assert!(
                    (got_im[k] - ref_im).abs() < 1e-10,
                    "n={n} k={k} im: {} vs {ref_im}",
                    got_im[k]
                );
            }
        }
    }
}
