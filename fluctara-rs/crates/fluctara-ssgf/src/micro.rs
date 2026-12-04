// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — SSGF Micro-Cycle Engine

//! Seeded phase evolution in uncalibrated model time.
//! Euler–Maruyama stepping: the noise increment scales as sqrt(dt_micro); observables are
//! simulation proxies.

use fluctara_physics::SimpleRng;

/// Fixed-count seeded phase engine with copied baseline coupling and scratch.
///
/// Supports arbitrary oscillator counts `n` using preallocated trigonometric
/// scratch buffers. It reads no clock, signal source or device; all rates are
/// model inputs.
pub struct MicroCycleEngine {
    n: usize,
    omega: Vec<f64>,
    k: Vec<f64>, // n×n baseline coupling, row-major
    dt_micro: f64,
    sigma_g: f64,
    noise_amp: f64,
    field_pressure: f64,
    pgbo_weight: f64,
    // Scratch arrays
    dtheta: Vec<f64>,
    noise: Vec<f64>,
    s_j: Vec<f64>,
    c_j: Vec<f64>,
    rng: SimpleRng,
}

/// Validated scalar parameters for [`MicroCycleEngine::try_new`].
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct MicroCycleParams {
    /// Oscillator count (`>= 1`).
    pub n: usize,
    /// Micro-step size in model-time units (finite, `>= 0`).
    pub dt_micro: f64,
    /// Global coupling scale `sigma_g` (finite).
    pub sigma_g: f64,
    /// Stochastic noise amplitude (finite).
    pub noise_amp: f64,
    /// External field pressure coefficient (finite).
    pub field_pressure: f64,
    /// PGBO geometry feedback weight (finite).
    pub pgbo_weight: f64,
    /// Deterministic RNG seed.
    pub seed: u64,
}

impl MicroCycleEngine {
    /// Construct a validated micro-cycle engine for `n >= 1` oscillators.
    ///
    /// Rejects `n == 0`, mismatched `omega`/`k` lengths, negative or non-finite
    /// `dt_micro`, or non-finite parameters.
    pub fn try_new(omega: &[f64], k: &[f64], params: MicroCycleParams) -> Result<Self, String> {
        let n = params.n;
        if n == 0 {
            return Err("micro-cycle oscillator count n must be >= 1".to_string());
        }
        let n_sq = n
            .checked_mul(n)
            .ok_or_else(|| format!("oscillator count {n} overflows n*n coupling matrix"))?;
        if omega.len() != n {
            return Err(format!("omega length {} != n={n}", omega.len()));
        }
        if k.len() != n_sq {
            return Err(format!("k length {} != n*n={n_sq}", k.len()));
        }
        if omega.iter().any(|v| !v.is_finite()) || k.iter().any(|v| !v.is_finite()) {
            return Err("omega and k entries must be finite".to_string());
        }
        if !params.dt_micro.is_finite() || params.dt_micro < 0.0 {
            return Err(format!(
                "dt_micro must be finite and non-negative, got {}",
                params.dt_micro
            ));
        }
        if !params.sigma_g.is_finite()
            || !params.noise_amp.is_finite()
            || !params.field_pressure.is_finite()
            || !params.pgbo_weight.is_finite()
        {
            return Err("micro-cycle scalar parameters must be finite".to_string());
        }
        Ok(Self::new(
            n,
            omega,
            k,
            params.dt_micro,
            params.sigma_g,
            params.noise_amp,
            params.field_pressure,
            params.pgbo_weight,
            params.seed,
        ))
    }

    /// Copy omega (at least n entries) and row-major k (at least n*n entries).
    ///
    /// Supports arbitrary `n >= 0`. Use finite phases/rates/weights and finite
    /// nonnegative `dt_micro` in model-time units. The seed defines internal RNG state.
    #[allow(clippy::too_many_arguments)]
    pub fn new(
        n: usize,
        omega: &[f64],
        k: &[f64],
        dt_micro: f64,
        sigma_g: f64,
        noise_amp: f64,
        field_pressure: f64,
        pgbo_weight: f64,
        seed: u64,
    ) -> Self {
        Self {
            n,
            omega: omega.to_vec(),
            k: k.to_vec(),
            dt_micro,
            sigma_g,
            noise_amp,
            field_pressure,
            pgbo_weight,
            dtheta: vec![0.0; n],
            noise: vec![0.0; n],
            s_j: vec![0.0; n],
            c_j: vec![0.0; n],
            rng: SimpleRng::new(seed),
        }
    }

    /// Advance the first `n` phases in place using stored model `dt_micro`.
    ///
    /// Safe for any `n >= 0` (including `n > 16`). If `n == 0` or input slices
    /// are shorter than required, the call returns without panicking. Negative or
    /// non-finite `dt_micro` is clamped to `0.0` so `sqrt(dt_micro)` never emits `NaN`.
    ///
    /// Euler–Maruyama: the deterministic derivative is multiplied by `dt_micro` and
    /// the noise increment `noise_amp * sqrt(dt_micro) * N(0, 1)` is added separately,
    /// so the phase diffuses with variance `noise_amp²·dt` per step.
    /// RNG advances even with zero noise; output wraps to `[0, 2*pi)`.
    #[allow(clippy::needless_range_loop)]
    pub fn step(&mut self, theta: &mut [f64], w: &[f64], h_munu: Option<&[f64]>) {
        let n = self.n;
        let Some(n_sq) = n.checked_mul(n) else {
            return;
        };
        if n == 0
            || theta.len() < n
            || w.len() < n_sq
            || self.omega.len() < n
            || self.k.len() < n_sq
        {
            return;
        }
        let h_slice = h_munu.filter(|h| h.len() >= n_sq);
        let dt = if self.dt_micro.is_finite() && self.dt_micro > 0.0 {
            self.dt_micro
        } else {
            0.0
        };
        let sqrt_dt = dt.sqrt();
        let tau = std::f64::consts::TAU;

        for j in 0..n {
            let th = if theta[j].is_finite() { theta[j] } else { 0.0 };
            self.s_j[j] = th.sin();
            self.c_j[j] = th.cos();
        }

        for i in 0..n {
            let si = self.s_j[i];
            let ci = self.c_j[i];

            let mut sum_sk = 0.0;
            let mut sum_ck = 0.0;
            let mut sum_sw = 0.0;
            let mut sum_cw = 0.0;
            let mut sum_sh = 0.0;
            let mut sum_ch = 0.0;

            for j in 0..n {
                let sj = self.s_j[j];
                let cj = self.c_j[j];

                let kj = self.k[i * n + j];
                sum_sk += kj * sj;
                sum_ck += kj * cj;

                let wj = w[i * n + j];
                sum_sw += wj * sj;
                sum_cw += wj * cj;

                if let Some(h) = h_slice {
                    let hj = h[i * n + j];
                    sum_sh += hj * sj;
                    sum_ch += hj * cj;
                }
            }

            let coupling_k = ci * sum_sk - si * sum_ck;
            let coupling_w = ci * sum_sw - si * sum_cw;
            let coupling_h = if h_slice.is_some() {
                ci * sum_sh - si * sum_ch
            } else {
                0.0
            };

            self.dtheta[i] = self.omega[i]
                + coupling_k
                + self.sigma_g * coupling_w
                + self.pgbo_weight * coupling_h
                + self.field_pressure * ci;
            self.noise[i] = self.noise_amp * sqrt_dt * self.rng.next_normal();
        }

        for i in 0..n {
            let next = theta[i] + self.dtheta[i] * dt + self.noise[i];
            if next.is_finite() {
                theta[i] = next.rem_euclid(tau);
            }
        }
    }

    /// Repeat step n_micro times, retaining RNG state and modifying theta.
    ///
    /// Zero iterations are a no-op. Shapes/units/panics are those of step.
    pub fn run_microcycle(
        &mut self,
        theta: &mut [f64],
        w: &[f64],
        n_micro: usize,
        h_munu: Option<&[f64]>,
    ) {
        for _ in 0..n_micro {
            self.step(theta, w, h_munu);
        }
    }

    /// Return |mean(exp(i*theta))|, clamped to `[0,1]` for finite phase input.
    ///
    /// Uses the entire supplied slice, independently of configured n; empty
    /// returns 0. This is a dimensionless model observable, with no EEG measurement.
    pub fn compute_order_parameter(&self, theta: &[f64]) -> f64 {
        let mut sum_sin = 0.0;
        let mut sum_cos = 0.0;
        let mut count = 0usize;
        for &th in theta {
            if th.is_finite() {
                sum_sin += th.sin();
                sum_cos += th.cos();
                count += 1;
            }
        }
        if count == 0 {
            return 0.0;
        }
        let nf = count as f64;
        let r = (sum_sin / nf).hypot(sum_cos / nf);
        r.clamp(0.0, 1.0)
    }

    /// Return the instantaneous proxy abs(cos(`theta[i]`-`theta[j]`)).
    ///
    /// Inputs are radians; missing either index returns 0. Antiphase also returns 1.
    /// This is not a windowed temporal phase-locking estimate.
    ///
    /// # Examples
    ///
    /// ```
    /// use fluctara_ssgf::MicroCycleEngine;
    /// let mut micro = MicroCycleEngine::new(2, &[1.,1.], &[0.;4],
    ///     0.001, 0., 0., 0., 0., 42);
    /// let mut theta = [0., std::f64::consts::PI];
    /// assert_eq!(micro.compute_plv(&theta, 0, 1), 1.);
    /// assert_eq!(micro.compute_plv(&theta, 0, 2), 0.);
    /// micro.run_microcycle(&mut theta, &[0.;4], 2, None);
    /// assert!((theta[0] - 0.002).abs() < 1e-12);
    /// ```
    pub fn compute_plv(&self, theta: &[f64], i: usize, j: usize) -> f64 {
        if i >= theta.len() || j >= theta.len() {
            return 0.0;
        }
        (theta[i] - theta[j]).cos().abs()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn make_engine(n: usize) -> MicroCycleEngine {
        let omega = vec![1.0; n];
        let k = vec![0.5; n * n]; // uniform coupling
        MicroCycleEngine::new(n, &omega, &k, 0.001, 0.1, 0.0, 0.0, 0.0, 42)
    }

    /// Wrapped one-step phase increment in (-π, π].
    fn increment(before: f64, after: f64) -> f64 {
        let tau = std::f64::consts::TAU;
        let d = (after - before).rem_euclid(tau);
        if d > std::f64::consts::PI { d - tau } else { d }
    }

    fn noise_variance(dt: f64) -> f64 {
        // No drift: omega, coupling and field pressure are zero; noise_amp is 1.
        let mut engine =
            MicroCycleEngine::new(16, &[0.0; 16], &[0.0; 256], dt, 0.0, 1.0, 0.0, 0.0, 7);
        let mut theta = [1.0; 16];
        let w = [0.0; 256];
        let mut increments = Vec::new();
        for _ in 0..2_000 {
            let before = theta;
            engine.step(&mut theta, &w, None);
            increments.extend(before.iter().zip(&theta).map(|(&b, &a)| increment(b, a)));
        }
        increments.iter().map(|d| d * d).sum::<f64>() / increments.len() as f64
    }

    #[test]
    fn test_noise_increment_variance_is_proportional_to_dt() {
        // Euler–Maruyama with unit amplitude: Var(dθ) = dt. The noise used to sit
        // inside the derivative, giving dt³ (1e-6 instead of 0.01 at dt = 0.01).
        for dt in [0.01, 0.001] {
            let variance = noise_variance(dt);
            assert!(
                (variance / dt - 1.0).abs() < 0.05,
                "dt={dt}: variance {variance}"
            );
        }
    }

    #[test]
    fn test_step_phases_bounded() {
        let n = 4;
        let mut engine = make_engine(n);
        let mut theta = vec![0.0, 1.0, 2.0, 3.0];
        let w = vec![0.0; n * n];
        engine.run_microcycle(&mut theta, &w, 100, None);
        let tau = std::f64::consts::TAU;
        assert!(theta.iter().all(|&v| v >= 0.0 && v < tau));
    }

    #[test]
    fn test_order_parameter_sync() {
        let engine = make_engine(4);
        let theta = vec![0.5; 4]; // all equal
        let r = engine.compute_order_parameter(&theta);
        assert!((r - 1.0).abs() < 1e-9);
    }

    #[test]
    fn test_order_parameter_desync() {
        let engine = make_engine(4);
        // Evenly spaced → R ≈ 0
        let tau = std::f64::consts::TAU;
        let theta: Vec<f64> = (0..4).map(|i| i as f64 * tau / 4.0).collect();
        let r = engine.compute_order_parameter(&theta);
        assert!(r < 0.1, "R={r} should be near 0 for uniform phases");
    }

    #[test]
    fn test_plv_same_phase() {
        let engine = make_engine(4);
        let theta = vec![1.0, 1.0, 2.0, 3.0];
        let plv = engine.compute_plv(&theta, 0, 1);
        assert!((plv - 1.0).abs() < 1e-12);
    }

    #[test]
    fn test_geometry_feedback_nonzero() {
        let n = 4;
        let mut engine = MicroCycleEngine::new(
            n, &[1.0; 4], &[0.0; 16], // no baseline coupling
            0.001, 1.0, // strong geometry feedback
            0.0, 0.0, 0.0, 42,
        );
        let mut theta = vec![0.0, 1.0, 2.0, 3.0];
        // W with non-zero off-diagonal
        let mut w = vec![0.0; n * n];
        w[1] = 1.0;
        w[n] = 1.0;
        let theta_before = theta.clone();
        engine.run_microcycle(&mut theta, &w, 10, None);
        // Phases should have changed due to geometry coupling
        let moved = theta
            .iter()
            .zip(theta_before.iter())
            .any(|(a, b)| (a - b).abs() > 1e-6);
        assert!(moved, "Geometry feedback should affect phases");
    }

    #[test]
    fn test_micro_supports_more_than_16_oscillators_and_guards_edges() {
        let n = 24;
        let omega = vec![1.0; n];
        let k = vec![0.1; n * n];
        let mut engine = MicroCycleEngine::try_new(
            &omega,
            &k,
            MicroCycleParams {
                n,
                dt_micro: 0.001,
                sigma_g: 0.1,
                noise_amp: 0.01,
                field_pressure: 0.05,
                pgbo_weight: 0.0,
                seed: 42,
            },
        )
        .expect("n=24 should be valid");
        let mut theta: Vec<f64> = (0..n).map(|i| i as f64 * 0.2).collect();
        let w = vec![0.05; n * n];
        engine.run_microcycle(&mut theta, &w, 5, None);
        assert!(
            theta
                .iter()
                .all(|&v| v.is_finite() && (0.0..std::f64::consts::TAU).contains(&v))
        );

        // Negative dt_micro must not produce NaN via sqrt().
        let mut neg_dt =
            MicroCycleEngine::new(2, &[1.0; 2], &[0.0; 4], -0.01, 0.0, 1.0, 0.0, 0.0, 7);
        let mut th2 = [0.5, 1.5];
        neg_dt.step(&mut th2, &[0.0; 4], None);
        assert!(th2.iter().all(|v| v.is_finite()));

        assert!(
            MicroCycleEngine::try_new(
                &[],
                &[],
                MicroCycleParams {
                    n: 0,
                    dt_micro: 0.001,
                    sigma_g: 0.0,
                    noise_amp: 0.0,
                    field_pressure: 0.0,
                    pgbo_weight: 0.0,
                    seed: 1,
                },
            )
            .is_err()
        );
        assert!(
            MicroCycleEngine::try_new(
                &[1.0; 2],
                &[0.0; 4],
                MicroCycleParams {
                    n: 2,
                    dt_micro: -0.001,
                    sigma_g: 0.0,
                    noise_amp: 0.0,
                    field_pressure: 0.0,
                    pgbo_weight: 0.0,
                    seed: 1,
                },
            )
            .is_err()
        );
    }
}
