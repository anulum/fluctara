// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — SSGF Decoders (z → W)

//! Latent-to-weight decoders and gradients with explicit matrix layouts.
//! Analytic mode differentiates only decoder-dependent C9/C10/Frobenius costs.

use serde::{Deserialize, Serialize};

use crate::costs::CostWeights;

/// Select central differences of the caller's loss or a partial analytic gradient.
///
/// Analytic is the engine default and freezes eigensolver-dependent terms.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub enum GradientMethod {
    /// Central differences: two decoded loss evaluations per latent coordinate.
    FiniteDifference,
    /// Jacobian of W-dependent costs; eigenpair-dependent costs remain frozen.
    Analytic,
}

/// Return ln(1+exp(x)), with x>20 mapped to x and x<-20 to exact 0.
///
/// At either threshold the middle expression is used; this piecewise
/// approximation is not exact softplus in the tails. No finite-input check.
#[inline]
pub fn softplus(x: f64) -> f64 {
    if x > 20.0 {
        x
    } else if x < -20.0 {
        0.0
    } else {
        (1.0 + x.exp()).ln()
    }
}

/// Return logistic(x), with x>20 mapped to 1 and x<-20 to 0.
///
/// Thresholds use the middle expression, matching the shipped softplus
/// branches away from their approximation boundaries; NaN is not rejected.
#[inline]
pub fn softplus_deriv(x: f64) -> f64 {
    if x > 20.0 {
        1.0
    } else if x < -20.0 {
        0.0
    } else {
        1.0 / (1.0 + (-x).exp())
    }
}

/// Fill symmetric row-major W from upper-triangle i-then-j softplus latents.
///
/// Require positive n, z.len()==n*(n-1)/2 and w_out.len()==n*n; debug assertions
/// and indexing can panic for incompatible shapes. Diagonal is zero.
/// The historical Gram name does not mean a Gram product or PSD guarantee.
///
/// # Examples
///
/// ```
/// use fluctara_ssgf::decoder::decode_gram_softplus;
/// let mut w = [9.;4];
/// decode_gram_softplus(&[0.], 2, &mut w);
/// assert_eq!(w[0], 0.);
/// assert_eq!(w[3], 0.);
/// assert_eq!(w[1], w[2]);
/// assert!((w[1] - std::f64::consts::LN_2).abs() < 1e-12);
/// ```
pub fn decode_gram_softplus(z: &[f64], n: usize, w_out: &mut [f64]) {
    let Some(n_sq) = n.checked_mul(n) else {
        w_out.fill(0.0);
        return;
    };
    let dim_z = n.saturating_mul(n.saturating_sub(1)) / 2;
    if n == 0 || z.len() < dim_z || w_out.len() < n_sq {
        w_out.fill(0.0);
        return;
    }

    let mut idx = 0;
    for i in 0..n {
        w_out[i * n + i] = 0.0;
        for j in (i + 1)..n {
            let val = softplus(z[idx]);
            w_out[i * n + j] = val;
            w_out[j * n + i] = val;
            idx += 1;
        }
    }
}

/// Fill row-major `W[i,j]`=exp(-distance^2/(2*sigma^2)) with zero diagonal.
///
/// Safe for `n == 0`, `D = floor(z.len()/n) == 0`, short `w_out`, or non-finite /
/// zero `sigma` (all of which zero `w_out` and return cleanly without panicking).
/// Coordinates and bandwidth share arbitrary model units.
pub fn decode_rbf(z: &[f64], n: usize, sigma: f64, w_out: &mut [f64]) {
    let Some(n_sq) = n.checked_mul(n) else {
        w_out.fill(0.0);
        return;
    };
    if n == 0 || w_out.len() < n_sq {
        w_out.fill(0.0);
        return;
    }
    let d = z.len() / n;
    let two_sigma2 = 2.0 * sigma * sigma;
    if d == 0 || !two_sigma2.is_finite() || two_sigma2 <= 0.0 {
        w_out.fill(0.0);
        return;
    }

    for i in 0..n {
        w_out[i * n + i] = 0.0;
        for j in (i + 1)..n {
            let mut dist2 = 0.0;
            for k in 0..d {
                let diff = z[i * d + k] - z[j * d + k];
                dist2 += diff * diff;
            }
            let w = (-dist2 / two_sigma2).exp();
            w_out[i * n + j] = w;
            w_out[j * n + i] = w;
        }
    }
}

/// Return central differences from two decoded loss calls per latent coordinate.
///
/// Caller supplies matching decode/loss shapes, n and finite positive eps.
/// The returned vector has z.len() entries; z is unchanged. w_scratch is
/// overwritten and ends at the last negative perturbation, not the decoded
/// original state. Empty z returns an empty gradient without changing scratch.
/// Callback panics propagate; no validation is added.
///
/// # Examples
///
/// ```
/// use fluctara_ssgf::decoder::{decode_gram_softplus, gradient_fd};
/// let mut scratch = [0.;4];
/// let grad = gradient_fd(&[0.], 2, &mut scratch, &decode_gram_softplus,
///     &mut |w: &[f64]| w[1], 1e-5);
/// assert!((grad[0] - 0.5).abs() < 1e-8);
/// assert!(scratch[1] < std::f64::consts::LN_2);
/// ```
pub fn gradient_fd<D, L>(
    z: &[f64],
    n: usize,
    w_scratch: &mut [f64],
    decode_fn: &D,
    loss_fn: &mut L,
    eps: f64,
) -> Vec<f64>
where
    D: Fn(&[f64], usize, &mut [f64]),
    L: FnMut(&[f64]) -> f64,
{
    let dim = z.len();
    let mut grad = vec![0.0; dim];
    if dim == 0 || !eps.is_finite() || eps <= 0.0 {
        return grad;
    }
    let mut z_perturb = z.to_vec();

    for i in 0..dim {
        // Forward
        z_perturb[i] = z[i] + eps;
        decode_fn(&z_perturb, n, w_scratch);
        let loss_plus = loss_fn(w_scratch);

        // Backward
        z_perturb[i] = z[i] - eps;
        decode_fn(&z_perturb, n, w_scratch);
        let loss_minus = loss_fn(w_scratch);

        grad[i] = (loss_plus - loss_minus) / (2.0 * eps);
        z_perturb[i] = z[i]; // restore
    }

    grad
}

/// Compute ∂U/∂`W[i,j]` from W-dependent cost terms (C9, C10, R_graph Frobenius).
///
/// The eigensolver-dependent terms (C7, C8, gap penalty in R_graph) are
/// stop-gradient: eigenpairs are frozen from step 5.
///
/// `du_dw` must have length n*n (row-major). Filled in-place.
/// Entries are independent matrix partials. The symmetric decoder's chain
/// rule combines them later; C9 reads row 8 and must not be mirrored here.
fn compute_du_dw(
    w: &[f64],
    n: usize,
    protected_mask: &[bool],
    weights: &CostWeights,
    du_dw: &mut [f64],
) {
    du_dw.fill(0.0);
    let Some(n_sq) = n.checked_mul(n) else {
        return;
    };
    if n == 0 || du_dw.len() < n_sq || w.len() < n_sq {
        return;
    }

    // ── C9_memory: default mode = (row_sum[8]/n - 1)^2 ──────────────
    // ∂C9/∂W[8,j] = 2 * (row_sum[8]/n - 1) * (1/n)   for all j ≠ 8
    let l9_idx = 8;
    if l9_idx < n {
        let mut row_sum = 0.0;
        for j in 0..n {
            row_sum += w[l9_idx * n + j];
        }
        let norm_conn = row_sum / n.max(1) as f64;
        let dc9_d_row = 2.0 * (norm_conn - 1.0) / n.max(1) as f64;
        let w_c9 = weights.c9;
        for j in 0..n {
            if j != l9_idx {
                du_dw[l9_idx * n + j] += w_c9 * dc9_d_row;
            }
        }
    }

    // ── C10_boundary: Σ_{i,j: mask[i]≠mask[j]} W[i,j]² / count ────
    // ∂C10/∂W[i,j] = 2 * W[i,j] / count   when mask[i] ≠ mask[j]
    if protected_mask.len() >= n {
        let mask = &protected_mask[..n];
        let prot_count: usize = mask.iter().filter(|&&v| v).count();
        if prot_count > 0 && prot_count < n {
            let cross_count = 2 * prot_count * (n - prot_count);
            let factor = weights.c10 * 2.0 / cross_count as f64;
            for i in 0..n {
                let mi = mask[i];
                for j in 0..n {
                    if mi != mask[j] {
                        du_dw[i * n + j] += factor * w[i * n + j];
                    }
                }
            }
        }
    }

    // ── R_graph (Frobenius part only): α_frob * ||W||_F² ────────────
    // ∂(α_frob * Σ W[i,j]²)/∂W[i,j] = 2 * α_frob * W[i,j]
    // The gap penalty term depends on eigvals → stop-gradient.
    let alpha_frob = 0.01;
    let w_reg = weights.reg;
    for idx in 0..n_sq {
        du_dw[idx] += w_reg * 2.0 * alpha_frob * w[idx];
    }
}

/// Spectral state inputs for exact first-order `C7`/`C8` analytic gradients.
pub(crate) struct SpectralGradInputs<'a> {
    pub theta: &'a [f64],
    pub eigvals: &'a [f64],
    pub eigvecs: &'a [f64],
    pub phi_target: &'a [f64],
    pub protected_mask: &'a [bool],
}

/// Accumulate exact first-order spectral partials `∂(w_c7·C7 + w_c8·C8)/∂W` into `du_dw`.
///
/// Uses Hellmann–Feynman perturbation (`∂λ₁/∂L = v₁ v₁ᵀ`) for `C8` and
/// Rayleigh–Schrödinger first-order eigenvector perturbation for `C7` across
/// non-degenerate eigenpairs (`|λ₁ − λ_k| > 1e-6`), then propagates through the
/// normalised Laplacian `L = I − D^(−1/2) W D^(−1/2)`.
pub(crate) fn add_spectral_du_dw(
    w: &[f64],
    n: usize,
    spectral: &SpectralGradInputs<'_>,
    weights: &CostWeights,
    du_dw: &mut [f64],
) {
    if n < 2
        || w.len() < n * n
        || spectral.eigvals.len() < n
        || spectral.eigvecs.len() < n * n
        || du_dw.len() < n * n
    {
        return;
    }
    let need_c7 = weights.c7 != 0.0 && spectral.phi_target.len() >= n * n;
    let need_c8 = weights.c8 != 0.0 && spectral.theta.len() > 7 && spectral.eigvals[1] > 1e-12;
    if !need_c7 && !need_c8 {
        return;
    }

    let mut g_l = vec![0.0; n * n];
    let lam1 = spectral.eigvals[1];

    // ── C8_phase = sin²(θ[7] − mean_phase) / max(λ₁, 1e-12) ───────────
    if need_c8 {
        let nf = spectral.theta.len() as f64;
        let (sum_sin, sum_cos) = spectral
            .theta
            .iter()
            .fold((0.0, 0.0), |(s, c), &th| (s + th.sin(), c + th.cos()));
        let mean_phase = (sum_sin / nf).atan2(sum_cos / nf);
        let phase_err = (spectral.theta[7] - mean_phase).sin().powi(2);
        let coeff = -weights.c8 * phase_err / (lam1 * lam1);
        if coeff != 0.0 {
            for a in 0..n {
                let va = spectral.eigvecs[a * n + 1];
                for b in 0..n {
                    g_l[a * n + b] += coeff * va * spectral.eigvecs[b * n + 1];
                }
            }
        }
    }

    // ── C7_symbolic = Σ_r (v₁[r] − φ_target[r, 1])² ───────────────────
    if need_c7 {
        let mut gv = vec![0.0; n];
        for (r, gv_r) in gv.iter_mut().enumerate() {
            *gv_r = 2.0 * (spectral.eigvecs[r * n + 1] - spectral.phi_target[r * n + 1]);
        }
        let mut u = vec![0.0; n];
        for k in 0..n {
            if k == 1 {
                continue;
            }
            let gap = lam1 - spectral.eigvals[k];
            if gap.abs() <= 1e-6 {
                continue;
            }
            let mut dot = 0.0;
            for (r, &gv_r) in gv.iter().enumerate() {
                dot += gv_r * spectral.eigvecs[r * n + k];
            }
            let scale = dot / gap;
            for (r, u_r) in u.iter_mut().enumerate() {
                *u_r += scale * spectral.eigvecs[r * n + k];
            }
        }
        let half_wc7 = 0.5 * weights.c7;
        for a in 0..n {
            let va = spectral.eigvecs[a * n + 1];
            let ua = u[a];
            for b in 0..n {
                g_l[a * n + b] += half_wc7 * (va * u[b] + ua * spectral.eigvecs[b * n + 1]);
            }
        }
    }

    // ── Chain rule from L = I − D^(-1/2) W D^(-1/2) to W ──────────────
    let mut deg = vec![0.0; n];
    let mut inv_sqrt = vec![0.0; n];
    for i in 0..n {
        let mut d = 0.0;
        for j in 0..n {
            d += w[i * n + j];
        }
        deg[i] = d;
        if d > 1e-12 {
            inv_sqrt[i] = 1.0 / d.sqrt();
        }
    }

    let mut q = vec![0.0; n];
    for i in 0..n {
        if deg[i] > 1e-12 {
            let si = inv_sqrt[i];
            let mut acc = 0.0;
            for b in 0..n {
                if b != i {
                    acc += g_l[i * n + b] * si * w[i * n + b] * inv_sqrt[b];
                }
            }
            q[i] = acc / deg[i];
        }
    }

    for i in 0..n {
        let si = inv_sqrt[i];
        let qi = q[i];
        for j in 0..n {
            if i != j {
                du_dw[i * n + j] += qi - g_l[i * n + j] * si * inv_sqrt[j];
            }
        }
    }
}

/// Chain rule from matrix partials `du_dw` through Gram-softplus latents `z`.
fn chain_rule_gram(z: &[f64], n: usize, du_dw: &[f64]) -> Vec<f64> {
    let dim_z = n.saturating_mul(n.saturating_sub(1)) / 2;
    let Some(n_sq) = n.checked_mul(n) else {
        return vec![0.0; z.len()];
    };
    if n < 2 || z.len() < dim_z || du_dw.len() < n_sq {
        return vec![0.0; z.len()];
    }
    let mut grad = vec![0.0; z.len()];
    let mut k = 0;
    for i in 0..n {
        for j in (i + 1)..n {
            let sig = softplus_deriv(z[k]);
            grad[k] = (du_dw[i * n + j] + du_dw[j * n + i]) * sig;
            k += 1;
        }
    }
    grad
}

/// Chain rule from matrix partials `du_dw` through RBF coordinates `z`.
fn chain_rule_rbf(z: &[f64], n: usize, sigma: f64, w: &[f64], du_dw: &[f64]) -> Vec<f64> {
    let dim_z = z.len();
    let mut grad = vec![0.0; dim_z];
    let Some(n_sq) = n.checked_mul(n) else {
        return grad;
    };
    if n == 0 || w.len() < n_sq || du_dw.len() < n_sq {
        return grad;
    }
    let d = dim_z / n;
    let sigma2 = sigma * sigma;
    if d == 0 || !sigma2.is_finite() || sigma2 <= 0.0 {
        return grad;
    }
    let inv_sigma2 = 1.0 / sigma2;
    let z_chunks: Vec<&[f64]> = z.chunks_exact(d).collect();

    for i in 0..n {
        let zi = z_chunks[i];
        for j in (i + 1)..n {
            let zj = z_chunks[j];
            let du_ij = du_dw[i * n + j] + du_dw[j * n + i];
            let factor = du_ij * w[i * n + j] * inv_sigma2;

            for dd in 0..d {
                let diff = zj[dd] - zi[dd];
                grad[i * d + dd] += factor * diff;
                grad[j * d + dd] -= factor * diff;
            }
        }
    }
    grad
}

/// Differentiate C7, C8, C9, C10 and Frobenius costs through Gram-softplus latents.
pub(crate) fn gradient_analytic_gram_with_spectral(
    z: &[f64],
    n: usize,
    w: &[f64],
    spectral: &SpectralGradInputs<'_>,
    weights: &CostWeights,
    du_dw: &mut [f64],
) -> Vec<f64> {
    compute_du_dw(w, n, spectral.protected_mask, weights, du_dw);
    add_spectral_du_dw(w, n, spectral, weights, du_dw);
    chain_rule_gram(z, n, du_dw)
}

/// Differentiate C7, C8, C9, C10 and Frobenius costs through RBF coordinates.
pub(crate) fn gradient_analytic_rbf_with_spectral(
    z: &[f64],
    n: usize,
    sigma: f64,
    w: &[f64],
    spectral: &SpectralGradInputs<'_>,
    weights: &CostWeights,
    du_dw: &mut [f64],
) -> Vec<f64> {
    compute_du_dw(w, n, spectral.protected_mask, weights, du_dw);
    add_spectral_du_dw(w, n, spectral, weights, du_dw);
    chain_rule_rbf(z, n, sigma, w, du_dw)
}

/// Differentiate C9 row 8, C10 boundary and 0.01 Frobenius costs through softplus.
///
/// Safe for `n == 0` or incompatible buffer sizes (returns a zero gradient of
/// length `z.len()`). Pair `(i, j)` combines both independent matrix partials
/// with `softplus_deriv(z[k])`; C9 counts row 8 once. Eigenpair-dependent costs
/// remain frozen, so this is not the full objective derivative.
pub fn gradient_analytic_gram(
    z: &[f64],
    n: usize,
    w: &[f64],
    protected_mask: &[bool],
    weights: &CostWeights,
    du_dw: &mut [f64],
) -> Vec<f64> {
    compute_du_dw(w, n, protected_mask, weights, du_dw);
    chain_rule_gram(z, n, du_dw)
}

/// Differentiate C9/C10/Frobenius costs through the RBF point layout.
///
/// Safe for `n == 0`, `D = floor(z.len()/n) == 0`, short buffers, or non-finite /
/// zero `sigma` (all of which return a zero gradient of length `z.len()` without
/// panicking). The pair Jacobian is `W[i,j]*(z[j,d]-z[i,d])/sigma^2` for point `i`
/// and its negative for point `j`.
///
/// # Examples
///
/// ```
/// use fluctara_ssgf::{CostWeights, decoder::{decode_rbf, gradient_analytic_rbf}};
/// let z = [0.,1.,99.]; // two one-dimensional points, unused trailing coordinate
/// let mut w = [0.;4];
/// decode_rbf(&z, 2, 1., &mut w);
/// assert!((w[1] - (-0.5_f64).exp()).abs() < 1e-12);
/// let grad = gradient_analytic_rbf(&z, 2, 1., &w, &[],
///     &CostWeights::default(), &mut [0.;4]);
/// assert_eq!(grad.len(), 3);
/// assert_eq!(grad[2], 0.);
/// assert!((grad[0] + grad[1]).abs() < 1e-12);
/// ```
pub fn gradient_analytic_rbf(
    z: &[f64],
    n: usize,
    sigma: f64,
    w: &[f64],
    protected_mask: &[bool],
    weights: &CostWeights,
    du_dw: &mut [f64],
) -> Vec<f64> {
    compute_du_dw(w, n, protected_mask, weights, du_dw);
    chain_rule_rbf(z, n, sigma, w, du_dw)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_softplus_positive() {
        assert!(softplus(0.0) > 0.0);
        assert!(softplus(-5.0) > 0.0);
        assert!((softplus(0.0) - std::f64::consts::LN_2).abs() < 1e-10);
    }

    #[test]
    fn test_softplus_large() {
        // For large x, softplus(x) ≈ x
        assert!((softplus(100.0) - 100.0).abs() < 1e-10);
    }

    #[test]
    fn test_gram_softplus_symmetric_nonneg_zerodiag() {
        let n = 4;
        let z = vec![0.1, -0.3, 0.5, 0.2, -0.1, 0.4]; // 4*3/2 = 6
        let mut w = vec![0.0; n * n];
        decode_gram_softplus(&z, n, &mut w);

        // Symmetric
        for i in 0..n {
            for j in 0..n {
                assert!((w[i * n + j] - w[j * n + i]).abs() < 1e-12);
            }
        }
        // Non-negative
        assert!(w.iter().all(|&v| v >= 0.0));
        // Zero diagonal
        for i in 0..n {
            assert!((w[i * n + i]).abs() < 1e-12);
        }
    }

    #[test]
    fn test_rbf_symmetric_nonneg_zerodiag() {
        let n = 4;
        let d = 3;
        let z: Vec<f64> = (0..n * d).map(|i| i as f64 * 0.1).collect();
        let mut w = vec![0.0; n * n];
        decode_rbf(&z, n, 1.0, &mut w);

        for i in 0..n {
            for j in 0..n {
                assert!((w[i * n + j] - w[j * n + i]).abs() < 1e-12);
            }
        }
        assert!(w.iter().all(|&v| v >= 0.0));
        for i in 0..n {
            assert!((w[i * n + i]).abs() < 1e-12);
        }
    }

    #[test]
    fn test_rbf_identical_points() {
        let n = 3;
        // All points at origin → W[i,j] = 1.0 for i≠j
        let z = vec![0.0; n * 2];
        let mut w = vec![0.0; n * n];
        decode_rbf(&z, n, 1.0, &mut w);

        for i in 0..n {
            for j in 0..n {
                if i == j {
                    assert!((w[i * n + j]).abs() < 1e-12);
                } else {
                    assert!((w[i * n + j] - 1.0).abs() < 1e-12);
                }
            }
        }
    }

    #[test]
    fn test_gradient_fd_direction() {
        let n = 3;
        let z = vec![0.0; n * (n - 1) / 2]; // 3 elements
        let mut w_scratch = vec![0.0; n * n];

        let decode_fn = |z: &[f64], n: usize, w: &mut [f64]| {
            decode_gram_softplus(z, n, w);
        };
        // Loss = sum of W
        let loss_fn = |w: &[f64]| -> f64 { w.iter().sum() };

        let mut loss_fn = loss_fn;
        let grad = gradient_fd(&z, n, &mut w_scratch, &decode_fn, &mut loss_fn, 1e-5);
        // Gradient should be non-zero (softplus is monotone)
        assert!(grad.iter().any(|&v| v.abs() > 1e-8));
    }

    #[test]
    fn test_softplus_deriv_is_sigmoid() {
        // sigmoid(0) = 0.5
        assert!((softplus_deriv(0.0) - 0.5).abs() < 1e-10);
        // sigmoid(large) → 1
        assert!((softplus_deriv(25.0) - 1.0).abs() < 1e-10);
        // sigmoid(very negative) → 0
        assert!((softplus_deriv(-25.0)).abs() < 1e-10);
        // Check d/dx softplus(x) ≈ sigmoid(x) numerically
        for &x in &[-3.0, -1.0, 0.0, 1.0, 3.0] {
            let fd = (softplus(x + 1e-7) - softplus(x - 1e-7)) / 2e-7;
            assert!(
                (fd - softplus_deriv(x)).abs() < 1e-5,
                "softplus_deriv({x}) = {} but FD = {fd}",
                softplus_deriv(x)
            );
        }
    }

    #[test]
    fn test_analytic_vs_fd_gram_agreement() {
        // Compare analytic gradient against FD on W-dependent costs only
        // (C9, C10, R_graph Frobenius).
        use crate::costs::compute_costs;
        use crate::spectral::{GaugeMethod, SpectralBridge};

        let n = 6;
        let z: Vec<f64> = (0..n * (n - 1) / 2)
            .map(|i| (i as f64 * 0.13).sin() * 0.8)
            .collect();
        let mut w = vec![0.0; n * n];
        decode_gram_softplus(&z, n, &mut w);

        let mask = vec![true, true, true, false, false, false];
        // Weights: only W-dependent terms (C9, C10, R_graph), others zeroed
        let weights = CostWeights {
            micro: 0.0,
            c7: 0.0,
            c8: 0.0,
            c9: 0.2,
            c10: 0.4,
            reg: 0.1,
            c4_tcbo: 0.0,
            pgbo: 0.0,
        };

        // Analytic gradient
        let mut du_dw = vec![0.0; n * n];
        let grad_analytic = gradient_analytic_gram(&z, n, &w, &mask, &weights, &mut du_dw);

        // FD gradient using the same cost (only W-dependent terms)
        let theta = vec![0.0; n];
        let phi_target = vec![0.0; n * n];
        let p_mask = mask.clone();
        let w_clone = weights.clone();

        let mut w_scratch = vec![0.0; n * n];
        let mut grad_spectral = SpectralBridge::new(n, GaugeMethod::None);
        let mut grad_eigvals = vec![0.0; n];
        let mut grad_eigvecs = vec![0.0; n * n];

        let decode_fn = |z: &[f64], n: usize, w_out: &mut [f64]| {
            decode_gram_softplus(z, n, w_out);
        };
        let mut loss_fn = |w: &[f64]| -> f64 {
            grad_spectral.compute_eigenpairs(w, &mut grad_eigvals, &mut grad_eigvecs);
            compute_costs(
                &theta,
                w,
                n,
                &grad_eigvals,
                &grad_eigvecs,
                &phi_target,
                &p_mask,
                &w_clone,
                0.5,
                None,
            )
            .u_total
        };

        let grad_fd_result = gradient_fd(&z, n, &mut w_scratch, &decode_fn, &mut loss_fn, 1e-5);

        // Cosine similarity
        let dot: f64 = grad_analytic
            .iter()
            .zip(grad_fd_result.iter())
            .map(|(a, b)| a * b)
            .sum();
        let norm_a: f64 = grad_analytic.iter().map(|v| v * v).sum::<f64>().sqrt();
        let norm_b: f64 = grad_fd_result.iter().map(|v| v * v).sum::<f64>().sqrt();

        if norm_a > 1e-10 && norm_b > 1e-10 {
            let cosine = dot / (norm_a * norm_b);
            assert!(
                cosine > 0.95,
                "Cosine similarity between analytic and FD gradients = {cosine:.4} (expected > 0.95)"
            );
        }

        // Component-wise relative error on non-negligible components.
        // Tolerance is generous (50%) because the analytic gradient uses
        // stop-gradient on eigensolver-dependent terms (gap penalty in R_graph),
        // while FD captures the full derivative through eigenpairs.
        for (i, (a, f)) in grad_analytic.iter().zip(grad_fd_result.iter()).enumerate() {
            if f.abs() > 1e-6 {
                let rel_err = (a - f).abs() / f.abs();
                assert!(
                    rel_err < 0.50,
                    "Gradient component {i}: analytic={a:.6}, fd={f:.6}, rel_err={rel_err:.4}"
                );
            }
        }
    }

    #[test]
    fn test_analytic_gram_zero_w_zero_grad() {
        // When z is very negative, W ≈ 0 everywhere, so cost contributions from
        // C10 and R_graph Frobenius should be ~0, and gradient ~0.
        let n = 4;
        let z = vec![-30.0; n * (n - 1) / 2];
        let mut w = vec![0.0; n * n];
        decode_gram_softplus(&z, n, &mut w);

        let mask = vec![false; n];
        let weights = CostWeights::default();
        let mut du_dw = vec![0.0; n * n];

        let grad = gradient_analytic_gram(&z, n, &w, &mask, &weights, &mut du_dw);
        let max_grad = grad.iter().map(|v| v.abs()).fold(0.0f64, f64::max);
        assert!(
            max_grad < 1e-8,
            "Gradient should be ~0 when W ≈ 0, max component = {max_grad}"
        );
    }

    #[test]
    fn test_analytic_rbf_gradient_direction() {
        // Basic sanity: gradient should be non-zero for non-trivial z
        let n = 4;
        let d = 3;
        let z: Vec<f64> = (0..n * d).map(|i| (i as f64 * 0.2).sin()).collect();
        let mut w = vec![0.0; n * n];
        decode_rbf(&z, n, 1.0, &mut w);

        let mask = vec![true, true, false, false];
        let weights = CostWeights {
            micro: 0.0,
            c7: 0.0,
            c8: 0.0,
            c9: 0.2,
            c10: 0.4,
            reg: 0.1,
            c4_tcbo: 0.0,
            pgbo: 0.0,
        };
        let mut du_dw = vec![0.0; n * n];

        let grad = gradient_analytic_rbf(&z, n, 1.0, &w, &mask, &weights, &mut du_dw);
        assert!(
            grad.iter().any(|&v| v.abs() > 1e-8),
            "RBF analytic gradient should be non-zero for non-trivial z"
        );
    }

    #[test]
    fn test_gradient_method_enum() {
        assert_ne!(GradientMethod::FiniteDifference, GradientMethod::Analytic);
        let m = GradientMethod::Analytic;
        let _m2 = m; // Copy
        let _m3 = m; // Copy
    }

    #[test]
    fn test_spectral_analytic_c7_c8_matches_finite_differences() {
        use crate::costs::{cost_c7_symbolic, cost_c8_phase};
        use crate::spectral::{GaugeMethod, SpectralBridge};

        let n = 10;
        let z: Vec<f64> = (0..n * (n - 1) / 2)
            .map(|i| (i as f64 * 0.41).sin() * 0.9 - 0.15)
            .collect();
        let mut w = vec![0.0; n * n];
        decode_gram_softplus(&z, n, &mut w);

        let mut bridge = SpectralBridge::new(n, GaugeMethod::None);
        let mut eigvals = vec![0.0; n];
        let mut eigvecs = vec![0.0; n * n];
        bridge.compute_eigenpairs(&w, &mut eigvals, &mut eigvecs);

        let theta: Vec<f64> = (0..n).map(|i| 0.25 * i as f64).collect();
        let mut phi_target = vec![0.0; n * n];
        for i in 0..n {
            phi_target[i * n + i] = 1.0;
        }
        let mask: Vec<bool> = (0..n).map(|i| i < 5).collect();
        let weights = CostWeights {
            micro: 0.0,
            c7: 0.9,
            c8: 0.6,
            c9: 0.2,
            c10: 0.4,
            reg: 0.1,
            c4_tcbo: 0.0,
            pgbo: 0.0,
        };
        let spectral = SpectralGradInputs {
            theta: &theta,
            eigvals: &eigvals,
            eigvecs: &eigvecs,
            phi_target: &phi_target,
            protected_mask: &mask,
        };
        let mut du_dw = vec![0.0; n * n];
        let grad_a =
            gradient_analytic_gram_with_spectral(&z, n, &w, &spectral, &weights, &mut du_dw);

        let mut fd_bridge = SpectralBridge::new(n, GaugeMethod::Sign);
        let mut fd_vals = vec![0.0; n];
        let mut fd_vecs = vec![0.0; n * n];
        // Prime gauge sign convention with unperturbed W so FD stays on the same branch.
        fd_bridge.compute_eigenpairs(&w, &mut fd_vals, &mut fd_vecs);
        let mut w_scratch = vec![0.0; n * n];
        let decode_fn = |z_in: &[f64], dim: usize, out: &mut [f64]| {
            decode_gram_softplus(z_in, dim, out);
        };
        let mut loss_fn = |w_in: &[f64]| -> f64 {
            let mut local_bridge = SpectralBridge::new(n, GaugeMethod::Sign);
            local_bridge.compute_eigenpairs(&w, &mut fd_vals, &mut fd_vecs);
            local_bridge.compute_eigenpairs(w_in, &mut fd_vals, &mut fd_vecs);
            weights.c7 * cost_c7_symbolic(&fd_vecs, &phi_target, n)
                + weights.c8 * cost_c8_phase(&theta, &fd_vals)
                + weights.c9 * crate::costs::cost_c9_memory(w_in, n, None)
                + weights.c10 * crate::costs::cost_c10_boundary(w_in, n, &mask)
                + weights.reg * crate::costs::regularise_graph(w_in, &[], 0.01, 0.0)
        };
        let grad_f = gradient_fd(&z, n, &mut w_scratch, &decode_fn, &mut loss_fn, 1e-6);

        let max_err = grad_a
            .iter()
            .zip(grad_f.iter())
            .map(|(a, f)| (a - f).abs())
            .fold(0.0_f64, f64::max);
        assert!(
            max_err < 1e-7,
            "exact spectral analytic gradient differed from FD by {max_err}"
        );
        assert!(grad_a.iter().any(|v| v.abs() > 1e-3));
    }

    #[test]
    fn test_decoders_and_gradients_handle_zero_n_and_zero_dim_without_panic() {
        let mut empty_w: Vec<f64> = Vec::new();
        decode_gram_softplus(&[], 0, &mut empty_w);
        decode_rbf(&[], 0, 1.0, &mut empty_w);

        let mut w4 = [1.0; 4];
        decode_rbf(&[0.5], 2, 1.0, &mut w4);
        assert!(w4.iter().all(|&v| v == 0.0));
        decode_rbf(&[0.5, 1.0], 2, 0.0, &mut w4);
        assert!(w4.iter().all(|&v| v == 0.0));

        let mut empty_du: Vec<f64> = Vec::new();
        assert!(
            gradient_analytic_gram(&[], 0, &[], &[], &CostWeights::default(), &mut empty_du)
                .is_empty()
        );
        assert!(
            gradient_analytic_rbf(
                &[],
                0,
                1.0,
                &[],
                &[],
                &CostWeights::default(),
                &mut empty_du
            )
            .is_empty()
        );

        let mut du4 = [0.0; 4];
        let g_d0 = gradient_analytic_rbf(
            &[0.5],
            2,
            1.0,
            &[0.0; 4],
            &[],
            &CostWeights::default(),
            &mut du4,
        );
        assert_eq!(g_d0, vec![0.0]);
        let g_s0 = gradient_analytic_rbf(
            &[0.5, 1.0],
            2,
            0.0,
            &[0.0; 4],
            &[],
            &CostWeights::default(),
            &mut du4,
        );
        assert_eq!(g_s0, vec![0.0, 0.0]);
    }
}
