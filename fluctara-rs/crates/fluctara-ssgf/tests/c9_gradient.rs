// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Public C9 derivative and outer-cycle regressions

//! Exercise the exported derivatives against their actual public loss functions.

use fluctara_physics::params::{OMEGA_N, build_knm_matrix};
use fluctara_ssgf::costs::{CostWeights, cost_c9_memory, cost_c10_boundary, regularise_graph};
use fluctara_ssgf::decoder::{
    GradientMethod, decode_gram_softplus, decode_rbf, gradient_analytic_gram,
    gradient_analytic_rbf, gradient_fd,
};
use fluctara_ssgf::{SSGFConfig, SSGFEngine};

/// Select C9's `weight` and optionally the other differentiable matrix costs.
/// The returned weights freeze every phase/eigenpair-dependent cost at zero.
fn weights(weight: f64, mixed: bool) -> CostWeights {
    CostWeights {
        micro: 0.0,
        c7: 0.0,
        c8: 0.0,
        c9: weight,
        c10: if mixed { 0.4 } else { 0.0 },
        reg: if mixed { 0.1 } else { 0.0 },
        c4_tcbo: 0.0,
        pgbo: 0.0,
    }
}

/// Compare each component of `actual` and `expected` at a strict absolute bound.
/// Non-finite values and differing shapes fail instead of hiding in a norm.
fn assert_components(actual: &[f64], expected: &[f64], tolerance: f64) {
    assert_eq!(actual.len(), expected.len());
    for (index, (a, e)) in actual.iter().zip(expected).enumerate() {
        assert!(a.is_finite() && e.is_finite());
        assert!(
            (a - e).abs() <= tolerance,
            "component {index}: {a} differs from {e} by {}",
            (a - e).abs()
        );
    }
}

/// Compare a public decoder's weighted gradient with public central differences.
/// `n` covers absent, first-present and production L9 sizes; `rbf` selects the
/// public decoder, `sigma` its kernel scale, and `mixed` adds C10/Frobenius costs.
fn compare_gradient(n: usize, rbf: bool, sigma: f64, weight: f64, mixed: bool) {
    let z: Vec<f64> = if rbf {
        (0..n * 3)
            .map(|i| (i as f64 * 0.37).sin() * 0.7 + i as f64 * 0.01)
            .collect()
    } else {
        (0..n * (n - 1) / 2)
            .map(|i| (i as f64 * 0.31).sin() * 0.7 - 0.2)
            .collect()
    };
    let decode = |z: &[f64], n: usize, w: &mut [f64]| {
        if rbf {
            decode_rbf(z, n, sigma, w);
        } else {
            decode_gram_softplus(z, n, w);
        }
    };
    let mut w = vec![0.0; n * n];
    decode(&z, n, &mut w);
    let mask: Vec<bool> = (0..n).map(|i| i % 3 == 0).collect();
    let weights = weights(weight, mixed);
    let mut du_dw = vec![0.0; n * n];
    let actual = if rbf {
        gradient_analytic_rbf(&z, n, sigma, &w, &mask, &weights, &mut du_dw)
    } else {
        gradient_analytic_gram(&z, n, &w, &mask, &weights, &mut du_dw)
    };
    let mut loss = |w: &[f64]| {
        weights.c9 * cost_c9_memory(w, n, None)
            + weights.c10 * cost_c10_boundary(w, n, &mask)
            + weights.reg * regularise_graph(w, &[], 0.01, 0.0)
    };
    let mut scratch = vec![0.0; n * n];
    let expected = gradient_fd(&z, n, &mut scratch, &decode, &mut loss, 1e-6);
    assert_components(&actual, &expected, 2e-9);
    if !mixed && (n < 9 || weight == 0.0) {
        assert!(actual.iter().all(|&value| value == 0.0));
    } else {
        assert!(expected.iter().any(|value| value.abs() > 1e-5));
    }
}

/// Check Gram C9 magnitude and zero cases at all three meaningful layer sizes.
#[test]
fn gram_c9_matches_public_finite_differences() {
    for n in [8, 9, 16] {
        for weight in [0.0, 0.2, 1.0] {
            compare_gradient(n, false, 1.0, weight, false);
        }
    }
}

/// Check RBF C9 magnitude across layer boundaries and two nontrivial bandwidths.
#[test]
fn rbf_c9_matches_public_finite_differences() {
    for n in [8, 9, 16] {
        for sigma in [0.4, 1.3] {
            for weight in [0.0, 0.2, 1.0] {
                compare_gradient(n, true, sigma, weight, false);
            }
        }
    }
}

/// A positive bandwidth below 1e-6 must retain the decoder's actual scale.
/// Compare dimensionless scaled derivatives so the finite-difference accuracy
/// is unchanged when both coordinates and bandwidth shrink by the same factor.
#[test]
fn rbf_c9_preserves_small_positive_bandwidth() {
    let n = 9;
    let sigma = 1e-7;
    let z: Vec<f64> = (0..n * 3)
        .map(|i| sigma * (i as f64 * 0.37).sin())
        .collect();
    let mut w = vec![0.0; n * n];
    decode_rbf(&z, n, sigma, &mut w);
    let weights = weights(0.2, false);
    let mut du_dw = vec![0.0; n * n];
    let actual = gradient_analytic_rbf(&z, n, sigma, &w, &[], &weights, &mut du_dw);
    let decode = |z: &[f64], n: usize, w: &mut [f64]| decode_rbf(z, n, sigma, w);
    let mut loss = |w: &[f64]| weights.c9 * cost_c9_memory(w, n, None);
    let mut scratch = vec![0.0; n * n];
    let expected = gradient_fd(&z, n, &mut scratch, &decode, &mut loss, sigma * 1e-6);
    let scaled_actual: Vec<f64> = actual.iter().map(|g| g * sigma).collect();
    let scaled_expected: Vec<f64> = expected.iter().map(|g| g * sigma).collect();
    assert_components(&scaled_actual, &scaled_expected, 2e-9);
    assert!(scaled_expected.iter().any(|g| g.abs() > 1e-5));
}

/// C9 correction must compose with the separately weighted boundary/Frobenius terms.
#[test]
fn gram_mixed_matrix_costs_match_public_finite_differences() {
    compare_gradient(16, false, 1.0, 0.2, true);
}

/// RBF pair derivatives must retain the original boundary/Frobenius contributions.
#[test]
fn rbf_mixed_matrix_costs_match_public_finite_differences() {
    compare_gradient(16, true, 0.8, 0.2, true);
}

/// Compare repeated real engine updates through `decoder` and its two public modes.
/// Both engines start with the same seed, phase inputs and C9-only objective.
fn compare_outer_steps(decoder: &str) {
    let config = SSGFConfig {
        decoder: decoder.to_owned(),
        cost_weights: weights(0.2, false),
        noise_amp: 0.0,
        n_micro: 1,
        pgbo_enabled: false,
        seed: 137,
        ..SSGFConfig::default()
    };
    let omega = OMEGA_N.to_vec();
    let k: Vec<f64> = build_knm_matrix().into_iter().flatten().collect();
    let mut analytic = SSGFEngine::new(&omega, &k, config.clone());
    let mut finite = SSGFEngine::new(
        &omega,
        &k,
        SSGFConfig {
            gradient_method: GradientMethod::FiniteDifference,
            ..config
        },
    );
    if decoder == "rbf" {
        let z: Vec<f64> = (0..16 * 3).map(|i| (i as f64 * 0.37).sin()).collect();
        analytic.ns.z.clone_from(&z);
        finite.ns.z = z;
    }
    for step in 0..3 {
        let a = analytic.outer_step();
        let f = finite.outer_step();
        assert_eq!(a.step, step);
        assert_eq!(f.step, step);
        assert!(a.w_valid && a.eigval_ordered && f.w_valid && f.eigval_ordered);
        assert!((a.costs.u_total - f.costs.u_total).abs() < 2e-9);
        assert_components(&analytic.ns.z, &finite.ns.z, 2e-9);
        assert_components(&analytic.ns.w, &finite.ns.w, 2e-9);
        assert_components(&analytic.ns.theta, &finite.ns.theta, 2e-9);
    }
    assert_eq!(analytic.step_count(), 3);
    assert_eq!(finite.step_count(), 3);
}

/// Exercise the production Gram outer-cycle dispatch without private gradient calls.
#[test]
fn gram_outer_steps_match_finite_difference_mode() {
    compare_outer_steps("gram_softplus");
}

/// Exercise the real RBF outer-cycle dispatch over repeated latent updates.
#[test]
fn rbf_outer_steps_match_finite_difference_mode() {
    compare_outer_steps("rbf");
}
