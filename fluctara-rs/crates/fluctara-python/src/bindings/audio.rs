// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — PyO3 Audio Bindings

//! Audio generation, spatial processing, mixing, and immersive mapping bindings.

use super::super::*;
use crate::samples::Hold;

// ─── Audio: PyBinauralGenerator ──────────────────────────────────────

// ─── Audio: PyChaosEngine ──────────────────────────────────────────

// ─── Audio: PyGenerativeEngine ─────────────────────────────────────

// ─── WebXR: Immersive Mapping ─────────────────────────────────────

#[pyfunction]
fn py_map_metatron_xr(py: Python<'_>, radius: f64) -> PyResult<Vec<Py<PyAny>>> {
    let nodes = XRMapper::map_metatron(radius);
    let mut py_nodes = Vec::new();
    for n in nodes {
        let dict = pyo3::types::PyDict::new(py);
        dict.set_item("id", n.id)?;
        dict.set_item("azimuth", n.position.azimuth)?;
        dict.set_item("elevation", n.position.elevation)?;
        dict.set_item("distance", n.position.distance)?;
        dict.set_item("frequency_hz", n.frequency_hz)?;
        py_nodes.push(dict.unbind().into_any());
    }
    Ok(py_nodes)
}

// ─── Audio: PySomaticEngine ────────────────────────────────────────

#[pyclass(name = "RustSomaticEngine")]
struct PySomaticEngine {
    inner: SomaticEngine,
}

#[pymethods]
impl PySomaticEngine {
    #[new]
    #[pyo3(signature = (sample_rate = 44100))]
    fn new(sample_rate: u32) -> PyResult<Self> {
        let inner = SomaticEngine::try_new(sample_rate).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    #[pyo3(signature = (pattern, frequency_hz, base_intensity, duration_s))]
    fn generate_pattern(
        &self,
        py: Python<'_>,
        pattern: &str,
        frequency_hz: f64,
        base_intensity: f32,
        duration_s: f64,
    ) -> PyResult<Vec<f32>> {
        let p = match pattern {
            "sine" => HapticPattern::Sine,
            "pulse" => HapticPattern::Pulse,
            "wave" => HapticPattern::Wave,
            "impulse" => HapticPattern::Impulse,
            _ => {
                return Err(PyValueError::new_err(format!(
                    "invalid haptic pattern: {}",
                    pattern
                )));
            }
        };
        Ok(py.detach(|| {
            self.inner
                .generate_pattern(p, frequency_hz, base_intensity, duration_s)
        }))
    }

    fn map_to_nodes(&self, py: Python<'_>, frequencies: Vec<f64>) -> PyResult<Vec<Py<PyAny>>> {
        let nodes = self
            .inner
            .try_map_to_nodes(&frequencies)
            .map_err(PyValueError::new_err)?;
        let mut out = Vec::with_capacity(nodes.len());
        for n in nodes {
            let dict = pyo3::types::PyDict::new(py);
            dict.set_item("id", n.id)?;
            dict.set_item("index", n.index)?;
            dict.set_item("label", n.label)?;
            dict.set_item("intensity", n.intensity)?;
            out.push(dict.unbind().into_any());
        }
        Ok(out)
    }
}
#[pyclass(name = "RustGenerativeEngine")]
struct PyGenerativeEngine {
    inner: GenerativeEngine,
}

#[pymethods]
impl PyGenerativeEngine {
    #[new]
    #[pyo3(signature = (model_path, latent_dim = 128, sample_rate = 44100, expected_sha256 = ""))]
    fn new(model_path: String, latent_dim: usize, sample_rate: u32, expected_sha256: &str) -> Self {
        let cfg = GenerativeConfig {
            model_path,
            latent_dim,
            sample_rate,
        };
        Self {
            inner: GenerativeEngine::with_sha256(cfg, expected_sha256),
        }
    }

    /// Run the model on one latent vector. Returns the samples as a Python `array('d')`.
    fn generate<'py>(&mut self, py: Python<'py>, latent: Vec<f32>) -> PyResult<Bound<'py, PyAny>> {
        let mut hold = Hold::new(py);
        let samples = hold
            .detach(|| self.inner.generate(latent))
            .map_err(pyo3::exceptions::PyRuntimeError::new_err)?;
        hold.audio_buffer(&samples)
    }

    fn create_latent(&self, carrier_hz: f64, beat_hz: f64, phase: f64) -> Vec<f32> {
        self.inner.create_latent(carrier_hz, beat_hz, phase)
    }
}
fn parse_attractor_type(attractor_type: &str) -> PyResult<AttractorType> {
    match attractor_type.to_ascii_lowercase().as_str() {
        "lorenz" => Ok(AttractorType::Lorenz),
        "rossler" => Ok(AttractorType::Rossler),
        "chen" => Ok(AttractorType::Chen),
        "sprott" => Ok(AttractorType::Sprott),
        "chua" => Ok(AttractorType::Chua),
        "halvorsen" => Ok(AttractorType::Halvorsen),
        "thomas" => Ok(AttractorType::Thomas),
        "aizawa" => Ok(AttractorType::Aizawa),
        _ => Err(PyValueError::new_err(format!(
            "invalid attractor type: {}",
            attractor_type
        ))),
    }
}

#[pyclass(name = "RustChaosEngine")]
struct PyChaosEngine {
    inner: ChaosEngine,
}

#[pymethods]
impl PyChaosEngine {
    #[new]
    #[pyo3(signature = (attractor_type = "lorenz", dt = 0.01))]
    fn new(attractor_type: &str, dt: f64) -> PyResult<Self> {
        let at = parse_attractor_type(attractor_type)?;
        let inner = ChaosEngine::try_new(at, dt).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    #[staticmethod]
    fn default_initial_state(attractor_type: &str) -> PyResult<(f64, f64, f64)> {
        let p = parse_attractor_type(attractor_type)?.default_initial_state();
        Ok((p.x, p.y, p.z))
    }

    #[staticmethod]
    fn max_stable_dt(attractor_type: &str) -> PyResult<f64> {
        Ok(parse_attractor_type(attractor_type)?.max_stable_dt())
    }

    fn has_diverged(&self) -> bool {
        self.inner.has_diverged()
    }

    fn set_state(&mut self, x: f64, y: f64, z: f64) {
        self.inner.set_state(ChaosPoint::new(x, y, z));
    }

    fn step(&mut self) -> (f64, f64, f64) {
        let p = self.inner.step();
        (p.x, p.y, p.z)
    }

    fn generate_modulation(&mut self, py: Python<'_>, n: usize) -> Vec<f32> {
        py.detach(|| self.inner.generate_modulation(n))
    }

    /// Advance `n` steps and return the raw projections, continuing the same trajectory.
    fn raw_modulation(&mut self, py: Python<'_>, n: usize) -> PyResult<Vec<f64>> {
        py.detach(|| self.inner.try_raw_modulation(n))
            .map_err(PyValueError::new_err)
    }
}
#[pyclass(name = "RustBinauralGenerator")]
struct PyBinauralGenerator {
    inner: BinauralGenerator,
}

#[pymethods]
impl PyBinauralGenerator {
    #[new]
    #[pyo3(signature = (sample_rate = 44100))]
    fn new(sample_rate: u32) -> PyResult<Self> {
        let inner = BinauralGenerator::try_new(sample_rate).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    /// Generate a stereo binaural beat. Returns (left, right) as two Python `array('d')` channels.
    #[pyo3(signature = (carrier_hz, beat_hz, amplitude, phase_offset, num_samples))]
    fn generate<'py>(
        &self,
        py: Python<'py>,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        phase_offset: f64,
        num_samples: usize,
    ) -> PyResult<(Bound<'py, PyAny>, Bound<'py, PyAny>)> {
        let mut hold = Hold::new(py);
        let (left, right) = hold.detach(|| {
            self.inner
                .generate(carrier_hz, beat_hz, amplitude, phase_offset, num_samples)
        });
        Ok((hold.audio_buffer(&left)?, hold.audio_buffer(&right)?))
    }

    #[allow(clippy::too_many_arguments)]
    #[pyo3(signature = (carrier_hz, beat_hz, amplitude, phase_offset, chaos_engine, chaos_intensity, num_samples))]
    fn generate_chaos_modulated(
        &self,
        py: Python<'_>,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        phase_offset: f64,
        chaos_engine: &mut PyChaosEngine,
        chaos_intensity: f32,
        num_samples: usize,
    ) -> (Vec<f32>, Vec<f32>) {
        let chaos = &mut chaos_engine.inner;
        py.detach(|| {
            self.inner.generate_chaos_modulated(
                carrier_hz,
                beat_hz,
                amplitude,
                phase_offset,
                chaos,
                chaos_intensity,
                num_samples,
            )
        })
    }

    /// Samples `start..start + num_samples` of a chaos-modulated beat, continuing the engine.
    #[expect(
        clippy::too_many_arguments,
        reason = "the Python method mirrors the engine call positionally, as the whole-render method does"
    )]
    #[pyo3(signature = (carrier_hz, beat_hz, amplitude, phase_offset, chaos_engine, chaos_intensity, start, num_samples))]
    fn generate_chaos_modulated_from(
        &self,
        py: Python<'_>,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        phase_offset: f64,
        chaos_engine: &mut PyChaosEngine,
        chaos_intensity: f32,
        start: usize,
        num_samples: usize,
    ) -> (Vec<f32>, Vec<f32>) {
        let chaos = &mut chaos_engine.inner;
        py.detach(|| {
            self.inner.generate_chaos_modulated_from(
                carrier_hz,
                beat_hz,
                amplitude,
                phase_offset,
                chaos,
                chaos_intensity,
                start,
                num_samples,
            )
        })
    }

    #[getter]
    fn sample_rate(&self) -> u32 {
        self.inner.sample_rate()
    }
}

// ─── Audio: PyIsochronicGenerator ───────────────────────────────────

#[pyclass(name = "RustIsochronicGenerator")]
struct PyIsochronicGenerator {
    inner: IsochronicGenerator,
}

#[pymethods]
impl PyIsochronicGenerator {
    #[new]
    #[pyo3(signature = (sample_rate = 44100))]
    fn new(sample_rate: u32) -> PyResult<Self> {
        let inner = IsochronicGenerator::try_new(sample_rate).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    /// Generate a mono isochronic tone. Returns the samples as a Python `array('d')`.
    #[pyo3(signature = (carrier_hz, pulse_hz, amplitude, duty_cycle, edge_samples, num_samples))]
    fn generate<'py>(
        slf: PyRef<'py, Self>,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        edge_samples: usize,
        num_samples: usize,
    ) -> PyResult<Bound<'py, PyAny>> {
        // A `PyRef` receiver supplies the interpreter token without an eighth parameter.
        let inner = &slf.inner;
        let mut hold = Hold::new(slf.py());
        let samples = hold.detach(|| {
            inner.generate(
                carrier_hz,
                pulse_hz,
                amplitude,
                duty_cycle,
                edge_samples,
                num_samples,
            )
        });
        hold.audio_buffer(&samples)
    }

    #[allow(clippy::too_many_arguments)]
    #[pyo3(signature = (carrier_hz, pulse_hz, amplitude, duty_cycle, edge_samples, chaos_engine, chaos_intensity, num_samples))]
    fn generate_chaos_modulated(
        &self,
        py: Python<'_>,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        edge_samples: usize,
        chaos_engine: &mut PyChaosEngine,
        chaos_intensity: f32,
        num_samples: usize,
    ) -> Vec<f32> {
        let chaos = &mut chaos_engine.inner;
        py.detach(|| {
            self.inner.generate_chaos_modulated(
                carrier_hz,
                pulse_hz,
                amplitude,
                duty_cycle,
                edge_samples,
                chaos,
                chaos_intensity,
                num_samples,
            )
        })
    }

    /// Samples `start..start + num_samples` of a chaos-modulated tone, continuing the engine.
    #[expect(
        clippy::too_many_arguments,
        reason = "the Python method mirrors the engine call positionally, as the whole-render method does"
    )]
    #[pyo3(signature = (carrier_hz, pulse_hz, amplitude, duty_cycle, edge_samples, chaos_engine, chaos_intensity, start, num_samples))]
    fn generate_chaos_modulated_from(
        &self,
        py: Python<'_>,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        edge_samples: usize,
        chaos_engine: &mut PyChaosEngine,
        chaos_intensity: f32,
        start: usize,
        num_samples: usize,
    ) -> Vec<f32> {
        let chaos = &mut chaos_engine.inner;
        py.detach(|| {
            self.inner.generate_chaos_modulated_from(
                carrier_hz,
                pulse_hz,
                amplitude,
                duty_cycle,
                edge_samples,
                chaos,
                chaos_intensity,
                start,
                num_samples,
            )
        })
    }

    #[getter]
    fn sample_rate(&self) -> u32 {
        self.inner.sample_rate()
    }
}

// ─── Audio: PyNoiseGenerator ────────────────────────────────────────

#[pyclass(name = "RustNoiseGenerator")]
struct PyNoiseGenerator {
    inner: NoiseGenerator,
}

#[pymethods]
impl PyNoiseGenerator {
    #[new]
    #[pyo3(signature = (seed = 42, sample_rate = 44100))]
    fn new(seed: u64, sample_rate: u32) -> PyResult<Self> {
        let inner = NoiseGenerator::try_with_sample_rate(seed, sample_rate)
            .map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    fn sample_rate(&self) -> u32 {
        self.inner.sample_rate()
    }

    /// Generate coloured noise as a Python `array('d')`.
    ///
    /// `color` is one of: "white", "pink", "brown", "blue", "violet".
    #[pyo3(signature = (color, amplitude, num_samples))]
    fn generate<'py>(
        &mut self,
        py: Python<'py>,
        color: &str,
        amplitude: f32,
        num_samples: usize,
    ) -> PyResult<Bound<'py, PyAny>> {
        let nc = parse_noise_color(color)?;
        let mut hold = Hold::new(py);
        let samples = hold.detach(|| self.inner.generate(nc, amplitude, num_samples));
        hold.audio_buffer(&samples)
    }

    fn reset(&mut self) {
        self.inner.reset();
    }
}

fn parse_noise_color(s: &str) -> PyResult<NoiseColor> {
    match s.to_lowercase().as_str() {
        "white" => Ok(NoiseColor::White),
        "pink" => Ok(NoiseColor::Pink),
        "brown" => Ok(NoiseColor::Brown),
        "blue" => Ok(NoiseColor::Blue),
        "violet" => Ok(NoiseColor::Violet),
        _ => Err(PyValueError::new_err(format!(
            "unknown noise color '{}': expected white|pink|brown|blue|violet",
            s
        ))),
    }
}

// ─── Audio: PySpatialProcessor ──────────────────────────────────────

#[pyclass(name = "RustSpatialProcessor")]
struct PySpatialProcessor {
    inner: SpatialProcessor,
}

#[pymethods]
impl PySpatialProcessor {
    #[new]
    #[pyo3(signature = (sample_rate = 44100))]
    fn new(sample_rate: u32) -> PyResult<Self> {
        let inner = SpatialProcessor::try_new(sample_rate).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    /// One-shot spatial render of a mono signal, as two Python `array('d')` channels.
    ///
    /// Leaves the streaming fractional-delay ring untouched so independent renders
    /// do not leak tail history across calls.
    ///
    /// Args:
    ///     mono: mono audio samples
    ///     azimuth: degrees, 0=front, positive=right (wrapped into [-180, 180])
    ///     elevation: degrees, 0=level, positive=up [-90, 90]
    ///     distance: metres from listener
    ///     frequency_hz: dominant frequency for ILD calculation
    #[pyo3(signature = (mono, azimuth, elevation, distance, frequency_hz))]
    fn spatialize<'py>(
        &self,
        py: Python<'py>,
        mono: &Bound<'py, PyAny>,
        azimuth: f64,
        elevation: f64,
        distance: f64,
        frequency_hz: f64,
    ) -> PyResult<(Bound<'py, PyAny>, Bound<'py, PyAny>)> {
        let mut hold = Hold::new(py);
        let mono: Vec<f32> = hold.samples(mono, "mono")?;
        let pos = Position3D {
            azimuth,
            elevation,
            distance,
        };
        let (left, right) = hold.detach(|| self.inner.spatialize(&mono, &pos, frequency_hz));
        Ok((hold.audio_buffer(&left)?, hold.audio_buffer(&right)?))
    }

    /// Stream a mono chunk through the stateful fractional-delay ring.
    ///
    /// Preserves delay history across consecutive chunks without inserting leading
    /// zeros at chunk boundaries. Call :meth:`reset` to clear the delay history.
    #[pyo3(signature = (mono, azimuth, elevation, distance, frequency_hz))]
    fn process(
        &mut self,
        py: Python<'_>,
        mono: Vec<f32>,
        azimuth: f64,
        elevation: f64,
        distance: f64,
        frequency_hz: f64,
    ) -> (Vec<f32>, Vec<f32>) {
        let pos = Position3D {
            azimuth,
            elevation,
            distance,
        };
        py.detach(|| self.inner.spatialize_stream(&mono, &pos, frequency_hz))
    }

    /// Clear the stateful fractional-delay ring so streaming resumes from silence.
    fn reset(&mut self) {
        self.inner.reset();
    }

    fn itd(&self, azimuth_deg: f64) -> f64 {
        self.inner.itd(azimuth_deg)
    }

    fn ild(&self, azimuth_deg: f64, frequency_hz: f64) -> (f64, f64) {
        self.inner.ild(azimuth_deg, frequency_hz)
    }

    fn distance_gain(&self, distance: f64) -> f64 {
        self.inner.distance_gain(distance)
    }
}

// ─── Audio: PyMultiCarrierMixer ─────────────────────────────────────

#[pyclass(name = "RustMultiCarrierMixer")]
struct PyMultiCarrierMixer {
    inner: MultiCarrierMixer,
}

#[pymethods]
impl PyMultiCarrierMixer {
    /// Create mixer from a list of carrier dicts and optional config.
    ///
    /// Each carrier dict: {"type": "binaural"|"isochronic", "carrier_hz": f64,
    ///                      "beat_hz": f64, "amplitude": f32,
    ///                      "duty_cycle": f64 (optional), "edge_samples": int (optional),
    ///                      "edge_ms": f64 (optional, 0..=100 ms, scaled by sample_rate)}
    /// `normalisation_mode` selects `"rms"` (legacy `1/sqrt(N)` default) or `"peak_safe"`.
    #[new]
    #[pyo3(signature = (carriers, sample_rate = 44100, master_amplitude = 0.85, ramp_seconds = 2.0, normalisation_mode = "rms"))]
    fn new(
        carriers: Vec<Bound<'_, PyDict>>,
        sample_rate: u32,
        master_amplitude: f32,
        ramp_seconds: f64,
        normalisation_mode: &str,
    ) -> PyResult<Self> {
        let mode = match normalisation_mode {
            "rms" => MixNormalisationMode::Rms,
            "peak_safe" => MixNormalisationMode::PeakSafe,
            other => {
                return Err(PyValueError::new_err(format!(
                    "unknown normalisation_mode '{}': expected rms|peak_safe",
                    other
                )));
            }
        };
        let mut configs = Vec::with_capacity(carriers.len());
        for d in &carriers {
            let ctype: String = d
                .get_item("type")?
                .ok_or_else(|| PyValueError::new_err("carrier missing 'type'"))?
                .extract()?;
            let carrier_hz: f64 = d
                .get_item("carrier_hz")?
                .ok_or_else(|| PyValueError::new_err("carrier missing 'carrier_hz'"))?
                .extract()?;
            let beat_hz: f64 = d
                .get_item("beat_hz")?
                .ok_or_else(|| PyValueError::new_err("carrier missing 'beat_hz'"))?
                .extract()?;
            let amplitude: f32 = d
                .get_item("amplitude")?
                .ok_or_else(|| PyValueError::new_err("carrier missing 'amplitude'"))?
                .extract()?;

            let cfg = match ctype.as_str() {
                "binaural" => CarrierConfig::binaural(carrier_hz, beat_hz, amplitude),
                "isochronic" => {
                    let mut c = CarrierConfig::isochronic(carrier_hz, beat_hz, amplitude);
                    if let Some(dc) = d.get_item("duty_cycle")? {
                        c.duty_cycle = dc.extract()?;
                    }
                    if let Some(es) = d.get_item("edge_samples")? {
                        c.edge_samples = es.extract()?;
                    }
                    if let Some(ems_obj) = d.get_item("edge_ms")?
                        && !ems_obj.is_none()
                    {
                        let edge_ms: f64 = ems_obj.extract()?;
                        c.edge_samples =
                            IsochronicGenerator::edge_samples_from_ms(sample_rate, edge_ms)
                                .map_err(PyValueError::new_err)?;
                    }
                    c
                }
                other => {
                    return Err(PyValueError::new_err(format!(
                        "unknown carrier type '{}': expected binaural|isochronic",
                        other
                    )));
                }
            };
            configs.push(cfg);
        }

        let mix_cfg = MixerConfig {
            carriers: configs,
            sample_rate,
            master_amplitude,
            ramp_seconds,
            loudness_normalise: true,
            normalisation_mode: mode,
        };

        Ok(Self {
            inner: MultiCarrierMixer::new(mix_cfg),
        })
    }

    /// Generate multi-channel buffers. Returns dict {id: [samples]}.
    fn generate_multichannel(
        &self,
        py: Python<'_>,
        num_samples: usize,
    ) -> std::collections::HashMap<String, Vec<f32>> {
        py.detach(|| self.inner.generate_multichannel(num_samples))
    }
    fn generate(&self, py: Python<'_>, num_samples: usize) -> (Vec<f32>, Vec<f32>) {
        py.detach(|| self.inner.generate(num_samples))
    }

    /// Samples `start..start + num_samples` of the mix of `frames` samples, equal to those
    /// samples of `generate(frames)`.
    fn generate_range(
        &self,
        py: Python<'_>,
        frames: usize,
        start: usize,
        num_samples: usize,
    ) -> PyResult<(Vec<f32>, Vec<f32>)> {
        if start
            .checked_add(num_samples)
            .is_none_or(|end| end > frames)
        {
            return Err(PyValueError::new_err("sample range must lie within frames"));
        }
        Ok(py.detach(|| self.inner.generate_range(frames, start, num_samples)))
    }
}

/// Native stateful monaural-beat generator exposed to Python.
#[pyclass(name = "RustMonauralBeatGenerator")]
struct PyMonauralBeatGenerator {
    inner: MonauralBeatGenerator,
}

#[pymethods]
impl PyMonauralBeatGenerator {
    #[new]
    #[pyo3(signature = (sample_rate_hz=48000, carrier_hz=220.0, beat_hz=10.0, amplitude=0.8))]
    fn new(sample_rate_hz: u32, carrier_hz: f64, beat_hz: f64, amplitude: f64) -> PyResult<Self> {
        let inner = MonauralBeatGenerator::new(sample_rate_hz, carrier_hz, beat_hz, amplitude)
            .map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    /// Return the configured sample rate in hertz.
    #[getter]
    fn sample_rate_hz(&self) -> u32 {
        self.inner.sample_rate_hz()
    }

    /// Smoothly retune carrier frequency, beat rate, and amplitude over 12 ms.
    fn set_params(&mut self, carrier_hz: f64, beat_hz: f64, amplitude: f64) -> PyResult<()> {
        self.inner
            .set_params(carrier_hz, beat_hz, amplitude)
            .map_err(PyValueError::new_err)
    }

    /// Reset oscillator phases to zero and snap active ramps to target values.
    fn reset(&mut self) {
        self.inner.reset();
    }

    /// Render `num_frames` of stereo monaural-beat PCM as `(left, right)`.
    fn generate_stereo(&mut self, py: Python<'_>, num_frames: usize) -> (Vec<f32>, Vec<f32>) {
        py.detach(|| self.inner.generate_stereo(num_frames))
    }
}

/// Phase-locked stereo / spatial amplitude-modulation processor exposed to Python.
#[pyclass(name = "RustSpatialAmProcessor")]
struct PySpatialAmProcessor {
    inner: SpatialAmProcessor,
}

#[pymethods]
impl PySpatialAmProcessor {
    #[new]
    #[pyo3(signature = (sample_rate_hz=48000, mod_hz=10.0, depth=0.5, interaural_phase_offset_rad=0.0))]
    fn new(
        sample_rate_hz: u32,
        mod_hz: f64,
        depth: f64,
        interaural_phase_offset_rad: f64,
    ) -> PyResult<Self> {
        let inner =
            SpatialAmProcessor::new(sample_rate_hz, mod_hz, depth, interaural_phase_offset_rad)
                .map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    /// Return the configured sample rate in hertz.
    #[getter]
    fn sample_rate_hz(&self) -> u32 {
        self.inner.sample_rate_hz()
    }

    /// Smoothly retune modulation rate, depth, and interaural phase offset over 12 ms.
    fn set_params(
        &mut self,
        mod_hz: f64,
        depth: f64,
        interaural_phase_offset_rad: f64,
    ) -> PyResult<()> {
        self.inner
            .set_params(mod_hz, depth, interaural_phase_offset_rad)
            .map_err(PyValueError::new_err)
    }

    /// Reset modulation phase to zero and snap parameter ramps.
    fn reset(&mut self) {
        self.inner.reset();
    }

    /// Apply phase-locked `Spatial-AM` modulation to stereo `(left, right)` buffers.
    fn process_stereo<'py>(
        &mut self,
        py: Python<'py>,
        left: &Bound<'py, PyAny>,
        right: &Bound<'py, PyAny>,
    ) -> PyResult<(Bound<'py, PyAny>, Bound<'py, PyAny>)> {
        let mut hold = Hold::new(py);
        let mut left: Vec<f32> = hold.samples(left, "left")?;
        let mut right: Vec<f32> = hold.samples(right, "right")?;
        hold.detach(|| self.inner.process_stereo_in_place(&mut left, &mut right))
            .map_err(PyValueError::new_err)?;
        Ok((hold.audio_buffer(&left)?, hold.audio_buffer(&right)?))
    }

    /// Spatialise a mono signal at `(azimuth, elevation, distance)` and apply `Spatial-AM`.
    fn spatialize_and_modulate(
        &mut self,
        py: Python<'_>,
        mono: Vec<f32>,
        azimuth: f64,
        elevation: f64,
        distance: f64,
        dominant_freq_hz: f64,
    ) -> PyResult<(Vec<f32>, Vec<f32>)> {
        let pos = Position3D {
            azimuth,
            elevation,
            distance,
        };
        py.detach(|| {
            self.inner
                .spatialize_and_modulate(&mono, &pos, dominant_freq_hz)
        })
        .map_err(PyValueError::new_err)
    }
}

/// Opt-in psychoacoustic "missing fundamental" virtual-bass processor exposed to Python.
#[pyclass(name = "RustVirtualBassProcessor")]
struct PyVirtualBassProcessor {
    inner: VirtualBassProcessor,
}

#[pymethods]
impl PyVirtualBassProcessor {
    #[new]
    #[pyo3(signature = (
        sample_rate_hz=48000,
        enabled=false,
        crossover_hz=DEFAULT_VIRTUAL_BASS_CROSSOVER_HZ,
        upper_band_hz=DEFAULT_VIRTUAL_BASS_UPPER_HZ,
        mix=DEFAULT_VIRTUAL_BASS_MIX,
        high_pass_sub=false
    ))]
    fn new(
        sample_rate_hz: u32,
        enabled: bool,
        crossover_hz: f64,
        upper_band_hz: f64,
        mix: f64,
        high_pass_sub: bool,
    ) -> PyResult<Self> {
        let cfg = VirtualBassConfig {
            sample_rate_hz,
            enabled,
            crossover_hz,
            upper_band_hz,
            mix,
            harmonic_weights: [0.55, 0.30, 0.15],
            high_pass_sub,
        };
        let inner = VirtualBassProcessor::new(cfg).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    /// Return whether virtual bass synthesis is enabled.
    #[getter]
    fn enabled(&self) -> bool {
        self.inner.is_enabled()
    }

    /// Enable or disable virtual bass synthesis (bypassed bit-for-bit when false).
    fn set_enabled(&mut self, enabled: bool) {
        self.inner.set_enabled(enabled);
    }

    /// Reset crossover, harmonic bandpass, and envelope filter states.
    fn reset(&mut self) {
        self.inner.reset();
    }

    /// Process stereo `(left, right)` buffers through the virtual-bass processor.
    fn process_stereo<'py>(
        &mut self,
        py: Python<'py>,
        left: &Bound<'py, PyAny>,
        right: &Bound<'py, PyAny>,
    ) -> PyResult<(Bound<'py, PyAny>, Bound<'py, PyAny>)> {
        let mut hold = Hold::new(py);
        let mut left: Vec<f32> = hold.samples(left, "left")?;
        let mut right: Vec<f32> = hold.samples(right, "right")?;
        hold.detach(|| self.inner.process_stereo_in_place(&mut left, &mut right))
            .map_err(PyValueError::new_err)?;
        Ok((hold.audio_buffer(&left)?, hold.audio_buffer(&right)?))
    }
}

/// Stereo-linked lookahead true-peak brickwall limiter exposed to Python.
#[pyclass(name = "RustLookaheadTruePeakLimiter")]
struct PyLookaheadTruePeakLimiter {
    inner: LookaheadTruePeakLimiter,
}

#[pymethods]
impl PyLookaheadTruePeakLimiter {
    #[new]
    #[pyo3(signature = (
        sample_rate_hz=48000,
        ceiling_dbtp=DEFAULT_LIMITER_CEILING_DBTP,
        lookahead_ms=DEFAULT_LIMITER_LOOKAHEAD_MS,
        release_ms=DEFAULT_LIMITER_RELEASE_MS
    ))]
    fn new(
        sample_rate_hz: u32,
        ceiling_dbtp: f64,
        lookahead_ms: f64,
        release_ms: f64,
    ) -> PyResult<Self> {
        let inner =
            LookaheadTruePeakLimiter::new(sample_rate_hz, ceiling_dbtp, lookahead_ms, release_ms)
                .map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    /// Return the lookahead latency in sample frames.
    #[getter]
    fn latency_frames(&self) -> usize {
        self.inner.latency_frames()
    }

    /// Return the true-peak oversampling factor (`4`, `2`, or `1`).
    #[getter]
    fn oversampling_factor(&self) -> u32 {
        self.inner.oversampling_factor()
    }

    /// Return the current stereo-linked linear gain in `(0, 1]`.
    #[getter]
    fn current_gain(&self) -> f64 {
        self.inner.current_gain()
    }

    /// Reset delay lines, FIR histories, and gain state to unity.
    fn reset(&mut self) {
        self.inner.reset();
    }

    /// Limit stereo `(left, right)` buffers causally with `latency_frames` delay.
    fn process_stereo(
        &mut self,
        py: Python<'_>,
        mut left: Vec<f32>,
        mut right: Vec<f32>,
    ) -> PyResult<(Vec<f32>, Vec<f32>)> {
        py.detach(|| self.inner.process_stereo_in_place(&mut left, &mut right))
            .map_err(PyValueError::new_err)?;
        Ok((left, right))
    }
}

/// Strictly phase-matched stereo 2nd-order Butterworth high-pass DC blocker exposed to Python.
#[pyclass(name = "RustSymmetricDcBlocker")]
struct PySymmetricDcBlocker {
    inner: SymmetricDcBlocker,
}

#[pymethods]
impl PySymmetricDcBlocker {
    #[new]
    #[pyo3(signature = (sample_rate_hz=48000, cutoff_hz=DEFAULT_DC_BLOCKER_HZ))]
    fn new(sample_rate_hz: u32, cutoff_hz: f64) -> PyResult<Self> {
        let inner =
            SymmetricDcBlocker::new(sample_rate_hz, cutoff_hz).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    /// Return the configured cutoff frequency in hertz.
    #[getter]
    fn cutoff_hz(&self) -> f64 {
        self.inner.cutoff_hz()
    }

    /// Reset left and right filter memory symmetrically to zero.
    fn reset(&mut self) {
        self.inner.reset();
    }

    /// Apply the phase-matched stereo DC blocker to `(left, right)` buffers.
    fn process_stereo<'py>(
        &mut self,
        py: Python<'py>,
        left: &Bound<'py, PyAny>,
        right: &Bound<'py, PyAny>,
    ) -> PyResult<(Bound<'py, PyAny>, Bound<'py, PyAny>)> {
        let mut hold = Hold::new(py);
        let mut left: Vec<f32> = hold.samples(left, "left")?;
        let mut right: Vec<f32> = hold.samples(right, "right")?;
        hold.detach(|| self.inner.process_stereo_in_place(&mut left, &mut right))
            .map_err(PyValueError::new_err)?;
        Ok((hold.audio_buffer(&left)?, hold.audio_buffer(&right)?))
    }
}

/// Apply latency-compensated lookahead true-peak limiting to complete stereo buffers.
#[pyfunction]
#[pyo3(signature = (
    left,
    right,
    sample_rate_hz=48000,
    ceiling_dbtp=DEFAULT_LIMITER_CEILING_DBTP,
    lookahead_ms=DEFAULT_LIMITER_LOOKAHEAD_MS,
    release_ms=DEFAULT_LIMITER_RELEASE_MS
))]
fn py_limit_stereo_true_peak<'py>(
    py: Python<'py>,
    left: &Bound<'py, PyAny>,
    right: &Bound<'py, PyAny>,
    sample_rate_hz: u32,
    ceiling_dbtp: f64,
    lookahead_ms: f64,
    release_ms: f64,
) -> PyResult<(Bound<'py, PyAny>, Bound<'py, PyAny>)> {
    let mut hold = Hold::new(py);
    let left: Vec<f32> = hold.samples(left, "left")?;
    let right: Vec<f32> = hold.samples(right, "right")?;
    let (left, right) = hold
        .detach(|| {
            limit_stereo_true_peak(
                &left,
                &right,
                sample_rate_hz,
                ceiling_dbtp,
                lookahead_ms,
                release_ms,
            )
        })
        .map_err(PyValueError::new_err)?;
    Ok((hold.audio_buffer(&left)?, hold.audio_buffer(&right)?))
}

fn tonnetz_snapshot_to_dict<'py>(
    py: Python<'py>,
    snap: &fluctara_audio::TonnetzSnapshot,
) -> PyResult<Bound<'py, PyDict>> {
    let d = PyDict::new(py);
    d.set_item("root_pc", snap.triad.root_pc)?;
    d.set_item(
        "mode",
        match snap.triad.mode {
            fluctara_audio::TriadMode::Major => "major",
            fluctara_audio::TriadMode::Minor => "minor",
        },
    )?;
    d.set_item("pitch_classes", snap.triad.pitch_classes().to_vec())?;
    d.set_item("five_limit_ratios", snap.triad.five_limit_ratios().to_vec())?;
    d.set_item("last_transform", snap.last_transform.map(|t| t.as_str()))?;
    d.set_item("transition_count", snap.transition_count)?;
    d.set_item("rendered_frames", snap.rendered_frames)?;
    d.set_item("anchor_hz", snap.anchor_hz)?;
    d.set_item("voice_freqs_hz", snap.voice_freqs_hz.to_vec())?;
    d.set_item("tonic_drift_cents", snap.tonic_drift_cents)?;
    Ok(d)
}

#[pyclass(name = "RustTonnetzHarmonyEngine")]
struct PyTonnetzHarmonyEngine {
    inner: fluctara_audio::TonnetzHarmonyEngine,
}

#[pymethods]
impl PyTonnetzHarmonyEngine {
    #[new]
    #[pyo3(signature = (sample_rate = 48_000, beat_hz = 6.0, seed = 42, options = None))]
    fn new(
        sample_rate: u32,
        beat_hz: f64,
        seed: u64,
        options: Option<&Bound<'_, PyDict>>,
    ) -> PyResult<Self> {
        let mut cfg = fluctara_audio::TonnetzConfig::default_for(sample_rate, beat_hz, seed);
        if let Some(opts) = options {
            if let Some(v) = opts.get_item("tuning_profile")? {
                let s: String = v.extract()?;
                cfg.tuning_profile =
                    fluctara_audio::TuningProfile::parse(&s).map_err(PyValueError::new_err)?;
            }
            if let Some(v) = opts.get_item("anchor_hz")? {
                cfg.anchor_hz = v.extract::<Option<f64>>()?;
            }
            if let Some(v) = opts.get_item("entrainment_mode")? {
                let s: String = v.extract()?;
                cfg.entrainment_mode = match s.as_str() {
                    "binaural_dichotic" => fluctara_audio::TonnetzEntrainmentMode::BinauralDichotic,
                    "amplitude_modulated" => {
                        fluctara_audio::TonnetzEntrainmentMode::AmplitudeModulated
                    }
                    "hybrid" => fluctara_audio::TonnetzEntrainmentMode::Hybrid,
                    other => {
                        return Err(PyValueError::new_err(format!(
                            "unsupported entrainment_mode: {other}"
                        )));
                    }
                };
            }
            if let Some(v) = opts.get_item("am_depth")? {
                cfg.am_depth = v.extract()?;
            }
            if let Some(v) = opts.get_item("chord_duration_s")? {
                cfg.chord_duration_s = v.extract()?;
            }
            if let Some(v) = opts.get_item("transition_s")? {
                cfg.transition_s = v.extract()?;
            }
            if let Some(v) = opts.get_item("harmonic_warmth")? {
                cfg.harmonic_warmth = v.extract()?;
            }
            if let Some(v) = opts.get_item("gain")? {
                cfg.gain = v.extract()?;
            }
        }
        let inner =
            fluctara_audio::TonnetzHarmonyEngine::new(cfg).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    fn snapshot<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        tonnetz_snapshot_to_dict(py, &self.inner.snapshot())
    }

    fn apply_transform<'py>(
        &mut self,
        py: Python<'py>,
        transform: &str,
    ) -> PyResult<Bound<'py, PyDict>> {
        let t =
            fluctara_audio::TonnetzTransform::parse(transform).map_err(PyValueError::new_err)?;
        let snap = self.inner.apply_transform(t);
        tonnetz_snapshot_to_dict(py, &snap)
    }

    fn step_procedural<'py>(&mut self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let snap = self.inner.step_procedural();
        tonnetz_snapshot_to_dict(py, &snap)
    }

    fn render_stereo(&mut self, py: Python<'_>, frames: usize) -> PyResult<(Vec<f32>, Vec<f32>)> {
        if frames == 0 || frames > fluctara_audio::MAX_FUNCTIONAL_SAMPLES {
            return Err(PyValueError::new_err(format!(
                "frames must be in [1, {}]",
                fluctara_audio::MAX_FUNCTIONAL_SAMPLES
            )));
        }
        let mut left = vec![0.0_f32; frames];
        let mut right = vec![0.0_f32; frames];
        py.detach(|| self.inner.process_block(&mut left, &mut right))
            .map_err(PyValueError::new_err)?;
        Ok((left, right))
    }

    #[pyo3(signature = (frames, target_lufs = None, ceiling_dbtp = None))]
    fn render_mastered_stereo<'py>(
        &mut self,
        py: Python<'py>,
        frames: usize,
        target_lufs: Option<f64>,
        ceiling_dbtp: Option<f64>,
    ) -> PyResult<Bound<'py, PyDict>> {
        let res = py
            .detach(|| {
                self.inner
                    .render_mastered_stereo(frames, target_lufs, ceiling_dbtp)
            })
            .map_err(PyValueError::new_err)?;
        let d = PyDict::new(py);
        d.set_item("left", res.left)?;
        d.set_item("right", res.right)?;
        d.set_item("input_lufs", res.input_lufs)?;
        d.set_item("output_lufs", res.output_lufs)?;
        d.set_item("output_true_peak_dbtp", res.output_true_peak_dbtp)?;
        d.set_item("applied_gain_db", res.applied_gain_db)?;
        d.set_item("ceiling_clamped", res.ceiling_clamped)?;
        d.set_item("gated", res.gated)?;
        Ok(d)
    }

    fn reset(&mut self) {
        self.inner.reset();
    }
}

#[pyfunction]
fn py_tonnetz_unanchored_comma_drift_cents(transforms: Vec<String>) -> PyResult<f64> {
    let mut parsed = Vec::with_capacity(transforms.len());
    for label in &transforms {
        parsed.push(fluctara_audio::TonnetzTransform::parse(label).map_err(PyValueError::new_err)?);
    }
    Ok(fluctara_audio::unanchored_multiplicative_comma_drift_cents(
        fluctara_audio::TriadState::tonic_major(),
        &parsed,
    ))
}

/// Non-uniform Gardner partitioned overlap-save FFT convolver exposed to Python.
#[pyclass(name = "RustPartitionedConvolver")]
struct PyPartitionedConvolver {
    inner: PartitionedConvolver,
}

#[pymethods]
impl PyPartitionedConvolver {
    #[new]
    #[pyo3(signature = (ir, sample_rate_hz=48000))]
    fn new(ir: Vec<f32>, sample_rate_hz: u32) -> PyResult<Self> {
        let inner =
            PartitionedConvolver::new(&ir, sample_rate_hz).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    /// Return the impulse-response length in samples.
    #[getter]
    fn ir_len(&self) -> usize {
        self.inner.ir_len()
    }

    /// Return the number of `128`-sample uniform-equivalent FFT partitions.
    #[getter]
    fn num_partitions(&self) -> usize {
        self.inner.num_partitions()
    }

    /// Return the estimated heap memory footprint of this convolver in bytes.
    #[getter]
    fn estimated_memory_bytes(&self) -> usize {
        self.inner.estimated_memory_bytes()
    }

    /// Reset input overlap memory and frequency-domain delay lines to zero.
    fn reset(&mut self) {
        self.inner.reset();
    }

    /// Convolve an input slice through the partitioned overlap-save engine.
    fn process(&mut self, py: Python<'_>, input: Vec<f32>) -> Vec<f32> {
        py.detach(|| self.inner.process_slice(&input))
    }
}

/// Stereo non-uniform partitioned convolver with H-infinity wet normalisation exposed to Python.
#[pyclass(name = "RustStereoPartitionedConvolver")]
struct PyStereoPartitionedConvolver {
    inner: StereoPartitionedConvolver,
}

#[pymethods]
impl PyStereoPartitionedConvolver {
    #[new]
    #[pyo3(signature = (ir_left, ir_right, sample_rate_hz=48000, wet_mix=0.5))]
    fn new(
        ir_left: Vec<f32>,
        ir_right: Vec<f32>,
        sample_rate_hz: u32,
        wet_mix: f64,
    ) -> PyResult<Self> {
        let inner = StereoPartitionedConvolver::new(&ir_left, &ir_right, sample_rate_hz, wet_mix)
            .map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    /// Return the configured wet mix in `[0.0, 1.0]`.
    #[getter]
    fn wet_mix(&self) -> f64 {
        self.inner.wet_mix()
    }

    /// Return the estimated total heap memory footprint of this stereo convolver in bytes.
    #[getter]
    fn estimated_memory_bytes(&self) -> usize {
        self.inner.estimated_memory_bytes()
    }

    /// Update wet mix in `[0.0, 1.0]`.
    fn set_wet_mix(&mut self, wet_mix: f64) -> PyResult<()> {
        self.inner
            .set_wet_mix(wet_mix)
            .map_err(PyValueError::new_err)
    }

    /// Reset left and right convolver histories.
    fn reset(&mut self) {
        self.inner.reset();
    }

    /// Convolve a single exact `128`-frame stereo block.
    fn process_block_128(
        &mut self,
        py: Python<'_>,
        mut left: Vec<f32>,
        mut right: Vec<f32>,
    ) -> PyResult<(Vec<f32>, Vec<f32>)> {
        py.detach(|| self.inner.process_stereo_block_128(&mut left, &mut right))
            .map_err(PyValueError::new_err)?;
        Ok((left, right))
    }
}

/// Synthesise a deterministic synthetic modal room impulse response (`field_recording = false`).
#[pyfunction]
#[pyo3(signature = (preset, sample_rate_hz=48000, duration_s=1.0))]
fn py_generate_synthetic_room_ir(
    py: Python<'_>,
    preset: &str,
    sample_rate_hz: u32,
    duration_s: f64,
) -> PyResult<(Vec<f32>, Vec<f32>)> {
    let kind = SyntheticRoomPreset::parse(preset).map_err(PyValueError::new_err)?;
    py.detach(|| generate_synthetic_room_ir(kind, sample_rate_hz, duration_s))
        .map_err(PyValueError::new_err)
}

/// Convolve stereo PCM with EBU R128 loudness compensation (`±0.5 LUFS`, `<= -1 dBTP`).
#[pyfunction]
#[pyo3(signature = (left, right, ir_left, ir_right, sample_rate_hz=48000, wet_mix=0.5))]
fn py_convolve_stereo_loudness_compensated<'py>(
    py: Python<'py>,
    left: Vec<f32>,
    right: Vec<f32>,
    ir_left: Vec<f32>,
    ir_right: Vec<f32>,
    sample_rate_hz: u32,
    wet_mix: f64,
) -> PyResult<Bound<'py, PyDict>> {
    let res = py
        .detach(|| {
            convolve_stereo_loudness_compensated(
                &left,
                &right,
                &ir_left,
                &ir_right,
                sample_rate_hz,
                wet_mix,
            )
        })
        .map_err(PyValueError::new_err)?;
    let out = PyDict::new(py);
    out.set_item("left", res.left)?;
    out.set_item("right", res.right)?;
    out.set_item("dry_lufs", res.dry_lufs)?;
    out.set_item("output_lufs", res.output_lufs)?;
    out.set_item("output_true_peak_dbtp", res.output_true_peak_dbtp)?;
    out.set_item("compensation_gain_db", res.compensation_gain_db)?;
    Ok(out)
}

/// Return exact cent offsets across one period for a named microtonal tuning lattice.
#[pyfunction]
fn py_tuning_lattice_cents(lattice: &str) -> PyResult<Vec<f64>> {
    let kind = TuningLatticeKind::parse(lattice).map_err(PyValueError::new_err)?;
    Ok(kind.period_cents())
}

/// Resolve a signed scale degree into an exact frequency in hertz for a microtonal lattice.
#[pyfunction]
fn py_tuning_lattice_frequency_hz(lattice: &str, anchor_hz: f64, degree: i32) -> PyResult<f64> {
    let kind = TuningLatticeKind::parse(lattice).map_err(PyValueError::new_err)?;
    kind.degree_frequency_hz(anchor_hz, degree)
        .map_err(PyValueError::new_err)
}

/// Somatic-screen-gated tactile transducer calibration shaper exposed to Python.
#[pyclass(name = "RustTactileProfileShaper")]
struct PyTactileProfileShaper {
    inner: TactileProfileShaper,
}

#[pymethods]
impl PyTactileProfileShaper {
    #[new]
    #[pyo3(signature = (profile_id, sample_rate_hz=48000, no_pacemaker_or_implant=false, no_acute_thrombosis=false, not_pregnant=false, intact_contact_skin=false))]
    fn new(
        profile_id: &str,
        sample_rate_hz: u32,
        no_pacemaker_or_implant: bool,
        no_acute_thrombosis: bool,
        not_pregnant: bool,
        intact_contact_skin: bool,
    ) -> PyResult<Self> {
        let id = TactileTransducerId::parse(profile_id).map_err(PyValueError::new_err)?;
        let screen = SomaticScreenConfirmation {
            no_pacemaker_or_implant,
            no_acute_thrombosis,
            not_pregnant,
            intact_contact_skin,
        };
        let inner = TactileProfileShaper::try_new(id, sample_rate_hz, screen, None)
            .map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    /// Configure optional accelerometer sensitivity and uncalibrated digital proxy taper bounds.
    #[pyo3(signature = (calibration_m_s2_per_fs=None, proxy_eav_a8_fs=None, proxy_elv_a8_fs=None))]
    fn configure_dose(
        &mut self,
        calibration_m_s2_per_fs: Option<f64>,
        proxy_eav_a8_fs: Option<f64>,
        proxy_elv_a8_fs: Option<f64>,
    ) -> PyResult<()> {
        let cfg = VibrationDoseConfig {
            weighting: self.inner.profile().default_weighting,
            calibration_m_s2_per_fs,
            proxy_eav_a8_fs: proxy_eav_a8_fs.unwrap_or(DEFAULT_UNCALIBRATED_PROXY_EAV_A8_FS),
            proxy_elv_a8_fs: proxy_elv_a8_fs.unwrap_or(DEFAULT_UNCALIBRATED_PROXY_ELV_A8_FS),
        };
        self.inner
            .set_dose_config(cfg)
            .map_err(PyValueError::new_err)
    }

    /// Set listener tactile level in `[0.0, 1.0]`.
    fn set_user_level(&mut self, level: f64) {
        self.inner.set_user_level(level);
    }

    /// Set the single physiological-safety supervisor scale factor in `[0.0, 1.0]`.
    fn set_safety_scale(&mut self, scale: f64) {
        self.inner.set_safety_scale(scale);
    }

    /// Return the current effective pre-ceiling linear scale (`<= TACTILE_CEILING_GAIN`).
    fn effective_gain_linear(&self) -> f64 {
        self.inner.effective_gain_linear()
    }

    /// Process a mono sample block deterministically.
    fn process_block(&mut self, py: Python<'_>, input: Vec<f32>) -> Vec<f32> {
        py.detach(|| self.inner.process_block(&input))
    }

    /// Return the cumulative ISO vibration-dose snapshot as a canonical JSON string.
    fn dose_snapshot_json(&self) -> PyResult<String> {
        self.inner
            .dose_snapshot_json()
            .map_err(PyValueError::new_err)
    }

    /// Reset crossover filters, resonance notch, and vibration-dose accumulators.
    fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Deterministic air+bone phase router for hybrid bone-conduction headsets exposed to Python.
#[pyclass(name = "RustShokzBoneConductionRouter")]
struct PyShokzBoneConductionRouter {
    inner: ShokzBoneConductionRouter,
}

type FourChannelPlanar = (Vec<f32>, Vec<f32>, Vec<f32>, Vec<f32>);

#[pymethods]
impl PyShokzBoneConductionRouter {
    #[new]
    #[pyo3(signature = (sample_rate_hz=48000, bone_delay_ms=0.0, bone_trim_db=0.0, invert_bone_polarity=false))]
    fn new(
        sample_rate_hz: u32,
        bone_delay_ms: f64,
        bone_trim_db: f64,
        invert_bone_polarity: bool,
    ) -> PyResult<Self> {
        let cfg = BoneConductionRouteConfig {
            bone_delay_ms,
            bone_trim_db,
            invert_bone_polarity,
        };
        let inner = ShokzBoneConductionRouter::try_new(sample_rate_hz, cfg)
            .map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    /// Set the single physiological-safety scale factor in `[0.0, 1.0]` for the bone stem.
    fn set_safety_scale(&mut self, scale: f64) {
        self.inner.set_safety_scale(scale);
    }

    /// Route stereo air and stereo bone inputs into four planar channels `(air_l, air_r, bone_l, bone_r)`.
    fn process_four_channel(
        &mut self,
        py: Python<'_>,
        air_l: Vec<f32>,
        air_r: Vec<f32>,
        bone_l: Vec<f32>,
        bone_r: Vec<f32>,
    ) -> PyResult<FourChannelPlanar> {
        let out = py
            .detach(|| {
                self.inner
                    .process_four_channel(&air_l, &air_r, &bone_l, &bone_r)
            })
            .map_err(PyValueError::new_err)?;
        Ok((out.air_left, out.air_right, out.bone_left, out.bone_right))
    }

    /// Reset delay-line histories to zero.
    fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Return the canonical JSON list of all primary-source tactile transducer calibration profiles.
#[pyfunction]
fn py_list_tactile_profiles_json() -> PyResult<String> {
    all_tactile_transducer_profiles_json().map_err(PyValueError::new_err)
}

/// Return the canonical JSON specification for one tactile transducer calibration profile.
#[pyfunction]
fn py_get_tactile_profile_json(profile_id: &str) -> PyResult<String> {
    let id = TactileTransducerId::parse(profile_id).map_err(PyValueError::new_err)?;
    tactile_transducer_profile_json(id).map_err(PyValueError::new_err)
}

/// Evaluate exact ISO 2631-1 (`W_k`, `W_d`) or ISO 5349-1 (`W_h`) weighting magnitude at `freq_hz`.
#[pyfunction]
fn py_iso_vibration_weighting_magnitude(
    weighting: &str,
    sample_rate_hz: u32,
    freq_hz: f64,
) -> PyResult<f64> {
    let w = VibrationWeighting::parse(weighting).map_err(PyValueError::new_err)?;
    let tracker =
        VibrationDoseTracker::try_new(sample_rate_hz, VibrationDoseConfig::uncalibrated(w))
            .map_err(PyValueError::new_err)?;
    Ok(tracker.weighting_magnitude_at(freq_hz))
}

pub(super) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<PyBinauralGenerator>()?;
    m.add_class::<PyIsochronicGenerator>()?;
    m.add_class::<PyNoiseGenerator>()?;
    m.add_class::<PySpatialProcessor>()?;
    m.add_class::<PyMultiCarrierMixer>()?;
    m.add_class::<PyChaosEngine>()?;
    m.add_class::<PyGenerativeEngine>()?;
    m.add_class::<PySomaticEngine>()?;
    m.add_class::<PyMonauralBeatGenerator>()?;
    m.add_class::<PySpatialAmProcessor>()?;
    m.add_class::<PyVirtualBassProcessor>()?;
    m.add_class::<PyLookaheadTruePeakLimiter>()?;
    m.add_class::<PySymmetricDcBlocker>()?;
    m.add_class::<PyPartitionedConvolver>()?;
    m.add_class::<PyStereoPartitionedConvolver>()?;
    m.add_function(wrap_pyfunction!(py_map_metatron_xr, m)?)?;
    m.add_function(wrap_pyfunction!(py_generate_synthetic_room_ir, m)?)?;
    m.add_function(wrap_pyfunction!(
        py_convolve_stereo_loudness_compensated,
        m
    )?)?;
    m.add_function(wrap_pyfunction!(py_tuning_lattice_cents, m)?)?;
    m.add_function(wrap_pyfunction!(py_tuning_lattice_frequency_hz, m)?)?;
    m.add_function(wrap_pyfunction!(py_limit_stereo_true_peak, m)?)?;
    m.add_class::<PyTonnetzHarmonyEngine>()?;
    m.add_class::<PyTactileProfileShaper>()?;
    m.add_class::<PyShokzBoneConductionRouter>()?;
    m.add_function(wrap_pyfunction!(
        py_tonnetz_unanchored_comma_drift_cents,
        m
    )?)?;
    m.add_function(wrap_pyfunction!(py_list_tactile_profiles_json, m)?)?;
    m.add_function(wrap_pyfunction!(py_get_tactile_profile_json, m)?)?;
    m.add_function(wrap_pyfunction!(py_iso_vibration_weighting_magnitude, m)?)?;
    Ok(())
}
