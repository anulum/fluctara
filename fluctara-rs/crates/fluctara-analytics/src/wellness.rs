// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Wellness Analytics

//! Trend analysis, moving averages, risk scoring, wellness prediction.

/// Exponentially weighted moving average.
pub fn ewma(data: &[f64], alpha: f64) -> Vec<f64> {
    if data.is_empty() {
        return vec![];
    }
    let mut result = Vec::with_capacity(data.len());
    result.push(data[0]);
    for &v in &data[1..] {
        let prev = *result.last().unwrap();
        result.push(alpha * v + (1.0 - alpha) * prev);
    }
    result
}

/// Simple moving average with given window size.
pub fn sma(data: &[f64], window: usize) -> Vec<f64> {
    if data.len() < window || window == 0 {
        return vec![];
    }
    let mut result = Vec::with_capacity(data.len() - window + 1);
    let mut sum: f64 = data[..window].iter().sum();
    result.push(sum / window as f64);
    for i in window..data.len() {
        sum += data[i] - data[i - window];
        result.push(sum / window as f64);
    }
    result
}

/// Risk score from feature values and weights (dot product, clamped 0-1).
pub fn risk_score(features: &[f64], weights: &[f64]) -> f64 {
    let n = features.len().min(weights.len());
    let score: f64 = features[..n]
        .iter()
        .zip(&weights[..n])
        .map(|(f, w)| f * w)
        .sum();
    score.clamp(0.0, 1.0)
}

/// Classify risk level from score.
pub fn risk_level(score: f64) -> &'static str {
    if score >= 0.8 {
        "critical"
    } else if score >= 0.6 {
        "high"
    } else if score >= 0.3 {
        "moderate"
    } else {
        "low"
    }
}

/// Predict next value via linear extrapolation from last N points.
pub fn linear_predict(data: &[f64], n_ahead: usize) -> Vec<f64> {
    let n = data.len();
    if n < 2 {
        return vec![data.last().copied().unwrap_or(0.0); n_ahead];
    }
    let x_mean = (n as f64 - 1.0) / 2.0;
    let y_mean = data.iter().sum::<f64>() / n as f64;
    let mut num = 0.0;
    let mut den = 0.0;
    for (i, &v) in data.iter().enumerate() {
        let dx = i as f64 - x_mean;
        num += dx * (v - y_mean);
        den += dx * dx;
    }
    let slope = if den.abs() < 1e-15 { 0.0 } else { num / den };
    let intercept = y_mean - slope * x_mean;

    (0..n_ahead)
        .map(|i| slope * (n + i) as f64 + intercept)
        .collect()
}

/// Estimate exponential decay half-life via log-linear regression.
///
/// Model: E(t) = E_peak × e^{−λt}, half-life = ln(2)/λ.
/// Performs OLS on ln(E/E_peak) vs time for valid observations.
/// Returns `None` if insufficient data or effect is not decaying.
pub fn estimate_half_life(peak: f64, times: &[f64], effects: &[f64]) -> Option<f64> {
    if peak <= 0.0 || times.len() < 2 || times.len() != effects.len() {
        return None;
    }
    let mut log_ratios = Vec::new();
    let mut valid_times = Vec::new();
    for (&t, &e) in times.iter().zip(effects.iter()) {
        if t > 0.0 && e > 0.0 {
            let ratio = e / peak;
            if ratio > 0.0 && ratio < 1.0 {
                log_ratios.push(ratio.ln());
                valid_times.push(t);
            }
        }
    }
    let n = valid_times.len();
    if n < 2 {
        return None;
    }
    let nf = n as f64;
    let sx: f64 = valid_times.iter().sum();
    let sy: f64 = log_ratios.iter().sum();
    let sxy: f64 = valid_times
        .iter()
        .zip(log_ratios.iter())
        .map(|(t, lr)| t * lr)
        .sum();
    let sxx: f64 = valid_times.iter().map(|t| t * t).sum();
    let denom = nf * sxx - sx * sx;
    if denom.abs() < 1e-30 {
        return None;
    }
    let slope = (nf * sxy - sx * sy) / denom;
    if slope >= 0.0 {
        return None; // not decaying
    }
    let decay_rate = -slope;
    Some(2.0_f64.ln() / decay_rate)
}

/// Standard deviation.
pub fn std_dev(data: &[f64]) -> f64 {
    let n = data.len();
    if n < 2 {
        return 0.0;
    }
    let nf = n as f64;
    let mut sum = 0.0;
    let mut sum_sq = 0.0;
    for &v in data {
        sum += v;
        sum_sq += v * v;
    }
    ((sum_sq - (sum * sum) / nf) / nf).max(0.0).sqrt()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_ewma_first() {
        let data = vec![1.0, 2.0, 3.0, 4.0, 5.0];
        let r = ewma(&data, 0.3);
        assert_eq!(r.len(), 5);
        assert!((r[0] - 1.0).abs() < 1e-10);
    }

    #[test]
    fn test_sma_constant() {
        let data = vec![5.0; 10];
        let r = sma(&data, 3);
        assert!(r.iter().all(|&v| (v - 5.0).abs() < 1e-10));
    }

    #[test]
    fn test_risk_score_bounds() {
        let s = risk_score(&[0.5, 0.8, 0.3], &[0.4, 0.3, 0.3]);
        assert!((0.0..=1.0).contains(&s));
    }

    #[test]
    fn test_risk_level_critical() {
        assert_eq!(risk_level(0.9), "critical");
    }

    #[test]
    fn test_linear_predict_rising() {
        let data: Vec<f64> = (0..10).map(|i| i as f64).collect();
        let pred = linear_predict(&data, 5);
        assert_eq!(pred.len(), 5);
        assert!(pred[0] > 9.0);
    }

    #[test]
    fn test_std_dev_zero() {
        assert!((std_dev(&[5.0; 10]) - 0.0).abs() < 1e-10);
    }

    #[test]
    fn test_half_life_known_decay() {
        // E(t) = 100 × e^{-0.1t} → t½ = ln(2)/0.1 ≈ 6.931
        let peak = 100.0;
        let times: Vec<f64> = (1..=20).map(|i| i as f64).collect();
        let effects: Vec<f64> = times.iter().map(|&t| peak * (-0.1 * t).exp()).collect();
        let hl = estimate_half_life(peak, &times, &effects).unwrap();
        assert!((hl - 6.931).abs() < 0.1, "half-life={hl}");
    }

    #[test]
    fn test_half_life_insufficient_data() {
        assert!(estimate_half_life(100.0, &[1.0], &[50.0]).is_none());
        assert!(estimate_half_life(0.0, &[1.0, 2.0], &[50.0, 25.0]).is_none());
        assert!(estimate_half_life(100.0, &[], &[]).is_none());
    }

    #[test]
    fn test_half_life_no_decay() {
        // Increasing effect → not decaying → None
        assert!(estimate_half_life(50.0, &[1.0, 2.0, 3.0], &[60.0, 70.0, 80.0]).is_none());
    }

    #[test]
    fn test_half_life_mismatched_lengths() {
        assert!(estimate_half_life(100.0, &[1.0, 2.0], &[50.0]).is_none());
    }
}
