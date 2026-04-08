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

/// Score a session record against an optimisation goal.
///
/// `goal`: 0=maximise_entrainment, 1=maximise_coherence, 2=balance_comfort,
///         3=minimise_time, 4=deep_state, _=balanced.
/// `metrics`: [peak_entrainment, avg_entrainment, final_entrainment,
///             peak_coherence, comfort, duration_seconds]
pub fn score_session_record(goal: u8, metrics: &[f64; 6]) -> f64 {
    let peak_e = metrics[0].clamp(0.0, 100.0);
    let avg_e = metrics[1].clamp(0.0, 100.0);
    let final_e = metrics[2].clamp(0.0, 100.0);
    let peak_c = metrics[3].clamp(0.0, 100.0);
    let comfort = metrics[4].clamp(0.0, 100.0);
    let dur_min = (metrics[5] / 60.0).max(1.0);

    match goal {
        0 => peak_e * 0.6 + avg_e * 0.4,
        1 => peak_c,
        2 => avg_e * 0.5 + comfort * 0.5,
        3 => (avg_e / dur_min) * 100.0,
        4 => peak_e * 0.8 + peak_c * 0.2,
        _ => avg_e * 0.5 + final_e * 0.5,
    }
}

/// Biometric-goal bonus: maps biometric state to a goal affinity score.
///
/// `stress`, `recovery`, `hrv`, `heart_rate`: biometric values.
/// `goal`: 0=relaxation, 1=focus, 2=sleep, 3=energy, 4=stress_relief,
///         5=meditation, 6=creativity, _=0.
pub fn biometric_goal_bonus(
    stress: f64,
    recovery: f64,
    hrv: f64,
    heart_rate: f64,
    goal: u8,
) -> f64 {
    match goal {
        0 => stress * 0.01,
        1 => {
            if heart_rate > 70.0 {
                0.1
            } else {
                0.0
            }
        }
        2 => {
            if recovery < 50.0 {
                0.15
            } else {
                0.0
            }
        }
        3 => {
            if recovery > 60.0 {
                0.1
            } else {
                0.0
            }
        }
        4 => stress * 0.015,
        5 => {
            if hrv > 40.0 {
                0.1
            } else {
                0.0
            }
        }
        6 => {
            if stress < 40.0 && recovery > 50.0 {
                0.1
            } else {
                0.0
            }
        }
        _ => 0.0,
    }
}

/// Mean of effectiveness scores from a list of (score, weight) pairs.
/// Returns weighted mean if weights are provided, else simple mean.
pub fn weighted_effectiveness_mean(scores: &[f64], weights: &[f64]) -> f64 {
    if scores.is_empty() {
        return 0.0;
    }
    if weights.len() != scores.len() {
        return scores.iter().sum::<f64>() / scores.len() as f64;
    }
    let w_sum: f64 = weights.iter().sum();
    if w_sum < 1e-12 {
        return 0.0;
    }
    scores
        .iter()
        .zip(weights.iter())
        .map(|(s, w)| s * w)
        .sum::<f64>()
        / w_sum
}

/// Synthetic EEG-like signal: target + alpha + first harmonic.
///
/// Returns `n` samples at `sample_rate` Hz.
pub fn synthetic_eeg_signal(target_hz: f64, sample_rate: u32, n: usize) -> Vec<f64> {
    let sr = sample_rate as f64;
    let tau = std::f64::consts::TAU;
    (0..n)
        .map(|i| {
            let t = i as f64 / sr;
            (tau * target_hz * t).sin()
                + 0.35 * (tau * 10.0 * t).sin()
                + 0.15 * (tau * 2.0 * target_hz * t).sin()
        })
        .collect()
}

/// Calculate breath cycle phase from elapsed time and phase durations.
///
/// `durations`: [inhale, hold_in, exhale, hold_out] (seconds, 0 to skip).
/// Returns (phase_index, progress_0_to_1, cycle_count).
pub fn breath_cycle_phase(durations: &[f64], elapsed: f64) -> (usize, f64, u64) {
    let active: Vec<(usize, f64)> = durations
        .iter()
        .enumerate()
        .filter(|(_, d)| **d > 0.0)
        .map(|(i, d)| (i, *d))
        .collect();
    if active.is_empty() {
        return (0, 0.0, 0);
    }
    let cycle_duration: f64 = active.iter().map(|(_, d)| d).sum();
    if cycle_duration < 1e-12 {
        return (0, 0.0, 0);
    }
    let cycle_count = (elapsed / cycle_duration) as u64;
    let cycle_pos = elapsed % cycle_duration;

    let mut accumulated = 0.0;
    for &(idx, dur) in &active {
        if cycle_pos < accumulated + dur {
            let progress = (cycle_pos - accumulated) / dur;
            return (idx, progress, cycle_count);
        }
        accumulated += dur;
    }
    let (last_idx, _) = *active.last().unwrap();
    (last_idx, 1.0, cycle_count)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_score_session_maximize_entrainment() {
        let m = [80.0, 60.0, 50.0, 70.0, 90.0, 1200.0];
        let s = score_session_record(0, &m);
        assert!((s - (80.0 * 0.6 + 60.0 * 0.4)).abs() < 1e-10);
    }

    #[test]
    fn test_score_session_maximize_coherence() {
        let m = [80.0, 60.0, 50.0, 70.0, 90.0, 1200.0];
        assert!((score_session_record(1, &m) - 70.0).abs() < 1e-10);
    }

    #[test]
    fn test_score_session_balance_comfort() {
        let m = [80.0, 60.0, 50.0, 70.0, 90.0, 1200.0];
        assert!((score_session_record(2, &m) - 75.0).abs() < 1e-10);
    }

    #[test]
    fn test_score_session_minimize_time() {
        let m = [80.0, 60.0, 50.0, 70.0, 90.0, 1200.0];
        let expected = (60.0 / 20.0) * 100.0;
        assert!((score_session_record(3, &m) - expected).abs() < 1e-10);
    }

    #[test]
    fn test_score_session_deep_state() {
        let m = [80.0, 60.0, 50.0, 70.0, 90.0, 1200.0];
        assert!((score_session_record(4, &m) - (80.0 * 0.8 + 70.0 * 0.2)).abs() < 1e-10);
    }

    #[test]
    fn test_biometric_goal_bonus_stress_relief() {
        let b = biometric_goal_bonus(80.0, 50.0, 40.0, 70.0, 4);
        assert!((b - 80.0 * 0.015).abs() < 1e-10);
    }

    #[test]
    fn test_biometric_goal_bonus_unknown() {
        assert_eq!(biometric_goal_bonus(50.0, 50.0, 50.0, 70.0, 255), 0.0);
    }

    #[test]
    fn test_weighted_effectiveness_mean_simple() {
        let s = [80.0, 60.0, 70.0];
        let w = [1.0, 1.0, 1.0];
        assert!((weighted_effectiveness_mean(&s, &w) - 70.0).abs() < 1e-10);
    }

    #[test]
    fn test_weighted_effectiveness_mean_weighted() {
        let s = [100.0, 0.0];
        let w = [3.0, 1.0];
        assert!((weighted_effectiveness_mean(&s, &w) - 75.0).abs() < 1e-10);
    }

    #[test]
    fn test_weighted_effectiveness_mean_empty() {
        assert_eq!(weighted_effectiveness_mean(&[], &[]), 0.0);
    }

    #[test]
    fn test_synthetic_eeg_length() {
        let sig = synthetic_eeg_signal(10.0, 256, 256);
        assert_eq!(sig.len(), 256);
    }

    #[test]
    fn test_synthetic_eeg_bounded() {
        let sig = synthetic_eeg_signal(10.0, 256, 256);
        assert!(sig.iter().all(|&v| v.abs() < 1.6));
    }

    #[test]
    fn test_synthetic_eeg_zero_at_origin() {
        let sig = synthetic_eeg_signal(10.0, 256, 1);
        assert!(sig[0].abs() < 1e-10);
    }

    #[test]
    fn test_breath_cycle_phase_basic() {
        // 4s inhale, 0 hold, 6s exhale, 0 hold → 10s cycle
        let dur = [4.0, 0.0, 6.0, 0.0];
        let (idx, progress, cycles) = breath_cycle_phase(&dur, 2.0);
        assert_eq!(idx, 0); // inhale
        assert!((progress - 0.5).abs() < 1e-10);
        assert_eq!(cycles, 0);
    }

    #[test]
    fn test_breath_cycle_phase_exhale() {
        let dur = [4.0, 0.0, 6.0, 0.0];
        let (idx, progress, cycles) = breath_cycle_phase(&dur, 7.0);
        assert_eq!(idx, 2); // exhale (index 2)
        assert!((progress - 0.5).abs() < 1e-10);
        assert_eq!(cycles, 0);
    }

    #[test]
    fn test_breath_cycle_phase_second_cycle() {
        let dur = [4.0, 0.0, 6.0, 0.0];
        let (idx, _, cycles) = breath_cycle_phase(&dur, 12.0);
        assert_eq!(idx, 0); // inhale again
        assert_eq!(cycles, 1);
    }

    #[test]
    fn test_breath_cycle_phase_empty() {
        let (idx, progress, cycles) = breath_cycle_phase(&[], 5.0);
        assert_eq!(idx, 0);
        assert_eq!(progress, 0.0);
        assert_eq!(cycles, 0);
    }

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
