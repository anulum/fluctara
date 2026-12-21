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

#![deny(missing_docs)]

pub mod adaptation;
/// Real-time artifact cleaning gate bridging `fluctara-signal` Online ASR / IMU-RLS into `ClosedLoopAudioEngine`.
pub mod artifact_bridge;
pub mod mapper;
pub mod pid;
/// Unified causal N2/N3 sleep authenticity and micro-arousal veto gate.
/// Comfort and signal-rail supervisor. Optical cutoff is immediate. Audio and haptic
/// grounding takes 3 seconds, and the flight recorder keeps 60 seconds at a 40 ms cadence.
pub mod safety_supervisor;
pub mod sleep_gate;
pub mod state;
/// Allocation-free real-time closed-loop acoustic actuation engine (`SWS PLAS`, `θ–γ PAC`, `0.1 Hz RSA`).
pub mod worklet_engine;

pub use adaptation::{AdaptationRule, AdaptationRuleEvaluator, Condition, RuleOutcome};
pub use artifact_bridge::{ClosedLoopArtifactError, ClosedLoopArtifactGate};
pub use mapper::{AudioParams, BiometricSnapshot, BiometricToAudioMapper};
pub use pid::PidController;
#[cfg(not(target_arch = "wasm32"))]
pub use safety_supervisor::canonical_flight_entry_hash;
pub use safety_supervisor::{
    DEFAULT_FLIGHT_WINDOW_SECONDS, DEFAULT_GROUNDING_RAMP_SECONDS, MAX_FLIGHT_RECORD_ENTRIES,
    PhysiologicalSafetySupervisor, SAFETY_FLIGHT_RECORD_SCHEMA, SAFETY_RECORDER_CADENCE_MS,
    SAFETY_SUPERVISOR_NON_DIAGNOSTIC_NOTICE, SafetyActuatorScales, SafetyFlightRecordEntry,
    SafetyObservation, SafetyResumeDecision, SafetySupervisorConfig, SafetySupervisorState,
    SafetyTriggerReason,
};
pub use sleep_gate::{
    DEFAULT_ALPHA_AROUSAL_RATIO, DEFAULT_AROUSAL_COOLDOWN_SECONDS, DEFAULT_HIGH_BETA_AROUSAL_RATIO,
    DEFAULT_IMU_MOVEMENT_THRESHOLD_G, DEFAULT_MIN_DELTA_TOTAL_RATIO, DEFAULT_MIN_SLOW_WAVE_RMS_UV,
    DEFAULT_MIN_SUSTAINED_N2_N3_SECONDS, SleepCueGate, SleepCueGateConfig, SleepCueGateSnapshot,
    SleepGateVetoReason, SleepStageEstimate,
};
pub use state::{SessionState, SessionStateMachine};
pub use worklet_engine::{
    AudioRouteLatencyProfile, CLOSEDLOOP_TELEMETRY_LEN, ClosedLoopActuationMode,
    ClosedLoopAudioEngine, ClosedLoopEngineError, ClosedLoopTrustGate, GATE_SLEW_SECONDS,
    MAX_STAGED_SENSOR_SAMPLES, MAX_WORKLET_QUANTUM_FRAMES, RR_ARTEFACT_MAX_RELATIVE_DEVIATION,
    RR_BASELINE_WARMUP_BEATS, RR_BASELINE_WINDOW_BEATS, RouteRefusalCode, SWS_PLAS_BURST_SECONDS,
    SWS_PLAS_EDGE_SECONDS, SensorSlotConfig, TIER1_MAX_TOTAL_LATENCY_MS, TrustAdmissionCode,
};
