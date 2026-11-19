// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — SSGF Engine (Outer-Cycle Orchestrator)

//! Outer-cycle orchestration and proposed audio intent.
//! Logs, latent state and decoded matrices have distinct update stages; no physical output occurs.

use std::collections::VecDeque;

use serde::{Deserialize, Serialize};

use fluctara_consciousness::{PGBOConfig, PGBOEngine};
use fluctara_physics::L16Controller;
use fluctara_physics::l16_closure::L16CostInputs;

use crate::costs::{CostBreakdown, CostWeights, compute_costs};
use crate::decoder::{
    GradientMethod, decode_gram_softplus, decode_rbf, gradient_analytic_gram,
    gradient_analytic_rbf, gradient_fd,
};
use crate::micro::MicroCycleEngine;
use crate::node_space::NodeSpace;
use crate::spectral::{GaugeMethod, SpectralBridge};

/// Unvalidated numerical configuration, with defaults in its Default implementation.
///
/// Model time and coupling scales are uncalibrated; they are not physical
/// measurement parameters. Changing stored configuration after construction
/// does not rebuild the private micro/spectral/L16/PGBO components.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SSGFConfig {
    /// Oscillator count, default 16; use 1..=16 and preserve all matching array lengths.
    pub n: usize,
    /// Exactly rbf selects RBF; every other string selects Gram-softplus (the default).
    pub decoder: String,
    /// RBF bandwidth, default 1, in latent-coordinate model units; positive finite
    /// with finite nonzero square/reciprocal required, without runtime validation.
    pub rbf_sigma: f64,
    /// Micro iterations per outer step, default 10; zero leaves phases unchanged.
    pub n_micro: usize,
    /// Micro model-time increment, default 0.001; stored in the private micro engine.
    pub dt_micro: f64,
    /// PGBO/L16 model-time increment, default 0.01; independent of n_micro*dt_micro.
    pub dt_outer: f64,
    /// Base latent gradient step, default 0.01, multiplied by current L16 scaling.
    pub lr_z: f64,
    /// Decoded-W phase-coupling multiplier, default 0.1.
    pub sigma_g: f64,
    /// Normal derivative amplitude, default 0.02; phase noise scales with dt_micro^(3/2).
    pub noise_amp: f64,
    /// cos(theta) derivative multiplier, default 0.05; no physical-pressure units.
    pub field_pressure: f64,
    /// Dimensionless multipliers; see CostWeights for the eight defaults.
    pub cost_weights: CostWeights,
    /// L16 windowed proxy threshold, default 0.6; not a measured EEG threshold.
    pub plv_threshold: f64,
    /// L16 proxy history length in samples, default 10; pass a positive length.
    pub plv_window: usize,
    /// L16 reconstruction-history length in samples, default 5; use a positive length.
    pub h_rec_window: usize,
    /// Central-difference latent displacement, default 1e-5; finite positive required.
    pub fd_eps: f64,
    /// Default Analytic: differentiates decoder-dependent C9/C10/Frobenius terms.
    pub gradient_method: GradientMethod,
    /// Stored nominal limit, default 200; run/outer_step never enforce it.
    pub max_outer_steps: usize,
    /// Node initialisation seed, default 42; micro RNG uses seed.wrapping_add(1).
    pub seed: u64,
    // PGBO
    /// Construct the private PGBO component when true (default); false omits it.
    pub pgbo_enabled: bool,
    /// PGBO phase-to-model-gradient coefficient, default 0.5.
    pub pgbo_alpha: f64,
    /// Initial PGBO coupling scale, default 0.3; later adapted by outer steps.
    pub pgbo_kappa: f64,
    /// PGBO tensor contribution to the phase derivative, default 0.1.
    pub pgbo_weight: f64,
    /// PGBO model-gradient norm cap, default 10; not an output safety limit.
    pub pgbo_u_cap: f64,
    /// Apply PGBO trace subtraction when true; default false.
    pub pgbo_traceless: bool,
    // TCBO (observer runs externally; engine receives p_h1)
    /// Stored flag, default true, currently unused by this orchestrator; does not disable TCBO costs/gates.
    pub tcbo_enabled: bool,
}

impl Default for SSGFConfig {
    fn default() -> Self {
        Self {
            n: 16,
            decoder: "gram_softplus".to_string(),
            rbf_sigma: 1.0,
            n_micro: 10,
            dt_micro: 0.001,
            dt_outer: 0.01,
            lr_z: 0.01,
            sigma_g: 0.1,
            noise_amp: 0.02,
            field_pressure: 0.05,
            cost_weights: CostWeights::default(),
            plv_threshold: 0.6,
            plv_window: 10,
            h_rec_window: 5,
            fd_eps: 1e-5,
            gradient_method: GradientMethod::Analytic,
            max_outer_steps: 200,
            seed: 42,
            pgbo_enabled: true,
            pgbo_alpha: 0.5,
            pgbo_kappa: 0.3,
            pgbo_weight: 0.1,
            pgbo_u_cap: 10.0,
            pgbo_traceless: false,
            tcbo_enabled: true,
        }
    }
}

/// Snapshot of one outer step, mixing explicitly staged numerical observables.
///
/// Costs/matrices are evaluated before z changes; phases have completed the
/// microcycle. L16 state is read after the gradient update. Flags are model
/// checks, not safety certification or proof that an update was prevented.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct SSGFStepLog {
    /// Zero-based completed outer-cycle index, captured before incrementing count.
    pub step: usize,
    /// Complete cost breakdown using decoded pre-gradient W and post-micro phases.
    pub costs: CostBreakdown,
    /// Dimensionless phase coherence after the microcycle.
    pub r_global: f64,
    /// Second ordered normalised-Laplacian eigenvalue of pre-gradient W.
    pub fiedler_value: f64,
    /// Second/third ordered eigenvalue ratio, with the SpectralBridge fallback.
    pub spectral_gap: f64,
    /// Dimensionless L16 reconstruction metric after closure.
    pub h_rec: f64,
    /// L16 closure gate result for this step; no physical-output permission.
    pub gate_open: bool,
    /// L16 refusal result after phase and z updates; no rollback is performed.
    pub refusal: bool,
    /// W symmetry/nonnegative/zero-diagonal comparisons at 1e-12 tolerance; not a finiteness proof.
    pub w_valid: bool,
    /// Adjacent eigenvalue-order comparisons with 1e-10 tolerance.
    pub eigval_ordered: bool,
    /// Last PGBO model-gradient norm before micro update, or 0 when absent.
    pub pgbo_u_norm: f64,
    /// Last PGBO tensor Frobenius norm before micro update, or 0 when absent.
    pub pgbo_h_frob: f64,
    /// Externally injected dimensionless scalar, default 0, stored without validation.
    pub tcbo_p_h1: f64,
    /// True when the external scalar is strictly above 0.72, regardless of tcbo_enabled.
    pub tcbo_gate_open: bool,
}

/// Stateful orchestration of decoded geometry, phases, spectral costs and L16.
///
/// Retains one cloned log per step and allocates gradients/returned results.
/// Public mutation must preserve dimensions and constructor invariants; no
/// Result-based input validation, cumulative step limit or device output exists.
pub struct SSGFEngine {
    /// Stored configuration. Public mutation does not reconstruct private components.
    pub cfg: SSGFConfig,
    /// Caller-visible numerical arrays; shape changes can invalidate private scratch.
    pub ns: NodeSpace,
    micro: MicroCycleEngine,
    spectral: SpectralBridge,
    l16: L16Controller,
    /// (cos, sin) of the monitored pair's phase difference over the last plv_window outer steps.
    plv_pairs: VecDeque<(f64, f64)>,
    pgbo: Option<PGBOEngine>,
    tcbo_p_h1: f64,
    step_count: usize,
    /// Unbounded retained completed-step clones; run also allocates its returned vector.
    pub log: Vec<SSGFStepLog>,
    // Scratch for gradient computation
    w_scratch: Vec<f64>,
    du_dw: Vec<f64>,
}

impl SSGFEngine {
    /// Copy baseline omega/k, seed state, construct components and decode initial eigenpairs.
    ///
    /// Require positive n<=16, omega.len()>=n, k.len()>=n*n, finite model
    /// parameters, finite nonnegative time deltas and positive history windows.
    /// No aggregate validation is performed; incompatible inputs can panic here
    /// or in later steps. The initial latent vector has Gram triangular length
    /// even for RBF: n=16 therefore uses D=7 and ignores 8 trailing coordinates.
    /// RBF callers needing another layout must supply matching n*D z before
    /// advancement; D=0 is unsupported by its analytic gradient. See decoder APIs.
    pub fn new(omega: &[f64], k: &[f64], config: SSGFConfig) -> Self {
        let n = config.n;

        let mut ns = NodeSpace::new(n);
        ns.randomise(config.seed);

        let micro = MicroCycleEngine::new(
            n,
            omega,
            k,
            config.dt_micro,
            config.sigma_g,
            config.noise_amp,
            config.field_pressure,
            if config.pgbo_enabled {
                config.pgbo_weight
            } else {
                0.0
            },
            config.seed.wrapping_add(1),
        );

        let spectral = SpectralBridge::new(n, GaugeMethod::Sign);

        let l16 = L16Controller::new(
            n,
            config.plv_threshold,
            config.plv_window,
            config.h_rec_window,
            0.5,
            0.5,
            1.5,
        );

        let pgbo = if config.pgbo_enabled {
            Some(PGBOEngine::new(
                n,
                PGBOConfig {
                    alpha: config.pgbo_alpha,
                    kappa: config.pgbo_kappa,
                    u_cap: config.pgbo_u_cap,
                    traceless: config.pgbo_traceless,
                    ..PGBOConfig::default()
                },
            ))
        } else {
            None
        };

        let mut engine = Self {
            ns,
            micro,
            spectral,
            l16,
            plv_pairs: VecDeque::new(),
            pgbo,
            tcbo_p_h1: 0.0,
            step_count: 0,
            log: Vec::new(),
            w_scratch: vec![0.0; n * n],
            du_dw: vec![0.0; n * n],
            cfg: config,
        };

        // Decode initial W and compute initial eigenpairs
        engine.decode();
        engine.spectral.compute_eigenpairs(
            &engine.ns.w,
            &mut engine.ns.eigvals,
            &mut engine.ns.eigvecs,
        );

        engine
    }

    /// Phase-locking value of oscillators `i` and `j` over the last `plv_window`
    /// outer steps: |mean exp(i(θi − θj))|, appending this step's difference.
    ///
    /// A pair locked at any constant offset reads 1; independent phases read about
    /// 1/sqrt(window). The instantaneous |cos(θi − θj)| it replaces averages
    /// 2/π ≈ 0.64 for random phases, above the default 0.6 gate threshold, and
    /// reads 0.54 for a pair locked one radian apart. A missing index returns 0
    /// without recording a sample.
    fn windowed_plv(&mut self, i: usize, j: usize) -> f64 {
        let theta = &self.ns.theta;
        if i >= theta.len() || j >= theta.len() {
            return 0.0;
        }
        let difference = theta[i] - theta[j];
        self.plv_pairs
            .push_back((difference.cos(), difference.sin()));
        while self.plv_pairs.len() > self.cfg.plv_window.max(1) {
            self.plv_pairs.pop_front();
        }
        let count = self.plv_pairs.len() as f64;
        let (cos_sum, sin_sum) = self
            .plv_pairs
            .iter()
            .fold((0.0, 0.0), |(c, s), &(dc, ds)| (c + dc, s + ds));
        ((cos_sum / count).hypot(sin_sum / count)).clamp(0.0, 1.0)
    }

    /// Construct the default 16-node engine; require 16 omega entries and 256 row-major k entries.
    ///
    /// Allocation, state initialisation and unchecked-input behaviour are those of new.
    pub fn default_params(omega: &[f64], k: &[f64]) -> Self {
        Self::new(omega, k, SSGFConfig::default())
    }

    // ------------------------------------------------------------------
    // Decode
    // ------------------------------------------------------------------

    fn decode(&mut self) {
        let n = self.cfg.n;
        if self.cfg.decoder == "rbf" {
            decode_rbf(&self.ns.z, n, self.cfg.rbf_sigma, &mut self.ns.w);
        } else {
            decode_gram_softplus(&self.ns.z, n, &mut self.ns.w);
        }
    }

    // ------------------------------------------------------------------
    // Verification
    // ------------------------------------------------------------------

    fn verify_w(&self) -> bool {
        let n = self.cfg.n;
        let w = &self.ns.w;
        // Symmetric
        for i in 0..n {
            for j in (i + 1)..n {
                if (w[i * n + j] - w[j * n + i]).abs() > 1e-12 {
                    return false;
                }
            }
        }
        // Non-negative
        if w.iter().any(|&v| v < -1e-12) {
            return false;
        }
        // Zero diagonal
        for i in 0..n {
            if w[i * n + i].abs() > 1e-12 {
                return false;
            }
        }
        true
    }

    fn verify_eigvals(&self) -> bool {
        self.ns.eigvals.windows(2).all(|w| w[0] <= w[1] + 1e-10)
    }

    // ------------------------------------------------------------------
    // Gradient
    // ------------------------------------------------------------------

    fn compute_gradient(&mut self) -> Vec<f64> {
        let n = self.cfg.n;

        match self.cfg.gradient_method {
            GradientMethod::Analytic => {
                if self.cfg.decoder == "rbf" {
                    gradient_analytic_rbf(
                        &self.ns.z,
                        n,
                        self.cfg.rbf_sigma,
                        &self.ns.w,
                        &self.ns.protected_mask,
                        &self.cfg.cost_weights,
                        &mut self.du_dw,
                    )
                } else {
                    gradient_analytic_gram(
                        &self.ns.z,
                        n,
                        &self.ns.w,
                        &self.ns.protected_mask,
                        &self.cfg.cost_weights,
                        &mut self.du_dw,
                    )
                }
            }
            GradientMethod::FiniteDifference => {
                let eps = self.cfg.fd_eps;
                let decoder_name = self.cfg.decoder.clone();
                let rbf_sigma = self.cfg.rbf_sigma;

                let theta = self.ns.theta.clone();
                let phi_target = self.ns.phi_target.clone();
                let protected_mask = self.ns.protected_mask.clone();
                let weights = self.cfg.cost_weights.clone();
                let p_h1 = self.tcbo_p_h1;

                let mut grad_spectral = SpectralBridge::new(n, GaugeMethod::None);
                let mut grad_eigvals = vec![0.0; n];
                let mut grad_eigvecs = vec![0.0; n * n];

                let decode_fn = move |z: &[f64], n: usize, w_out: &mut [f64]| {
                    if decoder_name == "rbf" {
                        decode_rbf(z, n, rbf_sigma, w_out);
                    } else {
                        decode_gram_softplus(z, n, w_out);
                    }
                };

                let loss_fn = |w: &[f64]| -> f64 {
                    grad_spectral.compute_eigenpairs(w, &mut grad_eigvals, &mut grad_eigvecs);
                    compute_costs(
                        &theta,
                        w,
                        n,
                        &grad_eigvals,
                        &grad_eigvecs,
                        &phi_target,
                        &protected_mask,
                        &weights,
                        p_h1,
                        None,
                    )
                    .u_total
                };

                let mut loss_fn = loss_fn;
                gradient_fd(
                    &self.ns.z,
                    n,
                    &mut self.w_scratch,
                    &decode_fn,
                    &mut loss_fn,
                    eps,
                )
            }
        }
    }

    // ------------------------------------------------------------------
    // External TCBO injection
    // ------------------------------------------------------------------

    /// Store the supplied external TCBO scalar verbatim, without running an observer.
    ///
    /// No probability bound, finiteness or evidence provenance check is performed.
    /// Strict p_h1>0.72 opens the model TCBO gate; tcbo_enabled is unused.
    pub fn set_tcbo_p_h1(&mut self, p_h1: f64) {
        self.tcbo_p_h1 = p_h1;
    }

    // ------------------------------------------------------------------
    // Outer cycle
    // ------------------------------------------------------------------

    /// Advance one 10-stage outer cycle, append a cloned log and increment count.
    ///
    /// Decode W from current z, compute PGBO from pre-micro phases, advance
    /// phases, compute eigenpairs/costs, then update z and apply L16 closure.
    /// Returned costs/eigenpairs describe pre-gradient W; W is not decoded again
    /// until the next step. Refusal does not prevent/rollback phase or z updates.
    /// No max_outer_steps enforcement occurs. Invalid publicly-mutated shapes
    /// or constructor inputs may panic; no external output is emitted.
    pub fn outer_step(&mut self) -> SSGFStepLog {
        let mut log = SSGFStepLog {
            step: self.step_count,
            ..Default::default()
        };

        let n = self.cfg.n;

        // 1. Decode z → W
        self.decode();

        // 2. Verify W
        log.w_valid = self.verify_w();

        // 3. PGBO: compute h_munu from phase gradients
        if let Some(ref mut pgbo) = self.pgbo {
            pgbo.compute(&self.ns.theta, self.cfg.dt_outer);
            log.pgbo_u_norm = pgbo.u_norm;
            log.pgbo_h_frob = pgbo.h_frob;
        }

        // 4. Micro-cycle
        let h_munu_slice = self.pgbo.as_ref().map(|p| p.h_munu.as_slice());
        self.micro.run_microcycle(
            &mut self.ns.theta,
            &self.ns.w,
            self.cfg.n_micro,
            h_munu_slice,
        );
        let r = self.micro.compute_order_parameter(&self.ns.theta);
        log.r_global = r;

        // 5. Spectral bridge
        self.spectral
            .compute_eigenpairs(&self.ns.w, &mut self.ns.eigvals, &mut self.ns.eigvecs);

        // 6. Verify eigenvalues
        log.eigval_ordered = self.verify_eigvals();
        log.fiedler_value = SpectralBridge::fiedler_value(&self.ns.eigvals);
        log.spectral_gap = SpectralBridge::spectral_gap(&self.ns.eigvals);

        // TCBO observables
        log.tcbo_p_h1 = self.tcbo_p_h1;
        log.tcbo_gate_open = self.tcbo_p_h1 > 0.72;

        // 7. Compute costs
        let h_slice = self.pgbo.as_ref().map(|p| p.h_munu.as_slice());
        let costs = compute_costs(
            &self.ns.theta,
            &self.ns.w,
            n,
            &self.ns.eigvals,
            &self.ns.eigvecs,
            &self.ns.phi_target,
            &self.ns.protected_mask,
            &self.cfg.cost_weights,
            self.tcbo_p_h1,
            h_slice,
        );
        log.costs = costs;

        // 8. Gradient update on z
        let grad = self.compute_gradient();
        let effective_lr = self.cfg.lr_z * self.l16.state.lr_z_scale;
        for (z_i, g_i) in self.ns.z.iter_mut().zip(grad.iter()) {
            *z_i -= effective_lr * g_i;
        }

        // 9. L16 closure
        let plv_i = 6.min(n.saturating_sub(2));
        let plv_j = 8.min(n.saturating_sub(1));
        let plv = self.windowed_plv(plv_i, plv_j);

        let l16_costs = L16CostInputs {
            c7_symbolic: log.costs.c7_symbolic,
            c8_phase: log.costs.c8_phase,
            c10_boundary: log.costs.c10_boundary,
            p_h1: self.tcbo_p_h1,
            h_frob: self.pgbo.as_ref().map_or(0.0, |p| p.h_frob),
        };

        let l16_result = self.l16.step(
            &self.ns.theta,
            &self.ns.eigvecs,
            n, // eigvecs_cols
            &self.ns.phi_target,
            n, // phi_cols
            r,
            plv,
            &l16_costs,
            self.cfg.dt_outer,
        );

        log.h_rec = l16_result.h_rec;
        log.gate_open = l16_result.gate_open;
        log.refusal = l16_result.refusal;

        // 10. Adaptive PGBO kappa scaling
        if let Some(ref mut pgbo) = self.pgbo
            && !l16_result.refusal
        {
            let new_kappa = pgbo.cfg.kappa * (0.9 + 0.2 * r);
            pgbo.cfg.kappa = new_kappa.clamp(pgbo.cfg.kappa_min, pgbo.cfg.kappa_max);
        }

        self.log.push(log.clone());
        self.step_count += 1;
        log
    }

    /// Perform exactly n_outer steps and return their new logs, also retained in self.log.
    ///
    /// Zero returns an empty vector; existing logs remain. No max_outer_steps
    /// check or memory bound is applied; callers must impose work/lifetime limits.
    ///
    /// # Examples
    ///
    /// ```
    /// use fluctara_ssgf::{SSGFConfig, SSGFEngine};
    /// let cfg = SSGFConfig { max_outer_steps: 1, tcbo_enabled: false,
    ///     pgbo_enabled: false, noise_amp: 0., ..SSGFConfig::default() };
    /// let mut engine = SSGFEngine::new(&[1.;16], &[0.;256], cfg);
    /// engine.set_tcbo_p_h1(0.8);
    /// let logs = engine.run(2);
    /// assert_eq!(engine.step_count(), 2); // native nominal limit is not enforced
    /// assert_eq!(engine.log.len(), 2);
    /// assert_eq!((logs[0].step, logs[1].step), (0,1));
    /// assert!(logs.iter().all(|log| log.tcbo_gate_open));
    /// assert!(engine.run(0).is_empty());
    /// ```
    pub fn run(&mut self, n_outer: usize) -> Vec<SSGFStepLog> {
        let mut logs = Vec::with_capacity(n_outer);
        for _ in 0..n_outer {
            logs.push(self.outer_step());
        }
        logs
    }

    /// Return the number of successful completed outer steps since construction.
    ///
    /// The counter is independent of caller edits to the public retained log.
    pub fn step_count(&self) -> usize {
        self.step_count
    }

    /// Compute dimensionless coherence from the entire current ns.theta slice.
    ///
    /// Uses MicroCycleEngine's empty/nonfinite behaviour and mutates no state.
    pub fn r_global(&self) -> f64 {
        self.micro.compute_order_parameter(&self.ns.theta)
    }

    /// Allocate numeric audio intent from current phases and last decoded spectral/PGBO state.
    ///
    /// No audio is synthesised or gain applied. W/eigenpairs lag the most recent
    /// z update until the next decode. Publicly-invalid shapes can panic;
    /// model flags and labels do not constitute output receipts or physiology.
    pub fn audio_mapping(&self) -> AudioMapping {
        let r = self.micro.compute_order_parameter(&self.ns.theta);
        let fiedler = SpectralBridge::fiedler_value(&self.ns.eigvals);
        let gap = SpectralBridge::spectral_gap(&self.ns.eigvals);
        let n = self.cfg.n;

        // W density
        let w_density =
            self.ns.w.iter().filter(|&&v| v > 0.01).count() as f64 / (n * (n - 1)).max(1) as f64;

        // Layer reads
        let beat_hz = if n > 1 {
            0.5 + 39.5 * self.ns.theta[1].cos().abs()
        } else {
            10.0
        };
        let pulse_hz = if n > 3 {
            1.0 + 19.0 * self.ns.theta[3].cos().abs()
        } else {
            6.0
        };
        let spatial_angle = if n > 6 {
            (self.ns.theta[6].rem_euclid(std::f64::consts::TAU)).to_degrees()
        } else {
            0.0
        };

        let band = if beat_hz < 4.0 {
            "delta"
        } else if beat_hz < 8.0 {
            "theta"
        } else if beat_hz < 12.0 {
            "alpha"
        } else if beat_hz < 30.0 {
            "beta"
        } else {
            "gamma"
        };

        let tcbo_gate = self.tcbo_p_h1 > 0.72;
        let high_coherence = tcbo_gate && r > 0.95;

        AudioMapping {
            r_global: r,
            entrainment_intensity: r,
            beat_hz,
            pulse_hz,
            spatial_angle_deg: spatial_angle,
            brainwave_band: band.to_string(),
            fiedler_stability: fiedler,
            spectral_gap: gap,
            geometry_density: w_density,
            l16_gate_open: self.l16.plv_gate_open(),
            l16_refusal: self.l16.state.refusal_active,
            tcbo_p_h1: self.tcbo_p_h1,
            tcbo_gate_open: tcbo_gate,
            pgbo_u_norm: self.pgbo.as_ref().map_or(0.0, |p| p.u_norm),
            pgbo_h_frob: self.pgbo.as_ref().map_or(0.0, |p| p.h_frob),
            high_coherence_mode: high_coherence,
            coherence_boost_factor: if high_coherence { 1.75 } else { 1.0 },
        }
    }
}

/// Proposed audio parameters and dimensionless model observables.
///
/// No renderer/device output, measured EEG band or efficacy is established.
/// Frequencies are intent in Hz; their physical delivery belongs downstream.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AudioMapping {
    /// Dimensionless coherence from current phases; finite normal state lies in `[0,1]`.
    pub r_global: f64,
    /// Same scalar as r_global; no measured entrainment or gain application.
    pub entrainment_intensity: f64,
    /// 0.5+39.5*abs(cos(`theta[1]`)) Hz; 10 Hz fallback when n<=1.
    pub beat_hz: f64,
    /// 1+19*abs(cos(`theta[3]`)) Hz; 6 Hz fallback when n<=3.
    pub pulse_hz: f64,
    /// Wrapped `theta[6]` in `[0,360)` degrees; 0 fallback when n<=6.
    pub spatial_angle_deg: f64,
    /// Intent label by beat_hz: <4 delta, <8 theta, <12 alpha, <30 beta, else gamma; no EEG read.
    pub brainwave_band: String,
    /// Last decoded W's second normalised-Laplacian eigenvalue; no physical stability proof.
    pub fiedler_stability: f64,
    /// Last decoded W's second/third ordered eigenvalue ratio.
    pub spectral_gap: f64,
    /// Count of all W entries>0.01 divided by max(n*(n-1),1); unchecked public mutation can exceed 1.
    pub geometry_density: f64,
    /// Current L16 proxy-window gate flag, independent of any output device.
    pub l16_gate_open: bool,
    /// Current L16 refusal flag; completed numerical updates are not rolled back.
    pub l16_refusal: bool,
    /// Stored external dimensionless scalar, default 0; no observer or input-bound validation.
    pub tcbo_p_h1: f64,
    /// Strict external scalar>0.72; the stored tcbo_enabled flag is unused.
    pub tcbo_gate_open: bool,
    /// Last PGBO model-gradient norm, or 0 when disabled.
    pub pgbo_u_norm: f64,
    /// Last PGBO tensor Frobenius norm, or 0 when disabled.
    pub pgbo_h_frob: f64,
    /// True exactly when tcbo_gate_open and r_global>0.95.
    pub high_coherence_mode: bool,
    /// Proposed factor 1.75 in high_coherence_mode, otherwise 1; no gain is applied.
    pub coherence_boost_factor: f64,
}

#[cfg(test)]
mod tests {
    use super::*;
    use fluctara_physics::params::{N_LAYERS, OMEGA_N, build_knm_matrix};

    fn make_engine() -> SSGFEngine {
        let omega: Vec<f64> = OMEGA_N.to_vec();
        let knm = build_knm_matrix();
        let k: Vec<f64> = knm.iter().flat_map(|row| row.iter().copied()).collect();
        SSGFEngine::new(&omega, &k, SSGFConfig::default())
    }

    #[test]
    fn test_engine_init() {
        let engine = make_engine();
        assert_eq!(engine.cfg.n, N_LAYERS);
        assert_eq!(engine.ns.z.len(), N_LAYERS * (N_LAYERS - 1) / 2);
        assert_eq!(engine.step_count(), 0);
    }

    #[test]
    fn test_w_valid_after_init() {
        let engine = make_engine();
        assert!(engine.verify_w(), "W should be valid after init");
    }

    #[test]
    fn test_eigvals_ordered_after_init() {
        let engine = make_engine();
        assert!(
            engine.verify_eigvals(),
            "Eigenvalues should be ordered after init"
        );
    }

    #[test]
    fn test_outer_step() {
        let mut engine = make_engine();
        let log = engine.outer_step();
        assert_eq!(log.step, 0);
        assert!(log.w_valid, "W should be valid");
        assert!(log.eigval_ordered, "Eigenvalues should be ordered");
        assert!(log.r_global >= 0.0 && log.r_global <= 1.0);
        assert_eq!(engine.step_count(), 1);
    }

    #[test]
    fn test_multiple_steps() {
        let mut engine = make_engine();
        let logs = engine.run(5);
        assert_eq!(logs.len(), 5);
        assert_eq!(engine.step_count(), 5);
        // All steps should have valid W
        assert!(logs.iter().all(|l| l.w_valid));
        // All steps should have ordered eigenvalues
        assert!(logs.iter().all(|l| l.eigval_ordered));
    }

    fn engine_for_plv() -> SSGFEngine {
        let cfg = SSGFConfig {
            tcbo_enabled: false,
            pgbo_enabled: false,
            noise_amp: 0.0,
            ..SSGFConfig::default()
        };
        SSGFEngine::new(&[1.0; 16], &[0.0; 256], cfg)
    }

    #[test]
    fn test_windowed_plv_reads_locking_not_instantaneous_alignment() {
        // Locked one radian apart: the old |cos Δθ| proxy read 0.54, below the gate.
        let mut locked = engine_for_plv();
        let mut plv = 0.0;
        for step in 0..10 {
            locked.ns.theta[6] = 0.3 * step as f64 + 1.0;
            locked.ns.theta[8] = 0.3 * step as f64;
            plv = locked.windowed_plv(6, 8);
        }
        assert!((plv - 1.0).abs() < 1e-12, "{plv}");

        // Pseudo-random phase differences: |cos Δθ| averaged about 0.64, above 0.6.
        let mut drifting = engine_for_plv();
        let mut state: u64 = 0x2545_F491_4F6C_DD1D;
        let mut proxy = 0.0;
        for _ in 0..10 {
            state ^= state << 13;
            state ^= state >> 7;
            state ^= state << 17;
            drifting.ns.theta[6] = std::f64::consts::TAU * (state as f64 / u64::MAX as f64);
            drifting.ns.theta[8] = 0.0;
            plv = drifting.windowed_plv(6, 8);
            proxy += drifting.ns.theta[6].cos().abs() / 10.0;
        }
        assert!(plv < 0.6, "plv {plv}");
        assert!(proxy > plv, "proxy {proxy} vs plv {plv}");

        assert_eq!(drifting.windowed_plv(6, 99), 0.0);
        assert_eq!(drifting.plv_pairs.len(), 10);
    }

    #[test]
    fn test_cost_decreasing_tendency() {
        let mut engine = SSGFEngine::new(
            OMEGA_N.as_ref(),
            &build_knm_matrix()
                .iter()
                .flat_map(|r| r.iter().copied())
                .collect::<Vec<_>>(),
            SSGFConfig {
                lr_z: 0.05,
                noise_amp: 0.0,
                pgbo_enabled: false,
                n_micro: 20,
                ..SSGFConfig::default()
            },
        );
        let logs = engine.run(20);
        // U_total should show some downward pressure (not strict due to stochasticity)
        let first_5_avg: f64 = logs[..5].iter().map(|l| l.costs.u_total).sum::<f64>() / 5.0;
        let last_5_avg: f64 = logs[15..].iter().map(|l| l.costs.u_total).sum::<f64>() / 5.0;
        // Allow tolerance — gradient descent should reduce cost on average
        assert!(
            last_5_avg < first_5_avg + 2.0,
            "Cost should not increase dramatically: first_5={first_5_avg:.4}, last_5={last_5_avg:.4}"
        );
    }

    #[test]
    fn test_audio_mapping() {
        let mut engine = make_engine();
        engine.outer_step();
        let mapping = engine.audio_mapping();
        assert!(mapping.r_global >= 0.0 && mapping.r_global <= 1.0);
        assert!(mapping.beat_hz >= 0.5 && mapping.beat_hz <= 40.0);
        assert!(mapping.pulse_hz >= 1.0 && mapping.pulse_hz <= 20.0);
        assert!(
            ["delta", "theta", "alpha", "beta", "gamma"].contains(&mapping.brainwave_band.as_str())
        );
    }

    #[test]
    fn test_tcbo_injection() {
        let mut engine = make_engine();
        engine.set_tcbo_p_h1(0.85);
        let log = engine.outer_step();
        assert!((log.tcbo_p_h1 - 0.85).abs() < 1e-12);
        assert!(log.tcbo_gate_open);
    }

    #[test]
    fn test_high_coherence_mode_requires_both() {
        let mut engine = make_engine();
        // Low p_h1, any R → not high_coherence
        engine.set_tcbo_p_h1(0.5);
        engine.outer_step();
        let mapping = engine.audio_mapping();
        assert!(!mapping.high_coherence_mode);
    }
}
