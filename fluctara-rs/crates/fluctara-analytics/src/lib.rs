// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lib

//! Deterministic analytics primitives used by Fluctara services.
//!
//! The modules cover correlation, distributions, differential-privacy helpers,
//! federated aggregation, sensor fusion, temporal summaries, wellness scores,
//! and an astronomy/astrology compatibility surface. Input units and valid
//! ranges are defined by each module; bare `f64` values are not converted or
//! calibrated implicitly.
//!
//! Results are numerical summaries, not causal conclusions, diagnoses, or
//! evidence that a programme produced an outcome. Callers remain responsible
//! for data quality, missingness, provenance, privacy-budget accounting, and
//! whether a statistic is appropriate for the population under study.

// This crate measures zero undocumented public items, so the ratchet becomes a
// denial here: a scope that reaches zero closes permanently rather than staying
// a figure someone has to re-check.
#![deny(missing_docs)]

pub mod astrology;
/// Bounded randomisation, deterministic draw, and WCLS numerical kernels.
pub mod causal;
pub mod correlation;
pub mod distributions;
pub mod dp;
/// Ephemeris computation and astronomy-facing primitives.
pub mod ephemeris;
/// Versioned ephemeris input data and lookup helpers.
pub mod ephemeris_data;
pub mod federated;
pub mod fusion;
pub mod temporal;
pub mod wellness;

pub use federated::{FederatedAggregator, ProtocolWeights};
