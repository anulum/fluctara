// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

//! Protocol computation crate — PLL, breath analysis, IAF detection, PAC.
//!
//! All real-time protocol math lives here. Python delegates via PyO3
//! through `fluctara-python`, falling back to pure-Python when Rust
//! is not compiled.

pub mod breath;
pub mod iaf;
pub mod pac;
pub mod pll;
