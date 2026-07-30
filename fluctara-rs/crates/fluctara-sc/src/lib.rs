// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Stochastic Computing Engine

//! Stochastic bitstream and Kuramoto-model approximations.
//!
//! Bipolar values are represented by finite pseudo-random bitstreams, so length
//! and seed affect approximation error and reproducibility. The Kuramoto surface
//! applies those conventions to oscillator calculations. Inputs remain numeric
//! model parameters; the crate does not acquire or calibrate physical signals.
//!
//! Agreement between a stochastic approximation and its software reference is
//! not evidence of a biological mechanism, consciousness state, or intervention
//! effect.

pub mod bipolar;
pub mod kuramoto;

pub use bipolar::{BipolarStochastic, Bitstream};
pub use kuramoto::StochasticSCPN;
