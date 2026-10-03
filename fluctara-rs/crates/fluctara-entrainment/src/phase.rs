// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Phase

//! Timed segments and unvalidated frequency curves.

use crate::target::FrequencyTarget;

#[derive(Debug, Clone, Copy, PartialEq)]
/// Descriptive segment role; the runner does not branch on this label.
pub enum PhaseKind {
    /// Opening segment.
    Induction,
    /// Continuation segment.
    Deepening,
    /// Main segment.
    Main,
    /// Bridge segment.
    Transition,
    /// Closing segment.
    Emergence,
}

impl PhaseKind {
    /// Borrow the static lowercase role name.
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
/// Frequency interpolation curve; gain is not interpolated.
///
/// Parameters are unvalidated.
pub enum TransitionStyle {
    /// Use the current target immediately, including at elapsed zero.
    Instant,
    /// Use elapsed/transition time clamped to `[0,1]` before the endpoint.
    Linear,
    /// Round the linear factor down to equally spaced steps.
    Stepped {
        /// Step count; zero is treated as one.
        steps: u32,
    },
    /// Logistic factor 1 / (1 + exp(-steepness * (t - 0.5))).
    /// Interior endpoints are not normalised to zero/one.
    Sigmoid {
        /// Logistic slope; positive rises, zero remains 0.5 before the endpoint.
        steepness: f64,
    },
}

#[derive(Debug, Clone)]
/// Caller-defined timed segment with a target and transition style.
///
/// Fields are unvalidated. Runners expect finite positive duration, finite
/// frequencies and gain appropriate for the downstream renderer.
pub struct ProtocolPhase {
    /// Borrowed static segment label.
    pub name: &'static str,
    /// Descriptive role, without state-machine effects.
    pub kind: PhaseKind,
    /// Duration in seconds; caller must supply a finite positive value.
    pub duration_s: f64,
    /// Declared target for frequency interpolation.
    pub target: FrequencyTarget,
    /// Unvalidated gain, copied directly into snapshots without a ramp.
    pub volume: f64,
    /// Frequency curve applied on entry into this segment.
    pub transition: TransitionStyle,
}

impl ProtocolPhase {
    /// Store segment inputs verbatim with volume 0.7 and Linear transition.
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

    /// Return the frequency interpolation factor for elapsed seconds.
    ///
    /// Return one first if transition time is nonpositive or elapsed reaches
    /// it. Otherwise clamp elapsed/time to `[0,1]` and evaluate the curve.
    /// Linear/stepped start at zero; Instant starts at one. Logistic is not
    /// endpoint-normalised and its forced endpoint can jump. No finiteness
    /// check is performed; negative steepness reverses the interior curve.
    ///
    /// ```
    /// use fluctara_entrainment::{BrainwaveBand, FrequencyTarget, PhaseKind,
    ///     ProtocolPhase, TransitionStyle};
    /// let mut phase = ProtocolPhase::new("bridge", PhaseKind::Transition, 30.0,
    ///     FrequencyTarget::from_band(BrainwaveBand::Alpha));
    /// assert_eq!(phase.transition_factor(5.0, 10.0), 0.5);
    /// phase.transition = TransitionStyle::Stepped { steps: 4 };
    /// assert_eq!(phase.transition_factor(3.0, 10.0), 0.25);
    /// phase.transition = TransitionStyle::Sigmoid { steepness: 0.0 };
    /// assert_eq!(phase.transition_factor(0.0, 10.0), 0.5);
    /// assert_eq!(phase.transition_factor(10.0, 10.0), 1.0);
    /// assert_eq!(phase.transition_factor(0.0, 0.0), 1.0);
    /// ```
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
