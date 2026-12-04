// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Breath

//! Breath-pacer HRV coherence analysis.
//!
//! Computes RMSSD, SDNN and the spectral coherence ratio from RR-interval series.
//! Used by the breath pacer and resonance frequency test.

use std::f64::consts::PI;

/// Lower edge of the total-power band in hertz (the conventional very-low-frequency floor).
const TOTAL_LO_HZ: f64 = 0.0033;
/// Upper edge of the total-power band in hertz.
const TOTAL_HI_HZ: f64 = 0.4;
/// Band searched for the resonance peak, in hertz.
const PEAK_LO_HZ: f64 = 0.04;
/// Upper edge of the resonance-peak search band, in hertz.
const PEAK_HI_HZ: f64 = 0.26;
/// Half width of the window summed around the peak, in hertz.
const PEAK_HALF_WIDTH_HZ: f64 = 0.015;
/// Spacing of the evaluated frequency grid, in hertz.
const GRID_STEP_HZ: f64 = 0.001;
/// Shortest recording in seconds in which the slowest searched rhythm (0.04 Hz) completes one cycle.
const MIN_DURATION_S: f64 = 25.0;

/// HRV coherence result from a set of RR intervals.
#[derive(Debug, Clone, Copy)]
pub struct HRVCoherence {
    /// Root mean square of successive RR differences, in milliseconds. The
    /// standard short-term vagal index: it responds to beat-to-beat change and
    /// is largely blind to slow drift.
    pub rmssd: f64,
    /// Standard deviation of the RR intervals themselves, in milliseconds.
    /// Unlike `rmssd` this counts slow drift, so it grows with recording length
    /// and the two are only comparable within one window.
    pub sdnn: f64,
    /// Spectral coherence ratio in `[0, 1]`: the share of the RR power between
    /// 0.0033 and 0.4 Hz that lies within ±0.015 Hz of the strongest peak between
    /// 0.04 and 0.26 Hz (Lomb-Scargle periodogram of the RR tachogram, which is
    /// sampled at the beats). A slow regular oscillation such as resonance
    /// breathing scores high; beat-to-beat irregularity scores low. It is `0`
    /// for recordings shorter than 25 s, in which the slowest searched rhythm
    /// does not complete a cycle, for series without variation, for series
    /// with a non-finite interval and when the power overflows. A number
    /// here describes one RR series, not a physiological state and not
    /// evidence a breathing protocol worked.
    ///
    /// Earlier versions reported `rmssd / sdnn`, which rewards exactly the
    /// beat-to-beat irregularity this measure ranks lowest.
    pub coherence: f64,
}

/// Compute RMSSD, SDNN, and coherence from RR intervals (in milliseconds).
///
/// Returns `None` if fewer than 2 intervals are provided.
///
/// RMSSD = √(mean(Δrr²)), where `Δrr = rr[i + 1] - rr[i]`
/// SDNN  = √(var(rr))
/// coherence = peak power / total power (see [`HRVCoherence::coherence`])
///
/// ```
/// use fluctara_protocols::breath::compute_hrv_coherence;
///
/// let rr = vec![800.0, 810.0, 795.0, 805.0, 815.0];
/// let result = compute_hrv_coherence(&rr).unwrap();
/// assert!(result.rmssd > 0.0);
/// assert!(result.sdnn > 0.0);
/// assert!(result.coherence >= 0.0 && result.coherence <= 1.0);
/// ```
pub fn compute_hrv_coherence(rr_intervals_ms: &[f64]) -> Option<HRVCoherence> {
    let n = rr_intervals_ms.len();
    if n < 2 {
        return None;
    }

    // RMSSD: root mean square of successive differences
    let mut sum_sq_diff = 0.0;
    for i in 0..n - 1 {
        let diff = (rr_intervals_ms[i + 1] - rr_intervals_ms[i]).abs();
        sum_sq_diff += diff * diff;
    }
    let rmssd = (sum_sq_diff / (n - 1) as f64).sqrt();

    // SDNN: standard deviation of all intervals
    let mean = rr_intervals_ms.iter().sum::<f64>() / n as f64;
    let variance = rr_intervals_ms
        .iter()
        .map(|&r| (r - mean).powi(2))
        .sum::<f64>()
        / n as f64;
    let sdnn = variance.sqrt();

    Some(HRVCoherence {
        rmssd,
        sdnn,
        coherence: spectral_coherence(rr_intervals_ms),
    })
}

/// Re-anchor phase-stepping sinusoids every 32 frequency bins so recurrence
/// rounding stays near machine epsilon even on multi-hour RR recordings.
const LOMB_REANCHOR_STRIDE: usize = 32;

/// Share of the 0.0033–0.4 Hz power within ±0.015 Hz of the 0.04–0.26 Hz peak.
fn spectral_coherence(rr_intervals_ms: &[f64]) -> f64 {
    if !rr_intervals_ms.iter().all(|rr| rr.is_finite()) {
        return 0.0;
    }
    let n = rr_intervals_ms.len();
    let mut times = Vec::with_capacity(n);
    let mut elapsed = 0.0;
    for &rr in rr_intervals_ms {
        elapsed += rr / 1000.0;
        times.push(elapsed);
    }
    if times[n - 1] - times[0] < MIN_DURATION_S {
        return 0.0;
    }
    let mean = rr_intervals_ms.iter().sum::<f64>() / n as f64;
    let centred: Vec<f64> = rr_intervals_ms.iter().map(|&rr| rr - mean).collect();

    let steps = ((TOTAL_HI_HZ - TOTAL_LO_HZ) / GRID_STEP_HZ).round() as usize;
    let d_omega = 2.0 * PI * GRID_STEP_HZ;
    let mut step_cos = Vec::with_capacity(n);
    let mut step_sin = Vec::with_capacity(n);
    for &t in &times {
        let (s, c) = (d_omega * t).sin_cos();
        step_cos.push(c);
        step_sin.push(s);
    }
    let mut cur_cos = vec![0.0_f64; n];
    let mut cur_sin = vec![0.0_f64; n];

    let mut grid = Vec::with_capacity(steps + 1);
    let n_f64 = n as f64;
    for k in 0..=steps {
        let hz = TOTAL_LO_HZ + k as f64 * GRID_STEP_HZ;
        if k % LOMB_REANCHOR_STRIDE == 0 {
            let omega = 2.0 * PI * hz;
            for ((&t, c_dst), s_dst) in times.iter().zip(cur_cos.iter_mut()).zip(cur_sin.iter_mut())
            {
                let (s, c) = (omega * t).sin_cos();
                *c_dst = c;
                *s_dst = s;
            }
        } else {
            for (((c_cur, s_cur), &dc), &ds) in cur_cos
                .iter_mut()
                .zip(cur_sin.iter_mut())
                .zip(step_cos.iter())
                .zip(step_sin.iter())
            {
                let c = *c_cur;
                let s = *s_cur;
                *c_cur = c * dc - s * ds;
                *s_cur = s * dc + c * ds;
            }
        }
        let power = lomb_scargle_from_trig(&centred, &cur_cos, &cur_sin, n_f64);
        grid.push((hz, power));
    }
    let total: f64 = grid.iter().map(|&(_, power)| power).sum();
    if total <= 0.0 || !total.is_finite() {
        return 0.0;
    }
    let mut peak_hz = PEAK_LO_HZ;
    let mut peak_power = f64::NEG_INFINITY;
    for &(hz, power) in &grid {
        if (PEAK_LO_HZ..=PEAK_HI_HZ).contains(&hz) && power > peak_power {
            peak_hz = hz;
            peak_power = power;
        }
    }
    let around_peak: f64 = grid
        .iter()
        .filter(|&&(hz, _)| (hz - peak_hz).abs() <= PEAK_HALF_WIDTH_HZ + 1e-12)
        .map(|&(_, power)| power)
        .sum();
    (around_peak / total).clamp(0.0, 1.0)
}

/// Minimum denominator accepted for Lomb-Scargle trigonometric projection sums
/// (`Σ cos²` and `Σ sin²`) to prevent near-zero floating-point cancellation
/// blow-ups at aliasing frequencies of regular sampling grids.
const LOMB_DENOM_FLOOR: f64 = 1e-12;

/// Single-pass exact Townsend (2010) Lomb-Scargle power from pre-evaluated
/// `cos(ω t_j)` and `sin(ω t_j)` slices.
#[inline]
fn lomb_scargle_from_trig(values: &[f64], cos_wt: &[f64], sin_wt: &[f64], n_f64: f64) -> f64 {
    let mut yc = 0.0_f64;
    let mut ys = 0.0_f64;
    let mut c2 = 0.0_f64;
    let mut s2 = 0.0_f64;
    for ((&y, &c), &s) in values.iter().zip(cos_wt.iter()).zip(sin_wt.iter()) {
        yc += y * c;
        ys += y * s;
        c2 += 2.0 * c * c - 1.0;
        s2 += 2.0 * s * c;
    }
    let half_angle = 0.5 * s2.atan2(c2);
    let (s_tau, c_tau) = half_angle.sin_cos();
    let c_2tau = c_tau * c_tau - s_tau * s_tau;
    let s_2tau = 2.0 * s_tau * c_tau;

    let y_cos = c_tau * yc + s_tau * ys;
    let y_sin = c_tau * ys - s_tau * yc;
    let proj_2tau = c_2tau * c2 + s_2tau * s2;
    let cos_sq = 0.5 * (n_f64 + proj_2tau);
    let sin_sq = 0.5 * (n_f64 - proj_2tau);

    let mut power = 0.0_f64;
    if cos_sq > LOMB_DENOM_FLOOR {
        power += y_cos * y_cos / cos_sq;
    }
    if sin_sq > LOMB_DENOM_FLOOR {
        power += y_sin * y_sin / sin_sq;
    }
    0.5 * power
}

/// Lomb-Scargle power of the centred series `values` sampled at `times` (seconds) at `hz`.
#[cfg(test)]
fn lomb_scargle_power(times: &[f64], values: &[f64], hz: f64) -> f64 {
    if !hz.is_finite() || hz <= 0.0 || times.is_empty() {
        return 0.0;
    }
    let omega = 2.0 * PI * hz;
    let mut yc = 0.0_f64;
    let mut ys = 0.0_f64;
    let mut c2 = 0.0_f64;
    let mut s2 = 0.0_f64;
    for (&t, &y) in times.iter().zip(values) {
        let (s, c) = (omega * t).sin_cos();
        yc += y * c;
        ys += y * s;
        c2 += 2.0 * c * c - 1.0;
        s2 += 2.0 * s * c;
    }
    let half_angle = 0.5 * s2.atan2(c2);
    let (s_tau, c_tau) = half_angle.sin_cos();
    let c_2tau = c_tau * c_tau - s_tau * s_tau;
    let s_2tau = 2.0 * s_tau * c_tau;

    let y_cos = c_tau * yc + s_tau * ys;
    let y_sin = c_tau * ys - s_tau * yc;
    let proj_2tau = c_2tau * c2 + s_2tau * s2;
    let n_f64 = times.len() as f64;
    let cos_sq = 0.5 * (n_f64 + proj_2tau);
    let sin_sq = 0.5 * (n_f64 - proj_2tau);

    let mut power = 0.0_f64;
    if cos_sq > LOMB_DENOM_FLOOR {
        power += y_cos * y_cos / cos_sq;
    }
    if sin_sq > LOMB_DENOM_FLOOR {
        power += y_sin * y_sin / sin_sq;
    }
    0.5 * power
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn too_few_intervals() {
        assert!(compute_hrv_coherence(&[]).is_none());
        assert!(compute_hrv_coherence(&[800.0]).is_none());
    }

    #[test]
    fn two_intervals() {
        let result = compute_hrv_coherence(&[800.0, 810.0]).unwrap();
        assert!((result.rmssd - 10.0).abs() < 0.01);
        assert!(result.sdnn > 0.0);
        assert!(result.coherence >= 0.0 && result.coherence <= 1.0);
    }

    #[test]
    fn constant_intervals() {
        let rr = vec![800.0; 10];
        let result = compute_hrv_coherence(&rr).unwrap();
        assert!(result.rmssd < 1e-10); // no variation in diffs
        assert!(result.sdnn < 1e-10); // no variation overall
        assert_eq!(result.coherence, 0.0);
    }

    #[test]
    fn flat_long_recording_has_no_coherence() {
        // A minute without variation: long enough, but there is no power to share.
        let result = compute_hrv_coherence(&[1000.0; 60]).unwrap();
        assert_eq!(result.coherence, 0.0);
    }

    #[test]
    fn non_finite_intervals_have_no_coherence() {
        let mut rr = rr_with_rhythm(60, 0.1, 50.0);
        rr[30] = f64::NAN;
        assert_eq!(compute_hrv_coherence(&rr).unwrap().coherence, 0.0);
        rr[30] = f64::INFINITY;
        assert_eq!(compute_hrv_coherence(&rr).unwrap().coherence, 0.0);
    }

    #[test]
    fn degenerate_samples_have_no_power() {
        // No samples, or one at the origin, leave a zero denominator that is skipped.
        assert_eq!(lomb_scargle_power(&[], &[], 0.1), 0.0);
        assert!((lomb_scargle_power(&[0.0], &[3.0], 0.1) - 4.5).abs() < 1e-12);
    }

    #[test]
    fn overflowing_power_has_no_coherence() {
        // Finite intervals whose squared deviations overflow: the total power is infinite.
        let mut rr = rr_with_rhythm(60, 0.1, 50.0);
        rr[30] = 1e200;
        assert_eq!(compute_hrv_coherence(&rr).unwrap().coherence, 0.0);
    }

    #[test]
    fn realistic_rr_intervals() {
        let rr = vec![
            812.0, 825.0, 798.0, 835.0, 810.0, 842.0, 790.0, 820.0, 808.0, 830.0,
        ];
        let result = compute_hrv_coherence(&rr).unwrap();
        assert!(result.rmssd > 10.0);
        assert!(result.sdnn > 5.0);
        // About 8 s of beats: too short for a 0.04 Hz rhythm, so no spectral coherence.
        assert_eq!(result.coherence, 0.0);
    }

    #[test]
    fn high_variability() {
        let rr = vec![600.0, 1200.0, 600.0, 1200.0, 600.0];
        let result = compute_hrv_coherence(&rr).unwrap();
        // High RMSSD and SDNN; 2.4 s of beats is too short for any spectral coherence.
        assert_eq!(result.coherence, 0.0);
    }

    /// RR series of `beats` beats around 1000 ms with a sinusoid of `hz` and `amp` ms
    /// sampled at each beat.
    fn rr_with_rhythm(beats: usize, hz: f64, amp: f64) -> Vec<f64> {
        let mut rr = Vec::with_capacity(beats);
        let mut t = 0.0;
        for _ in 0..beats {
            let value = 1000.0 + amp * (2.0 * PI * hz * t).sin();
            rr.push(value);
            t += value / 1000.0;
        }
        rr
    }

    #[test]
    fn resonance_rhythm_scores_high() {
        // A 0.1 Hz oscillation for two minutes: the resonance-breathing pattern.
        let result = compute_hrv_coherence(&rr_with_rhythm(120, 0.1, 50.0)).unwrap();
        assert!(result.coherence > 0.6, "coherence {}", result.coherence);
    }

    #[test]
    fn beat_to_beat_alternation_scores_low() {
        // The pattern the former RMSSD/SDNN ratio scored 1.0.
        let rr: Vec<f64> = (0..120)
            .map(|i| if i % 2 == 0 { 800.0 } else { 900.0 })
            .collect();
        let result = compute_hrv_coherence(&rr).unwrap();
        assert!(result.coherence < 0.2, "coherence {}", result.coherence);
        assert!(result.rmssd > result.sdnn);
    }

    #[test]
    fn resonance_outranks_alternation() {
        let resonance = compute_hrv_coherence(&rr_with_rhythm(120, 0.1, 50.0)).unwrap();
        let rr: Vec<f64> = (0..120)
            .map(|i| if i % 2 == 0 { 950.0 } else { 1050.0 })
            .collect();
        let alternation = compute_hrv_coherence(&rr).unwrap();
        assert!(resonance.coherence > alternation.coherence);
    }

    #[test]
    fn short_recordings_have_no_coherence() {
        // Twenty one-second beats span 19 s, under the 25 s a 0.04 Hz cycle needs.
        let result = compute_hrv_coherence(&rr_with_rhythm(20, 0.1, 50.0)).unwrap();
        assert_eq!(result.coherence, 0.0);
    }

    #[test]
    fn coherence_clamped_to_unit() {
        // RMSSD > SDNN once made the former ratio exceed 1; coherence stays in [0, 1].
        let rr = vec![800.0, 810.0, 800.0, 810.0, 800.0, 810.0];
        let result = compute_hrv_coherence(&rr).unwrap();
        assert!(result.coherence <= 1.0);
        assert!(result.coherence >= 0.0);
    }

    #[test]
    fn matches_python_implementation() {
        // Verify against the Python formula:
        // diffs = [abs(rr[i+1] - rr[i]) for i in range(n-1)]
        // rmssd = (sum(d**2 for d in diffs) / len(diffs)) ** 0.5
        let rr = vec![800.0, 810.0, 795.0, 805.0, 815.0];
        let result = compute_hrv_coherence(&rr).unwrap();

        // Manual calculation
        let diffs = [10.0, 15.0, 10.0, 10.0];
        let expected_rmssd = (diffs.iter().map(|d| d * d).sum::<f64>() / 4.0).sqrt();
        assert!((result.rmssd - expected_rmssd).abs() < 0.01);
    }

    #[test]
    fn lomb_scargle_guards_near_zero_denominator_and_non_positive_frequency() {
        // Uniform 1.0 s sampling at exact Nyquist (0.5 Hz): sin(pi * k) is theoretically 0
        // for every k, leaving sin_sq ~ O(1e-29) purely from IEEE-754 pi rounding.
        // Without a denominator floor (1e-12), dividing y_sin^2 / sin_sq amplifies float noise
        // into a spurious contribution on top of the exact cosine term.
        let n = 64usize;
        let times: Vec<f64> = (0..n).map(|k| k as f64).collect();
        let values: Vec<f64> = (0..n)
            .map(|k| {
                let sign = if k % 2 == 0 { 1.0 } else { -1.0 };
                sign * (k as f64 - (n as f64 - 1.0) / 2.0)
            })
            .collect();
        // Exact cosine projection sum: sum(values[k] * (-1)^k) = sum(k - 31.5) = 0, so the
        // true Nyquist power of this odd-envelope alternating sequence is strictly 0.0.
        // With unguarded `sin_sq > 0.0`, float rounding gives a huge spurious power >> 1.0.
        let nyq_power = lomb_scargle_power(&times, &values, 0.5);
        assert!(
            nyq_power < 1e-6,
            "near-zero sin_sq cancellation blew up Nyquist Lomb-Scargle power to {nyq_power:.3e}"
        );

        // Non-positive or non-finite query frequency must return 0.0 instead of NaN.
        for bad_hz in [0.0, -0.1, f64::NAN, f64::INFINITY] {
            assert_eq!(lomb_scargle_power(&times, &values, bad_hz), 0.0);
        }
    }

    #[test]
    fn fast_grid_lomb_scargle_matches_direct_two_pass_reference() {
        fn direct_two_pass_power(times: &[f64], values: &[f64], hz: f64) -> f64 {
            let omega = 2.0 * PI * hz;
            let (sin_sum, cos_sum) = times.iter().fold((0.0, 0.0), |(s, c), &t| {
                let (sin, cos) = (2.0 * omega * t).sin_cos();
                (s + sin, c + cos)
            });
            let tau = sin_sum.atan2(cos_sum) / (2.0 * omega);
            let (mut yc, mut ys, mut c2, mut s2) = (0.0, 0.0, 0.0, 0.0);
            for (&t, &y) in times.iter().zip(values) {
                let (sin, cos) = (omega * (t - tau)).sin_cos();
                yc += y * cos;
                ys += y * sin;
                c2 += cos * cos;
                s2 += sin * sin;
            }
            let mut p = 0.0;
            if c2 > LOMB_DENOM_FLOOR {
                p += yc * yc / c2;
            }
            if s2 > LOMB_DENOM_FLOOR {
                p += ys * ys / s2;
            }
            0.5 * p
        }

        for rr in [
            {
                let mut v = Vec::with_capacity(300);
                let mut t = 0.0_f64;
                for _ in 0..300 {
                    let iv = 850.0 + 70.0 * (2.0 * PI * 0.1 * t).sin();
                    v.push(iv);
                    t += iv / 1000.0;
                }
                v
            },
            (0..180)
                .map(|i| 800.0 + 90.0 * (i as f64 * 1.7).sin() + 45.0 * (i as f64 * 2.9).cos())
                .collect::<Vec<_>>(),
        ] {
            let mut times = Vec::with_capacity(rr.len());
            let mut elapsed = 0.0;
            for &iv in &rr {
                elapsed += iv / 1000.0;
                times.push(elapsed);
            }
            let mean = rr.iter().sum::<f64>() / rr.len() as f64;
            let centred: Vec<f64> = rr.iter().map(|&x| x - mean).collect();
            let steps = ((TOTAL_HI_HZ - TOTAL_LO_HZ) / GRID_STEP_HZ).round() as usize;
            let grid: Vec<(f64, f64)> = (0..=steps)
                .map(|k| {
                    let hz = TOTAL_LO_HZ + k as f64 * GRID_STEP_HZ;
                    let ref_p = direct_two_pass_power(&times, &centred, hz);
                    let fast_p = lomb_scargle_power(&times, &centred, hz);
                    assert!(
                        (fast_p - ref_p).abs() <= 1e-10 * ref_p.abs().max(1.0),
                        "single-pass mismatch at hz={hz}: {fast_p} vs {ref_p}"
                    );
                    (hz, ref_p)
                })
                .collect();
            let total: f64 = grid.iter().map(|&(_, p)| p).sum();
            let mut peak_hz = PEAK_LO_HZ;
            let mut peak_p = f64::NEG_INFINITY;
            for &(hz, p) in &grid {
                if (PEAK_LO_HZ..=PEAK_HI_HZ).contains(&hz) && p > peak_p {
                    peak_hz = hz;
                    peak_p = p;
                }
            }
            let around: f64 = grid
                .iter()
                .filter(|&&(hz, _)| (hz - peak_hz).abs() <= PEAK_HALF_WIDTH_HZ + 1e-12)
                .map(|&(_, p)| p)
                .sum();
            let ref_coh = (around / total).clamp(0.0, 1.0);
            let got_coh = spectral_coherence(&rr);
            assert!(
                (got_coh - ref_coh).abs() <= 1e-12,
                "coherence mismatch: {got_coh} vs {ref_coh}"
            );
        }
    }
}
