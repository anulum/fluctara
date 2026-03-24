// ─────────────────────────────────────────────────────────────────────
// Fluctara Engine — Fluctara Engine Core Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// License: GNU AGPL v3 | Commercial licensing available
// ─────────────────────────────────────────────────────────────────────
//! Core scoring engine, token gating, and safety kernel for
//! real-time AI output verification.
//!
//! The entire hot path (scoring + gating) must complete in ≤50ms
//! as specified in the Fluctara Prevention Protocols §2.2.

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
