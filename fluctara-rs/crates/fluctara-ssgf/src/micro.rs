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
/// Supports at most 16 oscillators because trigonometric scratch is fixed-size.
/// It reads no clock, signal source or device; all rates are model inputs.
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
    rng: SimpleRng,
}

impl MicroCycleEngine {
    /// Copy omega (at least n entries) and row-major k (at least n*n entries).
    ///
    /// Use n<=16, finite phases/rates/weights and finite nonnegative dt_micro in
    /// model-time units. sigma_g scales decoded coupling, pgbo_weight scales H,
    /// field_pressure multiplies cos(theta), noise_amp scales the seeded normal
    /// term. Parameters and shapes are not checked; invalid slices/counts may
    /// panic in step. The seed defines internal RNG state.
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
            rng: SimpleRng::new(seed),
        }
    }

    /// Advance the first n phases in place using stored model dt_micro.
    ///
    /// Require theta.len()>=n, w.len()>=n*n and optional H.len()>=n*n; short
    /// slices or n>16 may panic. Caller supplies finite rates/phases/couplings
    /// and nonnegative finite dt. Baseline, sigma_g*W and pgbo_weight*H couple
    /// through phase differences, with field_pressure*cos(theta) and noise.
    ///
    /// Euler–Maruyama: the deterministic derivative is multiplied by dt_micro and
    /// the noise increment noise_amp*sqrt(dt_micro)*N(0,1) is added separately, so
    /// the phase diffuses with variance noise_amp²·dt per step. (Earlier versions
    /// put the noise inside the derivative, an increment of order dt_micro^(3/2).)
    /// RNG advances even with zero noise; output wraps to `[0,2*pi)`.
    #[allow(clippy::needless_range_loop)]
    pub fn step(&mut self, theta: &mut [f64], w: &[f64], h_munu: Option<&[f64]>) {
        let n = self.n;
        let sqrt_dt = self.dt_micro.sqrt();
        let tau = std::f64::consts::TAU;

        let mut s_j = [0.0; 16];
        let mut c_j = [0.0; 16];
        for j in 0..n {
            s_j[j] = theta[j].sin();
            c_j[j] = theta[j].cos();
        }

        for i in 0..n {
            let si = s_j[i];
            let ci = c_j[i];

            let mut sum_sk = 0.0;
            let mut sum_ck = 0.0;
            let mut sum_sw = 0.0;
            let mut sum_cw = 0.0;
            let mut sum_sh = 0.0;
            let mut sum_ch = 0.0;

            for j in 0..n {
                let sj = s_j[j];
                let cj = c_j[j];

                let kj = self.k[i * n + j];
                sum_sk += kj * sj;
                sum_ck += kj * cj;

                let wj = w[i * n + j];
                sum_sw += wj * sj;
                sum_cw += wj * cj;

                if let Some(h) = h_munu {
                    let hj = h[i * n + j];
                    sum_sh += hj * sj;
                    sum_ch += hj * cj;
                }
            }

            let coupling_k = ci * sum_sk - si * sum_ck;
            let coupling_w = ci * sum_sw - si * sum_cw;
            let coupling_h = if h_munu.is_some() {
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
            theta[i] += self.dtheta[i] * self.dt_micro + self.noise[i];
            theta[i] = theta[i].rem_euclid(tau);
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
        let n = theta.len() as f64;
        if n < 1.0 {
            return 0.0;
        }
        let (sum_sin, sum_cos) = theta
            .iter()
            .fold((0.0, 0.0), |(s, c), &th| (s + th.sin(), c + th.cos()));
        let r = ((sum_sin / n).powi(2) + (sum_cos / n).powi(2)).sqrt();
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
}
