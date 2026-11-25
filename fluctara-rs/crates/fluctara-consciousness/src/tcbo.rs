// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — TCBO (Topological Consciousness Boundary Observable)

use serde::{Deserialize, Serialize};

use crate::vietoris_rips::{
    TopologicalSummary, vietoris_rips_persistence, vietoris_rips_summary_budgeted,
};

/// TCBO observer configuration.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TCBOConfig {
    /// Delay-embedding dimension `m` per channel (must be at least 1).
    pub embed_dim: usize,
    /// Delay `τ` between embedded samples, in pushed steps.
    pub tau_delay: usize,
    /// Number of embedded points in the cloud whose persistence is computed.
    pub window_size: usize,
    /// Threshold on `p_h1`: above it the gate is open.
    pub tau_h1: f64,
    /// Steepness of the logistic map from the persistence score to `p_h1`.
    pub beta: f64,
    /// Midpoint of that logistic map: the score at which `p_h1` is 0.5.
    pub s0: f64,
    /// Longest H1 lifetimes at or below this count as no loop (score 0).
    pub persistence_threshold: f64,
    /// Clouds with more points are strided down to at most this many before the persistence
    /// computation (0 disables subsampling).
    pub subsample_max: usize,
    /// Recompute only every n-th [`TCBOObserver::compute`] call unless forced (0 recomputes every call).
    pub compute_every_n: u64,
}

impl Default for TCBOConfig {
    fn default() -> Self {
        Self {
            embed_dim: 3,
            tau_delay: 1,
            window_size: 50,
            tau_h1: 0.72,
            beta: 8.0,
            s0: 0.0,
            persistence_threshold: 0.05,
            // Exact VR reduction envelope: worst-case (loop-dense) clouds cost
            // seconds beyond ~150 points — see vietoris_rips module docs. The
            // former radial-std proxy ignored this field entirely, so no caller
            // could have depended on the old default of 500.
            subsample_max: 100,
            compute_every_n: 1,
        }
    }
}

/// TCBO observer state snapshot.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TCBOState {
    /// The logistic score of the last persistence, in 0–1.
    pub p_h1: f64,
    /// The last persistence score: the longest H1 lifetime above the threshold, otherwise 0.
    pub s_h1: f64,
    /// Whether `p_h1` exceeds `tau_h1` (the model's gate; not a measurement of consciousness).
    pub is_conscious: bool,
    /// The deficit `max(0, tau_h1 − p_h1)`.
    pub h1_error: f64,
    /// The configured gate threshold.
    pub tau_h1: f64,
    /// Number of phase vectors currently buffered.
    pub buffer_size: usize,
}

/// Logistic squashing: p_h1 = 1 / (1 + exp(-beta * (s_h1 - s0))).
pub fn persistence_to_probability(s_h1: f64, s0: f64, beta: f64) -> f64 {
    let arg = (-beta * (s_h1 - s0)).clamp(-500.0, 500.0);
    1.0 / (1.0 + arg.exp())
}

/// Compute s0 so that persistence_to_probability(s_tau, s0, beta) == p.
pub fn s0_for_threshold(s_tau: f64, p: f64, beta: f64) -> f64 {
    let p_clamped = p.clamp(1e-12, 1.0 - 1e-12);
    s_tau - (1.0 / beta) * (p_clamped / (1.0 - p_clamped)).ln()
}

/// Delay-coordinate embedding of a 1-D signal.
///
/// Returns a matrix of shape (T_out, embed_dim) where T_out = T - (m-1)*tau.
#[allow(clippy::needless_range_loop)]
pub fn delay_embed(x: &[f64], embed_dim: usize, tau_delay: usize) -> Vec<Vec<f64>> {
    let t = x.len();
    let offset = (embed_dim - 1) * tau_delay;
    if offset >= t {
        return Vec::new();
    }
    let out_t = t - offset;
    let mut z = vec![vec![0.0; embed_dim]; out_t];
    for k in 0..embed_dim {
        let start = offset - k * tau_delay;
        for i in 0..out_t {
            z[i][k] = x[start + i];
        }
    }
    z
}

/// Delay-embed each channel then concatenate columns.
///
/// Input: rows x n_channels. Output: rows x (n_channels * embed_dim).
pub fn delay_embed_multi(
    data: &[Vec<f64>],
    n_channels: usize,
    embed_dim: usize,
    tau_delay: usize,
) -> Vec<Vec<f64>> {
    if data.is_empty() || n_channels == 0 {
        return Vec::new();
    }

    // Extract each channel as a column
    let mut channels: Vec<Vec<f64>> = Vec::with_capacity(n_channels);
    for ch in 0..n_channels {
        let col: Vec<f64> = data
            .iter()
            .map(|row| if ch < row.len() { row[ch] } else { 0.0 })
            .collect();
        channels.push(col);
    }

    // Delay-embed each channel
    let mut parts: Vec<Vec<Vec<f64>>> = Vec::with_capacity(n_channels);
    for col in &channels {
        let embedded = delay_embed(col, embed_dim, tau_delay);
        if embedded.is_empty() {
            return Vec::new();
        }
        parts.push(embedded);
    }

    // Horizontally concatenate
    let out_t = parts[0].len();
    let total_cols = n_channels * embed_dim;
    let mut result = vec![vec![0.0; total_cols]; out_t];
    for (ch_idx, part) in parts.iter().enumerate() {
        let col_offset = ch_idx * embed_dim;
        for i in 0..out_t {
            for k in 0..embed_dim {
                result[i][col_offset + k] = part[i][k];
            }
        }
    }
    result
}

/// Longest H1 lifetime of the (possibly subsampled) point cloud.
///
/// Real Vietoris–Rips persistent homology (see [`crate::vietoris_rips`]),
/// replacing the former radial-std spread proxy: the score is now the
/// lifetime of the most persistent 1-dimensional hole of the embedded
/// attractor — a loop-shaped limit cycle scores high, a filled noise blob
/// scores near zero, which is what the consciousness gate claims to measure.
/// Clouds larger than `subsample_max` are uniformly strided down first (the
/// exact reduction enumerates O(n³) triangles), finally honouring the config
/// field the proxy ignored.
fn h1_persistence(cloud: &[Vec<f64>], subsample_max: usize) -> f64 {
    if subsample_max > 0 && cloud.len() > subsample_max {
        let stride = cloud.len().div_ceil(subsample_max);
        let sampled: Vec<Vec<f64>> = cloud.iter().step_by(stride).cloned().collect();
        return vietoris_rips_persistence(&sampled).h1_max_lifetime();
    }
    vietoris_rips_persistence(cloud).h1_max_lifetime()
}

/// Map each buffered `n`-channel phase vector onto the unit torus `(cos θ_j, sin θ_j) ∈ R^(2n)`.
///
/// Removing the raw `[0, 2π)` branch cut ensures delay-embedded phase trajectories
/// do not introduce artificial `2π` jumps when oscillators wrap across `0 / 2π`.
fn embed_phases_on_circle(signal: &[Vec<f64>], n_channels: usize) -> Vec<Vec<f64>> {
    signal
        .iter()
        .map(|row| {
            let mut out = Vec::with_capacity(n_channels * 2);
            for ch in 0..n_channels {
                let th = row.get(ch).copied().unwrap_or(0.0);
                out.push(th.cos());
                out.push(th.sin());
            }
            out
        })
        .collect()
}

/// Topological Consciousness Boundary Observable.
///
/// Produces p_h1(t) in [0, 1] from multichannel phase data.
/// Mirrors `TCBOObserver` from `tcbo.py`.
pub struct TCBOObserver {
    n: usize,
    cfg: TCBOConfig,
    buffer: Vec<Vec<f64>>,
    max_buffer: usize,
    /// The logistic score of the last computed persistence, in 0–1 (0 before the first one).
    pub p_h1: f64,
    /// The last persistence score: the longest H1 lifetime above the threshold, otherwise 0.
    pub s_h1: f64,
    /// Whether `p_h1` exceeds `tau_h1` (the model's gate; not a measurement of consciousness).
    pub is_conscious: bool,
    /// The deficit `max(0, tau_h1 − p_h1)`; equals `tau_h1` before the first computation.
    pub h1_error: f64,
    step_count: u64,
}

impl TCBOObserver {
    /// Build an observer for `n`-channel phase vectors with `config`; the buffer keeps
    /// `window_size + (embed_dim − 1)·tau_delay + 10` vectors.
    pub fn new(n: usize, config: TCBOConfig) -> Self {
        let max_buffer = config.window_size + (config.embed_dim - 1) * config.tau_delay + 10;
        let h1_error = config.tau_h1;
        Self {
            n,
            cfg: config,
            buffer: Vec::new(),
            max_buffer,
            p_h1: 0.0,
            s_h1: 0.0,
            is_conscious: false,
            h1_error,
            step_count: 0,
        }
    }

    /// Build an observer for `n` channels with [`TCBOConfig::default`].
    pub fn default_params(n: usize) -> Self {
        Self::new(n, TCBOConfig::default())
    }

    /// Push a new phase vector into the rolling buffer.
    pub fn push(&mut self, theta: &[f64]) {
        self.buffer.push(theta.to_vec());
        if self.buffer.len() > self.max_buffer {
            let start = self.buffer.len() - self.max_buffer;
            self.buffer = self.buffer[start..].to_vec();
        }
    }

    /// Compute p_h1 from the current buffer.
    pub fn compute(&mut self, force: bool) -> f64 {
        self.step_count += 1;
        if !force
            && self.cfg.compute_every_n > 0
            && !self.step_count.is_multiple_of(self.cfg.compute_every_n)
        {
            return self.p_h1;
        }

        let min_needed = (self.cfg.embed_dim - 1) * self.cfg.tau_delay + self.cfg.window_size;
        if self.buffer.len() < min_needed {
            return self.p_h1;
        }

        let start = self.buffer.len() - min_needed;
        let signal = &self.buffer[start..];

        let z = delay_embed_multi(signal, self.n, self.cfg.embed_dim, self.cfg.tau_delay);
        if z.is_empty() {
            return self.p_h1;
        }

        // Take the last window_size rows as the point cloud
        let cloud_start = z.len().saturating_sub(self.cfg.window_size);
        let cloud = &z[cloud_start..];

        // Real Vietoris–Rips H1 persistence of the embedded cloud
        let lifetime = h1_persistence(cloud, self.cfg.subsample_max);

        if lifetime > self.cfg.persistence_threshold {
            self.s_h1 = lifetime;
        } else {
            self.s_h1 = 0.0;
        }

        self.p_h1 = persistence_to_probability(self.s_h1, self.cfg.s0, self.cfg.beta);
        self.is_conscious = self.p_h1 > self.cfg.tau_h1;
        self.h1_error = (self.cfg.tau_h1 - self.p_h1).max(0.0);

        self.p_h1
    }

    /// Push + compute in one call.
    pub fn push_and_compute(&mut self, theta: &[f64], force: bool) -> f64 {
        self.push(theta);
        self.compute(force)
    }

    /// Compute a time-budgeted Vietoris–Rips H0/H1 barcode summary and `phi_e` proxy
    /// from the observer's current phase buffer.
    ///
    /// Once at least `window_size + (embed_dim - 1) * tau_delay` phase vectors have been
    /// pushed, maps each phase channel onto the unit circle `(cos θ_j, sin θ_j)` before
    /// delay-embedding so `2π` phase wraps never create geometric discontinuities
    /// (`"delay_embedding"`). Otherwise evaluates the instantaneous unit-circle phase cloud
    /// `[(cos θ_i, sin θ_i)]` of the latest buffered phase vector (`"instantaneous_phases"`),
    /// or returns an empty summary (`"empty"`) when no phases have been pushed.
    pub fn topology_summary(
        &self,
        subsample_max: usize,
        budget_ms: f64,
    ) -> (TopologicalSummary, &'static str) {
        let min_needed = (self.cfg.embed_dim - 1) * self.cfg.tau_delay + self.cfg.window_size;
        if self.buffer.len() >= min_needed {
            let start = self.buffer.len() - min_needed;
            let signal = &self.buffer[start..];
            let circle_signal = embed_phases_on_circle(signal, self.n);
            let z = delay_embed_multi(
                &circle_signal,
                self.n * 2,
                self.cfg.embed_dim,
                self.cfg.tau_delay,
            );
            if !z.is_empty() {
                let cloud_start = z.len().saturating_sub(self.cfg.window_size);
                let cloud = &z[cloud_start..];
                return (
                    vietoris_rips_summary_budgeted(cloud, subsample_max, budget_ms),
                    "delay_embedding",
                );
            }
        }
        if let Some(latest) = self.buffer.last() {
            let unit_cloud: Vec<Vec<f64>> = latest
                .iter()
                .filter(|v| v.is_finite())
                .map(|&th| vec![th.cos(), th.sin()])
                .collect();
            return (
                vietoris_rips_summary_budgeted(&unit_cloud, subsample_max, budget_ms),
                "instantaneous_phases",
            );
        }
        (
            vietoris_rips_summary_budgeted(&[], subsample_max, budget_ms),
            "empty",
        )
    }

    /// Return serialisable observer state.
    pub fn get_state(&self) -> TCBOState {
        TCBOState {
            p_h1: self.p_h1,
            s_h1: self.s_h1,
            is_conscious: self.is_conscious,
            h1_error: self.h1_error,
            tau_h1: self.cfg.tau_h1,
            buffer_size: self.buffer.len(),
        }
    }

    /// Clear buffer and reset state.
    pub fn reset(&mut self) {
        self.buffer.clear();
        self.p_h1 = 0.0;
        self.s_h1 = 0.0;
        self.is_conscious = false;
        self.h1_error = self.cfg.tau_h1;
        self.step_count = 0;
    }
}

/// TCBO PI controller configuration.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TCBOControllerConfig {
    /// Target `p_h1`; the error is the deficit below it.
    pub tau_h1: f64,
    /// Proportional gain on the deficit.
    pub kp: f64,
    /// Integral gain on the accumulated deficit.
    pub ki: f64,
    /// Lower clamp of the accumulated deficit.
    pub integral_min: f64,
    /// Upper clamp of the accumulated deficit.
    pub integral_max: f64,
    /// Lower clamp of the returned `kappa`.
    pub kappa_min: f64,
    /// Upper clamp of the returned `kappa`.
    pub kappa_max: f64,
    /// Number of recent steps kept in the `p_h1`, `kappa` and error histories.
    pub history_len: usize,
}

impl Default for TCBOControllerConfig {
    fn default() -> Self {
        Self {
            tau_h1: 0.72,
            kp: 0.8,
            ki: 0.2,
            integral_min: -5.0,
            integral_max: 5.0,
            kappa_min: 0.0,
            kappa_max: 5.0,
            history_len: 100,
        }
    }
}

/// PI controller driving gap-junction kappa from p_h1 deficit.
///
/// Error signal: e_h1(t) = max(0, tau_h1 - p_h1(t))  (deficit-only)
/// Mirrors `TCBOController` from `tcbo.py`.
pub struct TCBOController {
    cfg: TCBOControllerConfig,
    integral: f64,
    last_error: f64,
    p_h1_history: Vec<f64>,
    kappa_history: Vec<f64>,
    error_history: Vec<f64>,
}

impl TCBOController {
    /// Build a controller with `config`, a zero integral and empty histories.
    pub fn new(config: TCBOControllerConfig) -> Self {
        Self {
            cfg: config,
            integral: 0.0,
            last_error: 0.0,
            p_h1_history: Vec::new(),
            kappa_history: Vec::new(),
            error_history: Vec::new(),
        }
    }

    /// Build a controller with [`TCBOControllerConfig::default`].
    pub fn default_params() -> Self {
        Self::new(TCBOControllerConfig::default())
    }

    /// Deficit-only error: positive when below threshold.
    pub fn compute_error(&self, p_h1: f64) -> f64 {
        (self.cfg.tau_h1 - p_h1).max(0.0)
    }

    /// Execute one PI step. Returns kappa_new.
    pub fn step(&mut self, p_h1: f64, current_kappa: f64, dt: f64) -> f64 {
        let error = self.compute_error(p_h1);

        self.integral += error * dt;
        self.integral = self
            .integral
            .clamp(self.cfg.integral_min, self.cfg.integral_max);

        let delta_kappa = self.cfg.kp * error + self.cfg.ki * self.integral;
        let kappa_new = (current_kappa + delta_kappa).clamp(self.cfg.kappa_min, self.cfg.kappa_max);

        self.last_error = error;
        self.p_h1_history.push(p_h1);
        self.kappa_history.push(kappa_new);
        self.error_history.push(error);

        if self.p_h1_history.len() > self.cfg.history_len {
            let start = self.p_h1_history.len() - self.cfg.history_len;
            self.p_h1_history = self.p_h1_history[start..].to_vec();
            self.kappa_history = self.kappa_history[start..].to_vec();
            self.error_history = self.error_history[start..].to_vec();
        }

        kappa_new
    }

    /// Check if p_h1 > tau_h1 (consciousness gate open).
    pub fn is_gate_open(&self, p_h1: Option<f64>) -> bool {
        let val = p_h1.unwrap_or_else(|| self.p_h1_history.last().copied().unwrap_or(0.0));
        val > self.cfg.tau_h1
    }

    /// Reset controller state.
    pub fn reset(&mut self) {
        self.integral = 0.0;
        self.last_error = 0.0;
        self.p_h1_history.clear();
        self.kappa_history.clear();
        self.error_history.clear();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_persistence_to_probability_midpoint() {
        let p = persistence_to_probability(0.0, 0.0, 8.0);
        assert!((p - 0.5).abs() < 1e-9, "p(0, 0, 8) should be 0.5, got {p}");
    }

    #[test]
    fn test_persistence_to_probability_high() {
        let p = persistence_to_probability(1.0, 0.0, 8.0);
        assert!(p > 0.99, "p(1, 0, 8) should be >0.99, got {p}");
    }

    #[test]
    fn test_persistence_to_probability_low() {
        let p = persistence_to_probability(-1.0, 0.0, 8.0);
        assert!(p < 0.01, "p(-1, 0, 8) should be <0.01, got {p}");
    }

    #[test]
    fn test_s0_for_threshold_roundtrip() {
        let s_tau = 0.5;
        let p_target = 0.72;
        let beta = 8.0;
        let s0 = s0_for_threshold(s_tau, p_target, beta);
        let p = persistence_to_probability(s_tau, s0, beta);
        assert!((p - p_target).abs() < 1e-6, "Roundtrip failed: got {p}");
    }

    #[test]
    fn test_delay_embed_basic() {
        let x: Vec<f64> = (0..10).map(|i| i as f64).collect();
        let z = delay_embed(&x, 3, 1);
        assert_eq!(z.len(), 8, "Should have 8 rows for T=10, m=3, tau=1");
        assert_eq!(z[0].len(), 3);
        // First row: x[2], x[1], x[0] (offset=2, k=0→start=2, k=1→start=1, k=2→start=0)
        assert!((z[0][0] - 2.0).abs() < 1e-9);
        assert!((z[0][1] - 1.0).abs() < 1e-9);
        assert!((z[0][2] - 0.0).abs() < 1e-9);
    }

    #[test]
    fn test_delay_embed_too_short() {
        let x = vec![1.0, 2.0];
        let z = delay_embed(&x, 3, 2);
        assert!(z.is_empty(), "Signal too short for embedding");
    }

    #[test]
    fn test_delay_embed_multi_basic() {
        let data: Vec<Vec<f64>> = (0..10).map(|i| vec![i as f64, (i as f64) * 2.0]).collect();
        let z = delay_embed_multi(&data, 2, 3, 1);
        assert_eq!(z.len(), 8);
        assert_eq!(z[0].len(), 6); // 2 channels * 3 embed_dim
    }

    #[test]
    fn test_h1_persistence_ring_is_positive() {
        // A closed loop in phase space — the structure the gate looks for.
        let cloud: Vec<Vec<f64>> = (0..50)
            .map(|i| {
                let angle = 2.0 * std::f64::consts::PI * i as f64 / 50.0;
                vec![angle.cos(), angle.sin(), 0.0]
            })
            .collect();
        let p = h1_persistence(&cloud, 500);
        assert!(p > 1.0, "Ring cloud should have a dominant H1 bar, got {p}");
    }

    #[test]
    fn test_h1_persistence_zero_cloud() {
        let cloud: Vec<Vec<f64>> = (0..10).map(|_| vec![1.0, 2.0, 3.0]).collect();
        let p = h1_persistence(&cloud, 500);
        assert!(
            p.abs() < 1e-9,
            "Constant cloud should have ~0 persistence, got {p}"
        );
    }

    #[test]
    fn test_h1_persistence_subsample_matches_strided_cloud() {
        // Oversized clouds are strided down to subsample_max; the score must
        // equal the direct computation on the strided cloud, and the loop
        // must survive the subsampling.
        let cloud: Vec<Vec<f64>> = (0..200)
            .map(|i| {
                let angle = 2.0 * std::f64::consts::PI * i as f64 / 200.0;
                vec![angle.cos(), angle.sin()]
            })
            .collect();
        let sub = h1_persistence(&cloud, 50);
        let strided: Vec<Vec<f64>> = cloud.iter().step_by(4).cloned().collect();
        let direct = h1_persistence(&strided, 500);
        assert!((sub - direct).abs() < 1e-12);
        assert!(sub > 1.0, "Loop must survive subsampling, got {sub}");
    }

    #[test]
    fn test_tcbo_observer_initial_state() {
        let obs = TCBOObserver::default_params(16);
        let state = obs.get_state();
        assert!((state.p_h1).abs() < 1e-9);
        assert!(!state.is_conscious);
        assert_eq!(state.buffer_size, 0);
    }

    #[test]
    fn test_tcbo_observer_push_and_compute() {
        let mut obs = TCBOObserver::default_params(16);
        // Push enough diverse data to trigger computation
        for i in 0..60 {
            let theta: Vec<f64> = (0..16)
                .map(|j| (i as f64 * 0.1 + j as f64 * 0.5).sin())
                .collect();
            obs.push(&theta);
        }
        let p = obs.compute(true);
        assert!((0.0..=1.0).contains(&p), "p_h1 should be in [0,1], got {p}");
    }

    #[test]
    fn test_tcbo_observer_reset() {
        let mut obs = TCBOObserver::default_params(16);
        for i in 0..60 {
            let theta: Vec<f64> = (0..16).map(|j| (i + j) as f64 * 0.1).collect();
            obs.push(&theta);
        }
        obs.compute(true);
        obs.reset();
        let state = obs.get_state();
        assert!((state.p_h1).abs() < 1e-9);
        assert_eq!(state.buffer_size, 0);
    }

    #[test]
    fn test_tcbo_controller_deficit_error() {
        let ctrl = TCBOController::default_params();
        let e = ctrl.compute_error(0.5);
        assert!(
            (e - 0.22).abs() < 1e-9,
            "Error should be 0.72-0.5=0.22, got {e}"
        );
    }

    #[test]
    fn test_tcbo_controller_no_error_above_threshold() {
        let ctrl = TCBOController::default_params();
        let e = ctrl.compute_error(0.9);
        assert!(e.abs() < 1e-9, "Error should be 0 above threshold, got {e}");
    }

    #[test]
    fn test_tcbo_controller_step_increases_kappa() {
        let mut ctrl = TCBOController::default_params();
        let kappa = ctrl.step(0.3, 1.0, 0.01);
        assert!(
            kappa > 1.0,
            "Kappa should increase when below threshold, got {kappa}"
        );
    }

    #[test]
    fn test_tcbo_controller_gate() {
        let ctrl = TCBOController::default_params();
        assert!(!ctrl.is_gate_open(Some(0.5)));
        assert!(ctrl.is_gate_open(Some(0.8)));
    }

    #[test]
    fn test_tcbo_controller_kappa_clamped() {
        let mut ctrl = TCBOController::default_params();
        // Drive hard to saturate
        let mut kappa = 0.0;
        for _ in 0..1000 {
            kappa = ctrl.step(0.0, kappa, 1.0);
        }
        assert!(kappa <= ctrl.cfg.kappa_max, "Kappa {kappa} exceeds max");
    }

    #[test]
    fn test_tcbo_controller_reset() {
        let mut ctrl = TCBOController::default_params();
        ctrl.step(0.5, 1.0, 0.01);
        ctrl.reset();
        assert!(ctrl.last_error.abs() < 1e-9);
        assert!(ctrl.integral.abs() < 1e-9);
    }

    #[test]
    fn topology_summary_circular_embedding_has_no_wrap_gap() {
        // Uniformly rotating phases wrapped into [0, 2π) cross 2π multiple times.
        // Circular (cos θ, sin θ) embedding preserves uniform adjacent H0 distances
        // and recovers the single clean H1 circle loop with zero wrap jump.
        let cfg = TCBOConfig {
            embed_dim: 2,
            tau_delay: 1,
            window_size: 24,
            subsample_max: 24,
            ..Default::default()
        };
        let mut obs = TCBOObserver::new(4, cfg);
        for step in 0..30 {
            let base =
                (step as f64 * std::f64::consts::TAU / 24.0).rem_euclid(std::f64::consts::TAU);
            let phases: Vec<f64> = (0..4)
                .map(|ch| (base + ch as f64 * 0.7).rem_euclid(std::f64::consts::TAU))
                .collect();
            obs.push(&phases);
        }
        let (summary, source) = obs.topology_summary(24, 60_000.0);
        assert_eq!(source, "delay_embedding");
        assert!(!summary.truncated_by_budget);
        assert_eq!(summary.h0_count, 23);
        let max_h0 = summary.h0_bars.first().unwrap().death;
        let min_h0 = summary.h0_bars.last().unwrap().death;
        assert!(
            max_h0 / min_h0 < 1.01,
            "uniformly rotating phase should have zero 2π wrap gap: max_h0={max_h0}, min_h0={min_h0}"
        );
        assert_eq!(summary.h1_count, Some(1));
        assert!(
            summary.h1_max_lifetime.unwrap() > 1.0,
            "expected clean circular loop H1 bar, got {:?}",
            summary.h1_max_lifetime
        );
    }
}
