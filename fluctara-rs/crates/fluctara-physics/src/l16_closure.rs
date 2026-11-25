// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — L16 Cybernetic Closure

//! Stateful PI weighting, rolling PLV comparison and model refusal indicators.
//! Returned weights and scaling factors are computational suggestions. A true
//! gate or refusal flag neither actuates hardware nor verifies a physiological
//! threshold. Public state can be edited; callers must preserve valid bounds,
//! finite values, consistent column-major matrices and bounded history lengths.

use serde::{Deserialize, Serialize};

/// Internal state for a PI controller with anti-windup.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PIState {
    /// Target scalar in the same model units as the measured value.
    pub setpoint: f64,
    /// Proportional gain; no sign/finiteness validation.
    pub kp: f64,
    /// Integral gain multiplying accumulated error-times-time.
    pub ki: f64,
    /// Accumulated error-times-simulation-seconds, clamped on each PI step.
    pub integral: f64,
    /// Lower integral clamp; must not exceed integral_max.
    pub integral_min: f64,
    /// Upper integral clamp; callers must supply non-NaN ordered bounds.
    pub integral_max: f64,
    /// Lower returned PI output clamp, initially 0.01.
    pub output_min: f64,
    /// Upper returned PI output clamp, initially 10.0.
    pub output_max: f64,
    /// Most recently computed error: setpoint minus measured, or measured minus
    /// setpoint for a reverse-acting controller.
    pub last_error: f64,
    /// Reverse acting: the output rises while the measured value exceeds the
    /// setpoint, as a cost weight should rise with its cost. Absent in older
    /// serialised states, where it reads as false.
    #[serde(default)]
    pub reverse_acting: bool,
}

impl PIState {
    /// Start with zero integral/error, integral bounds `[-10,10]` and output
    /// bounds `[0.01,10]`. Gains and setpoint are accepted without validation.
    pub fn new(setpoint: f64, kp: f64, ki: f64) -> Self {
        Self {
            setpoint,
            kp,
            ki,
            integral: 0.0,
            integral_min: -10.0,
            integral_max: 10.0,
            output_min: 0.01,
            output_max: 10.0,
            last_error: 0.0,
            reverse_acting: false,
        }
    }

    /// A reverse-acting controller: its error is measured minus setpoint, so a
    /// measured value above the setpoint raises the output.
    ///
    /// # Examples
    ///
    /// ```
    /// use fluctara_physics::{PIState, l16_closure::pi_step};
    /// let mut weight = PIState::reverse(0.0, 0.3, 0.03);
    /// assert!(pi_step(&mut weight, 2.0, 0.1) > 0.6);
    /// ```
    pub fn reverse(setpoint: f64, kp: f64, ki: f64) -> Self {
        Self {
            reverse_acting: true,
            ..Self::new(setpoint, kp, ki)
        }
    }
}

impl Default for PIState {
    fn default() -> Self {
        Self::new(0.0, 0.5, 0.05)
    }
}

/// Accumulate error*dt, clamp integral, then clamp PI output. The error is
/// setpoint-measured, or measured-setpoint when the controller is reverse acting.
/// dt is simulation seconds. Inputs must be finite and bounds non-NaN and
/// ordered; reversed/NaN clamp bounds panic. Zero error still returns the
/// positive output floor. State integral and last_error are updated.
///
/// # Examples
///
/// ```
/// use fluctara_physics::{PIState, l16_closure::pi_step};
/// let mut pi = PIState::new(0.0, 0.5, 0.05);
/// assert_eq!(pi_step(&mut pi, 0.0, 0.01), 0.01);
/// assert_eq!(pi.integral, 0.0);
/// ```
pub fn pi_step(pi: &mut PIState, measured: f64, dt: f64) -> f64 {
    let error = if pi.reverse_acting {
        measured - pi.setpoint
    } else {
        pi.setpoint - measured
    };
    pi.integral += error * dt;
    pi.integral = pi.integral.clamp(pi.integral_min, pi.integral_max);
    let output = pi.kp * error + pi.ki * pi.integral;
    let output = output.clamp(pi.output_min, pi.output_max);
    pi.last_error = error;
    output
}

/// Full L16 controller state snapshot.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct L16ControllerState {
    /// Latest dimensionless model functional, updated by the controller step.
    pub h_rec: f64,
    /// Model functional history; step retains at most 100 entries.
    pub h_rec_history: Vec<f64>,
    /// PLV samples retained by update_plv, bounded by plv_window.
    pub plv_buffer: Vec<f64>,
    /// Latest model rising-history decision, not physical stop authority.
    pub refusal_active: bool,
    /// Count of positive refusal checks, including repeated checks of the same history.
    pub refusal_count: u32,
    /// Suggested learning-rate factor; 1 unless the model refusal selects its factor.
    pub lr_z_scale: f64,
    /// Suggested phase-step factor; 1 unless the model refusal selects its factor.
    pub d_theta_scale: f64,
    /// Suggested time-constant factor; 1 unless the model refusal selects its factor.
    pub tau_d_scale: f64,
}

impl Default for L16ControllerState {
    fn default() -> Self {
        Self {
            h_rec: 0.0,
            h_rec_history: Vec::new(),
            plv_buffer: Vec::new(),
            refusal_active: false,
            refusal_count: 0,
            lr_z_scale: 1.0,
            d_theta_scale: 1.0,
            tau_d_scale: 1.0,
        }
    }
}

/// Cost inputs for an L16 controller step.
#[derive(Debug, Clone, Default)]
pub struct L16CostInputs {
    /// Model symbolic cost supplied to the lambda7 PI measurement.
    pub c7_symbolic: f64,
    /// Model phase cost supplied to the lambda8 PI measurement.
    pub c8_phase: f64,
    /// Model boundary cost supplied to the lambda10 PI measurement.
    pub c10_boundary: f64,
    /// Caller-supplied H1 quantity; deficit uses max(0,0.72-p_h1).
    pub p_h1: f64,
    /// Caller-supplied model magnitude, weighted by 0.01 only on the matrix path.
    pub h_frob: f64,
}

/// Result of an L16 controller step.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct L16StepResult {
    /// Clamped lambda7 PI output from the symbolic cost.
    pub lambda7: f64,
    /// Clamped lambda8 PI output from the phase cost.
    pub lambda8: f64,
    /// Clamped lambda10 PI output from the boundary cost.
    pub lambda10: f64,
    /// Clamped PI output from the supplied global order parameter.
    pub nu_star: f64,
    /// Average stored PLV is strictly greater than the configured threshold.
    pub gate_open: bool,
    /// Result of the model rising-history check for this step.
    pub refusal: bool,
    /// Latest dimensionless model functional, updated by the controller step.
    pub h_rec: f64,
    /// Arithmetic average after retention of the new PLV sample.
    pub avg_plv: f64,
    /// Suggested learning-rate factor; 1 unless the model refusal selects its factor.
    pub lr_z_scale: f64,
    /// Suggested phase-step factor; 1 unless the model refusal selects its factor.
    pub d_theta_scale: f64,
    /// Suggested time-constant factor; 1 unless the model refusal selects its factor.
    pub tau_d_scale: f64,
}

/// L16 Director closure controller.
///
/// Mirrors `L16Controller` from `l16_closure.py`.
pub struct L16Controller {
    n: usize,
    plv_threshold: f64,
    plv_window: usize,
    h_rec_window: usize,
    refusal_lr_factor: f64,
    refusal_d_factor: f64,
    refusal_tau_factor: f64,
    // PI controllers for cost-term weights
    pi_lambda7: PIState,
    pi_lambda8: PIState,
    pi_lambda10: PIState,
    pi_nu_star: PIState,
    /// Mutable history and model decisions; external edits have no integrity guard.
    /// Callers preserve finite values, bounded history and counters.
    pub state: L16ControllerState,
}

impl L16Controller {
    /// Configure matrix row capacity, PLV threshold/windows and refusal factors.
    /// Inputs are unchecked. Use finite scalars, PLV window >=1 and H_rec window
    /// in 2..100 for a nonvacuous reachable step-based check. Lambda PIs are
    /// reverse acting toward zero cost with gains (0.3,0.03), so a weight grows
    /// while its cost persists (direct-acting, a nonnegative cost pinned them at
    /// the 0.01 floor); nu_star targets 0.5 with gains (0.5,0.05). `SSGFEngine`
    /// leaves its base cost weights fixed by default and applies bounded
    /// `(lambda7, lambda8, lambda10)` adaptation when `apply_l16_weights` is enabled.
    /// Public history starts empty.
    pub fn new(
        n: usize,
        plv_threshold: f64,
        plv_window: usize,
        h_rec_window: usize,
        refusal_lr_factor: f64,
        refusal_d_factor: f64,
        refusal_tau_factor: f64,
    ) -> Self {
        Self {
            n,
            plv_threshold,
            plv_window,
            h_rec_window,
            refusal_lr_factor,
            refusal_d_factor,
            refusal_tau_factor,
            pi_lambda7: PIState::reverse(0.0, 0.3, 0.03),
            pi_lambda8: PIState::reverse(0.0, 0.3, 0.03),
            pi_lambda10: PIState::reverse(0.0, 0.3, 0.03),
            pi_nu_star: PIState::new(0.5, 0.5, 0.05),
            state: L16ControllerState::default(),
        }
    }

    /// Use N=16, PLV threshold=0.6, PLV window=10 and H_rec window=5.
    /// Refusal factors are learning/phase=0.5 and time-constant=1.5.
    pub fn default_params() -> Self {
        Self::new(16, 0.6, 10, 5, 0.5, 0.5, 1.5)
    }

    /// Compute the nonnegative model candidate without updating state.
    /// Matrix inputs are flattened column-major values. The loop uses the
    /// smaller column count and min(N,eigvecs.len()/eigvecs_cols) rows; absent
    /// target entries are skipped. No exact shape or finiteness check occurs.
    /// The full path sums squared alignment error, 1-clamp(R,0,1), sine/cosine
    /// phase variance, max(0,0.72-p_h1) and 0.01*h_frob, then floors at zero.
    /// Empty matrices or zero columns use only 1-clamp(R,0,1) and the H1 deficit;
    /// theta and h_frob are then ignored. This candidate does not prove stability.
    ///
    /// # Examples
    ///
    /// ```
    /// use fluctara_physics::L16Controller;
    /// let c = L16Controller::default_params();
    /// let h = c.compute_h_rec(&[], &[], 0, &[], 0, 0.8, 0.5, 100.0);
    /// assert!((h - 0.42).abs() < 1e-12); // fallback ignores h_frob
    /// ```
    #[allow(clippy::too_many_arguments)]
    pub fn compute_h_rec(
        &self,
        theta: &[f64],
        eigvecs: &[f64],
        eigvecs_cols: usize,
        phi_target: &[f64],
        phi_cols: usize,
        r_global: f64,
        p_h1: f64,
        h_frob: f64,
    ) -> f64 {
        let r = r_global.clamp(0.0, 1.0);
        let h1_deficit = (0.72 - p_h1).max(0.0);

        // Simplified path when eigenvector data is unavailable
        if eigvecs.is_empty() || phi_target.is_empty() || eigvecs_cols == 0 || phi_cols == 0 {
            return ((1.0 - r) + h1_deficit).max(0.0);
        }

        // Alignment error: Frobenius norm of (eigvecs - phi_target)
        let k = eigvecs_cols.min(phi_cols);
        let rows = self.n.min(eigvecs.len() / eigvecs_cols.max(1));
        let mut alignment_err = 0.0;
        for col in 0..k {
            for row in 0..rows {
                let ev_idx = col * rows + row; // column-major
                let pt_idx = col * rows + row;
                if ev_idx < eigvecs.len() && pt_idx < phi_target.len() {
                    let diff = eigvecs[ev_idx] - phi_target[pt_idx];
                    alignment_err += diff * diff;
                }
            }
        }

        // Predictive error: 1 - R_global
        let pred_err = 1.0 - r;

        // Entropy flux: phase dispersion
        let n = theta.len() as f64;
        if n < 1.0 {
            return (alignment_err + pred_err + h1_deficit + 0.01 * h_frob).max(0.0);
        }
        let (sum_sin, sum_cos, sum_sin2, sum_cos2) =
            theta
                .iter()
                .fold((0.0, 0.0, 0.0, 0.0), |(ss, sc, ss2, sc2), &th| {
                    let s = th.sin();
                    let c = th.cos();
                    (ss + s, sc + c, ss2 + s * s, sc2 + c * c)
                });
        let mean_sin = sum_sin / n;
        let mean_cos = sum_cos / n;
        let var_sin = sum_sin2 / n - mean_sin * mean_sin;
        let var_cos = sum_cos2 / n - mean_cos * mean_cos;
        let phase_var = var_sin + var_cos;

        let pgbo_energy = 0.01 * h_frob;

        (alignment_err + pred_err + phase_var + h1_deficit + pgbo_energy).max(0.0)
    }

    /// Append an unchecked PLV sample, retain at most plv_window, and average.
    /// Callers supply finite samples in `[0,1]`. A zero window discards the sample
    /// and returns zero; no sample or threshold clamping occurs.
    pub fn update_plv(&mut self, plv: f64) -> f64 {
        self.state.plv_buffer.push(plv);
        if self.state.plv_buffer.len() > self.plv_window {
            let start = self.state.plv_buffer.len() - self.plv_window;
            self.state.plv_buffer = self.state.plv_buffer[start..].to_vec();
        }
        let sum: f64 = self.state.plv_buffer.iter().sum();
        sum / self.state.plv_buffer.len().max(1) as f64
    }

    /// Compare average stored PLV strictly greater than plv_threshold.
    /// An empty buffer returns false. This reports a model gate; no write is
    /// performed and threshold equality leaves it closed.
    ///
    /// # Examples
    ///
    /// ```
    /// use fluctara_physics::L16Controller;
    /// let mut c = L16Controller::default_params();
    /// assert!(!c.plv_gate_open());
    /// c.update_plv(0.6); assert!(!c.plv_gate_open());
    /// c.update_plv(0.8); assert!(c.plv_gate_open());
    /// ```
    pub fn plv_gate_open(&self) -> bool {
        if self.state.plv_buffer.is_empty() {
            return false;
        }
        let sum: f64 = self.state.plv_buffer.iter().sum();
        let avg = sum / self.state.plv_buffer.len() as f64;
        avg > self.plv_threshold
    }

    /// After at least h_rec_window+1 history entries, compare adjacent pairs
    /// in the last h_rec_window values: window-1 strict increases are required.
    /// A positive check sets factors and increments refusal_count, even if
    /// repeated without a new sample. A negative warmed check resets factors.
    /// Insufficient history returns false without resetting earlier state.
    /// Windows 0/1 give a vacuous positive check once warmed; window>=100
    /// cannot warm through step, which retains at most 100 samples.
    /// Keep window/counter arithmetic bounded to avoid integer overflow.
    pub fn check_refusal(&mut self) -> bool {
        let hist = &self.state.h_rec_history;
        if hist.len() < self.h_rec_window + 1 {
            return false;
        }

        let start = hist.len() - self.h_rec_window;
        let recent = &hist[start..];
        let rising = recent.windows(2).all(|w| w[0] < w[1]);

        if rising {
            self.state.refusal_active = true;
            self.state.refusal_count += 1;
            self.state.lr_z_scale = self.refusal_lr_factor;
            self.state.d_theta_scale = self.refusal_d_factor;
            self.state.tau_d_scale = self.refusal_tau_factor;
        } else {
            self.state.refusal_active = false;
            self.state.lr_z_scale = 1.0;
            self.state.d_theta_scale = 1.0;
            self.state.tau_d_scale = 1.0;
        }
        self.state.refusal_active
    }

    /// Compute/store H_rec, retain its last 100 samples, append PLV, evaluate
    /// gate/refusal, then update four PI weights and return an owned snapshot.
    /// Phases are radians, dt simulation seconds and other costs model scalars.
    /// Input shape/validity follow [Self::compute_h_rec]; PI clamp preconditions
    /// follow [pi_step]. No external output occurs.
    #[allow(clippy::too_many_arguments)]
    pub fn step(
        &mut self,
        theta: &[f64],
        eigvecs: &[f64],
        eigvecs_cols: usize,
        phi_target: &[f64],
        phi_cols: usize,
        r_global: f64,
        plv: f64,
        costs: &L16CostInputs,
        dt: f64,
    ) -> L16StepResult {
        let h_rec = self.compute_h_rec(
            theta,
            eigvecs,
            eigvecs_cols,
            phi_target,
            phi_cols,
            r_global,
            costs.p_h1,
            costs.h_frob,
        );
        self.state.h_rec = h_rec;
        self.state.h_rec_history.push(h_rec);
        if self.state.h_rec_history.len() > 100 {
            let start = self.state.h_rec_history.len() - 100;
            self.state.h_rec_history = self.state.h_rec_history[start..].to_vec();
        }

        let avg_plv = self.update_plv(plv);
        let gate_open = self.plv_gate_open();
        let refusal = self.check_refusal();

        let lambda7 = pi_step(&mut self.pi_lambda7, costs.c7_symbolic, dt);
        let lambda8 = pi_step(&mut self.pi_lambda8, costs.c8_phase, dt);
        let lambda10 = pi_step(&mut self.pi_lambda10, costs.c10_boundary, dt);
        let nu_star = pi_step(&mut self.pi_nu_star, r_global, dt);

        L16StepResult {
            lambda7,
            lambda8,
            lambda10,
            nu_star,
            gate_open,
            refusal,
            h_rec,
            avg_plv,
            lr_z_scale: self.state.lr_z_scale,
            d_theta_scale: self.state.d_theta_scale,
            tau_d_scale: self.state.tau_d_scale,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_pi_step_basic() {
        let mut pi = PIState::new(1.0, 0.5, 0.05);
        let out = pi_step(&mut pi, 0.0, 0.01);
        // error=1.0, output = 0.5*1.0 + 0.05*0.01 = 0.5005
        assert!((out - 0.5005).abs() < 1e-9, "PI output={out}");
    }

    #[test]
    fn test_pi_step_anti_windup() {
        let mut pi = PIState::new(100.0, 0.5, 0.05);
        // Drive integral hard
        for _ in 0..10000 {
            pi_step(&mut pi, 0.0, 1.0);
        }
        assert!(
            pi.integral <= pi.integral_max,
            "Integral {} > max {}",
            pi.integral,
            pi.integral_max
        );
    }

    #[test]
    fn test_pi_step_output_clamped() {
        let mut pi = PIState::new(0.0, 0.5, 0.05);
        let out = pi_step(&mut pi, 1000.0, 0.01);
        assert!(
            out >= pi.output_min && out <= pi.output_max,
            "Output {out} out of [{}, {}]",
            pi.output_min,
            pi.output_max
        );
    }

    #[test]
    fn test_h_rec_simplified_path() {
        let ctrl = L16Controller::default_params();
        let theta = vec![0.5; 16];
        let h = ctrl.compute_h_rec(&theta, &[], 0, &[], 0, 0.8, 0.5, 0.0);
        // Simplified: (1 - 0.8) + max(0, 0.72 - 0.5) = 0.2 + 0.22 = 0.42
        assert!((h - 0.42).abs() < 1e-9, "H_rec simplified={h}");
    }

    #[test]
    fn test_h_rec_with_eigvecs() {
        let ctrl = L16Controller::default_params();
        let theta = vec![1.0; 16];
        // 16x2 identity-like eigvecs and target (aligned → alignment_err ≈ 0)
        let eigvecs: Vec<f64> = (0..32)
            .map(|i| if i % 17 == 0 { 1.0 } else { 0.0 })
            .collect();
        let phi_target = eigvecs.clone();
        let h = ctrl.compute_h_rec(&theta, &eigvecs, 2, &phi_target, 2, 1.0, 0.72, 0.0);
        // alignment_err=0, pred_err=0, h1_deficit=0, pgbo=0, phase_var≈0 (all same phase)
        assert!(h < 0.01, "H_rec aligned should be ~0, got {h}");
    }

    #[test]
    fn test_plv_gate_closed_initially() {
        let ctrl = L16Controller::default_params();
        assert!(!ctrl.plv_gate_open());
    }

    #[test]
    fn test_plv_gate_opens_with_high_plv() {
        let mut ctrl = L16Controller::default_params();
        for _ in 0..10 {
            ctrl.update_plv(0.8);
        }
        assert!(ctrl.plv_gate_open(), "Gate should be open with PLV=0.8");
    }

    #[test]
    fn test_plv_gate_stays_closed_with_low_plv() {
        let mut ctrl = L16Controller::default_params();
        for _ in 0..10 {
            ctrl.update_plv(0.3);
        }
        assert!(!ctrl.plv_gate_open(), "Gate should be closed with PLV=0.3");
    }

    #[test]
    fn test_refusal_activates_on_rising_h_rec() {
        let mut ctrl = L16Controller::default_params();
        // Push 6 monotonically rising values (need h_rec_window+1=6)
        for i in 0..6 {
            ctrl.state.h_rec_history.push(i as f64);
        }
        assert!(
            ctrl.check_refusal(),
            "Refusal should activate on rising H_rec"
        );
        assert!(ctrl.state.refusal_active);
        assert_eq!(ctrl.state.refusal_count, 1);
        assert!((ctrl.state.lr_z_scale - 0.5).abs() < 1e-9);
    }

    #[test]
    fn test_refusal_deactivates_on_flat_h_rec() {
        let mut ctrl = L16Controller::default_params();
        // Rising → refusal on
        for i in 0..6 {
            ctrl.state.h_rec_history.push(i as f64);
        }
        ctrl.check_refusal();
        assert!(ctrl.state.refusal_active);

        // Now push flat values
        for _ in 0..6 {
            ctrl.state.h_rec_history.push(5.0);
        }
        ctrl.check_refusal();
        assert!(
            !ctrl.state.refusal_active,
            "Refusal should deactivate on flat H_rec"
        );
        assert!((ctrl.state.lr_z_scale - 1.0).abs() < 1e-9);
    }

    #[test]
    fn test_full_step() {
        let mut ctrl = L16Controller::default_params();
        let theta = vec![0.5; 16];
        let costs = L16CostInputs {
            c7_symbolic: 0.1,
            c8_phase: 0.2,
            c10_boundary: 0.15,
            p_h1: 0.8,
            h_frob: 0.5,
        };
        let result = ctrl.step(&theta, &[], 0, &[], 0, 0.7, 0.65, &costs, 0.01);
        assert!(result.h_rec >= 0.0, "h_rec should be non-negative");
        assert!(result.lambda7 > 0.0, "lambda7 should be positive");
        assert!(result.lambda8 > 0.0, "lambda8 should be positive");
        assert!(result.lambda10 > 0.0, "lambda10 should be positive");
        assert!(result.nu_star > 0.0, "nu_star should be positive");
    }

    fn costs(c7: f64, c8: f64, c10: f64) -> L16CostInputs {
        L16CostInputs {
            c7_symbolic: c7,
            c8_phase: c8,
            c10_boundary: c10,
            p_h1: 0.8,
            h_frob: 0.0,
        }
    }

    #[test]
    fn test_cost_weights_rise_with_their_costs() {
        // A nonnegative cost against a zero setpoint used to give a negative error,
        // pinning every lambda at the 0.01 floor whatever the cost.
        let mut ctrl = L16Controller::default_params();
        let result = ctrl.step(
            &[0.5; 16],
            &[],
            0,
            &[],
            0,
            0.7,
            0.65,
            &costs(2.0, 0.5, 0.0),
            0.1,
        );
        assert!((result.lambda7 - (0.3 * 2.0 + 0.03 * 0.2)).abs() < 1e-12);
        assert!((result.lambda8 - (0.3 * 0.5 + 0.03 * 0.05)).abs() < 1e-12);
        assert_eq!(result.lambda10, 0.01);
    }

    #[test]
    fn test_cost_weight_grows_while_its_cost_persists() {
        let mut ctrl = L16Controller::default_params();
        let lambdas: Vec<f64> = (0..20)
            .map(|_| {
                ctrl.step(
                    &[0.5; 16],
                    &[],
                    0,
                    &[],
                    0,
                    0.7,
                    0.65,
                    &costs(1.0, 0.0, 0.0),
                    0.5,
                )
                .lambda7
            })
            .collect();
        assert!(lambdas.windows(2).all(|w| w[1] > w[0]), "{lambdas:?}");
    }

    #[test]
    fn test_reverse_pi_state_reads_older_states_as_direct_acting() {
        let mut stored = serde_json::to_value(PIState::new(1.0, 0.5, 0.05)).unwrap();
        stored.as_object_mut().unwrap().remove("reverse_acting");
        let pi: PIState = serde_json::from_value(stored).unwrap();
        assert!(!pi.reverse_acting);
        let mut reverse = PIState::reverse(1.0, 0.5, 0.05);
        assert!((pi_step(&mut reverse, 3.0, 0.0) - 1.0).abs() < 1e-12);
    }

    #[test]
    fn test_plv_window_truncation() {
        let mut ctrl = L16Controller::new(16, 0.6, 5, 5, 0.5, 0.5, 1.5);
        for i in 0..20 {
            ctrl.update_plv(i as f64 * 0.1);
        }
        assert_eq!(
            ctrl.state.plv_buffer.len(),
            5,
            "PLV buffer should be truncated to window"
        );
    }
}
