// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lib

//! Deterministic closed-loop controllers and adaptation state.
//!
//! PID control, rule evaluation, session transitions, and biometric-to-audio
//! mappings operate on caller-supplied numeric observations. The crate does not
//! acquire sensors, infer units, establish clock alignment, calibrate a device,
//! or deliver actuator output. Callers own sampling intervals, freshness and
//! missing-data policy, output clamps, hardware limits, and emergency-stop
//! behavior.
//!
//! A controller state or mapped audio parameter is an algorithmic result, not a
//! physiological safety determination or evidence of an intervention effect.

pub mod adaptation;
pub mod mapper;
pub mod pid;
pub mod state;

pub use adaptation::{AdaptationRule, AdaptationRuleEvaluator, Condition, RuleOutcome};
pub use mapper::{AudioParams, BiometricSnapshot, BiometricToAudioMapper};
pub use pid::PidController;
pub use state::{SessionState, SessionStateMachine};
