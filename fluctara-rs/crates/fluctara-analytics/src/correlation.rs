// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Correlation

//! Pearson correlation coefficient and lagged cross-correlation.
//!
//! Used for discovering lead/lag relationships between biometric signals
//! (e.g., sleep quality leads focus score by 1 day).

/// Pearson correlation coefficient between two equal-length slices.
///
/// Returns 0.0 if fewer than 3 samples or if either series is constant.
///
/// ```
/// use fluctara_analytics::correlation::pearson_r;
///
/// let x = vec![1.0, 2.0, 3.0, 4.0, 5.0];
/// let y = vec![2.0, 4.0, 6.0, 8.0, 10.0];
/// let r = pearson_r(&x, &y);
/// assert!((r - 1.0).abs() < 1e-10);
/// ```
pub fn pearson_r(x: &[f64], y: &[f64]) -> f64 {
    let n = x.len().min(y.len());
    if n < 3 {
        return 0.0;
    }
    let nf = n as f64;

    let mut sum_x = 0.0;
    let mut sum_y = 0.0;
    let mut sum_xy = 0.0;
    let mut sum_x2 = 0.0;
    let mut sum_y2 = 0.0;

    for i in 0..n {
        let xi = x[i];
        let yi = y[i];
        sum_x += xi;
        sum_y += yi;
        sum_xy += xi * yi;
        sum_x2 += xi * xi;
        sum_y2 += yi * yi;
    }

    let num = sum_xy - (sum_x * sum_y) / nf;
    let den_x = (sum_x2 - (sum_x * sum_x) / nf).max(0.0);
    let den_y = (sum_y2 - (sum_y * sum_y) / nf).max(0.0);
    let den = (den_x * den_y).sqrt();

    if den < 1e-15 { 0.0 } else { num / den }
}

/// Compute lagged cross-correlation between two series.
///
/// Returns a vec of (lag, r) pairs for lags in `[-max_lag, +max_lag]`.
/// Positive lag means `x` leads `y` by that many positions.
///
/// ```
/// use fluctara_analytics::correlation::lagged_correlation;
///
/// let x: Vec<f64> = (0..30).map(|i| (i as f64 * 0.3).sin()).collect();
/// let y: Vec<f64> = (0..30).map(|i| (i as f64 * 0.3).cos()).collect();
/// let results = lagged_correlation(&x, &y, 5);
/// assert!(!results.is_empty());
/// ```
pub fn lagged_correlation(x: &[f64], y: &[f64], max_lag: i32) -> Vec<(i32, f64)> {
    let mut results = Vec::with_capacity((2 * max_lag + 1) as usize);

    for lag in -max_lag..=max_lag {
        let (x_slice, y_slice) = if lag >= 0 {
            let l = lag as usize;
            let x_end = x.len().saturating_sub(l);
            (&x[..x_end], &y[l.min(y.len())..])
        } else {
            let l = (-lag) as usize;
            (&x[l.min(x.len())..], &y[..y.len().saturating_sub(l)])
        };

        let n = x_slice.len().min(y_slice.len());
        if n < 3 {
            continue;
        }

        let r = pearson_r(&x_slice[..n], &y_slice[..n]);
        results.push((lag, (r * 1000.0).round() / 1000.0));
    }

    results
}

/// Find the lag with the strongest absolute correlation.
pub fn best_lag(x: &[f64], y: &[f64], max_lag: i32) -> Option<(i32, f64)> {
    let results = lagged_correlation(x, y, max_lag);
    results.into_iter().max_by(|a, b| {
        a.1.abs()
            .partial_cmp(&b.1.abs())
            .unwrap_or(std::cmp::Ordering::Equal)
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn perfect_positive() {
        let x = vec![1.0, 2.0, 3.0, 4.0, 5.0];
        let y = vec![2.0, 4.0, 6.0, 8.0, 10.0];
        assert!((pearson_r(&x, &y) - 1.0).abs() < 1e-10);
    }

    #[test]
    fn perfect_negative() {
        let x = vec![1.0, 2.0, 3.0, 4.0, 5.0];
        let y = vec![10.0, 8.0, 6.0, 4.0, 2.0];
        assert!((pearson_r(&x, &y) + 1.0).abs() < 1e-10);
    }

    #[test]
    fn zero_correlation() {
        let x = vec![1.0, 2.0, 3.0, 4.0, 5.0];
        let y = vec![2.0, 1.0, 2.0, 1.0, 2.0];
        let r = pearson_r(&x, &y);
        assert!(r.abs() < 0.3);
    }

    #[test]
    fn too_few_samples() {
        assert_eq!(pearson_r(&[1.0, 2.0], &[3.0, 4.0]), 0.0);
        assert_eq!(pearson_r(&[], &[]), 0.0);
    }

    #[test]
    fn constant_series() {
        let x = vec![5.0; 10];
        let y = vec![1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0];
        assert_eq!(pearson_r(&x, &y), 0.0);
    }

    #[test]
    fn unequal_lengths() {
        let x = vec![1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0];
        let y = vec![2.0, 4.0, 6.0, 8.0];
        let r = pearson_r(&x, &y);
        assert!((r - 1.0).abs() < 1e-10); // uses first 4
    }

    #[test]
    fn lagged_finds_shift() {
        let x: Vec<f64> = (0..20).map(|i| (i as f64).sin()).collect();
        let mut y = vec![0.0; 2];
        y.extend_from_slice(&x[..18]); // y is x shifted by 2
        let results = lagged_correlation(&x, &y, 5);
        assert!(!results.is_empty());
        let best = results
            .iter()
            .max_by(|a, b| a.1.abs().partial_cmp(&b.1.abs()).unwrap())
            .unwrap();
        assert_eq!(best.0, 2);
    }

    #[test]
    fn lagged_empty_series() {
        let results = lagged_correlation(&[], &[], 3);
        assert!(results.is_empty());
    }

    #[test]
    fn best_lag_finds_max() {
        // Sine wave — strongest correlation at lag=0
        let x: Vec<f64> = (0..30).map(|i| (i as f64 * 0.3).sin()).collect();
        let y = x.clone();
        let result = best_lag(&x, &y, 3);
        assert!(result.is_some());
        let (lag, r) = result.unwrap();
        assert_eq!(lag, 0);
        assert!((r - 1.0).abs() < 0.01);
    }

    #[test]
    fn best_lag_none_for_short() {
        assert!(best_lag(&[1.0], &[2.0], 3).is_none());
    }
}
