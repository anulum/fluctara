// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — PyO3 Signal and Control Bindings

//! Biometric signal processing and closed-loop control bindings.

use super::super::*;

// ─── Signal: PyHRVAnalyzer ───────────────────────────────────────────

/// Name of the scale of `lf_power` and `hf_power` in the HRV analysis.
///
/// Since 2026-12-04 the band powers are one-sided periodogram powers in ms²,
/// normalised by the Hann window energy so that they add up to the tachogram
/// variance. They are about 16/3 times the earlier two-sided, uncompensated
/// values, which carried no scale name. Anyone who stores or compares band
/// powers keeps this name with them. Change it whenever the scale changes.
const HRV_PSD_SCALE: &str = "parseval_one_sided_hann_v2";

#[pyclass(name = "RustHRVAnalyzer")]
struct PyHRVAnalyzer {
    inner: fluctara_signal::HRVAnalyzer,
}

#[pymethods]
impl PyHRVAnalyzer {
    #[new]
    #[pyo3(signature = (capacity = 300))]
    fn new(capacity: usize) -> PyResult<Self> {
        let inner =
            fluctara_signal::HRVAnalyzer::try_new(capacity).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    fn add_rr_interval(&mut self, rr_ms: f64) {
        self.inner.add_rr_interval(rr_ms);
    }

    fn buffer_len(&self) -> usize {
        self.inner.buffer_len()
    }

    fn analyze(&self, py: Python<'_>) -> PyResult<Option<Py<PyAny>>> {
        match py.detach(|| self.inner.analyze()) {
            None => Ok(None),
            Some(m) => {
                let dict = PyDict::new(py);
                dict.set_item("mean_rr_ms", m.mean_rr_ms)?;
                dict.set_item("mean_hr_bpm", m.mean_hr_bpm)?;
                dict.set_item("sdnn_ms", m.sdnn_ms)?;
                dict.set_item("rmssd_ms", m.rmssd_ms)?;
                dict.set_item("pnn50", m.pnn50)?;
                dict.set_item("lf_power", m.lf_power)?;
                dict.set_item("hf_power", m.hf_power)?;
                dict.set_item("lf_hf_ratio", m.lf_hf_ratio)?;
                dict.set_item("psd_scale", HRV_PSD_SCALE)?;
                dict.set_item("stress_index", m.stress_index)?;
                dict.set_item("recovery_index", m.recovery_index)?;
                dict.set_item("coherence_score", m.coherence_score)?;
                dict.set_item("sample_entropy", m.sample_entropy)?;
                dict.set_item("dfa_alpha", m.dfa_alpha)?;
                dict.set_item("rsa_ms", m.rsa_ms)?;
                dict.set_item("state", format!("{:?}", m.state))?;
                Ok(Some(dict.into()))
            }
        }
    }
}

// ─── Signal: PyEEGProcessor ─────────────────────────────────────────

#[pyclass(name = "RustEEGProcessor")]
struct PyEEGProcessor {
    inner: fluctara_signal::EEGProcessor,
}

#[pymethods]
impl PyEEGProcessor {
    /// Build a checked EEG plan or raise ValueError for an invalid rate or window.
    #[new]
    #[pyo3(signature = (sample_rate = 256.0, window_size = 256))]
    fn new(sample_rate: f64, window_size: i128) -> PyResult<Self> {
        let size = usize::try_from(window_size)
            .map_err(|_| PyValueError::new_err("window_size is out of range"))?;
        let inner = fluctara_signal::EEGProcessor::try_new(sample_rate, size)
            .map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    fn band_powers(&self, py: Python<'_>, signal: Vec<f64>) -> PyResult<Py<PyAny>> {
        let bp = py.detach(|| self.inner.band_powers(&signal));
        let dict = PyDict::new(py);
        dict.set_item("delta", bp.delta)?;
        dict.set_item("theta", bp.theta)?;
        dict.set_item("alpha", bp.alpha)?;
        dict.set_item("beta", bp.beta)?;
        dict.set_item("gamma", bp.gamma)?;
        dict.set_item("smr", bp.smr)?;
        dict.set_item("dominant", format!("{:?}", bp.dominant_band()))?;
        Ok(dict.into())
    }

    fn peak_frequency(&self, py: Python<'_>, signal: Vec<f64>) -> Option<f64> {
        py.detach(|| self.inner.peak_frequency(&signal))
    }

    fn has_artifact(&self, signal: Vec<f64>) -> bool {
        self.inner.has_artifact(&signal)
    }

    /// Spectral entropy — consciousness complexity proxy (BIS grade).
    fn spectral_entropy(&self, py: Python<'_>, signal: Vec<f64>) -> f64 {
        py.detach(|| self.inner.spectral_entropy(&signal))
    }

    /// 1/f spectral slope — power-law exponent (healthy ≈ -1).
    fn spectral_slope(&self, py: Python<'_>, signal: Vec<f64>) -> f64 {
        py.detach(|| self.inner.spectral_slope(&signal))
    }
}

// ─── Signal: PyBiquadFilter ─────────────────────────────────────────

#[pyclass(name = "RustBiquadFilter")]
struct PyBiquadFilter {
    inner: fluctara_signal::BiquadFilter,
}

#[pymethods]
impl PyBiquadFilter {
    #[new]
    #[pyo3(signature = (filter_type, sample_rate, freq, q = 0.707))]
    fn new(filter_type: &str, sample_rate: f64, freq: f64, q: f64) -> PyResult<Self> {
        let ft = match filter_type.to_lowercase().as_str() {
            "lowpass" => fluctara_signal::FilterType::Lowpass,
            "highpass" => fluctara_signal::FilterType::Highpass,
            "bandpass" => fluctara_signal::FilterType::Bandpass,
            "notch" => fluctara_signal::FilterType::Notch,
            other => {
                return Err(PyValueError::new_err(format!(
                    "unknown filter type '{}': expected lowpass|highpass|bandpass|notch",
                    other
                )));
            }
        };
        let inner = fluctara_signal::BiquadFilter::try_new(ft, sample_rate, freq, q)
            .map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    fn filter(&mut self, py: Python<'_>, input: Vec<f64>) -> Vec<f64> {
        py.detach(|| self.inner.filter(&input))
    }

    fn process_sample(&mut self, sample: f64) -> f64 {
        self.inner.process_sample(sample)
    }

    fn reset(&mut self) {
        self.inner.reset();
    }
}

// ─── Signal: PyCoherenceAnalyzer ──────────────────────────────────────

#[pyclass(name = "RustCoherenceAnalyzer")]
struct PyCoherenceAnalyzerSignal;

#[pymethods]
impl PyCoherenceAnalyzerSignal {
    #[new]
    fn new() -> Self {
        Self
    }

    #[staticmethod]
    fn coherence_index(py: Python<'_>, hrv: Vec<f64>, eeg: Vec<f64>) -> f64 {
        py.detach(|| fluctara_signal::CoherenceAnalyzer::coherence_index(&hrv, &eeg))
    }

    #[staticmethod]
    fn phi_approximation(py: Python<'_>, channels: Vec<Vec<f64>>) -> f64 {
        py.detach(|| fluctara_signal::CoherenceAnalyzer::phi_approximation(&channels))
    }

    #[staticmethod]
    fn pearson_correlation(x: Vec<f64>, y: Vec<f64>) -> f64 {
        fluctara_signal::coherence::pearson_correlation(&x, &y)
    }
}

// ─── Closedloop: PyPidController ────────────────────────────────────

#[pyclass(name = "RustPidController")]
struct PyPidController {
    inner: fluctara_closedloop::PidController,
}

#[pymethods]
impl PyPidController {
    #[new]
    #[pyo3(signature = (kp, ki, kd, output_min = -100.0, output_max = 100.0))]
    fn new(kp: f64, ki: f64, kd: f64, output_min: f64, output_max: f64) -> PyResult<Self> {
        // `f64::clamp` panics on an inverted or NaN range; refuse it here instead.
        if output_min.is_nan() || output_max.is_nan() || output_min > output_max {
            return Err(PyValueError::new_err(format!(
                "output_min must not exceed output_max and neither may be NaN, got [{output_min}, {output_max}]"
            )));
        }
        Ok(Self {
            inner: fluctara_closedloop::PidController::new(kp, ki, kd, output_min, output_max),
        })
    }

    fn update(&mut self, error: f64, dt: f64) -> PyResult<f64> {
        self.inner
            .try_update(error, dt)
            .map_err(PyValueError::new_err)
    }

    fn reset(&mut self) {
        self.inner.reset();
    }
}

// ─── Closedloop: PySessionStateMachine ──────────────────────────────

#[pyclass(name = "RustSessionStateMachine")]
struct PySessionStateMachine {
    inner: fluctara_closedloop::SessionStateMachine,
}

#[pymethods]
impl PySessionStateMachine {
    #[new]
    #[pyo3(signature = (calibration_s = 30.0, cooldown_s = 10.0))]
    fn new(calibration_s: f64, cooldown_s: f64) -> Self {
        Self {
            inner: fluctara_closedloop::SessionStateMachine::new(calibration_s, cooldown_s),
        }
    }

    #[getter]
    fn state(&self) -> &'static str {
        match self.inner.state() {
            fluctara_closedloop::SessionState::Idle => "idle",
            fluctara_closedloop::SessionState::Calibrating => "calibrating",
            fluctara_closedloop::SessionState::Running => "running",
            fluctara_closedloop::SessionState::Adapting => "adapting",
            fluctara_closedloop::SessionState::Cooldown => "cooldown",
            fluctara_closedloop::SessionState::Paused => "paused",
            fluctara_closedloop::SessionState::Error => "error",
        }
    }

    fn tick(&mut self, dt_s: f64) {
        self.inner.tick(dt_s);
    }

    fn start(&mut self) {
        self.inner.start();
    }

    fn stop(&mut self) {
        self.inner.stop();
    }

    fn pause(&mut self) {
        self.inner.pause();
    }

    fn resume(&mut self) {
        self.inner.resume();
    }

    fn begin_adaptation(&mut self) {
        self.inner.begin_adaptation();
    }

    fn finish_adaptation(&mut self) {
        self.inner.finish_adaptation();
    }

    fn reset(&mut self) {
        self.inner.reset();
    }
}

// ─── Closedloop: PyAdaptationRuleEvaluator ─────────────────────────────────

#[pyclass(name = "RustAdaptationRuleEvaluator")]
struct PyAdaptationRuleEvaluator {
    inner: fluctara_closedloop::AdaptationRuleEvaluator,
}

#[pymethods]
impl PyAdaptationRuleEvaluator {
    #[new]
    fn new() -> Self {
        Self {
            inner: fluctara_closedloop::AdaptationRuleEvaluator::default_rules(),
        }
    }

    fn evaluate(&mut self, py: Python<'_>, metrics: Vec<f64>, time_s: f64) -> PyResult<Py<PyAny>> {
        let outcomes = self.inner.evaluate(&metrics, time_s);
        let list = pyo3::types::PyList::empty(py);
        for o in &outcomes {
            let dict = PyDict::new(py);
            dict.set_item("rule_name", o.rule_name)?;
            dict.set_item("param_index", o.param_index)?;
            dict.set_item("adjustment", o.adjustment)?;
            dict.set_item("confidence", o.confidence)?;
            list.append(dict)?;
        }
        Ok(list.into())
    }

    fn rule_count(&self) -> usize {
        self.inner.rule_count()
    }
}

// ─── Signal: PySensorProjector ────────────────────────────────────────

#[pyclass(name = "RustSensorProjector")]
struct PySensorProjector {
    inner: fluctara_signal::SensorProjector,
}

#[pymethods]
impl PySensorProjector {
    #[new]
    fn new() -> Self {
        Self {
            inner: fluctara_signal::SensorProjector::new(),
        }
    }

    #[pyo3(signature = (stream_id, channel_index, mode = "auto", center_hz = None, transport_latency_s = 0.0, transport_jitter_s = 0.0, kuramoto_obs_idx = None))]
    #[allow(clippy::too_many_arguments)]
    fn configure_channel(
        &mut self,
        stream_id: &str,
        channel_index: u16,
        mode: &str,
        center_hz: Option<f64>,
        transport_latency_s: f64,
        transport_jitter_s: f64,
        kuramoto_obs_idx: Option<usize>,
    ) -> PyResult<()> {
        let parsed_mode = match mode.to_ascii_lowercase().as_str() {
            "auto" => fluctara_signal::PhaseEstimatorMode::Auto,
            "causal_quadrature_pll" | "pll" => {
                fluctara_signal::PhaseEstimatorMode::CausalQuadraturePll
            }
            "interval_beat_to_phase" | "ibi" => {
                fluctara_signal::PhaseEstimatorMode::IntervalBeatToPhase
            }
            other => {
                return Err(PyValueError::new_err(format!(
                    "unknown phase estimator mode '{other}': expected auto|causal_quadrature_pll|interval_beat_to_phase"
                )));
            }
        };
        let cfg = fluctara_signal::ChannelProjectionConfig {
            mode: parsed_mode,
            center_hz,
            transport_latency_s,
            transport_jitter_s,
            kuramoto_obs_idx,
        };
        self.inner
            .configure_channel(stream_id, channel_index, cfg)
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    fn ingest_frame_json(&mut self, py: Python<'_>, frame_json: &str) -> PyResult<Py<PyAny>> {
        let result = self
            .inner
            .ingest_frame_json(frame_json)
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        let out = PyDict::new(py);
        out.set_item("schema", &result.schema)?;
        out.set_item("frame_id", &result.frame_id)?;
        out.set_item("stream_id", &result.stream_id)?;
        out.set_item("sample_rate_hz", result.sample_rate_hz)?;

        let ch_list = pyo3::types::PyList::empty(py);
        for ch in &result.channels {
            let d = PyDict::new(py);
            d.set_item("stream_id", &ch.stream_id)?;
            d.set_item("channel_index", ch.channel_index)?;
            d.set_item("channel_id", &ch.channel_id)?;
            d.set_item("measure_id", &ch.measure_id)?;
            d.set_item("unit_ucum", &ch.unit_ucum)?;
            let mode_str = match ch.resolved_mode {
                fluctara_signal::PhaseEstimatorMode::Auto => "auto",
                fluctara_signal::PhaseEstimatorMode::CausalQuadraturePll => "causal_quadrature_pll",
                fluctara_signal::PhaseEstimatorMode::IntervalBeatToPhase => {
                    "interval_beat_to_phase"
                }
            };
            d.set_item("resolved_mode", mode_str)?;
            d.set_item("phase_rad", ch.phase_rad)?;
            d.set_item("amplitude", ch.amplitude)?;
            d.set_item("omega_rad_s", ch.omega_rad_s)?;
            d.set_item("quality", ch.quality)?;
            d.set_item("sigma_tau_s", ch.sigma_tau_s)?;
            d.set_item("delta_phi_rad", ch.delta_phi_rad)?;
            d.set_item("latency_s", ch.latency_s)?;
            let tier_str = match ch.tier {
                fluctara_signal::SensorRoutingTier::Inactive => "inactive",
                fluctara_signal::SensorRoutingTier::Tier1SubCyclePhaseLock => {
                    "tier1_sub_cycle_phase_lock"
                }
                fluctara_signal::SensorRoutingTier::Tier2MacroControl => "tier2_macro_control",
            };
            d.set_item("tier", tier_str)?;
            match ch.kuramoto_obs {
                Some(obs) => {
                    d.set_item(
                        "kuramoto_obs",
                        (
                            obs.obs_idx,
                            obs.phase_rad,
                            obs.omega_rad_s,
                            obs.quality,
                            obs.latency_s,
                        ),
                    )?;
                }
                None => d.set_item("kuramoto_obs", py.None())?,
            }
            ch_list.append(d)?;
        }
        out.set_item("channels", ch_list)?;

        let updates = pyo3::types::PyList::empty(py);
        for obs in &result.kuramoto_updates {
            updates.append((
                obs.obs_idx,
                obs.phase_rad,
                obs.omega_rad_s,
                obs.quality,
                obs.latency_s,
            ))?;
        }
        out.set_item("kuramoto_updates", updates)?;
        Ok(out.into())
    }

    fn unplug_stream(&mut self, py: Python<'_>, stream_id: &str) -> PyResult<Py<PyAny>> {
        let updates = self.inner.unplug_stream(stream_id);
        let list = pyo3::types::PyList::empty(py);
        for obs in &updates {
            list.append((
                obs.obs_idx,
                obs.phase_rad,
                obs.omega_rad_s,
                obs.quality,
                obs.latency_s,
            ))?;
        }
        Ok(list.into())
    }

    fn active_stream_count(&self) -> usize {
        self.inner.active_stream_count()
    }

    fn empirical_shrinkage_pairs(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let pairs = self.inner.empirical_shrinkage_pairs();
        let list = pyo3::types::PyList::empty(py);
        for p in &pairs {
            let d = PyDict::new(py);
            d.set_item("src_key", &p.src_key)?;
            d.set_item("dst_key", &p.dst_key)?;
            d.set_item("sample_count", p.sample_count)?;
            d.set_item("plv", p.plv)?;
            d.set_item("wpli", p.wpli)?;
            d.set_item("mean_phase_diff_rad", p.mean_phase_diff_rad)?;
            list.append(d)?;
        }
        Ok(list.into())
    }

    fn reset(&mut self) {
        self.inner.reset();
    }
}

// ─── Signal: PySspeForecaster & PyBurgArPredictor ────────────────────

fn sspe_forecast_to_pydict(
    py: Python<'_>,
    f: fluctara_signal::SspePhaseForecast,
) -> PyResult<Py<PyAny>> {
    let d = PyDict::new(py);
    d.set_item("horizon_s", f.horizon_s)?;
    d.set_item("predicted_phase_rad", f.predicted_phase_rad)?;
    d.set_item("predicted_amplitude", f.predicted_amplitude)?;
    d.set_item("resultant_length", f.resultant_length)?;
    d.set_item("circular_variance", f.circular_variance)?;
    d.set_item("phase_std_rad", f.phase_std_rad)?;
    d.set_item("phase_variance_rad2", f.phase_variance_rad2)?;
    d.set_item("tangential_variance", f.tangential_variance)?;
    d.set_item("state_mean", vec![f.state_mean[0], f.state_mean[1]])?;
    d.set_item(
        "state_cov",
        vec![
            vec![f.state_cov[0][0], f.state_cov[0][1]],
            vec![f.state_cov[1][0], f.state_cov[1][1]],
        ],
    )?;
    Ok(d.into())
}

#[pyclass(name = "RustSspeForecaster")]
struct PySspeForecaster {
    inner: fluctara_signal::SspePhaseForecaster,
}

#[pymethods]
impl PySspeForecaster {
    #[new]
    #[pyo3(signature = (
        sample_rate_hz,
        center_hz,
        damping_a = 0.996,
        process_noise_var = 1.0e-3,
        observation_noise_var = 2.0,
        initial_cov = 1.0,
        adaptive_rms = true
    ))]
    fn new(
        sample_rate_hz: f64,
        center_hz: f64,
        damping_a: f64,
        process_noise_var: f64,
        observation_noise_var: f64,
        initial_cov: f64,
        adaptive_rms: bool,
    ) -> PyResult<Self> {
        let cfg = fluctara_signal::SspeConfig {
            sample_rate_hz,
            center_hz,
            damping_a,
            process_noise_var,
            observation_noise_var,
            initial_cov,
            scale_mode: if adaptive_rms {
                fluctara_signal::SspeScaleMode::AdaptiveRms
            } else {
                fluctara_signal::SspeScaleMode::FixedUnits
            },
        };
        let inner = fluctara_signal::SspePhaseForecaster::new(cfg)
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(Self { inner })
    }

    fn current_rms_scale(&self) -> f64 {
        self.inner.current_rms_scale()
    }

    fn update(&mut self, py: Python<'_>, sample: f64) -> PyResult<Py<PyAny>> {
        let f = self
            .inner
            .update(sample)
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        sspe_forecast_to_pydict(py, f)
    }

    fn update_batch(&mut self, py: Python<'_>, samples: Vec<f64>) -> PyResult<Py<PyAny>> {
        let f = py
            .detach(|| self.inner.update_batch(&samples).map_err(|e| e.to_string()))
            .map_err(PyValueError::new_err)?;
        sspe_forecast_to_pydict(py, f)
    }

    fn predict_horizon(&self, py: Python<'_>, horizon_s: f64) -> PyResult<Py<PyAny>> {
        let f = self
            .inner
            .predict_horizon(horizon_s)
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        sspe_forecast_to_pydict(py, f)
    }

    fn sample_count(&self) -> u64 {
        self.inner.sample_count()
    }

    fn omega_rad_s(&self) -> f64 {
        self.inner.omega_rad_s()
    }

    fn reset(&mut self) {
        self.inner.reset();
    }
}

#[pyclass(name = "RustBurgArPredictor")]
struct PyBurgArPredictor {
    inner: fluctara_signal::BurgArPredictor,
}

#[pymethods]
impl PyBurgArPredictor {
    #[new]
    fn new(order: usize, window: usize) -> PyResult<Self> {
        let inner = fluctara_signal::BurgArPredictor::new(order, window)
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(Self { inner })
    }

    fn push_sample(&mut self, sample: f64) -> PyResult<()> {
        self.inner
            .push_sample(sample)
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    fn push_batch(&mut self, py: Python<'_>, samples: Vec<f64>) -> PyResult<()> {
        py.detach(|| self.inner.push_batch(&samples).map_err(|e| e.to_string()))
            .map_err(PyValueError::new_err)
    }

    fn fit(&mut self) -> PyResult<f64> {
        self.inner
            .fit()
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    fn forecast(&mut self, steps: usize) -> PyResult<Vec<f64>> {
        self.inner
            .forecast(steps)
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    fn forecast_phase_rad(
        &mut self,
        sample_rate_hz: f64,
        center_hz: f64,
        horizon_s: f64,
    ) -> PyResult<f64> {
        self.inner
            .forecast_phase_rad(sample_rate_hz, center_hz, horizon_s)
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    fn coefficients(&self) -> Vec<f64> {
        self.inner.coefficients().to_vec()
    }

    fn reflection_coefficients(&self) -> Vec<f64> {
        self.inner.reflection_coefficients().to_vec()
    }

    fn prediction_error_variance(&self) -> f64 {
        self.inner.prediction_error_variance()
    }

    fn buffered_len(&self) -> usize {
        self.inner.buffered_len()
    }

    fn is_fitted(&self) -> bool {
        self.inner.is_fitted()
    }

    fn reset(&mut self) {
        self.inner.reset();
    }
}

// ─── Closedloop: Unified Causal N2/N3 Sleep Cue Gate ────────────────

fn sleep_gate_snapshot_to_dict(
    py: Python<'_>,
    snap: fluctara_closedloop::SleepCueGateSnapshot,
) -> PyResult<Py<PyAny>> {
    let dict = PyDict::new(py);
    dict.set_item("stage", snap.stage.as_str())?;
    dict.set_item("stage_code", snap.stage as u8)?;
    dict.set_item("veto_reason", snap.veto_reason.as_str())?;
    dict.set_item("veto_reason_code", snap.veto_reason as u8)?;
    dict.set_item("cues_admitted", snap.cues_admitted)?;
    dict.set_item("cooldown_remaining_s", snap.cooldown_remaining_s)?;
    dict.set_item("sustained_n2_n3_s", snap.sustained_n2_n3_s)?;
    dict.set_item("delta_total_ratio", snap.delta_total_ratio)?;
    dict.set_item("slow_wave_rms_uv", snap.slow_wave_rms_uv)?;
    dict.set_item("alpha_fast_ratio", snap.alpha_fast_ratio)?;
    dict.set_item("high_beta_fast_ratio", snap.high_beta_fast_ratio)?;
    dict.set_item("arousal_veto_count", snap.arousal_veto_count)?;
    Ok(dict.into())
}

#[pyclass(name = "RustSleepCueGate")]
struct PySleepCueGate {
    inner: fluctara_closedloop::SleepCueGate,
}

#[pymethods]
impl PySleepCueGate {
    #[new]
    #[pyo3(signature = (
        sample_rate_hz = 256.0,
        min_sustained_n2_n3_seconds = 60.0,
        arousal_cooldown_seconds = 30.0,
        min_delta_total_ratio = 0.45,
        min_slow_wave_rms_uv = 18.0,
        alpha_arousal_ratio_threshold = 0.25,
        high_beta_arousal_ratio_threshold = 0.18
    ))]
    fn new(
        sample_rate_hz: f64,
        min_sustained_n2_n3_seconds: f64,
        arousal_cooldown_seconds: f64,
        min_delta_total_ratio: f64,
        min_slow_wave_rms_uv: f64,
        alpha_arousal_ratio_threshold: f64,
        high_beta_arousal_ratio_threshold: f64,
    ) -> PyResult<Self> {
        let mut cfg = fluctara_closedloop::SleepCueGateConfig::default_for_rate(sample_rate_hz);
        cfg.min_sustained_n2_n3_seconds = min_sustained_n2_n3_seconds;
        cfg.arousal_cooldown_seconds = arousal_cooldown_seconds;
        cfg.min_delta_total_ratio = min_delta_total_ratio;
        cfg.min_slow_wave_rms_uv = min_slow_wave_rms_uv;
        cfg.alpha_arousal_ratio_threshold = alpha_arousal_ratio_threshold;
        cfg.high_beta_arousal_ratio_threshold = high_beta_arousal_ratio_threshold;
        let inner = fluctara_closedloop::SleepCueGate::new(cfg).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    #[staticmethod]
    fn from_params(params: Vec<f64>) -> PyResult<Self> {
        if params.is_empty() || params.len() > 9 {
            return Err(PyValueError::new_err(
                "params must contain 1 to 9 numeric configuration values",
            ));
        }
        let mut cfg = fluctara_closedloop::SleepCueGateConfig::default_for_rate(params[0]);
        if let Some(&v) = params.get(1) {
            cfg.min_sustained_n2_n3_seconds = v;
        }
        if let Some(&v) = params.get(2) {
            cfg.arousal_cooldown_seconds = v;
        }
        if let Some(&v) = params.get(3) {
            cfg.min_delta_total_ratio = v;
        }
        if let Some(&v) = params.get(4) {
            cfg.min_slow_wave_rms_uv = v;
        }
        if let Some(&v) = params.get(5) {
            cfg.alpha_arousal_ratio_threshold = v;
        }
        if let Some(&v) = params.get(6) {
            cfg.high_beta_arousal_ratio_threshold = v;
        }
        if let Some(&v) = params.get(7) {
            cfg.imu_movement_threshold_g = v;
        }
        if let Some(&v) = params.get(8) {
            cfg.min_arousal_rms_uv = v;
        }
        let inner = fluctara_closedloop::SleepCueGate::new(cfg).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    #[pyo3(signature = (eeg_uv, imu_delta_g = 0.0))]
    fn update_sample(
        &mut self,
        py: Python<'_>,
        eeg_uv: f64,
        imu_delta_g: f64,
    ) -> PyResult<Py<PyAny>> {
        let snap = self.inner.update_sample(eeg_uv, imu_delta_g);
        sleep_gate_snapshot_to_dict(py, snap)
    }

    #[pyo3(signature = (eeg_uv, imu_delta_g = None))]
    fn update_block(
        &mut self,
        py: Python<'_>,
        eeg_uv: Vec<f64>,
        imu_delta_g: Option<Vec<f64>>,
    ) -> PyResult<Py<PyAny>> {
        let snap = py
            .detach(|| self.inner.update_block(&eeg_uv, imu_delta_g.as_deref()))
            .map_err(PyValueError::new_err)?;
        sleep_gate_snapshot_to_dict(py, snap)
    }

    fn observe_imu_motion(&mut self, py: Python<'_>, imu_delta_g: f64) -> PyResult<Py<PyAny>> {
        let snap = self.inner.observe_imu_motion(imu_delta_g);
        sleep_gate_snapshot_to_dict(py, snap)
    }

    fn snapshot(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        sleep_gate_snapshot_to_dict(py, self.inner.snapshot())
    }

    fn cues_admitted(&self) -> bool {
        self.inner.cues_admitted()
    }

    fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Verify an ONNX model file against a pinned lowercase/uppercase 64-hex SHA-256 digest.
#[pyfunction]
fn py_verify_onnx_model_sha256(path: &str, expected_sha256_hex: &str) -> PyResult<String> {
    fluctara_onnx::verify_model_sha256(std::path::Path::new(path), expected_sha256_hex)
        .map_err(|e| PyValueError::new_err(e.to_string()))
}

/// Resolve the deterministic biosignal runtime backend (`onnx_verified` or `rule_based_fallback`),
/// refusing unpinned or SHA-256-tampered model weights fail-closed.
#[pyfunction]
#[pyo3(signature = (model_path = None, expected_sha256_hex = None))]
fn py_resolve_biosignal_backend(
    model_path: Option<&str>,
    expected_sha256_hex: Option<&str>,
) -> PyResult<String> {
    let backend = fluctara_onnx::resolve_biosignal_backend(
        model_path.map(std::path::Path::new),
        expected_sha256_hex,
    )
    .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(backend.as_str().to_string())
}

// ─── Signal: PyArtifactPipeline & Jacobi helper ──────────────────────

/// Python wrapper for the real-time Online ASR (`>= 8 ch`) / 4-ch micro-veto fallback,
/// IMU-referenced RLS/NLMS motion canceller, and adaptive 50/60 Hz mains notch pipeline.
#[pyclass(name = "RustArtifactPipeline")]
struct PyArtifactPipeline {
    inner: fluctara_signal::artifact::ArtifactPipeline,
}

#[pymethods]
impl PyArtifactPipeline {
    #[new]
    #[pyo3(signature = (
        sample_rate_hz,
        n_channels,
        imu_axes = 0,
        imu_mode = "rls",
        mains_mode = "auto",
        options = None,
    ))]
    fn new(
        sample_rate_hz: f64,
        n_channels: usize,
        imu_axes: usize,
        imu_mode: &str,
        mains_mode: &str,
        options: Option<&Bound<'_, PyDict>>,
    ) -> PyResult<Self> {
        let mut cfg = fluctara_signal::artifact::ArtifactPipelineConfig::default_for(
            sample_rate_hz,
            n_channels,
            imu_axes,
        )
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
        cfg.imu_mode = match imu_mode {
            "rls" => fluctara_signal::artifact::ImuCancellerMode::Rls,
            "nlms" => fluctara_signal::artifact::ImuCancellerMode::Nlms,
            other => {
                return Err(PyValueError::new_err(format!(
                    "unknown imu_mode '{other}'; expected 'rls' or 'nlms'"
                )));
            }
        };
        cfg.mains_mode = match mains_mode {
            "off" => fluctara_signal::artifact::MainsLineMode::Off,
            "50hz" | "fixed_50hz" => fluctara_signal::artifact::MainsLineMode::Fixed50Hz,
            "60hz" | "fixed_60hz" => fluctara_signal::artifact::MainsLineMode::Fixed60Hz,
            "auto" | "auto_50_or_60hz" => fluctara_signal::artifact::MainsLineMode::Auto50Or60Hz,
            other => {
                return Err(PyValueError::new_err(format!(
                    "unknown mains_mode '{other}'; expected 'off', '50hz', '60hz', or 'auto'"
                )));
            }
        };
        if let Some(opts) = options {
            for (k, v) in opts.iter() {
                let key: String = k.extract()?;
                match key.as_str() {
                    "imu_taps" => cfg.imu_taps = v.extract()?,
                    "rls_forgetting" => cfg.rls_forgetting = v.extract()?,
                    "nlms_step_size" => cfg.nlms_step_size = v.extract()?,
                    "mains_notch_q" => cfg.mains_notch_q = v.extract()?,
                    "notch_harmonics" => cfg.notch_harmonics = v.extract()?,
                    "asr_cutoff_sd" => cfg.asr_cutoff_sd = v.extract()?,
                    "amplitude_threshold_uv" => cfg.amplitude_threshold_uv = v.extract()?,
                    "kurtosis_threshold" => cfg.kurtosis_threshold = v.extract()?,
                    "emg_ratio_threshold" => cfg.emg_ratio_threshold = v.extract()?,
                    other => {
                        return Err(PyValueError::new_err(format!(
                            "unknown artifact pipeline option '{other}'"
                        )));
                    }
                }
            }
        }
        let inner = fluctara_signal::artifact::ArtifactPipeline::new(cfg)
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(Self { inner })
    }

    fn active_mode(&self) -> &'static str {
        match self.inner.active_mode() {
            fluctara_signal::artifact::ArtifactCleaningMode::OnlineAsr => "online_asr",
            fluctara_signal::artifact::ArtifactCleaningMode::ChannelMicroVetoFallback => {
                "channel_micro_veto_fallback"
            }
        }
    }

    fn is_asr_calibrated(&self) -> bool {
        self.inner.is_asr_calibrated()
    }

    fn active_mains_hz(&self) -> Option<f64> {
        self.inner.active_mains_hz()
    }

    fn imu_rls_trace(&self) -> f64 {
        self.inner.imu_rls_trace()
    }

    fn asr_calibration_mad_floor_hit(&self) -> bool {
        self.inner.asr_calibration_mad_floor_hit()
    }

    /// Return the sampling rate, in hertz, configured for this pipeline.
    #[getter]
    fn sample_rate(&self) -> f64 {
        self.inner.config().sample_rate_hz
    }

    fn n_channels(&self) -> usize {
        self.inner.config().n_channels
    }

    fn imu_axes(&self) -> usize {
        self.inner.config().imu_axes
    }

    /// Build an independent pipeline with the same settings at ``sample_rate_hz``.
    ///
    /// Refuses when Online ASR calibration is loaded on this pipeline: an ASR
    /// baseline covariance belongs strictly to the stream and sample rate it was
    /// calibrated on, so another stream or rate must be calibrated separately.
    fn sibling(&self, sample_rate_hz: f64) -> PyResult<Self> {
        if self.inner.is_asr_calibrated() {
            return Err(PyValueError::new_err(
                "cannot spawn a sibling from an ASR-calibrated artifact pipeline; \
                 calibrate a pipeline for that stream and sample rate",
            ));
        }
        let mut cfg = *self.inner.config();
        cfg.sample_rate_hz = sample_rate_hz;
        let inner = fluctara_signal::artifact::ArtifactPipeline::new(cfg)
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(Self { inner })
    }

    fn calibrate_asr(&mut self, py: Python<'_>, baseline_channels: Vec<Vec<f64>>) -> PyResult<()> {
        let refs: Vec<&[f64]> = baseline_channels.iter().map(Vec::as_slice).collect();
        py.detach(|| self.inner.calibrate_asr(&refs).map_err(|e| e.to_string()))
            .map_err(PyValueError::new_err)
    }

    #[pyo3(signature = (eeg_channels, imu_channels = None))]
    fn process_block(
        &mut self,
        py: Python<'_>,
        mut eeg_channels: Vec<Vec<f64>>,
        imu_channels: Option<Vec<Vec<f64>>>,
    ) -> PyResult<(Vec<Vec<f64>>, Py<PyAny>)> {
        let mut eeg_slices: Vec<&mut [f64]> =
            eeg_channels.iter_mut().map(Vec::as_mut_slice).collect();
        let imu_slices: Option<Vec<&[f64]>> = imu_channels
            .as_ref()
            .map(|axes| axes.iter().map(Vec::as_slice).collect());
        let report = py
            .detach(|| {
                self.inner
                    .process_block(&mut eeg_slices, imu_slices.as_deref())
                    .map_err(|e| e.to_string())
            })
            .map_err(PyValueError::new_err)?;

        let d = PyDict::new(py);
        d.set_item(
            "mode",
            match report.mode {
                fluctara_signal::artifact::ArtifactCleaningMode::OnlineAsr => "online_asr",
                fluctara_signal::artifact::ArtifactCleaningMode::ChannelMicroVetoFallback => {
                    "channel_micro_veto_fallback"
                }
            },
        )?;
        d.set_item("asr_rejected_components", report.asr_rejected_components)?;
        d.set_item("active_mains_hz", report.active_mains_hz)?;
        d.set_item("imu_cancelled_rms", report.imu_cancelled_rms)?;
        d.set_item("channel_peak_to_peak", report.channel_peak_to_peak)?;
        d.set_item("channel_excess_kurtosis", report.channel_excess_kurtosis)?;
        d.set_item("channel_emg_ratio", report.channel_emg_ratio)?;
        d.set_item("micro_veto_channels", report.micro_veto_channels)?;
        d.set_item("block_vetoed", report.block_vetoed)?;
        Ok((eeg_channels, d.into()))
    }

    fn reset(&mut self) {
        self.inner.reset_runtime();
    }
}

/// Compute symmetric Jacobi eigendecomposition of an `n x n` row-major real symmetric matrix.
#[pyfunction]
fn py_symmetric_jacobi_eigen(
    py: Python<'_>,
    matrix: Vec<f64>,
    n: usize,
) -> PyResult<(Vec<f64>, Vec<f64>)> {
    if n == 0 || n > fluctara_signal::artifact::ARTIFACT_MAX_CHANNELS {
        return Err(PyValueError::new_err(format!(
            "n ({n}) must be in 1..={}",
            fluctara_signal::artifact::ARTIFACT_MAX_CHANNELS
        )));
    }
    if matrix.len() != n * n {
        return Err(PyValueError::new_err(format!(
            "matrix length {} does not match n*n = {}",
            matrix.len(),
            n * n
        )));
    }
    if matrix.iter().any(|v| !v.is_finite()) {
        return Err(PyValueError::new_err("matrix contains non-finite values"));
    }
    Ok(py.detach(|| fluctara_signal::artifact::symmetric_jacobi_eigen(&matrix, n)))
}

// ─── Signal: Guided Acoustic Round-Trip Loopback Qualification ────────

fn parse_loopback_config(
    sample_rate_hz: u32,
    probe_kind: &str,
    amplitude: f64,
    repeats: usize,
) -> PyResult<fluctara_signal::LoopbackProbeConfig> {
    let kind = fluctara_signal::LoopbackProbeKind::from_wire(probe_kind)
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    let cfg = fluctara_signal::LoopbackProbeConfig {
        probe_kind: kind,
        sample_rate_hz,
        amplitude,
        repeats,
    };
    cfg.validate()
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(cfg)
}

/// Generate a complementary Golay sequence pair `(A, B)` of power-of-two length.
#[pyfunction]
#[pyo3(signature = (length = 2048))]
fn py_generate_golay_pair(length: usize) -> PyResult<(Vec<f64>, Vec<f64>)> {
    fluctara_signal::generate_golay_pair(length).map_err(|e| PyValueError::new_err(e.to_string()))
}

/// Generate the canonical 11-stage Maximum Length Sequence (`L = 2047`).
#[pyfunction]
fn py_generate_mls_11() -> Vec<f64> {
    fluctara_signal::generate_mls_11()
}

/// Build the bounded `<= -20 dBFS` 3-second multi-burst acoustic loopback probe plan.
#[pyfunction]
#[pyo3(signature = (sample_rate_hz = 48_000, probe_kind = "golay_pair_2048", amplitude = 0.1, repeats = 3))]
fn py_build_loopback_probe(
    py: Python<'_>,
    sample_rate_hz: u32,
    probe_kind: &str,
    amplitude: f64,
    repeats: usize,
) -> PyResult<Py<PyAny>> {
    let cfg = parse_loopback_config(sample_rate_hz, probe_kind, amplitude, repeats)?;
    let plan = py
        .detach(|| fluctara_signal::build_loopback_probe(cfg).map_err(|e| e.to_string()))
        .map_err(PyValueError::new_err)?;
    let d = PyDict::new(py);
    d.set_item("probe_kind", plan.config.probe_kind.as_str())?;
    d.set_item("sample_rate_hz", plan.config.sample_rate_hz)?;
    d.set_item("amplitude", plan.config.amplitude)?;
    d.set_item("repeats", plan.config.repeats)?;
    d.set_item("samples", plan.samples)?;
    d.set_item("total_capture_samples", plan.total_capture_samples)?;
    d.set_item("max_search_lag_samples", plan.max_search_lag_samples)?;
    d.set_item("duration_s", plan.duration_s)?;
    let offsets = pyo3::types::PyList::empty(py);
    for o in &plan.run_offsets {
        let od = PyDict::new(py);
        od.set_item("offset_a", o.offset_a)?;
        od.set_item("offset_b", o.offset_b)?;
        offsets.append(od)?;
    }
    d.set_item("run_offsets", offsets)?;
    Ok(d.into())
}

/// Correlate a recorded acoustic loopback capture and evaluate the conservative `< 40 ms` upper bound.
#[pyfunction]
#[pyo3(signature = (recorded, sample_rate_hz = 48_000, probe_kind = "golay_pair_2048", amplitude = 0.1, repeats = 3))]
fn py_analyze_loopback_capture(
    py: Python<'_>,
    recorded: Vec<f64>,
    sample_rate_hz: u32,
    probe_kind: &str,
    amplitude: f64,
    repeats: usize,
) -> PyResult<Py<PyAny>> {
    let cfg = parse_loopback_config(sample_rate_hz, probe_kind, amplitude, repeats)?;
    let res = py
        .detach(|| {
            fluctara_signal::analyze_loopback_capture(cfg, &recorded).map_err(|e| e.to_string())
        })
        .map_err(PyValueError::new_err)?;
    let d = PyDict::new(py);
    d.set_item("probe_kind", res.probe_kind.as_str())?;
    d.set_item("sample_rate_hz", res.sample_rate_hz)?;
    d.set_item("repeats", res.repeats)?;
    d.set_item("round_trip_latency_ms", res.round_trip_latency_ms)?;
    d.set_item("mean_round_trip_latency_ms", res.mean_round_trip_latency_ms)?;
    d.set_item("max_round_trip_latency_ms", res.max_round_trip_latency_ms)?;
    d.set_item("jitter_ms", res.jitter_ms)?;
    d.set_item("min_pslr_db", res.min_pslr_db)?;
    d.set_item("per_run_latencies_ms", res.per_run_latencies_ms)?;
    d.set_item("per_run_pslr_db", res.per_run_pslr_db)?;
    d.set_item("upper_bound_admitted", res.upper_bound_admitted)?;
    d.set_item("refusal_reason", res.refusal_reason.as_str())?;
    Ok(d.into())
}

/// Keyword options accepted by `py_build_loopback_timing_report_json`, with their defaults.
struct LoopbackReportOptions {
    sample_rate_hz: u32,
    probe_kind: String,
    amplitude: f64,
    repeats: usize,
    environment_tag: String,
}

impl LoopbackReportOptions {
    /// Read the optional keyword arguments, rejecting unknown names and mistyped values.
    fn from_kwargs(options: Option<&Bound<'_, PyDict>>) -> PyResult<Self> {
        let mut parsed = Self {
            sample_rate_hz: 48_000,
            probe_kind: "golay_pair_2048".to_owned(),
            amplitude: 0.1,
            repeats: 3,
            environment_tag: "browser-audio-loopback".to_owned(),
        };
        if let Some(opts) = options {
            for (k, v) in opts.iter() {
                let key: String = k.extract()?;
                match key.as_str() {
                    "sample_rate_hz" => parsed.sample_rate_hz = v.extract()?,
                    "probe_kind" => parsed.probe_kind = v.extract()?,
                    "amplitude" => parsed.amplitude = v.extract()?,
                    "repeats" => parsed.repeats = v.extract()?,
                    "environment_tag" => parsed.environment_tag = v.extract()?,
                    other => {
                        return Err(pyo3::exceptions::PyTypeError::new_err(format!(
                            "unexpected keyword argument '{other}'; expected sample_rate_hz, probe_kind, amplitude, repeats or environment_tag"
                        )));
                    }
                }
            }
        }
        Ok(parsed)
    }
}

/// Correlate a loopback capture and build its canonical SHA-256-bound `fluctara.timing-qualification.v1` JSON report.
///
/// The optional probe settings are keyword-only: `sample_rate_hz` (default `48_000`),
/// `probe_kind` (`"golay_pair_2048"`), `amplitude` (`0.1`), `repeats` (`3`) and
/// `environment_tag` (`"browser-audio-loopback"`). An unknown keyword raises `TypeError`.
#[pyfunction]
#[pyo3(signature = (recorded, output_device_label, observed_at_utc, expires_at_utc, **options))]
fn py_build_loopback_timing_report_json(
    py: Python<'_>,
    recorded: Vec<f64>,
    output_device_label: &str,
    observed_at_utc: &str,
    expires_at_utc: &str,
    options: Option<&Bound<'_, PyDict>>,
) -> PyResult<String> {
    let opts = LoopbackReportOptions::from_kwargs(options)?;
    let cfg = parse_loopback_config(
        opts.sample_rate_hz,
        &opts.probe_kind,
        opts.amplitude,
        opts.repeats,
    )?;
    let res = py
        .detach(|| {
            fluctara_signal::analyze_loopback_capture(cfg, &recorded).map_err(|e| e.to_string())
        })
        .map_err(PyValueError::new_err)?;
    fluctara_signal::build_loopback_timing_report_json(
        &res,
        output_device_label,
        observed_at_utc,
        expires_at_utc,
        &opts.environment_tag,
    )
    .map_err(|e| PyValueError::new_err(e.to_string()))
}

// ─── Real-time Vocal Toning & Bhramari Biofeedback ──────────────────

/// Stateful streaming vocal toning and Bhramari humming biofeedback tracker (`55–600 Hz`).
#[pyclass(name = "RustVocalToningTracker")]
pub struct PyVocalToningTracker {
    inner: fluctara_signal::VocalToningTracker,
}

#[pymethods]
impl PyVocalToningTracker {
    /// Construct a validated vocal toning tracker for `sample_rate_hz`, `target_hz`,
    /// and `lock_tolerance_cents`.
    #[new]
    #[pyo3(signature = (sample_rate_hz, target_hz=136.1, lock_tolerance_cents=35.0))]
    fn new(sample_rate_hz: f64, target_hz: f64, lock_tolerance_cents: f64) -> PyResult<Self> {
        let cfg = fluctara_signal::VocalToningConfig {
            target_hz,
            lock_tolerance_cents,
            ..fluctara_signal::VocalToningConfig::default_for_rate(sample_rate_hz)
        };
        let inner =
            fluctara_signal::VocalToningTracker::try_new(cfg).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    /// Update the user-selected target resonance frequency in hertz (`55..=600 Hz`).
    fn set_target_hz(&mut self, target_hz: f64) -> PyResult<()> {
        self.inner
            .set_target_hz(target_hz)
            .map_err(PyValueError::new_err)
    }

    /// Reset internal ring buffers and humming continuity state strictly in place.
    fn reset(&mut self) {
        self.inner.reset();
    }

    /// Push a chunk of mono samples; returns `True` when a new `20 ms` hop updated telemetry.
    fn push_samples(&mut self, samples: Vec<f64>) -> bool {
        self.inner.push_samples(&samples)
    }

    /// Return the 12-element scalar telemetry vector matching WebAssembly worklet ABI order.
    fn telemetry(&self) -> Vec<f64> {
        self.inner.telemetry().to_vec()
    }
}

/// Analyse a complete mono PCM buffer as a vocal toning biofeedback frame, returning the
/// 12-element scalar telemetry vector matching native Rust and WebAssembly.
#[pyfunction]
#[pyo3(signature = (samples, sample_rate_hz, target_hz=136.1, lock_tolerance_cents=35.0))]
pub fn py_analyze_vocal_toning_frame(
    samples: Vec<f64>,
    sample_rate_hz: f64,
    target_hz: f64,
    lock_tolerance_cents: f64,
) -> PyResult<Vec<f64>> {
    let cfg = fluctara_signal::VocalToningConfig {
        target_hz,
        lock_tolerance_cents,
        ..fluctara_signal::VocalToningConfig::default_for_rate(sample_rate_hz)
    };
    let snap = fluctara_signal::analyze_vocal_toning_frame(&samples, &cfg)
        .map_err(PyValueError::new_err)?;
    Ok(snap.to_telemetry_array().to_vec())
}

// ─── Entrainment: PyProtocolRunner ───────────────────────────────────

pub(super) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<PyHRVAnalyzer>()?;
    m.add_class::<PyEEGProcessor>()?;
    m.add_class::<PyBiquadFilter>()?;
    m.add_class::<PyCoherenceAnalyzerSignal>()?;
    m.add_class::<PyPidController>()?;
    m.add_class::<PySessionStateMachine>()?;
    m.add_class::<PyAdaptationRuleEvaluator>()?;
    m.add_class::<PySensorProjector>()?;
    m.add_class::<PySspeForecaster>()?;
    m.add_class::<PyBurgArPredictor>()?;
    m.add_class::<PySleepCueGate>()?;
    m.add_class::<PyVocalToningTracker>()?;
    m.add_function(wrap_pyfunction!(py_verify_onnx_model_sha256, m)?)?;
    m.add_function(wrap_pyfunction!(py_resolve_biosignal_backend, m)?)?;
    m.add_class::<PyArtifactPipeline>()?;
    m.add_function(wrap_pyfunction!(py_symmetric_jacobi_eigen, m)?)?;
    m.add_function(wrap_pyfunction!(py_generate_golay_pair, m)?)?;
    m.add_function(wrap_pyfunction!(py_generate_mls_11, m)?)?;
    m.add_function(wrap_pyfunction!(py_build_loopback_probe, m)?)?;
    m.add_function(wrap_pyfunction!(py_analyze_loopback_capture, m)?)?;
    m.add_function(wrap_pyfunction!(py_build_loopback_timing_report_json, m)?)?;
    m.add_function(wrap_pyfunction!(py_analyze_vocal_toning_frame, m)?)?;
    Ok(())
}
