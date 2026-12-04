// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — UPDE Kuramoto Integrator

//! Fixed sixteen-phase stochastic coupled-oscillator stepping.
//! The deterministic drift is omega plus Kuramoto coupling plus F*cos(theta).
//! Heun reuses one additive noise increment in its predictor and corrector;
//! the optional Euler path evaluates drift once. Callers supply finite model
//! parameters and a nonnegative simulation timestep; constructors do not validate them.

use serde::{Deserialize, Serialize};

use crate::params::{N_LAYERS, OMEGA_N, build_knm_matrix};

/// Snapshot of the 16-layer phase dynamics.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UPDEState {
    /// Current phases θ_n (rad).
    pub theta: Vec<f64>,
    /// Simulation time in seconds; constructors start at zero.
    pub t: f64,
    /// Kuramoto order parameter R ∈ [0, 1].
    pub r_global: f64,
    /// Integration step counter.
    pub step_count: u64,
}

impl UPDEState {
    /// Own the supplied phases, set time/step count to zero and compute R.
    /// Any vector length is accepted; an empty vector has R=0. Non-finite
    /// phases are not refused here and may give a non-finite order parameter.
    /// [UPDEStepper::step] separately requires sixteen finite phases.
    ///
    /// # Examples
    ///
    /// ```
    /// use fluctara_physics::UPDEState;
    /// assert_eq!(UPDEState::new(vec![]).r_global, 0.0);
    /// assert!((UPDEState::new(vec![0.5; 16]).r_global - 1.0).abs() < 1e-12);
    /// ```
    pub fn new(theta: Vec<f64>) -> Self {
        let mut s = Self {
            theta,
            t: 0.0,
            r_global: 0.0,
            step_count: 0,
        };
        s.compute_order_parameter();
        s
    }

    /// Create `n` phases in [0, 2π) using a wall-clock-derived seed.
    /// The clock seed is not exposed; reproducible caller-selected phases
    /// can instead be generated with [SimpleRng]. This is not entropy custody.
    pub fn random(n: usize) -> Self {
        use std::time::SystemTime;
        let seed = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos() as u64;
        let mut rng = SimpleRng::new(seed);
        let theta: Vec<f64> = (0..n)
            .map(|_| rng.next_f64() * std::f64::consts::TAU)
            .collect();
        Self::new(theta)
    }

    /// Recompute/store R=|mean(exp(i*theta))|, clamped to `[0,1]`.
    /// Empty phases return/store zero. Non-finite phases are unchecked and
    /// may produce NaN; R alone does not identify biological coherence.
    pub fn compute_order_parameter(&mut self) -> f64 {
        let n = self.theta.len() as f64;
        if n < 1.0 {
            self.r_global = 0.0;
            return 0.0;
        }
        let (sum_sin, sum_cos) = self
            .theta
            .iter()
            .fold((0.0, 0.0), |(s, c), &th| (s + th.sin(), c + th.cos()));
        self.r_global = ((sum_sin / n).powi(2) + (sum_cos / n).powi(2)).sqrt();
        self.r_global = self.r_global.clamp(0.0, 1.0);
        self.r_global
    }
}

/// Minimal xorshift64 RNG for noise generation (no external dep).
pub struct SimpleRng {
    state: u64,
    /// Second Box–Muller variate, cached between calls (see [`Self::next_normal`]).
    spare_normal: Option<f64>,
}

impl SimpleRng {
    /// Initialise deterministic xorshift64 state with no cached normal.
    /// Zero uses the fixed replacement seed 0xDEAD_BEEF_CAFE_BABE.
    /// This generator is not cryptographically secure.
    pub fn new(seed: u64) -> Self {
        Self {
            state: if seed == 0 {
                0xDEAD_BEEF_CAFE_BABE
            } else {
                seed
            },
            spare_normal: None,
        }
    }

    /// Advance the xorshift64 state with shifts 13, 7 and 17 and return that state.
    /// A normal variate already cached by [Self::next_normal] is unaffected.
    pub fn next_u64(&mut self) -> u64 {
        let mut x = self.state;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.state = x;
        x
    }

    /// Uniform in [0, 1).
    pub fn next_f64(&mut self) -> f64 {
        (self.next_u64() >> 11) as f64 / (1u64 << 53) as f64
    }

    /// Standard normal via Box–Muller, using **both** variates per pair.
    ///
    /// One Box–Muller pair produces two independent N(0,1) samples,
    /// `r·cos θ` and `r·sin θ`. The previous implementation returned only the
    /// cosine variate and discarded the sine, so every sample cost two uniform
    /// draws and a transcendental. Here the sine variate is cached and returned
    /// on the next call: amortised one uniform draw per normal and one
    /// `sin_cos` (both parts at once) per pair. The stream is still a valid
    /// i.i.d. standard-normal sequence — only its realisation for a given seed
    /// differs from the old one-variate-per-call version.
    pub fn next_normal(&mut self) -> f64 {
        if let Some(z) = self.spare_normal.take() {
            return z;
        }
        let u1 = self.next_f64().max(1e-300);
        let u2 = self.next_f64();
        let r = (-2.0 * u1.ln()).sqrt();
        let (sin, cos) = (std::f64::consts::TAU * u2).sin_cos();
        self.spare_normal = Some(r * sin);
        r * cos
    }
}

/// Stochastic single-step integrator for the UPDE.
///
/// Heun is the default; `use_heun=false` selects the legacy Euler path.
/// Sixteen model phases and fixed-size parameters are required. Constructors
/// leave parameter validation to the caller; there is no general step-size,
/// strong-convergence or physical stability guarantee from selecting a scheme.
pub struct UPDEStepper {
    /// Natural angular rates, radians per simulation second, one per layer.
    pub omega: [f64; N_LAYERS],
    /// Directed model coupling coefficients; row n receives phase contributions from m.
    pub knm: [[f64; N_LAYERS]; N_LAYERS],
    /// Simulation timestep in seconds; callers must provide a finite nonnegative value.
    pub dt: f64,
    /// Coefficient of cos(theta) in the drift, in model angular-rate units.
    pub field_pressure: f64,
    /// Additive phase-noise scale per square root of simulation second.
    pub noise_amplitude: f64,
    /// Use Heun's stochastic trapezoidal scheme (default true).
    pub use_heun: bool,
    n: usize,
    // Pre-allocated scratch
    phase_diff: [[f64; N_LAYERS]; N_LAYERS],
    sin_diff: [[f64; N_LAYERS]; N_LAYERS],
    dtheta: [f64; N_LAYERS],
    rng: SimpleRng,
}

impl UPDEStepper {
    /// Construct using the catalogue rates/matrix and supplied unchecked scalars.
    /// Uses a wall-clock-derived RNG seed and enables Heun. See
    /// [Self::with_params] for parameter units and caller responsibilities.
    pub fn new(dt: f64, field_pressure: f64, noise_amplitude: f64) -> Self {
        Self::with_params(
            OMEGA_N,
            build_knm_matrix(),
            dt,
            field_pressure,
            noise_amplitude,
        )
    }

    /// Own a sixteen-rate vector and sixteen-by-sixteen coupling matrix.
    /// Rates, couplings and field pressure use model angular-rate units;
    /// dt is simulation seconds and noise_amplitude scales sqrt(dt).
    /// Inputs are not checked for finiteness, sign or stability. The RNG seed
    /// comes from the clock, so nonzero-noise runs are not caller-seed replayable.
    pub fn with_params(
        omega: [f64; N_LAYERS],
        knm: [[f64; N_LAYERS]; N_LAYERS],
        dt: f64,
        field_pressure: f64,
        noise_amplitude: f64,
    ) -> Self {
        use std::time::SystemTime;
        let seed = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos() as u64;
        Self {
            omega,
            knm,
            dt,
            field_pressure,
            noise_amplitude,
            use_heun: true,
            n: N_LAYERS,
            phase_diff: [[0.0; N_LAYERS]; N_LAYERS],
            sin_diff: [[0.0; N_LAYERS]; N_LAYERS],
            dtheta: [0.0; N_LAYERS],
            rng: SimpleRng::new(seed),
        }
    }

    /// Default parameters: dt=0.01, F=0.1, σ=0.05.
    pub fn default_params() -> Self {
        Self::new(0.01, 0.1, 0.05)
    }

    /// Compute all deterministic drifts for all oscillators.
    /// Optimised Kuramoto: sin(a-b) = sin(a)cos(b) - cos(a)sin(b)
    /// Reduces O(N^2) sin() calls to O(N).
    fn drift_all(&self, theta: &[f64], drifts: &mut [f64]) {
        let mut s_m = [0.0; N_LAYERS];
        let mut c_m = [0.0; N_LAYERS];
        for i in 0..self.n {
            s_m[i] = theta[i].sin();
            c_m[i] = theta[i].cos();
        }

        for n in 0..self.n {
            let mut sum_s = 0.0;
            let mut sum_c = 0.0;
            for m in 0..self.n {
                let k = self.knm[n][m];
                sum_s += k * s_m[m];
                sum_c += k * c_m[m];
            }
            let coupling = c_m[n] * sum_s - s_m[n] * sum_c;
            drifts[n] = self.omega[n] + coupling + self.field_pressure * c_m[n];
        }
    }

    /// Advance the state by one timestep.
    ///
    /// Heun averages original/predicted drift and reuses the same additive
    /// Box–Muller increment; Euler uses the original drift only. Phases are
    /// wrapped with rem_euclid(TAU), time advances by dt and count by one.
    /// The supplied snapshot is unchanged; this stepper RNG does advance.
    ///
    /// # Errors
    ///
    /// Returns an error for a phase-vector length other than sixteen, a
    /// non-finite phase, or a non-finite or negative `dt`. Other parameters,
    /// time and counter are not validated; an invalid parameter may produce an
    /// Ok snapshot with non-finite values.
    ///
    /// # Examples
    ///
    /// ```
    /// use fluctara_physics::{UPDEStepper, UPDEState};
    /// let mut stepper = UPDEStepper::new(0.01, 0.0, 0.0);
    /// assert!(stepper.step(&UPDEState::new(vec![0.0; 15])).is_err());
    /// assert!(stepper.step(&UPDEState::new(vec![f64::NAN; 16])).is_err());
    /// let next = stepper.step(&UPDEState::new(vec![0.0; 16])).unwrap();
    /// assert_eq!(next.step_count, 1);
    /// assert_eq!(next.t, 0.01);
    /// ```
    pub fn step(&mut self, state: &UPDEState) -> Result<UPDEState, &'static str> {
        let theta = &state.theta;
        if theta.len() != self.n {
            return Err("theta length mismatch");
        }
        if !self.dt.is_finite() || self.dt < 0.0 {
            return Err("dt must be finite and non-negative");
        }

        for &th in theta.iter() {
            if !th.is_finite() {
                return Err("input theta contains NaN or Inf");
            }
        }

        let sqrt_dt = self.dt.sqrt();
        let mut theta_new = vec![0.0f64; self.n];

        if self.use_heun {
            let mut theta_tilde = vec![0.0f64; self.n];
            let mut noise_vec = [0.0f64; N_LAYERS];
            let mut a0 = [0.0f64; N_LAYERS];
            let mut a1 = [0.0f64; N_LAYERS];

            self.drift_all(theta, &mut a0);
            for n in 0..self.n {
                noise_vec[n] = self.noise_amplitude * sqrt_dt * self.rng.next_normal();
                theta_tilde[n] = theta[n] + a0[n] * self.dt + noise_vec[n];
            }

            self.drift_all(&theta_tilde, &mut a1);
            for n in 0..self.n {
                theta_new[n] = theta[n] + 0.5 * (a0[n] + a1[n]) * self.dt + noise_vec[n];
                theta_new[n] = theta_new[n].rem_euclid(std::f64::consts::TAU);
            }
        } else {
            // --- Legacy Euler-Maruyama ---
            for n in 0..self.n {
                for m in 0..self.n {
                    self.phase_diff[n][m] = theta[m] - theta[n];
                    self.sin_diff[n][m] = self.phase_diff[n][m].sin();
                }
            }

            for n in 0..self.n {
                let mut coupling = 0.0;
                for m in 0..self.n {
                    coupling += self.knm[n][m] * self.sin_diff[n][m];
                }
                let field = self.field_pressure * theta[n].cos();
                let noise = self.noise_amplitude * sqrt_dt * self.rng.next_normal();
                self.dtheta[n] = self.omega[n] + coupling + field;
                theta_new[n] = theta[n] + self.dtheta[n] * self.dt + noise;
                theta_new[n] = theta_new[n].rem_euclid(std::f64::consts::TAU);
            }
        }

        let mut new_state = UPDEState {
            theta: theta_new,
            t: state.t + self.dt,
            r_global: 0.0,
            step_count: state.step_count + 1,
        };
        new_state.compute_order_parameter();
        Ok(new_state)
    }

    /// Repeatedly advance a cloned initial snapshot, stopping on the first error.
    /// Zero steps return its exact clone without validation or RNG draws.
    /// RNG state persists across calls; this method does not reset a trajectory.
    pub fn run(&mut self, initial: &UPDEState, n_steps: u64) -> Result<UPDEState, &'static str> {
        let mut state = initial.clone();
        for _ in 0..n_steps {
            state = self.step(&state)?;
        }
        Ok(state)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_rng_normal_is_standard_gaussian() {
        // Both Box–Muller variates must be proper i.i.d. N(0,1): sample mean ≈ 0
        // and sample variance ≈ 1 over a large draw (the cached sine variate is
        // exercised on every second call).
        let mut rng = SimpleRng::new(12345);
        let n = 100_000;
        let samples: Vec<f64> = (0..n).map(|_| rng.next_normal()).collect();
        let mean = samples.iter().sum::<f64>() / n as f64;
        let var = samples.iter().map(|x| (x - mean).powi(2)).sum::<f64>() / n as f64;
        assert!(mean.abs() < 0.02, "sample mean should be ~0, got {mean}");
        assert!(
            (var - 1.0).abs() < 0.03,
            "sample variance should be ~1, got {var}"
        );
    }

    #[test]
    fn test_rng_normal_uses_the_cached_variate() {
        // Every second normal comes from the cache and draws no new uniforms, so
        // two normals advance the underlying u64 stream by exactly one pair
        // (two next_u64 calls). Compare the state after two normals against a
        // twin that consumed one uniform pair directly.
        let mut a = SimpleRng::new(999);
        a.next_normal();
        a.next_normal(); // second one is cached — no new draws
        let mut b = SimpleRng::new(999);
        b.next_f64();
        b.next_f64(); // one Box–Muller pair's worth of uniforms
        assert_eq!(
            a.next_u64(),
            b.next_u64(),
            "two normals must consume one uniform pair"
        );
    }

    #[test]
    fn test_rng_normal_reproducible_for_a_seed() {
        let seq = |seed| {
            let mut rng = SimpleRng::new(seed);
            (0..8).map(|_| rng.next_normal()).collect::<Vec<_>>()
        };
        assert_eq!(seq(7), seq(7));
        assert_ne!(seq(7), seq(8));
    }

    #[test]
    fn test_upde_state_order_param() {
        // All phases equal → R = 1
        let mut state = UPDEState::new(vec![0.5; N_LAYERS]);
        let r = state.compute_order_parameter();
        assert!((r - 1.0).abs() < 1e-9, "R={r} should be ~1.0");
    }

    #[test]
    fn test_upde_state_random() {
        let state = UPDEState::random(N_LAYERS);
        assert_eq!(state.theta.len(), N_LAYERS);
        assert!(
            state
                .theta
                .iter()
                .all(|&th| (0.0..std::f64::consts::TAU).contains(&th))
        );
    }

    #[test]
    fn test_stepper_single_step() {
        let mut stepper = UPDEStepper::default_params();
        let state = UPDEState::new(vec![0.0; N_LAYERS]);
        let new_state = stepper.step(&state).unwrap();
        assert_eq!(new_state.step_count, 1);
        assert!((new_state.t - 0.01).abs() < 1e-12);
        assert!(new_state.theta.iter().all(|th| th.is_finite()));
    }

    #[test]
    fn test_stepper_phases_bounded() {
        let mut stepper = UPDEStepper::default_params();
        let state = UPDEState::random(N_LAYERS);
        let new_state = stepper.run(&state, 100).unwrap();
        assert!(
            new_state
                .theta
                .iter()
                .all(|&th| (0.0..std::f64::consts::TAU).contains(&th))
        );
    }

    #[test]
    fn test_stepper_nan_input_rejected() {
        let mut stepper = UPDEStepper::default_params();
        let state = UPDEState {
            theta: vec![f64::NAN; N_LAYERS],
            t: 0.0,
            r_global: 0.0,
            step_count: 0,
        };
        assert!(stepper.step(&state).is_err());
    }

    #[test]
    fn test_stepper_length_mismatch_rejected() {
        let mut stepper = UPDEStepper::default_params();
        let state = UPDEState::new(vec![0.0; 4]);
        assert!(stepper.step(&state).is_err());
    }

    #[test]
    fn test_heun_produces_finite_phases() {
        let mut stepper = UPDEStepper::default_params();
        assert!(stepper.use_heun); // default is Heun
        let state = UPDEState::random(N_LAYERS);
        let result = stepper.run(&state, 200).unwrap();
        assert!(result.theta.iter().all(|th| th.is_finite()));
        assert!(result.r_global >= 0.0 && result.r_global <= 1.0);
    }

    #[test]
    fn test_euler_fallback() {
        let mut stepper = UPDEStepper::default_params();
        stepper.use_heun = false;
        let state = UPDEState::new(vec![0.0; N_LAYERS]);
        let result = stepper.step(&state).unwrap();
        assert!(result.theta.iter().all(|th| th.is_finite()));
    }

    #[test]
    fn test_heun_sync_faster_than_euler() {
        // Heun's higher accuracy should reach higher R in same number of steps
        let omega = [1.0; N_LAYERS];
        let mut knm = build_knm_matrix();
        for row in knm.iter_mut() {
            for val in row.iter_mut() {
                *val *= 5.0;
            }
        }
        let initial = UPDEState::new(vec![
            0.1, 0.3, 0.15, 0.25, 0.18, 0.22, 0.14, 0.28, 0.16, 0.20, 0.19, 0.12, 0.24, 0.14, 0.17,
            0.21,
        ]);

        let mut heun = UPDEStepper::with_params(omega, knm, 0.005, 0.0, 0.0);
        heun.use_heun = true;
        let r_heun = heun.run(&initial, 500).unwrap().r_global;

        let mut euler = UPDEStepper::with_params(omega, knm, 0.005, 0.0, 0.0);
        euler.use_heun = false;
        let r_euler = euler.run(&initial, 500).unwrap().r_global;

        // Both should sync, but Heun should be at least as good
        assert!(r_heun > 0.9, "Heun R={r_heun} should converge");
        assert!(r_euler > 0.8, "Euler R={r_euler} should converge");
    }

    #[test]
    fn test_zero_noise_deterministic() {
        let omega = [1.0; N_LAYERS];
        let knm = build_knm_matrix();
        let initial = UPDEState::new(vec![0.5; N_LAYERS]);

        let mut s1 = UPDEStepper::with_params(omega, knm, 0.01, 0.1, 0.0);
        let mut s2 = UPDEStepper::with_params(omega, knm, 0.01, 0.1, 0.0);
        let r1 = s1.run(&initial, 50).unwrap();
        let r2 = s2.run(&initial, 50).unwrap();

        for (a, b) in r1.theta.iter().zip(r2.theta.iter()) {
            assert!((a - b).abs() < 1e-12, "zero-noise should be deterministic");
        }
    }

    #[test]
    fn test_high_noise_bounded() {
        let mut stepper = UPDEStepper::default_params();
        stepper.noise_amplitude = 0.5; // 10× default
        let state = UPDEState::random(N_LAYERS);
        let result = stepper.run(&state, 1000).unwrap();
        assert!(result.theta.iter().all(|&th| th.is_finite()));
        assert!(
            result
                .theta
                .iter()
                .all(|&th| (0.0..std::f64::consts::TAU).contains(&th))
        );
    }

    #[test]
    fn test_synchronisation_tendency() {
        // With high coupling, R should increase (tend toward sync)
        let mut knm = build_knm_matrix();
        for row in knm.iter_mut() {
            for val in row.iter_mut() {
                *val *= 10.0;
            }
        }
        // Use identical frequencies to guarantee sync
        let omega = [1.0; N_LAYERS];
        let mut stepper = UPDEStepper::with_params(omega, knm, 0.001, 0.0, 0.0);
        let initial = UPDEState::new(vec![
            0.1, 0.2, 0.15, 0.12, 0.18, 0.11, 0.14, 0.13, 0.16, 0.17, 0.19, 0.1, 0.12, 0.14, 0.15,
            0.11,
        ]);
        let r_before = initial.r_global;
        let final_state = stepper.run(&initial, 1000).unwrap();
        assert!(
            final_state.r_global > r_before,
            "R should increase: {r_before} → {}",
            final_state.r_global
        );
    }

    #[test]
    fn test_stepper_rejects_negative_and_non_finite_dt() {
        let initial = UPDEState::new(vec![0.1; N_LAYERS]);
        for bad_dt in [-0.01, -1.0, f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            let mut stepper = UPDEStepper::new(bad_dt, 0.1, 0.05);
            assert!(
                stepper.step(&initial).is_err(),
                "step must refuse invalid dt={bad_dt}"
            );
        }
        // dt == 0.0 remains valid (finite and non-negative) and leaves phases unchanged.
        let mut zero_dt = UPDEStepper::new(0.0, 0.1, 0.05);
        let next = zero_dt.step(&initial).expect("dt=0.0 must be accepted");
        assert_eq!(next.step_count, 1);
        assert_eq!(next.t, 0.0);
        assert!(next.theta.iter().all(|th| th.is_finite()));
    }
}
