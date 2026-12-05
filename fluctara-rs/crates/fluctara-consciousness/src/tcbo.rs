// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — TCBO (Topological Consciousness Boundary Observable)

use std::collections::VecDeque;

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
/// Returns a matrix of shape `(T_out, embed_dim)` where `T_out = T - (m - 1) * tau`,
/// or an empty matrix when `embed_dim == 0`, `tau_delay == 0`, or the signal is too short.
#[allow(clippy::needless_range_loop)]
pub fn delay_embed(x: &[f64], embed_dim: usize, tau_delay: usize) -> Vec<Vec<f64>> {
    if embed_dim == 0 || tau_delay == 0 {
        return Vec::new();
    }
    let t = x.len();
    let Some(offset) = (embed_dim - 1).checked_mul(tau_delay) else {
        return Vec::new();
    };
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
/// Non-finite phase entries default to `0.0` (`(1, 0)`) so `NaN` cannot poison distances.
fn embed_phases_on_circle<'a, I>(signal: I, n_channels: usize) -> Vec<Vec<f64>>
where
    I: IntoIterator<Item = &'a Vec<f64>>,
{
    signal
        .into_iter()
        .map(|row| {
            let mut out = Vec::with_capacity(n_channels * 2);
            for ch in 0..n_channels {
                let th = row
                    .get(ch)
                    .copied()
                    .filter(|v| v.is_finite())
                    .unwrap_or(0.0);
                out.push(th.cos());
                out.push(th.sin());
            }
            out
        })
        .collect()
}

/// Topological Consciousness Boundary Observable.
///
/// Produces p_h1(t) in [0, 1] from multichannel phase data mapped onto the
/// unit torus `(cos θ_j, sin θ_j)` prior to delay-coordinate embedding.
/// Mirrors `TCBOObserver` from `tcbo.py`.
pub struct TCBOObserver {
    n: usize,
    cfg: TCBOConfig,
    buffer: VecDeque<Vec<f64>>,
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
    /// Validate `n` and `config` and build an observer whose rolling ring keeps
    /// `window_size + (embed_dim − 1)·tau_delay + 10` phase vectors.
    ///
    /// # Errors
    ///
    /// Returns an error if `n == 0`, `embed_dim < 1`, `tau_delay < 1`, `window_size < 2`,
    /// any floating-point configuration parameter is non-finite, or the buffer length overflows.
    pub fn try_new(n: usize, config: TCBOConfig) -> Result<Self, String> {
        if n == 0 {
            return Err("n must be at least 1".to_owned());
        }
        if config.embed_dim < 1 || config.tau_delay < 1 || config.window_size < 2 {
            return Err(
                "embed_dim >= 1, tau_delay >= 1, and window_size >= 2 are required".to_owned(),
            );
        }
        if !config.tau_h1.is_finite()
            || !config.beta.is_finite()
            || !config.s0.is_finite()
            || !config.persistence_threshold.is_finite()
        {
            return Err("TCBOConfig scalar parameters must be finite".to_owned());
        }
        let lag = (config.embed_dim - 1)
            .checked_mul(config.tau_delay)
            .ok_or_else(|| "embed_dim * tau_delay overflowed usize".to_owned())?;
        let max_buffer = config
            .window_size
            .checked_add(lag)
            .and_then(|v| v.checked_add(10))
            .ok_or_else(|| "TCBOObserver buffer size overflowed usize".to_owned())?;
        let h1_error = config.tau_h1;
        Ok(Self {
            n,
            cfg: config,
            buffer: VecDeque::with_capacity(max_buffer),
            max_buffer,
            p_h1: 0.0,
            s_h1: 0.0,
            is_conscious: false,
            h1_error,
            step_count: 0,
        })
    }

    /// Build an observer for `n`-channel phase vectors with `config`; the ring buffer keeps
    /// `window_size + (embed_dim − 1)·tau_delay + 10` vectors.
    ///
    /// Invalid zero dimensions (`embed_dim == 0`, `tau_delay == 0`, `window_size < 2`) are
    /// clamped safely to their minimum valid values (`1`, `1`, `2`) so infallible construction
    /// never underflows. Prefer [`Self::try_new`] when malformed configs should fail closed.
    pub fn new(n: usize, mut config: TCBOConfig) -> Self {
        config.embed_dim = config.embed_dim.max(1);
        config.tau_delay = config.tau_delay.max(1);
        config.window_size = config.window_size.max(2);
        let max_buffer = config
            .window_size
            .saturating_add((config.embed_dim - 1).saturating_mul(config.tau_delay))
            .saturating_add(10);
        let h1_error = config.tau_h1;
        Self {
            n,
            cfg: config,
            buffer: VecDeque::with_capacity(max_buffer),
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

    /// Push a new phase vector into the O(1) rolling ring buffer, recycling the oldest slot once full.
    pub fn push(&mut self, theta: &[f64]) {
        if self.buffer.len() >= self.max_buffer
            && let Some(mut recycled) = self.buffer.pop_front()
        {
            recycled.clear();
            recycled.extend_from_slice(theta);
            self.buffer.push_back(recycled);
            return;
        }
        self.buffer.push_back(theta.to_vec());
    }

    /// Compute `p_h1` from the current buffer using circular `(cos θ, sin θ)` delay embedding.
    pub fn compute(&mut self, force: bool) -> f64 {
        self.step_count += 1;
        if !force
            && self.cfg.compute_every_n > 0
            && !self.step_count.is_multiple_of(self.cfg.compute_every_n)
        {
            return self.p_h1;
        }

        let min_needed = (self.cfg.embed_dim - 1)
            .saturating_mul(self.cfg.tau_delay)
            .saturating_add(self.cfg.window_size);
        if self.buffer.len() < min_needed || self.n == 0 {
            return self.p_h1;
        }

        let start = self.buffer.len() - min_needed;
        let circle_signal = embed_phases_on_circle(self.buffer.iter().skip(start), self.n);

        let z = delay_embed_multi(
            &circle_signal,
            self.n * 2,
            self.cfg.embed_dim,
            self.cfg.tau_delay,
        );
        if z.is_empty() {
            return self.p_h1;
        }

        // Take the last window_size rows as the point cloud
        let cloud_start = z.len().saturating_sub(self.cfg.window_size);
        let cloud = &z[cloud_start..];

        // Real Vietoris–Rips H1 persistence of the circular delay-embedded cloud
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
        let min_needed = (self.cfg.embed_dim - 1)
            .saturating_mul(self.cfg.tau_delay)
            .saturating_add(self.cfg.window_size);
        if self.buffer.len() >= min_needed && self.n > 0 {
            let start = self.buffer.len() - min_needed;
            let circle_signal = embed_phases_on_circle(self.buffer.iter().skip(start), self.n);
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
        if let Some(latest) = self.buffer.back() {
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

/// PI controller driving gap-junction `kappa` around a baseline from signed `tau_h1 - p_h1` error.
///
/// Uses absolute proportional-integral actuation `kappa_base + kp * e + ki * integral` with a
/// clamped signed integral so sustained `p_h1 > tau_h1` unwinds accumulated coupling rather than
/// ratcheting irreversibly to `kappa_max`.
pub struct TCBOController {
    cfg: TCBOControllerConfig,
    integral: f64,
    last_error: f64,
    p_h1_history: VecDeque<f64>,
    kappa_history: VecDeque<f64>,
    error_history: VecDeque<f64>,
}

impl TCBOController {
    /// Validate `config` and construct a controller with zero integral and empty histories.
    ///
    /// # Errors
    ///
    /// Returns an error if any gain, threshold or clamp is non-finite, or if
    /// `kappa_min > kappa_max` or `integral_min > integral_max`.
    pub fn try_new(config: TCBOControllerConfig) -> Result<Self, String> {
        if !config.tau_h1.is_finite()
            || !config.kp.is_finite()
            || !config.ki.is_finite()
            || !config.integral_min.is_finite()
            || !config.integral_max.is_finite()
            || !config.kappa_min.is_finite()
            || !config.kappa_max.is_finite()
        {
            return Err("TCBOControllerConfig parameters must be finite".to_owned());
        }
        if config.integral_min > config.integral_max {
            return Err("integral_min must be <= integral_max".to_owned());
        }
        if config.kappa_min > config.kappa_max {
            return Err("kappa_min must be <= kappa_max".to_owned());
        }
        let cap = config.history_len;
        Ok(Self {
            cfg: config,
            integral: 0.0,
            last_error: 0.0,
            p_h1_history: VecDeque::with_capacity(cap),
            kappa_history: VecDeque::with_capacity(cap),
            error_history: VecDeque::with_capacity(cap),
        })
    }

    /// Build a controller with `config`, a zero integral and empty histories.
    ///
    /// Inverted bounds (`kappa_min > kappa_max` or `integral_min > integral_max`) are ordered
    /// safely so `.clamp()` never panics. Prefer [`Self::try_new`] when malformed configs should
    /// fail closed with an error.
    pub fn new(mut config: TCBOControllerConfig) -> Self {
        if !config.integral_min.is_finite() {
            config.integral_min = -5.0;
        }
        if !config.integral_max.is_finite() {
            config.integral_max = 5.0;
        }
        if config.integral_min > config.integral_max {
            core::mem::swap(&mut config.integral_min, &mut config.integral_max);
        }
        if !config.kappa_min.is_finite() {
            config.kappa_min = 0.0;
        }
        if !config.kappa_max.is_finite() {
            config.kappa_max = 5.0;
        }
        if config.kappa_min > config.kappa_max {
            core::mem::swap(&mut config.kappa_min, &mut config.kappa_max);
        }
        let cap = config.history_len;
        Self {
            cfg: config,
            integral: 0.0,
            last_error: 0.0,
            p_h1_history: VecDeque::with_capacity(cap),
            kappa_history: VecDeque::with_capacity(cap),
            error_history: VecDeque::with_capacity(cap),
        }
    }

    /// Build a controller with [`TCBOControllerConfig::default`].
    pub fn default_params() -> Self {
        Self::new(TCBOControllerConfig::default())
    }

    /// Deficit-only diagnostic error: positive when `p_h1` is below `tau_h1`, `0.0` otherwise.
    pub fn compute_error(&self, p_h1: f64) -> f64 {
        (self.cfg.tau_h1 - p_h1).max(0.0)
    }

    /// Execute one absolute PI step. `current_kappa` is the fixed baseline and is passed
    /// unchanged on every call.
    ///
    /// Returns `(current_kappa + kp * e + ki * integral)` clamped to the configured kappa
    /// bounds, with signed error `e = tau_h1 - p_h1`. Surplus `p_h1 > tau_h1` unwinds the
    /// clamped integral instead of ratcheting to `kappa_max`. Passing the previous return
    /// value back in integrates that integral a second time and is not this contract.
    /// Non-finite inputs leave controller state unpoisoned and return a finite clamped coupling.
    pub fn step(&mut self, p_h1: f64, current_kappa: f64, dt: f64) -> f64 {
        if !p_h1.is_finite() || !current_kappa.is_finite() || !dt.is_finite() {
            let safe = if current_kappa.is_finite() {
                current_kappa
            } else {
                self.cfg.kappa_min
            };
            return safe.clamp(self.cfg.kappa_min, self.cfg.kappa_max);
        }

        let dt_safe = dt.max(0.0);
        let signed_error = self.cfg.tau_h1 - p_h1;

        self.integral = (self.integral + signed_error * dt_safe)
            .clamp(self.cfg.integral_min, self.cfg.integral_max);

        let kappa_new = (current_kappa + self.cfg.kp * signed_error + self.cfg.ki * self.integral)
            .clamp(self.cfg.kappa_min, self.cfg.kappa_max);

        self.last_error = signed_error;
        if self.cfg.history_len > 0 {
            if self.p_h1_history.len() >= self.cfg.history_len {
                self.p_h1_history.pop_front();
                self.kappa_history.pop_front();
                self.error_history.pop_front();
            }
            self.p_h1_history.push_back(p_h1);
            self.kappa_history.push_back(kappa_new);
            self.error_history.push_back(signed_error);
        }

        kappa_new
    }

    /// Check if `p_h1 > tau_h1` (consciousness gate open).
    pub fn is_gate_open(&self, p_h1: Option<f64>) -> bool {
        let val = p_h1.unwrap_or_else(|| self.p_h1_history.back().copied().unwrap_or(0.0));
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
        let baseline = ctrl.cfg.kappa_max;
        let mut kappa = 0.0;
        for _ in 0..1000 {
            kappa = ctrl.step(0.0, baseline, 1.0);
        }
        assert!(
            (kappa - ctrl.cfg.kappa_max).abs() < 1e-12,
            "a fixed baseline at kappa_max stays clamped there, got {kappa}"
        );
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

    #[test]
    fn compute_matches_circular_topology_summary_and_is_phase_shift_invariant() {
        let cfg = TCBOConfig {
            embed_dim: 2,
            tau_delay: 1,
            window_size: 24,
            beta: 0.5,
            s0: 0.0,
            subsample_max: 24,
            ..Default::default()
        };
        let mut obs_a = TCBOObserver::try_new(4, cfg.clone()).expect("valid observer");
        let mut obs_b = TCBOObserver::try_new(4, cfg).expect("valid observer");
        for step in 0..30 {
            let base =
                (step as f64 * std::f64::consts::TAU / 24.0).rem_euclid(std::f64::consts::TAU);
            let pa: Vec<f64> = (0..4)
                .map(|ch| (base + ch as f64 * 0.7).rem_euclid(std::f64::consts::TAU))
                .collect();
            let pb: Vec<f64> = (0..4)
                .map(|ch| (base + ch as f64 * 0.7 + 1.234).rem_euclid(std::f64::consts::TAU))
                .collect();
            obs_a.push(&pa);
            obs_b.push(&pb);
        }
        let p_a = obs_a.compute(true);
        let p_b = obs_b.compute(true);
        let (summary_a, source_a) = obs_a.topology_summary(24, 60_000.0);
        assert_eq!(source_a, "delay_embedding");
        let expected_h1 = summary_a.h1_max_lifetime.expect("h1 bar present");
        let expected_p = persistence_to_probability(expected_h1, 0.0, 0.5);
        assert!(
            (obs_a.s_h1 - expected_h1).abs() < 1e-12,
            "compute s_h1={} diverged from topology_summary h1={expected_h1}",
            obs_a.s_h1
        );
        assert!(
            (p_a - expected_p).abs() < 1e-12,
            "compute p_h1={p_a} diverged from circular expectation={expected_p}"
        );
        assert!(
            (p_a - p_b).abs() < 1e-12,
            "compute p_h1 must be invariant to 2π phase shift: {p_a} vs {p_b}"
        );
    }

    #[test]
    fn current_kappa_is_the_fixed_baseline() {
        let baseline = 1.0;
        let mut absolute = TCBOController::default_params();
        let first = absolute.step(0.2, baseline, 0.5);
        let second = absolute.step(0.2, baseline, 0.5);
        // e = 0.72 - 0.2 = 0.52. After one step the integral is 0.26, so
        // kappa = 1 + 0.8 * 0.52 + 0.2 * 0.26 = 1.468. The next step still
        // uses the baseline, with integral 0.52: 1 + 0.416 + 0.104 = 1.52.
        assert!((first - 1.468).abs() < 1e-12, "first absolute step {first}");
        assert!(
            (second - 1.52).abs() < 1e-12,
            "second absolute step {second}"
        );

        let mut fed_back = TCBOController::default_params();
        let first_fed = fed_back.step(0.2, baseline, 0.5);
        let second_fed = fed_back.step(0.2, first_fed, 0.5);
        assert!((first - first_fed).abs() < 1e-12);
        assert!(
            (second - second_fed).abs() > 0.4,
            "passing the previous output back is not this contract: {second} vs {second_fed}"
        );
    }

    #[test]
    fn tcbo_controller_unwinds_at_surplus_and_never_ratchets() {
        let mut ctrl = TCBOController::try_new(TCBOControllerConfig::default()).expect("valid");
        let kappa_base = 1.0;
        let mut kappa = kappa_base;
        for _ in 0..5 {
            kappa = ctrl.step(0.2, kappa_base, 0.5);
        }
        assert!(kappa > kappa_base, "deficit should increase kappa");

        // At exact setpoint (p_h1 == tau_h1), absolute PI holds steady trim without ratcheting.
        let k_eq_1 = ctrl.step(0.72, kappa_base, 0.5);
        let k_eq_2 = ctrl.step(0.72, kappa_base, 0.5);
        assert!(
            (k_eq_1 - k_eq_2).abs() < 1e-12,
            "exact setpoint must not double-integrate: {k_eq_1} vs {k_eq_2}"
        );

        // Sustained surplus (p_h1 = 1.0) unwinds the integral below the same fixed baseline.
        let mut k_surplus = kappa_base;
        for _ in 0..60 {
            k_surplus = ctrl.step(1.0, kappa_base, 0.5);
        }
        assert!(
            k_surplus < kappa_base,
            "controller must unwind on sustained p_h1=1.0 instead of ratcheting to kappa_max, got {k_surplus}"
        );
        assert!(ctrl.integral < 0.0);

        // Non-finite inputs never poison integral or output.
        let integral_before = ctrl.integral;
        let safe = ctrl.step(f64::NAN, 1.5, 0.1);
        assert!((safe - 1.5).abs() < 1e-12);
        assert!((ctrl.integral - integral_before).abs() < 1e-12);
    }

    #[test]
    fn tcbo_validation_and_degenerate_configs_never_underflow_or_panic() {
        assert!(delay_embed(&[1.0, 2.0, 3.0], 0, 1).is_empty());
        assert!(delay_embed(&[1.0, 2.0, 3.0], 2, 0).is_empty());

        let bad_obs_cfg = TCBOConfig {
            embed_dim: 0,
            tau_delay: 0,
            window_size: 1,
            ..Default::default()
        };
        assert!(TCBOObserver::try_new(4, bad_obs_cfg.clone()).is_err());
        assert!(TCBOObserver::try_new(0, TCBOConfig::default()).is_err());
        // Infallible new() clamps safely without underflow panic.
        let mut obs = TCBOObserver::new(4, bad_obs_cfg);
        obs.push(&[0.0, 1.0, 2.0, 3.0]);
        let p = obs.compute(true);
        assert!(p.is_finite());

        // Rolling VecDeque ring caps buffer length without panicking across many pushes.
        let mut ring_obs = TCBOObserver::try_new(
            2,
            TCBOConfig {
                embed_dim: 2,
                tau_delay: 1,
                window_size: 6,
                ..Default::default()
            },
        )
        .expect("valid");
        for i in 0..100 {
            ring_obs.push(&[i as f64 * 0.1, i as f64 * 0.2]);
        }
        assert_eq!(ring_obs.get_state().buffer_size, 17);

        assert!(
            TCBOController::try_new(TCBOControllerConfig {
                kappa_min: 5.0,
                kappa_max: 1.0,
                ..Default::default()
            })
            .is_err()
        );
        assert!(
            TCBOController::try_new(TCBOControllerConfig {
                integral_min: 3.0,
                integral_max: -3.0,
                ..Default::default()
            })
            .is_err()
        );
        let inverted_ctrl_cfg = TCBOControllerConfig {
            kappa_min: 5.0,
            kappa_max: 1.0,
            integral_min: 3.0,
            integral_max: -3.0,
            history_len: 0,
            ..Default::default()
        };
        let mut ctrl = TCBOController::new(inverted_ctrl_cfg);
        let k = ctrl.step(0.5, 2.0, 0.1);
        assert!((1.0..=5.0).contains(&k));
    }
}
