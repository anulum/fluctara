// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Fluctara Engine Types

pub mod config;
pub mod error;
pub mod frame;
pub mod score;
pub mod time;

pub use config::FluctaraConfig;
pub use error::{FluctaraError, FluctaraResult};
pub use score::{CoherenceScore, ReviewResult, StreamSession, TokenEvent};
