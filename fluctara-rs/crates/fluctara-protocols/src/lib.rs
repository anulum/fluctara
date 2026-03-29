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

pub mod breath;
pub mod iaf;
pub mod pac;
pub mod pll;
