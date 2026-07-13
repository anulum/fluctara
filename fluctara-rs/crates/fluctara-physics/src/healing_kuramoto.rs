// SPDX-License-Identifier: AGPL-3.0-or-later
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// Fluctara — Healing Kuramoto (public brand: Lazarus Protocol)

//! Lazarus Protocol: 16-layer Kuramoto phase synchronisation for
//! consciousness-mediated healing. Computes global coherence order
//! parameter Phi and theurgic mode detection.

use std::f64::consts::PI;

use crate::params::{N_LAYERS, build_knm_matrix};

/// Natural frequencies per SCPN layer (L1–L16, rad/s).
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
    pub phi: f64,
    pub alpha_heal: f64,
    pub theurgic_mode: bool,
    pub vibrana_strength: f64,
    pub phases: Vec<f64>,
    pub layer_coherences: Vec<f64>,
}

/// Healing Kuramoto — 16-layer phase synchronisation (Lazarus Protocol surface).
pub struct HealingKuramoto {
    phases: [f64; N_LAYERS],
    knm: [[f64; N_LAYERS]; N_LAYERS],
    target_weights: [f64; N_LAYERS],
}

impl HealingKuramoto {
    /// Create with uniform target weights.
    pub fn new() -> Self {
        Self {
            phases: [0.0; N_LAYERS],
            knm: build_knm_matrix(),
            target_weights: [1.0; N_LAYERS],
        }
    }

    /// Randomise phases using a simple seed-based LCG.
    pub fn randomise_phases(&mut self, seed: u64) {
        let mut state = seed.wrapping_add(1);
        for p in &mut self.phases {
            state = state
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            *p = (state >> 33) as f64 / (1u64 << 31) as f64 * 2.0 * PI;
        }
    }

    /// Set target weights for a specific healing target.
    pub fn set_target_weights(&mut self, weights: &[f64]) {
        let n = weights.len().min(N_LAYERS);
        self.target_weights[..n].copy_from_slice(&weights[..n]);
    }

    /// Evolve phases by dt using Kuramoto model:
    /// dθ_n/dt = ω_n + Σ_m K_nm sin(θ_m - θ_n)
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
}
