// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Fusion

//! Multi-sensor biometric fusion via confidence-weighted averaging.
//!
//! Combines readings from multiple devices into a single reliable estimate
//! using device reliability priors, Z-score outlier rejection, and
//! coefficient-of-variation agreement scoring.

/// Result of fusing multiple sensor readings.
#[derive(Debug, Clone)]
pub struct FusedResult {
    /// The fused reading, in whatever unit the inputs carried, rounded to four
    /// decimal places.
    pub value: f64,
    /// A heuristic score in `[0, 0.99]`, rounded to three decimals: the mean of
    /// the retained input weights plus up to 0.1 for having several sources.
    /// It is not a probability and not a calibrated uncertainty — it inherits
    /// whatever the caller's per-device weights meant, and adds a bonus for
    /// agreement between devices that may share the same bias.
    pub confidence: f64,
    /// How many readings survived outlier rejection and were actually fused.
    /// When rejection removed every reading, all of them are restored and this
    /// equals the input count.
    pub source_count: usize,
    /// `1 −` the weighted coefficient of variation of the retained readings,
    /// clamped to `[0, 1]` and rounded to three decimals. The coefficient is
    /// taken as zero whenever the fused value is within `1e-6` of zero, so a
    /// quantity that legitimately fuses near zero reports perfect agreement
    /// however far its readings were apart.
    pub agreement: f64,
    /// How many readings were rejected as outliers. Zero when rejection removed
    /// everything and the fallback restored them all, which is indistinguishable
    /// here from nothing having been rejected.
    pub outliers_rejected: usize,
}

/// Fuse weighted (value, weight) pairs with Z-score outlier rejection.
///
/// ```
/// use fluctara_analytics::fusion::fuse_weighted;
///
/// let readings = vec![(72.0, 0.9), (73.0, 0.85), (71.0, 0.8)];
/// let result = fuse_weighted(&readings, 2.5);
/// assert!((result.value - 72.0).abs() < 1.0);
/// assert!(result.confidence > 0.5);
/// ```
pub fn fuse_weighted(weighted: &[(f64, f64)], outlier_z: f64) -> FusedResult {
    if weighted.is_empty() {
        return FusedResult {
            value: 0.0,
            confidence: 0.0,
            source_count: 0,
            agreement: 0.0,
            outliers_rejected: 0,
        };
    }

    if weighted.len() == 1 {
        let (v, w) = weighted[0];
        return FusedResult {
            value: v,
            confidence: w,
            source_count: 1,
            agreement: 1.0,
            outliers_rejected: 0,
        };
    }

    // Weighted mean and std
    let total_w: f64 = weighted.iter().map(|(_, w)| w).sum();
    let w_mean = weighted.iter().map(|(v, w)| v * w).sum::<f64>() / total_w.max(1e-9);
    let w_var = weighted
        .iter()
        .map(|(v, w)| w * (v - w_mean).powi(2))
        .sum::<f64>()
        / total_w.max(1e-9);
    let w_std = if w_var > 0.0 { w_var.sqrt() } else { 0.0 };

    // Outlier rejection
    let mut kept = Vec::with_capacity(weighted.len());
    let mut rejected = 0usize;

    for &(v, w) in weighted {
        if w_std > 0.0 && (v - w_mean).abs() > outlier_z * w_std {
            rejected += 1;
        } else {
            kept.push((v, w));
        }
    }

    // Fallback: if everything rejected, keep all
    if kept.is_empty() {
        kept.extend_from_slice(weighted);
        rejected = 0;
    }

    // Confidence-weighted average
    let kept_w: f64 = kept.iter().map(|(_, w)| w).sum();
    let fused_val = kept.iter().map(|(v, w)| v * w).sum::<f64>() / kept_w.max(1e-9);

    // Agreement: 1 - CV
    let spread = (kept
        .iter()
        .map(|(v, w)| w * (v - fused_val).powi(2))
        .sum::<f64>()
        / kept_w.max(1e-9))
    .sqrt();
    let cv = if fused_val.abs() > 1e-6 {
        spread / fused_val.abs()
    } else {
        0.0
    };
    let agreement = (1.0 - cv).clamp(0.0, 1.0);

    // Aggregate confidence
    let mean_conf = kept_w / kept.len() as f64;
    let multi_device_bonus = (0.03 * (kept.len() as f64 - 1.0)).min(0.1);
    let confidence = (mean_conf + multi_device_bonus).min(0.99);

    FusedResult {
        value: (fused_val * 10000.0).round() / 10000.0,
        confidence: (confidence * 1000.0).round() / 1000.0,
        source_count: kept.len(),
        agreement: (agreement * 1000.0).round() / 1000.0,
        outliers_rejected: rejected,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_input() {
        let r = fuse_weighted(&[], 2.5);
        assert_eq!(r.source_count, 0);
        assert_eq!(r.value, 0.0);
    }

    #[test]
    fn single_reading() {
        let r = fuse_weighted(&[(72.0, 0.9)], 2.5);
        assert_eq!(r.value, 72.0);
        assert_eq!(r.confidence, 0.9);
        assert_eq!(r.source_count, 1);
        assert_eq!(r.agreement, 1.0);
    }

    #[test]
    fn three_agreeing_readings() {
        let r = fuse_weighted(&[(72.0, 0.9), (73.0, 0.85), (71.5, 0.8)], 2.5);
        assert!((r.value - 72.0).abs() < 1.0);
        assert!(r.confidence > 0.5);
        assert!(r.agreement > 0.9);
        assert_eq!(r.outliers_rejected, 0);
    }

    #[test]
    fn outlier_rejected() {
        // Large cluster of agreeing readings + one extreme outlier
        let mut readings = vec![
            (72.0, 0.9),
            (73.0, 0.85),
            (71.0, 0.8),
            (72.5, 0.9),
            (71.5, 0.85),
        ];
        readings.push((500.0, 0.5)); // extreme outlier
        let r = fuse_weighted(&readings, 2.5);
        assert!(r.outliers_rejected >= 1);
        assert!(r.value < 80.0);
    }

    #[test]
    fn all_outliers_fallback() {
        // If outlier_z is very small, all might be rejected → fallback
        let r = fuse_weighted(&[(72.0, 0.9), (73.0, 0.85)], 0.001);
        // One or both rejected, then fallback keeps all
        assert!(r.source_count > 0);
    }

    #[test]
    fn confidence_capped() {
        let readings: Vec<(f64, f64)> = (0..20).map(|_| (72.0, 0.99)).collect();
        let r = fuse_weighted(&readings, 2.5);
        assert!(r.confidence <= 0.99);
    }

    #[test]
    fn multi_device_bonus() {
        let r2 = fuse_weighted(&[(72.0, 0.8), (72.0, 0.8)], 2.5);
        let r1 = fuse_weighted(&[(72.0, 0.8)], 2.5);
        assert!(r2.confidence > r1.confidence);
    }

    #[test]
    fn near_zero_values() {
        let r = fuse_weighted(&[(0.001, 0.9), (0.002, 0.85), (-0.001, 0.8)], 2.5);
        assert!(r.value.abs() < 0.01);
        // CV undefined for near-zero → agreement stays reasonable
    }
}
