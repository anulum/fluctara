// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lib

//! Analytics computation crate — correlation, sensor fusion, UCB optimization.

pub mod astrology;
pub mod correlation;
pub mod distributions;
pub mod dp;
pub mod federated;
pub mod fusion;
pub mod temporal;
pub mod wellness;

pub use federated::{FederatedAggregator, ProtocolWeights};
