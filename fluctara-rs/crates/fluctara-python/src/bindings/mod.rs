// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — PyO3 Binding Registration

//! Cohesive domain ownership for the compiled Python extension.

use super::*;

mod audio;
mod causal;
mod cymatics;
mod engine;
mod intelligence;
mod physics;
mod protocols;
mod science;
mod signal;
mod studio_audio;

pub(super) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    engine::register(m)?;
    physics::register(m)?;
    audio::register(m)?;
    studio_audio::register(m)?;
    causal::register(m)?;
    signal::register(m)?;
    protocols::register(m)?;
    intelligence::register(m)?;
    science::register(m)?;
    cymatics::register(m)?;
    Ok(())
}
