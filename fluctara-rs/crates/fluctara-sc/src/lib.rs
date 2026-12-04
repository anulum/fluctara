// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Stochastic Computing Engine

//! Stochastic bitstream and Kuramoto-model approximations.
//!
//! Bipolar values are represented by finite pseudo-random bitstreams within the
//! closed interval `[-1.0, 1.0]`, so length and non-zero xorshift64 seed govern
//! approximation error and reproducibility. Zero seeds are refused because
//! xorshift64 locks permanently at zero, and Kuramoto couplings beyond unit
//! magnitude are explicitly rescaled by `max_{i != j} |K_ij|` (with the factor
//! reported by [`StochasticSCPN::last_coupling_scale`]) rather than silently
//! clamped; because the decoded sum is multiplied back by `coupling_scale`,
//! decoded coupling approximation noise scales proportionally with
//! `coupling_scale`. Inputs remain numeric model parameters; the crate does not
//! acquire or calibrate physical signals.
//!
//! Agreement between a stochastic approximation and its software reference is
//! not evidence of a biological mechanism, consciousness state, or intervention
//! effect.

// This crate measures zero undocumented public items, so the ratchet becomes a
// denial here: a scope that reaches zero closes permanently rather than staying
// a figure someone has to re-check.
#![deny(missing_docs)]

/// Bipolar encoding of a real value as a pseudo-random bitstream, and the logic
/// gates that approximate arithmetic on it.
pub mod bipolar;
/// Kuramoto oscillator integration carried out through the bipolar bitstreams.
pub mod kuramoto;

pub use bipolar::{BipolarStochastic, Bitstream, NONZERO_DEFAULT_SEED, StochasticError};
pub use kuramoto::StochasticSCPN;
