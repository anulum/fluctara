// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lib

//! EEG-derived Entrainment Verification Score (EVS) calculations.
//!
//! EVS is a bounded algorithmic compatibility/association score derived from
//! caller-supplied spectral observations, a target, configuration, and session
//! baseline. The scorer does not acquire EEG, qualify an electrode setup,
//! establish signal quality, or verify stimulus delivery.
//!
//! Despite the historical name, an EVS value does not prove entrainment,
//! effectiveness, causation, safety, or clinical benefit. Such claims require a
//! separately qualified measurement chain, synchronized delivery receipts,
//! controls, statistical analysis, and claim review.

// This crate measures zero undocumented public items, so the ratchet becomes a
// denial here: a scope that reaches zero closes permanently rather than staying
// a figure someone has to re-check.
#![deny(missing_docs)]

mod config;
mod scorer;
mod snapshot;

pub use config::EVSConfig;
pub use scorer::{
    BASELINE_MAX_EXCESS_KURTOSIS, BASELINE_MIN_CLEAN_FRACTION, EVSScorer, MAX_WINDOW_SAMPLES,
};
pub use snapshot::{BaselineReport, EVSSessionSummary, EVSSnapshot};
