// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Voice Analysis

//! Single-frame voice descriptors: YIN pitch, jitter, shimmer and HNR-like autocorrelation.

/// YIN absolute threshold on the cumulative-mean-normalised difference
/// (de Cheveigné & Kawahara 2002, §III.D): the first dip below this is taken as
/// the period, biasing towards the fundamental over its sub-octaves.
const YIN_THRESHOLD: f64 = 0.15;

/// Above this CMNDF value even the best candidate is too aperiodic to be a
/// pitch — the frame is treated as unvoiced (contract: `None`).
const YIN_UNVOICED_CUTOFF: f64 = 0.5;

/// Estimate one-frame fundamental frequency in Hz with YIN.
///
/// For finite samples, positive finite rate and ordered positive Hz bounds,
/// uses a fixed difference-function window, cumulative mean normalisation,
/// first local dip below 0.15 and parabolic refinement. If no dip qualifies,
/// uses the best candidate only when its value≤0.5; otherwise returns None.
///
/// Also returns None for <2 samples, min_hz≤0, max_hz≤min_hz, a lag interval
/// that does not fit the frame or a difference window<2 samples. No general
/// finite/rate validation occurs, and refined pitch is not clamped to the
/// requested bounds. This is single-frame YIN, without pYIN/HMM smoothing.
///
/// ```
/// use fluctara_signal::voice_analysis::detect_pitch;
/// let samples: Vec<_> = (0..2000)
///     .map(|i| (std::f64::consts::TAU * 220.0 * i as f64 / 8000.0).sin())
///     .collect();
/// let hz = detect_pitch(&samples, 8000.0, 80.0, 500.0).unwrap();
/// assert!((hz - 220.0).abs() < 1.0);
/// assert!(detect_pitch(&vec![0.0; 2000], 8000.0, 80.0, 500.0).is_none());
/// ```
pub fn detect_pitch(samples: &[f64], sample_rate: f64, min_hz: f64, max_hz: f64) -> Option<f64> {
    let n = samples.len();
    if n < 2 || min_hz <= 0.0 || max_hz <= min_hz {
        return None;
    }
    let min_lag = ((sample_rate / max_hz).floor() as usize).max(1);
    let max_lag = (sample_rate / min_hz).ceil() as usize;
    if max_lag >= n || min_lag > max_lag {
        return None;
    }

    // Integration window fixed across lags (so d(τ) is comparable): every term
    // x[i+τ] with i < window and τ ≤ max_lag stays in bounds.
    let window = n - max_lag;
    if window < 2 {
        return None;
    }

    // 1. Squared difference function d(τ).
    let mut d = vec![0.0f64; max_lag + 1];
    for (tau, d_tau) in d.iter_mut().enumerate().skip(1) {
        let mut sum = 0.0;
        for i in 0..window {
            let diff = samples[i] - samples[i + tau];
            sum += diff * diff;
        }
        *d_tau = sum;
    }

    // 2. Cumulative mean normalised difference d'(τ) (d'(0) = 1).
    let mut cmnd = vec![1.0f64; max_lag + 1];
    let mut running = 0.0;
    for tau in 1..=max_lag {
        running += d[tau];
        cmnd[tau] = if running > 1e-15 {
            d[tau] * tau as f64 / running
        } else {
            1.0
        };
    }

    // 3. Absolute threshold: first τ ≥ min_lag dipping below the threshold,
    //    descended to the local minimum of that dip.
    let mut best_tau = 0usize;
    let mut tau = min_lag;
    while tau <= max_lag {
        if cmnd[tau] < YIN_THRESHOLD {
            while tau < max_lag && cmnd[tau + 1] < cmnd[tau] {
                tau += 1;
            }
            best_tau = tau;
            break;
        }
        tau += 1;
    }

    // No dip crossed the threshold — fall back to the global minimum, and treat
    // a still-high value as unvoiced.
    if best_tau == 0 {
        let mut min_val = f64::INFINITY;
        for (t, &c) in cmnd.iter().enumerate().take(max_lag + 1).skip(min_lag) {
            if c < min_val {
                min_val = c;
                best_tau = t;
            }
        }
        if best_tau == 0 || cmnd[best_tau] > YIN_UNVOICED_CUTOFF {
            return None;
        }
    }

    // 4. Parabolic interpolation of the minimum for sub-sample precision.
    let refined = parabolic_minimum(&cmnd, best_tau);
    if refined <= 0.0 {
        return None;
    }
    Some(sample_rate / refined)
}

/// Sub-sample location of a local minimum of `y` near integer index `tau`, by
/// fitting a parabola through `(tau−1, tau, tau+1)`. Falls back to `tau` at the
/// array edges or when the three points are collinear.
fn parabolic_minimum(y: &[f64], tau: usize) -> f64 {
    if tau == 0 || tau + 1 >= y.len() {
        return tau as f64;
    }
    let (s0, s1, s2) = (y[tau - 1], y[tau], y[tau + 1]);
    let denom = s0 + s2 - 2.0 * s1;
    if denom.abs() < 1e-15 {
        return tau as f64;
    }
    tau as f64 + 0.5 * (s0 - s2) / denom
}

/// Mean adjacent absolute period difference divided by mean period.
///
/// Periods are seconds (any consistent positive scale cancels).
/// Fewer than two values or mean<1e-15 returns 0. The ratio is not clamped
/// to 0–1; callers supply finite positive periods and interpret missing cycles.
pub fn jitter(periods: &[f64]) -> f64 {
    if periods.len() < 2 {
        return 0.0;
    }
    let mean_period = periods.iter().sum::<f64>() / periods.len() as f64;
    if mean_period < 1e-15 {
        return 0.0;
    }
    let abs_diffs: f64 = periods.windows(2).map(|w| (w[1] - w[0]).abs()).sum();
    abs_diffs / ((periods.len() - 1) as f64 * mean_period)
}

/// Mean adjacent absolute peak-amplitude difference divided by mean amplitude.
///
/// Supply finite positive cycle peaks in consistent units. Fewer than two
/// values or mean<1e-15 returns 0. The dimensionless ratio is not clamped to 0–1.
pub fn shimmer(amplitudes: &[f64]) -> f64 {
    if amplitudes.len() < 2 {
        return 0.0;
    }
    let mean_amp = amplitudes.iter().sum::<f64>() / amplitudes.len() as f64;
    if mean_amp < 1e-15 {
        return 0.0;
    }
    let abs_diffs: f64 = amplitudes.windows(2).map(|w| (w[1] - w[0]).abs()).sum();
    abs_diffs / ((amplitudes.len() - 1) as f64 * mean_amp)
}

/// Autocorrelation-based HNR-like feature in dB using pitch search 75–500 Hz.
///
/// Returns 0 for no pitch, unusable lag or zero-lag energy<1e-15.
/// Uses the truncated inferred period, clamps correlation/energy to±0.999,
/// then reports `10*log10(abs(r/(1-r)))`. It is uncalibrated, can be negative
/// or −infinity, and zero is not a guaranteed measured signal/noise ratio.
/// No mean subtraction or clinical inference is performed.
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

/// Descriptive one-frame voice features, without disease or identity inference.
///
/// Pitch/HNR use YIN 75–500 Hz; jitter/shimmer use positive-going zero crossings,
/// not individually qualified vocal-fold periods.
pub struct VoiceBiomarkers {
    /// YIN frequency in Hz, or None for rejected/unvoiced/insufficient frames.
    pub pitch_hz: Option<f64>,
    /// Unclamped ratio of zero-crossing period differences to mean period.
    pub jitter_relative: f64,
    /// Unclamped ratio of between-crossing peak differences to mean peak.
    pub shimmer_relative: f64,
    /// HNR-like autocorrelation feature in dB, with zero/unvoiced and nonfinite boundaries from hnr.
    pub hnr_db: f64,
}

/// Compute pitch/HNR and positive-going-crossing period/peak summaries.
///
/// Rate is Hz; caller supplies finite samples and a positive finite rate.
/// Incomplete edge cycles are omitted. Too few periods/peaks returns zero
/// jitter/shimmer, and absent pitch retains None. There is no amplitude
/// normalisation, multi-frame tracking or health calibration.
///
/// ```
/// use fluctara_signal::voice_analysis::analyze_voice;
/// let samples: Vec<_> = (0..3200)
///     .map(|i| (std::f64::consts::TAU * 150.0 * i as f64 / 16000.0).sin())
///     .collect();
/// let features = analyze_voice(&samples, 16000.0);
/// assert!((features.pitch_hz.unwrap() - 150.0).abs() < 2.0);
/// assert!(features.jitter_relative < 0.02);
/// assert!(features.hnr_db > 10.0);
/// ```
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
    use std::f64::consts::PI;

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
    fn test_yin_subsample_accuracy() {
        // YIN's parabolic interpolation resolves a period between samples: a
        // 220 Hz tone at 8 kHz (period 36.36 samples) is caught far tighter
        // than the ±1-sample integer-lag error (~6 Hz at this lag).
        let wave = sine_wave(220.0, 8000.0, 0.25);
        let f0 = detect_pitch(&wave, 8000.0, 80.0, 500.0).unwrap();
        assert!(
            (f0 - 220.0).abs() < 1.0,
            "sub-sample precision expected, got {f0}"
        );
    }

    #[test]
    fn test_yin_prefers_fundamental_over_harmonic() {
        // A tone with a strong second harmonic: the CMNDF must pick the
        // fundamental (200 Hz), not the octave (400 Hz) — the octave error
        // plain autocorrelation is prone to.
        let sr = 16000.0;
        let n = (sr * 0.25) as usize;
        let wave: Vec<f64> = (0..n)
            .map(|i| {
                let t = i as f64 / sr;
                (2.0 * PI * 200.0 * t).sin() + 0.8 * (2.0 * PI * 400.0 * t).sin()
            })
            .collect();
        let f0 = detect_pitch(&wave, sr, 80.0, 500.0).unwrap();
        assert!(
            (f0 - 200.0).abs() < 4.0,
            "expected fundamental ~200Hz, got {f0}"
        );
    }

    #[test]
    fn test_yin_white_noise_is_unvoiced() {
        // Aperiodic noise has no CMNDF dip below the cutoff → None.
        let mut seed: u64 = 1;
        let noise: Vec<f64> = (0..4000)
            .map(|_| {
                seed = seed
                    .wrapping_mul(6364136223846793005)
                    .wrapping_add(1442695040888963407);
                ((seed >> 11) as f64) / ((1u64 << 53) as f64) - 0.5
            })
            .collect();
        assert!(detect_pitch(&noise, 16000.0, 80.0, 500.0).is_none());
    }

    #[test]
    fn test_yin_rejects_degenerate_ranges() {
        let wave = sine_wave(200.0, 16000.0, 0.1);
        assert!(detect_pitch(&wave, 16000.0, 0.0, 500.0).is_none());
        assert!(detect_pitch(&wave, 16000.0, 500.0, 80.0).is_none());
        assert!(detect_pitch(&[0.1, 0.2], 16000.0, 80.0, 500.0).is_none());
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
