// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Breath

//! Breath-pacer HRV coherence analysis.
//!
//! Computes RMSSD, SDNN, and coherence ratio from RR-interval series.
//! Used by the breath pacer and resonance frequency test.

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
    /// `rmssd / sdnn` clamped to `[0, 1]`.
    ///
    /// This is a ratio of two time-domain dispersion measures — how much of the
    /// total variability is beat-to-beat — and it is **not** the spectral
    /// coherence ratio of the resonance-breathing literature, which is computed
    /// from power around 0.1 Hz. The two do not agree and are not
    /// interchangeable. A number here is a summary of one RR series, not a
    /// physiological state and not evidence a breathing protocol worked.
    pub coherence: f64,
}

/// Compute RMSSD, SDNN, and coherence from RR intervals (in milliseconds).
///
/// Returns `None` if fewer than 2 intervals are provided.
///
/// RMSSD = √(mean(Δrr²)), where `Δrr = rr[i + 1] - rr[i]`
/// SDNN  = √(var(rr))
/// coherence = clamp(rmssd / (sdnn + ε), 0, 1)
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

    // Coherence ratio (clamped 0–1)
    let coherence = (rmssd / (sdnn + 1e-6)).clamp(0.0, 1.0);

    Some(HRVCoherence {
        rmssd,
        sdnn,
        coherence,
    })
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
        // coherence = 0/ε ≈ 0
        assert!(result.coherence < 0.01);
    }

    #[test]
    fn realistic_rr_intervals() {
        let rr = vec![
            812.0, 825.0, 798.0, 835.0, 810.0, 842.0, 790.0, 820.0, 808.0, 830.0,
        ];
        let result = compute_hrv_coherence(&rr).unwrap();
        assert!(result.rmssd > 10.0);
        assert!(result.sdnn > 5.0);
        assert!(result.coherence > 0.0);
    }

    #[test]
    fn high_variability() {
        let rr = vec![600.0, 1200.0, 600.0, 1200.0, 600.0];
        let result = compute_hrv_coherence(&rr).unwrap();
        // High RMSSD and SDNN, coherence clamped to 1.0
        assert!(result.coherence <= 1.0);
    }

    #[test]
    fn coherence_clamped_to_unit() {
        // When RMSSD > SDNN, coherence should be clamped to 1.0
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
}
