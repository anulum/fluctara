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
    prev_error: f64,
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
    /// over an infinite span), the integral is not clamped. `output_min` must not exceed `output_max`
    /// and neither may be NaN, or [`Self::update`] panics on its output clamp; the Python
    /// constructor refuses such a range.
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
            prev_error: 0.0,
            output_min,
            output_max,
            integral_max,
        }
    }

    /// Compute PID output for a given error and timestep dt (seconds).
    pub fn update(&mut self, error: f64, dt: f64) -> f64 {
        if dt <= 0.0 {
            return 0.0;
        }

        self.integral += error * dt;
        // Anti-windup: clamp integral
        self.integral = self.integral.clamp(-self.integral_max, self.integral_max);

        let derivative = (error - self.prev_error) / dt;
        self.prev_error = error;

        let output = self.kp * error + self.ki * self.integral + self.kd * derivative;
        output.clamp(self.output_min, self.output_max)
    }

    /// Clear the integral and the previous error, as for a new session.
    pub fn reset(&mut self) {
        self.integral = 0.0;
        self.prev_error = 0.0;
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
}
