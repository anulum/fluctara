// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Bounded Cymatics Bindings

//! Strict native cymatics adapter with fixed authored refusals before allocation.
//!
//! Integer inputs reject booleans/floats/strings. Real inputs accept Python int
//! or float, excluding booleans. Bounded kernels run detached from the GIL.

use super::*;
use pyo3::types::{PyBool, PyFloat, PyInt};

fn integer(value: &Bound<'_, PyAny>, refusal: &'static str) -> PyResult<usize> {
    if !value.is_instance_of::<PyInt>() || value.is_instance_of::<PyBool>() {
        return Err(PyValueError::new_err(refusal));
    }
    value
        .extract::<usize>()
        .map_err(|_| PyValueError::new_err(refusal))
}

fn real(value: &Bound<'_, PyAny>, refusal: &'static str) -> PyResult<f64> {
    if value.is_instance_of::<PyBool>()
        || !(value.is_instance_of::<PyFloat>() || value.is_instance_of::<PyInt>())
    {
        return Err(PyValueError::new_err(refusal));
    }
    value
        .extract::<f64>()
        .map_err(|_| PyValueError::new_err(refusal))
}

/// Identify the signed-grid/inclusive-point model for native admission.
#[pyfunction]
fn py_cymatics_model_version() -> &'static str {
    fluctara_audio::cymatics::MODEL_VERSION
}

/// Generate a signed row-major modal field normalised to maximum magnitude one.
///
/// Resolution is 8..=256, n/m are 1..=20 and finite frequency 0..=20000 is
/// annotation. Invalid inputs raise fixed ValueError before grid allocation.
#[pyfunction]
fn py_chladni_pattern(
    py: Python<'_>,
    resolution: &Bound<'_, PyAny>,
    n: &Bound<'_, PyAny>,
    m: &Bound<'_, PyAny>,
    frequency: &Bound<'_, PyAny>,
) -> PyResult<Vec<f64>> {
    let resolution = integer(resolution, "Resolution must be an integer from 8 to 256")?;
    let n = integer(n, "Mode numbers must be integers from 1 to 20")?;
    let m = integer(m, "Mode numbers must be integers from 1 to 20")?;
    let n = u32::try_from(n)
        .map_err(|_| PyValueError::new_err("Mode numbers must be integers from 1 to 20"))?;
    let m = u32::try_from(m)
        .map_err(|_| PyValueError::new_err("Mode numbers must be integers from 1 to 20"))?;
    let frequency = real(
        frequency,
        "Frequency must be finite and between 0 and 20000",
    )?;
    py.detach(|| fluctara_audio::cymatics::chladni_pattern(resolution, n, m, frequency))
        .map_err(PyValueError::new_err)
}

/// Generate the unit-amplitude polar J0 artistic field with dimensionless damping.
///
/// Resolution/frequency bounds match Chladni; finite damping is 0..=100.
/// Rows are theta, columns radius; fixed ValueError refusals precede allocation.
#[pyfunction]
fn py_faraday_pattern(
    py: Python<'_>,
    resolution: &Bound<'_, PyAny>,
    frequency: &Bound<'_, PyAny>,
    damping: &Bound<'_, PyAny>,
) -> PyResult<Vec<f64>> {
    let resolution = integer(resolution, "Resolution must be an integer from 8 to 256")?;
    let frequency = real(
        frequency,
        "Frequency must be finite and between 0 and 20000",
    )?;
    let damping = real(damping, "Damping must be finite and between 0 and 100")?;
    py.detach(|| fluctara_audio::cymatics::faraday_pattern(resolution, frequency, damping))
        .map_err(PyValueError::new_err)
}

/// Generate inclusive-turn (x,y) points with phase in radians applied to x.
///
/// Frequencies are positive and <=20000, phase is finite within +/-1e6,
/// points 2..=4096. These are cycles per parameter turn, not a sample clock.
/// Invalid inputs raise fixed ValueError before allocating the point vector.
#[pyfunction]
fn py_lissajous_pattern(
    py: Python<'_>,
    freq_x: &Bound<'_, PyAny>,
    freq_y: &Bound<'_, PyAny>,
    phase: &Bound<'_, PyAny>,
    n_points: &Bound<'_, PyAny>,
) -> PyResult<Vec<(f64, f64)>> {
    let freq_x = real(
        freq_x,
        "Lissajous frequencies must be finite, positive and at most 20000",
    )?;
    let freq_y = real(
        freq_y,
        "Lissajous frequencies must be finite, positive and at most 20000",
    )?;
    let phase = real(
        phase,
        "Phase must be finite and between -1000000 and 1000000",
    )?;
    let n_points = integer(n_points, "Point count must be an integer from 2 to 4096")?;
    py.detach(|| fluctara_audio::cymatics::lissajous_pattern(0, freq_x, freq_y, phase, n_points))
        .map_err(PyValueError::new_err)
}

/// Register the coherent geometry entry points and their model identifier.
pub(super) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(py_cymatics_model_version, m)?)?;
    m.add_function(wrap_pyfunction!(py_chladni_pattern, m)?)?;
    m.add_function(wrap_pyfunction!(py_faraday_pattern, m)?)?;
    m.add_function(wrap_pyfunction!(py_lissajous_pattern, m)?)?;
    Ok(())
}
