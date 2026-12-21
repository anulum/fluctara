// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Consciousness Gate

//! Experimental numerical models for TCBO, PGBO, and persistent topology.
//!
//! These modules compute research-model states and Vietoris–Rips persistence
//! summaries from numeric inputs. Dimensions, parameter meanings, and update
//! rules are local to each model; no sensor acquisition, unit inference, or
//! subject identification occurs here.
//!
//! The word “consciousness” names the research domain. Outputs do not detect,
//! measure, prove, or clinically classify consciousness, wellbeing, or any
//! biological state. External scientific validation and appropriately qualified
//! measurements are required before attaching such interpretations.

#![deny(missing_docs)]

/// Phase→geometry bridge operator: phase gradients to a drive vector and a metric perturbation.
pub mod pgbo;
/// Topological consciousness boundary observable (TCBO): the H1 persistence of delay-embedded
/// phases as a score `p_h1`, and the PI controller that drives a coupling gain from its deficit.
pub mod tcbo;
/// Exact Vietoris–Rips persistent homology in degrees 0 and 1 of a Euclidean point cloud.
pub mod vietoris_rips;

pub use pgbo::{PGBOConfig, PGBOEngine};
pub use tcbo::{TCBOConfig, TCBOController, TCBOControllerConfig, TCBOObserver};
pub use vietoris_rips::{
    DEFAULT_LIVE_SUBSAMPLE_MAX, DEFAULT_TOPOLOGY_BUDGET_MS, MAX_LIVE_SUBSAMPLE_MAX, PersistenceBar,
    PersistenceDiagram, PersistencePair, TopologicalSummary, persistent_entropy,
    vietoris_rips_persistence, vietoris_rips_summary_budgeted,
};
