// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Protocol

//! Owned protocol data and descriptive catalogue constructors.

use crate::phase::{PhaseKind, ProtocolPhase, TransitionStyle};
use crate::target::{BrainwaveBand, FrequencyTarget};

#[derive(Debug, Clone, Copy, PartialEq)]
/// Descriptive catalogue category, without efficacy or clinical qualification.
pub enum ProtocolCategory {
    /// Sleep-labelled catalogue.
    Sleep,
    /// Focus-labelled catalogue.
    Focus,
    /// Meditation-labelled catalogue.
    Meditation,
    /// Relaxation-labelled catalogue.
    Relaxation,
    /// Energy-labelled catalogue.
    Energy,
    /// Creativity-labelled catalogue.
    Creativity,
    /// Reserved label; no shipped preset uses it and no medical qualification is implied.
    Healing,
}

impl ProtocolCategory {
    /// Borrow the static lowercase category name.
    pub fn name(self) -> &'static str {
        match self {
            Self::Sleep => "sleep",
            Self::Focus => "focus",
            Self::Meditation => "meditation",
            Self::Relaxation => "relaxation",
            Self::Energy => "energy",
            Self::Creativity => "creativity",
            Self::Healing => "healing",
        }
    }
}

#[derive(Debug, Clone)]
/// Owned unvalidated phases with a shared frequency transition duration.
///
/// For `crate::ProtocolRunner`, supply a nonempty sequence, finite positive
/// phase durations and finite target/transition values suitable for the consumer.
/// Names and categories describe catalogue intent, not measured outcomes.
pub struct Protocol {
    /// Borrowed static catalogue identifier.
    pub id: &'static str,
    /// Borrowed static display name.
    pub name: &'static str,
    /// Descriptive category.
    pub category: ProtocolCategory,
    /// Owned ordered sequence; empty is representable but cannot be snapshotted after start.
    pub phases: Vec<ProtocolPhase>,
    /// Shared entry transition duration in seconds; nonpositive switches immediately.
    pub transition_time_s: f64,
}

impl Protocol {
    /// Sum phase durations in seconds by ordinary floating-point addition.
    ///
    /// Empty is zero; no validation, finiteness guarantee or overflow check.
    pub fn total_duration_s(&self) -> f64 {
        self.phases.iter().map(|p| p.duration_s).sum()
    }

    /// Count all phases; an empty sequence returns zero.
    pub fn phase_count(&self) -> usize {
        self.phases.len()
    }
}

fn ft(band: BrainwaveBand, hz: f64, carrier: f64) -> FrequencyTarget {
    FrequencyTarget::new(band, hz, carrier)
}

/// Allocate four phases for `deep_sleep`, total 1,680 seconds.
///
/// Beat targets 10→6→2→1 Hz, carrier 136.1 Hz, transition 15 seconds.
/// Every phase uses default volume 0.7 and Linear.
pub fn deep_sleep() -> Protocol {
    Protocol {
        id: "deep_sleep",
        name: "Deep Sleep Induction",
        category: ProtocolCategory::Sleep,
        transition_time_s: 15.0,
        phases: vec![
            ProtocolPhase::new(
                "alpha_descent",
                PhaseKind::Induction,
                180.0,
                ft(BrainwaveBand::Alpha, 10.0, 136.1),
            ),
            ProtocolPhase::new(
                "theta_bridge",
                PhaseKind::Deepening,
                300.0,
                ft(BrainwaveBand::Theta, 6.0, 136.1),
            ),
            ProtocolPhase::new(
                "deep_delta",
                PhaseKind::Main,
                600.0,
                ft(BrainwaveBand::Delta, 2.0, 136.1),
            ),
            ProtocolPhase::new(
                "sustained_delta",
                PhaseKind::Main,
                600.0,
                ft(BrainwaveBand::Delta, 1.0, 136.1),
            ),
        ],
    }
}

/// Allocate four phases for `deep_focus`, total 1,530 seconds.
///
/// Beat targets 6→14→18→10 Hz, carrier 200 Hz, transition 10 seconds.
/// Every phase uses default volume 0.7 and Linear.
pub fn deep_focus() -> Protocol {
    Protocol {
        id: "deep_focus",
        name: "Deep Focus & Flow",
        category: ProtocolCategory::Focus,
        transition_time_s: 10.0,
        phases: vec![
            ProtocolPhase::new(
                "theta_priming",
                PhaseKind::Induction,
                120.0,
                ft(BrainwaveBand::Theta, 6.0, 200.0),
            ),
            ProtocolPhase::new(
                "smr_bridge",
                PhaseKind::Transition,
                90.0,
                ft(BrainwaveBand::Smr, 14.0, 200.0),
            ),
            ProtocolPhase::new(
                "beta_focus",
                PhaseKind::Main,
                1200.0,
                ft(BrainwaveBand::Beta, 18.0, 200.0),
            ),
            ProtocolPhase::new(
                "alpha_return",
                PhaseKind::Emergence,
                120.0,
                ft(BrainwaveBand::Alpha, 10.0, 200.0),
            ),
        ],
    }
}

/// Allocate four phases for `zen_meditation`, total 1,200 seconds.
///
/// Beat targets 10→7→5.5→10 Hz, carrier 136.1 Hz, transition 20 seconds.
/// Every phase uses default volume 0.7 and Linear.
pub fn zen_meditation() -> Protocol {
    Protocol {
        id: "zen_meditation",
        name: "Zen Meditation",
        category: ProtocolCategory::Meditation,
        transition_time_s: 20.0,
        phases: vec![
            ProtocolPhase::new(
                "alpha_settle",
                PhaseKind::Induction,
                180.0,
                ft(BrainwaveBand::Alpha, 10.0, 136.1),
            ),
            ProtocolPhase::new(
                "theta_descent",
                PhaseKind::Deepening,
                240.0,
                ft(BrainwaveBand::Theta, 7.0, 136.1),
            ),
            ProtocolPhase::new(
                "deep_theta",
                PhaseKind::Main,
                600.0,
                ft(BrainwaveBand::Theta, 5.5, 136.1),
            ),
            ProtocolPhase::new(
                "gentle_return",
                PhaseKind::Emergence,
                180.0,
                ft(BrainwaveBand::Alpha, 10.0, 136.1),
            ),
        ],
    }
}

/// Allocate three phases for `instant_calm`, total 600 seconds.
///
/// Beat targets 10→8.5→11 Hz, carrier 174 Hz, transition 10 seconds.
/// Every phase uses default volume 0.7 and Linear.
pub fn instant_calm() -> Protocol {
    Protocol {
        id: "instant_calm",
        name: "Instant Calm",
        category: ProtocolCategory::Relaxation,
        transition_time_s: 10.0,
        phases: vec![
            ProtocolPhase::new(
                "alpha_induction",
                PhaseKind::Induction,
                120.0,
                ft(BrainwaveBand::Alpha, 10.0, 174.0),
            ),
            ProtocolPhase::new(
                "deep_alpha",
                PhaseKind::Main,
                360.0,
                ft(BrainwaveBand::Alpha, 8.5, 174.0),
            ),
            ProtocolPhase::new(
                "emergence",
                PhaseKind::Emergence,
                120.0,
                ft(BrainwaveBand::Alpha, 11.0, 174.0),
            ),
        ],
    }
}

/// Allocate four phases for `morning_energy`, total 840 seconds.
///
/// Beat targets 7→12→20→40 Hz, carrier 200 Hz, transition 8 seconds.
/// Final phase uses volume 0.5/four steps; others use 0.7/Linear.
pub fn morning_energy() -> Protocol {
    Protocol {
        id: "morning_energy",
        name: "Morning Activation",
        category: ProtocolCategory::Energy,
        transition_time_s: 8.0,
        phases: vec![
            ProtocolPhase::new(
                "theta_wake",
                PhaseKind::Induction,
                90.0,
                ft(BrainwaveBand::Theta, 7.0, 200.0),
            ),
            ProtocolPhase::new(
                "alpha_bridge",
                PhaseKind::Transition,
                90.0,
                ft(BrainwaveBand::Alpha, 12.0, 200.0),
            ),
            ProtocolPhase::new(
                "beta_activation",
                PhaseKind::Main,
                480.0,
                ft(BrainwaveBand::Beta, 20.0, 200.0),
            ),
            ProtocolPhase {
                name: "gamma_peak",
                kind: PhaseKind::Main,
                duration_s: 180.0,
                target: ft(BrainwaveBand::Gamma, 40.0, 200.0),
                volume: 0.5,
                transition: TransitionStyle::Stepped { steps: 4 },
            },
        ],
    }
}

/// Allocate four phases for `creative_flow`, total 1,080 seconds.
///
/// Beat targets 10→8→6→10 Hz, carrier 200 Hz, transition 12 seconds.
/// Every phase uses volume 0.7/Linear. The 8 Hz target is labelled Theta,
/// although `BrainwaveBand::from_frequency` classifies exactly 8 Hz as Alpha.
pub fn creative_flow() -> Protocol {
    Protocol {
        id: "creative_flow",
        name: "Creative Flow",
        category: ProtocolCategory::Creativity,
        transition_time_s: 12.0,
        phases: vec![
            ProtocolPhase::new(
                "alpha_settle",
                PhaseKind::Induction,
                120.0,
                ft(BrainwaveBand::Alpha, 10.0, 200.0),
            ),
            ProtocolPhase::new(
                "divergent_theta",
                PhaseKind::Main,
                480.0,
                ft(BrainwaveBand::Theta, 8.0, 200.0),
            ),
            ProtocolPhase::new(
                "deep_creative",
                PhaseKind::Deepening,
                360.0,
                ft(BrainwaveBand::Theta, 6.0, 200.0),
            ),
            ProtocolPhase::new(
                "alpha_return",
                PhaseKind::Emergence,
                120.0,
                ft(BrainwaveBand::Alpha, 10.0, 200.0),
            ),
        ],
    }
}

/// Allocate fresh protocols in order: sleep, focus, meditation, calm, energy, creativity.
///
/// ```
/// use fluctara_entrainment::all_protocols;
/// let protocols = all_protocols();
/// let ids: Vec<_> = protocols.iter().map(|p| p.id).collect();
/// assert_eq!(ids, ["deep_sleep", "deep_focus", "zen_meditation",
///     "instant_calm", "morning_energy", "creative_flow"]);
/// let seconds: Vec<_> = protocols.iter().map(|p| p.total_duration_s()).collect();
/// assert_eq!(seconds, [1680.0, 1530.0, 1200.0, 600.0, 840.0, 1080.0]);
/// ```
pub fn all_protocols() -> Vec<Protocol> {
    vec![
        deep_sleep(),
        deep_focus(),
        zen_meditation(),
        instant_calm(),
        morning_energy(),
        creative_flow(),
    ]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn all_protocols_non_empty() {
        let protos = all_protocols();
        assert_eq!(protos.len(), 6);
        for p in &protos {
            assert!(!p.phases.is_empty());
            assert!(p.total_duration_s() > 0.0);
        }
    }

    #[test]
    fn deep_sleep_structure() {
        let p = deep_sleep();
        assert_eq!(p.id, "deep_sleep");
        assert_eq!(p.category, ProtocolCategory::Sleep);
        assert_eq!(p.phase_count(), 4);
        assert_eq!(p.phases[0].kind, PhaseKind::Induction);
        assert_eq!(p.phases[2].target.band, BrainwaveBand::Delta);
    }

    #[test]
    fn deep_focus_ends_with_emergence() {
        let p = deep_focus();
        assert_eq!(p.phases.last().unwrap().kind, PhaseKind::Emergence);
    }

    #[test]
    fn morning_energy_uses_stepped_gamma() {
        let p = morning_energy();
        let last = p.phases.last().unwrap();
        assert_eq!(last.target.band, BrainwaveBand::Gamma);
        assert!(matches!(last.transition, TransitionStyle::Stepped { .. }));
    }

    #[test]
    fn protocol_categories() {
        let protos = all_protocols();
        let cats: Vec<&str> = protos.iter().map(|p| p.category.name()).collect();
        assert!(cats.contains(&"sleep"));
        assert!(cats.contains(&"focus"));
        assert!(cats.contains(&"meditation"));
    }

    #[test]
    fn total_duration_matches_sum() {
        for p in all_protocols() {
            let sum: f64 = p.phases.iter().map(|ph| ph.duration_s).sum();
            assert!((p.total_duration_s() - sum).abs() < 1e-10);
        }
    }
}
