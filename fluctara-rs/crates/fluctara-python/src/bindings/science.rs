// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — PyO3 Scientific and Analytics Bindings

//! Experimental geometry, temporal, cosmic, analytics, stochastic, and quality bindings.

use super::super::*;
use fluctara_analytics::{FederatedAggregator, ProtocolWeights, dp as rust_dp};

// ─── Healing Kuramoto (Lazarus Protocol) ──────────────────────────────────────────────

#[pyclass(name = "RustHealingKuramoto")]
struct PyHealingKuramoto {
    inner: fluctara_physics::HealingKuramoto,
}

#[pymethods]
impl PyHealingKuramoto {
    #[new]
    #[pyo3(signature = (seed = 42))]
    fn new(seed: u64) -> Self {
        let mut engine = fluctara_physics::HealingKuramoto::new();
        engine.randomise_phases(seed);
        Self { inner: engine }
    }

    fn set_target_weights(&mut self, weights: Vec<f64>) {
        self.inner.set_target_weights(&weights);
    }

    fn set_phases(&mut self, phases: Vec<f64>) -> PyResult<()> {
        self.inner
            .set_phases(&phases)
            .map_err(PyValueError::new_err)
    }

    fn step<'py>(
        &mut self,
        py: Python<'py>,
        dt: f64,
        biometric_coherence: f64,
    ) -> PyResult<Bound<'py, PyDict>> {
        // A fixed 16-layer model (microseconds per step) keeps the GIL: releasing it would
        // cost more than the work, and a shared simulator would then race on its borrow.
        let result = self.inner.step(dt, biometric_coherence);
        let dict = PyDict::new(py);
        dict.set_item("phi", result.phi)?;
        dict.set_item("alpha_heal", result.alpha_heal)?;
        dict.set_item("theurgic_mode", result.theurgic_mode)?;
        dict.set_item("vibrana_strength", result.vibrana_strength)?;
        dict.set_item("phases", result.phases)?;
        dict.set_item("layer_coherences", result.layer_coherences)?;
        Ok(dict)
    }

    fn compute_phi(&self) -> f64 {
        self.inner.compute_phi()
    }

    fn phases(&self) -> Vec<f64> {
        self.inner.phases().to_vec()
    }
}

// ─── Vibrana Sacred Geometry ───────────────────────────────────────

#[pyfunction]
fn py_visual_sync<'py>(
    py: Python<'py>,
    audio_freq: f64,
    coherence: f64,
) -> PyResult<Bound<'py, PyDict>> {
    let r = fluctara_audio::sync_with_entrainment(audio_freq, coherence);
    let dict = PyDict::new(py);
    dict.set_item("visual_frequency", r.visual_frequency)?;
    dict.set_item("clamped", r.clamped)?;
    dict.set_item("field_strength", r.field_strength)?;
    dict.set_item("rotation_speed", r.rotation_speed)?;
    dict.set_item("pulse_rate", r.pulse_rate)?;
    dict.set_item("particle_density", r.particle_density)?;
    Ok(dict)
}

#[pyfunction]
fn py_thirteen_fold() -> Vec<(f64, f64)> {
    fluctara_audio::sacred_geometry::thirteen_fold()
        .iter()
        .map(|p| (p.x, p.y))
        .collect()
}

#[pyfunction]
fn py_flower_of_life() -> Vec<(f64, f64, f64)> {
    fluctara_audio::sacred_geometry::flower_of_life()
        .iter()
        .map(|c| (c.cx, c.cy, c.r))
        .collect()
}

#[pyfunction]
fn py_torus(n_major: usize, n_minor: usize) -> Vec<(f64, f64, f64)> {
    fluctara_audio::sacred_geometry::torus(n_major, n_minor)
        .iter()
        .map(|p| (p.x, p.y, p.z))
        .collect()
}

#[pyfunction]
fn py_metatron_cube() -> Vec<(f64, f64)> {
    fluctara_audio::sacred_geometry::metatron_cube()
        .iter()
        .map(|p| (p.x, p.y))
        .collect()
}

// ─── Soundscape ────────────────────────────────────────────────────

#[pyfunction]
#[pyo3(signature = (soundscape_type, sample_rate = 44100, duration_s = 10.0, intensity = 0.5, seed = 42))]
fn py_generate_soundscape(
    py: Python<'_>,
    soundscape_type: &str,
    sample_rate: u32,
    duration_s: f64,
    intensity: f64,
    seed: u64,
) -> (Vec<f64>, f64) {
    let st = fluctara_audio::SoundscapeType::parse(soundscape_type);
    let (samples_f32, peak_f32) = py.detach(|| {
        fluctara_audio::generate_soundscape(st, sample_rate, duration_s, intensity, seed)
    });
    (
        samples_f32.into_iter().map(|s| s as f64).collect(),
        peak_f32 as f64,
    )
}

/// Mix planar carrier PCM with a deterministic, separately receipted
/// environmental bus.
///
/// The JSON request is parsed directly into the Rust contract. A valid request
/// that fails an integrity or true-peak gate returns empty composite channels
/// and a failed receipt; malformed requests raise `ValueError`.
type PyEnvironmentalMixResult = (Vec<Vec<f32>>, Vec<Vec<f32>>, String);

#[pyfunction]
fn py_mix_environmental_soundscape(
    py: Python<'_>,
    carrier_channels: Vec<Vec<f32>>,
    config_json: &str,
) -> PyResult<PyEnvironmentalMixResult> {
    let config = serde_json::from_str::<fluctara_audio::EnvironmentalMixConfig>(config_json)
        .map_err(|error| {
            PyValueError::new_err(format!("invalid environmental mix config: {error}"))
        })?;
    let outcome = py
        .detach(|| fluctara_audio::mix_environmental_soundscape(&carrier_channels, &config))
        .map_err(PyValueError::new_err)?;
    let receipt = serde_json::to_string(&outcome.receipt).map_err(|error| {
        PyValueError::new_err(format!(
            "environmental receipt serialization failed: {error}"
        ))
    })?;
    Ok((
        outcome.output_channels,
        outcome.environmental_channels,
        receipt,
    ))
}

/// Render one stateless granular ambience span from mono float32 material.
///
/// Mirrors `fluctara.audio.ambient_granular.render_grains` bit for bit so
/// Python and native renders agree on every sample.
#[pyfunction]
fn py_render_grains(
    py: Python<'_>,
    samples: Vec<f32>,
    clips: Vec<(usize, usize)>,
    schedule: (usize, usize),
    seed: u64,
    start_frame: u64,
    frame_count: usize,
) -> PyResult<Vec<f32>> {
    let (grain_frames, overlap) = schedule;
    let extents: Vec<fluctara_audio::GrainClipExtent> = clips
        .into_iter()
        .map(|(start, count)| fluctara_audio::GrainClipExtent {
            start_frame: start,
            frame_count: count,
        })
        .collect();
    let parsed_schedule =
        fluctara_audio::GrainSchedule::new(grain_frames, overlap).map_err(PyValueError::new_err)?;
    py.detach(|| {
        fluctara_audio::render_grains(
            &samples,
            &extents,
            &parsed_schedule,
            seed,
            start_frame,
            frame_count,
        )
    })
    .map_err(PyValueError::new_err)
}

/// Mix planar carrier PCM with a verified in-memory granular environmental bed.
///
/// Re-verifies every supplied grain library manifest and payload digest fail-closed
/// before rendering and mixing through `mix_environmental_soundscape_with_material`.
#[pyfunction]
#[pyo3(signature = (
    carrier_channels,
    config_json,
    library_manifest_json,
    library_samples,
    previous_library = None,
    ultrasonic_bed_guard = false,
))]
fn py_mix_granular_soundscape(
    py: Python<'_>,
    carrier_channels: Vec<Vec<f32>>,
    config_json: &str,
    library_manifest_json: &str,
    library_samples: Vec<f32>,
    previous_library: Option<(String, Vec<f32>)>,
    ultrasonic_bed_guard: bool,
) -> PyResult<PyEnvironmentalMixResult> {
    let config = serde_json::from_str::<fluctara_audio::EnvironmentalMixConfig>(config_json)
        .map_err(|error| {
            PyValueError::new_err(format!("invalid environmental mix config: {error}"))
        })?;
    let current_manifest = fluctara_audio::parse_manifest(library_manifest_json.as_bytes())
        .map_err(PyValueError::new_err)?;
    let current_payload: Vec<u8> = library_samples
        .iter()
        .flat_map(|sample| sample.to_le_bytes())
        .collect();
    let verified_current_samples =
        fluctara_audio::verify_payload(&current_manifest, &current_payload)
            .map_err(PyValueError::new_err)?;
    let current_library = fluctara_audio::GrainLibrary {
        manifest: current_manifest,
        samples: verified_current_samples,
    };
    let previous_verified = match previous_library {
        Some((prev_manifest_json, prev_samples)) => {
            let prev_manifest = fluctara_audio::parse_manifest(prev_manifest_json.as_bytes())
                .map_err(PyValueError::new_err)?;
            let prev_payload: Vec<u8> = prev_samples
                .iter()
                .flat_map(|sample| sample.to_le_bytes())
                .collect();
            let verified_prev_samples =
                fluctara_audio::verify_payload(&prev_manifest, &prev_payload)
                    .map_err(PyValueError::new_err)?;
            Some(fluctara_audio::GrainLibrary {
                manifest: prev_manifest,
                samples: verified_prev_samples,
            })
        }
        None => None,
    };
    let outcome = py
        .detach(|| {
            let material = fluctara_audio::GranularMixMaterial {
                current: &current_library,
                previous: previous_verified.as_ref(),
            };
            fluctara_audio::mix_environmental_soundscape_with_material(
                &carrier_channels,
                &config,
                Some(&material),
                ultrasonic_bed_guard,
            )
        })
        .map_err(PyValueError::new_err)?;
    let receipt = serde_json::to_string(&outcome.receipt).map_err(|error| {
        PyValueError::new_err(format!(
            "environmental receipt serialization failed: {error}"
        ))
    })?;
    Ok((
        outcome.output_channels,
        outcome.environmental_channels,
        receipt,
    ))
}

/// Observe RMS, peak, and crest factor for one rendered mono source stem.
#[pyfunction]
fn py_observe_source_crest(py: Python<'_>, samples: Vec<f32>) -> PyResult<String> {
    let observation = py.detach(|| fluctara_audio::observe_source_crest(&samples));
    serde_json::to_string(&observation).map_err(|error| {
        PyValueError::new_err(format!("source crest serialization failed: {error}"))
    })
}

/// Solve carrier scaling and bed gain for a requested bed-to-carrier RMS ratio.
#[pyfunction]
fn py_solve_bed_carrier_balance(
    carrier_peak_linear: f64,
    carrier_crest_linear: f64,
    bed_reference_rms_linear: f64,
    bed_crest_db: f64,
    requested_ratio_db: f64,
    peak_sum_ceiling_linear: f64,
    policy: &str,
) -> PyResult<String> {
    let parsed_policy = match policy {
        "derive_carrier_scale" => fluctara_audio::CarrierBalancePolicy::DeriveCarrierScale,
        "fixed_carrier" => fluctara_audio::CarrierBalancePolicy::FixedCarrier,
        _ => return Err(PyValueError::new_err("unsupported_carrier_balance_policy")),
    };
    let solution = fluctara_audio::solve_bed_carrier_balance(
        carrier_peak_linear,
        carrier_crest_linear,
        bed_reference_rms_linear,
        bed_crest_db,
        requested_ratio_db,
        peak_sum_ceiling_linear,
        parsed_policy,
    )
    .map_err(PyValueError::new_err)?;
    serde_json::to_string(&solution)
        .map_err(|error| PyValueError::new_err(format!("balance serialization failed: {error}")))
}

/// Observe one integrity probe over a bounded interval of an existing capture.
///
/// The whole-capture path scales its own frequency tolerance by the length it is
/// handed, so a short interval passes it against a limit that carries no
/// information. This reports the sample-wise reconstruction error, which needs
/// no cycles, and withholds the spectral observation unless the interval could
/// have carried it, saying how many frames that would have taken.
#[pyfunction]
fn py_observe_probe_interval(
    py: Python<'_>,
    probe_json: &str,
    carrier_channels: Vec<Vec<f32>>,
    reconstructed_channels: Vec<Vec<f32>>,
    bed_channels: Vec<Vec<f32>>,
    sample_rate_hz: u32,
    interval_json: &str,
) -> PyResult<String> {
    let probe = serde_json::from_str::<fluctara_audio::IntegrityProbe>(probe_json)
        .map_err(|error| PyValueError::new_err(format!("invalid integrity probe: {error}")))?;
    let interval = serde_json::from_str::<fluctara_audio::ObservationInterval>(interval_json)
        .map_err(|error| PyValueError::new_err(format!("invalid observation interval: {error}")))?;
    let observation = py
        .detach(|| {
            fluctara_audio::observe_probe_interval(
                &probe,
                &carrier_channels,
                &reconstructed_channels,
                &bed_channels,
                sample_rate_hz,
                &interval,
            )
        })
        .map_err(PyValueError::new_err)?;
    serde_json::to_string(&observation).map_err(|error| {
        PyValueError::new_err(format!("observation serialization failed: {error}"))
    })
}

/// Verify the canonical digest and decision invariants of an environmental
/// component receipt without accepting any audio or user-controlled path.
#[pyfunction]
fn py_verify_environmental_mix_receipt(receipt_json: &str) -> PyResult<bool> {
    let receipt = serde_json::from_str::<fluctara_audio::EnvironmentalMixReceipt>(receipt_json)
        .map_err(|error| {
            PyValueError::new_err(format!("invalid environmental receipt: {error}"))
        })?;
    Ok(fluctara_audio::verify_environmental_mix_receipt(&receipt))
}

/// Build one bounded, active procedural source and return PCM plus its canonical
/// Rust manifest. Withdrawn, unknown, malformed, oversized, or failed builds
/// never return publishable PCM.
#[pyfunction]
fn py_build_procedural_soundscape_asset(
    py: Python<'_>,
    request_json: &str,
) -> PyResult<(Vec<f32>, String)> {
    let request = serde_json::from_str::<fluctara_audio::SoundscapeBuildRequest>(request_json)
        .map_err(|error| {
            PyValueError::new_err(format!("invalid soundscape build request: {error}"))
        })?;
    let outcome = py
        .detach(|| fluctara_audio::build_procedural_soundscape_asset(&request))
        .map_err(PyValueError::new_err)?;
    let manifest = serde_json::to_string(&outcome.manifest).map_err(|error| {
        PyValueError::new_err(format!(
            "soundscape build manifest serialization failed: {error}"
        ))
    })?;
    Ok((outcome.samples, manifest))
}

// ─── Temporal Intelligence ─────────────────────────────────────────

/// Largest number of samples read per hold of the interpreter lock.
const SAMPLE_CHUNK: usize = 1 << 16;

/// How long the interpreter is left free between chunks, so a waiting thread can take it.
///
/// Releasing and at once retaking the lock does not let a waiting thread in: the releasing
/// thread retakes it before the waiter wakes. Each retake also counts as a switch, which
/// stops the waiter from ever asking for one.
const HANDOVER: std::time::Duration = std::time::Duration::from_micros(100);

/// Read a sample sequence into Rust without holding the interpreter for its whole length.
///
/// The samples are read in place, [`SAMPLE_CHUNK`] at a time. Between chunks the
/// interpreter is left free for [`HANDOVER`], so other Python threads keep running.
/// A copy taken first would cost as long a hold as the read it avoids, once to make and
/// once to free.
///
/// Changes another thread makes between chunks:
/// - **A list:** the items present when reading began are read, stopping early if the list
///   is shortened.
/// - **Another sequence** (tuple, `array('d')`): it is read through its own iterator,
///   exactly as a Python `for` loop over it would read it.
///
/// Floats are read directly, and any other item is converted as before. A string, or an
/// object that is not a Python sequence (a NumPy array is not one), is read exactly as
/// before, in one hold.
fn detached_samples(py: Python<'_>, data: &Bound<'_, PyAny>) -> PyResult<Vec<f64>> {
    if let Ok(list) = data.cast::<pyo3::types::PyList>() {
        let mut samples = Vec::with_capacity(list.len());
        let mut items = list.iter();
        loop {
            let before = samples.len();
            for item in items.by_ref().take(SAMPLE_CHUNK) {
                samples.push(sample_value(&item)?);
            }
            if samples.len() - before < SAMPLE_CHUNK {
                return Ok(samples);
            }
            py.detach(|| std::thread::sleep(HANDOVER));
        }
    }
    if data.is_instance_of::<pyo3::types::PyString>() {
        return data.extract();
    }
    let Ok(sequence) = data.cast::<pyo3::types::PySequence>() else {
        return data.extract();
    };
    let mut samples = Vec::with_capacity(sequence.len()?);
    let mut items = sequence.try_iter()?;
    loop {
        let before = samples.len();
        for item in items.by_ref().take(SAMPLE_CHUNK) {
            samples.push(sample_value(&item?)?);
        }
        if samples.len() - before < SAMPLE_CHUNK {
            return Ok(samples);
        }
        py.detach(|| std::thread::sleep(HANDOVER));
    }
}

/// Read one sample: a float directly, anything else through its numeric conversion.
fn sample_value(item: &Bound<'_, PyAny>) -> PyResult<f64> {
    match item.cast::<pyo3::types::PyFloat>() {
        Ok(value) => Ok(value.value()),
        Err(_) => item.extract::<f64>(),
    }
}

#[pyfunction]
#[pyo3(signature = (data, sample_rate, min_freq = 0.001, max_freq = 1.0))]
fn py_detect_cycles(
    py: Python<'_>,
    data: &Bound<'_, PyAny>,
    sample_rate: f64,
    min_freq: f64,
    max_freq: f64,
) -> PyResult<Vec<(f64, f64, f64, f64)>> {
    let samples = detached_samples(py, data)?;
    Ok(py.detach(|| {
        fluctara_analytics::temporal::detect_cycles(&samples, sample_rate, min_freq, max_freq)
    }))
}

#[pyfunction]
fn py_detect_trend(data: Vec<f64>) -> (f64, f64, i32) {
    fluctara_analytics::temporal::detect_trend(&data)
}

#[pyfunction]
#[pyo3(signature = (a, b, max_lag = 100))]
fn py_cross_correlate(py: Python<'_>, a: Vec<f64>, b: Vec<f64>, max_lag: usize) -> (f64, i32) {
    py.detach(|| fluctara_analytics::temporal::cross_correlate(&a, &b, max_lag))
}

// ─── Astrology Ephemeris ───────────────────────────────────────────

#[pyfunction]
fn py_planet_longitude(planet: &str, jd: f64) -> Option<f64> {
    fluctara_analytics::astrology::planet_longitude(planet, jd)
}

#[pyfunction]
fn py_all_positions(jd: f64) -> Vec<(String, f64, String, f64, f64)> {
    fluctara_analytics::astrology::all_positions(jd)
        .into_iter()
        .map(|(name, lon, sign, deg, speed)| (name.to_string(), lon, sign.to_string(), deg, speed))
        .collect()
}

#[pyfunction]
fn py_compute_aspects(jd: f64) -> Vec<(String, String, String, f64, f64)> {
    fluctara_analytics::astrology::compute_aspects(jd)
        .into_iter()
        .map(|(p1, p2, asp, orb, strength)| {
            (
                p1.to_string(),
                p2.to_string(),
                asp.to_string(),
                orb,
                strength,
            )
        })
        .collect()
}

#[pyfunction]
fn py_ascendant(jd: f64, longitude: f64, latitude: f64) -> f64 {
    fluctara_analytics::astrology::ascendant(jd, longitude, latitude)
}

#[pyfunction]
fn py_julian_day(year: i32, month: u32, day: u32, hour: u32, minute: u32, second: u32) -> f64 {
    fluctara_analytics::astrology::julian_day(year, month, day, hour, minute, second)
}

#[pyfunction]
fn py_equatorial_to_ecliptic(ra_deg: f64, dec_deg: f64) -> (f64, f64) {
    fluctara_analytics::astrology::equatorial_to_ecliptic(ra_deg, dec_deg)
}

#[pyfunction]
fn py_equatorial_to_galactic(ra_deg: f64, dec_deg: f64) -> (f64, f64) {
    fluctara_analytics::astrology::equatorial_to_galactic(ra_deg, dec_deg)
}

// ─── CGP (already in Rust, add PyO3) ──────────────────────────────

#[pyfunction]
fn py_cgp_ecliptic_longitude(planet: &str, jd: f64) -> Option<f64> {
    fluctara_physics::cgp::ecliptic_longitude(planet, jd)
}

#[pyfunction]
fn py_cgp_angular_separation(lon1: f64, lon2: f64) -> f64 {
    fluctara_physics::cgp::angular_separation(lon1, lon2)
}

/// Return the native octave mapping in `[100,1000]` Hz for period days.
/// Nonpositive/nonfinite seconds or an overflowing reciprocal return NaN.
/// The public Python facade instead raises ValueError before selecting a backend.
/// This is arithmetic transposition, not a planetary emission or biological effect.
#[pyfunction]
fn py_planetary_frequency_hz(period_days: f64) -> f64 {
    fluctara_physics::cgp::planetary_frequency_hz(period_days)
}

// ─── Washout Decay ─────────────────────────────────────────────────

#[pyfunction]
fn py_estimate_half_life(peak: f64, times: Vec<f64>, effects: Vec<f64>) -> Option<f64> {
    fluctara_analytics::wellness::estimate_half_life(peak, &times, &effects)
}

// ─── Wellness Analytics ────────────────────────────────────────────

#[pyfunction]
fn py_ewma(data: Vec<f64>, alpha: f64) -> Vec<f64> {
    fluctara_analytics::wellness::ewma(&data, alpha)
}

#[pyfunction]
fn py_sma(data: Vec<f64>, window: usize) -> Vec<f64> {
    fluctara_analytics::wellness::sma(&data, window)
}

#[pyfunction]
fn py_risk_score(features: Vec<f64>, weights: Vec<f64>) -> f64 {
    fluctara_analytics::wellness::risk_score(&features, &weights)
}

#[pyfunction]
fn py_risk_level(score: f64) -> &'static str {
    fluctara_analytics::wellness::risk_level(score)
}

#[pyfunction]
fn py_linear_predict(data: Vec<f64>, n_ahead: usize) -> Vec<f64> {
    fluctara_analytics::wellness::linear_predict(&data, n_ahead)
}

#[pyfunction]
fn py_std_dev(data: Vec<f64>) -> f64 {
    fluctara_analytics::wellness::std_dev(&data)
}

// ─── Session Scoring & Biometric Compatibility ──────────────────

#[pyfunction]
#[pyo3(signature = (goal, metrics))]
fn py_score_session_record(goal: u8, metrics: [f64; 6]) -> f64 {
    fluctara_analytics::wellness::score_session_record(goal, &metrics)
}

#[pyfunction]
#[pyo3(signature = (stress, recovery, hrv, heart_rate, goal))]
fn py_biometric_goal_bonus(stress: f64, recovery: f64, hrv: f64, heart_rate: f64, goal: u8) -> f64 {
    fluctara_analytics::wellness::biometric_goal_bonus(stress, recovery, hrv, heart_rate, goal)
}

#[pyfunction]
#[pyo3(signature = (scores, weights))]
fn py_weighted_effectiveness_mean(scores: Vec<f64>, weights: Vec<f64>) -> f64 {
    fluctara_analytics::wellness::weighted_effectiveness_mean(&scores, &weights)
}

// ─── Analytics: Federated Aggregator ──────────────────────────────

#[pyfunction]
#[pyo3(signature = (target_hz, sample_rate = 256, n = 256))]
fn py_synthetic_eeg_signal(target_hz: f64, sample_rate: u32, n: usize) -> Vec<f64> {
    fluctara_analytics::wellness::synthetic_eeg_signal(target_hz, sample_rate, n)
}

#[pyfunction]
#[pyo3(signature = (durations, elapsed))]
fn py_breath_cycle_phase(durations: Vec<f64>, elapsed: f64) -> (usize, f64, u64) {
    fluctara_analytics::wellness::breath_cycle_phase(&durations, elapsed)
}

#[pyclass(name = "RustProtocolWeights", from_py_object)]
#[derive(Clone)]
struct PyProtocolWeights {
    inner: ProtocolWeights,
}

#[pymethods]
impl PyProtocolWeights {
    #[new]
    fn new(
        protocol_id: String,
        parameters: std::collections::HashMap<String, f64>,
        evs_score: f64,
    ) -> Self {
        Self {
            inner: ProtocolWeights {
                protocol_id,
                parameters,
                evs_score,
            },
        }
    }

    #[getter]
    fn protocol_id(&self) -> String {
        self.inner.protocol_id.clone()
    }
    #[getter]
    fn parameters(&self) -> std::collections::HashMap<String, f64> {
        self.inner.parameters.clone()
    }
    #[getter]
    fn evs_score(&self) -> f64 {
        self.inner.evs_score
    }
}

#[pyclass(name = "RustFederatedAggregator")]
struct PyFederatedAggregator {
    inner: FederatedAggregator,
}

#[pymethods]
impl PyFederatedAggregator {
    #[new]
    #[pyo3(signature = (epsilon = 1.0, delta = 1e-5, clip_norm = 1.0, mechanism = "laplace"))]
    fn new(epsilon: f64, delta: f64, clip_norm: f64, mechanism: &str) -> PyResult<Self> {
        let mechanism = rust_dp::DpMechanism::from_name(mechanism)
            .ok_or_else(|| PyValueError::new_err("mechanism must be 'laplace' or 'gaussian'"))?;
        Ok(Self {
            inner: FederatedAggregator::new(epsilon, delta, clip_norm, mechanism),
        })
    }

    /// Per-coordinate noise scale for `n` participants (None → refuse release).
    fn noise_scale(&self, n: usize) -> Option<f64> {
        self.inner.noise_scale(n)
    }

    fn aggregate(&self, updates: Vec<PyProtocolWeights>) -> Option<PyProtocolWeights> {
        let weights: Vec<ProtocolWeights> = updates.into_iter().map(|pw| pw.inner).collect();
        self.inner
            .aggregate(weights)
            .map(|inner| PyProtocolWeights { inner })
    }
}

// ─── Stochastic Computing: PyStochasticSCPN ───────────────────────

#[pyclass(name = "RustStochasticSCPN")]
struct PyStochasticSCPN {
    inner: StochasticSCPN,
}

#[pymethods]
impl PyStochasticSCPN {
    #[new]
    #[pyo3(signature = (num_oscillators, bit_len = 1024, dt = 0.01, seed = None))]
    fn new(num_oscillators: usize, bit_len: usize, dt: f64, seed: Option<u64>) -> PyResult<Self> {
        let inner = match seed {
            Some(s) => StochasticSCPN::new_seeded(num_oscillators, bit_len, dt, s)
                .map_err(|e| pyo3::exceptions::PyValueError::new_err(e.to_string()))?,
            None => StochasticSCPN::new(num_oscillators, bit_len, dt),
        };
        Ok(Self { inner })
    }

    fn step(&mut self, py: Python<'_>) -> PyResult<()> {
        py.detach(|| self.inner.try_step().map(|_| ()).map_err(|e| e.to_string()))
            .map_err(pyo3::exceptions::PyValueError::new_err)
    }

    #[getter]
    fn phases(&self) -> Vec<f64> {
        self.inner.phases.clone()
    }

    #[getter]
    fn last_coupling_scale(&self) -> f64 {
        self.inner.last_coupling_scale()
    }

    fn set_phases(&mut self, phases: Vec<f64>) -> PyResult<()> {
        if phases.len() != self.inner.num_oscillators || !phases.iter().all(|v| v.is_finite()) {
            return Err(pyo3::exceptions::PyValueError::new_err(
                "phases must be finite and match num_oscillators",
            ));
        }
        self.inner.phases = phases;
        Ok(())
    }

    fn set_omegas(&mut self, omegas: Vec<f64>) -> PyResult<()> {
        if omegas.len() != self.inner.num_oscillators || !omegas.iter().all(|v| v.is_finite()) {
            return Err(pyo3::exceptions::PyValueError::new_err(
                "omegas must be finite and match num_oscillators",
            ));
        }
        self.inner.omegas = omegas;
        Ok(())
    }

    fn set_coupling_matrix(&mut self, matrix: Vec<Vec<f64>>) -> PyResult<f64> {
        let n = self.inner.num_oscillators;
        if matrix.len() != n || matrix.iter().any(|row| row.len() != n) {
            return Err(pyo3::exceptions::PyValueError::new_err(
                "coupling_matrix must be num_oscillators x num_oscillators",
            ));
        }
        let mut max_abs = 0.0_f64;
        for (i, row) in matrix.iter().enumerate() {
            for (j, &val) in row.iter().enumerate() {
                if !val.is_finite() {
                    return Err(pyo3::exceptions::PyValueError::new_err(
                        "coupling_matrix entries must be finite",
                    ));
                }
                if i != j {
                    max_abs = max_abs.max(val.abs());
                }
            }
        }
        self.inner.coupling_matrix = matrix;
        Ok(if max_abs > 1.0 { max_abs } else { 1.0 })
    }
}

// ─── AI: PyArcaneSapienceEngine ────────────────────────────────────

#[pyclass(name = "RustArcaneSapienceEngine")]
struct PyArcaneSapienceEngine {
    inner: ArcaneSapienceEngine,
}

#[pymethods]
impl PyArcaneSapienceEngine {
    #[new]
    #[pyo3(signature = (model_path))]
    fn new(model_path: &str) -> Self {
        Self {
            inner: ArcaneSapienceEngine::new(model_path),
        }
    }

    fn generate_response(
        &self,
        py: Python<'_>,
        system_prompt: &str,
        user_message: &str,
        biometric_context: &str,
    ) -> String {
        py.detach(|| {
            self.inner
                .generate_response(system_prompt, user_message, biometric_context)
        })
    }
}

// ─── Audio Quality Kernel ───────────────────────────────────────────

/// Analyze planar PCM with the versioned native quality kernel.
///
/// The potentially long DSP pass detaches from the Python interpreter. The
/// return value is canonical JSON so Python build tooling can persist the exact
/// native receipt without reconstructing Rust structs through untyped objects.
#[pyfunction]
#[pyo3(signature = (channels, sample_rate_hz, boundaries = Vec::new(), config_json = None))]
fn py_analyze_audio_quality(
    py: Python<'_>,
    channels: Vec<Vec<f32>>,
    sample_rate_hz: u32,
    boundaries: Vec<usize>,
    config_json: Option<String>,
) -> PyResult<String> {
    let mut config = match config_json.as_ref() {
        Some(json) => serde_json::from_str::<QualityConfig>(json)
            .map_err(|error| PyValueError::new_err(format!("invalid quality config: {error}")))?,
        None => QualityConfig::default(),
    };
    if config_json.is_none() {
        config.sample_rate_hz = sample_rate_hz;
    } else if config.sample_rate_hz != sample_rate_hz {
        return Err(PyValueError::new_err(
            "sample_rate_hz must match the versioned quality configuration",
        ));
    }
    let report = py
        .detach(|| analyze_quality(&channels, &boundaries, &config))
        .map_err(PyValueError::new_err)?;
    serde_json::to_string(&report).map_err(|error| {
        PyValueError::new_err(format!("quality report serialization failed: {error}"))
    })
}

/// Measure the supported file-based EBU Mode surface over planar PCM.
#[pyfunction]
fn py_measure_ebu_mode(
    py: Python<'_>,
    channels: Vec<Vec<f32>>,
    sample_rate_hz: u32,
) -> PyResult<String> {
    let measurement = py
        .detach(|| fluctara_audio::measure_ebu_mode(&channels, sample_rate_hz, None))
        .map_err(PyValueError::new_err)?;
    serde_json::to_string(&measurement).map_err(|error| {
        PyValueError::new_err(format!(
            "EBU Mode measurement serialization failed: {error}"
        ))
    })
}

/// Compare an aligned decoded codec round-trip with its planar PCM reference.
#[pyfunction]
fn py_observe_codec_survival(
    py: Python<'_>,
    reference: Vec<Vec<f32>>,
    decoded: Vec<Vec<f32>>,
) -> PyResult<String> {
    let observation = py
        .detach(|| observe_codec_survival(&reference, &decoded))
        .map_err(PyValueError::new_err)?;
    serde_json::to_string(&observation).map_err(|error| {
        PyValueError::new_err(format!("codec observation serialization failed: {error}"))
    })
}

/// Produce a uniform-gain mastering plan from an exact native report.
#[pyfunction]
fn py_plan_audio_mastering(
    report_json: &str,
    target_integrated_lufs: f64,
    true_peak_ceiling_dbtp: f64,
) -> PyResult<String> {
    let report: QualityReport = serde_json::from_str(report_json)
        .map_err(|error| PyValueError::new_err(format!("invalid quality report: {error}")))?;
    let plan = plan_mastering_gain(&report, target_integrated_lufs, true_peak_ceiling_dbtp)
        .map_err(PyValueError::new_err)?;
    serde_json::to_string(&plan).map_err(|error| {
        PyValueError::new_err(format!("mastering plan serialization failed: {error}"))
    })
}

/// Compute the bounded decoded-PCM similarity fingerprint.
#[pyfunction]
fn py_audio_fingerprint(
    py: Python<'_>,
    samples: Vec<f64>,
    sample_rate_hz: u32,
) -> PyResult<String> {
    py.detach(|| audio_fingerprint(&samples, sample_rate_hz))
        .map_err(PyValueError::new_err)
}

/// Compare two version-one decoded-PCM fingerprints.
#[pyfunction]
fn py_fingerprint_similarity(left: &str, right: &str) -> PyResult<f64> {
    fingerprint_similarity(left, right).map_err(PyValueError::new_err)
}

pub(super) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<PyHealingKuramoto>()?;
    m.add_class::<PyFederatedAggregator>()?;
    m.add_class::<PyProtocolWeights>()?;
    m.add_class::<PyStochasticSCPN>()?;
    m.add_class::<PyArcaneSapienceEngine>()?;
    m.add_function(wrap_pyfunction!(py_visual_sync, m)?)?;
    m.add_function(wrap_pyfunction!(py_thirteen_fold, m)?)?;
    m.add_function(wrap_pyfunction!(py_flower_of_life, m)?)?;
    m.add_function(wrap_pyfunction!(py_torus, m)?)?;
    m.add_function(wrap_pyfunction!(py_metatron_cube, m)?)?;
    m.add_function(wrap_pyfunction!(py_generate_soundscape, m)?)?;
    m.add_function(wrap_pyfunction!(py_mix_environmental_soundscape, m)?)?;
    m.add_function(wrap_pyfunction!(py_mix_granular_soundscape, m)?)?;
    m.add_function(wrap_pyfunction!(py_render_grains, m)?)?;
    m.add_function(wrap_pyfunction!(py_observe_source_crest, m)?)?;
    m.add_function(wrap_pyfunction!(py_solve_bed_carrier_balance, m)?)?;
    m.add_function(wrap_pyfunction!(py_observe_probe_interval, m)?)?;
    m.add_function(wrap_pyfunction!(py_verify_environmental_mix_receipt, m)?)?;
    m.add_function(wrap_pyfunction!(py_build_procedural_soundscape_asset, m)?)?;
    m.add_function(wrap_pyfunction!(py_detect_cycles, m)?)?;
    m.add_function(wrap_pyfunction!(py_detect_trend, m)?)?;
    m.add_function(wrap_pyfunction!(py_cross_correlate, m)?)?;
    m.add_function(wrap_pyfunction!(py_planet_longitude, m)?)?;
    m.add_function(wrap_pyfunction!(py_all_positions, m)?)?;
    m.add_function(wrap_pyfunction!(py_compute_aspects, m)?)?;
    m.add_function(wrap_pyfunction!(py_ascendant, m)?)?;
    m.add_function(wrap_pyfunction!(py_julian_day, m)?)?;
    m.add_function(wrap_pyfunction!(py_equatorial_to_ecliptic, m)?)?;
    m.add_function(wrap_pyfunction!(py_equatorial_to_galactic, m)?)?;
    m.add_function(wrap_pyfunction!(py_cgp_ecliptic_longitude, m)?)?;
    m.add_function(wrap_pyfunction!(py_cgp_angular_separation, m)?)?;
    m.add_function(wrap_pyfunction!(py_planetary_frequency_hz, m)?)?;
    m.add_function(wrap_pyfunction!(py_estimate_half_life, m)?)?;
    m.add_function(wrap_pyfunction!(py_score_session_record, m)?)?;
    m.add_function(wrap_pyfunction!(py_biometric_goal_bonus, m)?)?;
    m.add_function(wrap_pyfunction!(py_weighted_effectiveness_mean, m)?)?;
    m.add_function(wrap_pyfunction!(py_ewma, m)?)?;
    m.add_function(wrap_pyfunction!(py_sma, m)?)?;
    m.add_function(wrap_pyfunction!(py_risk_score, m)?)?;
    m.add_function(wrap_pyfunction!(py_risk_level, m)?)?;
    m.add_function(wrap_pyfunction!(py_linear_predict, m)?)?;
    m.add_function(wrap_pyfunction!(py_std_dev, m)?)?;
    m.add_function(wrap_pyfunction!(py_analyze_audio_quality, m)?)?;
    m.add_function(wrap_pyfunction!(py_measure_ebu_mode, m)?)?;
    m.add_function(wrap_pyfunction!(py_observe_codec_survival, m)?)?;
    m.add_function(wrap_pyfunction!(py_plan_audio_mastering, m)?)?;
    m.add_function(wrap_pyfunction!(py_audio_fingerprint, m)?)?;
    m.add_function(wrap_pyfunction!(py_fingerprint_similarity, m)?)?;
    m.add_function(wrap_pyfunction!(py_synthetic_eeg_signal, m)?)?;
    m.add_function(wrap_pyfunction!(py_breath_cycle_phase, m)?)?;
    Ok(())
}
