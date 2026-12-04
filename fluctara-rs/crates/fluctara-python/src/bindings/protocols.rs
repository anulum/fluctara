// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — PyO3 Protocol and Statistics Bindings

//! Protocol execution, EVS, frequency tracking, and statistical bindings.

use super::super::*;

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
    ) -> PyResult<Self> {
        let inner = EVSScorer::try_new(EVSConfig {
            sample_rate,
            window_seconds,
            update_interval_ms,
            min_samples_for_score,
            artifact_threshold_uv,
        })
        .map_err(PyValueError::new_err)?;
        Ok(Self { inner })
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
                dict.set_item("smr", bp.smr)?;
                dict.set_item("total", bp.total())?;
                Ok(Some(dict.into()))
            }
        }
    }

    fn last_baseline_report(&self, py: Python<'_>) -> PyResult<Option<Py<PyAny>>> {
        match self.inner.last_baseline_report() {
            None => Ok(None),
            Some(report) => {
                let dict = PyDict::new(py);
                dict.set_item("evaluated_windows", report.evaluated_windows)?;
                dict.set_item("accepted_windows", report.accepted_windows)?;
                dict.set_item("rejected_windows", report.rejected_windows)?;
                dict.set_item("accepted", report.accepted)?;
                dict.set_item("refusal_reason", report.refusal_reason.as_deref())?;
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
        let snaps = py.detach(|| self.inner.add_samples(&voltages));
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
    bp.set_item("smr", snap.band_powers_relative.smr)?;
    dict.set_item("band_powers", bp)?;
    Ok(dict.into())
}

// ─── Protocol Computation (PLL, frequency tracking) ─────────────────

use fluctara_analytics::{correlation as rust_corr, distributions as rust_dist, dp as rust_dp};
use fluctara_protocols::{breath, pll};

#[pyclass(name = "RustPhaseLockLoop")]
struct PyPhaseLockLoop {
    inner: pll::PhaseLockLoop,
}

#[pymethods]
impl PyPhaseLockLoop {
    #[new]
    #[pyo3(signature = (kp=0.3, ki=0.05, bandwidth=1.0))]
    fn new(kp: f64, ki: f64, bandwidth: f64) -> PyResult<Self> {
        let inner =
            pll::PhaseLockLoop::try_new(kp, ki, bandwidth).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    fn update(&mut self, target_phase: f64, actual_phase: f64, dt: f64) -> PyResult<f64> {
        self.inner
            .try_update(target_phase, actual_phase, dt)
            .map_err(PyValueError::new_err)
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
    fn new(window: usize) -> PyResult<Self> {
        let inner = pll::FrequencyTracker::try_new(window).map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    fn add(&mut self, phase: f64, timestamp: f64) -> PyResult<()> {
        self.inner
            .try_add(phase, timestamp)
            .map_err(PyValueError::new_err)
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

/// Compute RMSSD, SDNN and the spectral HRV coherence ratio from RR intervals.
#[pyfunction]
fn py_compute_hrv_coherence(py: Python<'_>, rr_intervals_ms: Vec<f64>) -> Option<(f64, f64, f64)> {
    py.detach(|| breath::compute_hrv_coherence(&rr_intervals_ms))
        .map(|r| (r.rmssd, r.sdnn, r.coherence))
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

pub(super) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<PyProtocolRunner>()?;
    m.add_function(wrap_pyfunction!(py_list_protocols, m)?)?;
    m.add_function(wrap_pyfunction!(py_brainwave_bands, m)?)?;
    m.add_function(wrap_pyfunction!(py_classify_frequency, m)?)?;
    m.add_class::<PyEVSScorer>()?;
    m.add_class::<PyPhaseLockLoop>()?;
    m.add_class::<PyFrequencyTracker>()?;
    m.add_function(wrap_pyfunction!(py_compute_hrv_coherence, m)?)?;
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
    Ok(())
}
