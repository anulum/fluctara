// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lib

//! Entrainment Verification Score (EVS) — real-time composite score proving
//! audio entrainment effectiveness by correlating target brainwave frequency
//! with actual EEG spectral power.

mod config;
mod scorer;
mod snapshot;

pub use config::EVSConfig;
pub use scorer::EVSScorer;
pub use snapshot::{EVSSessionSummary, EVSSnapshot};
