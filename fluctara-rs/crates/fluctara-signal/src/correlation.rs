// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Correlation

//! Cross-correlation and time-lagged analysis for biometric signal comparison.

/// Pearson coefficient for equal-length finite signals.
///
/// Fewer than two samples or denominator below `1e-15` returns zero,
/// including constant inputs. Unlike coherence::pearson_correlation, this
/// function asserts equal lengths and does not clamp the result.
///
/// # Panics
///
/// Panics if the input lengths differ.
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

/// Mean raw product `x[i] * y[i+lag]` over valid common-prefix pairs.
///
/// Lag is in samples; a positive lag pairs x with later y. There is no
/// demeaning, variance normalisation or significance test: result units are
/// the product of input units. Empty overlap returns zero; tails past the
/// shorter input are ignored. Keep lengths/index-plus-lag in signed 32-bit range
/// to avoid integer overflow/cast behaviour.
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

/// Return the lag with greatest signed raw-product score over ±max_lag.
///
/// Equal scores keep the earliest (most negative) searched lag; empty data
/// therefore selects `-max_lag` with score zero. This does not maximise
/// absolute Pearson correlation. Caller must keep max_lag and index arithmetic
/// in signed 32-bit range and use finite values.
///
/// ```
/// use fluctara_signal::correlation::{find_best_lag, cross_correlation_at_lag};
/// let a = [0.0, 0.0, 1.0, 0.0, 0.0, 0.0];
/// let b = [0.0, 0.0, 0.0, 1.0, 0.0, 0.0];
/// let (lag, score) = find_best_lag(&a, &b, 2);
/// assert_eq!(lag, 1);
/// assert_eq!(score, cross_correlation_at_lag(&a, &b, 1));
/// ```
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

/// Return ascending lags from −max_lag to +max_lag with raw-product scores.
///
/// Uses `cross_correlation_at_lag`, including empty-overlap and integer-range
/// preconditions. For max_lag in signed 32-bit range, result length is `2*max_lag+1`;
/// large searches allocate and compute proportionally to the requested range.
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
