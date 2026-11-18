// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Process-Wide ONNX Runtime Environment

//! The one ONNX Runtime environment every Fluctara crate builds sessions on.
//!
//! `ort` 2.0.0-rc.15 requires an [`Environment`] for every session builder and
//! allows one environment per process: a second `ort::init().build()` fails even
//! after the first was dropped, and `ort` has no public accessor for the active
//! one. A crate that built its own environment would therefore lose every session
//! after the first engine in a process — the Python extension loads the audio and
//! language-model engines together and may create several of each. [`environment`]
//! builds the environment once and returns the same one to every caller.
//!
//! Only the crates that run ONNX models depend on this crate, so `ort` stays out
//! of every other crate's dependency graph.

#![deny(missing_docs)]
#![forbid(unsafe_code)]

use ort::environment::Environment;
use std::sync::OnceLock;

static ENVIRONMENT: OnceLock<Result<Environment, String>> = OnceLock::new();

/// Return the process ONNX Runtime environment, building it on first use.
///
/// # Errors
///
/// Returns ONNX Runtime's message when the environment cannot be built. The
/// failure is kept: later calls return the same message instead of retrying.
pub fn environment() -> Result<&'static Environment, String> {
    ENVIRONMENT
        .get_or_init(|| ort::init().build().map_err(|error| error.to_string()))
        .as_ref()
        .map_err(Clone::clone)
}

#[cfg(test)]
mod tests {
    use super::environment;
    use ort::session::Session;

    #[test]
    fn every_caller_receives_the_one_process_environment() {
        let first = environment().expect("the ONNX Runtime environment builds");
        let second = environment().expect("the environment is returned again");
        assert!(std::ptr::eq(first, second));
        let Err(refused) = ort::init().build() else {
            panic!("ort accepted a second environment in the process");
        };
        assert!(
            refused.to_string().contains("only one environment"),
            "{refused}"
        );
        Session::builder(first).expect("sessions build on the shared environment");
    }
}
