// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Fluctara Engine Core Engine

//! Text-scoring, gating, prediction, and knowledge-store orchestration.
//!
//! The core combines heuristic or caller-provided NLI and knowledge callbacks
//! with bounded session scoring. The in-memory implementations are process-local
//! and are not durable databases. External backends define their own latency,
//! availability, privacy, and trust boundaries.
//!
//! “Safety” in API names refers to configured software score gates. It is not a
//! medical, semantic, factual, or actuator-safety certification. Invalid
//! configuration is reported through `fluctara_types::FluctaraError`; callers
//! must still validate external evidence and handle unavailable dependencies.

// This crate measures zero undocumented public items, so the ratchet becomes a
// denial here: a scope that reaches zero closes permanently rather than staying
// a figure someone has to re-check.
#![deny(missing_docs)]
#![forbid(unsafe_code)]

pub mod bayesian;
pub mod kernel;
pub mod knowledge;
pub mod nli;
pub mod predictor;
pub mod scorer;

pub use kernel::{SafetyKernel, StreamingKernel};
pub use knowledge::{GroundTruthStore, InMemoryKnowledge};
pub use nli::{HeuristicNli, NliBackend};
pub use scorer::CoherenceScorer;
