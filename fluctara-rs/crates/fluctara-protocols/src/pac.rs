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

use num_complex::Complex64;
use std::f64::consts::PI;

/// PAC measurement result.
#[derive(Debug, Clone)]
pub struct PACResult {
    pub modulation_index: f64,
    pub preferred_phase: f64,
    pub coupling_strength: f64,
    pub theta_power: f64,
    pub gamma_power: f64,
}

/// Measure phase-amplitude coupling between theta and gamma bands.
///
/// Uses the Canolty mean vector length method:
/// 1. FFT the signal
/// 2. Band-filter theta and gamma via frequency-domain masking
/// 3. Construct analytic signals (zero negative frequencies)
/// 4. Extract theta phase and gamma amplitude
/// 5. Compute MVL = |mean(gamma_amp * exp(i*theta_phase))|
///
/// ```
/// use fluctara_protocols::pac::measure_pac;
///
/// let n = 512;
/// let sr = 256.0;
/// let signal: Vec<f64> = (0..n)
///     .map(|i| {
///         let t = i as f64 / sr;
///         (2.0 * std::f64::consts::PI * 6.0 * t).sin()
///             + 0.5 * (2.0 * std::f64::consts::PI * 40.0 * t).sin()
///     })
///     .collect();
/// let result = measure_pac(&signal, sr, (4.0, 8.0), (30.0, 100.0));
/// assert!(result.modulation_index >= 0.0);
/// ```
pub fn measure_pac(
    eeg_data: &[f64],
    sample_rate: f64,
    theta_band: (f64, f64),
    gamma_band: (f64, f64),
) -> PACResult {
    let n = eeg_data.len();
    if n < 8 {
        return PACResult {
            modulation_index: 0.0,
            preferred_phase: 0.0,
            coupling_strength: 0.0,
            theta_power: 0.0,
            gamma_power: 0.0,
        };
    }

    // Pad to power of 2
    let fft_size = n.next_power_of_two();
    let mut spectrum = vec![Complex64::new(0.0, 0.0); fft_size];
    for (i, &val) in eeg_data.iter().enumerate() {
        spectrum[i] = Complex64::new(val, 0.0);
    }
    fft_in_place(&mut spectrum);

    let freq_res = sample_rate / fft_size as f64;

    let theta_analytic =
        extract_analytic(&spectrum, fft_size, freq_res, theta_band.0, theta_band.1);
    let gamma_analytic =
        extract_analytic(&spectrum, fft_size, freq_res, gamma_band.0, gamma_band.1);

    // Theta phase, gamma amplitude
    let mut z_sum = Complex64::new(0.0, 0.0);
    let mut theta_power_sum = 0.0;
    let mut gamma_power_sum = 0.0;

    for i in 0..n {
        let theta_phase = theta_analytic[i].arg();
        let gamma_amp = gamma_analytic[i].norm();
        z_sum += gamma_amp * Complex64::new(theta_phase.cos(), theta_phase.sin());
        theta_power_sum += theta_analytic[i].norm_sqr();
        gamma_power_sum += gamma_analytic[i].norm_sqr();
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

/// Extract analytic signal for a frequency band via FFT masking.
fn extract_analytic(
    spectrum: &[Complex64],
    fft_size: usize,
    freq_res: f64,
    lo: f64,
    hi: f64,
) -> Vec<Complex64> {
    let mut filtered = vec![Complex64::new(0.0, 0.0); fft_size];

    // Keep only positive frequencies in band, doubled (analytic signal)
    for i in 1..fft_size / 2 {
        let freq = i as f64 * freq_res;
        if freq >= lo && freq <= hi {
            filtered[i] = spectrum[i] * 2.0;
        }
    }
    // DC component (if in band, unlikely for theta/gamma)
    let dc_freq = 0.0;
    if dc_freq >= lo && dc_freq <= hi {
        filtered[0] = spectrum[0];
    }

    // IFFT
    ifft_in_place(&mut filtered);
    filtered
}

/// Radix-2 Cooley-Tukey FFT (in-place).
fn fft_in_place(data: &mut [Complex64]) {
    let n = data.len();
    assert!(n.is_power_of_two());

    // Bit-reversal
    let mut j = 0usize;
    for i in 0..n {
        if i < j {
            data.swap(i, j);
        }
        let mut m = n >> 1;
        while m >= 1 && j >= m {
            j -= m;
            m >>= 1;
        }
        j += m;
    }

    // Butterfly
    let mut len = 2;
    while len <= n {
        let half = len / 2;
        let angle = -2.0 * PI / len as f64;
        let wn = Complex64::new(angle.cos(), angle.sin());
        for start in (0..n).step_by(len) {
            let mut w = Complex64::new(1.0, 0.0);
            for k in 0..half {
                let t = w * data[start + k + half];
                let u = data[start + k];
                data[start + k] = u + t;
                data[start + k + half] = u - t;
                w *= wn;
            }
        }
        len <<= 1;
    }
}

/// Inverse FFT via conjugate trick.
fn ifft_in_place(data: &mut [Complex64]) {
    let n = data.len();
    // Conjugate
    for d in data.iter_mut() {
        *d = d.conj();
    }
    fft_in_place(data);
    // Conjugate and scale
    let scale = 1.0 / n as f64;
    for d in data.iter_mut() {
        *d = d.conj() * scale;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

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
        // No gamma → low MI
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
    fn ifft_roundtrip() {
        let mut data = vec![
            Complex64::new(1.0, 0.0),
            Complex64::new(2.0, 0.0),
            Complex64::new(3.0, 0.0),
            Complex64::new(4.0, 0.0),
        ];
        let original: Vec<Complex64> = data.clone();
        fft_in_place(&mut data);
        ifft_in_place(&mut data);
        for (a, b) in data.iter().zip(original.iter()) {
            assert!((a - b).norm() < 1e-10);
        }
    }
}
