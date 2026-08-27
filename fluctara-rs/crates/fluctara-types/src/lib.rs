// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Fluctara Engine Types

//! Shared actuation, delivery, configuration, error, score, frame, and time contracts.
//!
//! [`actuation`], [`capability`], [`delivery`], [`evidence_graph`], [`frame`],
//! [`programme_passport`], [`protocol_package`], [`qualification`], and [`time`] define versioned
//! interchange data; the
//! older score/session types remain compatibility contracts for the text engine.
//! Validation enforces structural invariants, bounds, finite values, declared
//! time/source relationships, deterministic actuation schedules, and fail-closed
//! unsupported-modality handling. It does not qualify a sensor, actuator,
//! calibration, consent, inference, human effect, or scientific interpretation.
//!
//! Fallible APIs use [`FluctaraResult`] and [`FluctaraError`]. Serialized schema
//! identifiers and conservative legacy adapters are the compatibility boundary;
//! synthetic timestamps cannot be relabelled as device measurements.

/// Versioned active-emission and acquisition composition contracts.
pub mod active_sensing;
/// Versioned actuation-intent and deterministic intervention-IR contracts.
pub mod actuation;
/// Versioned device-capability discovery and negotiation contracts.
pub mod capability;
pub mod config;
/// Deterministic adapter replay-conformance suites and receipts.
pub mod conformance;
/// Versioned per-channel delivery and synchronisation evidence.
pub mod delivery;
/// Privacy-sovereign edge package-update and selective-disclosure contracts.
pub mod edge_runtime;
/// Versioned smartwatch edge-node and deterministic sync contracts.
pub mod edge_sync;
pub mod error;
/// Versioned non-causal intervention evidence graph revisions.
pub mod evidence_graph;
/// Canonical interoperable signal, event, and feature frame contracts.
pub mod frame;
/// Content-addressed programme passports and completed build manifests.
pub mod programme_passport;
/// Versioned protocol packages and deterministic compilation records.
pub mod protocol_package;
/// Versioned device, measure, actuator, and setup qualification contracts.
pub mod qualification;
pub mod score;
/// Canonical clocks, timestamps, durations, and synchronization contracts.
pub mod time;

pub use config::FluctaraConfig;
pub use error::{FluctaraError, FluctaraResult};
pub use score::{CoherenceScore, ReviewResult, StreamSession, TokenEvent};
