// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — SSGF Layer Cost Terms

//! Dimensionless component losses and their weighted model objective.
//! Inputs are unchecked caller-owned arrays; costs are not physiological measurements.

use serde::{Deserialize, Serialize};

/// Unvalidated dimensionless multipliers in the weighted objective.
///
/// Defaults: micro 1, c7=0.5, c8=0.3, c9=0.2, c10=0.4, reg 0.1,
/// c4_tcbo 0.3 and pgbo 0.05. Negative/nonfinite coefficients are not rejected.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CostWeights {
    /// Multiplier for one minus global phase coherence.
    pub micro: f64,
    /// Multiplier for Fiedler-column squared target error.
    pub c7: f64,
    /// Multiplier for layer-eight phase deviation divided by Fiedler value.
    pub c8: f64,
    /// Multiplier for the layer-nine row/probe error.
    pub c9: f64,
    /// Multiplier for mean squared protected-boundary coupling.
    pub c10: f64,
    /// Multiplier for the graph Frobenius and reciprocal-gap regulariser.
    pub reg: f64,
    /// Multiplier for the squared deficit below the TCBO model threshold.
    pub c4_tcbo: f64,
    /// Multiplier for the PGBO tensor Frobenius penalty.
    pub pgbo: f64,
}

impl Default for CostWeights {
    fn default() -> Self {
        Self {
            micro: 1.0,
            c7: 0.5,
            c8: 0.3,
            c9: 0.2,
            c10: 0.4,
            reg: 0.1,
            c4_tcbo: 0.3,
            pgbo: 0.05,
        }
    }
}

/// Unweighted component values and their weighted sum.
///
/// All are dimensionless model quantities. Default yields zero fields and
/// is not an evaluated state or evidence of a physical/biological outcome.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct CostBreakdown {
    /// One minus global phase coherence; empty phase input yields 1.
    pub c_micro: f64,
    /// Squared difference of actual/target eigenvector column 1.
    pub c7_symbolic: f64,
    /// Layer-eight circular-mean deviation divided by bounded Fiedler value.
    pub c8_phase: f64,
    /// Layer-nine row mean error, or explicit probe mean squared error.
    pub c9_memory: f64,
    /// Mean squared matrix entries crossing the protection mask.
    pub c10_boundary: f64,
    /// Graph Frobenius plus reciprocal second-eigenvalue regularisation.
    pub r_graph: f64,
    /// Squared positive deficit below the supplied TCBO threshold.
    pub c4_tcbo: f64,
    /// Scaled squared Frobenius norm of the optional PGBO tensor.
    pub c_pgbo: f64,
    /// Sum of each component multiplied by the corresponding CostWeights field.
    pub u_total: f64,
}

/// Return 1-R for the entire radian phase slice; empty returns 1.
///
/// Finite inputs yield `[0,1]`; nonfinite values are not validated.
pub fn cost_micro(theta: &[f64]) -> f64 {
    let n = theta.len() as f64;
    if n < 1.0 {
        return 1.0;
    }
    let (sum_sin, sum_cos) = theta
        .iter()
        .fold((0.0, 0.0), |(s, c), &th| (s + th.sin(), c + th.cos()));
    let r = ((sum_sin / n).powi(2) + (sum_cos / n).powi(2))
        .sqrt()
        .clamp(0.0, 1.0);
    1.0 - r
}

/// Sum squared differences of column 1 in two row-major n*n bases.
///
/// Returns 0 for n<2 or either length<2*n. That guard is not full shape
/// validation: caller must supply complete n*n arrays or indexing may panic.
/// Sign/basis ambiguity is not corrected here.
pub fn cost_c7_symbolic(eigvecs: &[f64], phi_target: &[f64], n: usize) -> f64 {
    let Some(n_sq) = n.checked_mul(n) else {
        return 0.0;
    };
    if n < 2 || eigvecs.len() < n_sq || phi_target.len() < n_sq {
        return 0.0;
    }
    // Compare Fiedler vector (column 1) between actual and target
    let mut sum_sq = 0.0;
    for row in 0..n {
        let actual = eigvecs[row * n + 1];
        let target = phi_target[row * n + 1];
        let diff = actual - target;
        sum_sq += diff * diff;
    }
    sum_sq
}

/// Return sin(`theta[7]`-circular_mean(theta))^2/max(`eigvals[1]`,1e-12).
///
/// Phases are radians; absent node 7 or eigenvalue 1 returns 0. Uses the
/// entire phase slice, without finite-value or ordering validation.
pub fn cost_c8_phase(theta: &[f64], eigvals: &[f64]) -> f64 {
    if eigvals.len() < 2 {
        return 0.0;
    }
    let fiedler_val = eigvals[1].max(1e-12);
    let layer_idx = 7; // L8 = index 7
    if layer_idx >= theta.len() {
        return 0.0;
    }

    // Phase deviation from circular mean
    let n = theta.len() as f64;
    let (sum_sin, sum_cos) = theta
        .iter()
        .fold((0.0, 0.0), |(s, c), &th| (s + th.sin(), c + th.cos()));
    let mean_phase = (sum_sin / n).atan2(sum_cos / n);
    let delta = theta[layer_idx] - mean_phase;
    let phase_err = delta.sin().powi(2);
    phase_err / fiedler_val
}

/// Evaluate the default row 8 objective or explicit overlapping-prefix probes.
///
/// With None, return(sum_j `W[8,j]`/n-1)^2, including the diagonal; n<9
/// or a matrix shorter than n*n returns 0. With Some, ignore n and average
/// squared errors across min(w.len(), probes.len()); empty overlap returns 0.
/// No physical memory or measurement interpretation is established.
pub fn cost_c9_memory(w: &[f64], n: usize, memory_probes: Option<&[f64]>) -> f64 {
    if let Some(probes) = memory_probes {
        let mut sum_sq = 0.0;
        let len = w.len().min(probes.len());
        for i in 0..len {
            let diff = w[i] - probes[i];
            sum_sq += diff * diff;
        }
        return sum_sq / len.max(1) as f64;
    }

    // Default: connectivity at L9 (index 8)
    let l9_idx = 8;
    if l9_idx >= n || w.len() < n * n {
        return 0.0;
    }
    let mut row_sum = 0.0;
    for j in 0..n {
        row_sum += w[l9_idx * n + j];
    }
    let norm_conn = row_sum / n.max(1) as f64;
    let target = 1.0;
    (norm_conn - target).powi(2)
}

/// Average squared W entries crossing protected/unprotected nodes.
///
/// Counts both ordered directions. Empty mask, no protected entries or
/// exactly n protected entries returns 0. Otherwise require n flags and
/// at least n*n row-major weights; incomplete inputs can panic. Oversized
/// masks alter the protected-count shortcut; use exactly n flags.
///
/// # Examples
///
/// ```
/// use fluctara_ssgf::costs::{cost_c10_boundary, cost_c9_memory};
/// assert_eq!(cost_c10_boundary(&[0.,2.,2.,0.], 2, &[true,false]), 4.);
/// assert_eq!(cost_c9_memory(&[1.,3.,99.], 2, Some(&[0.,1.])), 2.5);
/// assert_eq!(cost_c9_memory(&[0.;4], 2, None), 0.);
/// ```
pub fn cost_c10_boundary(w: &[f64], n: usize, protected_mask: &[bool]) -> f64 {
    let Some(n_sq) = n.checked_mul(n) else {
        return 0.0;
    };
    if n == 0 || protected_mask.len() < n || w.len() < n_sq {
        return 0.0;
    }
    let mask = &protected_mask[..n];
    let prot_count: usize = mask.iter().filter(|&&v| v).count();
    if prot_count == 0 || prot_count == n {
        return 0.0;
    }

    let mut sum_sq = 0.0;
    let mut count = 0;
    for i in 0..n {
        for j in 0..n {
            if mask[i] != mask[j] {
                let v = w[i * n + j];
                sum_sq += v * v;
                count += 1;
            }
        }
    }
    sum_sq / count.max(1) as f64
}

/// Return alpha_frob*sum(W^2)+alpha_gap/(`eigvals[1]`+1e-8).
///
/// Uses every supplied weight. With fewer than 2 eigenvalues, the gap
/// multiplier is 1 instead. Scalars/order/finiteness are not validated.
pub fn regularise_graph(w: &[f64], eigvals: &[f64], alpha_frob: f64, alpha_gap: f64) -> f64 {
    let frob: f64 = w.iter().map(|&v| v * v).sum();
    let gap_penalty = if eigvals.len() >= 2 {
        1.0 / (eigvals[1] + 1e-8)
    } else {
        1.0
    };
    alpha_frob * frob + alpha_gap * gap_penalty
}

/// Return max(tau_h1-p_h1,0)^2 from supplied dimensionless scalars.
///
/// No observer runs here; bounds, provenance and finiteness are unchecked.
pub fn cost_c4_tcbo(p_h1: f64, tau_h1: f64) -> f64 {
    let deficit = (tau_h1 - p_h1).max(0.0);
    deficit * deficit
}

/// Return alpha_frob*sum(H^2), or 0 for None.
///
/// Uses the entire supplied tensor slice; no dimension/finiteness validation.
pub fn cost_pgbo(h_munu: Option<&[f64]>, alpha_frob: f64) -> f64 {
    match h_munu {
        Some(h) => alpha_frob * h.iter().map(|&v| v * v).sum::<f64>(),
        None => 0.0,
    }
}

/// Evaluate eight components and their CostWeights-weighted sum.
///
/// Require finite theta/n-sized state and row-major n*n W/bases, exactly n
/// mask flags, and ordered n eigenvalues. Optional H is consumed in full.
/// There is no aggregate validation; component shortcuts do not guarantee
/// invalid shapes are safe. Uses default C9 row loss (no explicit probes),
/// graph coefficients 0.01/0.1, TCBO threshold 0.72 and PGBO coefficient 0.01.
/// No inputs are mutated; returns the complete unweighted breakdown.
#[allow(clippy::too_many_arguments)]
pub fn compute_costs(
    theta: &[f64],
    w: &[f64],
    n: usize,
    eigvals: &[f64],
    eigvecs: &[f64],
    phi_target: &[f64],
    protected_mask: &[bool],
    weights: &CostWeights,
    p_h1: f64,
    h_munu: Option<&[f64]>,
) -> CostBreakdown {
    let cm = cost_micro(theta);
    let c7 = cost_c7_symbolic(eigvecs, phi_target, n);
    let c8 = cost_c8_phase(theta, eigvals);
    let c9 = cost_c9_memory(w, n, None);
    let c10 = cost_c10_boundary(w, n, protected_mask);
    let rg = regularise_graph(w, eigvals, 0.01, 0.1);
    let c4t = cost_c4_tcbo(p_h1, 0.72);
    let cpg = cost_pgbo(h_munu, 0.01);

    let u_total = weights.micro * cm
        + weights.c7 * c7
        + weights.c8 * c8
        + weights.c9 * c9
        + weights.c10 * c10
        + weights.reg * rg
        + weights.c4_tcbo * c4t
        + weights.pgbo * cpg;

    CostBreakdown {
        c_micro: cm,
        c7_symbolic: c7,
        c8_phase: c8,
        c9_memory: c9,
        c10_boundary: c10,
        r_graph: rg,
        c4_tcbo: c4t,
        c_pgbo: cpg,
        u_total,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_cost_micro_synced() {
        let theta = vec![0.5; 16]; // all equal
        let c = cost_micro(&theta);
        assert!(c < 0.01, "Synced phases should give low cost, got {c}");
    }

    #[test]
    fn test_cost_micro_desynced() {
        let tau = std::f64::consts::TAU;
        let theta: Vec<f64> = (0..4).map(|i| i as f64 * tau / 4.0).collect();
        let c = cost_micro(&theta);
        assert!(c > 0.9, "Uniform phases should give cost near 1, got {c}");
    }

    #[test]
    fn test_c7_zero_when_aligned() {
        let n = 4;
        let eigvecs = vec![1.0; n * n]; // same as target
        let phi_target = vec![1.0; n * n];
        let c = cost_c7_symbolic(&eigvecs, &phi_target, n);
        assert!(c < 1e-12, "Aligned should give 0, got {c}");
    }

    #[test]
    fn test_c10_zero_when_no_boundary() {
        let n = 4;
        let w = vec![1.0; n * n];
        let mask = vec![false; n]; // no protection
        let c = cost_c10_boundary(&w, n, &mask);
        assert!(c < 1e-12, "No boundary should give 0, got {c}");
    }

    #[test]
    fn test_c10_nonzero_with_boundary() {
        let n = 4;
        let w = vec![1.0; n * n];
        let mask = vec![true, true, false, false]; // half protected
        let c = cost_c10_boundary(&w, n, &mask);
        assert!(c > 0.0, "Cross-boundary weights should give nonzero cost");
    }

    #[test]
    fn test_c4_tcbo_above_threshold() {
        assert!(cost_c4_tcbo(0.9, 0.72) < 1e-12);
    }

    #[test]
    fn test_c4_tcbo_below_threshold() {
        let c = cost_c4_tcbo(0.5, 0.72);
        let expected = (0.72 - 0.5_f64).powi(2);
        assert!((c - expected).abs() < 1e-12);
    }

    #[test]
    fn test_regularise_graph() {
        let w = vec![0.0, 1.0, 0.5, 1.0, 0.0, 0.8, 0.5, 0.8, 0.0];
        let eigvals = vec![0.0, 0.5, 1.5];
        let rg = regularise_graph(&w, &eigvals, 0.01, 0.1);
        let frob: f64 = w.iter().map(|&v| v * v).sum();
        let expected = 0.01 * frob + 0.1 / (0.5 + 1e-8);
        assert!((rg - expected).abs() < 1e-8);
    }

    #[test]
    fn test_compute_costs_total() {
        let n = 4;
        let theta = vec![0.1, 0.2, 0.3, 0.4];
        let w = vec![0.0; n * n];
        let eigvals = vec![0.0, 0.5, 1.0, 1.5];
        let eigvecs = vec![0.0; n * n];
        let phi_target = vec![0.0; n * n];
        let mask = vec![false; n];
        let weights = CostWeights::default();

        let cb = compute_costs(
            &theta,
            &w,
            n,
            &eigvals,
            &eigvecs,
            &phi_target,
            &mask,
            &weights,
            0.5,
            None,
        );
        assert!(cb.u_total > 0.0, "Total cost should be positive");
        assert!(cb.c_micro > 0.0, "Micro cost should be positive");
    }

    #[test]
    fn test_cost_c7_and_c10_guard_short_slices_without_panic() {
        assert_eq!(cost_c7_symbolic(&[0.0; 8], &[0.0; 8], 4), 0.0);
        assert_eq!(
            cost_c10_boundary(&[1.0; 4], 4, &[true, false, true, false]),
            0.0
        );
        assert_eq!(cost_c10_boundary(&[1.0; 16], 4, &[true, false]), 0.0);
    }
}
