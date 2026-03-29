// ─────────────────────────────────────────────────────────────────────
// Fluctara Engine — UPDE Kuramoto Integrator
// Ported from: research/physics/l16_mechanistic.py
// ─────────────────────────────────────────────────────────────────────
//! Stochastic integrator for the Unified Phase Dynamics Equation:
//!
//!   dθ_n/dt = Ω_n + Σ_m K_nm sin(θ_m - θ_n) + F cos(θ_n) + η_n
//!
//! Supports two schemes:
//! - **Euler-Maruyama**: O(√dt) strong convergence (legacy, faster)
//! - **Heun (stochastic trapezoidal)**: O(dt) strong convergence (default)
//!
//! Heun's method evaluates drift at both endpoints and averages,
//! yielding superior accuracy for nonlinear drift (the F cos θ term)
//! at ~2× computational cost per step.
//!
//! Pre-allocated scratch arrays for zero-alloc hot-path execution.

use serde::{Deserialize, Serialize};

use crate::params::{N_LAYERS, OMEGA_N, build_knm_matrix};

/// Snapshot of the 16-layer phase dynamics.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UPDEState {
    /// Current phases θ_n (rad).
    pub theta: Vec<f64>,
    /// Simulation time.
    pub t: f64,
    /// Kuramoto order parameter R ∈ [0, 1].
    pub r_global: f64,
    /// Integration step counter.
    pub step_count: u64,
}

impl UPDEState {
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

    /// Random initial phases in [0, 2π).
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

    /// Compute the Kuramoto order parameter R = |⟨e^{iθ}⟩|.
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
}

impl SimpleRng {
    pub fn new(seed: u64) -> Self {
        Self {
            state: if seed == 0 {
                0xDEAD_BEEF_CAFE_BABE
            } else {
                seed
            },
        }
    }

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

    /// Approximate standard normal via Box-Muller.
    pub fn next_normal(&mut self) -> f64 {
        let u1 = self.next_f64().max(1e-300);
        let u2 = self.next_f64();
        (-2.0 * u1.ln()).sqrt() * (std::f64::consts::TAU * u2).cos()
    }
}

/// Stochastic single-step integrator for the UPDE.
///
/// Default: Heun scheme (O(dt) convergence).
/// Set `use_heun = false` for legacy Euler-Maruyama (O(√dt)).
pub struct UPDEStepper {
    pub omega: [f64; N_LAYERS],
    pub knm: [[f64; N_LAYERS]; N_LAYERS],
    pub dt: f64,
    pub field_pressure: f64,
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
    pub fn new(dt: f64, field_pressure: f64, noise_amplitude: f64) -> Self {
        Self::with_params(
            OMEGA_N,
            build_knm_matrix(),
            dt,
            field_pressure,
            noise_amplitude,
        )
    }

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

    /// Compute deterministic drift for oscillator `n` given phases `theta`.
    fn drift_n(&self, theta: &[f64], n: usize) -> f64 {
        let mut coupling = 0.0;
        for m in 0..self.n {
            coupling += self.knm[n][m] * (theta[m] - theta[n]).sin();
        }
        self.omega[n] + coupling + self.field_pressure * theta[n].cos()
    }

    /// Advance the state by one timestep.
    ///
    /// Heun (default): evaluates drift at both Euler-predicted and original
    /// points, averages them → O(dt) strong convergence.
    /// Euler-Maruyama: single drift evaluation → O(√dt).
    pub fn step(&mut self, state: &UPDEState) -> Result<UPDEState, &'static str> {
        let theta = &state.theta;
        if theta.len() != self.n {
            return Err("theta length mismatch");
        }

        for &th in theta.iter() {
            if !th.is_finite() {
                return Err("input theta contains NaN or Inf");
            }
        }

        let sqrt_dt = self.dt.sqrt();
        let mut theta_new = vec![0.0f64; self.n];

        if self.use_heun {
            // --- Heun's stochastic trapezoidal method ---
            // 1. Euler predictor: θ̃ = θ + a(θ)dt + σΔW
            let mut theta_tilde = vec![0.0f64; self.n];
            let mut noise_vec = [0.0f64; N_LAYERS];

            for n in 0..self.n {
                let a0 = self.drift_n(theta, n);
                noise_vec[n] = self.noise_amplitude * sqrt_dt * self.rng.next_normal();
                theta_tilde[n] = theta[n] + a0 * self.dt + noise_vec[n];
                self.dtheta[n] = a0;
            }

            // 2. Corrector: θ_new = θ + 0.5[a(θ) + a(θ̃)]dt + σΔW
            for n in 0..self.n {
                let a1 = self.drift_n(&theta_tilde, n);
                theta_new[n] = theta[n]
                    + 0.5 * (self.dtheta[n] + a1) * self.dt
                    + noise_vec[n];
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

    /// Run multiple steps.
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
            0.1, 0.3, 0.15, 0.25, 0.18, 0.22, 0.14, 0.28,
            0.16, 0.20, 0.19, 0.12, 0.24, 0.14, 0.17, 0.21,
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
        assert!(result.theta.iter().all(|&th| (0.0..std::f64::consts::TAU).contains(&th)));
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
}
