// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — PyO3 Intelligence Bindings

//! Bounded intelligence, validation, fusion, and signal-feature bindings.

use super::super::*;
use crate::samples::sample_argument;
use fluctara_analytics::{correlation as rust_corr, fusion as rust_fusion};
use fluctara_protocols::{iaf, pac};
use fluctara_signal::voice_analysis as rust_voice;

// ── Intelligence kernels ──────────────────────────────────────────

/// Linear prediction: intercept + Σ(weight_i × feature_i), clamped 0–100.
#[pyfunction]
fn py_predict_linear(features: Vec<f64>, weights: Vec<f64>, intercept: f64) -> f64 {
    let raw: f64 = intercept
        + features
            .iter()
            .zip(weights.iter())
            .map(|(f, w)| f * w)
            .sum::<f64>();
    raw.clamp(0.0, 100.0)
}

/// Online gradient descent: weight_i += alpha × error × feature_i.
/// Returns updated weights.
#[pyfunction]
fn py_gradient_update(weights: Vec<f64>, features: Vec<f64>, error: f64, alpha: f64) -> Vec<f64> {
    weights
        .iter()
        .zip(features.iter())
        .map(|(w, f)| w + alpha * error * f)
        .collect()
}

/// Upper Confidence Bound: mean + exploration × √(variance + eps).
#[pyfunction]
#[pyo3(signature = (mean, exploration, variance, eps=0.01))]
fn py_ucb_score(mean: f64, exploration: f64, variance: f64, eps: f64) -> f64 {
    mean + exploration * (variance + eps).sqrt()
}

/// Inverse-distance weighted prediction from observations.
/// observations: [(params_distance, score)] → (predicted_mean, predicted_var).
#[pyfunction]
fn py_inv_distance_predict(observations: Vec<(f64, f64)>) -> (f64, f64) {
    if observations.is_empty() {
        return (50.0, 25.0);
    }
    let weights: Vec<f64> = observations.iter().map(|(d, _)| 1.0 / (d + 0.1)).collect();
    let w_sum: f64 = weights.iter().sum();
    if w_sum < 1e-10 {
        return (50.0, 25.0);
    }
    let mean: f64 = observations
        .iter()
        .zip(weights.iter())
        .map(|((_, s), w)| w * s)
        .sum::<f64>()
        / w_sum;
    let var: f64 = observations
        .iter()
        .zip(weights.iter())
        .map(|((_, s), w)| w * (s - mean).powi(2))
        .sum::<f64>()
        / w_sum;
    (mean, var)
}

/// Q-learning update: Q += α × (reward + γ × max_next_Q - Q).
#[pyfunction]
fn py_q_update(q_val: f64, reward: f64, max_next_q: f64, alpha: f64, gamma: f64) -> f64 {
    q_val + alpha * (reward + gamma * max_next_q - q_val)
}

/// UCB1 selection: argmax of avg + √(2·ln(total)/count).
/// arms: [(avg_reward, count)] → index of best arm; the first of equal scores wins,
/// as in the Python floor, and a score that is not a number never wins.
#[pyfunction]
fn py_ucb1_select(arms: Vec<(f64, u64)>, total: u64) -> usize {
    let ln_total = (total.max(1) as f64).ln();
    let mut best = (0, f64::NEG_INFINITY);
    for (i, (avg, count)) in arms.iter().enumerate() {
        let score = if *count == 0 {
            f64::INFINITY
        } else {
            avg + (2.0 * ln_total / *count as f64).sqrt()
        };
        if score > best.1 {
            best = (i, score);
        }
    }
    best.0
}

/// Euclidean distance with range normalisation.
/// params_a, params_b: flat Vec; spans: range for each dimension.
#[pyfunction]
fn py_normalised_distance(params_a: Vec<f64>, params_b: Vec<f64>, spans: Vec<f64>) -> f64 {
    params_a
        .iter()
        .zip(params_b.iter())
        .zip(spans.iter())
        .map(|((a, b), s)| {
            let s = if *s < 1e-10 { 1.0 } else { *s };
            ((a - b) / s).powi(2)
        })
        .sum::<f64>()
        .sqrt()
}

/// Trend classification from a series of values.
/// Returns (slope, pct_change) where slope is OLS and pct_change = (last_avg - first_avg)/first_avg × 100.
#[pyfunction]
fn py_trend_metrics(values: Vec<f64>, window: usize) -> (f64, f64) {
    let n = values.len();
    if n < 2 {
        return (0.0, 0.0);
    }
    let w = window.min(n);
    let start_avg: f64 = values[..w].iter().sum::<f64>() / w as f64;
    let end_avg: f64 = values[n - w..].iter().sum::<f64>() / w as f64;
    let pct = if start_avg.abs() > 1e-10 {
        (end_avg - start_avg) / start_avg * 100.0
    } else {
        0.0
    };
    // OLS slope
    let nf = n as f64;
    let sx: f64 = (0..n).map(|i| i as f64).sum();
    let sy: f64 = values.iter().sum();
    let sxy: f64 = values.iter().enumerate().map(|(i, v)| i as f64 * v).sum();
    let sxx: f64 = (0..n).map(|i| (i * i) as f64).sum();
    let denom = nf * sxx - sx * sx;
    let slope = if denom.abs() > 1e-10 {
        (nf * sxy - sx * sy) / denom
    } else {
        0.0
    };
    (slope, pct)
}

// ── Input validation + regex ─────────────────────────────────────

/// Injection structure only; kept identical to `SQL_INJECTION_PATTERN` in
/// `fluctara.middleware.input_validator`. Ordinary text that merely contains SQL
/// words ("select a song from the list") passes.
const SQL_INJECTION: &str = concat!(
    r"\bUNION\s+(?:ALL\s+)?SELECT\b",
    r"|;\s*(?:DROP|DELETE|ALTER|INSERT|UPDATE|TRUNCATE|CREATE)\b",
    r"|'\s*(?:OR|AND)\s+(?:'?\w+'?\s*=\s*'?\w+|TRUE\b)",
    r"|\b(?:DROP|ALTER|TRUNCATE)\s+TABLE\b",
    r"|'\s*(?:--|/\*)",
);

fn case_insensitive(pattern: &str) -> regex::Regex {
    regex::RegexBuilder::new(pattern)
        .case_insensitive(true)
        .build()
        .expect("static input-validation pattern compiles")
}

static SCRIPT_TAG: std::sync::LazyLock<regex::Regex> =
    std::sync::LazyLock::new(|| case_insensitive(r"<\s*script"));
static EVENT_HANDLER: std::sync::LazyLock<regex::Regex> =
    std::sync::LazyLock::new(|| case_insensitive(r"\bon\w+\s*="));
static SQL_STRUCTURE: std::sync::LazyLock<regex::Regex> =
    std::sync::LazyLock::new(|| case_insensitive(SQL_INJECTION));

/// Check text for XSS/SQL injection patterns.
/// Returns None if clean, Some(reason) if suspicious.
#[pyfunction]
fn py_contains_suspicious(text: &str) -> Option<String> {
    if SCRIPT_TAG.is_match(text) {
        return Some("HTML script tags not allowed".to_string());
    }
    if EVENT_HANDLER.is_match(text) {
        return Some("HTML event handlers not allowed".to_string());
    }
    if SQL_STRUCTURE.is_match(text) {
        return Some("Suspicious SQL pattern detected".to_string());
    }
    None
}

/// Compute analytics streak: max consecutive days with sessions.
#[pyfunction]
fn py_compute_streak(timestamps_epoch: Vec<f64>) -> u64 {
    if timestamps_epoch.is_empty() {
        return 0;
    }
    let mut days: Vec<i64> = timestamps_epoch
        .iter()
        .map(|t| (*t / 86400.0) as i64)
        .collect();
    days.sort_unstable();
    days.dedup();

    let mut max_streak: u64 = 1;
    let mut current: u64 = 1;
    for i in 1..days.len() {
        if days[i] == days[i - 1] + 1 {
            current += 1;
            max_streak = max_streak.max(current);
        } else {
            current = 1;
        }
    }
    max_streak
}

/// Match text against a list of regex patterns (case-insensitive).
/// Returns (pattern_index, captured_groups) for the first match, or None.
#[pyfunction]
fn py_voice_match(text: &str, patterns: Vec<String>) -> Option<(usize, Vec<String>)> {
    for (i, pat) in patterns.iter().enumerate() {
        let rx = match regex::RegexBuilder::new(pat).case_insensitive(true).build() {
            Ok(r) => r,
            Err(_) => continue,
        };
        if let Some(caps) = rx.captures(text) {
            let groups: Vec<String> = (1..caps.len())
                .map(|j| {
                    caps.get(j)
                        .map_or(String::new(), |m| m.as_str().to_string())
                })
                .collect();
            return Some((i, groups));
        }
    }
    None
}

/// Lagged cross-correlation. Returns list of (lag, r) tuples.
#[pyfunction]
#[pyo3(signature = (x, y, max_lag=7))]
fn py_lagged_correlation(
    py: Python<'_>,
    x: Vec<f64>,
    y: Vec<f64>,
    max_lag: i32,
) -> Vec<(i32, f64)> {
    py.detach(|| rust_corr::lagged_correlation(&x, &y, max_lag))
}

/// Fuse weighted sensor readings. Input: list of (value, weight) tuples.
/// Returns (fused_value, confidence, source_count, agreement, outliers_rejected).
#[pyfunction]
#[pyo3(signature = (weighted, outlier_z=2.5))]
fn py_fuse_weighted(weighted: Vec<(f64, f64)>, outlier_z: f64) -> (f64, f64, usize, f64, usize) {
    let r = rust_fusion::fuse_weighted(&weighted, outlier_z);
    (
        r.value,
        r.confidence,
        r.source_count,
        r.agreement,
        r.outliers_rejected,
    )
}

/// Measure phase-amplitude coupling between theta and gamma bands.
/// Returns (modulation_index, preferred_phase, coupling_strength, theta_power, gamma_power, raw_mvl).
#[pyfunction]
#[pyo3(signature = (eeg_data, sample_rate=256.0, theta_band=(4.0, 8.0), gamma_band=(30.0, 100.0)))]
fn py_measure_pac(
    py: Python<'_>,
    eeg_data: Vec<f64>,
    sample_rate: f64,
    theta_band: (f64, f64),
    gamma_band: (f64, f64),
) -> (f64, f64, f64, f64, f64, f64) {
    let result = py.detach(|| pac::measure_pac(&eeg_data, sample_rate, theta_band, gamma_band));
    (
        result.modulation_index,
        result.preferred_phase,
        result.coupling_strength,
        result.theta_power,
        result.gamma_power,
        result.raw_mvl,
    )
}

/// Detect Individual Alpha Frequency from EEG signal.
/// Returns (peak_hz, confidence, detected) or None if signal too short.
#[pyfunction]
fn py_detect_iaf(py: Python<'_>, eeg_data: Vec<f64>, sample_rate: f64) -> (f64, f64, bool) {
    let result = py.detach(|| iaf::detect_iaf(&eeg_data, sample_rate));
    (result.peak_hz, result.confidence, result.detected)
}

/// Analyze voice biomarkers from raw audio samples.
/// Returns (pitch_hz_or_none, jitter, shimmer, hnr_db).
#[pyfunction]
#[pyo3(signature = (samples, sample_rate=44100.0))]
fn py_analyze_voice(
    py: Python<'_>,
    samples: &Bound<'_, PyAny>,
    sample_rate: f64,
) -> PyResult<(Option<f64>, f64, f64, f64)> {
    let samples: Vec<f64> = sample_argument(py, samples, "samples")?;
    let bio = py.detach(|| rust_voice::analyze_voice(&samples, sample_rate));
    Ok((
        bio.pitch_hz,
        bio.jitter_relative,
        bio.shimmer_relative,
        bio.hnr_db,
    ))
}

/// Single-pass voice analysis returning (pitch_hz_or_none, pitch_std_hz, jitter, shimmer, hnr_db).
#[pyfunction]
#[pyo3(signature = (samples, sample_rate=44100.0))]
fn py_analyze_voice_with_dispersion(
    py: Python<'_>,
    samples: &Bound<'_, PyAny>,
    sample_rate: f64,
) -> PyResult<(Option<f64>, f64, f64, f64, f64)> {
    let samples: Vec<f64> = sample_argument(py, samples, "samples")?;
    Ok(py.detach(|| {
        let bio = rust_voice::analyze_voice(&samples, sample_rate);
        (
            bio.pitch_hz,
            bio.pitch_std_hz,
            bio.jitter_relative,
            bio.shimmer_relative,
            bio.hnr_db,
        )
    }))
}

// ─── Wave 2+3 signal functions ─────────────────────────────────────

/// Permutation entropy (Bandt & Pompe 2002) — ordinal pattern complexity.
#[pyfunction]
#[pyo3(signature = (signal, order = 3, delay = 1))]
fn py_permutation_entropy(py: Python<'_>, signal: Vec<f64>, order: usize, delay: usize) -> f64 {
    py.detach(|| fluctara_signal::permutation_entropy(&signal, order, delay))
}

/// Phase-locking value — stimulus-brain synchronisation (0–1).
#[pyfunction]
fn py_phase_locking_value(eeg_phase: Vec<f64>, stimulus_phase: Vec<f64>) -> f64 {
    fluctara_signal::phase_locking_value(&eeg_phase, &stimulus_phase)
}

/// Heart-brain coherence — HRV×EEG alpha coupling (Park et al. 2014).
#[pyfunction]
fn py_heart_brain_coherence(
    py: Python<'_>,
    rr_intervals: Vec<f64>,
    eeg_alpha_power: Vec<f64>,
) -> f64 {
    py.detach(|| fluctara_signal::heart_brain_coherence(&rr_intervals, &eeg_alpha_power))
}

/// Classify EEG artifact type: Clean, Blink, Muscle, or Movement.
#[pyfunction]
#[pyo3(signature = (signal, sample_rate = 256.0))]
fn py_classify_artifact(py: Python<'_>, signal: Vec<f64>, sample_rate: f64) -> String {
    let class = py.detach(|| fluctara_signal::classify_artifact(&signal, sample_rate));
    format!("{class:?}")
}

/// Welch's averaged periodogram — returns (frequencies, power_density).
#[pyfunction]
#[pyo3(signature = (signal, sample_rate, segment_len = 256, overlap = 0.5))]
fn py_welch_psd(
    py: Python<'_>,
    signal: Vec<f64>,
    sample_rate: f64,
    segment_len: usize,
    overlap: f64,
) -> PyResult<(Vec<f64>, Vec<f64>)> {
    if !sample_rate.is_finite() || sample_rate <= 0.0 {
        return Err(pyo3::exceptions::PyValueError::new_err(
            "sample_rate must be finite and positive",
        ));
    }
    if segment_len < 4 || !segment_len.is_power_of_two() {
        return Err(pyo3::exceptions::PyValueError::new_err(
            "segment_len must be a power of 2 and at least 4",
        ));
    }
    if signal.len() < segment_len {
        return Err(pyo3::exceptions::PyValueError::new_err(
            "signal shorter than segment_len",
        ));
    }
    if !(0.0..1.0).contains(&overlap) {
        return Err(pyo3::exceptions::PyValueError::new_err(
            "overlap must be in [0, 1)",
        ));
    }
    Ok(py.detach(|| fluctara_signal::welch_psd(&signal, sample_rate, segment_len, overlap)))
}

pub(super) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(py_predict_linear, m)?)?;
    m.add_function(wrap_pyfunction!(py_gradient_update, m)?)?;
    m.add_function(wrap_pyfunction!(py_ucb_score, m)?)?;
    m.add_function(wrap_pyfunction!(py_inv_distance_predict, m)?)?;
    m.add_function(wrap_pyfunction!(py_q_update, m)?)?;
    m.add_function(wrap_pyfunction!(py_ucb1_select, m)?)?;
    m.add_function(wrap_pyfunction!(py_normalised_distance, m)?)?;
    m.add_function(wrap_pyfunction!(py_trend_metrics, m)?)?;
    m.add_function(wrap_pyfunction!(py_contains_suspicious, m)?)?;
    m.add_function(wrap_pyfunction!(py_compute_streak, m)?)?;
    m.add_function(wrap_pyfunction!(py_voice_match, m)?)?;
    m.add_function(wrap_pyfunction!(py_lagged_correlation, m)?)?;
    m.add_function(wrap_pyfunction!(py_fuse_weighted, m)?)?;
    m.add_function(wrap_pyfunction!(py_analyze_voice, m)?)?;
    m.add_function(wrap_pyfunction!(py_analyze_voice_with_dispersion, m)?)?;
    m.add_function(wrap_pyfunction!(py_detect_iaf, m)?)?;
    m.add_function(wrap_pyfunction!(py_measure_pac, m)?)?;
    m.add_function(wrap_pyfunction!(py_permutation_entropy, m)?)?;
    m.add_function(wrap_pyfunction!(py_phase_locking_value, m)?)?;
    m.add_function(wrap_pyfunction!(py_heart_brain_coherence, m)?)?;
    m.add_function(wrap_pyfunction!(py_classify_artifact, m)?)?;
    m.add_function(wrap_pyfunction!(py_welch_psd, m)?)?;
    Ok(())
}
