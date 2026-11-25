// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Pac

//! Phase-Amplitude Coupling (PAC) via Tort et al. (2010) Modulation Index and
//! Canolty et al. (2006) raw Mean Vector Length.
//!
//! - **Tort et al. (*J. Neurophysiol.* 104(2):1195–1210, 2010):** partitions
//!   phase into `N = 18` equal `20°` bins, computes mean high-frequency
//!   amplitude per bin, normalises to a discrete distribution $P$, and reports
//!   the normalised Kullback–Leibler divergence from uniform:
//!   $\text{MI} = (\ln N - H(P)) / \ln N \in [0, 1]$. This estimator is
//!   strictly scale-invariant (EEG in µV never saturates) and near zero for
//!   uncoupled signals or white noise.
//! - **Canolty et al. (*Science* 313(5793):1626–1628, 2006):** retains the raw
//!   amplitude-weighted mean vector length $|\frac{1}{n}\sum A_\gamma e^{i\phi_\theta}|$
//!   under `raw_mvl` and its circular mean direction under `preferred_phase`.

use std::f64::consts::{PI, TAU};

use fluctara_signal::fft::FFTProcessor;
use num_complex::Complex64;

/// Number of equal-width (`20°`) phase bins used by Tort et al. (2010).
pub const TORT_MI_PHASE_BINS: usize = 18;

/// PAC measurement result combining Tort et al. (2010) MI with Canolty raw MVL.
#[derive(Debug, Clone, PartialEq)]
pub struct PACResult {
    /// Tort et al. (2010) normalised KL-divergence Modulation Index in `[0, 1]`,
    /// rounded to six decimals. Scale-invariant across input amplitude units.
    /// Finite-length uncoupled noise carries a small positive bias (e.g. ~0.0014
    /// median / ~0.0027 95th percentile at 1024 samples; ~0.0004 median at 4096).
    pub modulation_index: f64,
    /// Circular mean theta phase at which gamma amplitude concentrates, in
    /// radians on `(−π, π]`, rounded to four decimals.
    pub preferred_phase: f64,
    /// Normalised coupling strength in `[0, 1]`, equal to the Tort et al. (2010)
    /// Modulation Index (replacing the legacy unnormalised `min(raw_mvl * 10, 1)` clamp).
    pub coupling_strength: f64,
    /// Mean squared magnitude of the theta-band analytic signal, rounded to two
    /// decimals, in the square of the input's units.
    pub theta_power: f64,
    /// Mean squared magnitude of the gamma-band analytic signal, on the same
    /// convention as `theta_power`.
    pub gamma_power: f64,
    /// Canolty et al. (2006) raw amplitude-weighted Mean Vector Length
    /// `|mean(gamma_amplitude * exp(i * theta_phase))|`, rounded to four decimals.
    /// Carries the input's amplitude scale and is comparable only within the same scale.
    pub raw_mvl: f64,
}

/// Measure phase-amplitude coupling between two bands of one EEG channel.
///
/// Computes the Tort et al. (2010) 18-bin Kullback–Leibler Modulation Index
/// (`modulation_index` and `coupling_strength`, strictly scale-invariant in `[0, 1]`)
/// alongside the raw Canolty et al. (2006) Mean Vector Length (`raw_mvl`) and
/// circular preferred phase (`preferred_phase`).
///
/// Band signals are isolated via Hilbert-analytic FFT band-pass over
/// `n.next_power_of_two()` bins. Fewer than eight samples, a non-positive or
/// non-finite `sample_rate`, or any non-finite sample or band edge return an
/// all-zero [`PACResult`]. When gamma power is negligible numerical dust
/// (`<= 1e-24 * theta_power`) or fewer than all 18 phase bins are populated,
/// `modulation_index` and `coupling_strength` report `0.0`.
///
/// The result summarises one channel of one recording. It is not evidence of a
/// cognitive state or clinical efficacy, and carries no multiple-comparison correction.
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
            raw_mvl: 0.0,
        };
    }

    let fft_size = n.next_power_of_two();
    let proc = FFTProcessor::new(sample_rate, fft_size);

    let mut spectrum = vec![Complex64::new(0.0, 0.0); fft_size];
    for (i, &val) in eeg_data.iter().enumerate() {
        spectrum[i] = Complex64::new(val, 0.0);
    }
    proc.fft_in_place(&mut spectrum);

    let theta_analytic = extract_analytic(&proc, &spectrum, theta_band.0, theta_band.1);
    let gamma_analytic = extract_analytic(&proc, &spectrum, gamma_band.0, gamma_band.1);

    let theta_power = theta_analytic[..n]
        .iter()
        .map(Complex64::norm_sqr)
        .sum::<f64>()
        / n as f64;
    let gamma_power = gamma_analytic[..n]
        .iter()
        .map(Complex64::norm_sqr)
        .sum::<f64>()
        / n as f64;
    let theta_floor = (1e-12 * theta_power.sqrt()).max(1e-30);

    let mut z_sum = Complex64::new(0.0, 0.0);
    let mut bin_amp_sum = [0.0_f64; TORT_MI_PHASE_BINS];
    let mut bin_count = [0_usize; TORT_MI_PHASE_BINS];

    for i in 0..n {
        let t_z = theta_analytic[i];
        let g_z = gamma_analytic[i];

        let t_norm = t_z.norm();
        let g_norm = g_z.norm();

        if t_norm > theta_floor {
            z_sum += t_z * (g_norm / t_norm);
            let phase = t_z.arg(); // in (-pi, pi]
            let raw_bin = ((phase + PI) / TAU * TORT_MI_PHASE_BINS as f64).floor() as isize;
            let bin_idx = raw_bin.clamp(0, (TORT_MI_PHASE_BINS - 1) as isize) as usize;
            bin_amp_sum[bin_idx] += g_norm;
            bin_count[bin_idx] += 1;
        }
    }

    let raw_mvl = (z_sum / n as f64).norm();
    let preferred_phase = z_sum.arg();

    let tort_mi =
        if theta_power <= 0.0 || gamma_power <= 1e-24 * theta_power || bin_count.contains(&0) {
            0.0
        } else {
            let mut mean_amps = [0.0_f64; TORT_MI_PHASE_BINS];
            let mut amp_total = 0.0_f64;
            for j in 0..TORT_MI_PHASE_BINS {
                let m = bin_amp_sum[j] / bin_count[j] as f64;
                mean_amps[j] = m;
                amp_total += m;
            }
            if amp_total <= 0.0 {
                0.0
            } else {
                let mut entropy = 0.0_f64;
                for &m in &mean_amps {
                    let p = m / amp_total;
                    if p > 0.0 {
                        entropy -= p * p.ln();
                    }
                }
                let max_entropy = (TORT_MI_PHASE_BINS as f64).ln();
                ((max_entropy - entropy) / max_entropy).clamp(0.0, 1.0)
            }
        };

    let mi_rounded = (tort_mi * 1_000_000.0).round() / 1_000_000.0;
    PACResult {
        modulation_index: mi_rounded,
        preferred_phase: (preferred_phase * 10000.0).round() / 10000.0,
        coupling_strength: mi_rounded,
        theta_power: (theta_power * 100.0).round() / 100.0,
        gamma_power: (gamma_power * 100.0).round() / 100.0,
        raw_mvl: (raw_mvl * 10000.0).round() / 10000.0,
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

    fn deterministic_noise(n: usize, seed_init: u64) -> Vec<f64> {
        let mut seed = seed_init;
        let mut out = Vec::with_capacity(n);
        let mut next_u = || {
            seed = seed
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            (((seed >> 11) as f64) / ((1u64 << 53) as f64)).clamp(1e-12, 1.0 - 1e-12)
        };
        while out.len() < n {
            let u1 = next_u();
            let u2 = next_u();
            let r = (-2.0 * u1.ln()).sqrt();
            out.push(r * (TAU * u2).cos());
            if out.len() < n {
                out.push(r * (TAU * u2).sin());
            }
        }
        out
    }

    fn modulated_signal(n: usize, sr: f64, theta_hz: f64, gamma_hz: f64, depth: f64) -> Vec<f64> {
        (0..n)
            .map(|i| {
                let t = i as f64 / sr;
                let theta = (TAU * theta_hz * t).sin();
                let gamma = (1.0 + depth * theta) * 0.3 * (TAU * gamma_hz * t).sin();
                theta + gamma
            })
            .collect()
    }

    #[test]
    fn coupled_vs_uncoupled_and_scale_invariance_at_microvolt_scale() {
        let sr = 256.0;
        let n = 2048;
        let coupled_unit = modulated_signal(n, sr, 6.0, 40.0, 1.0);
        let coupled_uv: Vec<f64> = coupled_unit.iter().map(|&v| v * 50.0).collect();
        let uncoupled = modulated_signal(n, sr, 6.0, 43.0, 0.0);

        let r_unit = measure_pac(&coupled_unit, sr, (4.0, 8.0), (30.0, 100.0));
        let r_uv = measure_pac(&coupled_uv, sr, (4.0, 8.0), (30.0, 100.0));
        let r_unc = measure_pac(&uncoupled, sr, (4.0, 8.0), (30.0, 100.0));

        // Tort MI is strongly positive on coupled signal and near zero on uncoupled.
        assert!(
            r_unit.modulation_index > 0.05,
            "coupled MI={}",
            r_unit.modulation_index
        );
        assert!(
            r_unc.modulation_index < 0.005,
            "uncoupled MI={}",
            r_unc.modulation_index
        );
        assert!(r_unit.modulation_index > 10.0 * r_unc.modulation_index.max(1e-4));

        // Strict scale invariance: 50 uV EEG produces identical Tort MI & coupling_strength
        // without saturating at 1.0, while raw_mvl scales linearly by 50x.
        assert_eq!(r_unit.modulation_index, r_uv.modulation_index);
        assert_eq!(r_unit.coupling_strength, r_uv.coupling_strength);
        assert!(
            r_uv.coupling_strength < 0.5,
            "must not saturate on 50 uV EEG"
        );
        assert!(
            (r_uv.raw_mvl / r_unit.raw_mvl - 50.0).abs() < 0.1,
            "raw_mvl should scale linearly with amplitude: unit={} uv={}",
            r_unit.raw_mvl,
            r_uv.raw_mvl
        );
    }

    #[test]
    fn white_noise_at_unit_and_microvolt_scale_stays_near_zero() {
        let noise_unit = deterministic_noise(2048, 20261125);
        let noise_uv: Vec<f64> = noise_unit.iter().map(|&v| v * 50.0).collect();

        let r_unit = measure_pac(&noise_unit, 256.0, (4.0, 8.0), (30.0, 100.0));
        let r_uv = measure_pac(&noise_uv, 256.0, (4.0, 8.0), (30.0, 100.0));

        assert!(
            r_unit.modulation_index < 0.002,
            "2048-sample unit noise MI={} should stay below 0.002 (well below c=0.5 coupled 0.0029)",
            r_unit.modulation_index
        );
        assert!(
            r_unit.coupling_strength < 0.002,
            "2048-sample unit noise cs={}",
            r_unit.coupling_strength
        );
        assert_eq!(r_unit.modulation_index, r_uv.modulation_index);
        assert_eq!(r_unit.coupling_strength, r_uv.coupling_strength);
        // Old min(raw_mvl * 10, 1) saturated at 1.0 for 50 uV noise where raw_mvl > 0.1.
        assert!(
            r_uv.raw_mvl > 0.1,
            "50 uV noise raw_mvl={} should exceed 0.1",
            r_uv.raw_mvl
        );
        assert!(
            r_uv.coupling_strength < 0.002,
            "50 uV noise must not saturate"
        );

        let noise_4096 = deterministic_noise(4096, 20261126);
        let r_4096 = measure_pac(&noise_4096, 256.0, (4.0, 8.0), (30.0, 100.0));
        assert!(
            r_4096.modulation_index < 0.001,
            "4096-sample noise MI={} should fall below 0.001",
            r_4096.modulation_index
        );
    }

    #[test]
    fn pure_theta_no_gamma() {
        let signal: Vec<f64> = (0..512)
            .map(|i| 50.0 * (TAU * 6.0 * i as f64 / 256.0).sin())
            .collect();
        let result = measure_pac(&signal, 256.0, (4.0, 8.0), (30.0, 100.0));
        assert!(result.gamma_power < 0.01);
        assert_eq!(result.modulation_index, 0.0);
        assert_eq!(result.coupling_strength, 0.0);
    }

    #[test]
    fn empty_and_short_signals_return_zero() {
        let empty = measure_pac(&[], 256.0, (4.0, 8.0), (30.0, 100.0));
        assert_eq!(empty.modulation_index, 0.0);
        assert_eq!(empty.raw_mvl, 0.0);
        let short = measure_pac(&[0.1; 4], 256.0, (4.0, 8.0), (30.0, 100.0));
        assert_eq!(short.modulation_index, 0.0);
        assert_eq!(short.raw_mvl, 0.0);
    }

    #[test]
    fn preferred_phase_and_bounds() {
        let signal = modulated_signal(1024, 256.0, 6.0, 40.0, 0.8);
        let result = measure_pac(&signal, 256.0, (4.0, 8.0), (30.0, 100.0));
        assert!(result.preferred_phase >= -PI && result.preferred_phase <= PI);
        assert!((0.0..=1.0).contains(&result.coupling_strength));
        assert!((0.0..=1.0).contains(&result.modulation_index));
    }

    #[test]
    fn non_positive_and_non_finite_inputs_return_zero() {
        let signal = modulated_signal(128, 256.0, 6.0, 40.0, 0.5);
        for bad_sr in [0.0, -256.0, f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            let result = measure_pac(&signal, bad_sr, (4.0, 8.0), (30.0, 100.0));
            assert_eq!(result.modulation_index, 0.0);
            assert_eq!(result.raw_mvl, 0.0);
            assert_eq!(result.theta_power, 0.0);
            assert_eq!(result.gamma_power, 0.0);
        }
        let mut with_nan = signal.clone();
        with_nan[10] = f64::NAN;
        let nan_res = measure_pac(&with_nan, 256.0, (4.0, 8.0), (30.0, 100.0));
        assert_eq!(nan_res.modulation_index, 0.0);
        assert_eq!(nan_res.raw_mvl, 0.0);
        let bad_band = measure_pac(&signal, 256.0, (f64::NAN, 8.0), (30.0, 100.0));
        assert_eq!(bad_band.modulation_index, 0.0);
        let huge_sr = measure_pac(&signal, 1e308, (4.0, 8.0), (30.0, 100.0));
        assert!(huge_sr.modulation_index.is_finite());
        assert!(huge_sr.preferred_phase.is_finite());
    }

    #[test]
    fn incomplete_phase_coverage_and_monotonic_coupling_depth() {
        // Short 16-sample slice covers fewer than 18 distinct phase bins -> fails closed to 0.0.
        let short_sig = modulated_signal(16, 256.0, 6.0, 40.0, 0.9);
        let short_res = measure_pac(&short_sig, 256.0, (4.0, 8.0), (30.0, 100.0));
        assert_eq!(short_res.modulation_index, 0.0);
        assert_eq!(short_res.coupling_strength, 0.0);

        // Higher modulation depth produces strictly higher Tort MI on a full window.
        let weak = modulated_signal(2048, 256.0, 6.0, 40.0, 0.2);
        let strong = modulated_signal(2048, 256.0, 6.0, 40.0, 0.9);
        let r_weak = measure_pac(&weak, 256.0, (4.0, 8.0), (30.0, 100.0));
        let r_strong = measure_pac(&strong, 256.0, (4.0, 8.0), (30.0, 100.0));
        assert!(
            r_strong.modulation_index > r_weak.modulation_index + 0.02,
            "strong MI={} should exceed weak MI={}",
            r_strong.modulation_index,
            r_weak.modulation_index
        );
    }

    #[test]
    fn volt_unit_and_microvolt_scales_match_tort_mi() {
        let base = modulated_signal(1024, 256.0, 6.0, 40.0, 0.75);
        let volts: Vec<f64> = base.iter().map(|&v| v * 50e-6).collect();
        let microvolts: Vec<f64> = base.iter().map(|&v| v * 50.0).collect();

        let r_v = measure_pac(&volts, 256.0, (4.0, 8.0), (30.0, 100.0));
        let r_u = measure_pac(&base, 256.0, (4.0, 8.0), (30.0, 100.0));
        let r_uv = measure_pac(&microvolts, 256.0, (4.0, 8.0), (30.0, 100.0));

        assert!(r_u.modulation_index > 0.05);
        assert!((r_v.modulation_index - r_u.modulation_index).abs() < 1e-12);
        assert!((r_uv.modulation_index - r_u.modulation_index).abs() < 1e-12);
        assert!((r_v.coupling_strength - r_u.coupling_strength).abs() < 1e-12);
        assert!((r_uv.coupling_strength - r_u.coupling_strength).abs() < 1e-12);
    }

    fn analytic_demo_tort_mi(coupling: f64) -> f64 {
        // Exact closed-form 18-bin Tort (2010) MI for the demo envelope
        // A(phi) = 1 + 0.45*c + 0.45*c*sin(phi) integrated over equal 20 deg bins.
        let n_bins = TORT_MI_PHASE_BINS as f64;
        let dphi = TAU / n_bins;
        let mut means = [0.0_f64; TORT_MI_PHASE_BINS];
        let mut total = 0.0_f64;
        for (j, slot) in means.iter_mut().enumerate() {
            let p0 = -PI + j as f64 * dphi;
            let p1 = p0 + dphi;
            let sin_avg = (p0.cos() - p1.cos()) / dphi;
            let m = 1.0 + 0.45 * coupling * (1.0 + sin_avg);
            *slot = m;
            total += m;
        }
        let mut entropy = 0.0_f64;
        for &m in &means {
            let p = m / total;
            entropy -= p * p.ln();
        }
        let max_entropy = n_bins.ln();
        (max_entropy - entropy) / max_entropy
    }

    fn demo_coupled_signal(
        n: usize,
        sr: f64,
        theta_hz: f64,
        gamma_hz: f64,
        coupling: f64,
    ) -> Vec<f64> {
        (0..n)
            .map(|i| {
                let t = i as f64 / sr;
                let phi = TAU * theta_hz * t;
                let env = 1.0 + coupling * 0.9 * (0.5 * (1.0 + phi.sin()));
                phi.sin() + 0.5 * env * (TAU * gamma_hz * t).sin()
            })
            .collect()
    }

    #[test]
    fn exact_18bin_tort_mi_matches_closed_form_ground_truth() {
        // Pin closed-form analytic targets for the demo envelope at c=0.5 and c=1.0.
        assert!((analytic_demo_tort_mi(0.5) - 0.002901).abs() < 1e-6);
        assert!((analytic_demo_tort_mi(1.0) - 0.008348).abs() < 1e-6);

        for (coupling, expected) in [
            (0.25, analytic_demo_tort_mi(0.25)),
            (0.50, 0.002901),
            (0.75, analytic_demo_tort_mi(0.75)),
            (0.80, analytic_demo_tort_mi(0.80)),
            (1.00, 0.008348),
        ] {
            let sig = demo_coupled_signal(2048, 256.0, 6.0, 40.0, coupling);
            let res = measure_pac(&sig, 256.0, (4.0, 8.0), (30.0, 50.0));
            assert!(
                (res.modulation_index - expected).abs() <= 2e-4,
                "c={coupling}: measured MI={} expected={expected}",
                res.modulation_index
            );
            assert_eq!(res.coupling_strength, res.modulation_index);
        }
    }

    #[test]
    fn incomplete_phase_coverage_fails_closed_with_nonzero_band_powers() {
        // By the pigeonhole principle, 10 samples cannot populate all 18 phase bins
        // (at least 8 bins are guaranteed empty). Choosing theta_band=(10, 20) and
        // gamma_band=(40, 80) at sr=256 Hz (fft_size=16, bin width 16 Hz) places
        // bin 1 (16 Hz) and bin 4 (64 Hz) squarely inside both bands so both
        // theta_power > 0 and gamma_power > 0, leaving bin_count.contains(&0) as
        // the sole guard refusing partial-coverage MI.
        let sr = 256.0;
        let n = 10;
        let sig: Vec<f64> = (0..n)
            .map(|i| {
                let t = i as f64 / sr;
                let phi = TAU * 16.0 * t;
                let env = 1.0 + 0.8 * phi.sin();
                phi.sin() + 0.5 * env * (TAU * 64.0 * t).sin()
            })
            .collect();
        let res = measure_pac(&sig, sr, (10.0, 20.0), (40.0, 80.0));
        assert!(res.theta_power > 0.1, "theta_power={}", res.theta_power);
        assert!(res.gamma_power > 0.05, "gamma_power={}", res.gamma_power);
        assert_eq!(res.modulation_index, 0.0);
        assert_eq!(res.coupling_strength, 0.0);
    }

    #[test]
    fn unequal_bin_occupancy_on_uncoupled_signal_stays_zero() {
        // Phase-warped slow oscillation populates all 18 bins with strongly unequal sample
        // counts while gamma amplitude is strictly constant (uncoupled). Bin means remain
        // uniform (MI ~ 0), whereas summing amplitudes instead of averaging yields a large
        // spurious MI mirroring the bin-count distribution.
        let sr = 256.0;
        let n = 2048;
        let sig: Vec<f64> = (0..n)
            .map(|i| {
                let t = i as f64 / sr;
                let slow = (TAU * 4.5 * t).sin() + 0.45 * (TAU * 9.0 * t).sin();
                let uncoupled_gamma = 0.5 * (TAU * 40.0 * t).sin();
                slow + uncoupled_gamma
            })
            .collect();
        let res = measure_pac(&sig, sr, (3.0, 11.0), (30.0, 50.0));
        assert!(res.theta_power > 0.5, "theta_power={}", res.theta_power);
        assert!(res.gamma_power > 0.1, "gamma_power={}", res.gamma_power);
        assert!(
            res.modulation_index < 5e-4,
            "uncoupled signal with skewed bin counts must stay near 0, got MI={}",
            res.modulation_index
        );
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
        proc.fft_in_place(&mut data);
        proc.ifft_in_place(&mut data);
        for (i, val) in data.iter().enumerate() {
            assert!((val.re - (i + 1) as f64).abs() < 1e-10);
            assert!(val.im.abs() < 1e-10);
        }
    }
}
