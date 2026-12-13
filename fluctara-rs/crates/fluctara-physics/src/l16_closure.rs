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
    /// Validate that gains, setpoint, state, and ordered clamp bounds are finite.
    pub fn validate(&self) -> Result<(), String> {
        if !self.setpoint.is_finite()
            || !self.kp.is_finite()
            || !self.ki.is_finite()
            || !self.integral.is_finite()
            || !self.last_error.is_finite()
        {
            return Err("PIState parameters and state must be finite".to_string());
        }
        if !self.integral_min.is_finite() || !self.integral_max.is_finite() {
            return Err("PIState integral bounds must be finite".to_string());
        }
        if self.integral_min > self.integral_max {
            return Err(format!(
                "integral_min ({}) must be <= integral_max ({})",
                self.integral_min, self.integral_max
            ));
        }
        if !self.output_min.is_finite() || !self.output_max.is_finite() {
            return Err("PIState output bounds must be finite".to_string());
        }
        if self.output_min > self.output_max {
            return Err(format!(
                "output_min ({}) must be <= output_max ({})",
                self.output_min, self.output_max
            ));
        }
        Ok(())
    }
}

/// Clamp `value` safely to ordered finite `[lo, hi]` without panicking on
/// inverted or non-finite bounds.
#[inline]
fn safe_clamp(value: f64, lo: f64, hi: f64) -> f64 {
    let (min_b, max_b) = match (lo.is_finite(), hi.is_finite()) {
        (true, true) => {
            if lo <= hi {
                (lo, hi)
            } else {
                (hi, lo)
            }
        }
        (true, false) => (lo, lo),
        (false, true) => (hi, hi),
        (false, false) => (0.0, 0.0),
    };
    if !value.is_finite() {
        return min_b;
    }
    value.clamp(min_b, max_b)
}

impl Default for PIState {
    fn default() -> Self {
        Self::new(0.0, 0.5, 0.05)
    }
}

/// Accumulate error*dt, clamp integral, then clamp PI output. The error is
/// setpoint-measured, or measured-setpoint when the controller is reverse acting.
/// dt is simulation seconds. Non-finite inputs or negative `dt` leave the
/// integral unpoisoned and return a finite clamped output; inverted or non-finite
/// bounds are ordered/sanitised rather than panicking. Zero error still returns
/// the positive output floor. State integral and last_error are updated on valid steps.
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
    if !pi.integral.is_finite() {
        pi.integral = safe_clamp(0.0, pi.integral_min, pi.integral_max);
    }
    if !measured.is_finite()
        || !dt.is_finite()
        || dt < 0.0
        || !pi.setpoint.is_finite()
        || !pi.kp.is_finite()
        || !pi.ki.is_finite()
    {
        let fallback = if pi.ki.is_finite() && pi.integral.is_finite() {
            pi.ki * pi.integral
        } else {
            0.0
        };
        return safe_clamp(fallback, pi.output_min, pi.output_max);
    }

    let error = if pi.reverse_acting {
        measured - pi.setpoint
    } else {
        pi.setpoint - measured
    };
    if !error.is_finite() {
        return safe_clamp(pi.ki * pi.integral, pi.output_min, pi.output_max);
    }
    let next_integral = pi.integral + error * dt;
    if next_integral.is_finite() {
        pi.integral = safe_clamp(next_integral, pi.integral_min, pi.integral_max);
    } else {
        pi.integral = safe_clamp(
            if (error * dt).is_sign_positive() {
                pi.integral_max
            } else {
                pi.integral_min
            },
            pi.integral_min,
            pi.integral_max,
        );
    }
    let output = safe_clamp(
        pi.kp * error + pi.ki * pi.integral,
        pi.output_min,
        pi.output_max,
    );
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

/// Validated configuration parameters for [`L16Controller::try_new`].
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct L16ControllerParams {
    /// Oscillator / matrix row capacity `n`.
    pub n: usize,
    /// Phase-locking value threshold above which the closure gate opens.
    pub plv_threshold: f64,
    /// Rolling PLV window length (`>= 1`).
    pub plv_window: usize,
    /// Rolling recurrence-entropy window length (`>= 2`).
    pub h_rec_window: usize,
    /// Learning-rate scaling factor applied when closure refusal triggers.
    pub refusal_lr_factor: f64,
    /// Phase-step scaling factor applied when closure refusal triggers.
    pub refusal_d_factor: f64,
    /// Time-constant scaling factor applied when closure refusal triggers.
    pub refusal_tau_factor: f64,
}

impl L16Controller {
    /// Bounded fail-closed penalty added by [`Self::compute_h_rec`] for each
    /// non-finite eigenvector/target pair, non-finite phase sample, or
    /// non-finite Frobenius-energy input.
    pub const NONFINITE_ENTRY_PENALTY: f64 = 1.0;

    /// Construct a validated L16 closure controller from [`L16ControllerParams`].
    ///
    /// Rejects non-finite scalar parameters, `plv_window == 0`, or `h_rec_window < 2`.
    pub fn try_new(params: L16ControllerParams) -> Result<Self, String> {
        if !params.plv_threshold.is_finite() {
            return Err("plv_threshold must be finite".to_string());
        }
        if params.plv_window == 0 {
            return Err("plv_window must be >= 1".to_string());
        }
        if params.h_rec_window < 2 {
            return Err(format!(
                "h_rec_window must be >= 2, got {}",
                params.h_rec_window
            ));
        }
        if !params.refusal_lr_factor.is_finite()
            || !params.refusal_d_factor.is_finite()
            || !params.refusal_tau_factor.is_finite()
        {
            return Err("refusal scaling factors must be finite".to_string());
        }
        Ok(Self::new(
            params.n,
            params.plv_threshold,
            params.plv_window,
            params.h_rec_window,
            params.refusal_lr_factor,
            params.refusal_d_factor,
            params.refusal_tau_factor,
        ))
    }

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
    ///
    /// Matrix inputs are flattened column-major values. The full path iterates
    /// over `k = min(eigvecs_cols, phi_cols)` columns and
    /// `rows = min(N, eigvecs.len() / eigvecs_cols, phi_target.len() / phi_cols)`
    /// rows using each matrix's own column-major row stride (permissive
    /// indexing, not exact shape validation). It sums squared alignment error,
    /// `1 - clamp(R, 0, 1)`, sine/cosine phase variance over finite phase lanes,
    /// `max(0, 0.72 - p_h1)`, and `0.01 * max(0, h_frob)`, then floors at zero.
    /// Every non-finite `(eigvecs, phi_target)` pair, non-finite phase lane in
    /// `theta`, or non-finite `h_frob` fails closed by adding
    /// [`Self::NONFINITE_ENTRY_PENALTY`] (`1.0`) per corrupted entry instead of
    /// scoring as zero error. Non-finite `r_global` and `p_h1` fail closed to
    /// `r = 0.0` and `h1_deficit = 0.72`. A finite misalignment whose square, or
    /// whose sum with the other terms, overflows `f64` saturates the full path
    /// to `f64::MAX`, so a larger finite misalignment never scores lower than a
    /// smaller one.
    ///
    /// Empty matrices or zero column counts use a fallback consisting of
    /// `1 - clamp(R, 0, 1)`, the H1 deficit, and `NONFINITE_ENTRY_PENALTY` for
    /// each non-finite `theta` lane, floored at zero; finite `theta` entries and
    /// `h_frob` are ignored on that fallback path. Finite inputs whose relevant
    /// arithmetic does not overflow are preserved bit-identically. This
    /// candidate is a model-only numerical functional; it does not prove
    /// stability or authorise physical actuation.
    ///
    /// # Examples
    ///
    /// ```
    /// use fluctara_physics::L16Controller;
    /// let c = L16Controller::default_params();
    /// let h = c.compute_h_rec(&[], &[], 0, &[], 0, 0.8, 0.5, 100.0);
    /// assert!((h - 0.42).abs() < 1e-12); // fallback ignores finite theta and h_frob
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
        let r = if r_global.is_finite() {
            r_global.clamp(0.0, 1.0)
        } else {
            0.0
        };
        let h1_deficit = if p_h1.is_finite() {
            (0.72 - p_h1).max(0.0)
        } else {
            0.72
        };
        let nonfinite_theta_penalty = theta.iter().filter(|&&th| !th.is_finite()).count() as f64
            * Self::NONFINITE_ENTRY_PENALTY;

        // Simplified path when eigenvector data is unavailable
        if eigvecs.is_empty() || phi_target.is_empty() || eigvecs_cols == 0 || phi_cols == 0 {
            return ((1.0 - r) + h1_deficit + nonfinite_theta_penalty).max(0.0);
        }

        // Alignment error: Frobenius squared norm of (eigvecs - phi_target) using each
        // matrix's actual column-major row stride so differing row counts or self.n < stride
        // never mis-index across columns. Non-finite entries fail closed with
        // NONFINITE_ENTRY_PENALTY instead of reading as zero error. The square of a finite
        // difference may overflow to infinity; it is kept, so the total saturates to f64::MAX
        // below and the score stays monotone in the misalignment.
        let k = eigvecs_cols.min(phi_cols);
        let ev_stride = eigvecs.len() / eigvecs_cols;
        let pt_stride = phi_target.len() / phi_cols;
        let rows = self.n.min(ev_stride).min(pt_stride);
        let mut alignment_err = 0.0;
        for col in 0..k {
            for row in 0..rows {
                let ev = eigvecs[col * ev_stride + row];
                let pt = phi_target[col * pt_stride + row];
                if ev.is_finite() && pt.is_finite() {
                    let diff = ev - pt;
                    alignment_err += diff * diff;
                } else {
                    alignment_err += Self::NONFINITE_ENTRY_PENALTY;
                }
            }
        }

        // Predictive error: 1 - R_global
        let pred_err = 1.0 - r;
        let pgbo_energy = if h_frob.is_finite() {
            0.01 * h_frob.max(0.0)
        } else {
            Self::NONFINITE_ENTRY_PENALTY
        };

        // Entropy flux: phase dispersion over finite lanes plus bounded penalty per non-finite lane.
        let mut finite_count = 0usize;
        let mut sum_sin = 0.0;
        let mut sum_cos = 0.0;
        let mut sum_sin2 = 0.0;
        let mut sum_cos2 = 0.0;
        for &th in theta {
            if th.is_finite() {
                let s = th.sin();
                let c = th.cos();
                sum_sin += s;
                sum_cos += c;
                sum_sin2 += s * s;
                sum_cos2 += c * c;
                finite_count += 1;
            }
        }
        let finite_phase_var = if finite_count == 0 {
            0.0
        } else {
            let nf = finite_count as f64;
            let mean_sin = sum_sin / nf;
            let mean_cos = sum_cos / nf;
            let var_sin = (sum_sin2 / nf - mean_sin * mean_sin).max(0.0);
            let var_cos = (sum_cos2 / nf - mean_cos * mean_cos).max(0.0);
            var_sin + var_cos
        };
        let phase_var = finite_phase_var + nonfinite_theta_penalty;

        let total = alignment_err + pred_err + phase_var + h1_deficit + pgbo_energy;
        if total.is_finite() {
            total.max(0.0)
        } else {
            f64::MAX
        }
    }

    /// Append a finite PLV sample, retain at most `plv_window`, and return the mean.
    ///
    /// Non-finite samples are ignored rather than poisoning the rolling window.
    /// A zero window discards stored samples and returns `0.0`.
    pub fn update_plv(&mut self, plv: f64) -> f64 {
        if self.plv_window == 0 {
            self.state.plv_buffer.clear();
            return 0.0;
        }
        if plv.is_finite() {
            self.state.plv_buffer.push(plv);
        }
        if self.state.plv_buffer.len() > self.plv_window {
            let start = self.state.plv_buffer.len() - self.plv_window;
            self.state.plv_buffer = self.state.plv_buffer[start..].to_vec();
        }
        let mut sum = 0.0;
        let mut count = 0usize;
        for &v in &self.state.plv_buffer {
            if v.is_finite() {
                sum += v;
                count += 1;
            }
        }
        if count == 0 { 0.0 } else { sum / count as f64 }
    }

    /// Compare average stored PLV strictly greater than plv_threshold.
    /// An empty buffer or non-finite threshold returns false. This reports a model
    /// gate; no write is performed and threshold equality leaves it closed.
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
        if !self.plv_threshold.is_finite() {
            return false;
        }
        let mut sum = 0.0;
        let mut count = 0usize;
        for &v in &self.state.plv_buffer {
            if v.is_finite() {
                sum += v;
                count += 1;
            }
        }
        if count == 0 {
            return false;
        }
        let avg = sum / count as f64;
        avg > self.plv_threshold
    }

    /// After at least `h_rec_window + 1` history entries (requiring `h_rec_window >= 2`),
    /// compare adjacent finite pairs in the last `h_rec_window` values: `window - 1`
    /// strict increases are required. A positive check sets factors and saturating-increments
    /// `refusal_count`. Windows `< 2` cannot form an adjacent pair and return `false`.
    pub fn check_refusal(&mut self) -> bool {
        if self.h_rec_window < 2 {
            self.state.refusal_active = false;
            self.state.lr_z_scale = 1.0;
            self.state.d_theta_scale = 1.0;
            self.state.tau_d_scale = 1.0;
            return false;
        }
        let hist = &self.state.h_rec_history;
        if hist.len() < self.h_rec_window.saturating_add(1) {
            return false;
        }

        let start = hist.len() - self.h_rec_window;
        let recent = &hist[start..];
        let rising = recent
            .windows(2)
            .all(|w| w[0].is_finite() && w[1].is_finite() && w[0] < w[1]);

        if rising {
            self.state.refusal_active = true;
            self.state.refusal_count = self.state.refusal_count.saturating_add(1);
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

    #[test]
    fn test_compute_h_rec_respects_distinct_column_strides() {
        let ctrl = L16Controller::new(2, 0.6, 10, 5, 0.5, 0.5, 1.5);
        // Column-major 4x2 eigvecs and 3x2 phi_target whose top 2x2 submatrices are identical.
        let eigvecs_4x2 = [1.0, 2.0, 100.0, 200.0, 3.0, 4.0, 300.0, 400.0];
        let phi_3x2 = [1.0, 2.0, 999.0, 3.0, 4.0, 888.0];
        let h = ctrl.compute_h_rec(&[0.0, 0.0], &eigvecs_4x2, 2, &phi_3x2, 2, 1.0, 0.72, 0.0);
        assert!(h.abs() < 1e-12, "identical top 2x2 must give 0.0, got {h}");

        // Perturbing row 1 of column 1 by +2.0 changes alignment_err by 4.0.
        let mut phi_shifted = phi_3x2;
        phi_shifted[3 + 1] += 2.0;
        let h_diff = ctrl.compute_h_rec(
            &[0.0, 0.0],
            &eigvecs_4x2,
            2,
            &phi_shifted,
            2,
            1.0,
            0.72,
            0.0,
        );
        assert!(
            (h_diff - 4.0).abs() < 1e-12,
            "expected alignment_err 4.0, got {h_diff}"
        );
    }

    #[test]
    fn test_pi_step_survives_nan_negative_dt_and_inverted_bounds() {
        let mut pi = PIState::new(1.0, 0.5, 0.05);
        let out_nan = pi_step(&mut pi, f64::NAN, 0.01);
        assert!(out_nan.is_finite());
        assert_eq!(pi.integral, 0.0);

        let out_neg_dt = pi_step(&mut pi, 0.5, -0.1);
        assert!(out_neg_dt.is_finite());
        assert_eq!(pi.integral, 0.0);

        // Next valid finite step must compute normally without NaN poisoning.
        let recovered = pi_step(&mut pi, 0.0, 0.01);
        assert!((recovered - 0.5005).abs() < 1e-12, "recovered={recovered}");

        // Inverted bounds must not panic.
        let mut inverted = PIState::new(1.0, 0.5, 0.05);
        inverted.integral_min = 5.0;
        inverted.integral_max = 1.0;
        inverted.output_min = 2.0;
        inverted.output_max = 0.5;
        let clamped = pi_step(&mut inverted, 0.0, 0.01);
        assert!((0.5..=2.0).contains(&clamped));
        assert!(inverted.validate().is_err());
    }

    #[test]
    fn test_l16_nan_inputs_and_small_refusal_window_fail_safe() {
        let mut ctrl = L16Controller::new(2, 0.6, 5, 1, 0.5, 0.5, 1.5);
        // NaN in theta must preserve alignment_err=2.0 and add one fail-closed penalty (1.0).
        let h = ctrl.compute_h_rec(
            &[f64::NAN, 0.0],
            &[1.0, 0.0, 0.0, 1.0],
            2,
            &[0.0; 4],
            2,
            1.0,
            0.72,
            0.0,
        );
        assert!(
            (h - (2.0 + L16Controller::NONFINITE_ENTRY_PENALTY)).abs() < 1e-12,
            "expected 3.0, got {h}"
        );

        // NaN PLV must not poison the rolling average.
        ctrl.update_plv(0.8);
        let avg = ctrl.update_plv(f64::NAN);
        assert!((avg - 0.8).abs() < 1e-12, "avg={avg}");
        assert!(ctrl.plv_gate_open());

        // h_rec_window < 2 must never vacuously fire refusal.
        ctrl.state.h_rec_history = vec![1.0, 0.5];
        assert!(!ctrl.check_refusal());

        // Validated constructor rejects invalid windows and non-finite scalars.
        let valid = L16ControllerParams {
            n: 16,
            plv_threshold: 0.6,
            plv_window: 5,
            h_rec_window: 5,
            refusal_lr_factor: 0.5,
            refusal_d_factor: 0.5,
            refusal_tau_factor: 1.5,
        };
        assert!(
            L16Controller::try_new(L16ControllerParams {
                plv_window: 0,
                ..valid
            })
            .is_err()
        );
        assert!(
            L16Controller::try_new(L16ControllerParams {
                h_rec_window: 1,
                ..valid
            })
            .is_err()
        );
        assert!(
            L16Controller::try_new(L16ControllerParams {
                plv_threshold: f64::NAN,
                ..valid
            })
            .is_err()
        );
        assert!(L16Controller::try_new(valid).is_ok());
    }

    #[test]
    fn test_compute_h_rec_nonfinite_entries_fail_closed_with_bounded_penalty() {
        let ctrl = L16Controller::new(2, 0.6, 5, 5, 0.5, 0.5, 1.5);
        let eye = [1.0, 0.0, 0.0, 1.0];

        // Control: identical finite matrices, R=1, p_h1=0.72, h_frob=0, flat finite theta -> 0.0.
        let clean = ctrl.compute_h_rec(&[0.0, 0.0], &eye, 2, &eye, 2, 1.0, 0.72, 0.0);
        assert!(
            clean.abs() < 1e-12,
            "clean baseline must be 0.0, got {clean}"
        );

        // All-NaN eigvecs must fail closed with a bounded penalty per entry (4 * 1.0 = 4.0), never 0.0.
        let all_nan_ev =
            ctrl.compute_h_rec(&[0.0, 0.0], &[f64::NAN; 4], 2, &eye, 2, 1.0, 0.72, 0.0);
        assert!(all_nan_ev.is_finite());
        assert!(
            (all_nan_ev - 4.0).abs() < 1e-12,
            "all-NaN 2x2 eigvecs must incur bounded penalty 4.0, got {all_nan_ev}"
        );

        // Single non-finite entry in phi_target adds exact penalty 1.0 over clean baseline.
        let one_inf_pt = ctrl.compute_h_rec(
            &[0.0, 0.0],
            &eye,
            2,
            &[1.0, f64::INFINITY, 0.0, 1.0],
            2,
            1.0,
            0.72,
            0.0,
        );
        assert!(one_inf_pt.is_finite());
        assert!(
            (one_inf_pt - 1.0).abs() < 1e-12,
            "single +inf target entry must incur bounded penalty 1.0, got {one_inf_pt}"
        );

        // Non-finite theta lanes add exact penalty 1.0 per lane on both full and simplified paths.
        let nan_theta_full = ctrl.compute_h_rec(
            &[f64::NAN, f64::NEG_INFINITY],
            &eye,
            2,
            &eye,
            2,
            1.0,
            0.72,
            0.0,
        );
        assert!(nan_theta_full.is_finite());
        assert!(
            (nan_theta_full - 2.0).abs() < 1e-12,
            "two non-finite theta lanes must incur penalty 2.0, got {nan_theta_full}"
        );

        let nan_theta_simple = ctrl.compute_h_rec(&[f64::NAN, 0.0], &[], 0, &[], 0, 1.0, 0.72, 0.0);
        assert!(nan_theta_simple.is_finite());
        assert!(
            (nan_theta_simple - 1.0).abs() < 1e-12,
            "simplified path with one non-finite theta must incur penalty 1.0, got {nan_theta_simple}"
        );

        // Non-finite h_frob incurs bounded penalty 1.0 instead of 0.0.
        let nan_hfrob = ctrl.compute_h_rec(&[0.0, 0.0], &eye, 2, &eye, 2, 1.0, 0.72, f64::NAN);
        assert!(nan_hfrob.is_finite());
        assert!(
            (nan_hfrob - 1.0).abs() < 1e-12,
            "non-finite h_frob must incur bounded penalty 1.0, got {nan_hfrob}"
        );

        // Overflowing finite difference (1e200 - (-1e200))^2 saturates the score to f64::MAX.
        let overflow_sq = ctrl.compute_h_rec(
            &[0.0, 0.0],
            &[1e200, 0.0, 0.0, 1.0],
            2,
            &[-1e200, 0.0, 0.0, 1.0],
            2,
            1.0,
            0.72,
            0.0,
        );
        assert!(overflow_sq.is_finite());
        assert_eq!(
            overflow_sq,
            f64::MAX,
            "an overflowing alignment square must saturate, got {overflow_sq}"
        );

        // Finite squared terms (each 1e308 < f64::MAX) whose sum overflows f64 saturate to f64::MAX.
        let overflow_sum =
            ctrl.compute_h_rec(&[0.0, 0.0], &[1e154; 4], 2, &[0.0; 4], 2, 1.0, 0.72, 0.0);
        assert!(overflow_sum.is_finite());
        assert_eq!(
            overflow_sum,
            f64::MAX,
            "sum overflow of finite squared alignment terms must saturate to f64::MAX"
        );

        // Non-finite r_global and p_h1 fail closed to r=0.0 (pred_err=1.0) and h1_deficit=0.72.
        let nan_scalars =
            ctrl.compute_h_rec(&[0.0, 0.0], &eye, 2, &eye, 2, f64::NAN, f64::INFINITY, 0.0);
        assert!(nan_scalars.is_finite());
        assert!(
            (nan_scalars - 1.72).abs() < 1e-12,
            "non-finite r_global and p_h1 must fail closed to 1.0 + 0.72 = 1.72, got {nan_scalars}"
        );
    }

    #[test]
    fn test_compute_h_rec_never_scores_a_larger_finite_misalignment_lower() {
        let ctrl = L16Controller::new(2, 0.6, 5, 5, 0.5, 0.5, 1.5);
        let target = [0.0, 0.0, 0.0, 1.0];
        let mut previous = 0.0;
        // The squared difference overflows f64 from about 1.35e154 on.
        for magnitude in [1e100, 1e150, 1e154, 1.35e154, 1e155, 1e200, 1e300, f64::MAX] {
            let h = ctrl.compute_h_rec(
                &[0.0, 0.0],
                &[magnitude, 0.0, 0.0, 1.0],
                2,
                &target,
                2,
                1.0,
                0.72,
                0.0,
            );
            assert!(
                h.is_finite(),
                "h_rec must stay finite at {magnitude:e}, got {h}"
            );
            assert!(
                h >= previous,
                "misalignment {magnitude:e} scored {h:e}, below the smaller one's {previous:e}"
            );
            previous = h;
        }
        assert_eq!(previous, f64::MAX);
    }

    #[test]
    fn test_refusal_stays_engaged_while_misalignment_grows_past_f64_range() {
        let mut ctrl = L16Controller::new(2, 0.6, 5, 3, 0.5, 0.5, 1.5);
        let target = [0.0, 0.0, 0.0, 1.0];
        let costs = L16CostInputs {
            p_h1: 0.72,
            ..L16CostInputs::default()
        };
        let mut last = None;
        // h_rec rises 1e100, 1e200, 1e300, then the last square overflows f64.
        for magnitude in [1e50, 1e100, 1e150, 1e200] {
            last = Some(ctrl.step(
                &[0.0, 0.0],
                &[magnitude, 0.0, 0.0, 1.0],
                2,
                &target,
                2,
                1.0,
                0.8,
                &costs,
                0.01,
            ));
        }
        let last = last.expect("four steps ran");
        assert_eq!(last.h_rec, f64::MAX);
        assert!(
            last.refusal,
            "refusal must stay engaged while h_rec keeps rising past the f64 range"
        );
    }
}
