// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lib

//! Protocol computation crate — PLL, breath analysis, IAF detection, PAC.
//!
//! All real-time protocol math lives here. Python delegates via PyO3
//! through `fluctara-python`, falling back to pure-Python when Rust
//! is not compiled.
//!
//! Inputs use the units documented by each function: for example, RR intervals
//! are milliseconds and spectral/frequency values are hertz. Most routines
//! accept numeric slices rather than provenance-bearing measurements, so callers
//! must enforce sampling, finite-value, calibration, clock, and missingness
//! contracts. Computed PLL, HRV, IAF, or PAC values are signal-processing
//! outputs, not diagnoses or causal evidence of an intervention.

// This crate measures zero undocumented public items, so the ratchet becomes a
// denial here: a scope that reaches zero closes permanently rather than staying
// a figure someone has to re-check.
#![deny(missing_docs)]

pub mod breath;
pub mod iaf;
pub mod pac;
pub mod pll;
