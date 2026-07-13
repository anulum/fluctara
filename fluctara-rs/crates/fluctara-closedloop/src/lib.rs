// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lib

//! Closed-loop biometric feedback: PID control, session state, adaptation rules, audio mapping.

pub mod adaptation;
pub mod mapper;
pub mod pid;
pub mod state;

pub use adaptation::{AdaptationRule, AdaptationRuleEvaluator, Condition, RuleOutcome};
pub use mapper::{AudioParams, BiometricSnapshot, BiometricToAudioMapper};
pub use pid::PidController;
pub use state::{SessionState, SessionStateMachine};
