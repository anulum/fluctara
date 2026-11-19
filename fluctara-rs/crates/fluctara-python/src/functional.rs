// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Functional Carrier and Acoustic Dose PyO3 Boundary

//! CPython bindings for narrowband velvet-pink carriers, chord-voiced triads,
//! linear `-16 LUFS` / `-1 dBTP` mastering, and IEC 61672-1 A-weighted dose tracking.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;

use fluctara_audio::{
    AcousticDoseSnapshot, AcousticDoseTracker, ChordVoicing, HarmonicTriadConfig, TuningProfile,
    VelvetPinkConfig, generate_harmonic_triad, generate_velvet_pink_carrier, normalise_lufs_dbtp,
};

fn snapshot_to_pydict(py: Python<'_>, snap: &AcousticDoseSnapshot) -> PyResult<Py<PyAny>> {
    let dict = PyDict::new(py);
    dict.set_item("sample_rate_hz", snap.sample_rate_hz)?;
    dict.set_item("frames_processed", snap.frames_processed)?;
    dict.set_item("elapsed_seconds", snap.elapsed_seconds)?;
    dict.set_item("reference_spl_dba", snap.reference_spl_dba)?;
    dict.set_item("laeq_dbfs", snap.laeq_dbfs)?;
    dict.set_item("estimated_laeq_dba", snap.estimated_laeq_dba)?;
    dict.set_item("lex_8h_dba", snap.lex_8h_dba)?;
    dict.set_item("dose_percent_80dba_8h", snap.dose_percent_80dba_8h)?;
    dict.set_item("status", snap.status.as_str())?;
    dict.set_item("authority", snap.authority)?;
    Ok(dict.unbind().into_any())
}

/// Stateful IEC 61672-1 A-weighted cumulative exposure tracker exposed to Python.
#[pyclass(name = "RustAcousticDoseTracker")]
struct PyAcousticDoseTracker {
    inner: AcousticDoseTracker,
}

#[pymethods]
impl PyAcousticDoseTracker {
    #[new]
    #[pyo3(signature = (sample_rate_hz = 48000, reference_spl_dba = 94.0))]
    fn new(sample_rate_hz: u32, reference_spl_dba: f64) -> PyResult<Self> {
        let inner = AcousticDoseTracker::new(sample_rate_hz, reference_spl_dba)
            .map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    /// Observe one stereo PCM block and return the updated cumulative dose dictionary.
    fn ingest_stereo(
        &mut self,
        py: Python<'_>,
        left: Vec<f32>,
        right: Vec<f32>,
    ) -> PyResult<Py<PyAny>> {
        let snap = py
            .detach(|| self.inner.ingest_stereo(&left, &right))
            .map_err(PyValueError::new_err)?;
        snapshot_to_pydict(py, &snap)
    }

    /// Return the current cumulative dose dictionary without advancing the stream.
    fn snapshot(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        snapshot_to_pydict(py, &self.inner.snapshot())
    }

    /// Clear accumulated energy and filter state while preserving clock and SPL offset.
    fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Render a stereo narrowband `1/f^alpha` velvet-pink carrier with phase-locked AM.
#[expect(
    clippy::too_many_arguments,
    reason = "mirrors the VelvetPinkConfig fields across the flat PyO3 boundary"
)]
#[pyfunction]
#[pyo3(signature = (
    sample_rate_hz,
    num_samples,
    alpha = 1.0,
    center_hz = 220.0,
    q_factor = 4.0,
    velvet_density_hz = 1800.0,
    velvet_mix = 0.35,
    modulation_hz = 10.0,
    modulation_depth = 0.65,
    interaural_phase_offset_rad = 0.0,
    amplitude = 0.35,
    seed = 1597463007
))]
fn py_velvet_pink_carrier(
    py: Python<'_>,
    sample_rate_hz: u32,
    num_samples: usize,
    alpha: f64,
    center_hz: f64,
    q_factor: f64,
    velvet_density_hz: f64,
    velvet_mix: f64,
    modulation_hz: f64,
    modulation_depth: f64,
    interaural_phase_offset_rad: f64,
    amplitude: f32,
    seed: u64,
) -> PyResult<(Vec<f32>, Vec<f32>)> {
    let cfg = VelvetPinkConfig {
        sample_rate_hz,
        num_samples,
        alpha,
        center_hz,
        q_factor,
        velvet_density_hz,
        velvet_mix,
        modulation_hz,
        modulation_depth,
        interaural_phase_offset_rad,
        amplitude,
        seed,
    };
    py.detach(|| generate_velvet_pink_carrier(&cfg))
        .map_err(PyValueError::new_err)
}

/// Render a three-voice harmonic chord-voiced dichotic binaural triad.
#[expect(
    clippy::too_many_arguments,
    reason = "mirrors the HarmonicTriadConfig fields across the flat PyO3 boundary"
)]
#[pyfunction]
#[pyo3(signature = (
    sample_rate_hz,
    num_samples,
    tuning = "standard_440",
    voicing = "major_just",
    beat_hz = 7.83,
    root_hz = None,
    envelope_depth = 0.0,
    amplitude = 0.45
))]
fn py_harmonic_triad_carrier(
    py: Python<'_>,
    sample_rate_hz: u32,
    num_samples: usize,
    tuning: &str,
    voicing: &str,
    beat_hz: f64,
    root_hz: Option<f64>,
    envelope_depth: f64,
    amplitude: f32,
) -> PyResult<(Vec<f32>, Vec<f32>)> {
    let tuning_profile = TuningProfile::parse(tuning).map_err(PyValueError::new_err)?;
    let chord_voicing = ChordVoicing::parse(voicing).map_err(PyValueError::new_err)?;
    let cfg = HarmonicTriadConfig {
        sample_rate_hz,
        num_samples,
        tuning: tuning_profile,
        root_hz,
        voicing: chord_voicing,
        beat_hz,
        envelope_depth,
        amplitude,
    };
    py.detach(|| generate_harmonic_triad(&cfg))
        .map_err(PyValueError::new_err)
}

/// Apply linear `-16 LUFS` / `-1 dBTP` stereo loudness normalisation.
#[pyfunction]
#[pyo3(signature = (left, right, sample_rate_hz = 48000, target_lufs = -16.0, ceiling_dbtp = -1.0))]
fn py_normalise_lufs_dbtp(
    py: Python<'_>,
    left: Vec<f32>,
    right: Vec<f32>,
    sample_rate_hz: u32,
    target_lufs: f64,
    ceiling_dbtp: f64,
) -> PyResult<Py<PyAny>> {
    let result = py
        .detach(|| normalise_lufs_dbtp(&left, &right, sample_rate_hz, target_lufs, ceiling_dbtp))
        .map_err(PyValueError::new_err)?;
    let dict = PyDict::new(py);
    dict.set_item("left", result.left)?;
    dict.set_item("right", result.right)?;
    dict.set_item("input_lufs", result.input_lufs)?;
    dict.set_item("output_lufs", result.output_lufs)?;
    dict.set_item("output_true_peak_dbtp", result.output_true_peak_dbtp)?;
    dict.set_item("applied_gain_db", result.applied_gain_db)?;
    dict.set_item("ceiling_clamped", result.ceiling_clamped)?;
    dict.set_item("gated", result.gated)?;
    Ok(dict.unbind().into_any())
}

/// Register functional-carrier and acoustic-dose symbols on `fluctara_engine`.
pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<PyAcousticDoseTracker>()?;
    module.add_function(wrap_pyfunction!(py_velvet_pink_carrier, module)?)?;
    module.add_function(wrap_pyfunction!(py_harmonic_triad_carrier, module)?)?;
    module.add_function(wrap_pyfunction!(py_normalise_lufs_dbtp, module)?)?;
    Ok(())
}
