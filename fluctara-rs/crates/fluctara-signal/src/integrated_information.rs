// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Integrated Information (Barrett & Seth 2011 empirical Φ)

//! Empirical integrated information Φ_E for stationary Gaussian time series
//! (Barrett & Seth 2011, *Practical Measures of Integrated Information for
//! Time-Series Data*, PLoS Comput Biol 7(1):e1001052).
//!
//! This replaces the former `correlation × log-variance` heuristic that was
//! labelled "IIT Φ". It computes a real integrated-information quantity: how
//! much of the system's one-step predictive information is lost when the
//! channels are cut into independent parts.
//!
//! Definition
//! ----------
//! Model the channel vector `X_t` as a stationary Gaussian process. Its
//! *effective / predictive information* at lag τ = 1 is the mutual information
//! between successive states,
//!
//! ```text
//! I(X_t ; X_{t-1}) = ½ ln( det Σ_pp / det Σ_{p|q} ),
//! Σ_{p|q} = Σ_pp − Σ_pq Σ_qq⁻¹ Σ_pqᵀ   (Schur complement — the conditional
//!                                        covariance of the present given the past),
//! ```
//!
//! where Σ_pp, Σ_qq, Σ_pq are the present, past and cross covariance blocks of
//! the stacked vector `[X_t ; X_{t-1}]`. For a channel subset `S` the same
//! formula on `S`'s own sub-blocks gives that part's *self* predictive
//! information `I_S`. For a bipartition `{A, B}` the integrated information of
//! the cut is the whole-minus-sum
//!
//! ```text
//! φ(A,B) = I(X ; X⁻) − I_A − I_B .
//! ```
//!
//! Φ is the value at the **minimum-information bipartition** (MIP), the cut a
//! system is "only as integrated as": `MIP = argmin_P φ(P)/‖P‖` with the
//! standard `‖P‖ = min(|A|,|B|)` normaliser (finite and well-defined for
//! continuous variables, unlike the max-entropy normaliser, and it stops the
//! degenerate single-channel cut from always winning). The reported Φ is the
//! *un-normalised* φ at that partition, floored at 0 — Φ_E can dip slightly
//! negative from redundancy or finite samples, which is a documented property
//! of the measure, not integration.
//!
//! Honesty boundary
//! ----------------
//! - Gaussian, stationary, lag-1 assumptions: this is an *estimator under a
//!   linear-Gaussian model*, not the intractable exact IIT Φ (which needs the
//!   system's full transition probabilities and a perturbational cut). It is a
//!   defensible, cited, computable proxy — named accordingly.
//! - The MIP is searched exactly for up to `MAX_EXACT_CHANNELS` channels
//!   (2^(n-1)−1 cuts); above that only singleton-vs-rest cuts are tried, an
//!   approximation to the MIP that is logged here, not hidden.
//! - Fewer than two channels ⇒ 0 (integration is undefined for one element);
//!   too few samples to estimate the covariance ⇒ 0.
//!
//! The public [`integrated_information`] maps the raw nats through
//! `1 − exp(−Φ)` into the mathematical range `[0, 1)` (rounding may reach 1);
//! [`integrated_information_nats`] returns the raw quantity for analysis.

/// Exact MIP search up to this many channels; above it, singleton-vs-rest.
const MAX_EXACT_CHANNELS: usize = 12;

/// Diagonal ridge (relative to the mean variance) keeping covariances positive
/// definite so the Cholesky factorisation and every Schur complement succeed.
const RIDGE: f64 = 1e-8;

/// Lag-one Gaussian empirical integrated information in nats, floored at zero.
///
/// Layout is `channels[variable][time]`. All channels use the shortest common
/// prefix; fewer than two channels or fewer than channels.len()+2 samples
/// returns 0. Covariances use a relative diagonal ridge 1e-8*max(mean variance,
/// 1e-12); failed factorisation or no usable cut returns 0.
/// Search all bipartitions through 12 channels, singleton-versus-rest above 12;
/// choose by φ/min(part sizes), report the unnormalised φ at that cut.
///
/// Callers supply finite, aligned samples and assess stationarity/Gaussian
/// assumptions independently. These assumptions are not tested here.
/// This estimator is neither exact IIT nor a consciousness/causality measure.
///
/// ```
/// use fluctara_signal::{integrated_information, integrated_information_nats};
/// let channels = vec![vec![0.0; 16], vec![0.0; 20]];
/// assert_eq!(integrated_information_nats(&channels), 0.0);
/// assert_eq!(integrated_information(&channels), 0.0);
/// ```
pub fn integrated_information_nats(channels: &[Vec<f64>]) -> f64 {
    let n = channels.len();
    if n < 2 {
        return 0.0;
    }
    let samples = channels.iter().map(Vec::len).min().unwrap_or(0);
    // Lag-1 pairs need at least 2 usable samples; with fewer than n+2 the n×n
    // covariance is rank-deficient beyond what the ridge can honestly rescue.
    if samples < n + 2 {
        return 0.0;
    }

    let Some(joint) = stacked_lagged_covariance(channels, samples) else {
        return 0.0;
    };

    let all: Vec<usize> = (0..n).collect();
    let Some(i_whole) = predictive_information(&joint, &all, n) else {
        return 0.0;
    };

    // Search the minimum-information bipartition. Each cut touches two disjoint
    // parts, so I_part is computed on demand. Track the smallest normalised φ
    // and remember the UN-normalised φ at that partition (the reported Φ).
    let mut best_normalised = f64::INFINITY;
    let mut best_unnormalised = 0.0;
    let mut found = false;
    for (part_a, part_b) in bipartitions(n) {
        let (Some(i_a), Some(i_b)) = (
            predictive_information(&joint, &part_a, n),
            predictive_information(&joint, &part_b, n),
        ) else {
            continue;
        };
        let phi = i_whole - i_a - i_b;
        let norm = part_a.len().min(part_b.len()) as f64;
        let normalised = phi / norm;
        if normalised < best_normalised {
            best_normalised = normalised;
            best_unnormalised = phi;
            found = true;
        }
    }
    if !found {
        return 0.0;
    }
    best_unnormalised.max(0.0)
}

/// Map the nats estimator through `1−exp(−φ)`.
///
/// Inherits all input, zero-fallback and partition-search boundaries from
/// integrated_information_nats. The mathematical range is 0–1 excluding 1,
/// but finite-precision saturation may round to exactly 1; no explicit clamp
/// or clinical/causal interpretation is provided.
pub fn integrated_information(channels: &[Vec<f64>]) -> f64 {
    let phi = integrated_information_nats(channels);
    1.0 - (-phi).exp()
}

/// Enumerate the non-trivial bipartitions of `0..n`.
///
/// Exactly (each unordered `{A, B}` once) up to [`MAX_EXACT_CHANNELS`]; above
/// that, only the `n` singleton-vs-rest cuts (a documented MIP approximation).
fn bipartitions(n: usize) -> Vec<(Vec<usize>, Vec<usize>)> {
    let mut out = Vec::new();
    if n <= MAX_EXACT_CHANNELS {
        // Element 0 is fixed in part A so each unordered pair is visited once.
        // Each of the other n−1 elements goes to A (bit set) or B (bit clear).
        // Range 0..(2^(n-1) − 1): mask 0 is A={0} vs the rest; the excluded
        // all-ones mask would leave B empty (not a bipartition).
        for mask in 0u32..((1u32 << (n - 1)) - 1) {
            let mut a = vec![0usize];
            let mut b = Vec::new();
            for i in 1..n {
                if mask & (1 << (i - 1)) != 0 {
                    a.push(i);
                } else {
                    b.push(i);
                }
            }
            out.push((a, b));
        }
    } else {
        for i in 0..n {
            let a = vec![i];
            let b: Vec<usize> = (0..n).filter(|&j| j != i).collect();
            out.push((a, b));
        }
    }
    out
}

/// Covariance of the stacked lag-1 vector `[X_t ; X_{t-1}]` (size 2n × 2n).
///
/// Layout: indices `0..n` are the present channels, `n..2n` the past. A small
/// diagonal ridge is added so the matrix and all its principal Schur
/// complements stay positive definite. `None` if there are no lag-1 pairs.
#[allow(clippy::needless_range_loop)]
fn stacked_lagged_covariance(channels: &[Vec<f64>], samples: usize) -> Option<Vec<Vec<f64>>> {
    let n = channels.len();
    let pairs = samples - 1; // t = 1..samples
    if pairs < 2 {
        return None;
    }
    let dim = 2 * n;

    // Stacked sample means.
    let mut mean = vec![0.0; dim];
    for t in 1..samples {
        for c in 0..n {
            mean[c] += channels[c][t];
            mean[n + c] += channels[c][t - 1];
        }
    }
    for m in mean.iter_mut() {
        *m /= pairs as f64;
    }

    let mut cov = vec![vec![0.0; dim]; dim];
    let mut row = vec![0.0; dim];
    for t in 1..samples {
        for c in 0..n {
            row[c] = channels[c][t] - mean[c];
            row[n + c] = channels[c][t - 1] - mean[n + c];
        }
        for a in 0..dim {
            let ra = row[a];
            for b in a..dim {
                cov[a][b] += ra * row[b];
            }
        }
    }
    let denom = (pairs - 1) as f64;
    for a in 0..dim {
        for b in a..dim {
            let v = cov[a][b] / denom;
            cov[a][b] = v;
            cov[b][a] = v;
        }
    }

    // Ridge relative to the mean present/past variance.
    let mean_var: f64 = (0..dim).map(|i| cov[i][i]).sum::<f64>() / dim as f64;
    let ridge = RIDGE * mean_var.max(1e-12);
    for i in 0..dim {
        cov[i][i] += ridge;
    }
    Some(cov)
}

/// Lag-1 predictive information `I(X_t ; X_{t-1})` of a channel subset.
///
/// Reads the present block (`subset`) and past block (`subset + n`) out of the
/// stacked covariance and returns `½ ln(det Σ_pp / det Σ_{p|q})`. `None` if a
/// factorisation fails (should not happen after the ridge, handled defensively).
#[allow(clippy::needless_range_loop)]
fn predictive_information(joint: &[Vec<f64>], subset: &[usize], n: usize) -> Option<f64> {
    let k = subset.len();
    if k == 0 {
        return Some(0.0);
    }
    let pres: Vec<usize> = subset.to_vec();
    let past: Vec<usize> = subset.iter().map(|&i| i + n).collect();

    let sigma_pp = submatrix(joint, &pres, &pres);
    let sigma_qq = submatrix(joint, &past, &past);
    let sigma_pq = submatrix(joint, &pres, &past);

    let logdet_pp = cholesky(&sigma_pp).map(|l| logdet_from_cholesky(&l))?;

    // Conditional covariance Σ_{p|q} = Σ_pp − Σ_pq Σ_qq⁻¹ Σ_pqᵀ.
    let l_qq = cholesky(&sigma_qq)?;
    // Solve Σ_qq · M = Σ_pqᵀ  (columns of Σ_pqᵀ are rows of Σ_pq).
    let mut cond = sigma_pp;
    for a in 0..k {
        // rhs = a-th row of Σ_pq  (= a-th column of Σ_pqᵀ)
        let rhs: Vec<f64> = (0..k).map(|c| sigma_pq[a][c]).collect();
        let m_col = cholesky_solve(&l_qq, &rhs);
        // (Σ_pq · M)[a][b] = Σ_pq[a][:] · M[:][b] = rhs · m_col over shared index
        for b in 0..k {
            let mut acc = 0.0;
            for c in 0..k {
                acc += sigma_pq[b][c] * m_col[c];
            }
            cond[a][b] -= acc;
        }
    }
    // Symmetrise against round-off before the final factorisation.
    for a in 0..k {
        for b in (a + 1)..k {
            let avg = 0.5 * (cond[a][b] + cond[b][a]);
            cond[a][b] = avg;
            cond[b][a] = avg;
        }
    }
    let logdet_cond = cholesky(&cond).map(|l| logdet_from_cholesky(&l))?;

    Some(0.5 * (logdet_pp - logdet_cond))
}

/// Extract `rows × cols` sub-block of a matrix by index lists.
fn submatrix(m: &[Vec<f64>], rows: &[usize], cols: &[usize]) -> Vec<Vec<f64>> {
    rows.iter()
        .map(|&r| cols.iter().map(|&c| m[r][c]).collect())
        .collect()
}

/// Lower-triangular Cholesky factor `L` (with `A = L Lᵀ`), or `None` if `A` is
/// not positive definite (a non-positive pivot appears).
#[allow(clippy::needless_range_loop)]
fn cholesky(a: &[Vec<f64>]) -> Option<Vec<Vec<f64>>> {
    let n = a.len();
    let mut l = vec![vec![0.0; n]; n];
    for i in 0..n {
        for j in 0..=i {
            let mut sum = a[i][j];
            for k in 0..j {
                sum -= l[i][k] * l[j][k];
            }
            if i == j {
                if sum <= 0.0 {
                    return None;
                }
                l[i][j] = sum.sqrt();
            } else {
                l[i][j] = sum / l[j][j];
            }
        }
    }
    Some(l)
}

/// `ln det A = 2 Σ ln L_ii` from the Cholesky factor.
fn logdet_from_cholesky(l: &[Vec<f64>]) -> f64 {
    2.0 * (0..l.len()).map(|i| l[i][i].ln()).sum::<f64>()
}

/// Solve `A x = b` given `A = L Lᵀ` via forward then back substitution.
#[allow(clippy::needless_range_loop)]
fn cholesky_solve(l: &[Vec<f64>], b: &[f64]) -> Vec<f64> {
    let n = l.len();
    let mut y = vec![0.0; n];
    for i in 0..n {
        let mut sum = b[i];
        for k in 0..i {
            sum -= l[i][k] * y[k];
        }
        y[i] = sum / l[i][i];
    }
    let mut x = vec![0.0; n];
    for i in (0..n).rev() {
        let mut sum = y[i];
        for k in (i + 1)..n {
            sum -= l[k][i] * x[k];
        }
        x[i] = sum / l[i][i];
    }
    x
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Deterministic Gaussian-ish white noise via a Box–Muller LCG (no rand).
    struct Lcg(u64);
    impl Lcg {
        fn next_u(&mut self) -> f64 {
            self.0 = self
                .0
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            ((self.0 >> 11) as f64) / ((1u64 << 53) as f64)
        }
        fn normal(&mut self) -> f64 {
            let u1 = self.next_u().max(1e-12);
            let u2 = self.next_u();
            (-2.0 * u1.ln()).sqrt() * (2.0 * std::f64::consts::PI * u2).cos()
        }
    }

    #[test]
    fn fewer_than_two_channels_is_zero() {
        assert_eq!(integrated_information_nats(&[]), 0.0);
        assert_eq!(
            integrated_information_nats(&[vec![1.0, 2.0, 3.0, 4.0]]),
            0.0
        );
    }

    #[test]
    fn too_few_samples_is_zero() {
        assert_eq!(
            integrated_information_nats(&[vec![1.0, 2.0], vec![3.0, 4.0]]),
            0.0
        );
    }

    #[test]
    fn independent_white_noise_has_near_zero_phi() {
        // No temporal structure at all: neither the whole nor the parts carry
        // predictive information, so Φ ≈ 0.
        let mut rng = Lcg(1);
        let a: Vec<f64> = (0..2000).map(|_| rng.normal()).collect();
        let b: Vec<f64> = (0..2000).map(|_| rng.normal()).collect();
        let phi = integrated_information_nats(&[a, b]);
        assert!(phi < 0.02, "independent noise Φ should be ~0, got {phi}");
    }

    #[test]
    fn independent_ar1_processes_are_predictive_but_not_integrated() {
        // Each channel predicts ITSELF (AR(1)), but they share nothing, so the
        // whole predictive information equals the sum of parts: Φ ≈ 0. This is
        // the discriminating case the old proxy failed — it scored two
        // correlated-looking signals as "integrated" regardless of coupling.
        let mut rng = Lcg(7);
        let mut a = vec![0.0; 4000];
        let mut b = vec![0.0; 4000];
        for t in 1..a.len() {
            a[t] = 0.8 * a[t - 1] + rng.normal();
            b[t] = 0.8 * b[t - 1] + rng.normal();
        }
        let phi = integrated_information_nats(&[a, b]);
        assert!(phi < 0.05, "independent AR(1) Φ should be ~0, got {phi}");
    }

    /// Pure-synergy "swap" VAR(1): each present is driven ONLY by the OTHER
    /// channel's past (independent innovations). The presents end up
    /// uncorrelated (so the joint present entropy is maximal) and neither
    /// channel's own past predicts it, yet the joint past predicts perfectly —
    /// the textbook positive-Φ_E case. Companion [[0, c],[c, 0]] has spectral
    /// radius c < 1, stationary for the couplings used here. This is the
    /// opposite of a shared driver COPIED into both channels, which is
    /// redundant (Φ_E ≤ 0, floored to 0) — the distinction the old
    /// correlation × log-variance proxy could not make.
    fn swap_coupled(seed: u64, coupling: f64, len: usize) -> (Vec<f64>, Vec<f64>) {
        let mut rng = Lcg(seed);
        let (mut a, mut b) = (vec![0.0; len], vec![0.0; len]);
        for t in 1..len {
            a[t] = coupling * b[t - 1] + rng.normal();
            b[t] = coupling * a[t - 1] + rng.normal();
        }
        (a, b)
    }

    #[test]
    fn synergistic_coupling_gives_positive_phi() {
        // Cutting the two channels destroys all predictability (each part's own
        // past predicts nothing), so φ ≈ the whole predictive information —
        // strongly positive integration.
        let (a, b) = swap_coupled(42, 0.6, 4000);
        let phi = integrated_information_nats(&[a, b]);
        assert!(
            phi > 0.2,
            "synergistic Φ should be clearly positive, got {phi}"
        );
    }

    #[test]
    fn coupling_strength_orders_phi() {
        // Same structure, stronger cross-coupling ⇒ more integration.
        let (a_w, b_w) = swap_coupled(99, 0.35, 4000);
        let (a_s, b_s) = swap_coupled(99, 0.8, 4000);
        let phi_weak = integrated_information_nats(&[a_w, b_w]);
        let phi_strong = integrated_information_nats(&[a_s, b_s]);
        assert!(
            phi_strong > phi_weak + 0.1,
            "strong {phi_strong} should exceed weak {phi_weak}"
        );
    }

    #[test]
    fn mapped_output_is_in_unit_interval_and_monotone() {
        let (a, b) = swap_coupled(3, 0.6, 3000);
        let mapped = integrated_information(&[a.clone(), b.clone()]);
        let raw = integrated_information_nats(&[a, b]);
        assert!((0.0..1.0).contains(&mapped));
        assert!((mapped - (1.0 - (-raw).exp())).abs() < 1e-12);
    }

    #[test]
    fn independent_channel_makes_the_minimum_information_cut_free() {
        // Two synergistically coupled channels + one independent AR channel.
        // The pair on its own is integrated, but the triple has a cut — isolate
        // the independent channel — across which no predictive information is
        // lost, so the whole system's Φ (the value at the MINIMUM-information
        // bipartition) is ≈ 0. A system that splits into an integrated part
        // plus a free element is not itself one integrated whole; this pins
        // that the 3-cut exact search finds that weakest cut.
        let (a, b) = swap_coupled(123, 0.6, 4000);
        let mut rng = Lcg(555);
        let mut ind = vec![0.0; 4000];
        for t in 1..ind.len() {
            ind[t] = 0.7 * ind[t - 1] + rng.normal();
        }
        let phi_pair = integrated_information_nats(&[a.clone(), b.clone()]);
        let phi_triple = integrated_information_nats(&[a, b, ind]);
        assert!(
            phi_pair > 0.2,
            "the coupled pair alone is integrated, got {phi_pair}"
        );
        assert!(
            phi_triple < 0.05,
            "the free cut should drive whole-system Φ to ~0, got {phi_triple}"
        );
    }

    #[test]
    fn cholesky_matches_a_known_factorisation() {
        // A = [[4,2],[2,3]] -> L = [[2,0],[1,sqrt(2)]].
        let l = cholesky(&[vec![4.0, 2.0], vec![2.0, 3.0]]).unwrap();
        assert!((l[0][0] - 2.0).abs() < 1e-12);
        assert!((l[1][0] - 1.0).abs() < 1e-12);
        assert!((l[1][1] - 2f64.sqrt()).abs() < 1e-12);
        // log det = ln(det) = ln(4*3 - 2*2) = ln 8.
        assert!((logdet_from_cholesky(&l) - 8f64.ln()).abs() < 1e-12);
    }

    #[test]
    fn cholesky_rejects_non_positive_definite() {
        assert!(cholesky(&[vec![1.0, 2.0], vec![2.0, 1.0]]).is_none());
    }

    #[test]
    fn cholesky_solve_inverts_the_system() {
        let a = [vec![4.0, 2.0], vec![2.0, 3.0]];
        let l = cholesky(&a).unwrap();
        let x = cholesky_solve(&l, &[1.0, 2.0]);
        // Check A x == b.
        let b0 = a[0][0] * x[0] + a[0][1] * x[1];
        let b1 = a[1][0] * x[0] + a[1][1] * x[1];
        assert!((b0 - 1.0).abs() < 1e-12 && (b1 - 2.0).abs() < 1e-12);
    }
}
