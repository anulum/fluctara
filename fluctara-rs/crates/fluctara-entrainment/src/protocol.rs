// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

use crate::phase::{PhaseKind, ProtocolPhase, TransitionStyle};
use crate::target::{BrainwaveBand, FrequencyTarget};

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum ProtocolCategory {
    Sleep,
    Focus,
    Meditation,
    Relaxation,
    Energy,
    Creativity,
    Healing,
}

impl ProtocolCategory {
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
pub struct Protocol {
    pub id: &'static str,
    pub name: &'static str,
    pub category: ProtocolCategory,
    pub phases: Vec<ProtocolPhase>,
    pub transition_time_s: f64,
}

impl Protocol {
    pub fn total_duration_s(&self) -> f64 {
        self.phases.iter().map(|p| p.duration_s).sum()
    }

    pub fn phase_count(&self) -> usize {
        self.phases.len()
    }
}

fn ft(band: BrainwaveBand, hz: f64, carrier: f64) -> FrequencyTarget {
    FrequencyTarget::new(band, hz, carrier)
}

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
