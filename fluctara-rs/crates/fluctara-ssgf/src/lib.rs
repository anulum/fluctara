// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — SSGF Geometry Engine

//! Experimental SSGF geometry and optimisation calculations.
//!
//! Node-space, spectral, cost, gradient, and micro-cycle components map numeric
//! model state into optimisation logs and audio parameters. Array dimensions,
//! ordering, weights, and gauge choices are part of each API's numerical
//! contract; callers must preserve them across serialisation and language
//! boundaries.
//!
//! These mappings are research constructs. Optimization convergence or a
//! generated audio mapping does not establish physical truth, biological
//! coupling, safety, consciousness, or therapeutic efficacy.

#![deny(missing_docs)]

pub mod costs;
pub mod decoder;
pub mod engine;
pub mod micro;
pub mod node_space;
pub mod spectral;

pub use costs::{CostBreakdown, CostWeights};
pub use decoder::GradientMethod;
pub use engine::{AudioMapping, SSGFConfig, SSGFEngine, SSGFStepLog};
pub use micro::{MicroCycleEngine, MicroCycleParams};
pub use node_space::NodeSpace;
pub use spectral::{GaugeMethod, SpectralBridge};
