// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Fluctara Engine Types

//! Shared configuration, error, score, frame, and scientific-time contracts.
//!
//! [`frame`] and [`time`] define versioned provenance-bearing interchange data;
//! the older score/session types remain compatibility contracts for the text
//! engine. Validation enforces structural invariants, bounds, finite values, and
//! declared time/source relationships. It does not qualify the originating
//! sensor, calibration, consent, inference, or scientific interpretation.
//!
//! Fallible APIs use [`FluctaraResult`] and [`FluctaraError`]. Serialized schema
//! identifiers and conservative legacy adapters are the compatibility boundary;
//! synthetic timestamps cannot be relabelled as device measurements.

pub mod config;
pub mod error;
pub mod frame;
pub mod score;
pub mod time;

pub use config::FluctaraConfig;
pub use error::{FluctaraError, FluctaraResult};
pub use score::{CoherenceScore, ReviewResult, StreamSession, TokenEvent};
