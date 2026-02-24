// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

//! Generic PID controller with anti-windup clamping.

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
    pub fn new(kp: f64, ki: f64, kd: f64, output_min: f64, output_max: f64) -> Self {
        let integral_max = if ki.abs() > 1e-15 {
            (output_max - output_min) / ki
        } else {
            f64::MAX
        };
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

    pub fn reset(&mut self) {
        self.integral = 0.0;
        self.prev_error = 0.0;
    }

    pub fn integral(&self) -> f64 {
        self.integral
    }
}

#[cfg(test)]
mod tests {
    use super::*;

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
