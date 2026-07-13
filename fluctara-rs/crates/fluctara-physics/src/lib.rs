// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — SCPN Physics Engine

pub mod cgp;
pub mod healing_kuramoto;
pub mod l16_closure;
pub mod params;
pub mod sec_functional;
pub mod upde;

pub use healing_kuramoto::{HealingKuramoto, HealingStepResult};
pub use l16_closure::{L16Controller, L16ControllerState, PIState};
pub use params::{LAYER_NAMES, N_LAYERS, OMEGA_N, build_knm_matrix};
pub use sec_functional::{SECFunctional, SECResult};
pub use upde::{SimpleRng, UPDEState, UPDEStepper};
