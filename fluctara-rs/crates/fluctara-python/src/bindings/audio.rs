// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — PyO3 Audio Bindings

//! Audio generation, spatial processing, mixing, and immersive mapping bindings.

use super::super::*;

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
    fn new(sample_rate: u32) -> Self {
        Self {
            inner: SomaticEngine::new(sample_rate),
        }
    }

    #[pyo3(signature = (pattern, frequency_hz, base_intensity, duration_s))]
    fn generate_pattern(
        &self,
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
        Ok(self
            .inner
            .generate_pattern(p, frequency_hz, base_intensity, duration_s))
    }

    fn map_to_nodes(&self, py: Python<'_>, frequencies: Vec<f64>) -> Vec<Py<PyAny>> {
        let nodes = self.inner.map_to_nodes(&frequencies);
        nodes
            .into_iter()
            .map(|n| {
                let dict = pyo3::types::PyDict::new(py);
                dict.set_item("id", n.id).unwrap();
                dict.set_item("index", n.index).unwrap();
                dict.set_item("label", n.label).unwrap();
                dict.set_item("intensity", n.intensity).unwrap();
                dict.unbind().into_any()
            })
            .collect()
    }
}
#[pyclass(name = "RustGenerativeEngine")]
struct PyGenerativeEngine {
    inner: GenerativeEngine,
}

#[pymethods]
impl PyGenerativeEngine {
    #[new]
    #[pyo3(signature = (model_path, latent_dim = 128, sample_rate = 44100))]
    fn new(model_path: String, latent_dim: usize, sample_rate: u32) -> Self {
        let cfg = GenerativeConfig {
            model_path,
            latent_dim,
            sample_rate,
        };
        Self {
            inner: GenerativeEngine::new(cfg),
        }
    }

    fn generate(&mut self, latent: Vec<f32>) -> PyResult<Vec<f32>> {
        self.inner
            .generate(latent)
            .map_err(pyo3::exceptions::PyRuntimeError::new_err)
    }

    fn create_latent(&self, carrier_hz: f64, beat_hz: f64, phase: f64) -> Vec<f32> {
        self.inner.create_latent(carrier_hz, beat_hz, phase)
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
        let at = match attractor_type {
            "lorenz" => AttractorType::Lorenz,
            "rossler" => AttractorType::Rossler,
            "chen" => AttractorType::Chen,
            "sprott" => AttractorType::Sprott,
            "chua" => AttractorType::Chua,
            "halvorsen" => AttractorType::Halvorsen,
            "thomas" => AttractorType::Thomas,
            "aizawa" => AttractorType::Aizawa,
            _ => {
                return Err(PyValueError::new_err(format!(
                    "invalid attractor type: {}",
                    attractor_type
                )));
            }
        };
        Ok(Self {
            inner: ChaosEngine::new(at, dt),
        })
    }

    fn set_state(&mut self, x: f64, y: f64, z: f64) {
        self.inner.set_state(ChaosPoint::new(x, y, z));
    }

    fn step(&mut self) -> (f64, f64, f64) {
        let p = self.inner.step();
        (p.x, p.y, p.z)
    }

    fn generate_modulation(&mut self, n: usize) -> Vec<f32> {
        self.inner.generate_modulation(n)
    }

    /// Advance `n` steps and return the raw projections, continuing the same trajectory.
    fn raw_modulation(&mut self, n: usize) -> Vec<f64> {
        self.inner.raw_modulation(n)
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
    fn new(sample_rate: u32) -> Self {
        Self {
            inner: BinauralGenerator::new(sample_rate),
        }
    }

    /// Generate stereo binaural beat. Returns (left, right) as lists of f32.
    #[pyo3(signature = (carrier_hz, beat_hz, amplitude, phase_offset, num_samples))]
    fn generate(
        &self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        phase_offset: f64,
        num_samples: usize,
    ) -> (Vec<f32>, Vec<f32>) {
        self.inner
            .generate(carrier_hz, beat_hz, amplitude, phase_offset, num_samples)
    }

    #[allow(clippy::too_many_arguments)]
    #[pyo3(signature = (carrier_hz, beat_hz, amplitude, phase_offset, chaos_engine, chaos_intensity, num_samples))]
    fn generate_chaos_modulated(
        &self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        phase_offset: f64,
        chaos_engine: &mut PyChaosEngine,
        chaos_intensity: f32,
        num_samples: usize,
    ) -> (Vec<f32>, Vec<f32>) {
        self.inner.generate_chaos_modulated(
            carrier_hz,
            beat_hz,
            amplitude,
            phase_offset,
            &mut chaos_engine.inner,
            chaos_intensity,
            num_samples,
        )
    }

    /// Samples `start..start + num_samples` of a chaos-modulated beat, continuing the engine.
    #[expect(
        clippy::too_many_arguments,
        reason = "the Python method mirrors the engine call positionally, as the whole-render method does"
    )]
    #[pyo3(signature = (carrier_hz, beat_hz, amplitude, phase_offset, chaos_engine, chaos_intensity, start, num_samples))]
    fn generate_chaos_modulated_from(
        &self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        phase_offset: f64,
        chaos_engine: &mut PyChaosEngine,
        chaos_intensity: f32,
        start: usize,
        num_samples: usize,
    ) -> (Vec<f32>, Vec<f32>) {
        self.inner.generate_chaos_modulated_from(
            carrier_hz,
            beat_hz,
            amplitude,
            phase_offset,
            &mut chaos_engine.inner,
            chaos_intensity,
            start,
            num_samples,
        )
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
    fn new(sample_rate: u32) -> Self {
        Self {
            inner: IsochronicGenerator::new(sample_rate),
        }
    }

    /// Generate mono isochronic tone. Returns list of f32.
    #[pyo3(signature = (carrier_hz, pulse_hz, amplitude, duty_cycle, edge_samples, num_samples))]
    fn generate(
        &self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        edge_samples: usize,
        num_samples: usize,
    ) -> Vec<f32> {
        self.inner.generate(
            carrier_hz,
            pulse_hz,
            amplitude,
            duty_cycle,
            edge_samples,
            num_samples,
        )
    }

    #[allow(clippy::too_many_arguments)]
    #[pyo3(signature = (carrier_hz, pulse_hz, amplitude, duty_cycle, edge_samples, chaos_engine, chaos_intensity, num_samples))]
    fn generate_chaos_modulated(
        &self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        edge_samples: usize,
        chaos_engine: &mut PyChaosEngine,
        chaos_intensity: f32,
        num_samples: usize,
    ) -> Vec<f32> {
        self.inner.generate_chaos_modulated(
            carrier_hz,
            pulse_hz,
            amplitude,
            duty_cycle,
            edge_samples,
            &mut chaos_engine.inner,
            chaos_intensity,
            num_samples,
        )
    }

    /// Samples `start..start + num_samples` of a chaos-modulated tone, continuing the engine.
    #[expect(
        clippy::too_many_arguments,
        reason = "the Python method mirrors the engine call positionally, as the whole-render method does"
    )]
    #[pyo3(signature = (carrier_hz, pulse_hz, amplitude, duty_cycle, edge_samples, chaos_engine, chaos_intensity, start, num_samples))]
    fn generate_chaos_modulated_from(
        &self,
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
        self.inner.generate_chaos_modulated_from(
            carrier_hz,
            pulse_hz,
            amplitude,
            duty_cycle,
            edge_samples,
            &mut chaos_engine.inner,
            chaos_intensity,
            start,
            num_samples,
        )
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
        if sample_rate == 0 {
            return Err(PyValueError::new_err("sample_rate must be positive"));
        }
        Ok(Self {
            inner: NoiseGenerator::with_sample_rate(seed, sample_rate),
        })
    }

    fn sample_rate(&self) -> u32 {
        self.inner.sample_rate()
    }

    /// Generate colored noise. `color` is one of: "white", "pink", "brown", "blue", "violet".
    #[pyo3(signature = (color, amplitude, num_samples))]
    fn generate(
        &mut self,
        py: Python<'_>,
        color: &str,
        amplitude: f32,
        num_samples: usize,
    ) -> PyResult<Vec<f32>> {
        let nc = parse_noise_color(color)?;
        Ok(py.detach(|| self.inner.generate(nc, amplitude, num_samples)))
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
    fn new(sample_rate: u32) -> Self {
        Self {
            inner: SpatialProcessor::new(sample_rate),
        }
    }

    /// Spatialize mono signal. Returns (left, right) as lists of f32.
    ///
    /// Args:
    ///     mono: mono audio samples
    ///     azimuth: degrees, 0=front, positive=right [-180, 180]
    ///     elevation: degrees, 0=level, positive=up [-90, 90]
    ///     distance: meters from listener
    ///     frequency_hz: dominant frequency for ILD calculation
    #[pyo3(signature = (mono, azimuth, elevation, distance, frequency_hz))]
    fn spatialize(
        &self,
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
        self.inner.spatialize(&mono, &pos, frequency_hz)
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
    ///                      "duty_cycle": f64 (optional), "edge_samples": int (optional)}
    #[new]
    #[pyo3(signature = (carriers, sample_rate = 44100, master_amplitude = 0.85, ramp_seconds = 2.0))]
    fn new(
        carriers: Vec<Bound<'_, PyDict>>,
        sample_rate: u32,
        master_amplitude: f32,
        ramp_seconds: f64,
    ) -> PyResult<Self> {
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
        };

        Ok(Self {
            inner: MultiCarrierMixer::new(mix_cfg),
        })
    }

    /// Generate multi-channel buffers. Returns dict {id: [samples]}.
    fn generate_multichannel(
        &self,
        num_samples: usize,
    ) -> std::collections::HashMap<String, Vec<f32>> {
        self.inner.generate_multichannel(num_samples)
    }
    fn generate(&self, num_samples: usize) -> (Vec<f32>, Vec<f32>) {
        self.inner.generate(num_samples)
    }

    /// Samples `start..start + num_samples` of the mix of `frames` samples, equal to those
    /// samples of `generate(frames)`.
    fn generate_range(
        &self,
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
        Ok(self.inner.generate_range(frames, start, num_samples))
    }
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
    m.add_function(wrap_pyfunction!(py_map_metatron_xr, m)?)?;
    Ok(())
}
