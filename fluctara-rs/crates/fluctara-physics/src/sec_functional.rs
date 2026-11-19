// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — SEC Functional (Lyapunov Stability)

//! Experimental coupled-phase functional and history-based score.
//! The supported model input is sixteen finite phases in radians. Partial
//! vectors are accepted by individual routines with different truncation rules.
//! A decreasing numerical functional is not a Lyapunov proof or measured
//! biological coherence; the caller owns parameter validity and interpretation.

use serde::{Deserialize, Serialize};

use crate::params::{N_LAYERS, OMEGA_N, build_knm_matrix};

/// Result of a SEC functional evaluation.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SECResult {
    /// Aggregate model value after replacing a non-finite sum with v_max.
    /// Not measured coherence; histogram epsilon can give a tiny negative term
    /// even with nonnegative weights, so raw V has no unconditional zero floor.
    pub v: f64,
    /// Normalised to [0, 1].
    pub v_normalised: f64,
    /// Kuramoto order parameter from all supplied phases; empty input yields NaN.
    pub r_global: f64,
    /// Difference from the previous successful aggregate evaluation divided by
    /// max(dt,1e-12); first/non-finite derivative returns zero.
    pub dv_dt: f64,
    /// Consumer-facing score: 1 - V_normalised.
    pub coherence_score: f64,
    /// Coupling term before aggregate non-finite fallback; may remain non-finite.
    pub v_coupling: f64,
    /// Raw angular-rate deviation penalty before aggregate non-finite fallback.
    pub v_frequency: f64,
    /// Raw phase-histogram entropy deficit, not thermodynamic entropy.
    pub v_entropy: f64,
}

/// Coupled-phase candidate functional with mutable previous-value history.
/// Normalisation uses a coupling-derived heuristic, not an upper bound on all
/// terms. Inputs, nonnegative finite parameters and interpretation are caller
/// responsibilities; [Self::is_stable] is only a numerical comparison.
pub struct SECFunctional {
    knm: [[f64; N_LAYERS]; N_LAYERS],
    omega: [f64; N_LAYERS],
    lambda_omega: f64,
    lambda_entropy: f64,
    v_max: f64,
    knm_total: f64,
    prev_v: Option<f64>,
}

/// Wrap a phase difference into (-π, π].
fn wrap_to_pi(delta: f64) -> f64 {
    let tau = std::f64::consts::TAU;
    let wrapped = (delta + std::f64::consts::PI).rem_euclid(tau) - std::f64::consts::PI;
    if wrapped == -std::f64::consts::PI {
        std::f64::consts::PI
    } else {
        wrapped
    }
}

impl SECFunctional {
    /// Use catalogue matrix/rates, supplied unchecked penalty weights and
    /// empty evaluation history. See [Self::with_params] for limits.
    pub fn new(lambda_omega: f64, lambda_entropy: f64) -> Self {
        Self::with_params(build_knm_matrix(), OMEGA_N, lambda_omega, lambda_entropy)
    }

    /// Own the fixed sixteen-by-sixteen matrix and sixteen angular rates.
    /// Intended inputs have finite nonnegative coupling/weights and finite rates;
    /// no validation occurs. v_max=max(2*sum(K),1e-12) normalises coupling only.
    /// Frequency/entropy terms may exceed this heuristic.
    pub fn with_params(
        knm: [[f64; N_LAYERS]; N_LAYERS],
        omega: [f64; N_LAYERS],
        lambda_omega: f64,
        lambda_entropy: f64,
    ) -> Self {
        // Coupling-derived normalisation; not a bound on frequency/entropy.
        let knm_sum: f64 = knm.iter().flat_map(|row| row.iter()).sum();
        let v_max = (knm_sum * 2.0).max(1e-12);
        Self {
            knm,
            omega,
            lambda_omega,
            lambda_entropy,
            v_max,
            knm_total: knm_sum,
            prev_v: None,
        }
    }

    /// Default: λ_ω = 0.1, λ_S = 0.01.
    pub fn default_params() -> Self {
        Self::new(0.1, 0.01)
    }

    /// For sixteen phases, compute max(0,sum(K*(1-cos(theta_n-theta_m)))).
    /// A shorter slice limits the trigonometric subtraction to its prefix, but
    /// keeps the full sum(K) baseline; it is not a smaller network. Entries
    /// beyond sixteen are ignored here. Finiteness is not checked.
    pub fn coupling_potential(&self, theta: &[f64]) -> f64 {
        let n = theta.len().min(N_LAYERS);
        let mut s_i = [0.0; N_LAYERS];
        let mut c_i = [0.0; N_LAYERS];
        for i in 0..n {
            s_i[i] = theta[i].sin();
            c_i[i] = theta[i].cos();
        }

        let mut sum_cos_cos = 0.0;
        let mut sum_sin_sin = 0.0;
        for i in 0..n {
            let mut row_cos = 0.0;
            let mut row_sin = 0.0;
            for j in 0..n {
                let k = self.knm[i][j];
                row_cos += k * c_i[j];
                row_sin += k * s_i[j];
            }
            sum_cos_cos += c_i[i] * row_cos;
            sum_sin_sin += s_i[i] * row_sin;
        }

        (self.knm_total - (sum_cos_cos + sum_sin_sin)).max(0.0)
    }

    /// Compute lambda_omega*sum((wrap(theta-prev)/max(dt,1e-12)-omega)^2).
    /// Uses the common prefix up to sixteen entries; no previous vector gives
    /// zero. The phase difference is wrapped into (-π, π] first: the steppers
    /// wrap phases into [0, TAU), so a raw difference across that boundary read
    /// as a jump of nearly -TAU/dt. Valid while |omega·dt| < π.
    /// dt is simulation seconds and angular rates radians per second.
    pub fn frequency_penalty(&self, theta: &[f64], theta_prev: Option<&[f64]>, dt: f64) -> f64 {
        let prev = match theta_prev {
            Some(p) => p,
            None => return 0.0,
        };
        let n = theta.len().min(N_LAYERS).min(prev.len());
        let safe_dt = dt.max(1e-12);
        let mut v = 0.0;
        for i in 0..n {
            let dtheta_dt = wrap_to_pi(theta[i] - prev[i]) / safe_dt;
            let dev = dtheta_dt - self.omega[i];
            v += dev * dev;
        }
        self.lambda_omega * v
    }

    /// Return lambda_entropy*(ln(bins)-H), where bins=max(theta.len(),8).
    /// Wrap every supplied phase to [0,TAU); H=-sum(p*ln(p)), with 1e-12
    /// added to each normalised bin count. Uses all entries, including those
    /// beyond sixteen. This descriptive histogram is not physical entropy.
    pub fn entropy_term(&self, theta: &[f64]) -> f64 {
        let n = theta.len().max(1);
        let n_bins = n.max(8);
        let mut counts = vec![0u32; n_bins];
        let tau = std::f64::consts::TAU;

        for &th in theta {
            let phase = th.rem_euclid(tau);
            let bin = ((phase / tau) * n_bins as f64) as usize;
            let bin = bin.min(n_bins - 1);
            counts[bin] += 1;
        }

        let total = theta.len().max(1) as f64;
        let eps = 1e-12;
        let mut entropy = 0.0;
        for &c in &counts {
            let p = c as f64 / total + eps;
            entropy -= p * p.ln();
        }

        let max_entropy = (n_bins as f64).ln();
        self.lambda_entropy * (max_entropy - entropy)
    }

    /// Combine three terms, clamp normalised V to `[0,1]` and store aggregate V
    /// for the next successful call. The previous phase slice affects only the
    /// frequency term; dV/dt uses this object's independent aggregate history.
    /// No length or parameter validation occurs. Use sixteen finite phases and
    /// finite positive dt for the intended model. Empty phases return Ok with
    /// NaN R. A non-finite aggregate falls back to v_max, while raw terms may
    /// remain non-finite. The returned score is a model transform, not a measure.
    ///
    /// # Errors
    ///
    /// Refuses a non-finite phase in either entire supplied slice, including
    /// entries beyond sixteen. Refusal does not advance aggregate history.
    ///
    /// # Examples
    ///
    /// ```
    /// use fluctara_physics::SECFunctional;
    /// let mut sec = SECFunctional::default_params();
    /// assert!(sec.evaluate(&[f64::NAN; 16], None, 0.01).is_err());
    /// let first = sec.evaluate(&[0.0; 16], None, 0.01).unwrap();
    /// assert_eq!(first.dv_dt, 0.0);
    /// assert_eq!(first.v_frequency, 0.0);
    /// let next = sec.evaluate(&[0.0; 16], None, 0.01).unwrap();
    /// assert_eq!(next.dv_dt, 0.0);
    /// ```
    pub fn evaluate(
        &mut self,
        theta: &[f64],
        theta_prev: Option<&[f64]>,
        dt: f64,
    ) -> Result<SECResult, &'static str> {
        // Validate
        for &th in theta {
            if !th.is_finite() {
                return Err("theta contains NaN or Inf");
            }
        }
        if let Some(prev) = theta_prev {
            for &th in prev {
                if !th.is_finite() {
                    return Err("theta_prev contains NaN or Inf");
                }
            }
        }

        let v_coupling = self.coupling_potential(theta);
        let v_freq = self.frequency_penalty(theta, theta_prev, dt);
        let v_entropy = self.entropy_term(theta);

        let mut v = v_coupling + v_freq + v_entropy;
        if !v.is_finite() {
            v = self.v_max;
        }

        let v_norm = (v / self.v_max).clamp(0.0, 1.0);

        // Kuramoto order parameter
        let n = theta.len() as f64;
        let (sum_sin, sum_cos) = theta
            .iter()
            .fold((0.0, 0.0), |(s, c), &th| (s + th.sin(), c + th.cos()));
        let r = ((sum_sin / n).powi(2) + (sum_cos / n).powi(2))
            .sqrt()
            .clamp(0.0, 1.0);

        // dV/dt estimation
        let dv_dt = if let Some(prev_v) = self.prev_v {
            let d = (v - prev_v) / dt.max(1e-12);
            if d.is_finite() { d } else { 0.0 }
        } else {
            0.0
        };
        self.prev_v = Some(v);

        let coherence_score = (1.0 - v_norm).clamp(0.0, 1.0);

        Ok(SECResult {
            v,
            v_normalised: v_norm,
            r_global: r,
            dv_dt,
            coherence_score,
            v_coupling,
            v_frequency: v_freq,
            v_entropy,
        })
    }

    /// Estimate 2/(PI*g(0)) from a zero-centred Gaussian approximation to
    /// catalogue angular-rate dispersion. Near-zero dispersion returns zero.
    /// This is not a proven or measured synchronisation threshold.
    pub fn critical_coupling(&self) -> f64 {
        let mean: f64 = self.omega.iter().sum::<f64>() / N_LAYERS as f64;
        let var: f64 =
            self.omega.iter().map(|&w| (w - mean).powi(2)).sum::<f64>() / N_LAYERS as f64;
        let std_omega = var.sqrt();
        if std_omega < 1e-12 {
            return 0.0;
        }
        let g0 = 1.0 / ((std::f64::consts::TAU).sqrt() * std_omega);
        2.0 / (std::f64::consts::PI * g0)
    }

    /// Return only result.dv_dt<=tolerance; no parameter/state validation.
    /// A first evaluation has dv_dt=0, so true does not establish stability.
    pub fn is_stable(result: &SECResult, tolerance: f64) -> bool {
        result.dv_dt <= tolerance
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_coupling_potential_aligned() {
        let sec = SECFunctional::default_params();
        // All phases equal → V_coupling = 0
        let theta = vec![1.0; N_LAYERS];
        let v = sec.coupling_potential(&theta);
        assert!(
            v.abs() < 1e-9,
            "V_coupling should be ~0 for aligned phases, got {v}"
        );
    }

    #[test]
    fn test_coupling_potential_non_negative() {
        let sec = SECFunctional::default_params();
        let theta: Vec<f64> = (0..N_LAYERS).map(|i| i as f64 * 0.4).collect();
        let v = sec.coupling_potential(&theta);
        assert!(v >= 0.0, "V_coupling should be non-negative, got {v}");
    }

    #[test]
    fn test_frequency_penalty_zero_without_prev() {
        let sec = SECFunctional::default_params();
        let theta = vec![0.0; N_LAYERS];
        let v = sec.frequency_penalty(&theta, None, 0.01);
        assert_eq!(v, 0.0);
    }

    #[test]
    fn test_entropy_term_non_negative() {
        let sec = SECFunctional::default_params();
        let theta: Vec<f64> = (0..N_LAYERS).map(|i| i as f64 * 0.3).collect();
        let v = sec.entropy_term(&theta);
        assert!(v >= 0.0, "V_entropy should be non-negative, got {v}");
    }

    #[test]
    fn test_evaluate_coherence_in_range() {
        let mut sec = SECFunctional::default_params();
        let theta = vec![0.5; N_LAYERS];
        let result = sec.evaluate(&theta, None, 0.01).unwrap();
        assert!(
            (0.0..=1.0).contains(&result.coherence_score),
            "coherence_score={} out of [0,1]",
            result.coherence_score
        );
    }

    #[test]
    fn test_evaluate_nan_rejected() {
        let mut sec = SECFunctional::default_params();
        let theta = vec![f64::NAN; N_LAYERS];
        assert!(sec.evaluate(&theta, None, 0.01).is_err());
    }

    #[test]
    fn test_aligned_phases_high_coherence() {
        let mut sec = SECFunctional::default_params();
        let theta = vec![1.0; N_LAYERS];
        let result = sec.evaluate(&theta, None, 0.01).unwrap();
        assert!(
            result.coherence_score > 0.9,
            "Aligned phases should give high coherence, got {}",
            result.coherence_score
        );
    }

    #[test]
    fn test_critical_coupling_positive() {
        let sec = SECFunctional::default_params();
        let kc = sec.critical_coupling();
        assert!(kc > 0.0, "K_c should be positive, got {kc}");
    }

    #[test]
    fn test_evaluate_with_prev_theta() {
        let mut sec = SECFunctional::default_params();
        let theta = vec![0.5; N_LAYERS];
        let prev = vec![0.4; N_LAYERS];
        let result = sec.evaluate(&theta, Some(&prev), 0.01).unwrap();
        assert!(
            result.v_frequency > 0.0,
            "frequency penalty should be >0 with drift"
        );
    }

    #[test]
    fn test_dv_dt_tracking() {
        let mut sec = SECFunctional::default_params();
        let t1 = vec![0.5; N_LAYERS];
        let r1 = sec.evaluate(&t1, None, 0.01).unwrap();
        assert_eq!(r1.dv_dt, 0.0, "first eval should have dv_dt=0");

        let r2 = sec.evaluate(&t1, None, 0.01).unwrap();
        assert!(r2.dv_dt.is_finite(), "second eval should have finite dv_dt");
    }

    #[test]
    fn test_is_stable() {
        let result = SECResult {
            v: 1.0,
            v_normalised: 0.1,
            r_global: 0.9,
            dv_dt: -0.5,
            coherence_score: 0.9,
            v_coupling: 0.5,
            v_frequency: 0.3,
            v_entropy: 0.2,
        };
        assert!(SECFunctional::is_stable(&result, 0.01));
        let unstable = SECResult {
            dv_dt: 0.5,
            ..result
        };
        assert!(!SECFunctional::is_stable(&unstable, 0.01));
    }

    #[test]
    fn test_nan_in_theta_prev_rejected() {
        let mut sec = SECFunctional::default_params();
        let theta = vec![0.5; N_LAYERS];
        let prev = vec![f64::NAN; N_LAYERS];
        assert!(sec.evaluate(&theta, Some(&prev), 0.01).is_err());
    }

    #[test]
    fn test_frequency_penalty_with_matching_omega() {
        let sec = SECFunctional::default_params();
        // If dθ/dt ≈ ω, penalty should be small
        let theta: Vec<f64> = (0..N_LAYERS).map(|i| OMEGA_N[i] * 0.01).collect();
        let prev = vec![0.0; N_LAYERS];
        let v = sec.frequency_penalty(&theta, Some(&prev), 0.01);
        // Should be small-ish since we're close to natural frequency
        assert!(v.is_finite());
    }

    #[test]
    fn test_frequency_penalty_unwraps_the_phase_boundary() {
        // Every layer advances 0.01 rad; one pair straddles the wrap at TAU.
        let sec = SECFunctional::default_params();
        let tau = std::f64::consts::TAU;
        let inside: Vec<f64> = (0..N_LAYERS).map(|_| 1.0).collect();
        let prev_inside: Vec<f64> = (0..N_LAYERS).map(|_| 0.99).collect();
        let crossing: Vec<f64> = (0..N_LAYERS).map(|_| 0.005).collect();
        let prev_crossing: Vec<f64> = (0..N_LAYERS).map(|_| tau - 0.005).collect();
        let a = sec.frequency_penalty(&inside, Some(&prev_inside), 0.01);
        let b = sec.frequency_penalty(&crossing, Some(&prev_crossing), 0.01);
        assert!((a - b).abs() <= 1e-9 * a.abs().max(1.0), "{a} vs {b}");
        assert_eq!(wrap_to_pi(-std::f64::consts::PI), std::f64::consts::PI);
        assert!(
            (wrap_to_pi(3.0 * std::f64::consts::PI / 2.0) + std::f64::consts::PI / 2.0).abs()
                < 1e-12
        );
    }

    #[test]
    fn test_entropy_uniform_distribution() {
        let sec = SECFunctional::default_params();
        // Uniformly spaced phases → max entropy → minimum lambda_entropy contribution
        let theta: Vec<f64> = (0..N_LAYERS)
            .map(|i| std::f64::consts::TAU * i as f64 / N_LAYERS as f64)
            .collect();
        let v = sec.entropy_term(&theta);
        assert!(v.is_finite());
    }

    #[test]
    fn test_critical_coupling_uniform_frequencies() {
        let knm = build_knm_matrix();
        let omega = [1.0; N_LAYERS]; // all same → std=0
        let sec = SECFunctional::with_params(knm, omega, 0.1, 0.01);
        let kc = sec.critical_coupling();
        assert_eq!(kc, 0.0, "uniform freq should give K_c=0");
    }

    #[test]
    fn test_v_normalised_bounded() {
        let mut sec = SECFunctional::default_params();
        let theta: Vec<f64> = (0..N_LAYERS).map(|i| i as f64 * 1.5).collect();
        let r = sec.evaluate(&theta, None, 0.01).unwrap();
        assert!((0.0..=1.0).contains(&r.v_normalised));
        assert!((0.0..=1.0).contains(&r.coherence_score));
        assert!((0.0..=1.0).contains(&r.r_global));
    }
}
