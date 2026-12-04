// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — PGBO (Phase→Geometry Bridge Operator)

use serde::{Deserialize, Serialize};

/// PGBO configuration.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PGBOConfig {
    /// Weight of the boundary potential in the drive, `u = dθ/dt − alpha·A`.
    pub alpha: f64,
    /// Gain of the metric perturbation, `h = kappa·u⊗u`.
    pub kappa: f64,
    /// Lower bound recorded for `alpha`; nothing in this workspace clamps `alpha` to it.
    pub alpha_min: f64,
    /// Upper bound recorded for `alpha`; nothing in this workspace clamps `alpha` to it.
    pub alpha_max: f64,
    /// Lower bound callers clamp `kappa` to when they adjust it (the SSGF engine does).
    pub kappa_min: f64,
    /// Upper bound callers clamp `kappa` to when they adjust it (the SSGF engine does).
    pub kappa_max: f64,
    /// Saturation scale: the drive is multiplied by `1 / (1 + |u| / u_cap)`.
    pub u_cap: f64,
    /// Remove the trace of `h` (subtract `kappa·|u|² / D` on the diagonal).
    pub traceless: bool,
}

impl Default for PGBOConfig {
    fn default() -> Self {
        Self {
            alpha: 0.5,
            kappa: 0.3,
            alpha_min: 0.0,
            alpha_max: 5.0,
            kappa_min: 0.0,
            kappa_max: 5.0,
            u_cap: 10.0,
            traceless: false,
        }
    }
}

impl PGBOConfig {
    /// Validate that all configuration scalars are finite, `u_cap > 0`, and
    /// `alpha_min <= alpha_max`, `kappa_min <= kappa_max`.
    pub fn validate(&self) -> Result<(), String> {
        if !self.alpha.is_finite() {
            return Err("alpha must be finite".to_string());
        }
        if !self.kappa.is_finite() {
            return Err("kappa must be finite".to_string());
        }
        if !self.alpha_min.is_finite() || !self.alpha_max.is_finite() {
            return Err("alpha bounds must be finite".to_string());
        }
        if self.alpha_min > self.alpha_max {
            return Err(format!(
                "alpha_min ({}) must be <= alpha_max ({})",
                self.alpha_min, self.alpha_max
            ));
        }
        if !self.kappa_min.is_finite() || !self.kappa_max.is_finite() {
            return Err("kappa bounds must be finite".to_string());
        }
        if self.kappa_min > self.kappa_max {
            return Err(format!(
                "kappa_min ({}) must be <= kappa_max ({})",
                self.kappa_min, self.kappa_max
            ));
        }
        if !self.u_cap.is_finite() || self.u_cap <= 0.0 {
            return Err(format!(
                "u_cap must be finite and positive, got {}",
                self.u_cap
            ));
        }
        Ok(())
    }
}

/// Overflow-safe Euclidean norm of a finite slice.
fn scaled_l2_norm(values: &[f64]) -> f64 {
    let max_abs = values
        .iter()
        .map(|v| if v.is_finite() { v.abs() } else { 0.0 })
        .fold(0.0_f64, f64::max);
    if max_abs == 0.0 {
        return 0.0;
    }
    let sum_sq: f64 = values
        .iter()
        .map(|v| {
            if v.is_finite() {
                let s = v / max_abs;
                s * s
            } else {
                0.0
            }
        })
        .sum();
    max_abs * sum_sq.sqrt()
}

/// Saturate `u_mu` in place by `1 / (1 + |u| / u_cap)` and return the saturated Euclidean norm.
fn saturate_drive(u_mu: &mut [f64], u_cap: f64) -> f64 {
    for v in u_mu.iter_mut() {
        if !v.is_finite() {
            *v = 0.0;
        }
    }
    let u_norm = scaled_l2_norm(u_mu);
    if !u_cap.is_finite() {
        if u_cap.is_sign_positive() && u_cap.is_infinite() {
            return u_norm;
        }
        u_mu.fill(0.0);
        return 0.0;
    }
    if u_cap <= 0.0 {
        u_mu.fill(0.0);
        return 0.0;
    }
    if u_norm <= 1e-12 {
        return u_norm;
    }
    if u_norm <= u_cap {
        let scale = 1.0 / (1.0 + u_norm / u_cap);
        for v in u_mu.iter_mut() {
            *v *= scale;
        }
        u_norm * scale
    } else {
        let saturated_norm = u_cap / (1.0 + u_cap / u_norm);
        for v in u_mu.iter_mut() {
            *v = (*v / u_norm) * saturated_norm;
        }
        saturated_norm
    }
}

/// Fill `h_munu = kappa * u outer u` (optionally traceless) and return `(h_trace, h_frob)`.
fn compute_metric(
    u_mu: &[f64],
    u_norm: f64,
    kappa: f64,
    traceless: bool,
    h_munu: &mut [f64],
) -> (f64, f64) {
    let d = u_mu.len();
    debug_assert_eq!(h_munu.len(), d * d);
    if d == 0 {
        return (0.0, 0.0);
    }
    let safe_kappa = if kappa.is_finite() { kappa } else { 0.0 };
    for i in 0..d {
        let ui = u_mu[i];
        let row = &mut h_munu[i * d..(i + 1) * d];
        for j in 0..d {
            row[j] = safe_kappa * ui * u_mu[j];
        }
    }
    let u_sq = u_norm * u_norm;
    if traceless {
        let trace = safe_kappa * u_sq;
        let corr = trace / d as f64;
        for i in 0..d {
            h_munu[i * d + i] -= corr;
        }
        let h_frob = safe_kappa.abs() * u_sq * (1.0 - 1.0 / d as f64).max(0.0).sqrt();
        (0.0, h_frob)
    } else {
        (safe_kappa * u_sq, safe_kappa.abs() * u_sq)
    }
}

/// PGBO engine state snapshot.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PGBOState {
    /// The configured `alpha`.
    pub alpha: f64,
    /// The configured `kappa`.
    pub kappa: f64,
    /// Euclidean norm of the last drive vector, after saturation.
    pub u_norm: f64,
    /// Trace of the last `h` (`kappa·|u|²`, or 0 when traceless or `D == 0`).
    pub h_trace: f64,
    /// Non-negative Frobenius norm of the last `h` (`|kappa|·|u|²`, times `√(1 − 1/D)` when
    /// traceless, or 0 when `D == 0`).
    pub h_frob: f64,
    /// Whether the trace is removed.
    pub traceless: bool,
    /// Dimension `D`, the number of phases.
    pub d: usize,
}

/// Phase→Geometry Bridge Operator engine.
///
/// Mirrors `PGBOEngine` from `pgbo.py`.
pub struct PGBOEngine {
    d: usize,
    /// Configuration; public so a caller can retune `kappa` within its bounds between steps.
    pub cfg: PGBOConfig,
    // Boundary potential (zero by default)
    a_mu: Vec<f64>,
    /// Drive vector `u` of the last [`Self::compute`], length `D`.
    pub u_mu: Vec<f64>,
    /// Metric perturbation `h` of the last [`Self::compute`], `D×D` flattened row-major.
    pub h_munu: Vec<f64>,
    /// Norm of [`Self::u_mu`] after saturation.
    pub u_norm: f64,
    /// Trace of [`Self::h_munu`].
    pub h_trace: f64,
    /// Non-negative Frobenius norm of [`Self::h_munu`].
    pub h_frob: f64,
    // Previous finite theta per lane (NaN marks missing/invalid lanes) for finite-difference gradient
    prev_theta: Option<Vec<f64>>,
}

impl PGBOEngine {
    /// Build a validated engine for `n` phases with `config`.
    ///
    /// Returns an error if `config` has non-finite parameters, inverted bounds,
    /// non-positive `u_cap`, or if `n * n` overflows `usize`.
    pub fn try_new(n: usize, config: PGBOConfig) -> Result<Self, String> {
        config.validate()?;
        let matrix_len = n
            .checked_mul(n)
            .ok_or_else(|| format!("PGBO dimension {n} overflows D*D matrix size"))?;
        Ok(Self {
            d: n,
            cfg: config,
            a_mu: vec![0.0; n],
            u_mu: vec![0.0; n],
            h_munu: vec![0.0; matrix_len],
            u_norm: 0.0,
            h_trace: 0.0,
            h_frob: 0.0,
            prev_theta: None,
        })
    }

    /// Build an engine for `n` phases with `config`, a zero boundary potential and no previous
    /// phases, so the first [`Self::compute`] starts from a zero phase gradient.
    pub fn new(n: usize, config: PGBOConfig) -> Self {
        let matrix_len = n
            .checked_mul(n)
            .expect("PGBO dimension n overflows n * n matrix allocation");
        Self {
            d: n,
            cfg: config,
            a_mu: vec![0.0; n],
            u_mu: vec![0.0; n],
            h_munu: vec![0.0; matrix_len],
            u_norm: 0.0,
            h_trace: 0.0,
            h_frob: 0.0,
            prev_theta: None,
        }
    }

    /// Build an engine for `n` phases with [`PGBOConfig::default`].
    pub fn default_params(n: usize) -> Self {
        Self::new(n, PGBOConfig::default())
    }

    /// Set the boundary injection potential (L10 handle).
    ///
    /// Tail entries beyond `a_mu.len()` are zeroed and non-finite entries are clamped to `0.0`.
    pub fn set_boundary_potential(&mut self, a_mu: &[f64]) {
        self.a_mu.fill(0.0);
        for (dst, &src) in self.a_mu.iter_mut().zip(a_mu.iter()) {
            *dst = if src.is_finite() { src } else { 0.0 };
        }
    }

    /// Set the boundary injection potential (L10 handle) with strict length and finiteness checks.
    pub fn try_set_boundary_potential(&mut self, a_mu: &[f64]) -> Result<(), String> {
        if a_mu.len() != self.d {
            return Err(format!(
                "boundary potential length {} does not match dimension {}",
                a_mu.len(),
                self.d
            ));
        }
        if a_mu.iter().any(|v| !v.is_finite()) {
            return Err("boundary potential entries must be finite".to_string());
        }
        self.a_mu.copy_from_slice(a_mu);
        Ok(())
    }

    /// Compute the PGBO from current phases with strict dimension, finiteness, and `dt > 0` checks.
    ///
    /// Returns `(u_mu, h_munu_flat)` where `h_munu_flat` is `D×D` row-major.
    pub fn try_compute(&mut self, theta: &[f64], dt: f64) -> Result<(&[f64], &[f64]), String> {
        self.cfg.validate()?;
        if theta.len() != self.d {
            return Err(format!(
                "theta length {} does not match dimension {}",
                theta.len(),
                self.d
            ));
        }
        if theta.iter().any(|v| !v.is_finite()) {
            return Err("theta entries must be finite".to_string());
        }
        if !dt.is_finite() || dt <= 0.0 {
            return Err(format!("dt must be finite and positive, got {dt}"));
        }
        Ok(self.compute(theta, dt))
    }

    /// Compute the PGBO from current phases.
    ///
    /// Returns `(u_mu, h_munu_flat)` where `h_munu_flat` is `D×D` row-major.
    /// Tail lanes beyond `theta.len()` and non-finite lanes contribute a zero phase gradient
    /// rather than retaining stale values from earlier calls.
    pub fn compute(&mut self, theta: &[f64], dt: f64) -> (&[f64], &[f64]) {
        let d = self.d;
        let n_in = d.min(theta.len());

        // Clear u_mu on every step so shorter inputs never retain or accumulate stale tails.
        self.u_mu.fill(0.0);

        // Finite-difference phase gradient with wrapping
        if let Some(ref prev) = self.prev_theta
            && dt.is_finite()
            && dt > 0.0
        {
            let tau = std::f64::consts::TAU;
            let pi = std::f64::consts::PI;
            let denom = dt.max(1e-12);
            for i in 0..n_in.min(prev.len()) {
                let cur = theta[i];
                let prv = prev[i];
                if cur.is_finite() && prv.is_finite() {
                    let raw_diff = cur - prv;
                    let wrapped = (raw_diff + pi).rem_euclid(tau) - pi;
                    self.u_mu[i] = wrapped / denom;
                }
            }
        }

        // Record finite lanes of the current phase snapshot without heap-allocating every step.
        let prev = self.prev_theta.get_or_insert_with(|| vec![f64::NAN; d]);
        prev.resize(d, f64::NAN);
        for (i, slot) in prev.iter_mut().enumerate() {
            *slot = if i < n_in && theta[i].is_finite() {
                theta[i]
            } else {
                f64::NAN
            };
        }

        // Covariant drive: u_mu -= alpha * A_mu
        let safe_alpha = if self.cfg.alpha.is_finite() {
            self.cfg.alpha
        } else {
            0.0
        };
        for i in 0..d {
            let a_i = if self.a_mu[i].is_finite() {
                self.a_mu[i]
            } else {
                0.0
            };
            self.u_mu[i] -= safe_alpha * a_i;
        }

        // Saturation cap
        self.u_norm = saturate_drive(&mut self.u_mu, self.cfg.u_cap);

        // Induced metric perturbation: h_munu = kappa * u_mu outer u_mu
        (self.h_trace, self.h_frob) = compute_metric(
            &self.u_mu,
            self.u_norm,
            self.cfg.kappa,
            self.cfg.traceless,
            &mut self.h_munu,
        );

        (&self.u_mu, &self.h_munu)
    }

    /// Return serialisable engine state.
    pub fn get_state(&self) -> PGBOState {
        PGBOState {
            alpha: self.cfg.alpha,
            kappa: self.cfg.kappa,
            u_norm: self.u_norm,
            h_trace: self.h_trace,
            h_frob: self.h_frob,
            traceless: self.cfg.traceless,
            d: self.d,
        }
    }

    /// Reset engine state.
    pub fn reset(&mut self) {
        self.u_mu.fill(0.0);
        self.h_munu.fill(0.0);
        self.a_mu.fill(0.0);
        self.u_norm = 0.0;
        self.h_trace = 0.0;
        self.h_frob = 0.0;
        self.prev_theta = None;
    }
}

/// Validated standalone phase→geometry bridge (single-shot, no state).
///
/// Rejects mismatched `dphi_mu`/`a_mu` lengths, non-finite inputs, non-positive `u_cap`,
/// or dimension overflow.
pub fn try_phase_geometry_bridge(
    dphi_mu: &[f64],
    a_mu: &[f64],
    alpha: f64,
    kappa: f64,
    u_cap: f64,
    traceless: bool,
) -> Result<(Vec<f64>, Vec<f64>), String> {
    if dphi_mu.len() != a_mu.len() {
        return Err(format!(
            "dphi_mu length {} does not match a_mu length {}",
            dphi_mu.len(),
            a_mu.len()
        ));
    }
    if dphi_mu.iter().any(|v| !v.is_finite()) {
        return Err("dphi_mu entries must be finite".to_string());
    }
    if a_mu.iter().any(|v| !v.is_finite()) {
        return Err("a_mu entries must be finite".to_string());
    }
    if !alpha.is_finite() {
        return Err("alpha must be finite".to_string());
    }
    if !kappa.is_finite() {
        return Err("kappa must be finite".to_string());
    }
    if !u_cap.is_finite() || u_cap <= 0.0 {
        return Err(format!("u_cap must be finite and positive, got {u_cap}"));
    }
    dphi_mu
        .len()
        .checked_mul(dphi_mu.len())
        .ok_or_else(|| format!("PGBO dimension {} overflows D*D matrix size", dphi_mu.len()))?;
    Ok(phase_geometry_bridge(
        dphi_mu, a_mu, alpha, kappa, u_cap, traceless,
    ))
}

/// Standalone phase→geometry bridge (single-shot, no state).
///
/// `dphi_mu` has length `D`. Missing tail entries when `a_mu.len() < D` are treated as zero
/// boundary potential, and non-finite inputs are sanitised so the bridge never panics or
/// produces `NaN`/`Inf`.
pub fn phase_geometry_bridge(
    dphi_mu: &[f64],
    a_mu: &[f64],
    alpha: f64,
    kappa: f64,
    u_cap: f64,
    traceless: bool,
) -> (Vec<f64>, Vec<f64>) {
    let d = dphi_mu.len();
    let safe_alpha = if alpha.is_finite() { alpha } else { 0.0 };

    // u_mu = dphi_mu - alpha * A_mu (missing A_mu tail treated as 0.0)
    let mut u_mu: Vec<f64> = (0..d)
        .map(|i| {
            let dp = if dphi_mu[i].is_finite() {
                dphi_mu[i]
            } else {
                0.0
            };
            let a = a_mu
                .get(i)
                .copied()
                .filter(|v| v.is_finite())
                .unwrap_or(0.0);
            dp - safe_alpha * a
        })
        .collect();

    // Saturation
    let u_norm = saturate_drive(&mut u_mu, u_cap);

    // Outer product: h_munu = kappa * u outer u (plus optional traceless projection)
    let matrix_len = d
        .checked_mul(d)
        .expect("phase_geometry_bridge dimension overflows D * D");
    let mut h_munu = vec![0.0; matrix_len];
    let _ = compute_metric(&u_mu, u_norm, kappa, traceless, &mut h_munu);

    (u_mu, h_munu)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_pgbo_engine_initial_state() {
        let engine = PGBOEngine::default_params(4);
        let state = engine.get_state();
        assert!((state.u_norm).abs() < 1e-9);
        assert!((state.h_frob).abs() < 1e-9);
        assert_eq!(state.d, 4);
    }

    #[test]
    fn test_pgbo_engine_first_compute_zero() {
        let mut engine = PGBOEngine::default_params(4);
        let theta = vec![0.1, 0.2, 0.3, 0.4];
        engine.compute(&theta, 0.01);
        // First call: no prev_theta, so u_mu = -alpha * A_mu = 0
        assert!(
            engine.u_norm < 1e-9,
            "First compute should give u_norm~0, got {}",
            engine.u_norm
        );
    }

    #[test]
    fn test_pgbo_engine_second_compute_nonzero() {
        let mut engine = PGBOEngine::default_params(4);
        let theta1 = vec![0.1, 0.2, 0.3, 0.4];
        engine.compute(&theta1, 0.01);
        let theta2 = vec![0.2, 0.3, 0.4, 0.5];
        engine.compute(&theta2, 0.01);
        assert!(engine.u_norm > 0.0, "Second compute should give u_norm>0");
        assert!(engine.h_frob > 0.0, "h_frob should be positive");
    }

    #[test]
    fn test_pgbo_h_munu_symmetric() {
        let mut engine = PGBOEngine::default_params(4);
        let theta1 = vec![0.1, 0.2, 0.3, 0.4];
        engine.compute(&theta1, 0.01);
        let theta2 = vec![0.5, 0.1, 0.7, 0.2];
        engine.compute(&theta2, 0.01);

        let d = 4;
        for i in 0..d {
            for j in 0..d {
                let hij = engine.h_munu[i * d + j];
                let hji = engine.h_munu[j * d + i];
                assert!(
                    (hij - hji).abs() < 1e-12,
                    "h[{i},{j}]={hij} != h[{j},{i}]={hji}"
                );
            }
        }
    }

    #[test]
    fn test_pgbo_h_munu_psd() {
        let mut engine = PGBOEngine::default_params(4);
        let theta1 = vec![0.1, 0.2, 0.3, 0.4];
        engine.compute(&theta1, 0.01);
        let theta2 = vec![0.5, 0.1, 0.7, 0.2];
        engine.compute(&theta2, 0.01);

        // h = kappa * u outer u is rank-1 PSD. Check x^T h x >= 0 for random x.
        let d = 4;
        let x = [1.0, -0.5, 0.3, 0.7];
        let mut xhx = 0.0;
        for i in 0..d {
            for j in 0..d {
                xhx += x[i] * engine.h_munu[i * d + j] * x[j];
            }
        }
        assert!(xhx >= -1e-12, "h should be PSD, got x^T h x = {xhx}");
    }

    #[test]
    fn test_pgbo_traceless_mode() {
        let config = PGBOConfig {
            traceless: true,
            ..Default::default()
        };
        let mut engine = PGBOEngine::new(4, config);
        let theta1 = vec![0.1, 0.2, 0.3, 0.4];
        engine.compute(&theta1, 0.01);
        let theta2 = vec![0.5, 0.1, 0.7, 0.2];
        engine.compute(&theta2, 0.01);

        let d = 4;
        let trace: f64 = (0..d).map(|i| engine.h_munu[i * d + i]).sum();
        assert!(
            trace.abs() < 1e-10,
            "Traceless h should have |Tr|<1e-10, got {trace}"
        );
    }

    #[test]
    fn test_pgbo_saturation() {
        let config = PGBOConfig {
            u_cap: 1.0,
            ..Default::default()
        };
        let mut engine = PGBOEngine::new(4, config);
        let theta1 = vec![0.0, 0.0, 0.0, 0.0];
        engine.compute(&theta1, 0.01);
        // Large phase jump
        let theta2 = vec![3.0, 3.0, 3.0, 3.0];
        engine.compute(&theta2, 0.01);
        // u_norm should be bounded by the saturation mechanism
        assert!(
            engine.u_norm < 100.0,
            "u_norm should be saturated, got {}",
            engine.u_norm
        );
    }

    #[test]
    fn test_pgbo_reset() {
        let mut engine = PGBOEngine::default_params(4);
        let theta1 = vec![0.1, 0.2, 0.3, 0.4];
        engine.compute(&theta1, 0.01);
        let theta2 = vec![0.5, 0.1, 0.7, 0.2];
        engine.compute(&theta2, 0.01);
        engine.reset();
        assert!(engine.u_norm < 1e-9);
        assert!(engine.h_frob < 1e-9);
    }

    #[test]
    fn test_phase_geometry_bridge_standalone() {
        let dphi = vec![1.0, 0.5, -0.3, 0.2];
        let a_mu = vec![0.1, 0.0, 0.2, 0.0];
        let (u, h) = phase_geometry_bridge(&dphi, &a_mu, 0.5, 0.3, 10.0, false);
        assert_eq!(u.len(), 4);
        assert_eq!(h.len(), 16);
        // h should be symmetric
        for i in 0..4 {
            for j in 0..4 {
                assert!((h[i * 4 + j] - h[j * 4 + i]).abs() < 1e-12);
            }
        }
    }

    #[test]
    fn test_phase_geometry_bridge_traceless() {
        let dphi = vec![1.0, 0.5, -0.3, 0.2];
        let a_mu = vec![0.0; 4];
        let (_, h) = phase_geometry_bridge(&dphi, &a_mu, 0.0, 0.3, 10.0, true);
        let trace: f64 = (0..4).map(|i| h[i * 4 + i]).sum();
        assert!(
            trace.abs() < 1e-10,
            "Traceless bridge should have |Tr|<1e-10, got {trace}"
        );
    }

    #[test]
    fn test_boundary_potential() {
        let mut engine = PGBOEngine::default_params(4);
        let a = vec![1.0, 2.0, 3.0, 4.0];
        engine.set_boundary_potential(&a);
        let theta1 = vec![0.0; 4];
        engine.compute(&theta1, 0.01);
        // First compute: u_mu = 0 - alpha*A_mu = -0.5*[1,2,3,4]
        // After saturation, u_norm should be > 0
        assert!(
            engine.u_norm > 0.0,
            "Boundary potential should create non-zero u"
        );
    }

    #[test]
    fn test_phase_geometry_bridge_short_boundary_potential_matches_zero_padded() {
        let dphi = [1.0, 2.0, 3.0];
        let (u_short, h_short) = phase_geometry_bridge(&dphi, &[0.5], 0.5, 0.3, 10.0, false);
        let (u_padded, h_padded) =
            phase_geometry_bridge(&dphi, &[0.5, 0.0, 0.0], 0.5, 0.3, 10.0, false);
        assert_eq!(u_short.len(), 3);
        assert_eq!(h_short.len(), 9);
        for (a, b) in u_short.iter().zip(u_padded.iter()) {
            assert!((a - b).abs() < 1e-12, "u mismatch: {a} vs {b}");
        }
        for (a, b) in h_short.iter().zip(h_padded.iter()) {
            assert!((a - b).abs() < 1e-12, "h mismatch: {a} vs {b}");
        }

        let (u_empty, h_empty) = phase_geometry_bridge(&dphi, &[], 0.5, 0.3, 10.0, true);
        assert_eq!(u_empty.len(), 3);
        assert_eq!(h_empty.len(), 9);
        assert!(u_empty.iter().all(|v| v.is_finite()));
        assert!(h_empty.iter().all(|v| v.is_finite()));
    }

    #[test]
    fn test_negative_kappa_has_nonnegative_frobenius_norm() {
        for traceless in [false, true] {
            let mut engine = PGBOEngine::new(
                4,
                PGBOConfig {
                    kappa: -0.3,
                    traceless,
                    ..Default::default()
                },
            );
            engine.compute(&[0.0, 0.0, 0.0, 0.0], 0.01);
            engine.compute(&[0.1, 0.2, 0.3, 0.4], 0.01);

            let direct_frob: f64 = engine.h_munu.iter().map(|v| v * v).sum::<f64>().sqrt();
            assert!(
                engine.h_frob > 0.0,
                "traceless={traceless}: h_frob must be positive for non-zero negative-kappa metric, got {}",
                engine.h_frob
            );
            assert!(
                (engine.h_frob - direct_frob).abs() < 1e-12,
                "traceless={traceless}: h_frob={} != direct ||h||_F={direct_frob}",
                engine.h_frob
            );
            if traceless {
                assert!(engine.h_trace.abs() < 1e-12);
            } else {
                assert!(engine.h_trace < 0.0);
                assert!((engine.h_trace.abs() - engine.h_frob).abs() < 1e-12);
            }
        }
    }

    #[test]
    fn test_short_theta_does_not_retain_or_drift_tail() {
        let mut engine = PGBOEngine::default_params(4);
        engine.set_boundary_potential(&[1.0, 1.0, 1.0, 1.0]);
        engine.compute(&[0.0, 0.0, 0.0, 0.0], 0.01);
        let baseline_tail = engine.u_mu[2];

        // Repeated calls with shorter theta must not accumulate -alpha * A_mu on tail lanes.
        engine.compute(&[0.0, 0.0], 0.01);
        assert!(
            (engine.u_mu[2] - baseline_tail).abs() < 1e-12
                && (engine.u_mu[3] - baseline_tail).abs() < 1e-12,
            "tail drifted on step 2: got {:?}, expected {baseline_tail}",
            &engine.u_mu[2..]
        );
        engine.compute(&[0.0, 0.0], 0.01);
        assert!(
            (engine.u_mu[2] - baseline_tail).abs() < 1e-12
                && (engine.u_mu[3] - baseline_tail).abs() < 1e-12,
            "tail drifted on step 3: got {:?}, expected {baseline_tail}",
            &engine.u_mu[2..]
        );

        // With zero boundary potential, a shorter theta must zero tail lanes that were previously active.
        let mut engine_zero_a = PGBOEngine::default_params(4);
        engine_zero_a.compute(&[0.0, 0.0, 0.0, 0.0], 0.01);
        engine_zero_a.compute(&[0.1, 0.2, 0.3, 0.4], 0.01);
        assert!(engine_zero_a.u_mu[2].abs() > 1e-3);
        engine_zero_a.compute(&[0.1, 0.2], 0.01);
        assert!(engine_zero_a.u_mu[2].abs() < 1e-12);
        assert!(engine_zero_a.u_mu[3].abs() < 1e-12);
    }

    #[test]
    fn test_short_boundary_potential_clears_stale_tail() {
        let mut engine = PGBOEngine::default_params(4);
        engine.set_boundary_potential(&[1.0, 2.0, 3.0, 4.0]);
        engine.set_boundary_potential(&[0.0, 0.0]);
        engine.compute(&[0.0, 0.0, 0.0, 0.0], 0.01);
        assert!(engine.u_mu[2].abs() < 1e-12);
        assert!(engine.u_mu[3].abs() < 1e-12);
        assert!(engine.u_norm < 1e-12);
    }

    #[test]
    fn test_zero_and_one_dimension_traceless_are_finite() {
        for d in [0usize, 1usize] {
            for traceless in [false, true] {
                let mut engine = PGBOEngine::new(
                    d,
                    PGBOConfig {
                        traceless,
                        ..Default::default()
                    },
                );
                let theta = vec![0.25; d];
                engine.compute(&theta, 0.01);
                let theta2 = vec![0.5; d];
                engine.compute(&theta2, 0.01);
                assert!(engine.u_norm.is_finite());
                assert!(engine.h_trace.is_finite());
                assert!(engine.h_frob.is_finite());
                assert!(engine.h_frob >= 0.0);
                if d == 0 || traceless {
                    assert!(engine.h_trace.abs() < 1e-12);
                }
                if d <= 1 && traceless {
                    assert!(engine.h_frob.abs() < 1e-12);
                }
            }
        }
    }

    #[test]
    fn test_nonfinite_and_extreme_inputs_never_poison_engine_or_bridge() {
        // Negative / zero / NaN u_cap in infallible bridge must stay finite.
        for bad_cap in [0.0, -1.0, f64::NAN, f64::NEG_INFINITY] {
            let (u, h) = phase_geometry_bridge(&[1.0, 2.0], &[0.0, 0.0], 0.5, 0.3, bad_cap, false);
            assert!(u.iter().all(|v| v.is_finite() && *v == 0.0));
            assert!(h.iter().all(|v| v.is_finite() && *v == 0.0));
        }

        // Huge finite drive saturates cleanly to u_cap without squaring overflow.
        let (u_huge, h_huge) =
            phase_geometry_bridge(&[1e250, 0.0], &[0.0, 0.0], 0.0, 0.3, 10.0, false);
        assert!((u_huge[0] - 10.0).abs() < 1e-9);
        assert!(u_huge[1].abs() < 1e-12);
        assert!(h_huge.iter().all(|v| v.is_finite()));

        // Non-finite theta must not poison the next valid step.
        let mut engine = PGBOEngine::default_params(2);
        engine.compute(&[0.0, 0.0], 0.01);
        engine.compute(&[f64::NAN, 0.1], 0.01);
        assert!(engine.u_norm.is_finite() && engine.h_frob.is_finite());
        engine.compute(&[0.2, 0.2], 0.01);
        assert!(engine.u_mu.iter().all(|v| v.is_finite()));
        assert!(engine.u_norm.is_finite() && engine.h_frob.is_finite());
        assert!(
            engine.u_mu[0].abs() < 1e-12,
            "recovered lane starts from zero gradient"
        );
        assert!(
            engine.u_mu[1] > 0.0,
            "healthy lane continues tracking phase difference"
        );
    }

    #[test]
    fn test_validated_constructors_and_methods_reject_invalid_inputs() {
        assert!(PGBOEngine::try_new(4, PGBOConfig::default()).is_ok());

        let bad_u_cap = PGBOConfig {
            u_cap: 0.0,
            ..Default::default()
        };
        assert!(PGBOEngine::try_new(4, bad_u_cap).is_err());

        let bad_alpha_bounds = PGBOConfig {
            alpha_min: 3.0,
            alpha_max: 1.0,
            ..Default::default()
        };
        assert!(PGBOEngine::try_new(4, bad_alpha_bounds).is_err());

        let bad_kappa_bounds = PGBOConfig {
            kappa_min: 4.0,
            kappa_max: 2.0,
            ..Default::default()
        };
        assert!(PGBOEngine::try_new(4, bad_kappa_bounds).is_err());

        let nan_kappa = PGBOConfig {
            kappa: f64::NAN,
            ..Default::default()
        };
        assert!(PGBOEngine::try_new(4, nan_kappa).is_err());

        let mut engine = PGBOEngine::try_new(3, PGBOConfig::default()).expect("valid config");
        assert!(engine.try_compute(&[0.0, 0.1], 0.01).is_err());
        assert!(engine.try_compute(&[0.0, f64::NAN, 0.2], 0.01).is_err());
        assert!(engine.try_compute(&[0.0, 0.1, 0.2], 0.0).is_err());
        assert!(engine.try_compute(&[0.0, 0.1, 0.2], -0.01).is_err());
        assert!(engine.try_compute(&[0.0, 0.1, 0.2], f64::NAN).is_err());
        assert!(engine.try_set_boundary_potential(&[0.1, 0.2]).is_err());
        assert!(
            engine
                .try_set_boundary_potential(&[0.1, f64::INFINITY, 0.3])
                .is_err()
        );
        assert!(engine.try_set_boundary_potential(&[0.1, 0.2, 0.3]).is_ok());
        assert!(engine.try_compute(&[0.0, 0.1, 0.2], 0.01).is_ok());

        assert!(try_phase_geometry_bridge(&[1.0, 2.0], &[0.5], 0.5, 0.3, 10.0, false).is_err());
        assert!(
            try_phase_geometry_bridge(&[1.0, f64::NAN], &[0.0, 0.0], 0.5, 0.3, 10.0, false)
                .is_err()
        );
        assert!(try_phase_geometry_bridge(&[1.0, 2.0], &[0.0, 0.0], 0.5, 0.3, 0.0, false).is_err());
        assert!(try_phase_geometry_bridge(&[1.0, 2.0], &[0.0, 0.0], 0.5, 0.3, 10.0, false).is_ok());
    }
}
