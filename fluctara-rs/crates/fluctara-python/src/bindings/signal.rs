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

#[pyclass(name = "RustHRVAnalyzer")]
struct PyHRVAnalyzer {
    inner: fluctara_signal::HRVAnalyzer,
}

#[pymethods]
impl PyHRVAnalyzer {
    #[new]
    #[pyo3(signature = (capacity = 300))]
    fn new(capacity: usize) -> Self {
        Self {
            inner: fluctara_signal::HRVAnalyzer::new(capacity),
        }
    }

    fn add_rr_interval(&mut self, rr_ms: f64) {
        self.inner.add_rr_interval(rr_ms);
    }

    fn buffer_len(&self) -> usize {
        self.inner.buffer_len()
    }

    fn analyze(&self, py: Python<'_>) -> PyResult<Option<Py<PyAny>>> {
        match self.inner.analyze() {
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
    #[new]
    #[pyo3(signature = (sample_rate = 256.0, window_size = 256))]
    fn new(sample_rate: f64, window_size: usize) -> Self {
        Self {
            inner: fluctara_signal::EEGProcessor::new(sample_rate, window_size),
        }
    }

    fn band_powers(&self, py: Python<'_>, signal: Vec<f64>) -> PyResult<Py<PyAny>> {
        let bp = self.inner.band_powers(&signal);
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

    fn peak_frequency(&self, signal: Vec<f64>) -> Option<f64> {
        self.inner.peak_frequency(&signal)
    }

    fn has_artifact(&self, signal: Vec<f64>) -> bool {
        self.inner.has_artifact(&signal)
    }

    /// Spectral entropy — consciousness complexity proxy (BIS grade).
    fn spectral_entropy(&self, signal: Vec<f64>) -> f64 {
        self.inner.spectral_entropy(&signal)
    }

    /// 1/f spectral slope — power-law exponent (healthy ≈ -1).
    fn spectral_slope(&self, signal: Vec<f64>) -> f64 {
        self.inner.spectral_slope(&signal)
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
        Ok(Self {
            inner: fluctara_signal::BiquadFilter::new(ft, sample_rate, freq, q),
        })
    }

    fn filter(&mut self, input: Vec<f64>) -> Vec<f64> {
        self.inner.filter(&input)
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
    fn coherence_index(hrv: Vec<f64>, eeg: Vec<f64>) -> f64 {
        fluctara_signal::CoherenceAnalyzer::coherence_index(&hrv, &eeg)
    }

    #[staticmethod]
    fn phi_approximation(channels: Vec<Vec<f64>>) -> f64 {
        fluctara_signal::CoherenceAnalyzer::phi_approximation(&channels)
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
    fn new(kp: f64, ki: f64, kd: f64, output_min: f64, output_max: f64) -> Self {
        Self {
            inner: fluctara_closedloop::PidController::new(kp, ki, kd, output_min, output_max),
        }
    }

    fn update(&mut self, error: f64, dt: f64) -> f64 {
        self.inner.update(error, dt)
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

// ─── Entrainment: PyProtocolRunner ───────────────────────────────────

pub(super) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<PyHRVAnalyzer>()?;
    m.add_class::<PyEEGProcessor>()?;
    m.add_class::<PyBiquadFilter>()?;
    m.add_class::<PyCoherenceAnalyzerSignal>()?;
    m.add_class::<PyPidController>()?;
    m.add_class::<PySessionStateMachine>()?;
    m.add_class::<PyAdaptationRuleEvaluator>()?;
    Ok(())
}
