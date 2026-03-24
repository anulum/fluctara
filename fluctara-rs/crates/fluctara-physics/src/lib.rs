// ─────────────────────────────────────────────────────────────────────
// Fluctara Engine — SCPN Physics Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// License: GNU AGPL v3 | Commercial licensing available
// ─────────────────────────────────────────────────────────────────────
//! SCPN physics: UPDE Kuramoto integrator, L16 cybernetic closure,
//! and SEC Lyapunov functional for the 16-layer hierarchy.

pub mod cgp;
pub mod l16_closure;
pub mod params;
pub mod sec_functional;
pub mod upde;

pub use l16_closure::{L16Controller, L16ControllerState, PIState};
pub use params::{LAYER_NAMES, N_LAYERS, OMEGA_N, build_knm_matrix};
pub use sec_functional::{SECFunctional, SECResult};
pub use upde::{SimpleRng, UPDEState, UPDEStepper};
