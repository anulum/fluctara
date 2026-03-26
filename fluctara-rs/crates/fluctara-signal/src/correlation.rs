// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

//! Cross-correlation and time-lagged analysis for biometric signal comparison.

/// Pearson correlation coefficient between two equal-length signals.
/// Returns NaN if either signal has zero variance.
pub fn pearson(x: &[f64], y: &[f64]) -> f64 {
    assert_eq!(x.len(), y.len(), "signals must have equal length");
    let n = x.len() as f64;
    if n < 2.0 {
        return 0.0;
    }
    let mean_x = x.iter().sum::<f64>() / n;
    let mean_y = y.iter().sum::<f64>() / n;

    let mut cov = 0.0;
    let mut var_x = 0.0;
    let mut var_y = 0.0;
    for (xi, yi) in x.iter().zip(y.iter()) {
        let dx = xi - mean_x;
        let dy = yi - mean_y;
        cov += dx * dy;
        var_x += dx * dx;
        var_y += dy * dy;
    }

    let denom = (var_x * var_y).sqrt();
    if denom < 1e-15 {
        return 0.0;
    }
    cov / denom
}

/// Cross-correlation at a specific lag (in samples).
/// Positive lag means y is shifted forward relative to x.
pub fn cross_correlation_at_lag(x: &[f64], y: &[f64], lag: i32) -> f64 {
    let n = x.len().min(y.len());
    if n == 0 {
        return 0.0;
    }

    let mut sum = 0.0;
    let mut count = 0usize;
    for (i, &xi) in x.iter().enumerate().take(n) {
        let j = i as i32 + lag;
        if j >= 0 && (j as usize) < n {
            sum += xi * y[j as usize];
            count += 1;
        }
    }
    if count == 0 {
        return 0.0;
    }
    sum / count as f64
}

/// Find the lag (in samples) that maximizes cross-correlation.
/// Searches from -max_lag to +max_lag.
pub fn find_best_lag(x: &[f64], y: &[f64], max_lag: usize) -> (i32, f64) {
    let mut best_lag = 0i32;
    let mut best_corr = f64::NEG_INFINITY;

    for lag in -(max_lag as i32)..=(max_lag as i32) {
        let corr = cross_correlation_at_lag(x, y, lag);
        if corr > best_corr {
            best_corr = corr;
            best_lag = lag;
        }
    }
    (best_lag, best_corr)
}

/// Compute cross-correlation for a range of lags. Returns Vec<(lag, correlation)>.
pub fn cross_correlation_series(x: &[f64], y: &[f64], max_lag: usize) -> Vec<(i32, f64)> {
    (-(max_lag as i32)..=(max_lag as i32))
        .map(|lag| (lag, cross_correlation_at_lag(x, y, lag)))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_pearson_perfect_positive() {
        let x = vec![1.0, 2.0, 3.0, 4.0, 5.0];
        let y = vec![2.0, 4.0, 6.0, 8.0, 10.0];
        let r = pearson(&x, &y);
        assert!((r - 1.0).abs() < 1e-10);
    }

    #[test]
    fn test_pearson_perfect_negative() {
        let x = vec![1.0, 2.0, 3.0, 4.0, 5.0];
        let y = vec![10.0, 8.0, 6.0, 4.0, 2.0];
        let r = pearson(&x, &y);
        assert!((r + 1.0).abs() < 1e-10);
    }

    #[test]
    fn test_pearson_zero_variance() {
        let x = vec![5.0, 5.0, 5.0];
        let y = vec![1.0, 2.0, 3.0];
        assert_eq!(pearson(&x, &y), 0.0);
    }

    #[test]
    fn test_cross_correlation_zero_lag() {
        let x = vec![1.0, 2.0, 3.0, 4.0];
        let corr = cross_correlation_at_lag(&x, &x, 0);
        assert!(corr > 0.0);
    }

    #[test]
    fn test_find_best_lag_aligned() {
        let x = vec![0.0, 1.0, 0.0, 0.0, 0.0];
        let y = vec![0.0, 1.0, 0.0, 0.0, 0.0];
        let (lag, _) = find_best_lag(&x, &y, 3);
        assert_eq!(lag, 0);
    }

    #[test]
    fn test_find_best_lag_shifted() {
        let x = vec![0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0];
        let y = vec![0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0];
        let (lag, _) = find_best_lag(&x, &y, 4);
        assert_eq!(lag, 2);
    }

    #[test]
    fn test_cross_correlation_series_length() {
        let x = vec![1.0, 2.0, 3.0, 4.0, 5.0];
        let y = vec![5.0, 4.0, 3.0, 2.0, 1.0];
        let series = cross_correlation_series(&x, &y, 3);
        assert_eq!(series.len(), 7); // -3 to +3
    }
}
