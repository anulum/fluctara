// SPDX-License-Identifier: AGPL-3.0-or-later
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// Fluctara — Temporal Intelligence

//! FFT-based cycle detection, trend analysis, cross-correlation, trajectory prediction.

use std::f64::consts::PI;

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

/// Simple real-valued FFT (DIT radix-2 or DFT for non-power-of-2).
/// Returns (real_coeffs, imag_coeffs) of length n/2+1.
fn rfft(data: &[f64]) -> (Vec<f64>, Vec<f64>) {
    let n = data.len();
    let n_bins = n / 2 + 1;
    let mut re = vec![0.0; n_bins];
    let mut im = vec![0.0; n_bins];

    for k in 0..n_bins {
        for (j, &x) in data.iter().enumerate() {
            let angle = -2.0 * PI * k as f64 * j as f64 / n as f64;
            re[k] += x * angle.cos();
            im[k] += x * angle.sin();
        }
    }
    (re, im)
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
}
