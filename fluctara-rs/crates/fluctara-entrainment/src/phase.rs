// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Phase

use crate::target::FrequencyTarget;

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum PhaseKind {
    Induction,
    Deepening,
    Main,
    Transition,
    Emergence,
}

impl PhaseKind {
    pub fn name(self) -> &'static str {
        match self {
            Self::Induction => "induction",
            Self::Deepening => "deepening",
            Self::Main => "main",
            Self::Transition => "transition",
            Self::Emergence => "emergence",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum TransitionStyle {
    Instant,
    Linear,
    Stepped {
        steps: u32,
    },
    /// Sigmoid (logistic) ramp — perceptually smooth, no jarring edges.
    /// `steepness` controls how sharp the S-curve is (6.0 = gentle, 12.0 = sharp).
    Sigmoid {
        steepness: f64,
    },
}

#[derive(Debug, Clone)]
pub struct ProtocolPhase {
    pub name: &'static str,
    pub kind: PhaseKind,
    pub duration_s: f64,
    pub target: FrequencyTarget,
    pub volume: f64,
    pub transition: TransitionStyle,
}

impl ProtocolPhase {
    pub fn new(
        name: &'static str,
        kind: PhaseKind,
        duration_s: f64,
        target: FrequencyTarget,
    ) -> Self {
        Self {
            name,
            kind,
            duration_s,
            target,
            volume: 0.7,
            transition: TransitionStyle::Linear,
        }
    }

    /// Interpolation factor for transition from previous phase.
    /// Returns 0.0 at phase start, 1.0 when transition complete.
    pub fn transition_factor(&self, elapsed_s: f64, transition_time_s: f64) -> f64 {
        if transition_time_s <= 0.0 || elapsed_s >= transition_time_s {
            return 1.0;
        }
        let t = (elapsed_s / transition_time_s).clamp(0.0, 1.0);
        match self.transition {
            TransitionStyle::Instant => 1.0,
            TransitionStyle::Linear => t,
            TransitionStyle::Stepped { steps } => {
                let s = steps.max(1) as f64;
                (t * s).floor() / s
            }
            TransitionStyle::Sigmoid { steepness } => 1.0 / (1.0 + (-steepness * (t - 0.5)).exp()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::target::BrainwaveBand;

    fn alpha_phase() -> ProtocolPhase {
        ProtocolPhase::new(
            "test",
            PhaseKind::Main,
            300.0,
            FrequencyTarget::from_band(BrainwaveBand::Alpha),
        )
    }

    #[test]
    fn default_volume_and_transition() {
        let p = alpha_phase();
        assert_eq!(p.volume, 0.7);
        assert_eq!(p.transition, TransitionStyle::Linear);
    }

    #[test]
    fn linear_transition() {
        let p = alpha_phase();
        assert!((p.transition_factor(0.0, 10.0)).abs() < 1e-10);
        assert!((p.transition_factor(5.0, 10.0) - 0.5).abs() < 1e-10);
        assert!((p.transition_factor(10.0, 10.0) - 1.0).abs() < 1e-10);
        assert!((p.transition_factor(15.0, 10.0) - 1.0).abs() < 1e-10);
    }

    #[test]
    fn instant_transition() {
        let mut p = alpha_phase();
        p.transition = TransitionStyle::Instant;
        assert!((p.transition_factor(0.0, 10.0) - 1.0).abs() < 1e-10);
    }

    #[test]
    fn stepped_transition() {
        let mut p = alpha_phase();
        p.transition = TransitionStyle::Stepped { steps: 4 };
        assert!((p.transition_factor(0.0, 10.0)).abs() < 1e-10);
        assert!((p.transition_factor(3.0, 10.0) - 0.25).abs() < 1e-10);
        assert!((p.transition_factor(5.0, 10.0) - 0.5).abs() < 1e-10);
        assert!((p.transition_factor(8.0, 10.0) - 0.75).abs() < 1e-10);
    }

    #[test]
    fn sigmoid_transition() {
        let mut p = alpha_phase();
        p.transition = TransitionStyle::Sigmoid { steepness: 10.0 };
        let at_start = p.transition_factor(0.0, 10.0);
        let at_mid = p.transition_factor(5.0, 10.0);
        let at_end = p.transition_factor(10.0, 10.0);
        // Sigmoid: ~0 at start, 0.5 at midpoint, ~1 at end
        assert!(at_start < 0.01, "sigmoid start={at_start}");
        assert!((at_mid - 0.5).abs() < 0.01, "sigmoid mid={at_mid}");
        assert!(at_end > 0.99, "sigmoid end={at_end}");
    }

    #[test]
    fn sigmoid_monotonically_increasing() {
        let mut p = alpha_phase();
        p.transition = TransitionStyle::Sigmoid { steepness: 8.0 };
        let mut prev = 0.0;
        for i in 0..=100 {
            let t = i as f64 * 0.1; // 0 to 10
            let val = p.transition_factor(t, 10.0);
            assert!(
                val >= prev - 1e-10,
                "sigmoid must be monotonic at t={t}: {val} < {prev}"
            );
            prev = val;
        }
    }

    #[test]
    fn sigmoid_gentle_vs_sharp() {
        let mut p = alpha_phase();
        // Gentle sigmoid at quarter-point
        p.transition = TransitionStyle::Sigmoid { steepness: 4.0 };
        let gentle = p.transition_factor(2.5, 10.0);
        // Sharp sigmoid at quarter-point
        p.transition = TransitionStyle::Sigmoid { steepness: 20.0 };
        let sharp = p.transition_factor(2.5, 10.0);
        // Sharp sigmoid should be closer to 0 at t=0.25 (still in "flat" region)
        assert!(
            sharp < gentle,
            "sharp={sharp} should be < gentle={gentle} at 25%"
        );
    }

    #[test]
    fn zero_transition_time() {
        let p = alpha_phase();
        assert!((p.transition_factor(0.0, 0.0) - 1.0).abs() < 1e-10);
    }

    #[test]
    fn phase_kind_names() {
        assert_eq!(PhaseKind::Induction.name(), "induction");
        assert_eq!(PhaseKind::Emergence.name(), "emergence");
    }
}
