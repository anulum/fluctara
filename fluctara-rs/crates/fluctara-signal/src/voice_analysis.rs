// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

//! Voice biomarker analysis: pitch detection, jitter, shimmer, HNR.

use std::f64::consts::PI;

/// Autocorrelation-based pitch detection (simplified YIN-style).
/// Returns estimated fundamental frequency in Hz, or None if unvoiced.
pub fn detect_pitch(samples: &[f64], sample_rate: f64, min_hz: f64, max_hz: f64) -> Option<f64> {
    if samples.len() < 2 {
        return None;
    }
    let min_lag = (sample_rate / max_hz) as usize;
    let max_lag = (sample_rate / min_hz) as usize;
    let n = samples.len();
    if max_lag >= n {
        return None;
    }

    // Compute normalized autocorrelation for each lag
    let lag_range = min_lag..=max_lag.min(n - 1);
    let mut corrs: Vec<f64> = Vec::with_capacity(lag_range.clone().count());
    for lag in lag_range.clone() {
        let mut sum = 0.0;
        let mut norm_x = 0.0;
        let mut norm_y = 0.0;
        for i in 0..(n - lag) {
            sum += samples[i] * samples[i + lag];
            norm_x += samples[i] * samples[i];
            norm_y += samples[i + lag] * samples[i + lag];
        }
        let denom = (norm_x * norm_y).sqrt();
        corrs.push(if denom > 1e-15 { sum / denom } else { 0.0 });
    }

    // Find first peak above threshold (fundamental, not harmonic)
    let threshold = 0.3;
    let mut best_lag = min_lag;
    let mut found = false;
    for i in 1..corrs.len().saturating_sub(1) {
        if corrs[i] > corrs[i - 1] && corrs[i] > corrs[i + 1] && corrs[i] > threshold {
            best_lag = min_lag + i;
            found = true;
            break;
        }
    }
    if !found {
        return None;
    }
    Some(sample_rate / best_lag as f64)
}

/// Jitter (pitch perturbation): mean absolute difference between consecutive periods.
/// Input: sequence of period durations in seconds. Returns relative jitter (0-1).
pub fn jitter(periods: &[f64]) -> f64 {
    if periods.len() < 2 {
        return 0.0;
    }
    let mean_period = periods.iter().sum::<f64>() / periods.len() as f64;
    if mean_period < 1e-15 {
        return 0.0;
    }
    let abs_diffs: f64 = periods
        .windows(2)
        .map(|w| (w[1] - w[0]).abs())
        .sum();
    abs_diffs / ((periods.len() - 1) as f64 * mean_period)
}

/// Shimmer (amplitude perturbation): mean absolute difference between consecutive peak amplitudes.
/// Input: sequence of peak amplitudes. Returns relative shimmer (0-1).
pub fn shimmer(amplitudes: &[f64]) -> f64 {
    if amplitudes.len() < 2 {
        return 0.0;
    }
    let mean_amp = amplitudes.iter().sum::<f64>() / amplitudes.len() as f64;
    if mean_amp < 1e-15 {
        return 0.0;
    }
    let abs_diffs: f64 = amplitudes
        .windows(2)
        .map(|w| (w[1] - w[0]).abs())
        .sum();
    abs_diffs / ((amplitudes.len() - 1) as f64 * mean_amp)
}

/// Harmonics-to-Noise Ratio (HNR) in dB.
/// Estimates harmonic energy vs noise energy from autocorrelation peak.
pub fn hnr(samples: &[f64], sample_rate: f64) -> f64 {
    let pitch = detect_pitch(samples, sample_rate, 75.0, 500.0);
    let lag = match pitch {
        Some(f0) => (sample_rate / f0) as usize,
        None => return 0.0,
    };

    let n = samples.len();
    if lag >= n {
        return 0.0;
    }

    let mut r0 = 0.0;
    let mut r_lag = 0.0;
    for i in 0..(n - lag) {
        r0 += samples[i] * samples[i];
        r_lag += samples[i] * samples[i + lag];
    }
    let count = (n - lag) as f64;
    r0 /= count;
    r_lag /= count;

    if r0 < 1e-15 {
        return 0.0;
    }
    let ratio = r_lag / r0;
    let ratio_clamped = ratio.clamp(-0.999, 0.999);
    10.0 * (ratio_clamped / (1.0 - ratio_clamped)).abs().log10()
}

/// Full voice biomarker analysis from raw audio samples.
pub struct VoiceBiomarkers {
    pub pitch_hz: Option<f64>,
    pub jitter_relative: f64,
    pub shimmer_relative: f64,
    pub hnr_db: f64,
}

pub fn analyze_voice(samples: &[f64], sample_rate: f64) -> VoiceBiomarkers {
    let pitch_hz = detect_pitch(samples, sample_rate, 75.0, 500.0);
    let hnr_db = hnr(samples, sample_rate);

    // Extract periods and amplitudes from zero crossings for jitter/shimmer
    let mut periods = Vec::new();
    let mut amplitudes = Vec::new();
    let mut last_crossing = 0usize;
    let mut max_amp = 0.0f64;

    for i in 1..samples.len() {
        if samples[i - 1] <= 0.0 && samples[i] > 0.0 {
            if last_crossing > 0 {
                let period = (i - last_crossing) as f64 / sample_rate;
                periods.push(period);
                amplitudes.push(max_amp);
            }
            last_crossing = i;
            max_amp = 0.0;
        }
        max_amp = max_amp.max(samples[i].abs());
    }

    VoiceBiomarkers {
        pitch_hz,
        jitter_relative: jitter(&periods),
        shimmer_relative: shimmer(&amplitudes),
        hnr_db,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sine_wave(freq: f64, sample_rate: f64, duration: f64) -> Vec<f64> {
        let n = (sample_rate * duration) as usize;
        (0..n)
            .map(|i| (2.0 * PI * freq * i as f64 / sample_rate).sin())
            .collect()
    }

    #[test]
    fn test_pitch_detection_440hz() {
        let wave = sine_wave(440.0, 44100.0, 0.2);
        let pitch = detect_pitch(&wave, 44100.0, 80.0, 500.0);
        assert!(pitch.is_some());
        let f0 = pitch.unwrap();
        assert!((f0 - 440.0).abs() < 10.0, "Expected ~440Hz, got {f0}");
    }

    #[test]
    fn test_pitch_detection_100hz() {
        let wave = sine_wave(100.0, 16000.0, 0.1);
        let pitch = detect_pitch(&wave, 16000.0, 80.0, 500.0);
        assert!(pitch.is_some());
        let f0 = pitch.unwrap();
        assert!((f0 - 100.0).abs() < 3.0, "Expected ~100Hz, got {f0}");
    }

    #[test]
    fn test_pitch_silence() {
        let silence = vec![0.0; 1600];
        assert!(detect_pitch(&silence, 16000.0, 80.0, 500.0).is_none());
    }

    #[test]
    fn test_jitter_stable() {
        let periods = vec![0.01, 0.01, 0.01, 0.01];
        assert_eq!(jitter(&periods), 0.0);
    }

    #[test]
    fn test_jitter_varying() {
        let periods = vec![0.01, 0.012, 0.01, 0.012];
        let j = jitter(&periods);
        assert!(j > 0.0 && j < 1.0);
    }

    #[test]
    fn test_shimmer_stable() {
        let amps = vec![1.0, 1.0, 1.0, 1.0];
        assert_eq!(shimmer(&amps), 0.0);
    }

    #[test]
    fn test_shimmer_varying() {
        let amps = vec![1.0, 0.8, 1.0, 0.8];
        let s = shimmer(&amps);
        assert!(s > 0.0 && s < 1.0);
    }

    #[test]
    fn test_hnr_clean_tone() {
        let wave = sine_wave(200.0, 16000.0, 0.1);
        let h = hnr(&wave, 16000.0);
        assert!(h > 10.0, "Clean tone should have high HNR, got {h}");
    }

    #[test]
    fn test_analyze_voice_full() {
        let wave = sine_wave(150.0, 16000.0, 0.2);
        let bio = analyze_voice(&wave, 16000.0);
        assert!(bio.pitch_hz.is_some());
        assert!(bio.hnr_db > 0.0);
    }
}
