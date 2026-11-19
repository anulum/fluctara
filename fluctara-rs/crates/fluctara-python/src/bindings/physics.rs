// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — PyO3 Physics and Consciousness Bindings

//! Physics, consciousness, and SSGF engine bindings.

use super::super::*;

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

// ─── RustCompiledKuramoto ────────────────────────────────────────

fn compiled_snapshot_to_pydict(
    py: Python<'_>,
    snap: &CompiledKuramotoSnapshot,
) -> PyResult<Py<PyAny>> {
    let dict = PyDict::new(py);
    dict.set_item("model_name", &snap.model_name)?;
    dict.set_item("model_version", &snap.model_version)?;
    dict.set_item("program_sha256", &snap.program_sha256)?;
    dict.set_item("calibrated", snap.calibrated)?;
    dict.set_item("illustrative", snap.illustrative)?;
    dict.set_item("theta", snap.theta.clone())?;
    dict.set_item("stimulus_phases", snap.stimulus_phases.clone())?;
    dict.set_item("t_s", snap.t_s)?;
    dict.set_item("step_count", snap.step_count)?;
    dict.set_item("r_global", snap.r_global)?;
    dict.set_item("psi_global", snap.psi_global)?;
    dict.set_item("r_target", snap.r_target)?;
    dict.set_item("r_cluster", snap.r_cluster)?;
    dict.set_item("metastability", snap.metastability)?;
    dict.set_item("mean_coupling_k", snap.mean_coupling_k)?;
    dict.set_item("active_observations", snap.active_observations)?;
    dict.set_item(
        "recommended_carrier_omegas",
        snap.recommended_carrier_omegas.clone(),
    )?;
    Ok(dict.into())
}

/// Precompiled conduction-delayed Kuramoto-Sakaguchi-PRC solver bound to Python.
#[pyclass(name = "RustCompiledKuramoto")]
struct PyCompiledKuramoto {
    inner: CompiledKuramotoV1,
}

#[pymethods]
impl PyCompiledKuramoto {
    /// Construct and validate a solver from a canonical `CompiledKuramotoProgramV1` JSON string.
    #[new]
    fn new(program_json: &str) -> PyResult<Self> {
        let inner = CompiledKuramotoV1::from_json(program_json).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    /// Advance the solver by `n_steps` and return a snapshot dictionary.
    #[pyo3(signature = (n_steps = 1))]
    fn step(&mut self, py: Python<'_>, n_steps: usize) -> PyResult<Py<PyAny>> {
        let snap = self.inner.step(n_steps).map_err(PyValueError::new_err)?;
        compiled_snapshot_to_pydict(py, &snap)
    }

    /// Return the current snapshot dictionary without advancing simulation time.
    fn snapshot(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let snap = self.inner.snapshot();
        compiled_snapshot_to_pydict(py, &snap)
    }

    /// Return a copy of the current oscillator phases in radians.
    fn phases(&self) -> Vec<f64> {
        self.inner.phases().to_vec()
    }

    /// Return raw IEEE-754 `u64` bit patterns of the current oscillator phases.
    fn phase_bits(&self) -> Vec<u64> {
        self.inner.phases().iter().map(|v| v.to_bits()).collect()
    }

    /// Replace all oscillator phases atomically and re-seed the conduction-delay ring.
    fn set_phases(&mut self, phases: Vec<f64>) -> PyResult<()> {
        self.inner
            .set_phases(&phases)
            .map_err(PyValueError::new_err)
    }

    /// Update normalised stimulus drive envelopes `u_m` in `[0, 1]`.
    fn set_stimulus_drives(&mut self, drives: Vec<f64>) -> PyResult<()> {
        self.inner
            .set_stimulus_drives(&drives)
            .map_err(PyValueError::new_err)
    }

    /// Attach or update runtime sensor observations `(obs_idx, phase_rad, omega_rad_s, quality, latency_s)`.
    fn set_observations(&mut self, observations: Vec<(usize, f64, f64, f64, f64)>) -> PyResult<()> {
        let parsed: Vec<RuntimeSensorObservation> = observations
            .into_iter()
            .map(
                |(obs_idx, phase_rad, omega_rad_s, quality, latency_s)| RuntimeSensorObservation {
                    obs_idx,
                    phase_rad,
                    omega_rad_s,
                    quality,
                    latency_s,
                },
            )
            .collect();
        self.inner
            .set_observations(&parsed)
            .map_err(PyValueError::new_err)
    }

    /// Detach all runtime sensor observations (`quality = 0.0`).
    fn clear_observations(&mut self) {
        self.inner.clear_observations();
    }

    /// Evaluate single-point zero-delay deterministic drift at `theta` for verification.
    fn zero_delay_drift_at(&mut self, theta: Vec<f64>) -> PyResult<Vec<f64>> {
        self.inner
            .zero_delay_drift_at(&theta)
            .map_err(PyValueError::new_err)
    }

    /// Reset solver state, delay history, metastability buffer, and RNG to `t = 0`.
    fn reset(&mut self) {
        self.inner.reset();
    }
}

pub(super) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<PyUPDEStepper>()?;
    m.add_class::<PySECFunctional>()?;
    m.add_class::<PyL16Controller>()?;
    m.add_class::<PyTCBOObserver>()?;
    m.add_class::<PyTCBOController>()?;
    m.add_class::<PyPGBOEngine>()?;
    m.add_class::<PySSGFEngine>()?;
    m.add_class::<PyCompiledKuramoto>()?;
    Ok(())
}
