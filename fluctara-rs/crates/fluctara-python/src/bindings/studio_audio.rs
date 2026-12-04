// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Compiled procedural Studio stream bindings

//! Bounded player-equivalent stream state exposed through actual PyO3 calls.

use fluctara_audio::NoiseColor;
use fluctara_audio::studio_stream::{StudioNoiseStream, StudioTonalConfig, StudioTonalStream};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyFloat, PyInt};

/// Extract an unsigned integer without Python's implicit boolean conversion.
fn integer(value: &Bound<'_, PyAny>) -> PyResult<u32> {
    if !value.is_instance_of::<PyInt>() || value.is_instance_of::<PyBool>() {
        return Err(PyValueError::new_err(
            "Studio stream requires an unsigned integer",
        ));
    }
    value
        .extract::<u32>()
        .map_err(|_| PyValueError::new_err("Studio stream requires an unsigned 32-bit integer"))
}

/// Accept real Python numbers while refusing boolean and string coercion.
fn real(value: &Bound<'_, PyAny>) -> PyResult<f64> {
    if value.is_instance_of::<PyBool>()
        || !(value.is_instance_of::<PyFloat>() || value.is_instance_of::<PyInt>())
    {
        return Err(PyValueError::new_err(
            "Studio stream requires a real number",
        ));
    }
    value
        .extract::<f64>()
        .map_err(|_| PyValueError::new_err("Studio stream requires a representable real number"))
}

/// Consecutive stereo float32 samples, preserving the player's phase arithmetic.
#[pyclass(name = "RustStudioTonalStream")]
struct PyStudioTonalStream {
    inner: StudioTonalStream,
}

#[pymethods]
impl PyStudioTonalStream {
    /// Freeze Hz rates, sample clock, amplitude, duty, edge frames and initial radians.
    #[new]
    fn new(
        sample_rate: &Bound<'_, PyAny>,
        rates: (Bound<'_, PyAny>, Bound<'_, PyAny>, Bound<'_, PyAny>),
        amplitude: &Bound<'_, PyAny>,
        envelope: (bool, Bound<'_, PyAny>, Bound<'_, PyAny>),
        initial_phase: (Bound<'_, PyAny>, Bound<'_, PyAny>, Bound<'_, PyAny>),
    ) -> PyResult<Self> {
        let config = StudioTonalConfig {
            sample_rate: integer(sample_rate)?,
            left_hz: real(&rates.0)?,
            right_hz: real(&rates.1)?,
            pulse_hz: real(&rates.2)?,
            amplitude: real(amplitude)?,
            isochronic: envelope.0,
            duty_cycle: real(&envelope.1)?,
            edge_samples: integer(&envelope.2)?,
            initial_phase: [
                real(&initial_phase.0)?,
                real(&initial_phase.1)?,
                real(&initial_phase.2)?,
            ],
        };
        Ok(Self {
            inner: StudioTonalStream::new(config)
                .map_err(|error| PyValueError::new_err(error.to_string()))?,
        })
    }

    /// Emit at most 65536 frames while releasing the GIL; refusal preserves phase.
    fn generate(
        &mut self,
        py: Python<'_>,
        frames: &Bound<'_, PyAny>,
    ) -> PyResult<(Vec<f32>, Vec<f32>)> {
        let frames = integer(frames)? as usize;
        py.detach(|| self.inner.generate(frames))
            .map_err(|error| PyValueError::new_err(error.to_string()))
    }

    /// Read the current left, right and pulse phases in radians.
    fn phase(&self) -> (f64, f64, f64) {
        let phase = self.inner.phase();
        (phase[0], phase[1], phase[2])
    }

    /// Return the configured per-sample linear parameter ramp length in frames.
    fn ramp_frames(&self) -> usize {
        self.inner.ramp_frames()
    }

    /// Retune left/right/pulse rates and amplitude smoothly over the configured ramp.
    fn set_frequencies_and_amplitude(
        &mut self,
        left_hz: &Bound<'_, PyAny>,
        right_hz: &Bound<'_, PyAny>,
        pulse_hz: &Bound<'_, PyAny>,
        amplitude: &Bound<'_, PyAny>,
    ) -> PyResult<()> {
        let left_hz = real(left_hz)?;
        let right_hz = real(right_hz)?;
        let pulse_hz = real(pulse_hz)?;
        let amplitude = real(amplitude)?;
        self.inner
            .set_frequencies_and_amplitude(left_hz, right_hz, pulse_hz, amplitude)
            .map_err(|error| PyValueError::new_err(error.to_string()))
    }

    /// Restore the declared initial phase so consecutive calls replay exactly.
    fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Consecutive mono float32 noise matching the browser's xorshift32 sequence.
#[pyclass(name = "RustStudioNoiseStream")]
struct PyStudioNoiseStream {
    inner: StudioNoiseStream,
}

#[pymethods]
impl PyStudioNoiseStream {
    /// Freeze a uint32 seed, the existing colour vocabulary, full-scale amplitude, and
    /// optional sample clock (defaults to 44,100 Hz when omitted).
    #[new]
    #[pyo3(signature = (seed, color, amplitude, sample_rate = None))]
    fn new(
        seed: &Bound<'_, PyAny>,
        color: &str,
        amplitude: &Bound<'_, PyAny>,
        sample_rate: Option<&Bound<'_, PyAny>>,
    ) -> PyResult<Self> {
        let seed = integer(seed)?;
        let amplitude = real(amplitude)?;
        let sample_rate = match sample_rate {
            Some(rate) => integer(rate)?,
            None => 44_100,
        };
        let color = match color {
            "white" => NoiseColor::White,
            "pink" => NoiseColor::Pink,
            "brown" => NoiseColor::Brown,
            "blue" => NoiseColor::Blue,
            "violet" => NoiseColor::Violet,
            _ => return Err(PyValueError::new_err("Unsupported Studio noise colour")),
        };
        Ok(Self {
            inner: StudioNoiseStream::with_sample_rate(seed, color, amplitude, sample_rate)
                .map_err(|error| PyValueError::new_err(error.to_string()))?,
        })
    }

    /// Return the configured filter sample rate in hertz.
    fn sample_rate(&self) -> u32 {
        self.inner.sample_rate()
    }

    /// Emit at most 65536 frames with the GIL released; refusal preserves stream state.
    fn generate(&mut self, py: Python<'_>, frames: &Bound<'_, PyAny>) -> PyResult<Vec<f32>> {
        let frames = integer(frames)? as usize;
        py.detach(|| self.inner.generate(frames))
            .map_err(|error| PyValueError::new_err(error.to_string()))
    }

    /// Return the configured per-sample amplitude ramp length in frames.
    fn ramp_frames(&self) -> usize {
        self.inner.ramp_frames()
    }

    /// Smoothly glide output amplitude over the configured ramp without resetting filters.
    fn set_amplitude(&mut self, amplitude: &Bound<'_, PyAny>) -> PyResult<()> {
        let amplitude = real(amplitude)?;
        self.inner
            .set_amplitude(amplitude)
            .map_err(|error| PyValueError::new_err(error.to_string()))
    }

    /// Restore the original random and filter states for an exact repeat.
    fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Register both actual compiled stream interfaces on the extension module.
pub(super) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<PyStudioTonalStream>()?;
    module.add_class::<PyStudioNoiseStream>()?;
    Ok(())
}
