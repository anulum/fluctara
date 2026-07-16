// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Differential-Privacy Mechanism Primitives

//! Calibrated differential-privacy primitives.
//!
//! * Laplace mechanism — Dwork & Roth (2014), *The Algorithmic Foundations of
//!   Differential Privacy*, Theorem 3.6: adding `Lap(Δ₁/ε)` noise per
//!   coordinate to a query with L1 sensitivity `Δ₁` yields pure `ε`-DP.
//! * Analytic Gaussian mechanism — Balle & Wang (2018), *Improving the
//!   Gaussian Mechanism for Differential Privacy: Analytical Calibration and
//!   Optimal Denoising* (ICML), Theorem 8: `N(0, σ²)` noise on a query with
//!   L2 sensitivity `Δ₂` is `(ε, δ)`-DP iff
//!   `Φ(Δ₂/(2σ) − εσ/Δ₂) − e^ε · Φ(−Δ₂/(2σ) − εσ/Δ₂) ≤ δ`.
//!   Unlike the classical `σ = Δ₂·√(2·ln(1.25/δ))/ε` bound this
//!   characterisation is exact and valid for every `ε > 0`, not only `ε < 1`.
//! * Norm clipping bounds the sensitivity contract that both mechanisms
//!   require — without a finite clip bound no calibrated noise scale exists.

use crate::distributions::normal_cdf;
use rand::{Rng, RngExt};

/// Relative bisection tolerance for the analytic Gaussian calibration.
const SIGMA_REL_TOL: f64 = 1e-12;
/// Hard iteration cap for bracketing and bisection.
const CALIBRATION_MAX_ITER: usize = 200;
/// Largest ε accepted by the analytic calibration (`e^ε` must stay finite
/// with headroom for the `e^ε · Φ(·)` product in the privacy profile).
const EPSILON_MAX: f64 = 500.0;

/// Noise mechanism selector for a differentially private release.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DpMechanism {
    /// Pure ε-DP via Laplace noise calibrated to the L1 sensitivity.
    Laplace,
    /// (ε, δ)-DP via Gaussian noise with analytic calibration (Balle & Wang 2018).
    Gaussian,
}

impl DpMechanism {
    /// Parse a mechanism name (`"laplace"` / `"gaussian"`, case-insensitive).
    pub fn from_name(name: &str) -> Option<Self> {
        match name.to_ascii_lowercase().as_str() {
            "laplace" => Some(Self::Laplace),
            "gaussian" => Some(Self::Gaussian),
            _ => None,
        }
    }
}

/// `true` iff `x` is finite and strictly positive (`false` for NaN).
pub(crate) fn positive_finite(x: f64) -> bool {
    x.is_finite() && x > 0.0
}

/// Zero non-finite coordinates so a hostile client cannot poison the norm.
fn sanitise(values: &[f64]) -> Vec<f64> {
    values
        .iter()
        .map(|&v| if v.is_finite() { v } else { 0.0 })
        .collect()
}

/// Project `values` onto the L1 ball of radius `bound`.
///
/// Non-finite coordinates are zeroed first; a non-positive or non-finite
/// `bound` yields the zero vector (the only point in a degenerate ball).
pub fn clip_l1(values: &[f64], bound: f64) -> Vec<f64> {
    let v = sanitise(values);
    if !positive_finite(bound) {
        return vec![0.0; v.len()];
    }
    let norm: f64 = v.iter().map(|x| x.abs()).sum();
    if norm <= bound {
        return v;
    }
    let s = bound / norm;
    v.into_iter().map(|x| x * s).collect()
}

/// Project `values` onto the L2 ball of radius `bound`.
///
/// Non-finite coordinates are zeroed first; a non-positive or non-finite
/// `bound` yields the zero vector.
pub fn clip_l2(values: &[f64], bound: f64) -> Vec<f64> {
    let v = sanitise(values);
    if !positive_finite(bound) {
        return vec![0.0; v.len()];
    }
    let norm: f64 = v.iter().map(|x| x * x).sum::<f64>().sqrt();
    if norm <= bound {
        return v;
    }
    let s = bound / norm;
    v.into_iter().map(|x| x * s).collect()
}

/// Inverse CDF of `Laplace(0, scale)` at `u ∈ [0, 1)`.
///
/// `x = scale·ln(2u)` on the negative branch and `x = −scale·ln(2(1−u))` on
/// the positive one. The `u = 0` endpoint is clamped so the transform never
/// returns `−∞`.
pub fn laplace_inverse_cdf(u: f64, scale: f64) -> f64 {
    if u < 0.5 {
        scale * (2.0 * u).max(f64::MIN_POSITIVE).ln()
    } else {
        -scale * (2.0 * (1.0 - u)).ln()
    }
}

/// Draw one `Laplace(0, scale)` sample by inverse-CDF transform.
pub fn laplace_sample<R: Rng + ?Sized>(rng: &mut R, scale: f64) -> f64 {
    laplace_inverse_cdf(rng.random(), scale)
}

/// Privacy profile of the Gaussian mechanism (Balle & Wang 2018, Theorem 8).
///
/// Returns the smallest δ for which `N(0, σ²)` noise on a query with L2
/// sensitivity `sensitivity` is `(epsilon, δ)`-DP. Decreasing in `sigma`.
fn gaussian_privacy_profile(sigma: f64, epsilon: f64, sensitivity: f64) -> f64 {
    let a = sensitivity / (2.0 * sigma) - epsilon * sigma / sensitivity;
    let b = -sensitivity / (2.0 * sigma) - epsilon * sigma / sensitivity;
    normal_cdf(a) - epsilon.exp() * normal_cdf(b)
}

/// Minimal Gaussian noise standard deviation for an `(epsilon, delta)`-DP
/// release of a query with L2 sensitivity `sensitivity`.
///
/// Solves the Balle & Wang (2018, Theorem 8) characterisation by bisection
/// on the (monotone decreasing) privacy profile, so the returned σ satisfies
/// the exact `(ε, δ)` inequality for every `ε ∈ (0, 500]` — no `ε < 1`
/// restriction. Returns `None` when `epsilon`, `delta`, or `sensitivity`
/// falls outside its valid domain.
pub fn analytic_gaussian_sigma(epsilon: f64, delta: f64, sensitivity: f64) -> Option<f64> {
    if !positive_finite(epsilon) || epsilon > EPSILON_MAX {
        return None;
    }
    if delta.is_nan() || delta <= 0.0 || delta >= 1.0 {
        return None;
    }
    if !positive_finite(sensitivity) {
        return None;
    }

    // Bracket: grow `hi` until the profile drops to δ; `σ → 0⁺` gives profile 1.
    let mut hi = sensitivity.max(sensitivity / epsilon);
    let mut iter = 0;
    while gaussian_privacy_profile(hi, epsilon, sensitivity) > delta {
        hi *= 2.0;
        iter += 1;
        if iter > CALIBRATION_MAX_ITER {
            return None;
        }
    }
    let mut lo = 0.0;
    for _ in 0..CALIBRATION_MAX_ITER {
        if (hi - lo) <= SIGMA_REL_TOL * hi {
            break;
        }
        let mid = 0.5 * (lo + hi);
        if gaussian_privacy_profile(mid, epsilon, sensitivity) > delta {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    // The upper end of the bracket always satisfies the (ε, δ) inequality.
    Some(hi)
}

#[cfg(test)]
mod tests {
    use super::*;
    use rand::SeedableRng;
    use rand::rngs::StdRng;

    #[test]
    fn mechanism_names_parse_case_insensitively() {
        assert_eq!(
            DpMechanism::from_name("laplace"),
            Some(DpMechanism::Laplace)
        );
        assert_eq!(
            DpMechanism::from_name("GAUSSIAN"),
            Some(DpMechanism::Gaussian)
        );
        assert_eq!(DpMechanism::from_name("exponential"), None);
    }

    #[test]
    fn clip_l1_scales_only_above_the_bound() {
        assert_eq!(clip_l1(&[0.5, -0.25], 1.0), vec![0.5, -0.25]);
        let clipped = clip_l1(&[3.0, -1.0], 1.0);
        let norm: f64 = clipped.iter().map(|x| x.abs()).sum();
        assert!((norm - 1.0).abs() < 1e-12);
        assert!((clipped[0] - 0.75).abs() < 1e-12);
        assert!((clipped[1] + 0.25).abs() < 1e-12);
    }

    #[test]
    fn clip_l2_scales_only_above_the_bound() {
        assert_eq!(clip_l2(&[0.6, 0.8], 1.0), vec![0.6, 0.8]);
        let clipped = clip_l2(&[3.0, 4.0], 1.0);
        let norm: f64 = clipped.iter().map(|x| x * x).sum::<f64>().sqrt();
        assert!((norm - 1.0).abs() < 1e-12);
        assert!((clipped[0] - 0.6).abs() < 1e-12);
        assert!((clipped[1] - 0.8).abs() < 1e-12);
    }

    #[test]
    fn clipping_zeroes_non_finite_coordinates_and_degenerate_bounds() {
        assert_eq!(
            clip_l1(&[f64::NAN, f64::INFINITY, 0.5], 1.0),
            vec![0.0, 0.0, 0.5]
        );
        assert_eq!(clip_l2(&[1.0, 2.0], 0.0), vec![0.0, 0.0]);
        assert_eq!(clip_l1(&[1.0], f64::NAN), vec![0.0]);
    }

    #[test]
    fn laplace_sample_matches_distribution_moments() {
        let mut rng = StdRng::seed_from_u64(42);
        let scale = 2.0;
        let n = 200_000;
        let samples: Vec<f64> = (0..n).map(|_| laplace_sample(&mut rng, scale)).collect();
        let mean = samples.iter().sum::<f64>() / n as f64;
        let mean_abs = samples.iter().map(|x| x.abs()).sum::<f64>() / n as f64;
        // Var = 2b² → SE(mean) = b·√(2/n); E|X| = b with SE ≈ b/√n. 5σ tolerances.
        let se_mean = scale * (2.0 / n as f64).sqrt();
        let se_abs = scale / (n as f64).sqrt();
        assert!(mean.abs() < 5.0 * se_mean, "mean {mean} beyond 5σ");
        assert!(
            (mean_abs - scale).abs() < 5.0 * se_abs,
            "E|X| {mean_abs} beyond 5σ"
        );
        let below_zero = samples.iter().filter(|&&x| x < 0.0).count() as f64 / n as f64;
        assert!(
            (below_zero - 0.5).abs() < 0.01,
            "median off zero: {below_zero}"
        );
    }

    #[test]
    fn analytic_sigma_satisfies_the_defining_inequality_minimally() {
        for &(eps, delta) in &[(0.5, 1e-5), (1.0, 1e-6), (10.0, 1e-6), (0.1, 1e-3)] {
            let sigma = analytic_gaussian_sigma(eps, delta, 1.0).unwrap();
            assert!(gaussian_privacy_profile(sigma, eps, 1.0) <= delta);
            // Minimality: 1% less noise must violate the (ε, δ) inequality.
            assert!(gaussian_privacy_profile(0.99 * sigma, eps, 1.0) > delta);
        }
    }

    #[test]
    fn analytic_sigma_beats_the_classical_bound_where_it_applies() {
        // Classical: σ_c = Δ·√(2·ln(1.25/δ))/ε, valid only for ε < 1.
        let (eps, delta) = (0.5_f64, 1e-5_f64);
        let classical = (2.0 * (1.25 / delta).ln()).sqrt() / eps;
        let analytic = analytic_gaussian_sigma(eps, delta, 1.0).unwrap();
        assert!(
            analytic < classical,
            "analytic {analytic} >= classical {classical}"
        );
    }

    #[test]
    fn analytic_sigma_is_monotone_and_scales_with_sensitivity() {
        let s1 = analytic_gaussian_sigma(1.0, 1e-5, 1.0).unwrap();
        let s2 = analytic_gaussian_sigma(2.0, 1e-5, 1.0).unwrap();
        assert!(s2 < s1, "σ must fall as ε grows");
        let tight = analytic_gaussian_sigma(1.0, 1e-6, 1.0).unwrap();
        assert!(tight > s1, "σ must grow as δ shrinks");
        let doubled = analytic_gaussian_sigma(1.0, 1e-5, 2.0).unwrap();
        assert!(
            (doubled - 2.0 * s1).abs() < 1e-6 * doubled,
            "σ must scale linearly in Δ"
        );
    }

    #[test]
    fn analytic_sigma_rejects_out_of_domain_parameters() {
        assert!(analytic_gaussian_sigma(0.0, 1e-5, 1.0).is_none());
        assert!(analytic_gaussian_sigma(-1.0, 1e-5, 1.0).is_none());
        assert!(analytic_gaussian_sigma(501.0, 1e-5, 1.0).is_none());
        assert!(analytic_gaussian_sigma(1.0, 0.0, 1.0).is_none());
        assert!(analytic_gaussian_sigma(1.0, 1.0, 1.0).is_none());
        assert!(analytic_gaussian_sigma(1.0, 1e-5, 0.0).is_none());
        assert!(analytic_gaussian_sigma(1.0, 1e-5, f64::INFINITY).is_none());
    }

    #[test]
    fn laplace_inverse_cdf_hits_known_quantiles_and_clamps_the_endpoint() {
        let b = 2.0;
        assert!((laplace_inverse_cdf(0.5, b)).abs() < 1e-15);
        // F⁻¹(0.75) = b·ln 2 and F⁻¹(0.25) = −b·ln 2 by symmetry.
        assert!((laplace_inverse_cdf(0.75, b) - b * 2.0_f64.ln()).abs() < 1e-12);
        assert!((laplace_inverse_cdf(0.25, b) + b * 2.0_f64.ln()).abs() < 1e-12);
        // The u = 0 endpoint would be −∞ without the clamp.
        let x = laplace_inverse_cdf(0.0, 1.0);
        assert!(x.is_finite());
        assert!(x < 0.0);
    }
}
