// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — SSGF Geometry Engine

pub mod costs;
pub mod decoder;
pub mod engine;
pub mod micro;
pub mod node_space;
pub mod spectral;

pub use costs::{CostBreakdown, CostWeights};
pub use decoder::GradientMethod;
pub use engine::{AudioMapping, SSGFConfig, SSGFEngine, SSGFStepLog};
pub use micro::MicroCycleEngine;
pub use node_space::NodeSpace;
pub use spectral::{GaugeMethod, SpectralBridge};
