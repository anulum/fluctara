// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Pid

//! Generic PID controller with anti-windup clamping.

/// A PID controller whose output and integral are clamped (anti-windup).
#[derive(Debug, Clone)]
pub struct PidController {
    kp: f64,
    ki: f64,
    kd: f64,
    integral: f64,
    prev_error: Option<f64>,
    output_min: f64,
    output_max: f64,
    integral_max: f64,
}

impl PidController {
    /// Build a controller with gains `kp`, `ki`, `kd` and output range `output_min..=output_max`.
    ///
    /// The integral is clamped to `±(output_max − output_min) / |ki|`, so the integral term alone
    /// cannot exceed the output span; a negative `ki` (a reverse-acting controller) is allowed. With
    /// `|ki| ≤ 1e-15`, or when that bound is undefined (equal infinite bounds, or an infinite `ki`
    /// over an infinite span), the integral is not clamped. The first valid update (and the first
    /// update after [`Self::reset`]) uses zero derivative to avoid a first-step derivative kick.
    pub fn new(kp: f64, ki: f64, kd: f64, output_min: f64, output_max: f64) -> Self {
        let bound = if ki.abs() > 1e-15 {
            ((output_max - output_min) / ki).abs()
        } else {
            f64::MAX
        };
        // inf − inf and inf / inf give NaN, and a NaN bound would make `update` panic on its clamp.
        let integral_max = if bound.is_nan() { f64::MAX } else { bound };
        Self {
            kp,
            ki,
            kd,
            integral: 0.0,
            prev_error: None,
            output_min,
            output_max,
            integral_max,
        }
    }

    #[inline]
    fn clamp_output(&self, value: f64) -> f64 {
        if self.output_min.is_nan() || self.output_max.is_nan() || value.is_nan() {
            return 0.0;
        }
        let (lo, hi) = if self.output_min <= self.output_max {
            (self.output_min, self.output_max)
        } else {
            (self.output_max, self.output_min)
        };
        value.clamp(lo, hi)
    }

    /// Compute PID output for a finite error and non-negative finite timestep `dt` (seconds).
    ///
    /// Refuses non-finite `error` or non-finite / negative `dt` without modifying internal
    /// integral or derivative state so transient sensor dropouts cannot poison the controller.
    /// Zero `dt` returns `0.0` without mutating state.
    pub fn try_update(&mut self, error: f64, dt: f64) -> Result<f64, String> {
        if !error.is_finite() {
            return Err("error must be finite".to_string());
        }
        if !dt.is_finite() || dt < 0.0 {
            return Err("dt must be finite and non-negative".to_string());
        }
        if dt == 0.0 {
            return Ok(0.0);
        }

        let next_integral = self.integral + error * dt;
        if next_integral.is_finite() {
            self.integral = next_integral.clamp(-self.integral_max, self.integral_max);
        } else {
            self.integral = if (error * dt).is_sign_positive() {
                self.integral_max
            } else {
                -self.integral_max
            };
        }

        let derivative = match self.prev_error {
            Some(prev) => (error - prev) / dt,
            None => 0.0,
        };
        self.prev_error = Some(error);

        let p_term = if self.kp == 0.0 { 0.0 } else { self.kp * error };
        let i_term = if self.ki == 0.0 {
            0.0
        } else {
            self.ki * self.integral
        };
        let d_term = if self.kd == 0.0 {
            0.0
        } else {
            self.kd * derivative
        };
        let output = p_term + i_term + d_term;
        Ok(self.clamp_output(output))
    }

    /// Compute PID output for a given error and timestep `dt` (seconds).
    ///
    /// Non-finite `error` or `dt` leaves internal state unpoisoned and holds the clamped
    /// integral contribution; `dt <= 0.0` returns `0.0` without mutating state.
    pub fn update(&mut self, error: f64, dt: f64) -> f64 {
        if dt <= 0.0 {
            return 0.0;
        }
        match self.try_update(error, dt) {
            Ok(output) => output,
            Err(_) => {
                let hold = if self.ki.is_finite() && self.integral.is_finite() {
                    self.ki * self.integral
                } else {
                    0.0
                };
                self.clamp_output(hold)
            }
        }
    }

    /// Clear the integral and the previous error, as for a new session.
    pub fn reset(&mut self) {
        self.integral = 0.0;
        self.prev_error = None;
    }

    /// The accumulated, clamped integral of the error over time.
    pub fn integral(&self) -> f64 {
        self.integral
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_negative_integral_gain_clamps_instead_of_panicking() {
        // Before the bound used |ki|, a negative ki made the bound negative and `update` panicked.
        let mut pid = PidController::new(0.0, -0.5, 0.0, -10.0, 10.0);
        let mut out = 0.0;
        for _ in 0..100 {
            out = pid.update(1.0, 1.0);
        }
        assert!((pid.integral() - 40.0).abs() < 1e-9);
        assert!((out + 10.0).abs() < 1e-9);
    }

    #[test]
    fn test_undefined_integral_bound_falls_back_to_unclamped() {
        // Equal infinite bounds (inf − inf) and an infinite ki over an infinite span (inf / inf).
        let mut pinned = PidController::new(0.0, 1.0, 0.0, f64::INFINITY, f64::INFINITY);
        assert_eq!(pinned.update(1.0, 1.0), f64::INFINITY);
        let mut unbounded =
            PidController::new(0.0, f64::INFINITY, 0.0, f64::NEG_INFINITY, f64::INFINITY);
        assert_eq!(unbounded.update(1.0, 1.0), f64::INFINITY);
    }

    #[test]
    fn test_proportional_only() {
        let mut pid = PidController::new(2.0, 0.0, 0.0, -100.0, 100.0);
        let out = pid.update(5.0, 1.0);
        assert!((out - 10.0).abs() < 1e-10);
    }

    #[test]
    fn test_integral_accumulates() {
        let mut pid = PidController::new(0.0, 1.0, 0.0, -100.0, 100.0);
        pid.update(10.0, 1.0);
        let out = pid.update(10.0, 1.0);
        assert!((out - 20.0).abs() < 1e-10);
    }

    #[test]
    fn test_derivative_responds_to_change() {
        let mut pid = PidController::new(0.0, 0.0, 1.0, -100.0, 100.0);
        pid.update(0.0, 1.0);
        let out = pid.update(10.0, 1.0);
        assert!((out - 10.0).abs() < 1e-10);
    }

    #[test]
    fn test_output_clamping() {
        let mut pid = PidController::new(100.0, 0.0, 0.0, -5.0, 5.0);
        let out = pid.update(10.0, 1.0);
        assert!((out - 5.0).abs() < 1e-10);
    }

    #[test]
    fn test_anti_windup() {
        let mut pid = PidController::new(0.0, 1.0, 0.0, -10.0, 10.0);
        for _ in 0..1000 {
            pid.update(100.0, 1.0);
        }
        // Integral should be clamped, not astronomical
        assert!(pid.integral() <= pid.integral_max + 1e-10);
    }

    #[test]
    fn test_reset() {
        let mut pid = PidController::new(1.0, 1.0, 1.0, -100.0, 100.0);
        pid.update(5.0, 1.0);
        pid.reset();
        assert!((pid.integral()).abs() < 1e-15);
    }

    #[test]
    fn test_zero_dt_returns_zero() {
        let mut pid = PidController::new(1.0, 1.0, 1.0, -100.0, 100.0);
        let out = pid.update(5.0, 0.0);
        assert!((out).abs() < 1e-15);
    }

    #[test]
    fn test_first_step_and_post_reset_have_no_derivative_kick() {
        let mut pid = PidController::new(0.0, 0.0, 1.0, -10_000.0, 10_000.0);
        assert_eq!(pid.update(5.0, 0.001), 0.0);
        // Constant error on second step also has zero derivative.
        assert_eq!(pid.update(5.0, 0.001), 0.0);
        // Step change on third step computes exact derivative (6.0 - 5.0) / 0.001 = 1000.0.
        assert!((pid.update(6.0, 0.001) - 1000.0).abs() < 1e-9);

        pid.reset();
        assert_eq!(pid.update(5.0, 0.001), 0.0);
    }

    #[test]
    fn test_nonfinite_and_negative_dt_never_poison_pid_state() {
        let mut pid = PidController::new(1.0, 0.5, 0.1, -100.0, 100.0);
        let first = pid.try_update(2.0, 0.1).expect("valid first update");
        assert!((first - (2.0 + 0.5 * 0.2)).abs() < 1e-12);

        assert_eq!(
            pid.try_update(f64::NAN, 0.1).unwrap_err(),
            "error must be finite"
        );
        assert_eq!(
            pid.try_update(f64::INFINITY, 0.1).unwrap_err(),
            "error must be finite"
        );
        assert_eq!(
            pid.try_update(2.0, f64::NAN).unwrap_err(),
            "dt must be finite and non-negative"
        );
        assert_eq!(
            pid.try_update(2.0, -0.05).unwrap_err(),
            "dt must be finite and non-negative"
        );

        // Infallible update also holds integral without poisoning state.
        let held = pid.update(f64::NAN, 0.1);
        assert!((held - 0.1).abs() < 1e-12, "held={held}");
        assert!((pid.integral() - 0.2).abs() < 1e-12);

        // Next valid update continues smoothly from integral=0.2, prev_error=Some(2.0).
        let recovered = pid.try_update(2.0, 0.1).expect("valid recovery update");
        assert!((recovered - (2.0 + 0.5 * 0.4)).abs() < 1e-12);
    }
}
