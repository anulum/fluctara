// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Sonification PyO3 Boundary

//! Narrow Python boundary for deterministic sinusoidal sonification rendering.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

/// Render one bounded request through the Rust-owned sinusoidal kernel.
#[pyfunction]
fn py_render_sonification(py: Python<'_>, request_json: &str) -> PyResult<(Vec<Vec<f32>>, String)> {
    let request = serde_json::from_str::<fluctara_audio::SonificationRenderRequest>(request_json)
        .map_err(|error| {
        PyValueError::new_err(format!("invalid sonification request: {error}"))
    })?;
    let outcome = py
        .detach(|| fluctara_audio::render_sonification(&request))
        .map_err(PyValueError::new_err)?;
    let manifest = serde_json::to_string(&outcome.manifest).map_err(|error| {
        PyValueError::new_err(format!(
            "sonification manifest serialization failed: {error}"
        ))
    })?;
    Ok((outcome.channels, manifest))
}

/// Register the sonification boundary on the compiled extension module.
pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(py_render_sonification, module)?)
}
