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

pub mod pgbo;
pub mod tcbo;
pub mod vietoris_rips;

pub use pgbo::{PGBOConfig, PGBOEngine};
pub use tcbo::{TCBOConfig, TCBOController, TCBOControllerConfig, TCBOObserver};
pub use vietoris_rips::{PersistenceDiagram, PersistencePair, vietoris_rips_persistence};
