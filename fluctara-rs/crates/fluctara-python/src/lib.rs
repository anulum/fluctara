// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Fluctara Engine PyO3 FFI Bindings

//! CPython bindings for the Fluctara Rust workspace.
//!
//! The extension exposes selected core, audio, protocol, signal-model, and
//! experimental numerical APIs through PyO3. Rust vectors and Python containers
//! generally cross the boundary by conversion or allocation; callers should not
//! assume zero-copy behavior. Only explicitly detached operations release the
//! Python GIL while Rust work runs.
//!
//! Many validation failures are translated to `ValueError`, while panic behavior
//! and other errors remain those of the wrapped implementation. The binding does
//! not add measurement provenance, scientific validity, hardware qualification,
//! or clinical meaning to a Rust result. API compatibility is governed jointly
//! by the Python package surface and the compiled extension version.

use std::sync::Arc;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;

use fluctara_core::knowledge::ExternalKnowledge;
use fluctara_core::nli::ExternalNli;
use fluctara_core::{CoherenceScorer, InMemoryKnowledge, SafetyKernel, StreamingKernel};
use fluctara_types::score::CoherenceScore;
use fluctara_types::{FluctaraConfig, StreamSession};

use fluctara_audio::{
    AttractorType, BinauralGenerator, ChaosEngine, ChaosPoint, GenerativeConfig, GenerativeEngine,
    HapticPattern, IsochronicGenerator, MultiCarrierMixer, NoiseColor, NoiseGenerator, Position3D,
    QualityConfig, QualityReport, SomaticEngine, SpatialProcessor, XRMapper, analyze_quality,
    audio_fingerprint, fingerprint_similarity,
    mixer::{CarrierConfig, MixerConfig},
    observe_codec_survival, plan_mastering_gain,
};
use fluctara_consciousness::{
    PGBOConfig, PGBOEngine, TCBOConfig, TCBOController, TCBOControllerConfig, TCBOObserver,
};
use fluctara_entrainment::{BrainwaveBand, Protocol, ProtocolRunner, RunnerState, all_protocols};
use fluctara_evs::{EVSConfig, EVSScorer};
use fluctara_llm::ArcaneSapienceEngine;
use fluctara_physics::{
    L16Controller, SECFunctional, UPDEState, UPDEStepper, l16_closure::L16CostInputs,
    params::N_LAYERS,
};
use fluctara_sc::StochasticSCPN;
use fluctara_ssgf::{SSGFConfig, SSGFEngine};

mod sonification;

// ─── PyFluctaraConfig ───────────────────────────────────────────────

/// Python-visible configuration for the Fluctara Engine.
#[pyclass(name = "FluctaraConfig", from_py_object)]
#[derive(Clone)]
struct PyFluctaraConfig {
    inner: FluctaraConfig,
}

#[pymethods]
impl PyFluctaraConfig {
    #[new]
    #[pyo3(signature = (
        coherence_threshold = 0.6,
        hard_limit = 0.5,
        w_logic = 0.6,
        w_fact = 0.4,
        window_size = 10,
        window_threshold = 0.55,
        trend_window = 5,
        trend_threshold = 0.15,
        history_window = 5,
        deadline_ms = 50,
        logit_entropy_limit = 1.2,
    ))]
    #[allow(clippy::too_many_arguments)]
    fn new(
        coherence_threshold: f64,
        hard_limit: f64,
        w_logic: f64,
        w_fact: f64,
        window_size: usize,
        window_threshold: f64,
        trend_window: usize,
        trend_threshold: f64,
        history_window: usize,
        deadline_ms: u64,
        logit_entropy_limit: f64,
    ) -> PyResult<Self> {
        let config = FluctaraConfig {
            coherence_threshold,
            hard_limit,
            w_logic,
            w_fact,
            window_size,
            window_threshold,
            trend_window,
            trend_threshold,
            history_window,
            deadline_ms,
            logit_entropy_limit,
        };
        config
            .validate()
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(Self { inner: config })
    }

    /// Construct from JSON string.
    #[staticmethod]
    fn from_json(json: &str) -> PyResult<Self> {
        let config =
            FluctaraConfig::from_json(json).map_err(|e| PyValueError::new_err(e.to_string()))?;
        config
            .validate()
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(Self { inner: config })
    }

    fn __repr__(&self) -> String {
        format!(
            "FluctaraConfig(threshold={}, hard_limit={}, deadline_ms={})",
            self.inner.coherence_threshold, self.inner.hard_limit, self.inner.deadline_ms
        )
    }
}

// ─── PyCoherenceScore ───────────────────────────────────────────────

/// Python-visible coherence score result.
#[pyclass(name = "CoherenceScore", from_py_object)]
#[derive(Clone)]
struct PyCoherenceScore {
    inner: CoherenceScore,
}

#[pymethods]
impl PyCoherenceScore {
    #[getter]
    fn score(&self) -> f64 {
        self.inner.score
    }

    #[getter]
    fn approved(&self) -> bool {
        self.inner.approved
    }

    #[getter]
    fn h_logical(&self) -> f64 {
        self.inner.h_logical
    }

    #[getter]
    fn h_factual(&self) -> f64 {
        self.inner.h_factual
    }

    fn to_dict<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let dict = PyDict::new(py);
        dict.set_item("score", self.inner.score)?;
        dict.set_item("approved", self.inner.approved)?;
        dict.set_item("h_logical", self.inner.h_logical)?;
        dict.set_item("h_factual", self.inner.h_factual)?;
        Ok(dict)
    }

    fn __repr__(&self) -> String {
        format!(
            "CoherenceScore(score={:.4}, approved={}, h_logical={:.4}, h_factual={:.4})",
            self.inner.score, self.inner.approved, self.inner.h_logical, self.inner.h_factual
        )
    }
}

// ─── PyStreamSession ────────────────────────────────────────────────

/// Python-visible streaming session trace.
#[pyclass(name = "StreamSession", from_py_object)]
#[derive(Clone)]
struct PyStreamSession {
    inner: StreamSession,
}

#[pymethods]
impl PyStreamSession {
    #[getter]
    fn halted(&self) -> bool {
        self.inner.halted
    }

    #[getter]
    fn halt_index(&self) -> i32 {
        self.inner.halt_index
    }

    #[getter]
    fn halt_reason(&self) -> &str {
        &self.inner.halt_reason
    }

    #[getter]
    fn tokens(&self) -> Vec<String> {
        self.inner.tokens.clone()
    }

    #[getter]
    fn coherence_history(&self) -> Vec<f64> {
        self.inner.coherence_history.clone()
    }

    fn output(&self) -> String {
        self.inner.output()
    }

    fn token_count(&self) -> usize {
        self.inner.token_count()
    }

    fn avg_coherence(&self) -> f64 {
        self.inner.avg_coherence()
    }

    fn min_coherence(&self) -> f64 {
        self.inner.min_coherence()
    }

    fn duration_ms(&self) -> f64 {
        self.inner.duration_ms()
    }

    fn __repr__(&self) -> String {
        format!(
            "StreamSession(tokens={}, halted={}, avg_coh={:.4})",
            self.inner.token_count(),
            self.inner.halted,
            self.inner.avg_coherence(),
        )
    }
}

// ─── RustSafetyKernel ───────────────────────────────────────────────

/// Basic per-token safety kernel exposed to Python.
///
/// Drop-in replacement for `SafetyKernel` from `kernel.py`.
#[pyclass(name = "RustSafetyKernel")]
struct PySafetyKernel {
    inner: SafetyKernel,
}

#[pymethods]
impl PySafetyKernel {
    #[new]
    #[pyo3(signature = (hard_limit = 0.5))]
    fn new(hard_limit: f64) -> Self {
        Self {
            inner: SafetyKernel::new(hard_limit),
        }
    }

    /// Process tokens with a coherence callback.
    ///
    /// Args:
    ///     tokens: List of token strings.
    ///     coherence_callback: Callable[[str], float] — returns score per token.
    ///
    /// Returns:
    ///     Assembled output string, or halt message.
    fn stream_output(
        &self,
        py: Python<'_>,
        tokens: Vec<String>,
        coherence_callback: Py<PyAny>,
    ) -> PyResult<String> {
        let token_refs: Vec<&str> = tokens.iter().map(|s| s.as_str()).collect();
        let cb = |token: &str| -> f64 {
            Python::try_attach(|py| match coherence_callback.call1(py, (token,)) {
                Ok(result) => result.extract::<f64>(py).unwrap_or(0.0),
                Err(_) => 0.0,
            })
            .unwrap_or(0.0)
        };
        let _ = py;
        Ok(self.inner.stream_output(&token_refs, &cb))
    }

    fn emergency_stop(&self) {
        self.inner.emergency_stop();
    }

    fn reactivate(&self) {
        self.inner.reactivate();
    }

    #[getter]
    fn is_active(&self) -> bool {
        self.inner.is_active()
    }
}

// ─── RustStreamingKernel ────────────────────────────────────────────

/// Streaming safety kernel with sliding window + trend detection.
///
/// Drop-in replacement for `StreamingKernel` from `streaming.py`.
#[pyclass(name = "RustStreamingKernel")]
struct PyStreamingKernel {
    inner: StreamingKernel,
}

#[pymethods]
impl PyStreamingKernel {
    #[new]
    #[pyo3(signature = (config = None))]
    fn new(config: Option<PyFluctaraConfig>) -> Self {
        let cfg = config.map(|c| c.inner).unwrap_or_default();
        Self {
            inner: StreamingKernel::new(cfg),
        }
    }

    /// Process tokens with full streaming oversight.
    ///
    /// Returns a `StreamSession` with complete oversight trace.
    fn stream_tokens(
        &self,
        py: Python<'_>,
        tokens: Vec<String>,
        coherence_callback: Py<PyAny>,
    ) -> PyResult<PyStreamSession> {
        let token_refs: Vec<&str> = tokens.iter().map(|s| s.as_str()).collect();
        let cb = |token: &str| -> f64 {
            Python::try_attach(|py| match coherence_callback.call1(py, (token,)) {
                Ok(result) => result.extract::<f64>(py).unwrap_or(0.0),
                Err(_) => 0.0,
            })
            .unwrap_or(0.0)
        };
        let _ = py;
        let session = self.inner.stream_tokens(&token_refs, &cb);
        Ok(PyStreamSession { inner: session })
    }

    /// Backward-compatible string output.
    fn stream_output(
        &self,
        py: Python<'_>,
        tokens: Vec<String>,
        coherence_callback: Py<PyAny>,
    ) -> PyResult<String> {
        let token_refs: Vec<&str> = tokens.iter().map(|s| s.as_str()).collect();
        let cb = |token: &str| -> f64 {
            Python::try_attach(|py| match coherence_callback.call1(py, (token,)) {
                Ok(result) => result.extract::<f64>(py).unwrap_or(0.0),
                Err(_) => 0.0,
            })
            .unwrap_or(0.0)
        };
        let _ = py;
        Ok(self.inner.stream_output(&token_refs, &cb))
    }

    fn reactivate(&self) {
        self.inner.reactivate();
    }

    #[getter]
    fn is_active(&self) -> bool {
        self.inner.is_active()
    }
}

// ─── RustCoherenceScorer ────────────────────────────────────────────

/// Dual-entropy coherence scorer exposed to Python.
///
/// Drop-in replacement for `CoherenceScorer` from `scorer.py`.
///
/// NLI and knowledge callbacks are Python callables that cross the FFI
/// boundary per invocation. The rest of the hot path runs in Rust.
#[pyclass(name = "RustCoherenceScorer")]
struct PyCoherenceScorer {
    inner: CoherenceScorer,
}

#[pymethods]
impl PyCoherenceScorer {
    /// Create a new scorer.
    ///
    /// Args:
    ///     config: Optional FluctaraConfig (uses defaults if None).
    ///     nli_callback: Optional Callable[[str, str], float] for NLI scoring.
    ///                   If None, uses the heuristic NLI fallback.
    ///     knowledge_callback: Optional Callable[[str], Optional[str]] for RAG.
    ///                        If None, uses in-memory default facts.
    #[new]
    #[pyo3(signature = (config = None, nli_callback = None, knowledge_callback = None))]
    fn new(
        config: Option<PyFluctaraConfig>,
        nli_callback: Option<Py<PyAny>>,
        knowledge_callback: Option<Py<PyAny>>,
    ) -> PyResult<Self> {
        let cfg = config.map(|c| c.inner).unwrap_or_default();

        let nli: Arc<dyn fluctara_core::nli::NliBackend> = match nli_callback {
            Some(cb) => Arc::new(ExternalNli::new(move |premise: &str, hypothesis: &str| {
                Python::try_attach(|py| match cb.call1(py, (premise, hypothesis)) {
                    Ok(result) => result.extract::<f64>(py).unwrap_or(0.5),
                    Err(_) => 0.5,
                })
                .unwrap_or(0.5)
            })),
            None => Arc::new(fluctara_core::HeuristicNli),
        };

        let knowledge: Arc<dyn fluctara_core::knowledge::GroundTruthStore> =
            match knowledge_callback {
                Some(cb) => Arc::new(ExternalKnowledge::new(move |query: &str| {
                    Python::try_attach(|py| match cb.call1(py, (query,)) {
                        Ok(result) => result.extract::<Option<String>>(py).unwrap_or(None),
                        Err(_) => None,
                    })
                    .unwrap_or(None)
                })),
                None => Arc::new(InMemoryKnowledge::new()),
            };

        Ok(Self {
            inner: CoherenceScorer::new(cfg, nli, knowledge),
        })
    }

    /// Score an action and decide whether to approve it.
    ///
    /// Returns: tuple(approved: bool, score: CoherenceScore)
    fn review(&self, prompt: &str, action: &str) -> PyResult<(bool, PyCoherenceScore)> {
        let (approved, score) = self.inner.review(prompt, action);
        Ok((approved, PyCoherenceScore { inner: score }))
    }

    /// Compute composite divergence (lower is better).
    fn compute_divergence(&self, prompt: &str, action: &str) -> f64 {
        self.inner.compute_divergence(prompt, action)
    }

    /// Logical divergence via NLI.
    fn calculate_logical_divergence(&self, prompt: &str, text_output: &str) -> f64 {
        self.inner.calculate_logical_divergence(prompt, text_output)
    }

    /// Factual divergence via ground truth store.
    fn calculate_factual_divergence(&self, prompt: &str, text_output: &str) -> f64 {
        self.inner.calculate_factual_divergence(prompt, text_output)
    }

    #[getter]
    fn history_len(&self) -> usize {
        self.inner.history_len()
    }
}

// ─── RustUPDEStepper ──────────────────────────────────────────────

/// UPDE Kuramoto integrator for 16-layer SCPN phase dynamics.
#[pyclass(name = "RustUPDEStepper")]
struct PyUPDEStepper {
    inner: UPDEStepper,
}

#[pymethods]
impl PyUPDEStepper {
    #[new]
    #[pyo3(signature = (dt = 0.01, field_pressure = 0.1, noise_amplitude = 0.05))]
    fn new(dt: f64, field_pressure: f64, noise_amplitude: f64) -> Self {
        Self {
            inner: UPDEStepper::new(dt, field_pressure, noise_amplitude),
        }
    }

    /// Create initial state with given phases.
    #[staticmethod]
    fn create_state(py: Python<'_>, theta: Vec<f64>) -> PyResult<Py<PyAny>> {
        let state = UPDEState::new(theta);
        let dict = PyDict::new(py);
        dict.set_item("theta", state.theta.clone())?;
        dict.set_item("t", state.t)?;
        dict.set_item("r_global", state.r_global)?;
        dict.set_item("step_count", state.step_count)?;
        Ok(dict.into())
    }

    /// Create random initial state.
    #[staticmethod]
    fn random_state(py: Python<'_>) -> PyResult<Py<PyAny>> {
        let state = UPDEState::random(N_LAYERS);
        let dict = PyDict::new(py);
        dict.set_item("theta", state.theta.clone())?;
        dict.set_item("t", state.t)?;
        dict.set_item("r_global", state.r_global)?;
        dict.set_item("step_count", state.step_count)?;
        Ok(dict.into())
    }

    /// Advance by n_steps. Returns dict with theta, t, r_global, step_count.
    fn run(&mut self, py: Python<'_>, theta: Vec<f64>, n_steps: u64) -> PyResult<Py<PyAny>> {
        let state = UPDEState::new(theta);
        let result = self
            .inner
            .run(&state, n_steps)
            .map_err(PyValueError::new_err)?;
        let dict = PyDict::new(py);
        dict.set_item("theta", result.theta.clone())?;
        dict.set_item("t", result.t)?;
        dict.set_item("r_global", result.r_global)?;
        dict.set_item("step_count", result.step_count)?;
        Ok(dict.into())
    }
}

// ─── RustSECFunctional ───────────────────────────────────────────

/// SEC Lyapunov functional for coherence scoring.
#[pyclass(name = "RustSECFunctional")]
struct PySECFunctional {
    inner: SECFunctional,
}

#[pymethods]
impl PySECFunctional {
    #[new]
    #[pyo3(signature = (lambda_omega = 0.1, lambda_entropy = 0.01))]
    fn new(lambda_omega: f64, lambda_entropy: f64) -> Self {
        Self {
            inner: SECFunctional::new(lambda_omega, lambda_entropy),
        }
    }

    /// Evaluate the full SEC functional.
    #[pyo3(signature = (theta, theta_prev = None, dt = 0.01))]
    fn evaluate(
        &mut self,
        py: Python<'_>,
        theta: Vec<f64>,
        theta_prev: Option<Vec<f64>>,
        dt: f64,
    ) -> PyResult<Py<PyAny>> {
        let prev_ref = theta_prev.as_deref();
        let result = self
            .inner
            .evaluate(&theta, prev_ref, dt)
            .map_err(PyValueError::new_err)?;
        let dict = PyDict::new(py);
        dict.set_item("v", result.v)?;
        dict.set_item("v_normalised", result.v_normalised)?;
        dict.set_item("r_global", result.r_global)?;
        dict.set_item("dv_dt", result.dv_dt)?;
        dict.set_item("coherence_score", result.coherence_score)?;
        dict.set_item("v_coupling", result.v_coupling)?;
        dict.set_item("v_frequency", result.v_frequency)?;
        dict.set_item("v_entropy", result.v_entropy)?;
        Ok(dict.into())
    }

    /// Critical coupling K_c estimate.
    fn critical_coupling(&self) -> f64 {
        self.inner.critical_coupling()
    }
}

// ─── RustL16Controller ───────────────────────────────────────────

/// L16 Director cybernetic closure controller.
#[pyclass(name = "RustL16Controller")]
struct PyL16Controller {
    inner: L16Controller,
}

#[pymethods]
impl PyL16Controller {
    #[new]
    #[pyo3(signature = (
        n = 16,
        plv_threshold = 0.6,
        plv_window = 10,
        h_rec_window = 5,
        refusal_lr_factor = 0.5,
        refusal_d_factor = 0.5,
        refusal_tau_factor = 1.5,
    ))]
    #[allow(clippy::too_many_arguments)]
    fn new(
        n: usize,
        plv_threshold: f64,
        plv_window: usize,
        h_rec_window: usize,
        refusal_lr_factor: f64,
        refusal_d_factor: f64,
        refusal_tau_factor: f64,
    ) -> Self {
        Self {
            inner: L16Controller::new(
                n,
                plv_threshold,
                plv_window,
                h_rec_window,
                refusal_lr_factor,
                refusal_d_factor,
                refusal_tau_factor,
            ),
        }
    }

    /// Execute one L16 controller step.
    #[allow(clippy::too_many_arguments)]
    fn step(
        &mut self,
        py: Python<'_>,
        theta: Vec<f64>,
        r_global: f64,
        plv: f64,
        c7: f64,
        c8: f64,
        c10: f64,
        p_h1: f64,
        h_frob: f64,
        dt: f64,
    ) -> PyResult<Py<PyAny>> {
        let costs = L16CostInputs {
            c7_symbolic: c7,
            c8_phase: c8,
            c10_boundary: c10,
            p_h1,
            h_frob,
        };
        let result = self
            .inner
            .step(&theta, &[], 0, &[], 0, r_global, plv, &costs, dt);
        let dict = PyDict::new(py);
        dict.set_item("lambda7", result.lambda7)?;
        dict.set_item("lambda8", result.lambda8)?;
        dict.set_item("lambda10", result.lambda10)?;
        dict.set_item("nu_star", result.nu_star)?;
        dict.set_item("gate_open", result.gate_open)?;
        dict.set_item("refusal", result.refusal)?;
        dict.set_item("h_rec", result.h_rec)?;
        dict.set_item("avg_plv", result.avg_plv)?;
        dict.set_item("lr_z_scale", result.lr_z_scale)?;
        dict.set_item("d_theta_scale", result.d_theta_scale)?;
        dict.set_item("tau_d_scale", result.tau_d_scale)?;
        Ok(dict.into())
    }

    /// Check if PLV precedence gate is open.
    fn plv_gate_open(&self) -> bool {
        self.inner.plv_gate_open()
    }
}

// ─── RustTCBOObserver ─────────────────────────────────────────────

/// TCBO consciousness boundary observer.
#[pyclass(name = "RustTCBOObserver")]
struct PyTCBOObserver {
    inner: TCBOObserver,
}

#[pymethods]
impl PyTCBOObserver {
    #[new]
    #[pyo3(signature = (n = 16, tau_h1 = 0.72, beta = 8.0, window_size = 50))]
    fn new(n: usize, tau_h1: f64, beta: f64, window_size: usize) -> Self {
        let cfg = TCBOConfig {
            tau_h1,
            beta,
            window_size,
            ..Default::default()
        };
        Self {
            inner: TCBOObserver::new(n, cfg),
        }
    }

    /// Push a phase vector and compute p_h1.
    fn push_and_compute(&mut self, theta: Vec<f64>, force: bool) -> f64 {
        self.inner.push_and_compute(&theta, force)
    }

    /// Push a phase vector without computing.
    fn push(&mut self, theta: Vec<f64>) {
        self.inner.push(&theta);
    }

    /// Force computation of p_h1.
    fn compute(&mut self) -> f64 {
        self.inner.compute(true)
    }

    #[getter]
    fn p_h1(&self) -> f64 {
        self.inner.p_h1
    }

    #[getter]
    fn is_conscious(&self) -> bool {
        self.inner.is_conscious
    }

    fn reset(&mut self) {
        self.inner.reset();
    }
}

// ─── RustTCBOController ──────────────────────────────────────────

/// TCBO PI controller for gap-junction coupling.
#[pyclass(name = "RustTCBOController")]
struct PyTCBOController {
    inner: TCBOController,
}

#[pymethods]
impl PyTCBOController {
    #[new]
    #[pyo3(signature = (tau_h1 = 0.72, kp = 0.8, ki = 0.2, kappa_max = 5.0))]
    fn new(tau_h1: f64, kp: f64, ki: f64, kappa_max: f64) -> Self {
        let cfg = TCBOControllerConfig {
            tau_h1,
            kp,
            ki,
            kappa_max,
            ..Default::default()
        };
        Self {
            inner: TCBOController::new(cfg),
        }
    }

    /// Execute one PI step. Returns new kappa.
    fn step(&mut self, p_h1: f64, current_kappa: f64, dt: f64) -> f64 {
        self.inner.step(p_h1, current_kappa, dt)
    }

    /// Check if consciousness gate is open.
    #[pyo3(signature = (p_h1 = None))]
    fn is_gate_open(&self, p_h1: Option<f64>) -> bool {
        self.inner.is_gate_open(p_h1)
    }

    fn reset(&mut self) {
        self.inner.reset();
    }
}

// ─── RustPGBOEngine ──────────────────────────────────────────────

/// PGBO Phase→Geometry Bridge Operator engine.
#[pyclass(name = "RustPGBOEngine")]
struct PyPGBOEngine {
    inner: PGBOEngine,
}

#[pymethods]
impl PyPGBOEngine {
    #[new]
    #[pyo3(signature = (n = 16, alpha = 0.5, kappa = 0.3, u_cap = 10.0, traceless = false))]
    fn new(n: usize, alpha: f64, kappa: f64, u_cap: f64, traceless: bool) -> Self {
        let cfg = PGBOConfig {
            alpha,
            kappa,
            u_cap,
            traceless,
            ..Default::default()
        };
        Self {
            inner: PGBOEngine::new(n, cfg),
        }
    }

    /// Compute PGBO from current phases. Returns dict with u_mu, h_munu, u_norm, h_frob.
    fn compute(&mut self, py: Python<'_>, theta: Vec<f64>, dt: f64) -> PyResult<Py<PyAny>> {
        self.inner.compute(&theta, dt);
        let dict = PyDict::new(py);
        dict.set_item("u_mu", self.inner.u_mu.clone())?;
        dict.set_item("h_munu", self.inner.h_munu.clone())?;
        dict.set_item("u_norm", self.inner.u_norm)?;
        dict.set_item("h_trace", self.inner.h_trace)?;
        dict.set_item("h_frob", self.inner.h_frob)?;
        Ok(dict.into())
    }

    /// Set boundary injection potential (L10 handle).
    fn set_boundary_potential(&mut self, a_mu: Vec<f64>) {
        self.inner.set_boundary_potential(&a_mu);
    }

    fn reset(&mut self) {
        self.inner.reset();
    }

    #[getter]
    fn u_norm(&self) -> f64 {
        self.inner.u_norm
    }

    #[getter]
    fn h_frob(&self) -> f64 {
        self.inner.h_frob
    }
}

// ─── RustSSGFEngine ──────────────────────────────────────────────

/// SSGF Geometry Engine — outer-cycle orchestrator.
#[pyclass(name = "RustSSGFEngine")]
struct PySSGFEngine {
    inner: SSGFEngine,
}

#[pymethods]
impl PySSGFEngine {
    #[new]
    #[pyo3(signature = (
        omega = None,
        k = None,
        n = 16,
        lr_z = 0.01,
        n_micro = 10,
        noise_amp = 0.02,
        pgbo_enabled = true,
        seed = 42,
    ))]
    #[allow(clippy::too_many_arguments)]
    fn new(
        omega: Option<Vec<f64>>,
        k: Option<Vec<f64>>,
        n: usize,
        lr_z: f64,
        n_micro: usize,
        noise_amp: f64,
        pgbo_enabled: bool,
        seed: u64,
    ) -> PyResult<Self> {
        use fluctara_physics::params::{OMEGA_N, build_knm_matrix};

        let omega_vec = omega.unwrap_or_else(|| OMEGA_N.to_vec());
        let k_vec = k.unwrap_or_else(|| {
            let knm = build_knm_matrix();
            knm.iter().flat_map(|row| row.iter().copied()).collect()
        });

        if omega_vec.len() != n {
            return Err(PyValueError::new_err(format!(
                "omega length {} != n={}",
                omega_vec.len(),
                n
            )));
        }
        if k_vec.len() != n * n {
            return Err(PyValueError::new_err(format!(
                "k length {} != n*n={}",
                k_vec.len(),
                n * n
            )));
        }

        let config = SSGFConfig {
            n,
            lr_z,
            n_micro,
            noise_amp,
            pgbo_enabled,
            seed,
            ..SSGFConfig::default()
        };

        Ok(Self {
            inner: SSGFEngine::new(&omega_vec, &k_vec, config),
        })
    }

    /// Run n outer-cycle steps. Returns list of step log dicts.
    fn run(&mut self, py: Python<'_>, n_outer: usize) -> PyResult<Py<PyAny>> {
        let logs = self.inner.run(n_outer);
        let list = pyo3::types::PyList::empty(py);
        for log in &logs {
            let dict = PyDict::new(py);
            dict.set_item("step", log.step)?;
            dict.set_item("r_global", log.r_global)?;
            dict.set_item("fiedler_value", log.fiedler_value)?;
            dict.set_item("spectral_gap", log.spectral_gap)?;
            dict.set_item("h_rec", log.h_rec)?;
            dict.set_item("gate_open", log.gate_open)?;
            dict.set_item("refusal", log.refusal)?;
            dict.set_item("w_valid", log.w_valid)?;
            dict.set_item("eigval_ordered", log.eigval_ordered)?;
            dict.set_item("u_total", log.costs.u_total)?;
            dict.set_item("c_micro", log.costs.c_micro)?;
            dict.set_item("pgbo_u_norm", log.pgbo_u_norm)?;
            dict.set_item("pgbo_h_frob", log.pgbo_h_frob)?;
            dict.set_item("tcbo_p_h1", log.tcbo_p_h1)?;
            dict.set_item("tcbo_gate_open", log.tcbo_gate_open)?;
            list.append(dict)?;
        }
        Ok(list.into())
    }

    /// Execute one outer-cycle step. Returns step log dict.
    fn outer_step(&mut self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let log = self.inner.outer_step();
        let dict = PyDict::new(py);
        dict.set_item("step", log.step)?;
        dict.set_item("r_global", log.r_global)?;
        dict.set_item("fiedler_value", log.fiedler_value)?;
        dict.set_item("spectral_gap", log.spectral_gap)?;
        dict.set_item("h_rec", log.h_rec)?;
        dict.set_item("gate_open", log.gate_open)?;
        dict.set_item("refusal", log.refusal)?;
        dict.set_item("w_valid", log.w_valid)?;
        dict.set_item("eigval_ordered", log.eigval_ordered)?;
        dict.set_item("u_total", log.costs.u_total)?;
        dict.set_item("c_micro", log.costs.c_micro)?;
        dict.set_item("pgbo_u_norm", log.pgbo_u_norm)?;
        dict.set_item("pgbo_h_frob", log.pgbo_h_frob)?;
        dict.set_item("tcbo_p_h1", log.tcbo_p_h1)?;
        dict.set_item("tcbo_gate_open", log.tcbo_gate_open)?;
        Ok(dict.into())
    }

    /// Get audio mapping from current state.
    fn audio_mapping(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let m = self.inner.audio_mapping();
        let dict = PyDict::new(py);
        dict.set_item("r_global", m.r_global)?;
        dict.set_item("entrainment_intensity", m.entrainment_intensity)?;
        dict.set_item("beat_hz", m.beat_hz)?;
        dict.set_item("pulse_hz", m.pulse_hz)?;
        dict.set_item("spatial_angle_deg", m.spatial_angle_deg)?;
        dict.set_item("brainwave_band", m.brainwave_band)?;
        dict.set_item("fiedler_stability", m.fiedler_stability)?;
        dict.set_item("spectral_gap", m.spectral_gap)?;
        dict.set_item("geometry_density", m.geometry_density)?;
        dict.set_item("l16_gate_open", m.l16_gate_open)?;
        dict.set_item("l16_refusal", m.l16_refusal)?;
        dict.set_item("tcbo_p_h1", m.tcbo_p_h1)?;
        dict.set_item("tcbo_gate_open", m.tcbo_gate_open)?;
        dict.set_item("pgbo_u_norm", m.pgbo_u_norm)?;
        dict.set_item("pgbo_h_frob", m.pgbo_h_frob)?;
        dict.set_item("high_coherence_mode", m.high_coherence_mode)?;
        dict.set_item("coherence_boost_factor", m.coherence_boost_factor)?;
        Ok(dict.into())
    }

    /// Inject TCBO p_h1 from external observer.
    fn set_tcbo_p_h1(&mut self, p_h1: f64) {
        self.inner.set_tcbo_p_h1(p_h1);
    }

    /// Current R_global.
    fn r_global(&self) -> f64 {
        self.inner.r_global()
    }

    /// Current step count.
    fn step_count(&self) -> usize {
        self.inner.step_count()
    }
}

// ─── Audio: PyBinauralGenerator ──────────────────────────────────────

// ─── Audio: PyChaosEngine ──────────────────────────────────────────

// ─── Audio: PyGenerativeEngine ─────────────────────────────────────

// ─── WebXR: Immersive Mapping ─────────────────────────────────────

#[pyfunction]
#[allow(dead_code)]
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

    fn generate(&mut self, latent: Vec<f32>) -> Vec<f32> {
        self.inner.generate(latent)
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
    #[pyo3(signature = (seed = 42))]
    fn new(seed: u64) -> Self {
        Self {
            inner: NoiseGenerator::new(seed),
        }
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
}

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

fn find_protocol(id: &str) -> PyResult<Protocol> {
    all_protocols()
        .into_iter()
        .find(|p| p.id == id)
        .ok_or_else(|| {
            let ids: Vec<&str> = all_protocols().iter().map(|p| p.id).collect();
            PyValueError::new_err(format!("unknown protocol '{}'. available: {:?}", id, ids))
        })
}

#[pyclass(name = "RustProtocolRunner")]
struct PyProtocolRunner {
    inner: ProtocolRunner,
    protocol_name: String,
    category: String,
    phase_count: usize,
    total_duration_s: f64,
}

#[pymethods]
impl PyProtocolRunner {
    #[new]
    fn new(protocol_id: &str) -> PyResult<Self> {
        let protocol = find_protocol(protocol_id)?;
        let name = protocol.name.to_string();
        let cat = protocol.category.name().to_string();
        let pc = protocol.phase_count();
        let dur = protocol.total_duration_s();
        Ok(Self {
            inner: ProtocolRunner::new(protocol),
            protocol_name: name,
            category: cat,
            phase_count: pc,
            total_duration_s: dur,
        })
    }

    fn start(&mut self) {
        self.inner.start();
    }

    fn pause(&mut self) {
        self.inner.pause();
    }

    fn resume(&mut self) {
        self.inner.resume();
    }

    fn stop(&mut self) {
        self.inner.stop();
    }

    fn tick(&mut self, dt_s: f64) {
        self.inner.tick(dt_s);
    }

    #[getter]
    fn state(&self) -> &'static str {
        match self.inner.state() {
            RunnerState::Idle => "idle",
            RunnerState::Running => "running",
            RunnerState::Paused => "paused",
            RunnerState::Completed => "completed",
        }
    }

    #[getter]
    fn progress(&self) -> f64 {
        self.inner.progress_fraction()
    }

    #[getter]
    fn protocol_id(&self) -> &str {
        self.inner.protocol_id()
    }

    #[getter]
    fn name(&self) -> &str {
        &self.protocol_name
    }

    #[getter]
    fn category(&self) -> &str {
        &self.category
    }

    #[getter]
    fn phases(&self) -> usize {
        self.phase_count
    }

    #[getter]
    fn duration_s(&self) -> f64 {
        self.total_duration_s
    }

    fn current_phase_name(&self) -> Option<String> {
        self.inner.current_phase_name().map(|s| s.to_string())
    }

    fn current_target(&self, py: Python<'_>) -> PyResult<Option<Py<PyAny>>> {
        match self.inner.current_target() {
            None => Ok(None),
            Some(ft) => {
                let dict = PyDict::new(py);
                dict.set_item("band", ft.band.name())?;
                dict.set_item("exact_hz", ft.exact_hz)?;
                dict.set_item("carrier_hz", ft.carrier_hz)?;
                let (lo, hi) = ft.band.range_hz();
                dict.set_item("band_lo_hz", lo)?;
                dict.set_item("band_hi_hz", hi)?;
                Ok(Some(dict.into()))
            }
        }
    }

    fn snapshot(&self, py: Python<'_>) -> PyResult<Option<Py<PyAny>>> {
        match self.inner.snapshot() {
            None => Ok(None),
            Some(s) => {
                let dict = PyDict::new(py);
                dict.set_item("phase_index", s.phase_index)?;
                dict.set_item("beat_hz", s.beat_hz)?;
                dict.set_item("carrier_hz", s.carrier_hz)?;
                dict.set_item("volume", s.volume)?;
                dict.set_item("phase_elapsed_s", s.phase_elapsed_s)?;
                dict.set_item("phase_remaining_s", s.phase_remaining_s)?;
                dict.set_item("session_elapsed_s", s.session_elapsed_s)?;
                Ok(Some(dict.into()))
            }
        }
    }

    fn __repr__(&self) -> String {
        format!(
            "ProtocolRunner(id='{}', state={}, progress={:.1}%)",
            self.inner.protocol_id(),
            self.state(),
            self.inner.progress_fraction() * 100.0
        )
    }
}

fn list_protocols_impl(py: Python<'_>) -> PyResult<Py<PyAny>> {
    let list = pyo3::types::PyList::empty(py);
    for p in &all_protocols() {
        let dict = PyDict::new(py);
        dict.set_item("id", p.id)?;
        dict.set_item("name", p.name)?;
        dict.set_item("category", p.category.name())?;
        dict.set_item("phases", p.phase_count())?;
        dict.set_item("duration_s", p.total_duration_s())?;
        list.append(dict)?;
    }
    Ok(list.into())
}

fn brainwave_bands_impl(py: Python<'_>) -> PyResult<Py<PyAny>> {
    let bands = [
        BrainwaveBand::Delta,
        BrainwaveBand::Theta,
        BrainwaveBand::Alpha,
        BrainwaveBand::Smr,
        BrainwaveBand::Beta,
        BrainwaveBand::Gamma,
    ];
    let list = pyo3::types::PyList::empty(py);
    for b in &bands {
        let dict = PyDict::new(py);
        let (lo, hi) = b.range_hz();
        dict.set_item("name", b.name())?;
        dict.set_item("lo_hz", lo)?;
        dict.set_item("hi_hz", hi)?;
        dict.set_item("center_hz", b.center_hz())?;
        list.append(dict)?;
    }
    Ok(list.into())
}

fn classify_frequency_impl(hz: f64) -> Option<String> {
    BrainwaveBand::from_frequency(hz).map(|b| b.name().to_string())
}

#[pyfunction]
fn py_list_protocols(py: Python<'_>) -> PyResult<Py<PyAny>> {
    list_protocols_impl(py)
}

#[pyfunction]
fn py_brainwave_bands(py: Python<'_>) -> PyResult<Py<PyAny>> {
    brainwave_bands_impl(py)
}

#[pyfunction]
fn py_classify_frequency(hz: f64) -> Option<String> {
    classify_frequency_impl(hz)
}

// ─── EVS (Entrainment Verification Score) ───────────────────────────

#[pyclass(name = "RustEVSScorer")]
struct PyEVSScorer {
    inner: EVSScorer,
}

#[pymethods]
impl PyEVSScorer {
    #[new]
    #[pyo3(signature = (sample_rate=256.0, window_seconds=5.0, update_interval_ms=500, min_samples_for_score=3, artifact_threshold_uv=150.0))]
    fn new(
        sample_rate: f64,
        window_seconds: f64,
        update_interval_ms: u32,
        min_samples_for_score: usize,
        artifact_threshold_uv: f64,
    ) -> Self {
        Self {
            inner: EVSScorer::new(EVSConfig {
                sample_rate,
                window_seconds,
                update_interval_ms,
                min_samples_for_score,
                artifact_threshold_uv,
            }),
        }
    }

    fn set_target(&mut self, hz: f64) {
        self.inner.set_target(hz);
    }

    #[getter]
    fn target_hz(&self) -> Option<f64> {
        self.inner.target_hz()
    }

    fn start_baseline(&mut self) {
        self.inner.start_baseline();
    }

    fn add_baseline_sample(&mut self, voltage: f64) {
        self.inner.add_baseline_sample(voltage);
    }

    fn finalize_baseline(&mut self, py: Python<'_>) -> PyResult<Option<Py<PyAny>>> {
        match self.inner.finalize_baseline() {
            None => Ok(None),
            Some(bp) => {
                let dict = PyDict::new(py);
                dict.set_item("delta", bp.delta)?;
                dict.set_item("theta", bp.theta)?;
                dict.set_item("alpha", bp.alpha)?;
                dict.set_item("beta", bp.beta)?;
                dict.set_item("gamma", bp.gamma)?;
                dict.set_item("total", bp.total())?;
                Ok(Some(dict.into()))
            }
        }
    }

    #[getter]
    fn has_baseline(&self) -> bool {
        self.inner.has_baseline()
    }

    fn add_sample(&mut self, voltage: f64, py: Python<'_>) -> PyResult<Option<Py<PyAny>>> {
        match self.inner.add_sample(voltage) {
            None => Ok(None),
            Some(snap) => Ok(Some(evs_snapshot_to_dict(py, &snap)?)),
        }
    }

    fn add_samples(&mut self, voltages: Vec<f64>, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let snaps = self.inner.add_samples(&voltages);
        let list = pyo3::types::PyList::empty(py);
        for snap in &snaps {
            list.append(evs_snapshot_to_dict(py, snap)?)?;
        }
        Ok(list.into())
    }

    fn latest_snapshot(&self, py: Python<'_>) -> PyResult<Option<Py<PyAny>>> {
        match self.inner.latest_snapshot() {
            None => Ok(None),
            Some(snap) => Ok(Some(evs_snapshot_to_dict(py, snap)?)),
        }
    }

    fn history(&self, py: Python<'_>, n: usize) -> PyResult<Py<PyAny>> {
        let list = pyo3::types::PyList::empty(py);
        for snap in self.inner.history(n) {
            list.append(evs_snapshot_to_dict(py, snap)?)?;
        }
        Ok(list.into())
    }

    #[getter]
    fn snapshot_count(&self) -> usize {
        self.inner.snapshot_count()
    }

    #[getter]
    fn artifact_count(&self) -> usize {
        self.inner.artifact_count()
    }

    fn session_summary(&self, py: Python<'_>, duration_s: f64) -> PyResult<Py<PyAny>> {
        let s = self.inner.session_summary(duration_s);
        let dict = PyDict::new(py);
        dict.set_item("total_duration_s", s.total_duration_s)?;
        dict.set_item("avg_evs_score", s.avg_evs_score)?;
        dict.set_item("peak_evs_score", s.peak_evs_score)?;
        dict.set_item("time_verified_pct", s.time_verified_pct)?;
        dict.set_item("avg_confidence", s.avg_confidence)?;
        dict.set_item("total_snapshots", s.total_snapshots)?;
        dict.set_item("verified_snapshots", s.verified_snapshots)?;
        dict.set_item("artifact_count", s.artifact_count)?;
        dict.set_item("verification_grade", s.verification_grade.to_string())?;
        Ok(dict.into())
    }

    fn reset(&mut self) {
        self.inner.reset();
    }
}

fn evs_snapshot_to_dict(py: Python<'_>, snap: &fluctara_evs::EVSSnapshot) -> PyResult<Py<PyAny>> {
    let dict = PyDict::new(py);
    dict.set_item("target_hz", snap.target_hz)?;
    dict.set_item("target_band", &snap.target_band)?;
    dict.set_item("target_band_power", snap.target_band_power)?;
    dict.set_item("baseline_band_power", snap.baseline_band_power)?;
    dict.set_item("relative_increase", snap.relative_increase)?;
    dict.set_item("spectral_peak_hz", snap.spectral_peak_hz)?;
    dict.set_item("peak_alignment", snap.peak_alignment)?;
    dict.set_item("band_dominance", snap.band_dominance)?;
    dict.set_item("temporal_consistency", snap.temporal_consistency)?;
    dict.set_item("evs_score", snap.evs_score)?;
    dict.set_item("confidence", snap.confidence)?;
    dict.set_item("is_verified", snap.is_verified)?;
    dict.set_item("signal_quality", snap.signal_quality)?;
    let bp = PyDict::new(py);
    bp.set_item("delta", snap.band_powers_relative.delta)?;
    bp.set_item("theta", snap.band_powers_relative.theta)?;
    bp.set_item("alpha", snap.band_powers_relative.alpha)?;
    bp.set_item("beta", snap.band_powers_relative.beta)?;
    bp.set_item("gamma", snap.band_powers_relative.gamma)?;
    dict.set_item("band_powers", bp)?;
    Ok(dict.into())
}

// ─── Protocol Computation (PLL, frequency tracking) ─────────────────

use fluctara_analytics::{
    FederatedAggregator, ProtocolWeights, correlation as rust_corr, distributions as rust_dist,
    dp as rust_dp, fusion as rust_fusion,
};
use fluctara_protocols::{breath, iaf, pac, pll};
use fluctara_signal::voice_analysis as rust_voice;

#[pyclass(name = "RustPhaseLockLoop")]
struct PyPhaseLockLoop {
    inner: pll::PhaseLockLoop,
}

#[pymethods]
impl PyPhaseLockLoop {
    #[new]
    #[pyo3(signature = (kp=0.3, ki=0.05, bandwidth=1.0))]
    fn new(kp: f64, ki: f64, bandwidth: f64) -> Self {
        Self {
            inner: pll::PhaseLockLoop::new(kp, ki, bandwidth),
        }
    }

    fn update(&mut self, target_phase: f64, actual_phase: f64, dt: f64) -> f64 {
        self.inner.update(target_phase, actual_phase, dt)
    }

    fn reset(&mut self) {
        self.inner.reset();
    }

    #[getter]
    fn integral(&self) -> f64 {
        self.inner.integral()
    }
}

#[pyclass(name = "RustFrequencyTracker")]
struct PyFrequencyTracker {
    inner: pll::FrequencyTracker,
}

#[pymethods]
impl PyFrequencyTracker {
    #[new]
    #[pyo3(signature = (window=20))]
    fn new(window: usize) -> Self {
        Self {
            inner: pll::FrequencyTracker::new(window),
        }
    }

    fn add(&mut self, phase: f64, timestamp: f64) {
        self.inner.add(phase, timestamp);
    }

    fn estimate(&self) -> Option<f64> {
        self.inner.estimate()
    }

    fn clear(&mut self) {
        self.inner.clear();
    }

    #[getter]
    fn len(&self) -> usize {
        self.inner.len()
    }
}

/// Compute HRV coherence (RMSSD, SDNN, coherence ratio) from RR intervals.
#[pyfunction]
fn py_compute_hrv_coherence(rr_intervals_ms: Vec<f64>) -> Option<(f64, f64, f64)> {
    breath::compute_hrv_coherence(&rr_intervals_ms).map(|r| (r.rmssd, r.sdnn, r.coherence))
}

/// Pearson correlation coefficient between two float lists.
#[pyfunction]
fn py_pearson_r(x: Vec<f64>, y: Vec<f64>) -> f64 {
    rust_corr::pearson_r(&x, &y)
}

/// Regularised incomplete beta `I_x(a, b)`.
#[pyfunction]
fn py_reg_inc_beta(a: f64, b: f64, x: f64) -> f64 {
    rust_dist::reg_inc_beta(a, b, x)
}

/// Two-tailed p-value `P(|T| >= |t|)` of a Student-t statistic with `df` df.
#[pyfunction]
fn py_student_t_two_tailed_p(t: f64, df: f64) -> f64 {
    rust_dist::student_t_two_tailed_p(t, df)
}

/// Upper-tail (survival) probability `P(T > t)` of a Student-t statistic.
#[pyfunction]
fn py_student_t_sf(t: f64, df: f64) -> f64 {
    rust_dist::student_t_sf(t, df)
}

/// Upper-tail (survival) probability `P(X > f)` of an F statistic.
#[pyfunction]
fn py_f_sf(f: f64, d1: f64, d2: f64) -> f64 {
    rust_dist::f_sf(f, d1, d2)
}

/// Standard-normal cumulative distribution function `Φ(z)`.
#[pyfunction]
fn py_normal_cdf(z: f64) -> f64 {
    rust_dist::normal_cdf(z)
}

/// Standard-normal quantile (inverse CDF) `Φ⁻¹(p)`.
#[pyfunction]
fn py_normal_ppf(p: f64) -> f64 {
    rust_dist::normal_ppf(p)
}

/// Minimal Gaussian σ for an (ε, δ)-DP release (Balle & Wang 2018).
#[pyfunction]
fn py_analytic_gaussian_sigma(epsilon: f64, delta: f64, sensitivity: f64) -> PyResult<f64> {
    rust_dp::analytic_gaussian_sigma(epsilon, delta, sensitivity).ok_or_else(|| {
        PyValueError::new_err("analytic_gaussian_sigma: epsilon/delta/sensitivity out of domain")
    })
}

/// Project a vector onto the L1 ball of radius `bound`.
#[pyfunction]
fn py_clip_l1(values: Vec<f64>, bound: f64) -> Vec<f64> {
    rust_dp::clip_l1(&values, bound)
}

/// Project a vector onto the L2 ball of radius `bound`.
#[pyfunction]
fn py_clip_l2(values: Vec<f64>, bound: f64) -> Vec<f64> {
    rust_dp::clip_l2(&values, bound)
}

/// Ordinary least-squares slope of a sequence (x = 0..n-1).
#[pyfunction]
fn py_linear_slope(values: Vec<f64>) -> f64 {
    let n = values.len();
    if n < 2 {
        return 0.0;
    }
    let nf = n as f64;
    let sx: f64 = (0..n).map(|i| i as f64).sum();
    let sy: f64 = values.iter().sum();
    let sxy: f64 = values.iter().enumerate().map(|(i, v)| i as f64 * v).sum();
    let sxx: f64 = (0..n).map(|i| (i * i) as f64).sum();
    let denom = nf * sxx - sx * sx;
    if denom.abs() < 1e-10 {
        0.0
    } else {
        (nf * sxy - sx * sy) / denom
    }
}

/// Dose-response model: E(t) = E_max × (1 - e^{-D/ED50}) × e^{-λ·h}
/// Returns (peak_effect, current_effect, half_life_h).
#[pyfunction]
fn py_dose_effect(
    cumulative_dose: f64,
    e_max: f64,
    ed50: f64,
    decay_rate: f64,
    hours_since_last: f64,
) -> (f64, f64, f64) {
    let raw = e_max * (1.0 - (-cumulative_dose / ed50).exp());
    let decayed = raw * (-decay_rate * hours_since_last).exp();
    let half_life = if decay_rate > 0.0 {
        (2.0_f64).ln() / decay_rate
    } else {
        999.0
    };
    (
        (raw * 100.0).round() / 100.0,
        ((decayed.max(0.0)) * 100.0).round() / 100.0,
        (half_life * 10.0).round() / 10.0,
    )
}

/// Effectiveness scoring: 6-metric weighted composite → 0–100.
/// metrics: [hrv_imp, stress_red, coh_inc, entr_qual, relax_depth, engagement]
/// weights: [w1..w6] (must sum to 1.0)
#[pyfunction]
fn py_score_effectiveness(metrics: Vec<f64>, weights: Vec<f64>) -> f64 {
    let total: f64 = metrics.iter().zip(weights.iter()).map(|(m, w)| m * w).sum();
    (total.clamp(0.0, 100.0) * 10.0).round() / 10.0
}

/// HRV improvement sub-metric: baseline-relative change → 0–100.
#[pyfunction]
fn py_hrv_improvement(baseline_rmssd: f64, session_rmssd: f64) -> f64 {
    if baseline_rmssd <= 0.0 {
        return 50.0;
    }
    let change = (session_rmssd - baseline_rmssd) / baseline_rmssd;
    (50.0 + change * 250.0).clamp(0.0, 100.0)
}

/// Stress reduction sub-metric: baseline-relative decrease → 0–100.
#[pyfunction]
fn py_stress_reduction(baseline_stress: f64, session_stress: f64) -> f64 {
    if baseline_stress <= 0.0 {
        return 50.0;
    }
    let change = (baseline_stress - session_stress) / baseline_stress;
    (50.0 + change * 167.0).clamp(0.0, 100.0)
}

/// Neural efficiency: EVS / (power × duration/60) × 10, clamped 0–100.
#[pyfunction]
fn py_neural_efficiency(evs_score: f64, audio_power_rms: f64, duration_s: f64) -> f64 {
    let denominator = audio_power_rms * (duration_s / 60.0);
    if denominator < 1e-10 {
        return 0.0;
    }
    (evs_score / denominator * 10.0).min(100.0)
}

// ── Intelligence kernels ──────────────────────────────────────────

/// Linear prediction: intercept + Σ(weight_i × feature_i), clamped 0–100.
#[pyfunction]
fn py_predict_linear(features: Vec<f64>, weights: Vec<f64>, intercept: f64) -> f64 {
    let raw: f64 = intercept
        + features
            .iter()
            .zip(weights.iter())
            .map(|(f, w)| f * w)
            .sum::<f64>();
    raw.clamp(0.0, 100.0)
}

/// Online gradient descent: weight_i += alpha × error × feature_i.
/// Returns updated weights.
#[pyfunction]
fn py_gradient_update(weights: Vec<f64>, features: Vec<f64>, error: f64, alpha: f64) -> Vec<f64> {
    weights
        .iter()
        .zip(features.iter())
        .map(|(w, f)| w + alpha * error * f)
        .collect()
}

/// Upper Confidence Bound: mean + exploration × √(variance + eps).
#[pyfunction]
#[pyo3(signature = (mean, exploration, variance, eps=0.01))]
fn py_ucb_score(mean: f64, exploration: f64, variance: f64, eps: f64) -> f64 {
    mean + exploration * (variance + eps).sqrt()
}

/// Inverse-distance weighted prediction from observations.
/// observations: [(params_distance, score)] → (predicted_mean, predicted_var).
#[pyfunction]
fn py_inv_distance_predict(observations: Vec<(f64, f64)>) -> (f64, f64) {
    if observations.is_empty() {
        return (50.0, 25.0);
    }
    let weights: Vec<f64> = observations.iter().map(|(d, _)| 1.0 / (d + 0.1)).collect();
    let w_sum: f64 = weights.iter().sum();
    if w_sum < 1e-10 {
        return (50.0, 25.0);
    }
    let mean: f64 = observations
        .iter()
        .zip(weights.iter())
        .map(|((_, s), w)| w * s)
        .sum::<f64>()
        / w_sum;
    let var: f64 = observations
        .iter()
        .zip(weights.iter())
        .map(|((_, s), w)| w * (s - mean).powi(2))
        .sum::<f64>()
        / w_sum;
    (mean, var)
}

/// Q-learning update: Q += α × (reward + γ × max_next_Q - Q).
#[pyfunction]
fn py_q_update(q_val: f64, reward: f64, max_next_q: f64, alpha: f64, gamma: f64) -> f64 {
    q_val + alpha * (reward + gamma * max_next_q - q_val)
}

/// UCB1 selection: argmax of avg + √(2·ln(total)/count).
/// arms: [(avg_reward, count)] → index of best arm.
#[pyfunction]
fn py_ucb1_select(arms: Vec<(f64, u64)>, total: u64) -> usize {
    if arms.is_empty() {
        return 0;
    }
    let ln_total = (total.max(1) as f64).ln();
    arms.iter()
        .enumerate()
        .map(|(i, (avg, count))| {
            if *count == 0 {
                (i, f64::INFINITY)
            } else {
                (i, avg + (2.0 * ln_total / *count as f64).sqrt())
            }
        })
        .max_by(|a, b| a.1.partial_cmp(&b.1).unwrap_or(std::cmp::Ordering::Equal))
        .map(|(i, _)| i)
        .unwrap_or(0)
}

/// Euclidean distance with range normalisation.
/// params_a, params_b: flat Vec; spans: range for each dimension.
#[pyfunction]
fn py_normalised_distance(params_a: Vec<f64>, params_b: Vec<f64>, spans: Vec<f64>) -> f64 {
    params_a
        .iter()
        .zip(params_b.iter())
        .zip(spans.iter())
        .map(|((a, b), s)| {
            let s = if *s < 1e-10 { 1.0 } else { *s };
            ((a - b) / s).powi(2)
        })
        .sum::<f64>()
        .sqrt()
}

/// Trend classification from a series of values.
/// Returns (slope, pct_change) where slope is OLS and pct_change = (last_avg - first_avg)/first_avg × 100.
#[pyfunction]
fn py_trend_metrics(values: Vec<f64>, window: usize) -> (f64, f64) {
    let n = values.len();
    if n < 2 {
        return (0.0, 0.0);
    }
    let w = window.min(n);
    let start_avg: f64 = values[..w].iter().sum::<f64>() / w as f64;
    let end_avg: f64 = values[n - w..].iter().sum::<f64>() / w as f64;
    let pct = if start_avg.abs() > 1e-10 {
        (end_avg - start_avg) / start_avg * 100.0
    } else {
        0.0
    };
    // OLS slope
    let nf = n as f64;
    let sx: f64 = (0..n).map(|i| i as f64).sum();
    let sy: f64 = values.iter().sum();
    let sxy: f64 = values.iter().enumerate().map(|(i, v)| i as f64 * v).sum();
    let sxx: f64 = (0..n).map(|i| (i * i) as f64).sum();
    let denom = nf * sxx - sx * sx;
    let slope = if denom.abs() > 1e-10 {
        (nf * sxy - sx * sy) / denom
    } else {
        0.0
    };
    (slope, pct)
}

// ── Input validation + regex ─────────────────────────────────────

/// Check text for XSS/SQL injection patterns.
/// Returns None if clean, Some(reason) if suspicious.
#[pyfunction]
fn py_contains_suspicious(text: &str) -> Option<String> {
    use regex::RegexBuilder;
    let script = RegexBuilder::new(r"<\s*script")
        .case_insensitive(true)
        .build()
        .unwrap();
    let event = RegexBuilder::new(r"\bon\w+\s*=")
        .case_insensitive(true)
        .build()
        .unwrap();
    let sql = RegexBuilder::new(
        r"(\b(UNION|SELECT|INSERT|UPDATE|DELETE|DROP|ALTER)\b.*\b(FROM|INTO|TABLE|SET)\b)",
    )
    .case_insensitive(true)
    .build()
    .unwrap();

    if script.is_match(text) {
        return Some("HTML script tags not allowed".to_string());
    }
    if event.is_match(text) {
        return Some("HTML event handlers not allowed".to_string());
    }
    if sql.is_match(text) {
        return Some("Suspicious SQL pattern detected".to_string());
    }
    None
}

/// Compute analytics streak: max consecutive days with sessions.
#[pyfunction]
fn py_compute_streak(timestamps_epoch: Vec<f64>) -> u64 {
    if timestamps_epoch.is_empty() {
        return 0;
    }
    let mut days: Vec<i64> = timestamps_epoch
        .iter()
        .map(|t| (*t / 86400.0) as i64)
        .collect();
    days.sort_unstable();
    days.dedup();

    let mut max_streak: u64 = 1;
    let mut current: u64 = 1;
    for i in 1..days.len() {
        if days[i] == days[i - 1] + 1 {
            current += 1;
            max_streak = max_streak.max(current);
        } else {
            current = 1;
        }
    }
    max_streak
}

/// Match text against a list of regex patterns (case-insensitive).
/// Returns (pattern_index, captured_groups) for the first match, or None.
#[pyfunction]
fn py_voice_match(text: &str, patterns: Vec<String>) -> Option<(usize, Vec<String>)> {
    for (i, pat) in patterns.iter().enumerate() {
        let rx = match regex::RegexBuilder::new(pat).case_insensitive(true).build() {
            Ok(r) => r,
            Err(_) => continue,
        };
        if let Some(caps) = rx.captures(text) {
            let groups: Vec<String> = (1..caps.len())
                .map(|j| {
                    caps.get(j)
                        .map_or(String::new(), |m| m.as_str().to_string())
                })
                .collect();
            return Some((i, groups));
        }
    }
    None
}

/// Lagged cross-correlation. Returns list of (lag, r) tuples.
#[pyfunction]
#[pyo3(signature = (x, y, max_lag=7))]
fn py_lagged_correlation(x: Vec<f64>, y: Vec<f64>, max_lag: i32) -> Vec<(i32, f64)> {
    rust_corr::lagged_correlation(&x, &y, max_lag)
}

/// Fuse weighted sensor readings. Input: list of (value, weight) tuples.
/// Returns (fused_value, confidence, source_count, agreement, outliers_rejected).
#[pyfunction]
#[pyo3(signature = (weighted, outlier_z=2.5))]
fn py_fuse_weighted(weighted: Vec<(f64, f64)>, outlier_z: f64) -> (f64, f64, usize, f64, usize) {
    let r = rust_fusion::fuse_weighted(&weighted, outlier_z);
    (
        r.value,
        r.confidence,
        r.source_count,
        r.agreement,
        r.outliers_rejected,
    )
}

/// Measure phase-amplitude coupling between theta and gamma bands.
/// Returns (modulation_index, preferred_phase, coupling_strength, theta_power, gamma_power).
#[pyfunction]
#[pyo3(signature = (eeg_data, sample_rate=256.0, theta_band=(4.0, 8.0), gamma_band=(30.0, 100.0)))]
fn py_measure_pac(
    eeg_data: Vec<f64>,
    sample_rate: f64,
    theta_band: (f64, f64),
    gamma_band: (f64, f64),
) -> (f64, f64, f64, f64, f64) {
    let result = pac::measure_pac(&eeg_data, sample_rate, theta_band, gamma_band);
    (
        result.modulation_index,
        result.preferred_phase,
        result.coupling_strength,
        result.theta_power,
        result.gamma_power,
    )
}

/// Detect Individual Alpha Frequency from EEG signal.
/// Returns (peak_hz, confidence, detected) or None if signal too short.
#[pyfunction]
fn py_detect_iaf(eeg_data: Vec<f64>, sample_rate: f64) -> (f64, f64, bool) {
    let result = iaf::detect_iaf(&eeg_data, sample_rate);
    (result.peak_hz, result.confidence, result.detected)
}

/// Analyze voice biomarkers from raw audio samples.
/// Returns (pitch_hz_or_none, jitter, shimmer, hnr_db).
#[pyfunction]
#[pyo3(signature = (samples, sample_rate=44100.0))]
fn py_analyze_voice(samples: Vec<f64>, sample_rate: f64) -> (Option<f64>, f64, f64, f64) {
    let bio = rust_voice::analyze_voice(&samples, sample_rate);
    (
        bio.pitch_hz,
        bio.jitter_relative,
        bio.shimmer_relative,
        bio.hnr_db,
    )
}

// ─── Wave 2+3 signal functions ─────────────────────────────────────

/// Permutation entropy (Bandt & Pompe 2002) — ordinal pattern complexity.
#[pyfunction]
#[pyo3(signature = (signal, order = 3, delay = 1))]
fn py_permutation_entropy(signal: Vec<f64>, order: usize, delay: usize) -> f64 {
    fluctara_signal::permutation_entropy(&signal, order, delay)
}

/// Phase-locking value — stimulus-brain synchronisation (0–1).
#[pyfunction]
fn py_phase_locking_value(eeg_phase: Vec<f64>, stimulus_phase: Vec<f64>) -> f64 {
    fluctara_signal::phase_locking_value(&eeg_phase, &stimulus_phase)
}

/// Heart-brain coherence — HRV×EEG alpha coupling (Park et al. 2014).
#[pyfunction]
fn py_heart_brain_coherence(rr_intervals: Vec<f64>, eeg_alpha_power: Vec<f64>) -> f64 {
    fluctara_signal::heart_brain_coherence(&rr_intervals, &eeg_alpha_power)
}

/// Classify EEG artifact type: Clean, Blink, Muscle, or Movement.
#[pyfunction]
#[pyo3(signature = (signal, sample_rate = 256.0))]
fn py_classify_artifact(signal: Vec<f64>, sample_rate: f64) -> String {
    format!(
        "{:?}",
        fluctara_signal::classify_artifact(&signal, sample_rate)
    )
}

/// Welch's averaged periodogram — returns (frequencies, power_density).
#[pyfunction]
#[pyo3(signature = (signal, sample_rate, segment_len = 256, overlap = 0.5))]
fn py_welch_psd(
    signal: Vec<f64>,
    sample_rate: f64,
    segment_len: usize,
    overlap: f64,
) -> (Vec<f64>, Vec<f64>) {
    fluctara_signal::welch_psd(&signal, sample_rate, segment_len, overlap)
}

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

    fn step<'py>(
        &mut self,
        py: Python<'py>,
        dt: f64,
        biometric_coherence: f64,
    ) -> PyResult<Bound<'py, PyDict>> {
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

// ─── Cymatics (already in Rust, add PyO3) ──────────────────────────

#[pyfunction]
fn py_chladni_pattern(resolution: usize, n: u32, m: u32, frequency: f64) -> Vec<f64> {
    fluctara_audio::cymatics::chladni_pattern(resolution, n, m, frequency)
}

#[pyfunction]
fn py_faraday_pattern(resolution: usize, frequency: f64, damping: f64) -> Vec<f64> {
    fluctara_audio::cymatics::faraday_pattern(resolution, frequency, damping)
}

#[pyfunction]
fn py_lissajous_pattern(freq_x: f64, freq_y: f64, phase: f64, n_points: usize) -> Vec<(f64, f64)> {
    fluctara_audio::cymatics::lissajous_pattern(0, freq_x, freq_y, phase, n_points)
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
    soundscape_type: &str,
    sample_rate: u32,
    duration_s: f64,
    intensity: f64,
    seed: u64,
) -> (Vec<f64>, f64) {
    let st = fluctara_audio::SoundscapeType::parse(soundscape_type);
    let (samples_f32, peak_f32) =
        fluctara_audio::generate_soundscape(st, sample_rate, duration_s, intensity, seed);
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

#[pyfunction]
#[pyo3(signature = (data, sample_rate, min_freq = 0.001, max_freq = 1.0))]
fn py_detect_cycles(
    data: Vec<f64>,
    sample_rate: f64,
    min_freq: f64,
    max_freq: f64,
) -> Vec<(f64, f64, f64, f64)> {
    fluctara_analytics::temporal::detect_cycles(&data, sample_rate, min_freq, max_freq)
}

#[pyfunction]
fn py_detect_trend(data: Vec<f64>) -> (f64, f64, i32) {
    fluctara_analytics::temporal::detect_trend(&data)
}

#[pyfunction]
#[pyo3(signature = (a, b, max_lag = 100))]
fn py_cross_correlate(a: Vec<f64>, b: Vec<f64>, max_lag: usize) -> (f64, i32) {
    fluctara_analytics::temporal::cross_correlate(&a, &b, max_lag)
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
    #[pyo3(signature = (num_oscillators, bit_len = 1024, dt = 0.01))]
    fn new(num_oscillators: usize, bit_len: usize, dt: f64) -> Self {
        Self {
            inner: StochasticSCPN::new(num_oscillators, bit_len, dt),
        }
    }

    fn step(&mut self) {
        self.inner.step();
    }

    #[getter]
    fn phases(&self) -> Vec<f64> {
        self.inner.phases.clone()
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
        system_prompt: &str,
        user_message: &str,
        biometric_context: &str,
    ) -> String {
        self.inner
            .generate_response(system_prompt, user_message, biometric_context)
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
fn py_audio_fingerprint(samples: Vec<f64>, sample_rate_hz: u32) -> PyResult<String> {
    audio_fingerprint(&samples, sample_rate_hz).map_err(PyValueError::new_err)
}

/// Compare two version-one decoded-PCM fingerprints.
#[pyfunction]
fn py_fingerprint_similarity(left: &str, right: &str) -> PyResult<f64> {
    fingerprint_similarity(left, right).map_err(PyValueError::new_err)
}

// ─── Module Registration ────────────────────────────────────────────

/// Fluctara Engine — Rust-accelerated core for Director-Class AI and audio synthesis.
#[pymodule]
fn fluctara_engine(m: &Bound<'_, PyModule>) -> PyResult<()> {
    // Core safety gate
    m.add_class::<PyFluctaraConfig>()?;
    m.add_class::<PyCoherenceScore>()?;
    m.add_class::<PyStreamSession>()?;
    m.add_class::<PySafetyKernel>()?;
    m.add_class::<PyStreamingKernel>()?;
    m.add_class::<PyCoherenceScorer>()?;
    // Physics engine
    m.add_class::<PyUPDEStepper>()?;
    m.add_class::<PySECFunctional>()?;
    m.add_class::<PyL16Controller>()?;
    // Consciousness gate
    m.add_class::<PyTCBOObserver>()?;
    m.add_class::<PyTCBOController>()?;
    m.add_class::<PyPGBOEngine>()?;
    // SSGF geometry engine
    m.add_class::<PySSGFEngine>()?;
    // Audio synthesis engine
    m.add_class::<PyBinauralGenerator>()?;
    m.add_class::<PyIsochronicGenerator>()?;
    m.add_class::<PyNoiseGenerator>()?;
    m.add_class::<PySpatialProcessor>()?;
    m.add_class::<PyMultiCarrierMixer>()?;
    m.add_class::<PyChaosEngine>()?;
    m.add_class::<PyGenerativeEngine>()?;
    m.add_class::<PySomaticEngine>()?;
    m.add_function(wrap_pyfunction!(py_analyze_audio_quality, m)?)?;
    m.add_function(wrap_pyfunction!(py_observe_codec_survival, m)?)?;
    m.add_function(wrap_pyfunction!(py_plan_audio_mastering, m)?)?;
    m.add_function(wrap_pyfunction!(py_audio_fingerprint, m)?)?;
    m.add_function(wrap_pyfunction!(py_fingerprint_similarity, m)?)?;
    // Signal processing
    m.add_class::<PyHRVAnalyzer>()?;
    m.add_class::<PyEEGProcessor>()?;
    m.add_class::<PyBiquadFilter>()?;
    m.add_class::<PyCoherenceAnalyzerSignal>()?;
    // Closed-loop feedback
    m.add_class::<PyPidController>()?;
    m.add_class::<PySessionStateMachine>()?;
    m.add_class::<PyAdaptationRuleEvaluator>()?;
    // Entrainment protocol engine
    m.add_class::<PyProtocolRunner>()?;
    m.add_function(wrap_pyfunction!(py_list_protocols, m)?)?;
    m.add_function(wrap_pyfunction!(py_brainwave_bands, m)?)?;
    m.add_function(wrap_pyfunction!(py_classify_frequency, m)?)?;
    // EVS engine
    m.add_class::<PyEVSScorer>()?;
    // Protocol computation
    m.add_class::<PyPhaseLockLoop>()?;
    m.add_class::<PyFrequencyTracker>()?;
    m.add_function(wrap_pyfunction!(py_compute_hrv_coherence, m)?)?;
    m.add_function(wrap_pyfunction!(py_detect_iaf, m)?)?;
    m.add_function(wrap_pyfunction!(py_measure_pac, m)?)?;
    // Analytics
    m.add_function(wrap_pyfunction!(py_pearson_r, m)?)?;
    m.add_function(wrap_pyfunction!(py_reg_inc_beta, m)?)?;
    m.add_function(wrap_pyfunction!(py_student_t_two_tailed_p, m)?)?;
    m.add_function(wrap_pyfunction!(py_student_t_sf, m)?)?;
    m.add_function(wrap_pyfunction!(py_f_sf, m)?)?;
    m.add_function(wrap_pyfunction!(py_normal_cdf, m)?)?;
    m.add_function(wrap_pyfunction!(py_normal_ppf, m)?)?;
    m.add_function(wrap_pyfunction!(py_analytic_gaussian_sigma, m)?)?;
    m.add_function(wrap_pyfunction!(py_clip_l1, m)?)?;
    m.add_function(wrap_pyfunction!(py_clip_l2, m)?)?;
    m.add_function(wrap_pyfunction!(py_linear_slope, m)?)?;
    m.add_function(wrap_pyfunction!(py_dose_effect, m)?)?;
    m.add_function(wrap_pyfunction!(py_score_effectiveness, m)?)?;
    m.add_function(wrap_pyfunction!(py_hrv_improvement, m)?)?;
    m.add_function(wrap_pyfunction!(py_stress_reduction, m)?)?;
    m.add_function(wrap_pyfunction!(py_neural_efficiency, m)?)?;
    m.add_function(wrap_pyfunction!(py_predict_linear, m)?)?;
    m.add_function(wrap_pyfunction!(py_gradient_update, m)?)?;
    m.add_function(wrap_pyfunction!(py_ucb_score, m)?)?;
    m.add_function(wrap_pyfunction!(py_inv_distance_predict, m)?)?;
    m.add_function(wrap_pyfunction!(py_q_update, m)?)?;
    m.add_function(wrap_pyfunction!(py_ucb1_select, m)?)?;
    m.add_function(wrap_pyfunction!(py_normalised_distance, m)?)?;
    m.add_function(wrap_pyfunction!(py_trend_metrics, m)?)?;
    m.add_function(wrap_pyfunction!(py_contains_suspicious, m)?)?;
    m.add_function(wrap_pyfunction!(py_compute_streak, m)?)?;
    m.add_function(wrap_pyfunction!(py_voice_match, m)?)?;
    m.add_function(wrap_pyfunction!(py_lagged_correlation, m)?)?;
    m.add_function(wrap_pyfunction!(py_fuse_weighted, m)?)?;
    // Voice analysis
    m.add_function(wrap_pyfunction!(py_analyze_voice, m)?)?;
    // Wave 2+3: advanced signal metrics
    m.add_function(wrap_pyfunction!(py_permutation_entropy, m)?)?;
    m.add_function(wrap_pyfunction!(py_phase_locking_value, m)?)?;
    m.add_function(wrap_pyfunction!(py_heart_brain_coherence, m)?)?;
    m.add_function(wrap_pyfunction!(py_classify_artifact, m)?)?;
    m.add_function(wrap_pyfunction!(py_welch_psd, m)?)?;
    // Healing Kuramoto (Lazarus Protocol)
    m.add_class::<PyHealingKuramoto>()?;
    m.add_class::<PyFederatedAggregator>()?;
    m.add_class::<PyProtocolWeights>()?;
    m.add_class::<PyStochasticSCPN>()?;
    m.add_class::<PyArcaneSapienceEngine>()?;
    // Cymatics
    m.add_function(wrap_pyfunction!(py_chladni_pattern, m)?)?;
    m.add_function(wrap_pyfunction!(py_faraday_pattern, m)?)?;
    m.add_function(wrap_pyfunction!(py_lissajous_pattern, m)?)?;
    // Vibrana sacred geometry
    m.add_function(wrap_pyfunction!(py_visual_sync, m)?)?;
    m.add_function(wrap_pyfunction!(py_thirteen_fold, m)?)?;
    m.add_function(wrap_pyfunction!(py_flower_of_life, m)?)?;
    m.add_function(wrap_pyfunction!(py_torus, m)?)?;
    m.add_function(wrap_pyfunction!(py_metatron_cube, m)?)?;
    // Soundscape generation
    m.add_function(wrap_pyfunction!(py_generate_soundscape, m)?)?;
    m.add_function(wrap_pyfunction!(py_mix_environmental_soundscape, m)?)?;
    m.add_function(wrap_pyfunction!(py_verify_environmental_mix_receipt, m)?)?;
    m.add_function(wrap_pyfunction!(py_build_procedural_soundscape_asset, m)?)?;
    sonification::register(m)?;
    // Temporal intelligence
    m.add_function(wrap_pyfunction!(py_detect_cycles, m)?)?;
    m.add_function(wrap_pyfunction!(py_detect_trend, m)?)?;
    m.add_function(wrap_pyfunction!(py_cross_correlate, m)?)?;
    // Astrology ephemeris
    m.add_function(wrap_pyfunction!(py_planet_longitude, m)?)?;
    m.add_function(wrap_pyfunction!(py_all_positions, m)?)?;
    m.add_function(wrap_pyfunction!(py_compute_aspects, m)?)?;
    m.add_function(wrap_pyfunction!(py_ascendant, m)?)?;
    m.add_function(wrap_pyfunction!(py_julian_day, m)?)?;
    m.add_function(wrap_pyfunction!(py_equatorial_to_ecliptic, m)?)?;
    m.add_function(wrap_pyfunction!(py_equatorial_to_galactic, m)?)?;
    // CGP orbital mechanics
    m.add_function(wrap_pyfunction!(py_cgp_ecliptic_longitude, m)?)?;
    m.add_function(wrap_pyfunction!(py_cgp_angular_separation, m)?)?;
    m.add_function(wrap_pyfunction!(py_planetary_frequency_hz, m)?)?;
    // Washout decay
    m.add_function(wrap_pyfunction!(py_estimate_half_life, m)?)?;
    // Session scoring & biometric compatibility
    m.add_function(wrap_pyfunction!(py_score_session_record, m)?)?;
    m.add_function(wrap_pyfunction!(py_biometric_goal_bonus, m)?)?;
    m.add_function(wrap_pyfunction!(py_weighted_effectiveness_mean, m)?)?;
    // Wellness analytics
    m.add_function(wrap_pyfunction!(py_ewma, m)?)?;
    m.add_function(wrap_pyfunction!(py_sma, m)?)?;
    m.add_function(wrap_pyfunction!(py_risk_score, m)?)?;
    m.add_function(wrap_pyfunction!(py_risk_level, m)?)?;
    m.add_function(wrap_pyfunction!(py_linear_predict, m)?)?;
    m.add_function(wrap_pyfunction!(py_std_dev, m)?)?;
    // Compat module helpers
    m.add_function(wrap_pyfunction!(py_synthetic_eeg_signal, m)?)?;
    m.add_function(wrap_pyfunction!(py_breath_cycle_phase, m)?)?;
    Ok(())
}
