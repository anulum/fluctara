// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — SCPN Physics Engine

//! Numerical components for experimental SCPN physics models.
//!
//! The crate implements coupled-oscillator, closure, parameter-matrix, SEC
//! functional, and UPDE stepping calculations. Values are dimensionless unless
//! a module or type explicitly assigns a unit. Deterministic seeding controls
//! reproducibility where a model exposes a pseudo-random generator.
//!
//! These are computational hypotheses and approximations. Successful execution
//! does not validate a physical mechanism, biological effect, therapeutic
//! action, stability outside tested parameter ranges, or correspondence with a
//! measured person or device.

#![deny(missing_docs)]

pub mod cgp;
/// Compact zero-`serde_json` RFC 8259 parser for `CompiledKuramotoProgramV1`.
pub mod compact_json;
/// Heterogeneous conduction-delayed Kuramoto-Sakaguchi-PRC stochastic oscillator kernel.
pub mod compiled_kuramoto;
mod exact_float;
pub mod healing_kuramoto;
mod json_cursor;
/// Complex Stuart-Landau multi-organ coupled oscillator network with dual-timescale delays.
pub mod kuramoto_v2;
pub mod l16_closure;
pub mod params;
pub mod sec_functional;
pub mod upde;

pub use compiled_kuramoto::{
    COMPILED_KURAMOTO_MODEL_NAME, COMPILED_KURAMOTO_MODEL_VERSION, COMPILED_KURAMOTO_SCHEMA_V1,
    CompiledDirectedEdge, CompiledKuramotoProgramV1, CompiledKuramotoSnapshot, CompiledKuramotoV1,
    CompiledObjectiveKind, ObservationProjectionLink, OscillatorRole, PrcKind,
    RuntimeSensorObservation, StimulusChannelSpec, StimulusCouplingLink,
};
pub use healing_kuramoto::{HealingKuramoto, HealingStepResult};
pub use kuramoto_v2::{
    COMPILED_KURAMOTO_SCHEMA_V2, COMPILED_KURAMOTO_V2_MODEL_NAME,
    COMPILED_KURAMOTO_V2_MODEL_VERSION, CompiledEdgeV2, CompiledKuramotoProgramV2,
    CompiledKuramotoV2, CompiledKuramotoV2Snapshot, CouplingModeV2, DEFAULT_SLOW_DECIMATION,
    DelayRingKind, MAX_FAST_DELAY_S, MAX_HARMONIC_ORDER, MAX_LIMIT_CYCLE_FORCING_V2,
    MAX_SLOW_DELAY_S, MAX_SLOW_RING_PHASE_STEP_RAD, OscillatorRoleV2,
};
pub use l16_closure::{L16Controller, L16ControllerParams, L16ControllerState, PIState};
pub use params::{LAYER_NAMES, N_LAYERS, OMEGA_N, build_knm_matrix};
pub use sec_functional::{SECFunctional, SECResult};
pub use upde::{SimpleRng, UPDEState, UPDEStepper};
