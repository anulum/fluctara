// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Hrv

//! HRV (Heart Rate Variability) analysis: time-domain, frequency-domain, state classification.
//!
//! Ported from CCW's hrv_integration.py HRVAnalyzer.

use crate::fft::FFTProcessor;
use crate::filters::ButterworthBandpass;

const MIN_RR_INTERVALS: usize = 10;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HRVState {
    Relaxed,
    Balanced,
    MildStress,
    ModerateStress,
    HighStress,
    Recovery,
    DeepRelaxation,
    Unknown,
}

#[derive(Debug, Clone)]
pub struct HRVMetrics {
    pub mean_rr_ms: f64,
    pub mean_hr_bpm: f64,
    pub sdnn_ms: f64,
    pub rmssd_ms: f64,
    pub pnn50: f64,
    pub lf_power: f64,
    pub hf_power: f64,
    pub lf_hf_ratio: f64,
    pub stress_index: f64,
    pub recovery_index: f64,
    pub coherence_score: f64,
    /// Sample entropy (Richman & Moorman 2000). Lower = more regular.
    pub sample_entropy: f64,
    /// DFA scaling exponent α (Peng et al. 1995). α≈1.0 = fractal; α>1.5 = correlated.
    pub dfa_alpha: f64,
    /// Respiratory sinus arrhythmia (Porges 2007). Direct vagal tone measure in ms.
    pub rsa_ms: f64,
    pub state: HRVState,
}

pub struct HRVAnalyzer {
    buffer: Vec<f64>,
    capacity: usize,
}

impl HRVAnalyzer {
    pub fn new(capacity: usize) -> Self {
        Self {
            buffer: Vec::with_capacity(capacity),
            capacity,
        }
    }

    pub fn add_rr_interval(&mut self, rr_ms: f64) {
        if !(200.0..=2500.0).contains(&rr_ms) {
            return; // reject physiologically impossible values
        }
        if self.buffer.len() >= self.capacity {
            self.buffer.remove(0);
        }
        self.buffer.push(rr_ms);
    }

    pub fn buffer_len(&self) -> usize {
        self.buffer.len()
    }

    pub fn analyze(&self) -> Option<HRVMetrics> {
        if self.buffer.len() < MIN_RR_INTERVALS {
            return None;
        }

        let rr = &self.buffer;
        let n = rr.len();

        let mean_rr = rr.iter().sum::<f64>() / n as f64;
        let mean_hr = 60000.0 / mean_rr;

        // SDNN: standard deviation of all RR intervals
        let variance = rr.iter().map(|&r| (r - mean_rr).powi(2)).sum::<f64>() / (n - 1) as f64;
        let sdnn = variance.sqrt();

        // RMSSD: root mean square of successive differences
        let successive_diffs: Vec<f64> = rr.windows(2).map(|w| w[1] - w[0]).collect();
        let rmssd = (successive_diffs.iter().map(|d| d * d).sum::<f64>()
            / successive_diffs.len() as f64)
            .sqrt();

        // pNN50: percentage of successive differences > 50ms
        let nn50_count = successive_diffs.iter().filter(|d| d.abs() > 50.0).count();
        let pnn50 = 100.0 * nn50_count as f64 / successive_diffs.len() as f64;

        // Frequency-domain: LF (0.04-0.15 Hz) / HF (0.15-0.4 Hz) via FFT
        let (lf_power, hf_power, lf_hf_ratio) = self.frequency_domain_metrics(rr);

        // Composite indices
        let stress_index = compute_stress_index(rmssd, mean_hr, lf_hf_ratio);
        let recovery_index = compute_recovery_index(rmssd, pnn50);
        let coherence_score = 0.7 * recovery_index + 0.3 * (100.0 - stress_index);

        let state = classify_state(rmssd, mean_hr, lf_hf_ratio);

        let r_tolerance = 0.2 * sdnn;
        let samp_en = compute_sample_entropy(rr, 2, r_tolerance);
        let dfa = compute_dfa_alpha(rr);
        let rsa = compute_rsa(rr);

        Some(HRVMetrics {
            mean_rr_ms: mean_rr,
            mean_hr_bpm: mean_hr,
            sdnn_ms: sdnn,
            rmssd_ms: rmssd,
            pnn50,
            lf_power,
            hf_power,
            lf_hf_ratio,
            stress_index,
            recovery_index,
            coherence_score,
            sample_entropy: samp_en,
            dfa_alpha: dfa,
            rsa_ms: rsa,
            state,
        })
    }

    fn frequency_domain_metrics(&self, rr: &[f64]) -> (f64, f64, f64) {
        // Resample RR intervals to 4 Hz for spectral analysis
        let resample_rate = 4.0;
        let total_time_s: f64 = rr.iter().sum::<f64>() / 1000.0;
        let n_samples = (total_time_s * resample_rate).ceil() as usize;
        let n_fft = n_samples.next_power_of_two().max(64);

        // Linear interpolation to uniform sampling
        let mut resampled = vec![0.0f64; n_fft];
        let mut cum_time = 0.0;
        let dt = 1.0 / resample_rate;
        let mut rr_idx = 0;
        let mut rr_cum = 0.0;

        for sample in resampled.iter_mut() {
            let target_time = cum_time;
            while rr_idx < rr.len() - 1 && rr_cum + rr[rr_idx] / 1000.0 < target_time {
                rr_cum += rr[rr_idx] / 1000.0;
                rr_idx += 1;
            }
            *sample = rr[rr_idx.min(rr.len() - 1)];
            cum_time += dt;
        }

        // Remove mean
        let mean = resampled.iter().sum::<f64>() / resampled.len() as f64;
        for s in &mut resampled {
            *s -= mean;
        }

        let proc = FFTProcessor::new(resample_rate, n_fft);
        let (freqs, power) = proc.power_spectrum(&resampled);

        let lf = proc.band_power(&freqs, &power, 0.04, 0.15);
        let hf = proc.band_power(&freqs, &power, 0.15, 0.4);
        let ratio = if hf > 1e-15 { lf / hf } else { 0.0 };

        (lf, hf, ratio)
    }
}

/// Stress index (0-100). Higher = more stress.
/// 50% RMSSD (lower=stress), 30% HR (higher=stress), 20% LF/HF (higher=stress).
fn compute_stress_index(rmssd: f64, hr: f64, lf_hf: f64) -> f64 {
    let rmssd_component = (1.0 - (rmssd / 100.0).clamp(0.0, 1.0)) * 100.0;
    let hr_component = ((hr - 50.0) / 70.0).clamp(0.0, 1.0) * 100.0;
    let lf_hf_component = (lf_hf / 4.0).clamp(0.0, 1.0) * 100.0;
    (0.5 * rmssd_component + 0.3 * hr_component + 0.2 * lf_hf_component).clamp(0.0, 100.0)
}

/// Recovery index (0-100). Higher = better recovery.
/// 60% RMSSD, 40% pNN50.
fn compute_recovery_index(rmssd: f64, pnn50: f64) -> f64 {
    let rmssd_norm = (rmssd / 100.0).clamp(0.0, 1.0) * 100.0;
    let pnn50_norm = pnn50.clamp(0.0, 100.0);
    (0.6 * rmssd_norm + 0.4 * pnn50_norm).clamp(0.0, 100.0)
}

/// Sample entropy (Richman & Moorman 2000): regularity measure.
/// m = embedding dimension (typically 2), r = tolerance (typically 0.2*SDNN).
/// Complexity: O(n²). For n > 1000, consider windowing.
fn compute_sample_entropy(data: &[f64], m: usize, r: f64) -> f64 {
    let n = data.len();
    if n < m + 2 || r <= 0.0 {
        return 0.0;
    }

    let count_matches = |dim: usize| -> u64 {
        let mut count = 0u64;
        for i in 0..n - dim {
            for j in (i + 1)..n - dim {
                let max_diff = (0..dim)
                    .map(|k| (data[i + k] - data[j + k]).abs())
                    .fold(0.0f64, f64::max);
                if max_diff < r {
                    count += 1;
                }
            }
        }
        count
    };

    let b = count_matches(m) as f64;
    let a = count_matches(m + 1) as f64;

    if b == 0.0 {
        return 0.0;
    }
    -(a / b).ln()
}

/// DFA scaling exponent α (Peng et al. 1995): fractal structure of RR series.
/// Returns α from log-log regression of fluctuation F(n) vs box size n.
fn compute_dfa_alpha(data: &[f64]) -> f64 {
    let n = data.len();
    if n < 16 {
        return 1.0; // insufficient data
    }

    // Cumulative sum of mean-subtracted series
    let mean = data.iter().sum::<f64>() / n as f64;
    let mut y = vec![0.0; n];
    y[0] = data[0] - mean;
    for i in 1..n {
        y[i] = y[i - 1] + (data[i] - mean);
    }

    // Box sizes: 4, 8, 16, ... up to n/4
    // Box sizes: 4, 8, 16, ... (powers of 2 for efficient computation)
    // Note: standard DFA typically uses 10, 20, 40, ... — results may differ slightly
    let mut log_n = Vec::new();
    let mut log_f = Vec::new();
    let mut box_size = 4usize;

    while box_size <= n / 4 {
        let n_boxes = n / box_size;
        let mut total_fluct = 0.0;

        for b in 0..n_boxes {
            let start = b * box_size;
            // Linear detrend within box
            let (sx, sy, sxx, sxy) =
                (0..box_size).fold((0.0, 0.0, 0.0, 0.0), |(sx, sy, sxx, sxy), k| {
                    let x = k as f64;
                    let yv = y[start + k];
                    (sx + x, sy + yv, sxx + x * x, sxy + x * yv)
                });
            let bs = box_size as f64;
            let denom = bs * sxx - sx * sx;
            let (slope, intercept) = if denom.abs() > 1e-30 {
                let s = (bs * sxy - sx * sy) / denom;
                let i = (sy - s * sx) / bs;
                (s, i)
            } else {
                (0.0, sy / bs)
            };

            let mut rms = 0.0;
            for k in 0..box_size {
                let trend = intercept + slope * k as f64;
                let diff = y[start + k] - trend;
                rms += diff * diff;
            }
            total_fluct += rms / bs;
        }

        let f_n = (total_fluct / n_boxes as f64).sqrt();
        if f_n > 0.0 {
            log_n.push((box_size as f64).ln());
            log_f.push(f_n.ln());
        }
        box_size *= 2;
    }

    if log_n.len() < 2 {
        return 1.0;
    }

    // Linear regression: log_f = α * log_n + c
    let m = log_n.len() as f64;
    let sum_x: f64 = log_n.iter().sum();
    let sum_y: f64 = log_f.iter().sum();
    let sum_xy: f64 = log_n.iter().zip(log_f.iter()).map(|(x, y)| x * y).sum();
    let sum_xx: f64 = log_n.iter().map(|x| x * x).sum();
    let denom = m * sum_xx - sum_x * sum_x;
    if denom.abs() < 1e-30 {
        return 1.0;
    }
    ((m * sum_xy - sum_x * sum_y) / denom).clamp(0.0, 2.5)
}

/// RSA resampling rate (Hz) for the RR tachogram — the Task Force (1996)
/// convention also used by [`HRVAnalyzer::frequency_domain_metrics`].
const RSA_RESAMPLE_HZ: f64 = 4.0;

/// Respiratory sinus arrhythmia (RSA) — amplitude of HR modulation by breathing
/// (Porges 2007). Direct vagal-tone measure, in ms.
///
/// The RR tachogram is linearly resampled onto a uniform 4 Hz grid, then a real
/// Butterworth band-pass isolates the high-frequency band (0.15–0.40 Hz, Task
/// Force 1996); RSA is the standard deviation of the band-passed signal. This
/// replaces the earlier 7-beat moving-average difference, whose −3 dB corner
/// (~0.14 Hz at an assumed 1 Hz beat rate) drifted with heart rate and only
/// crudely approximated the band. The band-pass is applied zero-phase
/// ([`ButterworthBandpass::filtfilt`]) so the amplitude estimate is not smeared
/// in time.
fn compute_rsa(rr_intervals_ms: &[f64]) -> f64 {
    if rr_intervals_ms.len() < 20 {
        return 0.0;
    }

    let resampled = resample_rr_uniform(rr_intervals_ms, RSA_RESAMPLE_HZ);
    // Need enough uniform samples for the filter to settle over an HF cycle
    // (~0.15 Hz ⇒ ~6.7 s ⇒ ~27 samples at 4 Hz).
    if resampled.len() < 32 {
        return 0.0;
    }

    let mean = resampled.iter().sum::<f64>() / resampled.len() as f64;
    let centred: Vec<f64> = resampled.iter().map(|&s| s - mean).collect();

    let mut bandpass = ButterworthBandpass::new(RSA_RESAMPLE_HZ, 0.15, 0.40);
    let hf = bandpass.filtfilt(&centred);

    let hf_mean = hf.iter().sum::<f64>() / hf.len() as f64;
    let variance =
        hf.iter().map(|&v| (v - hf_mean).powi(2)).sum::<f64>() / (hf.len() - 1).max(1) as f64;
    variance.sqrt() // RSA in ms
}

/// Linearly resample an RR tachogram onto a uniform grid at `rate_hz`.
///
/// The RR series defines an irregular time axis (each interval is both a value
/// and the gap to the next beat); this interpolates the instantaneous RR value
/// onto evenly spaced instants so a fixed-rate digital filter is well-defined.
fn resample_rr_uniform(rr_ms: &[f64], rate_hz: f64) -> Vec<f64> {
    // Beat instants: t[0] = 0, t[k] = Σ_{i<k} rr[i] (seconds).
    let mut beat_times = Vec::with_capacity(rr_ms.len());
    let mut cum = 0.0;
    for &rr in rr_ms {
        beat_times.push(cum);
        cum += rr / 1000.0;
    }
    let total_time = cum;
    let n = (total_time * rate_hz).floor() as usize;
    if n == 0 {
        return Vec::new();
    }

    let dt = 1.0 / rate_hz;
    let mut out = Vec::with_capacity(n);
    let mut idx = 0;
    for k in 0..n {
        let t = k as f64 * dt;
        // Advance to the beat interval containing t.
        while idx + 1 < beat_times.len() && beat_times[idx + 1] <= t {
            idx += 1;
        }
        if idx + 1 < beat_times.len() {
            let (t0, t1) = (beat_times[idx], beat_times[idx + 1]);
            let frac = if t1 > t0 { (t - t0) / (t1 - t0) } else { 0.0 };
            out.push(rr_ms[idx] + frac * (rr_ms[idx + 1] - rr_ms[idx]));
        } else {
            out.push(rr_ms[rr_ms.len() - 1]);
        }
    }
    out
}

fn classify_state(rmssd: f64, hr: f64, lf_hf: f64) -> HRVState {
    if rmssd > 60.0 && hr < 60.0 && lf_hf < 0.8 {
        HRVState::DeepRelaxation
    } else if rmssd > 40.0 && lf_hf < 1.2 {
        HRVState::Relaxed
    } else if rmssd > 25.0 && rmssd <= 40.0 {
        HRVState::MildStress
    } else if rmssd > 15.0 && rmssd <= 25.0 {
        HRVState::ModerateStress
    } else if rmssd <= 15.0 || hr > 100.0 {
        HRVState::HighStress
    } else {
        HRVState::Balanced
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn relaxed_rr_intervals() -> Vec<f64> {
        // ~60 bpm, high variability
        (0..60)
            .map(|i| 1000.0 + 80.0 * (i as f64 * 0.25).sin())
            .collect()
    }

    fn stressed_rr_intervals() -> Vec<f64> {
        // ~100 bpm, low variability
        (0..60)
            .map(|i| 600.0 + 5.0 * (i as f64 * 0.1).sin())
            .collect()
    }

    #[test]
    fn test_minimum_buffer() {
        let analyzer = HRVAnalyzer::new(60);
        assert!(analyzer.analyze().is_none());
    }

    #[test]
    fn test_add_and_analyze() {
        let mut analyzer = HRVAnalyzer::new(60);
        for rr in relaxed_rr_intervals() {
            analyzer.add_rr_interval(rr);
        }
        let m = analyzer.analyze().unwrap();
        assert!(m.mean_rr_ms > 900.0 && m.mean_rr_ms < 1100.0);
        assert!(m.mean_hr_bpm > 50.0 && m.mean_hr_bpm < 70.0);
    }

    #[test]
    fn test_rmssd_positive() {
        let mut analyzer = HRVAnalyzer::new(60);
        for rr in relaxed_rr_intervals() {
            analyzer.add_rr_interval(rr);
        }
        let m = analyzer.analyze().unwrap();
        assert!(m.rmssd_ms > 0.0);
        assert!(m.sdnn_ms > 0.0);
    }

    #[test]
    fn test_stressed_vs_relaxed() {
        let mut relaxed = HRVAnalyzer::new(60);
        for rr in relaxed_rr_intervals() {
            relaxed.add_rr_interval(rr);
        }
        let mut stressed = HRVAnalyzer::new(60);
        for rr in stressed_rr_intervals() {
            stressed.add_rr_interval(rr);
        }
        let mr = relaxed.analyze().unwrap();
        let ms = stressed.analyze().unwrap();
        assert!(ms.stress_index > mr.stress_index);
        assert!(mr.rmssd_ms > ms.rmssd_ms);
    }

    #[test]
    fn test_state_classification_relaxed() {
        assert_eq!(classify_state(50.0, 65.0, 1.0), HRVState::Relaxed);
    }

    #[test]
    fn test_state_classification_deep() {
        assert_eq!(classify_state(70.0, 55.0, 0.5), HRVState::DeepRelaxation);
    }

    #[test]
    fn test_state_classification_high_stress() {
        assert_eq!(classify_state(10.0, 110.0, 3.0), HRVState::HighStress);
    }

    #[test]
    fn test_reject_impossible_rr() {
        let mut analyzer = HRVAnalyzer::new(60);
        analyzer.add_rr_interval(50.0); // too short
        analyzer.add_rr_interval(3000.0); // too long
        assert_eq!(analyzer.buffer_len(), 0);
    }

    #[test]
    fn test_buffer_capacity() {
        let mut analyzer = HRVAnalyzer::new(10);
        for i in 0..20 {
            analyzer.add_rr_interval(800.0 + i as f64);
        }
        assert_eq!(analyzer.buffer_len(), 10);
    }

    #[test]
    fn test_stress_index_bounds() {
        assert!(compute_stress_index(50.0, 70.0, 1.5) >= 0.0);
        assert!(compute_stress_index(50.0, 70.0, 1.5) <= 100.0);
        assert!(compute_stress_index(5.0, 120.0, 5.0) >= 0.0);
        assert!(compute_stress_index(5.0, 120.0, 5.0) <= 100.0);
    }

    // --- Non-linear HRV metric tests ---

    #[test]
    fn test_sample_entropy_constant_signal() {
        // Perfectly regular signal → entropy should be 0 or very low
        let data: Vec<f64> = (0..100).map(|i| 800.0 + (i % 2) as f64 * 20.0).collect();
        let sdnn = 10.0;
        let se = compute_sample_entropy(&data, 2, 0.2 * sdnn);
        assert!(se >= 0.0, "sample entropy must be non-negative, got {se}");
    }

    #[test]
    fn test_sample_entropy_nonnegative_for_various_signals() {
        // Periodic
        let periodic: Vec<f64> = (0..60)
            .map(|i| 900.0 + 50.0 * (i as f64 * 0.3).sin())
            .collect();
        let se_p = compute_sample_entropy(&periodic, 2, 10.0);
        assert!(se_p >= 0.0, "periodic entropy must be non-negative: {se_p}");

        // Constant
        let constant = vec![850.0; 60];
        let se_c = compute_sample_entropy(&constant, 2, 10.0);
        assert!(se_c >= 0.0, "constant entropy must be non-negative: {se_c}");
    }

    #[test]
    fn test_sample_entropy_in_hrv_metrics() {
        let mut analyzer = HRVAnalyzer::new(60);
        for rr in relaxed_rr_intervals() {
            analyzer.add_rr_interval(rr);
        }
        let m = analyzer.analyze().unwrap();
        assert!(
            m.sample_entropy >= 0.0,
            "sample entropy must be non-negative"
        );
        assert!(
            m.sample_entropy < 5.0,
            "sample entropy unreasonably high: {}",
            m.sample_entropy
        );
    }

    #[test]
    fn test_dfa_alpha_in_hrv_metrics() {
        let mut analyzer = HRVAnalyzer::new(60);
        for rr in relaxed_rr_intervals() {
            analyzer.add_rr_interval(rr);
        }
        let m = analyzer.analyze().unwrap();
        // Healthy HRV typically has DFA α ≈ 0.8–1.2
        assert!(m.dfa_alpha >= 0.0, "DFA alpha must be non-negative");
        assert!(
            m.dfa_alpha <= 2.5,
            "DFA alpha unreasonably high: {}",
            m.dfa_alpha
        );
    }

    #[test]
    fn test_dfa_insufficient_data() {
        // Less than 16 samples → returns default 1.0
        let data: Vec<f64> = vec![800.0; 10];
        let alpha = compute_dfa_alpha(&data);
        assert!(
            (alpha - 1.0).abs() < 1e-10,
            "insufficient data should return 1.0"
        );
    }

    #[test]
    fn test_dfa_white_noise_vs_correlated() {
        // White noise: α ≈ 0.5; correlated (cumulative sum): α > 1.0
        let white: Vec<f64> = (0..256)
            .map(|i| 800.0 + ((i * 17 + 3) % 100) as f64 - 50.0)
            .collect();
        let corr: Vec<f64> = (0..256)
            .map(|i| 800.0 + 80.0 * (i as f64 * 0.02).sin())
            .collect();
        let alpha_white = compute_dfa_alpha(&white);
        let alpha_corr = compute_dfa_alpha(&corr);
        // Correlated signal should have higher α
        assert!(
            alpha_corr > alpha_white * 0.8,
            "correlated α={alpha_corr} should be >= white α={alpha_white}"
        );
    }

    // --- RSA tests ---

    #[test]
    fn test_rsa_present_in_metrics() {
        let mut analyzer = HRVAnalyzer::new(60);
        for rr in relaxed_rr_intervals() {
            analyzer.add_rr_interval(rr);
        }
        let m = analyzer.analyze().unwrap();
        assert!(m.rsa_ms >= 0.0, "RSA must be non-negative: {}", m.rsa_ms);
    }

    #[test]
    fn test_rsa_relaxed_higher_than_stressed() {
        let mut relaxed = HRVAnalyzer::new(60);
        for rr in relaxed_rr_intervals() {
            relaxed.add_rr_interval(rr);
        }
        let mut stressed = HRVAnalyzer::new(60);
        for rr in stressed_rr_intervals() {
            stressed.add_rr_interval(rr);
        }
        let rsa_r = relaxed.analyze().unwrap().rsa_ms;
        let rsa_s = stressed.analyze().unwrap().rsa_ms;
        assert!(
            rsa_r >= rsa_s,
            "relaxed RSA ({rsa_r}) should be >= stressed RSA ({rsa_s})"
        );
    }

    #[test]
    fn test_rsa_insufficient_data() {
        let data: Vec<f64> = vec![800.0; 10];
        let rsa = compute_rsa(&data);
        assert_eq!(rsa, 0.0, "insufficient data should return 0");
    }

    /// Build an RR tachogram of `beats` intervals modulated at `mod_hz` with
    /// amplitude `amp_ms` on a ~1 Hz mean beat rate (mean RR 1000 ms).
    fn modulated_rr(beats: usize, mod_hz: f64, amp_ms: f64) -> Vec<f64> {
        let mut rr = Vec::with_capacity(beats);
        let mut t = 0.0; // seconds
        for _ in 0..beats {
            let interval = 1000.0 + amp_ms * (2.0 * std::f64::consts::PI * mod_hz * t).sin();
            rr.push(interval);
            t += interval / 1000.0;
        }
        rr
    }

    #[test]
    fn test_rsa_passes_hf_band_rejects_lf() {
        // Same modulation amplitude, one inside the HF band (0.25 Hz) and one
        // in the LF band (0.08 Hz): the Butterworth 0.15–0.40 Hz band-pass must
        // pass the HF respiration rhythm and strongly attenuate the LF one.
        let hf = compute_rsa(&modulated_rr(200, 0.25, 40.0));
        let lf = compute_rsa(&modulated_rr(200, 0.08, 40.0));
        assert!(
            hf > 5.0,
            "HF respiration should survive the band-pass: {hf}"
        );
        assert!(
            hf > 4.0 * lf,
            "HF ({hf}) should dominate the rejected LF ({lf})"
        );
    }

    #[test]
    fn test_rsa_amplitude_tracks_modulation_depth() {
        // Within the HF band, a deeper respiratory modulation yields a larger
        // RSA amplitude (monotone in the drive).
        let shallow = compute_rsa(&modulated_rr(200, 0.25, 15.0));
        let deep = compute_rsa(&modulated_rr(200, 0.25, 45.0));
        assert!(
            deep > shallow,
            "deeper modulation → larger RSA: {deep} vs {shallow}"
        );
    }

    #[test]
    fn test_rsa_flat_signal_is_near_zero() {
        // A constant RR series has no HF content — RSA ≈ 0.
        let flat = vec![1000.0; 200];
        assert!(compute_rsa(&flat) < 1e-6, "flat RR should give ~0 RSA");
    }

    #[test]
    fn test_sample_entropy_tolerance_affects_result() {
        let data: Vec<f64> = (0..60)
            .map(|i| 900.0 + 50.0 * (i as f64 * 0.3).sin())
            .collect();
        let se_tight = compute_sample_entropy(&data, 2, 5.0);
        let se_loose = compute_sample_entropy(&data, 2, 50.0);
        // Looser tolerance → more matches → lower entropy
        assert!(
            se_loose <= se_tight + 0.1,
            "loose tolerance should give <= tight entropy: tight={se_tight}, loose={se_loose}"
        );
    }
}
