// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Coherence

//! Descriptive Pearson, power-bin and phase associations of caller-aligned series.
//!
//! Ported from CCW's biometric_processor.py calculate_coherence_index.

/// Pearson coefficient over the common prefix of two signals.
///
/// Fewer than two pairs or a denominator below `1e-15` returns zero.
/// Finite nondegenerate output is clamped to `[-1, 1]`. No resampling,
/// time alignment or finite-input validation occurs; tails are ignored.
pub fn pearson_correlation(x: &[f64], y: &[f64]) -> f64 {
    let n = x.len().min(y.len());
    if n < 2 {
        return 0.0;
    }

    let mean_x = x[..n].iter().sum::<f64>() / n as f64;
    let mean_y = y[..n].iter().sum::<f64>() / n as f64;

    let mut cov = 0.0;
    let mut var_x = 0.0;
    let mut var_y = 0.0;

    for i in 0..n {
        let dx = x[i] - mean_x;
        let dy = y[i] - mean_y;
        cov += dx * dy;
        var_x += dx * dx;
        var_y += dy * dy;
    }

    let denom = (var_x * var_y).sqrt();
    if denom < 1e-15 {
        return 0.0;
    }
    (cov / denom).clamp(-1.0, 1.0)
}

/// Centre and divide by the sample standard deviation (denominator `N-1`).
///
/// Fewer than two values or standard deviation below `1e-15` returns false
/// without mutation. Otherwise mutate all samples and return true. This does
/// not validate finiteness: nonfinite data can still return true.
pub fn zscore_normalize(signal: &mut [f64]) -> bool {
    let n = signal.len();
    if n < 2 {
        return false;
    }
    let mean = signal.iter().sum::<f64>() / n as f64;
    let variance = signal.iter().map(|&x| (x - mean).powi(2)).sum::<f64>() / (n - 1) as f64;
    let std = variance.sqrt();
    if std < 1e-15 {
        return false;
    }
    for s in signal.iter_mut() {
        *s = (*s - mean) / std;
    }
    true
}

/// Stateless descriptive associations for aligned input series.
///
/// These are not magnitude-squared cross-spectral coherence or causal tests.
///
/// ```
/// use fluctara_signal::{CoherenceAnalyzer, phase_locking_value};
/// let a = [0.0, 1.0, 0.0, -1.0, 0.0, 1.0, 0.0, -1.0];
/// assert!((CoherenceAnalyzer::coherence_index(&a, &a) - 1.0).abs() < 1e-12);
/// let phases = [0.0, 0.5, 1.0];
/// let shifted = phases.map(|x| x + 0.7);
/// assert!((phase_locking_value(&phases, &shifted) - 1.0).abs() < 1e-12);
/// ```
pub struct CoherenceAnalyzer;

impl CoherenceAnalyzer {
    /// Combine 70% absolute temporal Pearson and 30% absolute power-bin Pearson.
    ///
    /// Use the common prefix, sample z-scores, symmetric Hann windows and
    /// zero-padding to the next radix-2 size. Fewer than four paired samples
    /// or failed z-score normalisation returns zero. The finite result is
    /// clamped to `[0,1]`. Caller supplies aligned, finite series: this function
    /// has no sample rate, lag correction, surrogate null or significance test.
    pub fn coherence_index(hrv_signal: &[f64], eeg_signal: &[f64]) -> f64 {
        let n = hrv_signal.len().min(eeg_signal.len());
        if n < 4 {
            return 0.0;
        }

        let mut hrv_z = hrv_signal[..n].to_vec();
        let mut eeg_z = eeg_signal[..n].to_vec();

        let hrv_ok = zscore_normalize(&mut hrv_z);
        let eeg_ok = zscore_normalize(&mut eeg_z);
        if !hrv_ok || !eeg_ok {
            return 0.0;
        }

        let temporal = pearson_correlation(&hrv_z, &eeg_z).abs();

        // Spectral correlation: correlate power spectra
        let spectral = Self::spectral_correlation(&hrv_z, &eeg_z);

        (0.7 * temporal + 0.3 * spectral).clamp(0.0, 1.0)
    }

    fn spectral_correlation(a: &[f64], b: &[f64]) -> f64 {
        use crate::fft::{fft_in_place, hanning_window};
        use num_complex::Complex64;

        let n = a.len().min(b.len());
        let fft_len = n.next_power_of_two();
        let window = hanning_window(n);

        let mut buf_a: Vec<Complex64> = (0..fft_len)
            .map(|i| {
                if i < n {
                    Complex64::new(a[i] * window[i], 0.0)
                } else {
                    Complex64::new(0.0, 0.0)
                }
            })
            .collect();
        let mut buf_b: Vec<Complex64> = (0..fft_len)
            .map(|i| {
                if i < n {
                    Complex64::new(b[i] * window[i], 0.0)
                } else {
                    Complex64::new(0.0, 0.0)
                }
            })
            .collect();

        fft_in_place(&mut buf_a);
        fft_in_place(&mut buf_b);

        let half = fft_len / 2 + 1;
        let pa: Vec<f64> = buf_a[..half].iter().map(|c| c.norm_sqr()).collect();
        let pb: Vec<f64> = buf_b[..half].iter().map(|c| c.norm_sqr()).collect();

        pearson_correlation(&pa, &pb).abs()
    }

    /// Delegate to `crate::integrated_information::integrated_information`.
    ///
    /// Returns the saturating lag-one Gaussian information estimate. Common-prefix,
    /// minimum-sample, ridge and partition-search rules are those of the estimator.
    /// A positive score does not establish consciousness or causal integration.
    pub fn phi_approximation(channels: &[Vec<f64>]) -> f64 {
        crate::integrated_information::integrated_information(channels)
    }
}

/// Magnitude of the circular mean of paired phase differences in radians.
///
/// Uses the common prefix; no pairs returns zero. For finite inputs the
/// mathematical range is `[0,1]`, with no explicit floating-point clamp.
/// Constant phase offset yields one. Clock alignment, phase extraction and
/// stimulus delivery are caller-owned. PLV alone is no causal entrainment test.
pub fn phase_locking_value(eeg_phase: &[f64], stimulus_phase: &[f64]) -> f64 {
    let n = eeg_phase.len().min(stimulus_phase.len());
    if n == 0 {
        return 0.0;
    }

    let mut sum_cos = 0.0;
    let mut sum_sin = 0.0;
    for i in 0..n {
        let diff = eeg_phase[i] - stimulus_phase[i];
        sum_cos += diff.cos();
        sum_sin += diff.sin();
    }

    let nf = n as f64;
    ((sum_cos / nf).powi(2) + (sum_sin / nf).powi(2)).sqrt()
}

/// Maximum absolute Pearson association at concurrent and 1–3 sample lags.
///
/// Uses the common prefix; fewer than ten paired values returns zero.
/// Positive lag pairs earlier RR entries with later alpha-power entries.
/// Finite output is clamped to `[0,1]`. Units cancel under Pearson; inputs must
/// already share a meaningful time axis. No resampling, significance correction,
/// physiological calibration or causal direction is established.
pub fn heart_brain_coherence(rr_intervals: &[f64], eeg_alpha_power: &[f64]) -> f64 {
    let n = rr_intervals.len().min(eeg_alpha_power.len());
    if n < 10 {
        return 0.0;
    }

    // Temporal coherence
    let temporal_r = pearson_correlation(&rr_intervals[..n], &eeg_alpha_power[..n]).abs();

    // Lagged coherence (HRV leads EEG by 1–3 samples)
    let mut best_lag_r = 0.0f64;
    for lag in 1..=3 {
        if n > lag {
            let r = pearson_correlation(&rr_intervals[..n - lag], &eeg_alpha_power[lag..n]).abs();
            if r > best_lag_r {
                best_lag_r = r;
            }
        }
    }

    // Composite: max of concurrent and lagged
    temporal_r.max(best_lag_r).clamp(0.0, 1.0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f64::consts::PI;

    #[test]
    fn test_pearson_perfect_positive() {
        let x: Vec<f64> = (0..100).map(|i| i as f64).collect();
        let y: Vec<f64> = (0..100).map(|i| 2.0 * i as f64 + 1.0).collect();
        assert!((pearson_correlation(&x, &y) - 1.0).abs() < 1e-10);
    }

    #[test]
    fn test_pearson_perfect_negative() {
        let x: Vec<f64> = (0..100).map(|i| i as f64).collect();
        let y: Vec<f64> = (0..100).map(|i| -(i as f64)).collect();
        assert!((pearson_correlation(&x, &y) + 1.0).abs() < 1e-10);
    }

    #[test]
    fn test_pearson_uncorrelated() {
        let x: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 3.0 * i as f64 / 256.0).sin())
            .collect();
        let y: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 7.0 * i as f64 / 256.0).sin())
            .collect();
        assert!(pearson_correlation(&x, &y).abs() < 0.1);
    }

    #[test]
    fn test_zscore_normalize() {
        let mut signal = vec![1.0, 2.0, 3.0, 4.0, 5.0];
        assert!(zscore_normalize(&mut signal));
        let mean: f64 = signal.iter().sum::<f64>() / signal.len() as f64;
        assert!(mean.abs() < 1e-10);
    }

    #[test]
    fn test_coherence_identical_signals() {
        let s: Vec<f64> = (0..128)
            .map(|i| (2.0 * PI * 10.0 * i as f64 / 128.0).sin())
            .collect();
        let c = CoherenceAnalyzer::coherence_index(&s, &s);
        assert!(
            c > 0.9,
            "identical signals should have high coherence, got {c}"
        );
    }

    #[test]
    fn test_coherence_uncorrelated() {
        let a: Vec<f64> = (0..128)
            .map(|i| (2.0 * PI * 5.0 * i as f64 / 128.0).sin())
            .collect();
        let b: Vec<f64> = (0..128)
            .map(|i| (2.0 * PI * 17.0 * i as f64 / 128.0).sin())
            .collect();
        let c = CoherenceAnalyzer::coherence_index(&a, &b);
        assert!(
            c < 0.5,
            "uncorrelated signals should have low coherence, got {c}"
        );
    }

    #[test]
    fn test_phi_delegates_to_integrated_information() {
        // The method now delegates to the Barrett–Seth Φ_E estimator; a
        // synergistic "swap" pair (each present driven only by the other's
        // past, independent innovations) is genuinely integrated, so the mapped
        // score is strictly inside (0, 1). Full analytic coverage lives in the
        // integrated_information module tests.
        let mut seed: u64 = 2024;
        let mut noise = || {
            seed = seed
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            let u1 = (((seed >> 11) as f64) / ((1u64 << 53) as f64)).max(1e-12);
            seed = seed
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            let u2 = ((seed >> 11) as f64) / ((1u64 << 53) as f64);
            (-2.0 * u1.ln()).sqrt() * (2.0 * PI * u2).cos()
        };
        let (mut ch1, mut ch2) = (vec![0.0f64; 3000], vec![0.0f64; 3000]);
        for t in 1..ch1.len() {
            ch1[t] = 0.6 * ch2[t - 1] + noise();
            ch2[t] = 0.6 * ch1[t - 1] + noise();
        }
        let phi = CoherenceAnalyzer::phi_approximation(&[ch1, ch2]);
        assert!(phi > 0.0 && phi < 1.0, "Φ should be in (0,1), got {phi}");
    }

    // --- Wave 2: Phase-locking value tests ---

    #[test]
    fn test_plv_perfect_sync() {
        let phase: Vec<f64> = (0..100).map(|i| 0.1 * i as f64).collect();
        let plv = phase_locking_value(&phase, &phase);
        assert!(
            (plv - 1.0).abs() < 1e-6,
            "perfect sync PLV should be 1.0, got {plv}"
        );
    }

    #[test]
    fn test_plv_constant_offset() {
        let a: Vec<f64> = (0..100).map(|i| 0.1 * i as f64).collect();
        let b: Vec<f64> = (0..100).map(|i| 0.1 * i as f64 + 0.5).collect();
        let plv = phase_locking_value(&a, &b);
        assert!(
            (plv - 1.0).abs() < 1e-6,
            "constant offset should give PLV=1.0, got {plv}"
        );
    }

    #[test]
    fn test_plv_random_phases_low() {
        // Random-ish phases should give low PLV
        let a: Vec<f64> = (0..200).map(|i| (i * 7 + 3) as f64 * 0.1).collect();
        let b: Vec<f64> = (0..200).map(|i| (i * 13 + 11) as f64 * 0.1).collect();
        let plv = phase_locking_value(&a, &b);
        assert!(
            plv < 0.5,
            "uncorrelated phases should have low PLV, got {plv}"
        );
    }

    #[test]
    fn test_plv_bounded() {
        let a: Vec<f64> = (0..50).map(|i| i as f64).collect();
        let b: Vec<f64> = (0..50).map(|i| -i as f64).collect();
        let plv = phase_locking_value(&a, &b);
        assert!(
            (0.0..=1.0).contains(&plv),
            "PLV must be in [0,1], got {plv}"
        );
    }

    // --- Heart-brain coherence tests ---

    #[test]
    fn test_hb_coherence_correlated_signals() {
        let n = 60;
        let rr: Vec<f64> = (0..n)
            .map(|i| 800.0 + 50.0 * (i as f64 * 0.2).sin())
            .collect();
        let alpha: Vec<f64> = (0..n)
            .map(|i| 10.0 + 3.0 * (i as f64 * 0.2 + 0.1).sin())
            .collect();
        let hbc = heart_brain_coherence(&rr, &alpha);
        assert!(
            hbc > 0.5,
            "correlated HRV+EEG should show high coupling: {hbc}"
        );
    }

    #[test]
    fn test_hb_coherence_uncorrelated() {
        let rr: Vec<f64> = (0..60)
            .map(|i| 800.0 + 50.0 * (i as f64 * 0.3).sin())
            .collect();
        let alpha: Vec<f64> = (0..60)
            .map(|i| 10.0 + 3.0 * (i as f64 * 1.7).sin())
            .collect();
        let hbc = heart_brain_coherence(&rr, &alpha);
        assert!(hbc < 0.8, "uncorrelated should have lower coupling: {hbc}");
    }

    #[test]
    fn test_hb_coherence_bounded() {
        let rr: Vec<f64> = (0..30).map(|i| 900.0 + i as f64).collect();
        let alpha: Vec<f64> = (0..30).map(|i| 5.0 - i as f64 * 0.1).collect();
        let hbc = heart_brain_coherence(&rr, &alpha);
        assert!((0.0..=1.0).contains(&hbc), "must be in [0,1]: {hbc}");
    }

    #[test]
    fn test_hb_coherence_insufficient_data() {
        assert_eq!(heart_brain_coherence(&[800.0; 5], &[10.0; 5]), 0.0);
    }
}
