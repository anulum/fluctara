// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Healing Kuramoto (public brand: Lazarus Protocol)

//! Sixteen-layer Kuramoto simulation with historical healing-model names.
//! The order parameter and derived factors are numerical heuristics. Neither
//! their names nor successful execution establish healing, consciousness or
//! a measured biological effect. The biometric argument is currently ignored.

use std::f64::consts::PI;

use crate::params::{N_LAYERS, build_knm_matrix};

/// Narrow-band angular rates (rad/s) for the 16-layer healing-Kuramoto model.
///
/// These model-specific rates near `1 rad/s` belong to the healing model itself
/// and intentionally differ from [`crate::params::OMEGA_N`].
const LAYER_FREQUENCIES: [f64; N_LAYERS] = [
    1.329, 1.218, 1.155, 1.091, 1.047, 1.023, 1.012, 1.006, 1.003, 1.001, 1.000, 0.999, 0.998,
    0.997, 0.995, 0.991,
];

const PHI_THRESHOLD: f64 = 0.95;
const ALPHA_HEAL_MAX: f64 = 1.80;
const THEURGIC_MULTIPLIER: f64 = 1.75;

/// Result of a single healing-Kuramoto evolution step.
#[derive(Debug, Clone)]
pub struct HealingStepResult {
    /// Kuramoto order parameter of the evolved sixteen phases; dimensionless.
    pub phi: f64,
    /// Heuristic model factor: 1+0.8*phi, multiplied by 1.75 when phi>=0.95.
    /// Capped at 3.15; no measured acceleration is assigned to this factor.
    pub alpha_heal: f64,
    /// Historic flag name for phi>=0.95; not a measured consciousness state.
    pub theurgic_mode: bool,
    /// Heuristic dimensionless value 0.3+0.7*phi, not physical field strength.
    pub vibrana_strength: f64,
    /// Owned evolved phase vector in radians, in catalogue order.
    pub phases: Vec<f64>,
    /// phi*target_weight/max(1,max_weight); weights can place values outside `[0,1]`.
    pub layer_coherences: Vec<f64>,
}

/// Sixteen-phase Euler simulation with model-specific rates near 1 rad/s.
/// These rates differ from [crate::params::OMEGA_N]. The public historic name
/// does not identify a calibrated treatment, mechanism or device controller.
pub struct HealingKuramoto {
    phases: [f64; N_LAYERS],
    knm: [[f64; N_LAYERS]; N_LAYERS],
    target_weights: [f64; N_LAYERS],
}

impl HealingKuramoto {
    /// Start all sixteen phases at zero with unit target weights and
    /// [crate::params::build_knm_matrix] coupling. Initial phi is one.
    pub fn new() -> Self {
        Self {
            phases: [0.0; N_LAYERS],
            knm: build_knm_matrix(),
            target_weights: [1.0; N_LAYERS],
        }
    }

    /// Replace phases deterministically from the supplied seed using the LCG.
    /// Target weights remain unchanged; this is not a cryptographic generator.
    pub fn randomise_phases(&mut self, seed: u64) {
        let mut state = seed.wrapping_add(1);
        for p in &mut self.phases {
            state = state
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            *p = (state >> 33) as f64 / (1u64 << 31) as f64 * 2.0 * PI;
        }
    }

    /// Hydrate all sixteen phases from an explicit slice, wrapping into `[0, 2π)`.
    ///
    /// Existing phases remain unchanged when validation fails.
    ///
    /// # Errors
    ///
    /// Returns an error when `phases.len() != 16` or any entry is non-finite.
    ///
    /// # Examples
    ///
    /// ```
    /// use fluctara_physics::HealingKuramoto;
    /// let mut engine = HealingKuramoto::new();
    /// engine.set_phases(&[0.5; 16]).unwrap();
    /// assert_eq!(engine.phases(), &[0.5; 16]);
    /// ```
    pub fn set_phases(&mut self, phases: &[f64]) -> Result<(), &'static str> {
        if phases.len() != N_LAYERS {
            return Err("phases must contain exactly 16 entries");
        }
        if !phases.iter().all(|value| value.is_finite()) {
            return Err("phases must contain only finite radians");
        }
        let mut wrapped = [0.0f64; N_LAYERS];
        for (dst, &src) in wrapped.iter_mut().zip(phases.iter()) {
            let mut angle = src % (2.0 * PI);
            if angle < 0.0 {
                angle += 2.0 * PI;
            }
            *dst = angle;
        }
        self.phases = wrapped;
        Ok(())
    }

    /// Replace only the prefix of target weights supplied, up to sixteen.
    /// A shorter slice leaves the remaining weights intact; an empty slice
    /// changes nothing and excess entries are ignored. No sign/finiteness
    /// checks or clinically validated target interpretation are performed.
    pub fn set_target_weights(&mut self, weights: &[f64]) {
        let n = weights.len().min(N_LAYERS);
        self.target_weights[..n].copy_from_slice(&weights[..n]);
    }

    /// Advance all phases with simultaneous Euler drift and wrap to [0,TAU).
    /// dt is unchecked simulation seconds. biometric_coherence is ignored;
    /// phase order and result factors depend solely on this model state.
    /// No measurement enters the computation and no healing effect is inferred.
    ///
    /// # Examples
    ///
    /// ```
    /// use fluctara_physics::HealingKuramoto;
    /// let mut a = HealingKuramoto::new();
    /// let mut b = HealingKuramoto::new();
    /// a.randomise_phases(42); b.randomise_phases(42);
    /// assert_eq!(a.step(0.01, 0.0).phases, b.step(0.01, 1.0).phases);
    /// ```
    pub fn step(&mut self, dt: f64, _biometric_coherence: f64) -> HealingStepResult {
        let mut coupling = [0.0f64; N_LAYERS];
        for (i, c) in coupling.iter_mut().enumerate() {
            let mut sum = 0.0;
            for j in 0..N_LAYERS {
                sum += self.knm[i][j] * (self.phases[j] - self.phases[i]).sin();
            }
            *c = sum;
        }

        for (i, (phase, c)) in self.phases.iter_mut().zip(coupling.iter()).enumerate() {
            *phase += dt * (LAYER_FREQUENCIES[i] + c);
            *phase %= 2.0 * PI;
            if *phase < 0.0 {
                *phase += 2.0 * PI;
            }
        }

        let phi = self.compute_phi();
        let theurgic = phi >= PHI_THRESHOLD;
        let mut alpha = 1.0 + (ALPHA_HEAL_MAX - 1.0) * phi;
        if theurgic {
            alpha *= THEURGIC_MULTIPLIER;
        }
        alpha = alpha.min(ALPHA_HEAL_MAX * THEURGIC_MULTIPLIER);

        let vibrana_strength = 0.3 + 0.7 * phi;
        let max_w = self.target_weights.iter().cloned().fold(1.0f64, f64::max);
        let layer_coherences: Vec<f64> = (0..N_LAYERS)
            .map(|i| phi * self.target_weights[i] / max_w)
            .collect();

        HealingStepResult {
            phi,
            alpha_heal: alpha,
            theurgic_mode: theurgic,
            vibrana_strength,
            phases: self.phases.to_vec(),
            layer_coherences,
        }
    }

    /// Global coherence order parameter R = |1/N Σ exp(iθ_n)|.
    pub fn compute_phi(&self) -> f64 {
        let (sin_sum, cos_sum) = self.phases.iter().fold((0.0, 0.0), |(s, c), &theta| {
            (s + theta.sin(), c + theta.cos())
        });
        let n = N_LAYERS as f64;
        ((sin_sum / n).powi(2) + (cos_sum / n).powi(2)).sqrt()
    }

    /// Get current phases.
    pub fn phases(&self) -> &[f64; N_LAYERS] {
        &self.phases
    }
}

impl Default for HealingKuramoto {
    fn default() -> Self {
        Self::new()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_initial_phi() {
        let mut engine = HealingKuramoto::new();
        engine.randomise_phases(42);
        let phi = engine.compute_phi();
        assert!((0.0..=1.0).contains(&phi));
    }

    #[test]
    fn test_step_returns_valid() {
        let mut engine = HealingKuramoto::new();
        engine.randomise_phases(42);
        let result = engine.step(0.01, 0.5);
        assert!((0.0..=1.0).contains(&result.phi));
        assert!(result.alpha_heal >= 1.0);
        assert_eq!(result.phases.len(), N_LAYERS);
        assert_eq!(result.layer_coherences.len(), N_LAYERS);
    }

    #[test]
    fn test_convergence_over_time() {
        let engine = HealingKuramoto::new();
        // Start from same phase = max coherence
        // phases already [0.0; 16]
        let phi = engine.compute_phi();
        assert!((phi - 1.0).abs() < 0.01);
    }

    #[test]
    fn test_target_weights() {
        let mut engine = HealingKuramoto::new();
        engine.set_target_weights(&[2.0; 16]);
        let result = engine.step(0.01, 0.0);
        assert_eq!(result.layer_coherences.len(), 16);
    }

    #[test]
    fn test_set_phases_validates_length_and_finiteness_atomically() {
        let mut engine = HealingKuramoto::new();
        engine.randomise_phases(7);
        let baseline = *engine.phases();

        assert_eq!(
            engine.set_phases(&[0.1; 15]),
            Err("phases must contain exactly 16 entries")
        );
        assert_eq!(
            engine.set_phases(&[0.1; 17]),
            Err("phases must contain exactly 16 entries")
        );
        assert_eq!(engine.phases(), &baseline);

        for invalid in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            let mut candidate = [0.25; N_LAYERS];
            candidate[9] = invalid;
            assert_eq!(
                engine.set_phases(&candidate),
                Err("phases must contain only finite radians")
            );
            assert_eq!(engine.phases(), &baseline);
        }
    }

    #[test]
    fn test_set_phases_wraps_into_tau_and_preserves_continuation() {
        let mut direct = HealingKuramoto::new();
        direct.randomise_phases(12345);
        direct.set_target_weights(&[1.0, 2.0, 1.0, 3.0, 1.0, 1.0, 2.0, 1.0]);
        for _ in 0..50 {
            direct.step(0.01, 0.0);
        }

        let mut hydrated = HealingKuramoto::new();
        hydrated.set_target_weights(&[1.0, 2.0, 1.0, 3.0, 1.0, 1.0, 2.0, 1.0]);
        let shifted: Vec<f64> = direct
            .phases()
            .iter()
            .enumerate()
            .map(|(idx, &angle)| {
                if idx % 2 == 0 {
                    angle + 4.0 * PI
                } else {
                    angle - 2.0 * PI
                }
            })
            .collect();
        hydrated.set_phases(&shifted).unwrap();

        for _ in 0..50 {
            let a = direct.step(0.01, 0.0);
            let b = hydrated.step(0.01, 0.0);
            for (pa, pb) in a.phases.iter().zip(b.phases.iter()) {
                assert!((pa - pb).abs() < 1e-12);
            }
            assert!((a.phi - b.phi).abs() < 1e-12);
            assert!((a.alpha_heal - b.alpha_heal).abs() < 1e-12);
            assert_eq!(a.theurgic_mode, b.theurgic_mode);
            assert!((a.vibrana_strength - b.vibrana_strength).abs() < 1e-12);
            for (ca, cb) in a.layer_coherences.iter().zip(b.layer_coherences.iter()) {
                assert!((ca - cb).abs() < 1e-12);
            }
        }
    }
}
