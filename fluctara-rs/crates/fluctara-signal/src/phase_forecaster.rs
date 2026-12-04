// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Causal State-Space Harmonic Oscillator Phase Forecaster (SSPE) & Burg AR(p)

//! Causal phase forecasting and posterior phase-uncertainty quantification for closed-loop
//! neural and autonomic oscillations.
//!
//! # Models
//!
//! 1. **State-Space Phase Estimator ([`SspePhaseForecaster`]):**
//!    Implements the complex harmonic-oscillator linear-Gaussian state-space model of
//!    Matsuda & Komaki (*Neural Computation* 29(11):3014–3038, 2017) and Wodeyar et al.
//!    (*eLife* 10:e68803, 2021):
//!    $$\mathbf{x}_t = a R(\omega \Delta t)\mathbf{x}_{t-1} + \mathbf{w}_t, \qquad
//!      \mathbf{w}_t \sim \mathcal{N}(\mathbf{0}, \sigma_q^2 I_2),$$
//!    $$y_t = \begin{bmatrix}1 & 0\end{bmatrix}\mathbf{x}_t + v_t, \qquad
//!      v_t \sim \mathcal{N}(0, \sigma_v^2),$$
//!    where $\omega = 2\pi f_0\ \text{rad}\cdot\text{s}^{-1}$, $\Delta t = 1/f_s\ \text{s}$,
//!    and $a \in (0, 1)$ controls narrowband damping. Covariance updates use the numerically
//!    stable **Joseph stabilised form**
//!    $$P_{t|t} = (I - K_t H)P_{t|t-1}(I - K_t H)^\top + K_t R K_t^\top$$
//!    followed by exact symmetrisation so $P_{t|t}$ stays symmetric positive definite across
//!    long sessions. Forward predictions over arbitrary non-negative lookahead $\tau\ \text{s}$
//!    propagate both mean and covariance in closed form and compute the projected-normal
//!    expected resultant length $R$, circular variance $V = 1 - R \in [0, 1]$, and circular phase
//!    variance $\sigma_\phi^2 = -2 \ln R\ \text{rad}^2$ (Mardia & Jupp, *Directional Statistics*,
//!    2000, §3.5.6; Abramowitz & Stegun, §9.8). That Bessel formula is exact for an isotropic
//!    Gaussian covariance $P = \sigma^2 I_2$; for anisotropic Kalman posteriors the estimator
//!    projects $P$ onto the tangent unit vector $\mathbf{u}_\theta$ ($\sigma_\perp^2 = \mathbf{u}_\theta^\top P \mathbf{u}_\theta$)
//!    as a fast analytical approximation.
//!    By default ([`SspeScaleMode::AdaptiveRms`]), incoming samples are causally normalised by a
//!    2-second running RMS estimate so `process_noise_var` and `observation_noise_var` act as
//!    dimensionless ratios to input variance and the phase-uncertainty gate behaves identically
//!    across volt (`1e-5 V`), unit (`1.0`), and microvolt (`50 uV`) scales. Callers supplying
//!    EM-fitted or known physical noise variances may select [`SspeScaleMode::FixedUnits`] (noting
//!    that fixed-unit calibration is sensitive to misspecified `observation_noise_var`).
//! 2. **Causal Burg Maximum-Entropy AR(p) Predictor ([`BurgArPredictor`]):**
//!    Implements Burg's lattice reflection-coefficient estimator ($1 \le p \le 24$; Burg 1967;
//!    Andersen 1974; Marple 1987) with strictly bounded reflection coefficients $|k_m| < 1$,
//!    guaranteeing all AR poles stay inside the unit circle for stable broadband cross-validation.
//!
//! # Determinism & Real-Time Safety
//!
//! All transcendental operations use `libm` directly for IEEE-754 bit identity across `x86_64`
//! and `wasm32`, and steady-state updates perform zero heap allocations.
//!
//! # Scientific Boundaries
//!
//! Phase estimates, forecasts, and circular variances are statistical signal properties under
//! the stated linear-Gaussian or autoregressive model; they do not establish clinical state,
//! diagnosis, or physiological entrainment.

#![forbid(unsafe_code)]

use core::f64::consts::{FRAC_PI_2, PI, TAU};

use serde::{Deserialize, Serialize};
use thiserror::Error;

/// Minimum admitted sampling frequency in hertz.
pub const FORECASTER_MIN_SAMPLE_RATE_HZ: f64 = 1.0;

/// Maximum admitted sampling frequency in hertz.
pub const FORECASTER_MAX_SAMPLE_RATE_HZ: f64 = 4_000.0;

/// Maximum autoregressive model order supported by [`BurgArPredictor`].
pub const MAX_BURG_ORDER: usize = 24;

/// Maximum causal sliding window length (samples) supported by [`BurgArPredictor`].
pub const MAX_BURG_WINDOW: usize = 512;

/// Strict upper bound on Burg reflection coefficient magnitude guaranteeing all poles inside the unit circle.
pub const MAX_BURG_REFLECTION_ABS: f64 = 1.0 - 1.0e-9;

/// Default circular phase-variance ceiling ($\text{rad}^2$) corresponding to $\pi/6\ \text{rad}$ ($30^\circ$).
pub const DEFAULT_MAX_PHASE_VARIANCE_RAD2: f64 = (PI / 6.0) * (PI / 6.0);

/// Physical RMS noise floor under [`SspeScaleMode::AdaptiveRms`] preventing sub-nanovolt
/// electrode-disconnect or rounding residuals (`~1e-12`) from being amplified back to unit scale.
pub const ADAPTIVE_RMS_NOISE_FLOOR: f64 = 1.0e-9;

/// Floor on resultant length $R$ used when computing $-2 \ln R$ near pure noise.
const MIN_RESULTANT_LENGTH: f64 = 1.0e-12;

/// Errors returned when constructing or driving [`SspePhaseForecaster`] or [`BurgArPredictor`].
#[derive(Debug, Error, Clone, PartialEq)]
pub enum PhaseForecasterError {
    /// Sampling rate is non-finite or outside `[1.0, 4000.0]` Hz.
    #[error("sample_rate_hz must be finite and within [1.0, 4000.0] Hz, got {0}")]
    InvalidSampleRate(f64),
    /// Oscillator centre frequency is non-finite, non-positive, or exceeds `0.45 * sample_rate_hz`.
    #[error("center_hz must be finite and within (0.0, 0.45 * sample_rate_hz], got {0}")]
    InvalidCenterFrequency(f64),
    /// State-space damping factor $a$ is non-finite or outside `(0.0, 1.0)`.
    #[error("damping_a must be finite and strictly inside (0.0, 1.0), got {0}")]
    InvalidDamping(f64),
    /// Process, observation, or initial covariance parameter is non-finite or non-positive.
    #[error("{name} must be finite and strictly positive, got {value}")]
    InvalidVariance {
        /// Parameter identifier.
        name: &'static str,
        /// Rejected value.
        value: f64,
    },
    /// Observed scalar sample or forecast horizon is non-finite or negative where forbidden.
    #[error("{name} must be finite and valid, got {value}")]
    InvalidInput {
        /// Argument identifier.
        name: &'static str,
        /// Rejected value.
        value: f64,
    },
    /// Burg AR order or window length violates `1 <= order <= 24` and `order + 2 <= window <= 512`.
    #[error("invalid Burg AR dimensions: order={order} (1..=24), window={window} (order+2..=512)")]
    InvalidBurgDimensions {
        /// Requested AR order $p$.
        order: usize,
        /// Requested sliding window length $N$.
        window: usize,
    },
    /// Caller requested an operation before enough causal samples had been ingested.
    #[error("insufficient samples ingested: have {have}, need at least {need}")]
    InsufficientSamples {
        /// Number of samples currently buffered.
        have: usize,
        /// Minimum samples required.
        need: usize,
    },
}

/// Input amplitude scaling policy for [`SspePhaseForecaster`].
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
pub enum SspeScaleMode {
    /// Causally normalise incoming samples by a 2-second running RMS estimate before the Kalman
    /// step (`process_noise_var` and `observation_noise_var` are dimensionless ratios to total
    /// input variance). Phase estimates and circular variances are strictly invariant to input
    /// units (V, dimensionless, or µV), while reported amplitudes and state covariances are
    /// scaled back into physical input units.
    #[default]
    AdaptiveRms,
    /// Feed raw input samples directly into the Kalman filter with `process_noise_var`,
    /// `observation_noise_var`, and `initial_cov` expressed in squared physical input units
    /// (for EM-fitted or known generative-model parameters).
    FixedUnits,
}

/// Configuration for [`SspePhaseForecaster`].
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct SspeConfig {
    /// Sampling rate $f_s$ in hertz (`1.0..=4000.0`).
    pub sample_rate_hz: f64,
    /// Target narrowband oscillation centre frequency $f_0$ in hertz (`0 < f_0 <= 0.45 * f_s`).
    pub center_hz: f64,
    /// Discrete-time radial damping factor $a \in (0, 1)$ per sample (e.g. `0.996`).
    pub damping_a: f64,
    /// Isotropic process-noise variance $\sigma_q^2 > 0$ (dimensionless ratio to running input
    /// variance under [`SspeScaleMode::AdaptiveRms`], or squared signal units under
    /// [`SspeScaleMode::FixedUnits`]).
    pub process_noise_var: f64,
    /// Scalar observation-noise variance $\sigma_v^2 > 0$ (dimensionless ratio to running input
    /// variance under [`SspeScaleMode::AdaptiveRms`], or squared signal units under
    /// [`SspeScaleMode::FixedUnits`]).
    pub observation_noise_var: f64,
    /// Initial isotropic state covariance diagonal $P_{0,00} = P_{0,11} > 0$.
    pub initial_cov: f64,
    /// Input amplitude scaling policy (defaults to [`SspeScaleMode::AdaptiveRms`] for
    /// unit-independent phase-uncertainty gating).
    #[serde(default)]
    pub scale_mode: SspeScaleMode,
}

impl SspeConfig {
    /// Construct a validated unit-independent default configuration for a narrowband rhythm at
    /// `center_hz` and `sample_rate_hz`.
    ///
    /// Uses [`SspeScaleMode::AdaptiveRms`] with dimensionless ratios `damping_a = 0.996`,
    /// `process_noise_var = 1.0e-3`, `observation_noise_var = 2.0`, and `initial_cov = 1.0`,
    /// holding pure broadband noise and admitting narrowband oscillations identically across
    /// volt (`1e-5 V`), unit, and microvolt (`50 uV`) scales.
    ///
    /// # Errors
    ///
    /// Returns [`PhaseForecasterError`] if `sample_rate_hz` or `center_hz` is out of bounds.
    pub fn narrowband(sample_rate_hz: f64, center_hz: f64) -> Result<Self, PhaseForecasterError> {
        let cfg = Self {
            sample_rate_hz,
            center_hz,
            damping_a: 0.996,
            process_noise_var: 1.0e-3,
            observation_noise_var: 2.0,
            initial_cov: 1.0,
            scale_mode: SspeScaleMode::AdaptiveRms,
        };
        cfg.validate()?;
        Ok(cfg)
    }

    /// Construct a validated [`SspeScaleMode::FixedUnits`] configuration with explicit physical-unit
    /// variances `(process_noise_var, observation_noise_var, initial_cov)`.
    ///
    /// # Errors
    ///
    /// Returns [`PhaseForecasterError`] on any non-finite or out-of-range parameter.
    pub fn fixed_units(
        sample_rate_hz: f64,
        center_hz: f64,
        damping_a: f64,
        process_noise_var: f64,
        observation_noise_var: f64,
        initial_cov: f64,
    ) -> Result<Self, PhaseForecasterError> {
        let cfg = Self {
            sample_rate_hz,
            center_hz,
            damping_a,
            process_noise_var,
            observation_noise_var,
            initial_cov,
            scale_mode: SspeScaleMode::FixedUnits,
        };
        cfg.validate()?;
        Ok(cfg)
    }

    /// Validate all fields of [`SspeConfig`].
    ///
    /// # Errors
    ///
    /// Returns [`PhaseForecasterError`] on any non-finite or out-of-range parameter.
    pub fn validate(&self) -> Result<(), PhaseForecasterError> {
        if !self.sample_rate_hz.is_finite()
            || !(FORECASTER_MIN_SAMPLE_RATE_HZ..=FORECASTER_MAX_SAMPLE_RATE_HZ)
                .contains(&self.sample_rate_hz)
        {
            return Err(PhaseForecasterError::InvalidSampleRate(self.sample_rate_hz));
        }
        let max_f = 0.45 * self.sample_rate_hz;
        if !self.center_hz.is_finite() || self.center_hz <= 0.0 || self.center_hz > max_f {
            return Err(PhaseForecasterError::InvalidCenterFrequency(self.center_hz));
        }
        if !self.damping_a.is_finite() || self.damping_a <= 0.0 || self.damping_a >= 1.0 {
            return Err(PhaseForecasterError::InvalidDamping(self.damping_a));
        }
        if !self.process_noise_var.is_finite() || self.process_noise_var <= 0.0 {
            return Err(PhaseForecasterError::InvalidVariance {
                name: "process_noise_var",
                value: self.process_noise_var,
            });
        }
        if !self.observation_noise_var.is_finite() || self.observation_noise_var <= 0.0 {
            return Err(PhaseForecasterError::InvalidVariance {
                name: "observation_noise_var",
                value: self.observation_noise_var,
            });
        }
        if !self.initial_cov.is_finite() || self.initial_cov <= 0.0 {
            return Err(PhaseForecasterError::InvalidVariance {
                name: "initial_cov",
                value: self.initial_cov,
            });
        }
        Ok(())
    }
}

/// Filtered posterior estimate or multi-step forward forecast produced by [`SspePhaseForecaster`].
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct SspePhaseForecast {
    /// Lookahead horizon $\tau$ in seconds (`0.0` for current filtered estimate).
    pub horizon_s: f64,
    /// Predicted analytic phase $\hat\phi(t + \tau) \in [0, 2\pi)$ in radians.
    pub predicted_phase_rad: f64,
    /// Predicted analytic envelope amplitude $\hat r(t + \tau) = \|\hat{\mathbf{x}}(t+\tau)\|_2$.
    pub predicted_amplitude: f64,
    /// Projected-normal expected resultant length $R \in [0, 1]$.
    pub resultant_length: f64,
    /// Projected-normal circular variance $V = 1 - R \in [0, 1]$.
    pub circular_variance: f64,
    /// Analytical circular phase standard deviation $s_\phi = \sqrt{-2 \ln R}$ in radians.
    pub phase_std_rad: f64,
    /// Analytical circular phase variance $\sigma_\phi^2 = -2 \ln R$ in $\text{rad}^2$.
    pub phase_variance_rad2: f64,
    /// Tangential Cartesian covariance $\sigma_\perp^2 = \mathbf{u}_\theta^\top P \mathbf{u}_\theta$.
    pub tangential_variance: f64,
    /// Posterior/forecast analytic state mean $[\hat x_1, \hat x_2]$.
    pub state_mean: [f64; 2],
    /// Symmetric posterior/forecast $2\times 2$ state covariance `[[p00, p01], [p01, p11]]`.
    pub state_cov: [[f64; 2]; 2],
}

/// Causal complex harmonic-oscillator Kalman filter (State-Space Phase Estimator, SSPE).
///
/// Implements Matsuda & Komaki (2017) / Wodeyar et al. (*eLife*, 2021) with exact $2\times 2$
/// rotation transition, Joseph-form covariance updates, and projected-normal posterior
/// phase-uncertainty quantification (exact for isotropic covariance $P = \sigma^2 I_2$;
/// tangential-projection approximation for anisotropic posteriors). Performs zero heap allocations.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SspePhaseForecaster {
    config: SspeConfig,
    omega_rad_s: f64,
    f00: f64,
    f01: f64,
    f10: f64,
    f11: f64,
    x0: f64,
    x1: f64,
    p00: f64,
    p01: f64,
    p11: f64,
    rms_alpha: f64,
    running_ms: f64,
    rms_scale: f64,
    sample_count: u64,
}

impl SspePhaseForecaster {
    /// Create a new [`SspePhaseForecaster`] from validated [`SspeConfig`].
    ///
    /// # Errors
    ///
    /// Returns [`PhaseForecasterError`] if any configuration parameter is invalid.
    pub fn new(config: SspeConfig) -> Result<Self, PhaseForecasterError> {
        config.validate()?;
        let omega_rad_s = TAU * config.center_hz;
        let dtheta = omega_rad_s / config.sample_rate_hz;
        let (sw, cw) = libm::sincos(dtheta);
        let a = config.damping_a;
        let rms_alpha = 1.0 - libm::exp(-1.0 / (2.0 * config.sample_rate_hz));
        Ok(Self {
            config,
            omega_rad_s,
            f00: a * cw,
            f01: -a * sw,
            f10: a * sw,
            f11: a * cw,
            x0: 0.0,
            x1: 0.0,
            p00: config.initial_cov,
            p01: 0.0,
            p11: config.initial_cov,
            rms_alpha,
            running_ms: 0.0,
            rms_scale: 1.0,
            sample_count: 0,
        })
    }

    /// Return the immutable [`SspeConfig`] of this forecaster.
    #[must_use]
    pub const fn config(&self) -> SspeConfig {
        self.config
    }

    /// Return the nominal angular frequency $\omega = 2\pi f_0$ in $\text{rad}\cdot\text{s}^{-1}$.
    #[must_use]
    pub const fn omega_rad_s(&self) -> f64 {
        self.omega_rad_s
    }

    /// Return the number of samples ingested since construction or the last [`Self::reset`].
    #[must_use]
    pub const fn sample_count(&self) -> u64 {
        self.sample_count
    }

    /// Return the active output amplitude scale (`1.0` under [`SspeScaleMode::FixedUnits`],
    /// causal running RMS under [`SspeScaleMode::AdaptiveRms`]).
    #[must_use]
    pub const fn current_rms_scale(&self) -> f64 {
        self.rms_scale
    }

    /// Reset state mean to zero, running RMS tracker, and state covariance to `initial_cov * I_2`.
    pub fn reset(&mut self) {
        self.x0 = 0.0;
        self.x1 = 0.0;
        self.p00 = self.config.initial_cov;
        self.p01 = 0.0;
        self.p11 = self.config.initial_cov;
        self.running_ms = 0.0;
        self.rms_scale = 1.0;
        self.sample_count = 0;
    }

    /// Ingest one real-valued causal sensor sample using the Joseph-stabilised Kalman update.
    ///
    /// # Errors
    ///
    /// Returns [`PhaseForecasterError::InvalidInput`] if `sample` is non-finite.
    pub fn update(&mut self, sample: f64) -> Result<SspePhaseForecast, PhaseForecasterError> {
        if !sample.is_finite() {
            return Err(PhaseForecasterError::InvalidInput {
                name: "sample",
                value: sample,
            });
        }

        let next_count = self.sample_count.saturating_add(1);
        let (y_in, out_scale) = match self.config.scale_mode {
            SspeScaleMode::AdaptiveRms => {
                let prev_scale = self.rms_scale;
                let w_eff = self.rms_alpha.max(1.0 / (next_count as f64));
                let rms = if libm::fabs(sample) <= 1.0e150 {
                    self.running_ms = (1.0 - w_eff) * self.running_ms + w_eff * (sample * sample);
                    libm::sqrt(self.running_ms)
                } else {
                    let prev_rms = libm::sqrt(self.running_ms.max(0.0));
                    let next_rms = libm::hypot(
                        libm::sqrt((1.0 - w_eff).max(0.0)) * prev_rms,
                        libm::sqrt(w_eff) * libm::fabs(sample),
                    );
                    self.running_ms = (next_rms * next_rms).min(f64::MAX);
                    next_rms
                };
                let eff_rms = rms.max(ADAPTIVE_RMS_NOISE_FLOOR);
                if self.sample_count > 0 && prev_scale > 0.0 && prev_scale != eff_rms {
                    let ratio = prev_scale / eff_rms;
                    self.x0 *= ratio;
                    self.x1 *= ratio;
                    if ratio > 1.0 {
                        // When the normalising scale contracts on signal drop, propagate the
                        // upward basis transform into P so Kalman gain increases rather than
                        // letting the rescaled state amplify under silence.
                        let r2 = (ratio * ratio).min(1.0e12);
                        self.p00 = (self.p00 * r2).min(1.0e12);
                        self.p01 = (self.p01 * r2).clamp(-1.0e12, 1.0e12);
                        self.p11 = (self.p11 * r2).min(1.0e12);
                    }
                }
                self.rms_scale = eff_rms;
                let y = sample / eff_rms;
                (y, eff_rms)
            }
            SspeScaleMode::FixedUnits => (sample, 1.0),
        };

        // 1. Time update (predict): x_{t|t-1} = F x_{t-1|t-1}, P_{t|t-1} = F P F^T + Q
        let xp0 = self.f00 * self.x0 + self.f01 * self.x1;
        let xp1 = self.f10 * self.x0 + self.f11 * self.x1;

        let fp00 = self.f00 * self.p00 + self.f01 * self.p01;
        let fp01 = self.f00 * self.p01 + self.f01 * self.p11;
        let fp10 = self.f10 * self.p00 + self.f11 * self.p01;
        let fp11 = self.f10 * self.p01 + self.f11 * self.p11;

        let q = self.config.process_noise_var;
        let pp00 = (fp00 * self.f00 + fp01 * self.f01 + q).max(1.0e-18);
        let pp01_a = fp00 * self.f10 + fp01 * self.f11;
        let pp10_a = fp10 * self.f00 + fp11 * self.f01;
        let pp01 = 0.5 * (pp01_a + pp10_a);
        let pp11 = (fp10 * self.f10 + fp11 * self.f11 + q).max(1.0e-18);

        // 2. Measurement update with H = [1, 0], R = observation_noise_var
        let r_meas = self.config.observation_noise_var;
        let s_innov = pp00 + r_meas;
        let k0 = pp00 / s_innov;
        let k1 = pp01 / s_innov;
        let innov = y_in - xp0;

        self.x0 = xp0 + k0 * innov;
        self.x1 = xp1 + k1 * innov;

        // 3. Joseph stabilised covariance update:
        //    P_{t|t} = (I - K H) P_{t|t-1} (I - K H)^T + K R K^T
        //    with M = I - K H = [[1 - k0, 0], [-k1, 1]]
        let m00 = 1.0 - k0;
        let m10 = -k1;

        let mp00 = m00 * pp00;
        let mp01 = m00 * pp01;
        let mp10 = m10 * pp00 + pp01;
        let mp11 = m10 * pp01 + pp11;

        let p00_next = (mp00 * m00 + k0 * r_meas * k0).max(1.0e-18);
        let p01_next_a = mp00 * m10 + mp01 + k0 * r_meas * k1;
        let p10_next_a = mp10 * m00 + k1 * r_meas * k0;
        let p01_next = 0.5 * (p01_next_a + p10_next_a);
        let p11_next = (mp10 * m10 + mp11 + k1 * r_meas * k1).max(1.0e-18);

        // Enforce strict Cauchy-Schwarz symmetry bound |p01| <= sqrt(p00 * p11).
        let max_offdiag = libm::sqrt(p00_next * p11_next) * (1.0 - 1.0e-15);
        self.p00 = p00_next;
        self.p01 = p01_next.max(-max_offdiag).min(max_offdiag);
        self.p11 = p11_next;
        self.sample_count = next_count;

        Ok(build_forecast_scaled(
            0.0, self.x0, self.x1, self.p00, self.p01, self.p11, out_scale,
        ))
    }

    /// Ingest a contiguous slice of finite causal samples and return the final filtered estimate.
    ///
    /// # Errors
    ///
    /// Returns [`PhaseForecasterError::InsufficientSamples`] if `samples` is empty, or
    /// [`PhaseForecasterError::InvalidInput`] if any sample is non-finite.
    pub fn update_batch(
        &mut self,
        samples: &[f64],
    ) -> Result<SspePhaseForecast, PhaseForecasterError> {
        if samples.is_empty() {
            return Err(PhaseForecasterError::InsufficientSamples { have: 0, need: 1 });
        }
        let mut last = build_forecast_scaled(
            0.0,
            self.x0,
            self.x1,
            self.p00,
            self.p01,
            self.p11,
            self.out_scale(),
        );
        for &s in samples {
            last = self.update(s)?;
        }
        Ok(last)
    }

    #[inline]
    const fn out_scale(&self) -> f64 {
        match self.config.scale_mode {
            SspeScaleMode::AdaptiveRms => self.rms_scale,
            SspeScaleMode::FixedUnits => 1.0,
        }
    }

    /// Propagate the current posterior forward by `horizon_s` seconds ($\tau \ge 0$) in closed form.
    ///
    /// Because $F = a R(\omega \Delta t)$ is a scaled orthogonal rotation and $Q = \sigma_q^2 I_2$
    /// is isotropic, propagating $k = \tau f_s$ steps yields
    /// $$\hat{\mathbf{x}}(t+\tau) = a^k R(\omega \tau)\hat{\mathbf{x}}_{t|t},$$
    /// $$P(t+\tau) = a^{2k} R(\omega \tau)P_{t|t}R(\omega \tau)^\top
    ///   + \sigma_q^2 \frac{1 - a^{2k}}{1 - a^2} I_2.$$
    ///
    /// # Errors
    ///
    /// Returns [`PhaseForecasterError::InvalidInput`] if `horizon_s` is negative or non-finite.
    pub fn predict_horizon(
        &self,
        horizon_s: f64,
    ) -> Result<SspePhaseForecast, PhaseForecasterError> {
        if !horizon_s.is_finite() || horizon_s < 0.0 {
            return Err(PhaseForecasterError::InvalidInput {
                name: "horizon_s",
                value: horizon_s,
            });
        }
        let out_scale = self.out_scale();
        if horizon_s == 0.0 {
            return Ok(build_forecast_scaled(
                0.0, self.x0, self.x1, self.p00, self.p01, self.p11, out_scale,
            ));
        }

        let k = horizon_s * self.config.sample_rate_hz;
        let a = self.config.damping_a;
        let ak = libm::pow(a, k);
        let a2k = ak * ak;
        let one_minus_a2 = 1.0 - a * a;
        let q_prop = if one_minus_a2 > 1.0e-12 {
            self.config.process_noise_var * (1.0 - a2k) / one_minus_a2
        } else {
            self.config.process_noise_var * k
        };

        let (swt, cwt) = libm::sincos(self.omega_rad_s * horizon_s);
        let xf0 = ak * (cwt * self.x0 - swt * self.x1);
        let xf1 = ak * (swt * self.x0 + cwt * self.x1);

        // R(omega * tau) P R(omega * tau)^T
        let rp00 = cwt * self.p00 - swt * self.p01;
        let rp01 = cwt * self.p01 - swt * self.p11;
        let rp10 = swt * self.p00 + cwt * self.p01;
        let rp11 = swt * self.p01 + cwt * self.p11;

        let pf00 = (a2k * (rp00 * cwt - rp01 * swt) + q_prop).max(1.0e-18);
        let pf01_a = a2k * (rp00 * swt + rp01 * cwt);
        let pf10_a = a2k * (rp10 * cwt - rp11 * swt);
        let pf01 = 0.5 * (pf01_a + pf10_a);
        let pf11 = (a2k * (rp10 * swt + rp11 * cwt) + q_prop).max(1.0e-18);

        Ok(build_forecast_scaled(
            horizon_s, xf0, xf1, pf00, pf01, pf11, out_scale,
        ))
    }
}

/// Causal Burg maximum-entropy autoregressive predictor (`1 <= order <= 24`, `window <= 512`).
///
/// Estimates reflection coefficients $k_1, \dots, k_p$ with $|k_m| < 1$ from a fixed causal
/// sliding window, guaranteeing all AR poles lie strictly inside the unit circle (BIBO stable).
/// Uses fixed stack/inline scratch arrays for zero heap allocation during fitting and forecasting.
#[derive(Debug, Clone, PartialEq)]
pub struct BurgArPredictor {
    order: usize,
    window: usize,
    ring: [f64; MAX_BURG_WINDOW],
    ring_head: usize,
    ring_len: usize,
    ar_coeffs: [f64; MAX_BURG_ORDER],
    reflection_coeffs: [f64; MAX_BURG_ORDER],
    error_variance: f64,
    fitted: bool,
}

impl BurgArPredictor {
    /// Construct a causal [`BurgArPredictor`] with AR order `order` (`1..=24`) and sliding window
    /// length `window` (`order + 2..=512`).
    ///
    /// # Errors
    ///
    /// Returns [`PhaseForecasterError::InvalidBurgDimensions`] if dimensions are out of range.
    pub fn new(order: usize, window: usize) -> Result<Self, PhaseForecasterError> {
        if order == 0 || order > MAX_BURG_ORDER || window > MAX_BURG_WINDOW || window < order + 2 {
            return Err(PhaseForecasterError::InvalidBurgDimensions { order, window });
        }
        Ok(Self {
            order,
            window,
            ring: [0.0; MAX_BURG_WINDOW],
            ring_head: 0,
            ring_len: 0,
            ar_coeffs: [0.0; MAX_BURG_ORDER],
            reflection_coeffs: [0.0; MAX_BURG_ORDER],
            error_variance: 0.0,
            fitted: false,
        })
    }

    /// Return the configured AR order $p$.
    #[must_use]
    pub const fn order(&self) -> usize {
        self.order
    }

    /// Return the configured causal sliding window length $N$.
    #[must_use]
    pub const fn window(&self) -> usize {
        self.window
    }

    /// Return the number of samples currently stored in the causal ring buffer (`<= window`).
    #[must_use]
    pub const fn buffered_len(&self) -> usize {
        self.ring_len
    }

    /// Return whether [`Self::fit`] has been computed for the buffered history.
    #[must_use]
    pub const fn is_fitted(&self) -> bool {
        self.fitted
    }

    /// Return the fitted AR coefficients $a_1, \dots, a_p$ in the recursion
    /// `y_hat[n] = -sum(a_j * y[n - j], j = 1..p)`.
    #[must_use]
    pub fn coefficients(&self) -> &[f64] {
        &self.ar_coeffs[..self.order]
    }

    /// Return the fitted Burg reflection coefficients $k_1, \dots, k_p$ with $|k_m| < 1$.
    #[must_use]
    pub fn reflection_coefficients(&self) -> &[f64] {
        &self.reflection_coeffs[..self.order]
    }

    /// Return the estimated one-step prediction error variance $E_p \ge 0$.
    #[must_use]
    pub const fn prediction_error_variance(&self) -> f64 {
        self.error_variance
    }

    /// Clear all buffered samples and fitted parameters.
    pub fn reset(&mut self) {
        self.ring = [0.0; MAX_BURG_WINDOW];
        self.ring_head = 0;
        self.ring_len = 0;
        self.ar_coeffs = [0.0; MAX_BURG_ORDER];
        self.reflection_coeffs = [0.0; MAX_BURG_ORDER];
        self.error_variance = 0.0;
        self.fitted = false;
    }

    /// Push one causal sample into the sliding ring buffer.
    ///
    /// # Errors
    ///
    /// Returns [`PhaseForecasterError::InvalidInput`] if `sample` is non-finite.
    pub fn push_sample(&mut self, sample: f64) -> Result<(), PhaseForecasterError> {
        if !sample.is_finite() {
            return Err(PhaseForecasterError::InvalidInput {
                name: "sample",
                value: sample,
            });
        }
        self.ring[self.ring_head] = sample;
        self.ring_head = (self.ring_head + 1) % self.window;
        if self.ring_len < self.window {
            self.ring_len += 1;
        }
        self.fitted = false;
        Ok(())
    }

    /// Push a slice of causal samples into the sliding ring buffer.
    ///
    /// # Errors
    ///
    /// Returns [`PhaseForecasterError::InvalidInput`] if any sample is non-finite.
    pub fn push_batch(&mut self, samples: &[f64]) -> Result<(), PhaseForecasterError> {
        for &s in samples {
            self.push_sample(s)?;
        }
        Ok(())
    }

    /// Fit Burg AR(p) parameters to the currently buffered causal window (`ring_len >= order + 2`).
    ///
    /// Uses Andersen's (1974) recursion on fixed stack arrays with reflection coefficients
    /// strictly bounded to `[-MAX_BURG_REFLECTION_ABS, MAX_BURG_REFLECTION_ABS]`.
    ///
    /// # Errors
    ///
    /// Returns [`PhaseForecasterError::InsufficientSamples`] if fewer than `order + 2` samples
    /// have been pushed.
    pub fn fit(&mut self) -> Result<f64, PhaseForecasterError> {
        let n = self.ring_len;
        let need = self.order + 2;
        if n < need {
            return Err(PhaseForecasterError::InsufficientSamples { have: n, need });
        }

        let mut fwd = [0.0_f64; MAX_BURG_WINDOW];
        let mut bwd = [0.0_f64; MAX_BURG_WINDOW];
        let start = if n < self.window { 0 } else { self.ring_head };
        let mut energy = 0.0_f64;
        for i in 0..n {
            let v = self.ring[(start + i) % self.window];
            fwd[i] = v;
            bwd[i] = v;
            energy += v * v;
        }

        let mut err = energy / (n as f64);
        let mut a_cur = [0.0_f64; MAX_BURG_ORDER + 1];
        let mut a_prev = [0.0_f64; MAX_BURG_ORDER + 1];
        a_cur[0] = 1.0;
        self.ar_coeffs = [0.0; MAX_BURG_ORDER];
        self.reflection_coeffs = [0.0; MAX_BURG_ORDER];

        for m in 1..=self.order {
            let mut num = 0.0_f64;
            let mut den = 0.0_f64;
            for idx in m..n {
                let ef = fwd[idx];
                let eb = bwd[idx - 1];
                num += ef * eb;
                den += ef * ef + eb * eb;
            }
            let k_m = if den > 1.0e-30 {
                ((-2.0 * num) / den).clamp(-MAX_BURG_REFLECTION_ABS, MAX_BURG_REFLECTION_ABS)
            } else {
                0.0
            };
            self.reflection_coeffs[m - 1] = k_m;

            a_prev[..=m].copy_from_slice(&a_cur[..=m]);
            a_cur[m] = k_m;
            for j in 1..m {
                a_cur[j] = a_prev[j] + k_m * a_prev[m - j];
            }

            // Update forward/backward prediction errors in reverse to avoid aliasing bwd[idx - 1].
            for idx in (m..n).rev() {
                let ef = fwd[idx];
                let eb = bwd[idx - 1];
                fwd[idx] = ef + k_m * eb;
                bwd[idx] = eb + k_m * ef;
            }

            err = (err * (1.0 - k_m * k_m)).max(0.0);
        }

        self.ar_coeffs[..self.order].copy_from_slice(&a_cur[1..=self.order]);
        self.error_variance = err;
        self.fitted = true;
        Ok(err)
    }

    /// Forecast `out.len()` causal future samples into `out` without heap allocation.
    ///
    /// Automatically fits parameters if the ring has new samples since the last [`Self::fit`].
    ///
    /// # Errors
    ///
    /// Returns [`PhaseForecasterError::InsufficientSamples`] if fewer than `order + 2` samples
    /// have been buffered.
    pub fn forecast_into(&mut self, out: &mut [f64]) -> Result<(), PhaseForecasterError> {
        if !self.fitted {
            self.fit()?;
        }
        if out.is_empty() {
            return Ok(());
        }

        let mut state = [0.0_f64; MAX_BURG_ORDER];
        // state[0] is most recent sample y[t], state[j] is y[t - j].
        for (j, slot) in state.iter_mut().enumerate().take(self.order) {
            let idx = (self.ring_head + self.window - 1 - j) % self.window;
            *slot = self.ring[idx];
        }

        for dst in out.iter_mut() {
            let mut pred = 0.0_f64;
            for (&a, &s) in self.ar_coeffs.iter().zip(state.iter()).take(self.order) {
                pred -= a * s;
            }
            *dst = pred;
            for j in (1..self.order).rev() {
                state[j] = state[j - 1];
            }
            state[0] = pred;
        }
        Ok(())
    }

    /// Convenience wrapper allocating a `Vec<f64>` of length `steps` filled by [`Self::forecast_into`].
    ///
    /// # Errors
    ///
    /// Propagates [`PhaseForecasterError::InsufficientSamples`].
    pub fn forecast(&mut self, steps: usize) -> Result<Vec<f64>, PhaseForecasterError> {
        let mut out = vec![0.0_f64; steps];
        self.forecast_into(&mut out)?;
        Ok(out)
    }

    /// Cross-validate narrowband phase at lookahead `horizon_s` seconds using causal Burg AR
    /// extrapolation projected onto a one-cycle quadrature reference at `center_hz`.
    ///
    /// # Errors
    ///
    /// Returns [`PhaseForecasterError`] on invalid `sample_rate_hz`, `center_hz`, `horizon_s`,
    /// or insufficient buffered samples.
    pub fn forecast_phase_rad(
        &mut self,
        sample_rate_hz: f64,
        center_hz: f64,
        horizon_s: f64,
    ) -> Result<f64, PhaseForecasterError> {
        if !sample_rate_hz.is_finite()
            || !(FORECASTER_MIN_SAMPLE_RATE_HZ..=FORECASTER_MAX_SAMPLE_RATE_HZ)
                .contains(&sample_rate_hz)
        {
            return Err(PhaseForecasterError::InvalidSampleRate(sample_rate_hz));
        }
        if !center_hz.is_finite() || center_hz <= 0.0 || center_hz > 0.45 * sample_rate_hz {
            return Err(PhaseForecasterError::InvalidCenterFrequency(center_hz));
        }
        if !horizon_s.is_finite() || horizon_s < 0.0 {
            return Err(PhaseForecasterError::InvalidInput {
                name: "horizon_s",
                value: horizon_s,
            });
        }
        if !self.fitted {
            self.fit()?;
        }

        // Full-cycle quadrature window (>= round(fs / center_hz)) eliminates conjugate-frequency
        // leakage on slow oscillations such as 0.85 Hz slow waves at 250 Hz (294 samples).
        let raw_cycle_f64 = libm::round(sample_rate_hz / center_hz);
        if !raw_cycle_f64.is_finite() || raw_cycle_f64 > (2 * MAX_BURG_WINDOW) as f64 {
            return Err(PhaseForecasterError::InvalidCenterFrequency(center_hz));
        }
        let cycle_samples = (raw_cycle_f64 as usize).max(4);
        let half_win = cycle_samples / 2;
        let pos_span = cycle_samples - half_win;

        // Guard against usize/isize overflow and fail closed whenever the lookahead horizon
        // extends past the fixed MAX_BURG_WINDOW extrapolation span.
        let horizon_steps_f64 = libm::round(horizon_s * sample_rate_hz);
        if !horizon_steps_f64.is_finite() || horizon_steps_f64 > (MAX_BURG_WINDOW as f64) {
            return Err(PhaseForecasterError::InvalidInput {
                name: "horizon_s",
                value: horizon_s,
            });
        }
        let k_horizon = horizon_steps_f64 as usize;
        let total_future = match k_horizon.checked_add(pos_span.saturating_sub(1)) {
            Some(req) if req <= MAX_BURG_WINDOW => req,
            _ => {
                return Err(PhaseForecasterError::InvalidInput {
                    name: "horizon_s",
                    value: horizon_s,
                });
            }
        };
        if k_horizon < half_win {
            let required_history = (half_win - k_horizon).saturating_add(1);
            if self.ring_len < required_history {
                return Err(PhaseForecasterError::InsufficientSamples {
                    have: self.ring_len,
                    need: required_history,
                });
            }
        }

        let mut future = [0.0_f64; MAX_BURG_WINDOW];
        self.forecast_into(&mut future[..total_future])?;

        // Build a symmetric 1-cycle window centred at sample offset `k_horizon` using causal
        // history for offsets <= 0 and Burg AR predictions for offsets >= 1.
        let mut re = 0.0_f64;
        let mut im = 0.0_f64;
        let omega_dt = TAU * center_hz / sample_rate_hz;
        let start_rel = -(half_win as isize);
        let end_rel = pos_span as isize;

        for rel in start_rel..end_rel {
            let offset_from_now = (k_horizon as isize) + rel;
            let sample = if offset_from_now <= 0 {
                let back = (-offset_from_now) as usize;
                let idx = (self.ring_head + self.window - 1 - back) % self.window;
                self.ring[idx]
            } else {
                let fwd_idx = (offset_from_now - 1) as usize;
                future[fwd_idx]
            };
            let angle = omega_dt * (rel as f64);
            let (s, c) = libm::sincos(angle);
            // For y(t + rel*dt) = A cos(phi + omega*rel*dt):
            //   sum y * cos(angle) -> (N/2) A cos(phi)
            //  -sum y * sin(angle) -> (N/2) A sin(phi)
            re += sample * c;
            im -= sample * s;
        }
        Ok(wrap_tau(libm::atan2(im, re)))
    }
}

/// Build an [`SspePhaseForecast`] with projected-normal circular statistics.
///
/// The Bessel resultant-length expression is exact for an isotropic covariance
/// $P = \sigma^2 I_2$; for anisotropic Kalman posteriors it substitutes the
/// tangential variance $\sigma_\perp^2 = \mathbf{u}_\theta^\top P \mathbf{u}_\theta$
/// as an analytical approximation. `out_scale` restores physical signal units on
/// amplitude, mean, and covariance without changing the dimensionless phase or
/// circular-variance outputs.
fn build_forecast_scaled(
    horizon_s: f64,
    mx: f64,
    my: f64,
    p00: f64,
    p01: f64,
    p11: f64,
    out_scale: f64,
) -> SspePhaseForecast {
    let r = libm::hypot(mx, my);
    let phi = if r > 1.0e-15 {
        wrap_tau(libm::atan2(my, mx))
    } else {
        0.0
    };

    let (tangential_var, resultant_length, circular_variance, phase_std_rad, phase_variance_rad2) =
        if r <= 1.0e-12 {
            let iso = 0.5 * (p00 + p11);
            let max_var = PI * PI;
            (iso, 0.0, 1.0, PI, max_var)
        } else {
            let c = mx / r;
            let s = my / r;
            // Unit tangent vector u_theta = (-s, c); directional variance = u_theta^T P u_theta.
            let sigma_perp_sq = (p00 * s * s - 2.0 * p01 * s * c + p11 * c * c).max(1.0e-18);
            let rho = r / libm::sqrt(sigma_perp_sq);
            if rho > 100.0 {
                // High-SNR asymptotic expansion (exact for isotropic P):
                // R = 1 - 1/(2 rho^2), -2 ln R = 1 / rho^2 = sigma_perp^2 / r^2.
                let var = 1.0 / (rho * rho);
                let circ_v = 0.5 * var;
                (
                    sigma_perp_sq,
                    (1.0 - circ_v).clamp(0.0, 1.0),
                    circ_v,
                    1.0 / rho,
                    var,
                )
            } else {
                let z = 0.25 * rho * rho;
                let i_sum = bessel_i0_exp_scaled(z) + bessel_i1_exp_scaled(z);
                let r_len = (libm::sqrt(FRAC_PI_2) * 0.5 * rho * i_sum)
                    .clamp(MIN_RESULTANT_LENGTH, 1.0 - 1.0e-15);
                let circ_v = (1.0 - r_len).clamp(0.0, 1.0);
                let var = (-2.0 * libm::log(r_len)).max(0.0);
                (sigma_perp_sq, r_len, circ_v, libm::sqrt(var), var)
            }
        };

    let s2 = out_scale * out_scale;
    SspePhaseForecast {
        horizon_s,
        predicted_phase_rad: phi,
        predicted_amplitude: r * out_scale,
        resultant_length,
        circular_variance,
        phase_std_rad,
        phase_variance_rad2,
        tangential_variance: tangential_var * s2,
        state_mean: [mx * out_scale, my * out_scale],
        state_cov: [[p00 * s2, p01 * s2], [p01 * s2, p11 * s2]],
    }
}

#[cfg(test)]
fn build_forecast(
    horizon_s: f64,
    mx: f64,
    my: f64,
    p00: f64,
    p01: f64,
    p11: f64,
) -> SspePhaseForecast {
    build_forecast_scaled(horizon_s, mx, my, p00, p01, p11, 1.0)
}

/// Exponentially scaled modified Bessel function $e^{-z} I_0(z)$ for $z \ge 0$
/// (Abramowitz & Stegun §9.8.1–9.8.2; max relative error $< 2 \times 10^{-7}$).
#[inline]
fn bessel_i0_exp_scaled(z: f64) -> f64 {
    if z < 3.75 {
        let t = (z / 3.75) * (z / 3.75);
        let i0 = 1.0
            + t * (3.515_622_9
                + t * (3.089_942_4
                    + t * (1.206_749_2 + t * (0.265_973_2 + t * (0.036_076_8 + t * 0.004_581_3)))));
        libm::exp(-z) * i0
    } else {
        let t = 3.75 / z;
        (1.0 / libm::sqrt(z))
            * (0.398_942_28
                + t * (0.013_285_92
                    + t * (0.002_253_19
                        + t * (-0.001_575_65
                            + t * (0.009_162_81
                                + t * (-0.020_577_06
                                    + t * (0.026_355_37
                                        + t * (-0.016_476_33 + t * 0.003_923_77))))))))
    }
}

/// Exponentially scaled modified Bessel function $e^{-z} I_1(z)$ for $z \ge 0$
/// (Abramowitz & Stegun §9.8.3–9.8.4; max relative error $< 2 \times 10^{-7}$).
#[inline]
fn bessel_i1_exp_scaled(z: f64) -> f64 {
    if z < 3.75 {
        let t = (z / 3.75) * (z / 3.75);
        let i1 = z
            * (0.5
                + t * (0.878_905_94
                    + t * (0.514_988_69
                        + t * (0.150_849_34
                            + t * (0.026_587_33 + t * (0.003_015_32 + t * 0.000_324_11))))));
        libm::exp(-z) * i1
    } else {
        let t = 3.75 / z;
        (1.0 / libm::sqrt(z))
            * (0.398_942_28
                + t * (-0.039_880_24
                    + t * (-0.003_620_18
                        + t * (0.001_638_01
                            + t * (-0.010_315_55
                                + t * (0.022_829_67
                                    + t * (-0.028_953_12
                                        + t * (0.017_876_54 - t * 0.004_200_59))))))))
    }
}

#[inline]
fn wrap_tau(rad: f64) -> f64 {
    let r = libm::fmod(rad, TAU);
    if r < 0.0 { r + TAU } else { r }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Deterministic SplitMix64 + Box-Muller Gaussian PRNG for reproducible tests.
    struct TestRng {
        state: u64,
    }

    impl TestRng {
        fn new(seed: u64) -> Self {
            Self { state: seed }
        }

        fn next_u64(&mut self) -> u64 {
            self.state = self.state.wrapping_add(0x9E37_79B9_7F4A_7C15);
            let mut z = self.state;
            z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
            z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
            z ^ (z >> 31)
        }

        fn uniform_open(&mut self) -> f64 {
            let bits = (self.next_u64() >> 11) as f64;
            (bits + 0.5) / ((1_u64 << 53) as f64)
        }

        fn normal(&mut self, std_dev: f64) -> f64 {
            let u1 = self.uniform_open();
            let u2 = self.uniform_open();
            std_dev * libm::sqrt(-2.0 * libm::log(u1)) * libm::cos(TAU * u2)
        }
    }

    fn signed_angle_diff(a: f64, b: f64) -> f64 {
        let mut d = libm::fmod(a - b + PI, TAU);
        if d < 0.0 {
            d += TAU;
        }
        d - PI
    }

    #[test]
    fn sspe_config_and_input_validation() {
        assert!(SspeConfig::narrowband(0.5, 0.2).is_err());
        assert!(SspeConfig::narrowband(256.0, 0.0).is_err());
        assert!(SspeConfig::narrowband(256.0, 120.0).is_err());
        let mut bad = SspeConfig::narrowband(256.0, 6.0).expect("valid");
        bad.damping_a = 1.0;
        assert!(SspePhaseForecaster::new(bad).is_err());
        bad.damping_a = 0.99;
        bad.process_noise_var = 0.0;
        assert!(SspePhaseForecaster::new(bad).is_err());
        bad.process_noise_var = 1e-3;
        bad.observation_noise_var = -1.0;
        assert!(SspePhaseForecaster::new(bad).is_err());
        bad.observation_noise_var = 0.1;
        bad.initial_cov = f64::NAN;
        assert!(SspePhaseForecaster::new(bad).is_err());

        let mut f = SspePhaseForecaster::new(SspeConfig::narrowband(256.0, 6.0).expect("ok"))
            .expect("forecaster");
        assert!(f.update(f64::NAN).is_err());
        assert!(f.update_batch(&[]).is_err());
        assert!(f.predict_horizon(-0.01).is_err());
        assert!(f.predict_horizon(f64::INFINITY).is_err());
    }

    #[test]
    fn sspe_closed_form_multi_step_prediction_matches_iterated_recursion() {
        let cfg = SspeConfig {
            sample_rate_hz: 256.0,
            center_hz: 6.0,
            damping_a: 0.992,
            process_noise_var: 2.0e-3,
            observation_noise_var: 0.15,
            initial_cov: 2.5,
            scale_mode: SspeScaleMode::FixedUnits,
        };
        let mut f = SspePhaseForecaster::new(cfg).expect("forecaster");
        for n in 0..120 {
            let y = libm::cos(TAU * 6.0 * (n as f64) / 256.0);
            f.update(y).expect("update");
        }

        let k_steps = 9_usize;
        let closed = f
            .predict_horizon((k_steps as f64) / cfg.sample_rate_hz)
            .expect("closed");

        // Compare against explicit step-by-step F x and F P F^T + Q recursion.
        let cur = f.predict_horizon(0.0).expect("zero");
        let mut x = cur.state_mean;
        let mut p = cur.state_cov;
        let (sw, cw) = libm::sincos(TAU * cfg.center_hz / cfg.sample_rate_hz);
        let fmat = [
            [cfg.damping_a * cw, -cfg.damping_a * sw],
            [cfg.damping_a * sw, cfg.damping_a * cw],
        ];
        for _ in 0..k_steps {
            let nx = [
                fmat[0][0] * x[0] + fmat[0][1] * x[1],
                fmat[1][0] * x[0] + fmat[1][1] * x[1],
            ];
            let fp00 = fmat[0][0] * p[0][0] + fmat[0][1] * p[1][0];
            let fp01 = fmat[0][0] * p[0][1] + fmat[0][1] * p[1][1];
            let fp10 = fmat[1][0] * p[0][0] + fmat[1][1] * p[1][0];
            let fp11 = fmat[1][0] * p[0][1] + fmat[1][1] * p[1][1];
            p = [
                [
                    fp00 * fmat[0][0] + fp01 * fmat[0][1] + cfg.process_noise_var,
                    fp00 * fmat[1][0] + fp01 * fmat[1][1],
                ],
                [
                    fp10 * fmat[0][0] + fp11 * fmat[0][1],
                    fp10 * fmat[1][0] + fp11 * fmat[1][1] + cfg.process_noise_var,
                ],
            ];
            x = nx;
        }

        assert!((closed.state_mean[0] - x[0]).abs() < 1.0e-12);
        assert!((closed.state_mean[1] - x[1]).abs() < 1.0e-12);
        assert!((closed.state_cov[0][0] - p[0][0]).abs() < 1.0e-12);
        assert!((closed.state_cov[0][1] - p[0][1]).abs() < 1.0e-12);
        assert!((closed.state_cov[1][1] - p[1][1]).abs() < 1.0e-12);
        // Variance must strictly grow with positive horizon.
        assert!(closed.phase_variance_rad2 > cur.phase_variance_rad2);
    }

    #[test]
    fn sspe_joseph_form_maintains_psd_under_extreme_conditioning() {
        for r_meas in [1.0e-9, 1.0e6] {
            let cfg = SspeConfig {
                sample_rate_hz: 256.0,
                center_hz: 1.0,
                damping_a: 0.998,
                process_noise_var: 1.0e-5,
                observation_noise_var: r_meas,
                initial_cov: 100.0,
                scale_mode: SspeScaleMode::FixedUnits,
            };
            let mut f = SspePhaseForecaster::new(cfg).expect("forecaster");
            for n in 0..4_000 {
                let y = 25.0 * libm::cos(TAU * 1.0 * (n as f64) / 256.0);
                let est = f.update(y).expect("update");
                let [[p00, p01], [p10, p11]] = est.state_cov;
                assert_eq!(p01, p10);
                assert!(p00 > 0.0 && p11 > 0.0);
                assert!(p00 * p11 - p01 * p01 >= 0.0);
                assert!(est.phase_variance_rad2.is_finite() && est.phase_variance_rad2 >= 0.0);
            }
        }
    }

    #[test]
    fn sspe_snr_sweep_empirical_rmse_tracks_analytical_posterior_std() {
        // Test across 20, 12, 6, and 3 dB on the exact Matsuda-Komaki stochastic harmonic
        // oscillator generative process: empirical RMSE must track the model's own analytical
        // RMS posterior circular standard deviation within +/-15% AND increase monotonically as
        // SNR falls.
        let fs = 256.0;
        let f0 = 6.0;
        let a = 0.996;
        let q_var = 5.0e-4;
        let k_horizon = 9_usize;
        let tau_s = (k_horizon as f64) / fs;
        let stat_var = q_var / (1.0 - a * a);
        let n_samples = 6_000_usize;

        let (sw, cw) = libm::sincos(TAU * f0 / fs);
        let q_std = libm::sqrt(q_var);
        let mut latent_rng = TestRng::new(0x55E0_0001);
        let mut tx = vec![0.0_f64; n_samples + k_horizon + 1];
        let mut ty = vec![0.0_f64; n_samples + k_horizon + 1];
        tx[0] = libm::sqrt(stat_var);
        for n in 1..tx.len() {
            tx[n] = a * (cw * tx[n - 1] - sw * ty[n - 1]) + latent_rng.normal(q_std);
            ty[n] = a * (sw * tx[n - 1] + cw * ty[n - 1]) + latent_rng.normal(q_std);
        }

        let mut prev_rms_std = 0.0_f64;
        for snr_db in [20.0_f64, 12.0, 6.0, 3.0] {
            let mut obs_rng = TestRng::new(0x55E1_0000 + (snr_db as u64));
            let noise_var = stat_var / libm::pow(10.0, snr_db / 10.0);
            let noise_std = libm::sqrt(noise_var);

            let cfg = SspeConfig {
                sample_rate_hz: fs,
                center_hz: f0,
                damping_a: a,
                process_noise_var: q_var,
                observation_noise_var: noise_var,
                initial_cov: 1.0,
                scale_mode: SspeScaleMode::FixedUnits,
            };
            let mut forecaster = SspePhaseForecaster::new(cfg).expect("forecaster");

            let mut err_sq_sum = 0.0_f64;
            let mut var_sum = 0.0_f64;
            let mut count = 0_usize;
            for n in 0..n_samples {
                let y = tx[n] + obs_rng.normal(noise_std);
                forecaster.update(y).expect("update");
                if n >= 512 {
                    let pred = forecaster.predict_horizon(tau_s).expect("predict");
                    let true_phi = wrap_tau(libm::atan2(ty[n + k_horizon], tx[n + k_horizon]));
                    let err = signed_angle_diff(pred.predicted_phase_rad, true_phi);
                    err_sq_sum += err * err;
                    var_sum += pred.phase_variance_rad2;
                    count += 1;
                }
            }

            let empirical_rmse = libm::sqrt(err_sq_sum / (count as f64));
            let rms_analytical_std = libm::sqrt(var_sum / (count as f64));
            let ratio = empirical_rmse / rms_analytical_std;
            assert!(
                (0.85..=1.15).contains(&ratio),
                "SNR={snr_db} dB: empirical_rmse={empirical_rmse:.4} vs analytical_std={rms_analytical_std:.4} (ratio={ratio:.3})"
            );
            assert!(
                rms_analytical_std > prev_rms_std,
                "analytical uncertainty must grow monotonically as SNR drops: {rms_analytical_std} <= {prev_rms_std}"
            );
            prev_rms_std = rms_analytical_std;
        }
    }

    #[test]
    fn sspe_pure_noise_breaches_tier1_variance_ceiling() {
        // One fixed default narrowband (AdaptiveRms) config holds pure Gaussian noise and
        // admits clean oscillations identically across volt (1e-5 V), unit (1.0), and
        // microvolt (50 uV) scales, as well as holding exact silence.
        let cfg = SspeConfig::narrowband(256.0, 6.0).expect("default narrowband config");
        let mut base_noise = Vec::with_capacity(2_000);
        let mut rng = TestRng::new(0xDEAD_BEEF);
        for _ in 0..2_000 {
            base_noise.push(rng.normal(1.0));
        }

        let mut ref_noise_var: Option<f64> = None;
        for scale in [1.0e-5_f64, 0.05, 1.0, 20.0, 50.0] {
            let mut forecaster = SspePhaseForecaster::new(cfg).expect("forecaster");
            let mut breaches = 0_usize;
            let mut evals = 0_usize;
            let mut last_var = 0.0;
            for (n, &raw) in base_noise.iter().enumerate() {
                forecaster.update(raw * scale).expect("update");
                if n >= 256 {
                    let pred = forecaster.predict_horizon(0.035).expect("predict");
                    evals += 1;
                    last_var = pred.phase_variance_rad2;
                    if pred.phase_variance_rad2 > DEFAULT_MAX_PHASE_VARIANCE_RAD2 {
                        breaches += 1;
                    }
                }
            }
            assert!(
                (breaches as f64) / (evals as f64) > 0.95,
                "scale={scale}: pure noise must breach ceiling (>95%), got {breaches}/{evals}"
            );
            if let Some(expected) = ref_noise_var {
                assert!(
                    (last_var - expected).abs() < 1.0e-12,
                    "scale={scale}: phase_variance_rad2 must be strictly unit-independent ({last_var} vs {expected})"
                );
            } else {
                ref_noise_var = Some(last_var);
            }
        }

        // Clean 6 Hz oscillation is admitted identically across volt and microvolt scales.
        let mut ref_clean_var: Option<f64> = None;
        let mut ref_amp_ratio: Option<f64> = None;
        for amp in [1.0e-5_f64, 0.05, 1.0, 50.0] {
            let mut forecaster = SspePhaseForecaster::new(cfg).expect("forecaster");
            let mut admitted = 0_usize;
            let mut evals = 0_usize;
            let mut last_var = 0.0;
            let mut last_amp = 0.0;
            for n in 0..2_000 {
                let y = amp * libm::cos(TAU * 6.0 * (n as f64) / 256.0);
                forecaster.update(y).expect("update");
                if n >= 256 {
                    let pred = forecaster.predict_horizon(0.035).expect("predict");
                    evals += 1;
                    last_var = pred.phase_variance_rad2;
                    last_amp = pred.predicted_amplitude;
                    if pred.phase_variance_rad2 <= DEFAULT_MAX_PHASE_VARIANCE_RAD2 {
                        admitted += 1;
                    }
                }
            }
            assert_eq!(
                admitted, evals,
                "amp={amp}: clean 6 Hz sine must be 100% admitted under default config"
            );
            let ratio = last_amp / amp;
            assert!(
                (0.5..=1.1).contains(&ratio),
                "amp={amp}: reported physical amplitude {last_amp} (ratio={ratio}) should track input units"
            );
            if let Some(expected_ratio) = ref_amp_ratio {
                assert!(
                    (ratio - expected_ratio).abs() < 1.0e-12,
                    "amp={amp}: physical amplitude scaling must be linear across units ({ratio} vs {expected_ratio})"
                );
            } else {
                ref_amp_ratio = Some(ratio);
            }
            if let Some(expected) = ref_clean_var {
                assert!((last_var - expected).abs() < 1.0e-12);
            } else {
                ref_clean_var = Some(last_var);
            }
        }

        // Exact silence must hold (zero RMS -> zero state -> max phase variance).
        let mut silent = SspePhaseForecaster::new(cfg).expect("silent");
        silent.update_batch(&[0.0; 256]).expect("silence");
        assert!(
            silent
                .predict_horizon(0.02)
                .expect("pred")
                .phase_variance_rad2
                > DEFAULT_MAX_PHASE_VARIANCE_RAD2
        );
    }

    #[test]
    fn build_forecast_isotropic_exact_bessel_and_high_snr_continuity() {
        // Pin exact isotropic projected-normal formula on both sides of the rho = 100
        // asymptotic switch and verify continuity across the boundary (kills 0.5/rho^2).
        for rho in [2.0_f64, 10.0, 50.0, 99.9] {
            let sigma = 0.5;
            let r = rho * sigma;
            let f = build_forecast(0.0, r, 0.0, sigma * sigma, 0.0, sigma * sigma);
            let z = 0.25 * rho * rho;
            let expected_r = libm::sqrt(FRAC_PI_2)
                * 0.5
                * rho
                * (bessel_i0_exp_scaled(z) + bessel_i1_exp_scaled(z));
            let expected_var = -2.0 * libm::log(expected_r);
            assert!(
                (f.phase_variance_rad2 - expected_var).abs() < 1.0e-12,
                "rho={rho}: got {} expected {expected_var}",
                f.phase_variance_rad2
            );
        }

        // High-SNR branch (rho > 100): exact 1 / rho^2 (NOT 0.5 / rho^2).
        for rho in [100.1_f64, 200.0, 500.0] {
            let sigma = 0.25;
            let r = rho * sigma;
            let f = build_forecast(0.0, r, 0.0, sigma * sigma, 0.0, sigma * sigma);
            let expected_var = 1.0 / (rho * rho);
            assert!(
                (f.phase_variance_rad2 - expected_var).abs() < 1.0e-12,
                "rho={rho}: got {} expected {expected_var}",
                f.phase_variance_rad2
            );
            assert!((f.phase_std_rad - 1.0 / rho).abs() < 1.0e-12);
        }

        // Continuity across rho = 100: Bessel branch at 99.99 matches asymptotic branch at 100.01.
        let below = build_forecast(0.0, 99.99, 0.0, 1.0, 0.0, 1.0);
        let above = build_forecast(0.0, 100.01, 0.0, 1.0, 0.0, 1.0);
        assert!(
            (below.phase_variance_rad2 - above.phase_variance_rad2).abs() < 1.0e-6,
            "discontinuity at rho=100: below={} above={}",
            below.phase_variance_rad2,
            above.phase_variance_rad2
        );
    }

    #[test]
    fn build_forecast_anisotropic_uses_tangential_not_radial_variance() {
        // Anisotropic covariance P = diag(0.01, 0.25):
        // - At theta = 0 (mean = [1, 0]), tangent is (0, 1) -> sigma_perp^2 = p11 = 0.25.
        // - At theta = pi/2 (mean = [0, 1]), tangent is (-1, 0) -> sigma_perp^2 = p00 = 0.01.
        // Swapping tangential for radial flips both values by 25x!
        let at_zero = build_forecast(0.0, 1.0, 0.0, 0.01, 0.0, 0.25);
        let at_half_pi = build_forecast(0.0, 0.0, 1.0, 0.01, 0.0, 0.25);

        assert!((at_zero.tangential_variance - 0.25).abs() < 1.0e-12);
        assert!((at_half_pi.tangential_variance - 0.01).abs() < 1.0e-12);
        assert!(
            at_zero.phase_variance_rad2 > 15.0 * at_half_pi.phase_variance_rad2,
            "tangential variance must govern phase uncertainty: at_0={} vs at_pi/2={}",
            at_zero.phase_variance_rad2,
            at_half_pi.phase_variance_rad2
        );
        // At theta = pi/2, rho = 1 / sqrt(0.01) = 10 -> phase variance ~ 0.0101.
        assert!((at_half_pi.phase_variance_rad2 - 0.0101).abs() < 1.0e-3);
        // At theta = 0, rho = 1 / sqrt(0.25) = 2 -> phase variance ~ 0.305.
        assert!(at_zero.phase_variance_rad2 > 0.25 && at_zero.phase_variance_rad2 < 0.40);
    }

    #[test]
    fn burg_ar_stability_extrapolation_and_sspe_phase_crosscheck() {
        assert!(BurgArPredictor::new(0, 64).is_err());
        assert!(BurgArPredictor::new(25, 64).is_err());
        assert!(BurgArPredictor::new(8, 9).is_err());
        assert!(BurgArPredictor::new(8, 600).is_err());

        let fs = 256.0;
        let f0 = 6.0;
        let mut burg = BurgArPredictor::new(12, 192).expect("burg");
        assert!(burg.fit().is_err());
        assert!(burg.push_sample(f64::NAN).is_err());

        let mut sspe = SspePhaseForecaster::new(SspeConfig {
            sample_rate_hz: fs,
            center_hz: f0,
            damping_a: 0.998,
            process_noise_var: 1.0e-4,
            observation_noise_var: 0.01,
            initial_cov: 1.0,
            scale_mode: SspeScaleMode::FixedUnits,
        })
        .expect("sspe");

        for n in 0..256 {
            let y = libm::cos(TAU * f0 * (n as f64) / fs);
            burg.push_sample(y).expect("push");
            sspe.update(y).expect("update");
        }
        let err_var = burg.fit().expect("fit");
        assert!(
            err_var < 1.0e-6,
            "clean sinusoid prediction error should be near zero, got {err_var}"
        );
        for &k in burg.reflection_coefficients() {
            assert!(
                k.is_finite() && k.abs() < 1.0,
                "reflection coeff out of unit circle: {k}"
            );
        }

        // Verify 10-step exact waveform forecast against analytic continuation.
        let mut out = [0.0_f64; 10];
        burg.forecast_into(&mut out).expect("forecast");
        for (h, &pred) in out.iter().enumerate() {
            let truth = libm::cos(TAU * f0 * ((256 + h) as f64) / fs);
            assert!(
                (pred - truth).abs() < 1.0e-3,
                "step {h}: pred={pred} truth={truth}"
            );
        }

        // Cross-check 35 ms predicted phase against SSPE and ground truth.
        let tau_s = 0.035;
        let sspe_pred = sspe.predict_horizon(tau_s).expect("sspe pred");
        let burg_phi = burg.forecast_phase_rad(fs, f0, tau_s).expect("burg phi");
        let truth_phi = wrap_tau(TAU * f0 * ((255.0 / fs) + tau_s));
        assert!(signed_angle_diff(sspe_pred.predicted_phase_rad, truth_phi).abs() < 0.05);
        assert!(signed_angle_diff(burg_phi, truth_phi).abs() < 0.15);
        assert!(signed_angle_diff(burg_phi, sspe_pred.predicted_phase_rad).abs() < 0.15);

        // Zero-signal stability check (denominator == 0 must not produce NaN).
        burg.reset();
        burg.push_batch(&[0.0; 32]).expect("zeros");
        assert_eq!(burg.fit().expect("zero fit"), 0.0);
        for &k in burg.reflection_coefficients() {
            assert_eq!(k, 0.0);
        }
    }

    #[test]
    fn sspe_adaptive_rms_noise_floor_and_step_change_state_rescaling() {
        let cfg = SspeConfig::narrowband(256.0, 6.0).expect("cfg");

        // 1. Sub-nanovolt disconnect residual (1e-12) must remain held (never amplified to unit SNR).
        let mut disconnected = SspePhaseForecaster::new(cfg).expect("forecaster");
        for n in 0..512 {
            disconnected
                .update(1.0e-12 * libm::cos(TAU * 6.0 * (n as f64) / 256.0))
                .expect("update");
        }
        let disc_pred = disconnected.predict_horizon(0.035).expect("predict");
        assert!(
            disc_pred.phase_variance_rad2 > DEFAULT_MAX_PHASE_VARIANCE_RAD2,
            "1e-12 disconnect signal must breach Tier-1 variance ceiling, got {}",
            disc_pred.phase_variance_rad2
        );
        assert!(disc_pred.predicted_amplitude < 1.0e-10);

        // 2. Sudden 100x amplitude step with 90-degree phase shift rescales Kalman state cleanly.
        let mut stepped = SspePhaseForecaster::new(cfg).expect("forecaster");
        for n in 0..512 {
            stepped
                .update(1.0 * libm::cos(TAU * 6.0 * (n as f64) / 256.0))
                .expect("pre-step");
        }
        let mut err_deg = 0.0;
        for n in 512..=530 {
            let true_phi = TAU * 6.0 * (n as f64) / 256.0 - FRAC_PI_2;
            let est = stepped
                .update(100.0 * libm::cos(true_phi))
                .expect("post-step");
            if n == 530 {
                err_deg = signed_angle_diff(est.predicted_phase_rad, true_phi).abs() * (180.0 / PI);
            }
        }
        assert!(
            err_deg < 10.0,
            "rescaled Kalman state should re-lock within 10 deg after 18 samples, got {err_deg:.2} deg"
        );

        // 3. Low sample-rate (1 Hz) transition to silence must decay monotonically without blow-up.
        let cfg_1hz = SspeConfig::narrowband(1.0, 0.2).expect("1Hz cfg");
        let mut low_sr = SspePhaseForecaster::new(cfg_1hz).expect("low_sr");
        for n in 0..20 {
            low_sr
                .update(10.0 * libm::cos(TAU * 0.2 * (n as f64)))
                .expect("signal");
        }
        for _ in 0..40 {
            let est = low_sr.update(0.0).expect("silence");
            assert!(est.predicted_amplitude.is_finite() && est.phase_variance_rad2.is_finite());
        }
        let after_sil = low_sr.predict_horizon(0.0).expect("after silence");
        assert!(
            after_sil.predicted_amplitude < 1.0e-2,
            "1 Hz silence decay failed: amp={}",
            after_sil.predicted_amplitude
        );
    }

    #[test]
    fn burg_full_cycle_slow_wave_quadrature_and_fail_closed_horizon_guards() {
        // Full 294-sample cycle for 0.85 Hz slow waves @ 250 Hz eliminates conjugate-leakage bias.
        let fs = 250.0;
        let f0 = 0.85;
        for phase_idx in 0..8 {
            let phi0 = (phase_idx as f64) * (PI / 8.0);
            let mut burg = BurgArPredictor::new(8, 384).expect("burg");
            for n in 0..400 {
                burg.push_sample(libm::cos(TAU * f0 * (n as f64) / fs + phi0))
                    .expect("push");
            }
            let k_h = 10_usize;
            let tau_s = (k_h as f64) / fs;
            let est_phi = burg.forecast_phase_rad(fs, f0, tau_s).expect("phase");
            let true_phi = wrap_tau(TAU * f0 * ((399 + k_h) as f64) / fs + phi0);
            let err_deg = signed_angle_diff(est_phi, true_phi).abs() * (180.0 / PI);
            assert!(
                err_deg < 1.0,
                "phase_idx={phase_idx}: SWS Burg phase error {err_deg:.3} deg exceeded 1.0 deg"
            );
        }

        // Fail closed on out-of-span horizons, overflowing horizons, and insufficient history.
        let mut burg = BurgArPredictor::new(8, 192).expect("burg");
        for n in 0..192 {
            burg.push_sample(libm::cos(TAU * 6.0 * (n as f64) / 256.0))
                .expect("push");
        }
        assert!(matches!(
            burg.forecast_phase_rad(256.0, 6.0, 10.0),
            Err(PhaseForecasterError::InvalidInput {
                name: "horizon_s",
                ..
            })
        ));
        assert!(matches!(
            burg.forecast_phase_rad(256.0, 6.0, 1.0e20),
            Err(PhaseForecasterError::InvalidInput {
                name: "horizon_s",
                ..
            })
        ));
        assert!(matches!(
            burg.forecast_phase_rad(256.0, 6.0, f64::MAX),
            Err(PhaseForecasterError::InvalidInput {
                name: "horizon_s",
                ..
            })
        ));

        // 0.85 Hz @ 250 Hz needs 147 causal samples at horizon=0, so a 64-sample buffer fails closed.
        let mut short_burg = BurgArPredictor::new(8, 64).expect("short");
        for n in 0..64 {
            short_burg
                .push_sample(libm::cos(TAU * 0.85 * (n as f64) / 250.0))
                .expect("push");
        }
        assert!(matches!(
            short_burg.forecast_phase_rad(250.0, 0.85, 0.0),
            Err(PhaseForecasterError::InsufficientSamples { .. })
        ));
    }
}
