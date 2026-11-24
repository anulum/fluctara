// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Pac

//! Phase-Amplitude Coupling (PAC) via mean vector length.
//!
//! Canolty et al. (Nature Neuroscience 2006): theta (4–8 Hz) organises
//! temporal windows; gamma (30–100 Hz) carries local computation.
//! Modulation index = |mean(gamma_amp * exp(i*theta_phase))|.

use fluctara_signal::fft::FFTProcessor;
use num_complex::Complex64;

/// PAC measurement result.
#[derive(Debug, Clone)]
pub struct PACResult {
    /// `|mean(gamma_amplitude · e^{i·theta_phase})|`, rounded to four decimals.
    ///
    /// This is Canolty's **raw** modulation index, so it carries the scale of
    /// the gamma amplitude: it grows with signal amplitude and is comparable
    /// only between recordings on the same scale. No surrogate distribution is
    /// computed here, so a non-zero value is not a significant one — even
    /// uncoupled noise gives a positive index.
    pub modulation_index: f64,
    /// The theta phase at which gamma amplitude concentrates, in radians on
    /// `(−π, π]`, rounded to four decimals. Meaningful only to the extent that
    /// `modulation_index` is: when coupling is absent this is the direction of
    /// a sum of noise.
    pub preferred_phase: f64,
    /// `modulation_index × 10`, capped at 1.
    ///
    /// A presentation-facing rescaling with no reference behind the factor of
    /// ten, kept because callers display it. It is not a normalised PAC
    /// statistic and reaching 1 means the raw index passed 0.1, not that
    /// coupling is complete.
    pub coupling_strength: f64,
    /// Mean squared magnitude of the theta-band analytic signal, rounded to two
    /// decimals, in the square of the input's units.
    pub theta_power: f64,
    /// Mean squared magnitude of the gamma-band analytic signal, on the same
    /// convention as `theta_power`.
    pub gamma_power: f64,
}

/// Measure phase-amplitude coupling between two bands of one EEG channel.
///
/// The band signals are isolated by zeroing the spectrum outside each band and
/// inverting — a brick-wall filter, which rings; a band edge placed on real
/// signal spreads it across the window rather than removing it. `sample_rate` is
/// in hertz and both bands are `(low, high)` in hertz; neither is checked
/// against the Nyquist limit or against the other.
///
/// Fewer than eight samples, a non-positive or non-finite `sample_rate`, or any
/// non-finite sample or band edge return an all-zero result rather than an
/// error, so a caller that does not check its own input cannot distinguish "no
/// coupling" from "not enough or invalid data".
///
/// The result summarises one channel of one recording. It is not evidence of a
/// cognitive state, and it carries no correction for the multiple comparisons a
/// band search performs.
pub fn measure_pac(
    eeg_data: &[f64],
    sample_rate: f64,
    theta_band: (f64, f64),
    gamma_band: (f64, f64),
) -> PACResult {
    let n = eeg_data.len();
    if n < 8
        || !sample_rate.is_finite()
        || sample_rate <= 0.0
        || !eeg_data.iter().all(|sample| sample.is_finite())
        || !theta_band.0.is_finite()
        || !theta_band.1.is_finite()
        || !gamma_band.0.is_finite()
        || !gamma_band.1.is_finite()
    {
        return PACResult {
            modulation_index: 0.0,
            preferred_phase: 0.0,
            coupling_strength: 0.0,
            theta_power: 0.0,
            gamma_power: 0.0,
        };
    }

    let fft_size = n.next_power_of_two();
    let proc = FFTProcessor::new(sample_rate, fft_size);

    let mut spectrum = vec![Complex64::new(0.0, 0.0); fft_size];
    for (i, &val) in eeg_data.iter().enumerate() {
        spectrum[i] = Complex64::new(val, 0.0);
    }
    proc.fft_in_place(&mut spectrum);

    // let _freq_res = sample_rate / fft_size as f64;

    let theta_analytic = extract_analytic(&proc, &spectrum, theta_band.0, theta_band.1);
    let gamma_analytic = extract_analytic(&proc, &spectrum, gamma_band.0, gamma_band.1);

    let mut z_sum = Complex64::new(0.0, 0.0);
    let mut theta_power_sum = 0.0;
    let mut gamma_power_sum = 0.0;

    for i in 0..n {
        let t_z = theta_analytic[i];
        let g_z = gamma_analytic[i];

        let t_norm = t_z.norm();
        let g_norm = g_z.norm();

        // modulation = mean( g_amp * exp(i * t_phase) )
        // exp(i * arg(t_z)) = t_z / t_norm
        if t_norm > 1e-12 {
            z_sum += t_z * (g_norm / t_norm);
        }

        theta_power_sum += t_z.norm_sqr();
        gamma_power_sum += g_z.norm_sqr();
    }

    let mi = (z_sum / n as f64).norm();
    let preferred_phase = z_sum.arg();
    let theta_power = theta_power_sum / n as f64;
    let gamma_power = gamma_power_sum / n as f64;

    PACResult {
        modulation_index: (mi * 10000.0).round() / 10000.0,
        preferred_phase: (preferred_phase * 10000.0).round() / 10000.0,
        coupling_strength: (mi * 10.0).min(1.0),
        theta_power: (theta_power * 100.0).round() / 100.0,
        gamma_power: (gamma_power * 100.0).round() / 100.0,
    }
}

fn extract_analytic(
    proc: &FFTProcessor,
    spectrum: &[Complex64],
    lo: f64,
    hi: f64,
) -> Vec<Complex64> {
    let fft_size = proc.window_size();
    let mut filtered = vec![Complex64::new(0.0, 0.0); fft_size];
    let freq_res = proc.sample_rate() / fft_size as f64;

    for i in 1..fft_size / 2 {
        let freq = i as f64 * freq_res;
        if freq >= lo && freq <= hi {
            filtered[i] = spectrum[i] * 2.0;
        }
    }
    if 0.0 >= lo && 0.0 <= hi {
        filtered[0] = spectrum[0];
    }

    proc.ifft_in_place(&mut filtered);
    filtered
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f64::consts::PI;

    fn coupled_signal(n: usize, sr: f64, theta_hz: f64, gamma_hz: f64) -> Vec<f64> {
        (0..n)
            .map(|i| {
                let t = i as f64 / sr;
                let theta = (2.0 * PI * theta_hz * t).sin();
                let gamma = (2.0 * PI * gamma_hz * t).sin();
                theta + 0.3 * gamma
            })
            .collect()
    }

    #[test]
    fn basic_pac() {
        let signal = coupled_signal(1024, 256.0, 6.0, 40.0);
        let result = measure_pac(&signal, 256.0, (4.0, 8.0), (30.0, 100.0));
        assert!(result.modulation_index >= 0.0);
        assert!(result.theta_power > 0.0);
        assert!(result.gamma_power > 0.0);
    }

    #[test]
    fn pure_theta_no_gamma() {
        let signal: Vec<f64> = (0..512)
            .map(|i| (2.0 * PI * 6.0 * i as f64 / 256.0).sin())
            .collect();
        let result = measure_pac(&signal, 256.0, (4.0, 8.0), (30.0, 100.0));
        assert!(result.gamma_power < 0.01);
    }

    #[test]
    fn empty_signal() {
        let result = measure_pac(&[], 256.0, (4.0, 8.0), (30.0, 100.0));
        assert_eq!(result.modulation_index, 0.0);
    }

    #[test]
    fn short_signal() {
        let result = measure_pac(&[0.1; 4], 256.0, (4.0, 8.0), (30.0, 100.0));
        assert_eq!(result.modulation_index, 0.0);
    }

    #[test]
    fn coupling_strength_clamped() {
        let signal = coupled_signal(1024, 256.0, 6.0, 40.0);
        let result = measure_pac(&signal, 256.0, (4.0, 8.0), (30.0, 100.0));
        assert!(result.coupling_strength <= 1.0);
        assert!(result.coupling_strength >= 0.0);
    }

    #[test]
    fn preferred_phase_in_range() {
        let signal = coupled_signal(1024, 256.0, 6.0, 40.0);
        let result = measure_pac(&signal, 256.0, (4.0, 8.0), (30.0, 100.0));
        assert!(result.preferred_phase >= -PI && result.preferred_phase <= PI);
    }

    #[test]
    fn non_positive_and_non_finite_inputs_return_zero() {
        let signal = coupled_signal(128, 256.0, 6.0, 40.0);
        for bad_sr in [0.0, -256.0, f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            let result = measure_pac(&signal, bad_sr, (4.0, 8.0), (30.0, 100.0));
            assert_eq!(result.modulation_index, 0.0);
            assert_eq!(result.theta_power, 0.0);
            assert_eq!(result.gamma_power, 0.0);
        }
        let mut with_nan = signal.clone();
        with_nan[10] = f64::NAN;
        let nan_res = measure_pac(&with_nan, 256.0, (4.0, 8.0), (30.0, 100.0));
        assert_eq!(nan_res.modulation_index, 0.0);
        assert_eq!(nan_res.theta_power, 0.0);
        let bad_band = measure_pac(&signal, 256.0, (f64::NAN, 8.0), (30.0, 100.0));
        assert_eq!(bad_band.modulation_index, 0.0);
        let huge_sr = measure_pac(&signal, 1e308, (4.0, 8.0), (30.0, 100.0));
        assert!(huge_sr.modulation_index.is_finite());
        assert!(huge_sr.preferred_phase.is_finite());
    }

    #[test]
    fn ifft_roundtrip() {
        let proc = FFTProcessor::new(256.0, 4);
        let mut data = vec![
            Complex64::new(1.0, 0.0),
            Complex64::new(2.0, 0.0),
            Complex64::new(3.0, 0.0),
            Complex64::new(4.0, 0.0),
        ];
        let original: Vec<Complex64> = data.clone();
        proc.fft_in_place(&mut data);
        proc.ifft_in_place(&mut data);
        for (a, b) in data.iter().zip(original.iter()) {
            assert!((a - b).norm() < 1e-10);
        }
    }
}
