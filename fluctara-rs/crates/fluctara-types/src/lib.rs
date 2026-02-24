// ─────────────────────────────────────────────────────────────────────
// Fluctara Engine — Fluctara Engine Types
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// License: GNU AGPL v3 | Commercial licensing available
// ─────────────────────────────────────────────────────────────────────
//! Type definitions, configuration, and error hierarchy for the
//! Fluctara Engine — the real-time safety gate for Director-Class AI.

pub mod config;
pub mod error;
pub mod score;

pub use config::FluctaraConfig;
pub use error::{FluctaraError, FluctaraResult};
pub use score::{CoherenceScore, ReviewResult, StreamSession, TokenEvent};
