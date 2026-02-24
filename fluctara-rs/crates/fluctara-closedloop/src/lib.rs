// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

//! Closed-loop biometric feedback: PID control, session state, adaptation rules, audio mapping.

pub mod adaptation;
pub mod mapper;
pub mod pid;
pub mod state;

pub use adaptation::{AdaptationEngine, AdaptationRule, Condition, RuleOutcome};
pub use mapper::{AudioParams, BiometricSnapshot, BiometricToAudioMapper};
pub use pid::PidController;
pub use state::{SessionState, SessionStateMachine};
