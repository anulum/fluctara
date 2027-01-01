// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Universal Sensor Frame Phase and Uncertainty Projector

//! Causal phase, amplitude, quality, and timing-uncertainty projector over `fluctara.frame.v1`.
//!
//! [`SensorProjector`] accepts canonical [`SignalFrame`]
//! streams across `1.0..=4000.0` Hz for
//! open-string modalities (`EEG`, `ECG`, `PPG`, `IBI`/`RR`, `respiration`, `fNIRS`, `EDA`/`GSR`,
//! `EMG`, `pupillometry`, `IMU`, `temperature`, or custom hardware). Each channel is projected
//! causally onto:
//!
//! - instantaneous phase $\hat{\theta}_k(t) \in [0, 2\pi)$ in radians,
//! - envelope amplitude $\hat{a}_k(t) \ge 0$ in the channel's declared unit,
//! - instantaneous angular rate $\hat{\omega}_k(t) \ge 0$ in radians per second,
//! - bounded estimator quality $q_k(t) \in [0, 1]$,
//! - timing uncertainty $\sigma_{\tau,k} = \sqrt{\sigma_{\text{clock}}^2 + \sigma_{\text{transport}}^2 + \sigma_{\text{missing}}^2}$,
//! - phase uncertainty $\Delta\phi_k = \hat{\omega}_k \sigma_{\tau,k}$ in radians, and
//! - deterministic routing into [`SensorRoutingTier::Tier1SubCyclePhaseLock`] ($\Delta\phi_k \le \pi/6$),
//!   [`SensorRoutingTier::Tier2MacroControl`] ($\Delta\phi_k > \pi/6$), or
//!   [`SensorRoutingTier::Inactive`] ($q_k < 0.05$ or invalid quality annotation), while
//!   accumulating bounded pairwise `PLV` and `wPLI` statistics ([`EmpiricalShrinkagePair`]) for
//!   post-session `KuramotoProtocolCompiler` shrinkage.
//!
//! ### Scope Boundary
//!
//! Numeric projections describe mathematical filter and phase-locked-loop states over incoming
//! sample frames. They do not certify sensor accuracy, establish biological entrainment, or
//! constitute clinical or diagnostic measurements.
//!
//! ```
//! use std::collections::BTreeMap;
//! use fluctara_signal::{ChannelProjectionConfig, PhaseEstimatorMode, SensorProjector, SensorRoutingTier};
//! use fluctara_types::frame::{
//!     ChannelDescriptor, FRAME_SCHEMA_V1, FrameHeader, PrivacyClass, SampleLayout, SamplePayload,
//!     SamplingRate, SignalFrame, SourceIdentity,
//! };
//! use fluctara_types::time::{SCIENTIFIC_TIME_SCHEMA_V1, TimeOrigin, TimePoint, TimeRole};
//!
//! let mut projector = SensorProjector::new();
//! projector.configure_channel(
//!     "eeg.alpha",
//!     0,
//!     ChannelProjectionConfig {
//!         mode: PhaseEstimatorMode::CausalQuadraturePll,
//!         center_hz: Some(10.0),
//!         transport_latency_s: 0.004,
//!         transport_jitter_s: 0.001,
//!         kuramoto_obs_idx: Some(0),
//!     },
//! )?;
//! let fs = 250.0_f64;
//! let samples: Vec<f64> = (0..250)
//!     .map(|n| 25.0 * libm::cos(2.0 * core::f64::consts::PI * 10.0 * (n as f64) / fs))
//!     .collect();
//! let frame = SignalFrame {
//!     header: FrameHeader {
//!         schema: FRAME_SCHEMA_V1.into(),
//!         frame_id: "eeg.alpha:1".into(),
//!         stream_id: "eeg.alpha".into(),
//!         source: SourceIdentity {
//!             source_id: "headset-1".into(),
//!             source_kind: "neuro.eeg".into(),
//!             manufacturer: None,
//!             model: None,
//!             firmware: None,
//!             hardware_id_hash: None,
//!             simulated: true,
//!         },
//!         time: TimePoint {
//!             schema: SCIENTIFIC_TIME_SCHEMA_V1.into(),
//!             role: TimeRole::SyntheticSimulation,
//!             origin: TimeOrigin::Synthetic,
//!             domain_id: "simulation:eeg.alpha".into(),
//!             epoch_id: "ep-1".into(),
//!             ticks: 1_000_000_000,
//!             sequence: Some(1),
//!             uncertainty_ns: 1_000_000,
//!         },
//!         privacy_class: PrivacyClass::Health,
//!         authorization_refs: vec![],
//!         quality: vec![],
//!         calibration_refs: vec![],
//!         transformation_refs: vec![],
//!     },
//!     sampling_rate: SamplingRate { numerator_hz: 250, denominator: 1 },
//!     sample_count: 250,
//!     layout: SampleLayout::ChannelMajor,
//!     channels: vec![ChannelDescriptor {
//!         index: 0,
//!         channel_id: "pz".into(),
//!         measure_id: "eeg.potential".into(),
//!         unit_ucum: "uV".into(),
//!         axes: vec![],
//!         body_site: None,
//!     }],
//!     samples: SamplePayload::Float64(samples),
//!     missing: vec![],
//!     extensions: BTreeMap::new(),
//! };
//! let result = projector.ingest_frame(&frame)?;
//! assert_eq!(result.channels[0].tier, SensorRoutingTier::Tier1SubCyclePhaseLock);
//! assert!(result.channels[0].quality > 0.5);
//! # Ok::<(), Box<dyn std::error::Error>>(())
//! ```

use std::collections::{BTreeMap, BTreeSet};

use core::f64::consts::{PI, SQRT_2, TAU};
use fluctara_types::frame::{
    ChannelDescriptor, FrameContractError, QualitySeverity, SampleLayout, SamplePayload,
    SignalFrame,
};
use serde::{Deserialize, Serialize};
use thiserror::Error;

/// Canonical version-one schema identifier for [`FrameProjectionResult`].
pub const SENSOR_PROJECTOR_SCHEMA_V1: &str = "fluctara.sensor-projector.v1";

/// Minimum supported rational sampling rate in hertz.
pub const MIN_SAMPLING_RATE_HZ: f64 = 1.0;

/// Maximum supported rational sampling rate in hertz.
pub const MAX_SAMPLING_RATE_HZ: f64 = 4_000.0;

/// Maximum phase uncertainty $\Delta\phi_k = \pi / 6$ (`30°`) admitted for Tier-1 sub-cycle phase lock.
pub const TIER1_MAX_PHASE_UNCERTAINTY_RAD: f64 = PI / 6.0;

/// Minimum estimator quality $q_k$ required to treat a channel as active.
pub const MIN_ACTIVE_QUALITY: f64 = 0.05;

/// Maximum concurrent distinct `stream_id` entries tracked by one [`SensorProjector`].
pub const MAX_SENSOR_STREAMS: usize = 64;

/// Maximum Kuramoto observation slot index (`CompiledKuramotoV1` supports `0..64`).
pub const MAX_KURAMOTO_OBS_CHANNELS: usize = 64;

/// Number of preallocated zero-allocation real-time sensor slots for audio-thread worklets.
pub const MAX_REALTIME_SLOTS: usize = 8;

/// Maximum pairwise empirical shrinkage accumulators retained per session.
const MAX_SHRINKAGE_PAIRS: usize = 512;

#[inline]
fn wrap_tau(angle: f64) -> f64 {
    let rem = libm::fmod(angle, TAU);
    if rem < 0.0 {
        let shifted = rem + TAU;
        if shifted >= TAU { 0.0 } else { shifted }
    } else {
        rem
    }
}

/// Refusal reasons emitted by [`SensorProjector`] operations.
#[derive(Debug, Clone, PartialEq, Error)]
pub enum SensorProjectorError {
    /// Canonical `fluctara.frame.v1` structural or semantic check failed.
    #[error("invalid signal frame: {0}")]
    FrameValidation(#[from] FrameContractError),
    /// Supplied JSON string could not be parsed as a [`SignalFrame`].
    #[error("invalid signal frame JSON payload")]
    InvalidJson,
    /// Rational sampling rate falls outside `[1.0, 4000.0]` Hz.
    #[error("sampling rate {rate_hz} Hz is outside supported [1.0, 4000.0] Hz range")]
    UnsupportedSamplingRate {
        /// Evaluated sampling rate in hertz.
        rate_hz: f64,
    },
    /// Channel projection configuration violated numeric bounds.
    #[error("invalid channel projection configuration: {0}")]
    InvalidConfig(&'static str),
    /// Distinct active sensor stream count reached [`MAX_SENSOR_STREAMS`].
    #[error("sensor projector stream capacity ({max}) exhausted")]
    StreamCapacityExhausted {
        /// Maximum concurrent streams allowed.
        max: usize,
    },
}

/// Causal phase-extraction mode applied to a sensor channel.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PhaseEstimatorMode {
    /// Infer [`Self::IntervalBeatToPhase`] vs [`Self::CausalQuadraturePll`] from `measure_id` and `unit_ucum`.
    Auto,
    /// Causal complex baseband heterodyne demodulator coupled to a 2nd-order Type-II Costas PLL.
    CausalQuadraturePll,
    /// Inter-beat interval (`RR`/`IBI` in `ms` or `s`) phase interpolator.
    IntervalBeatToPhase,
}

/// Latency- and uncertainty-gated routing tier assigned to a projected channel.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SensorRoutingTier {
    /// Quality below [`MIN_ACTIVE_QUALITY`] or marked `QualitySeverity::Invalid`; detached from control.
    Inactive,
    /// Phase uncertainty $\Delta\phi_k \le \pi/6$: eligible for sub-cycle `CompiledKuramotoV1` $H_{ik}$ locking.
    Tier1SubCyclePhaseLock,
    /// Phase uncertainty $\Delta\phi_k > \pi/6$: restricted to macro carrier/modulation/breath adaptation.
    Tier2MacroControl,
}

/// Per-channel projection parameters and optional Kuramoto $H_{ik}$ slot binding.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ChannelProjectionConfig {
    /// Estimator mode (`Auto`, `CausalQuadraturePll`, or `IntervalBeatToPhase`).
    pub mode: PhaseEstimatorMode,
    /// Optional nominal centre frequency in hertz; inferred from `measure_id` when `None`.
    pub center_hz: Option<f64>,
    /// Estimated or calibrated sensor-to-engine transport latency $\hat{\tau}_{\text{lat},k}$ in seconds.
    pub transport_latency_s: f64,
    /// Estimated transport/framing timing jitter $\sigma_{\text{transport},k}$ in seconds.
    pub transport_jitter_s: f64,
    /// Optional `CompiledKuramotoV1` observation channel slot `0..64`.
    pub kuramoto_obs_idx: Option<usize>,
}

impl Default for ChannelProjectionConfig {
    fn default() -> Self {
        Self {
            mode: PhaseEstimatorMode::Auto,
            center_hz: None,
            transport_latency_s: 0.0,
            transport_jitter_s: 0.0,
            kuramoto_obs_idx: None,
        }
    }
}

impl ChannelProjectionConfig {
    /// Validate numeric bounds on a channel configuration.
    ///
    /// # Errors
    ///
    /// Returns [`SensorProjectorError::InvalidConfig`] when any parameter is non-finite or out of range.
    pub fn validate(&self) -> Result<(), SensorProjectorError> {
        if let Some(hz) = self.center_hz
            && (!hz.is_finite() || hz <= 0.0 || hz > 2_000.0)
        {
            return Err(SensorProjectorError::InvalidConfig(
                "center_hz must be finite and in (0.0, 2000.0] Hz",
            ));
        }
        if !self.transport_latency_s.is_finite()
            || !(0.0..=10.0).contains(&self.transport_latency_s)
        {
            return Err(SensorProjectorError::InvalidConfig(
                "transport_latency_s must be finite and in [0.0, 10.0] s",
            ));
        }
        if !self.transport_jitter_s.is_finite() || !(0.0..=10.0).contains(&self.transport_jitter_s)
        {
            return Err(SensorProjectorError::InvalidConfig(
                "transport_jitter_s must be finite and in [0.0, 10.0] s",
            ));
        }
        if let Some(idx) = self.kuramoto_obs_idx
            && idx >= MAX_KURAMOTO_OBS_CHANNELS
        {
            return Err(SensorProjectorError::InvalidConfig(
                "kuramoto_obs_idx must be less than 64",
            ));
        }
        Ok(())
    }
}

/// Observation tuple formatted directly for `CompiledKuramotoV1::set_observations`.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct KuramotoObsUpdate {
    /// Target `CompiledKuramotoV1` observation slot `0..64`.
    pub obs_idx: usize,
    /// Instantaneous sensor phase $\hat{\theta}_k \in [0, 2\pi)$ in radians.
    pub phase_rad: f64,
    /// Instantaneous angular frequency $\hat{\omega}_k \ge 0$ in radians per second.
    pub omega_rad_s: f64,
    /// Effective coupling quality $q_k \in [0, 1]$ (`0.0` unless Tier-1 active).
    pub quality: f64,
    /// Transport latency $\hat{\tau}_{\text{lat},k} \ge 0$ in seconds for forward-projection.
    pub latency_s: f64,
}

/// Projected phase, amplitude, quality, uncertainty, and routing tier for one channel.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ProjectedChannelObservation {
    /// Source stream identifier from [`SignalFrame::header`].
    pub stream_id: String,
    /// Unique channel index within the frame.
    pub channel_index: u16,
    /// Channel identifier from [`ChannelDescriptor`].
    pub channel_id: String,
    /// Open measurement identifier from [`ChannelDescriptor`].
    pub measure_id: String,
    /// Declared unit string from [`ChannelDescriptor`].
    pub unit_ucum: String,
    /// Concrete estimator mode executed on this channel.
    pub resolved_mode: PhaseEstimatorMode,
    /// Instantaneous phase $\hat{\theta}_k \in [0, 2\pi)$ in radians.
    pub phase_rad: f64,
    /// Envelope amplitude $\hat{a}_k \ge 0$ in declared channel units (`ms` for IBI mode).
    pub amplitude: f64,
    /// Instantaneous angular velocity $\hat{\omega}_k \ge 0$ in radians per second.
    pub omega_rad_s: f64,
    /// Estimator quality $q_k \in [0, 1]$.
    pub quality: f64,
    /// Combined timing uncertainty $\sigma_{\tau,k} \ge 0$ in seconds.
    pub sigma_tau_s: f64,
    /// Phase uncertainty $\Delta\phi_k = \hat{\omega}_k \sigma_{\tau,k} \ge 0$ in radians.
    pub delta_phi_rad: f64,
    /// Transport latency $\hat{\tau}_{\text{lat},k} \ge 0$ in seconds.
    pub latency_s: f64,
    /// Assigned closed-loop routing tier.
    pub tier: SensorRoutingTier,
    /// Optional `CompiledKuramotoV1` observation update when `kuramoto_obs_idx` is configured.
    pub kuramoto_obs: Option<KuramotoObsUpdate>,
}

/// Complete projection output emitted for one ingested [`SignalFrame`].
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct FrameProjectionResult {
    /// Canonical schema identifier (`fluctara.sensor-projector.v1`).
    pub schema: String,
    /// Source frame identifier.
    pub frame_id: String,
    /// Source stream identifier.
    pub stream_id: String,
    /// Evaluated sampling rate in hertz.
    pub sample_rate_hz: f64,
    /// Per-channel projected observations in frame channel order.
    pub channels: Vec<ProjectedChannelObservation>,
    /// Collected `CompiledKuramotoV1` observation slot updates for bound channels.
    pub kuramoto_updates: Vec<KuramotoObsUpdate>,
}

/// Tier-3 empirical phase-coupling summary between two active sensor channels.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct EmpiricalShrinkagePair {
    /// Lexicographically first channel key (`"{stream_id}:{channel_index}"`).
    pub src_key: String,
    /// Lexicographically second channel key (`"{stream_id}:{channel_index}"`).
    pub dst_key: String,
    /// Number of paired active frame observations accumulated.
    pub sample_count: u64,
    /// Empirical Phase-Locking Value (`PLV`) in `[0, 1]`.
    pub plv: f64,
    /// Empirical weighted Phase-Lag Index (`wPLI`, Vinck et al. 2011) in `[0, 1]`.
    pub wpli: f64,
    /// Circular mean phase difference $\operatorname{atan2}(\sum \sin\Delta\theta, \sum \cos\Delta\theta) \in (-\pi, \pi]$.
    pub mean_phase_diff_rad: f64,
}

#[derive(Debug, Clone)]
struct ChannelState {
    initialized: bool,
    dc_mean: f64,
    phi_nco: f64,
    omega_nco: f64,
    last_omega0: f64,
    i1: f64,
    q1: f64,
    i2: f64,
    q2: f64,
    coh_cos: f64,
    coh_sin: f64,
    ibi_rel_jitter: f64,
    phase_est: f64,
    amp_est: f64,
    omega_est: f64,
    last_quality: f64,
    last_latency_s: f64,
    valid_samples: u64,
}

impl Default for ChannelState {
    fn default() -> Self {
        Self {
            initialized: false,
            dc_mean: 0.0,
            phi_nco: 0.0,
            omega_nco: 0.0,
            last_omega0: 0.0,
            i1: 0.0,
            q1: 0.0,
            i2: 0.0,
            q2: 0.0,
            coh_cos: 1.0,
            coh_sin: 0.0,
            ibi_rel_jitter: 0.0,
            phase_est: 0.0,
            amp_est: 0.0,
            omega_est: 0.0,
            last_quality: 0.0,
            last_latency_s: 0.0,
            valid_samples: 0,
        }
    }
}

/// Per-packet signal quality flag supplied on zero-allocation real-time slot ingestion.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RealtimeQualityFlag {
    /// Contiguous finite samples with no quality warning.
    Normal,
    /// Degraded contact/artifact warning (`0.5` quality multiplier).
    Warning,
    /// Discontinuity or invalid packet (`0.0` quality).
    Invalid,
}

/// Stack-allocated channel projection emitted by [`SensorProjector::ingest_realtime_slot`].
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct RealtimeChannelProjection {
    /// Concrete estimator mode executed on this slot.
    pub resolved_mode: PhaseEstimatorMode,
    /// Instantaneous phase $\hat{\theta}_k \in [0, 2\pi)$ in radians.
    pub phase_rad: f64,
    /// Envelope amplitude $\hat{a}_k \ge 0$ (`ms` for IBI mode).
    pub amplitude: f64,
    /// Instantaneous angular velocity $\hat{\omega}_k \ge 0$ in radians per second.
    pub omega_rad_s: f64,
    /// Estimator quality $q_k \in [0, 1]$.
    pub quality: f64,
    /// Combined timing uncertainty $\sigma_{\tau,k} \ge 0$ in seconds.
    pub sigma_tau_s: f64,
    /// Phase uncertainty $\Delta\phi_k = \hat{\omega}_k \sigma_{\tau,k} \ge 0$ in radians.
    pub delta_phi_rad: f64,
    /// Transport latency $\hat{\tau}_{\text{lat},k} \ge 0$ in seconds.
    pub latency_s: f64,
    /// Assigned closed-loop routing tier.
    pub tier: SensorRoutingTier,
    /// Optional `CompiledKuramotoV1` observation update when `kuramoto_obs_idx` is configured.
    pub kuramoto_obs: Option<KuramotoObsUpdate>,
}

#[derive(Debug, Clone)]
struct RealtimeSlot {
    configured: bool,
    active: bool,
    config: ChannelProjectionConfig,
    default_mode: PhaseEstimatorMode,
    nominal_center_hz: f64,
    unit_is_seconds: bool,
    state: ChannelState,
}

impl Default for RealtimeSlot {
    fn default() -> Self {
        Self {
            configured: false,
            active: false,
            config: ChannelProjectionConfig::default(),
            default_mode: PhaseEstimatorMode::CausalQuadraturePll,
            nominal_center_hz: 10.0,
            unit_is_seconds: false,
            state: ChannelState::default(),
        }
    }
}

#[derive(Debug, Clone, Default)]
struct PairAccumulator {
    count: u64,
    sum_cos: f64,
    sum_sin: f64,
    sum_im: f64,
    sum_abs_im: f64,
}

/// Fixed-capacity bank of [`MAX_REALTIME_SLOTS`] (`8`) preallocated real-time sensor slots.
///
/// Executes the identical causal Costas PLL and cardiac inter-beat-interval phase projection
/// as [`SensorProjector`] without maintaining dynamic `BTreeMap` / `BTreeSet` stream registries,
/// keeping real-time AudioWorklet builds compact and allocation-free.
#[derive(Debug, Clone, Default)]
pub struct RealtimeSensorBank {
    slots: [RealtimeSlot; MAX_REALTIME_SLOTS],
}

impl RealtimeSensorBank {
    /// Construct an empty [`RealtimeSensorBank`] with eight unconfigured slots.
    #[must_use]
    pub fn new() -> Self {
        Self::default()
    }

    /// Reset all active slot filter and NCO states while keeping slot configurations.
    pub fn reset(&mut self) {
        for slot in &mut self.slots {
            slot.active = false;
            slot.state = ChannelState::default();
        }
    }

    /// Configure one preallocated zero-allocation real-time sensor slot (`0..8`) for audio worklets.
    ///
    /// Preserves existing causal filter/PLL state when reconfiguring latency or centre frequency
    /// mid-session so hot parameter updates introduce no discontinuity.
    ///
    /// # Errors
    ///
    /// Returns [`SensorProjectorError::InvalidConfig`] when `slot_idx >= MAX_REALTIME_SLOTS`,
    /// `nominal_center_hz` lies outside `(0.0, 2000.0]`, or `config` fails validation.
    pub fn configure_realtime_slot(
        &mut self,
        slot_idx: usize,
        config: ChannelProjectionConfig,
        default_mode: PhaseEstimatorMode,
        nominal_center_hz: f64,
        unit_is_seconds: bool,
    ) -> Result<(), SensorProjectorError> {
        if slot_idx >= MAX_REALTIME_SLOTS {
            return Err(SensorProjectorError::InvalidConfig(
                "realtime slot_idx must be less than 8",
            ));
        }
        if !nominal_center_hz.is_finite()
            || !(0.0 < nominal_center_hz && nominal_center_hz <= 2_000.0)
        {
            return Err(SensorProjectorError::InvalidConfig(
                "nominal_center_hz must be finite and in (0.0, 2000.0] Hz",
            ));
        }
        config.validate()?;
        let slot = &mut self.slots[slot_idx];
        slot.configured = true;
        slot.config = config;
        slot.default_mode = match default_mode {
            PhaseEstimatorMode::Auto => PhaseEstimatorMode::CausalQuadraturePll,
            explicit => explicit,
        };
        slot.nominal_center_hz = nominal_center_hz;
        slot.unit_is_seconds = unit_is_seconds;
        Ok(())
    }

    /// Ingest contiguous `f64` samples into preallocated real-time slot `slot_idx` with zero heap allocations.
    ///
    /// Executes the identical causal quadrature Costas PLL or cardiac inter-beat-interval phase
    /// interpolator and $\Delta\phi_k \le \pi/6$ Tier-1 uncertainty gate as [`SensorProjector::ingest_frame`].
    ///
    /// # Errors
    ///
    /// Returns [`SensorProjectorError`] if `slot_idx >= MAX_REALTIME_SLOTS`, `samples` is empty or
    /// contains non-finite numbers, or `rate_hz` lies outside `[1.0, 4000.0]` Hz.
    pub fn ingest_realtime_slot(
        &mut self,
        slot_idx: usize,
        samples: &[f64],
        rate_hz: f64,
        clock_uncertainty_ns: u64,
        quality_flag: RealtimeQualityFlag,
    ) -> Result<RealtimeChannelProjection, SensorProjectorError> {
        if slot_idx >= MAX_REALTIME_SLOTS {
            return Err(SensorProjectorError::InvalidConfig(
                "realtime slot_idx must be less than 8",
            ));
        }
        if samples.is_empty() || samples.iter().any(|v| !v.is_finite()) {
            return Err(SensorProjectorError::InvalidConfig(
                "samples must be non-empty and contain only finite values",
            ));
        }
        if !rate_hz.is_finite() || !(MIN_SAMPLING_RATE_HZ..=MAX_SAMPLING_RATE_HZ).contains(&rate_hz)
        {
            return Err(SensorProjectorError::UnsupportedSamplingRate { rate_hz });
        }

        let slot = &mut self.slots[slot_idx];
        slot.active = true;
        let resolved_mode = match slot.config.mode {
            PhaseEstimatorMode::Auto => slot.default_mode,
            explicit => explicit,
        };
        let f0_eff = slot
            .config
            .center_hz
            .unwrap_or(slot.nominal_center_hz)
            .max(0.02)
            .min(0.45 * rate_hz);

        let has_invalid = quality_flag == RealtimeQualityFlag::Invalid;
        match resolved_mode {
            _ if has_invalid => coast(&mut slot.state, samples.len(), rate_hz),
            PhaseEstimatorMode::CausalQuadraturePll | PhaseEstimatorMode::Auto => {
                update_pll_slice(&mut slot.state, samples, rate_hz, f0_eff);
            }
            PhaseEstimatorMode::IntervalBeatToPhase => {
                let unit_scale_ms = if slot.unit_is_seconds { 1_000.0 } else { 1.0 };
                update_ibi_slice(&mut slot.state, samples, rate_hz, unit_scale_ms);
            }
        }

        let warn_scale = if quality_flag == RealtimeQualityFlag::Warning {
            0.5
        } else {
            1.0
        };
        let quality = if has_invalid || slot.state.valid_samples == 0 {
            0.0
        } else {
            match resolved_mode {
                PhaseEstimatorMode::IntervalBeatToPhase => {
                    let stability = libm::exp(-2.5 * slot.state.ibi_rel_jitter);
                    (stability * warn_scale).clamp(0.0, 1.0)
                }
                PhaseEstimatorMode::CausalQuadraturePll | PhaseEstimatorMode::Auto => {
                    let r_pll = libm::hypot(slot.state.coh_cos, slot.state.coh_sin).clamp(0.0, 1.0);
                    let warmup_tau = (0.5 * rate_hz).max(4.0);
                    let warmup = 1.0 - libm::exp(-(slot.state.valid_samples as f64) / warmup_tau);
                    let sig_gate = if slot.state.amp_est > 1.0e-9 {
                        1.0
                    } else {
                        0.0
                    };
                    (r_pll * warmup * warn_scale * sig_gate).clamp(0.0, 1.0)
                }
            }
        };

        slot.state.last_quality = quality;
        slot.state.last_latency_s = slot.config.transport_latency_s;

        let clock_sigma_s = (clock_uncertainty_ns as f64) * 1.0e-9;
        let sigma_tau_s = libm::hypot(clock_sigma_s, slot.config.transport_jitter_s);
        let delta_phi_rad = slot.state.omega_est * sigma_tau_s;
        let tier = if quality < MIN_ACTIVE_QUALITY {
            SensorRoutingTier::Inactive
        } else if delta_phi_rad <= TIER1_MAX_PHASE_UNCERTAINTY_RAD {
            SensorRoutingTier::Tier1SubCyclePhaseLock
        } else {
            SensorRoutingTier::Tier2MacroControl
        };

        let kuramoto_obs = slot
            .config
            .kuramoto_obs_idx
            .map(|obs_idx| KuramotoObsUpdate {
                obs_idx,
                phase_rad: slot.state.phase_est,
                omega_rad_s: slot.state.omega_est,
                quality: if tier == SensorRoutingTier::Tier1SubCyclePhaseLock {
                    quality
                } else {
                    0.0
                },
                latency_s: slot.config.transport_latency_s,
            });

        Ok(RealtimeChannelProjection {
            resolved_mode,
            phase_rad: slot.state.phase_est,
            amplitude: slot.state.amp_est,
            omega_rad_s: slot.state.omega_est,
            quality,
            sigma_tau_s,
            delta_phi_rad,
            latency_s: slot.config.transport_latency_s,
            tier,
            kuramoto_obs,
        })
    }

    /// Hot-unplug preallocated real-time slot `slot_idx` without heap allocation, returning a
    /// zero-quality [`KuramotoObsUpdate`] when bound to a Kuramoto observation channel.
    pub fn unplug_realtime_slot(&mut self, slot_idx: usize) -> Option<KuramotoObsUpdate> {
        if slot_idx >= MAX_REALTIME_SLOTS {
            return None;
        }
        let slot = &mut self.slots[slot_idx];
        let phase_rad = slot.state.phase_est;
        let omega_rad_s = slot.state.omega_est;
        let latency_s = if slot.active {
            slot.state.last_latency_s
        } else {
            slot.config.transport_latency_s
        };
        slot.active = false;
        slot.state = ChannelState::default();
        slot.config
            .kuramoto_obs_idx
            .map(|obs_idx| KuramotoObsUpdate {
                obs_idx,
                phase_rad,
                omega_rad_s,
                quality: 0.0,
                latency_s,
            })
    }
}

/// Stateful causal multi-rate, multi-modality `fluctara.frame.v1` phase projector.
#[derive(Debug, Clone, Default)]
pub struct SensorProjector {
    configs: BTreeMap<(String, u16), ChannelProjectionConfig>,
    states: BTreeMap<(String, u16), ChannelState>,
    active_streams: BTreeSet<String>,
    pairs: BTreeMap<(String, String), PairAccumulator>,
    realtime_bank: RealtimeSensorBank,
}

impl SensorProjector {
    /// Construct an empty [`SensorProjector`] with no active streams or channel bindings.
    #[must_use]
    pub fn new() -> Self {
        Self::default()
    }

    /// Bind or update [`ChannelProjectionConfig`] for `(stream_id, channel_index)`.
    ///
    /// Can be called before or mid-session without resetting causal filter or NCO phase state.
    ///
    /// # Errors
    ///
    /// Returns [`SensorProjectorError::InvalidConfig`] when `stream_id` is empty/too long or
    /// numeric bounds fail validation.
    pub fn configure_channel(
        &mut self,
        stream_id: &str,
        channel_index: u16,
        config: ChannelProjectionConfig,
    ) -> Result<(), SensorProjectorError> {
        if stream_id.is_empty()
            || stream_id.chars().count() > 128
            || stream_id.chars().any(char::is_control)
        {
            return Err(SensorProjectorError::InvalidConfig(
                "stream_id must be 1..=128 non-control characters",
            ));
        }
        config.validate()?;
        self.configs
            .insert((stream_id.to_owned(), channel_index), config);
        Ok(())
    }

    /// Parse a JSON [`ChannelProjectionConfig`] and bind it to `(stream_id, channel_index)`.
    ///
    /// # Errors
    ///
    /// Returns [`SensorProjectorError`] if JSON decoding fails or configuration bounds fail.
    pub fn configure_channel_json(
        &mut self,
        stream_id: &str,
        channel_index: u16,
        config_json: &str,
    ) -> Result<(), SensorProjectorError> {
        let config: ChannelProjectionConfig =
            serde_json::from_str(config_json).map_err(|_| SensorProjectorError::InvalidJson)?;
        self.configure_channel(stream_id, channel_index, config)
    }

    /// Parse and validate a JSON-encoded [`SignalFrame`] and project all of its channels.
    ///
    /// # Errors
    ///
    /// Returns [`SensorProjectorError`] if JSON decoding, `fluctara.frame.v1` validation,
    /// sampling-rate bounds, or stream capacity checks fail.
    pub fn ingest_frame_json(
        &mut self,
        frame_json: &str,
    ) -> Result<FrameProjectionResult, SensorProjectorError> {
        let frame: SignalFrame =
            serde_json::from_str(frame_json).map_err(|_| SensorProjectorError::InvalidJson)?;
        self.ingest_frame(&frame)
    }

    /// Validate and causally project one [`SignalFrame`] across all channels.
    ///
    /// # Errors
    ///
    /// Returns [`SensorProjectorError`] if the frame violates `fluctara.frame.v1`, its rational
    /// sampling rate lies outside `[1.0, 4000.0]` Hz, or [`MAX_SENSOR_STREAMS`] is exceeded.
    pub fn ingest_frame(
        &mut self,
        frame: &SignalFrame,
    ) -> Result<FrameProjectionResult, SensorProjectorError> {
        frame.validate()?;
        let rate_hz =
            (frame.sampling_rate.numerator_hz as f64) / (frame.sampling_rate.denominator as f64);
        if !rate_hz.is_finite() || !(MIN_SAMPLING_RATE_HZ..=MAX_SAMPLING_RATE_HZ).contains(&rate_hz)
        {
            return Err(SensorProjectorError::UnsupportedSamplingRate { rate_hz });
        }

        let stream_id = &frame.header.stream_id;
        if !self.active_streams.contains(stream_id)
            && self.active_streams.len() >= MAX_SENSOR_STREAMS
        {
            return Err(SensorProjectorError::StreamCapacityExhausted {
                max: MAX_SENSOR_STREAMS,
            });
        }
        self.active_streams.insert(stream_id.clone());

        let sample_count = frame.sample_count as usize;
        let chan_count = frame.channels.len();
        let mut missing_mask = vec![false; sample_count];
        for span in &frame.missing {
            let start = span.offset as usize;
            let end = (span.offset + span.length) as usize;
            for flag in &mut missing_mask[start..end] {
                *flag = true;
            }
        }
        let missing_count = missing_mask.iter().filter(|&&m| m).count();
        let unread = vec![true; sample_count];
        let clock_sigma_s = (frame.header.time.uncertainty_ns as f64) * 1.0e-9;
        let missing_sigma_s = (missing_count as f64) / rate_hz;

        let mut projected = Vec::with_capacity(chan_count);
        let mut kuramoto_updates = Vec::new();
        let mut touched_keys = Vec::with_capacity(chan_count);

        for (pos, descriptor) in frame.channels.iter().enumerate() {
            let key = (stream_id.clone(), descriptor.index);
            let config = self.configs.get(&key);
            if config.is_none()
                && matches!(
                    descriptor.measure_id.as_str(),
                    "electrode.impedance"
                        | "exg.auxiliary"
                        | "optical.count"
                        | "device.battery_charge"
                        | "device.battery_level"
                        | "event.marker"
                )
            {
                self.states.remove(&key);
                continue;
            }
            let cfg = config.cloned().unwrap_or_default();
            let (resolved_mode, f0_eff) = resolve_mode_and_center_hz(&cfg, descriptor, rate_hz);
            let (has_invalid, has_warning) = channel_quality_flags(frame, descriptor.index);

            // Samples marked invalid move no filter; the phase runs on as over a missing span.
            let skipped = if has_invalid { &unread } else { &missing_mask };

            let state = self.states.entry(key.clone()).or_default();
            match resolved_mode {
                PhaseEstimatorMode::CausalQuadraturePll | PhaseEstimatorMode::Auto => {
                    update_pll_channel(
                        state,
                        &frame.samples,
                        frame.layout,
                        pos,
                        chan_count,
                        sample_count,
                        skipped,
                        rate_hz,
                        f0_eff,
                    );
                }
                PhaseEstimatorMode::IntervalBeatToPhase => {
                    update_ibi_channel(
                        state,
                        &frame.samples,
                        frame.layout,
                        pos,
                        chan_count,
                        sample_count,
                        skipped,
                        rate_hz,
                        &descriptor.unit_ucum,
                    );
                }
            }

            let valid_ratio = ((sample_count - missing_count) as f64) / (sample_count as f64);
            let warn_scale = if has_warning { 0.5 } else { 1.0 };
            let quality = if has_invalid || valid_ratio == 0.0 || state.valid_samples == 0 {
                0.0
            } else {
                match resolved_mode {
                    PhaseEstimatorMode::IntervalBeatToPhase => {
                        let stability = libm::exp(-2.5 * state.ibi_rel_jitter);
                        (stability * valid_ratio * warn_scale).clamp(0.0, 1.0)
                    }
                    PhaseEstimatorMode::CausalQuadraturePll | PhaseEstimatorMode::Auto => {
                        let r_pll = libm::hypot(state.coh_cos, state.coh_sin).clamp(0.0, 1.0);
                        let warmup_tau = (0.5 * rate_hz).max(4.0);
                        let warmup = 1.0 - libm::exp(-(state.valid_samples as f64) / warmup_tau);
                        let sig_gate = if state.amp_est > 1.0e-9 { 1.0 } else { 0.0 };
                        (r_pll * warmup * valid_ratio * warn_scale * sig_gate).clamp(0.0, 1.0)
                    }
                }
            };

            state.last_quality = quality;
            state.last_latency_s = cfg.transport_latency_s;

            let sigma_tau_s = libm::sqrt(
                clock_sigma_s * clock_sigma_s
                    + cfg.transport_jitter_s * cfg.transport_jitter_s
                    + missing_sigma_s * missing_sigma_s,
            );
            let delta_phi_rad = state.omega_est * sigma_tau_s;
            let tier = if quality < MIN_ACTIVE_QUALITY {
                SensorRoutingTier::Inactive
            } else if delta_phi_rad <= TIER1_MAX_PHASE_UNCERTAINTY_RAD {
                SensorRoutingTier::Tier1SubCyclePhaseLock
            } else {
                SensorRoutingTier::Tier2MacroControl
            };

            let kuramoto_obs = cfg.kuramoto_obs_idx.map(|obs_idx| {
                let obs = KuramotoObsUpdate {
                    obs_idx,
                    phase_rad: state.phase_est,
                    omega_rad_s: state.omega_est,
                    quality: if tier == SensorRoutingTier::Tier1SubCyclePhaseLock {
                        quality
                    } else {
                        0.0
                    },
                    latency_s: cfg.transport_latency_s,
                };
                kuramoto_updates.push(obs);
                obs
            });

            touched_keys.push(key);
            projected.push(ProjectedChannelObservation {
                stream_id: stream_id.clone(),
                channel_index: descriptor.index,
                channel_id: descriptor.channel_id.clone(),
                measure_id: descriptor.measure_id.clone(),
                unit_ucum: descriptor.unit_ucum.clone(),
                resolved_mode,
                phase_rad: state.phase_est,
                amplitude: state.amp_est,
                omega_rad_s: state.omega_est,
                quality,
                sigma_tau_s,
                delta_phi_rad,
                latency_s: cfg.transport_latency_s,
                tier,
                kuramoto_obs,
            });
        }

        self.accumulate_shrinkage(&touched_keys);

        Ok(FrameProjectionResult {
            schema: SENSOR_PROJECTOR_SCHEMA_V1.into(),
            frame_id: frame.header.frame_id.clone(),
            stream_id: stream_id.clone(),
            sample_rate_hz: rate_hz,
            channels: projected,
            kuramoto_updates,
        })
    }

    /// Hot-unplug `stream_id` mid-session, clearing its active state and returning zero-quality
    /// [`KuramotoObsUpdate`] entries so bound `CompiledKuramotoV1` $H_{ik}$ slots detach smoothly.
    pub fn unplug_stream(&mut self, stream_id: &str) -> Vec<KuramotoObsUpdate> {
        self.active_streams.remove(stream_id);
        let state_keys: Vec<(String, u16)> = self
            .states
            .keys()
            .filter(|(s, _)| s == stream_id)
            .cloned()
            .collect();
        let mut updates = Vec::new();
        let mut seen_obs = BTreeSet::new();

        for key in state_keys {
            let prev = self.states.remove(&key);
            if let Some(cfg) = self.configs.get(&key)
                && let Some(obs_idx) = cfg.kuramoto_obs_idx
                && seen_obs.insert(obs_idx)
            {
                let (phase_rad, omega_rad_s, latency_s) = prev
                    .map(|st| (st.phase_est, st.omega_est, st.last_latency_s))
                    .unwrap_or((0.0, 0.0, cfg.transport_latency_s));
                updates.push(KuramotoObsUpdate {
                    obs_idx,
                    phase_rad,
                    omega_rad_s,
                    quality: 0.0,
                    latency_s,
                });
            }
        }
        for ((s, _), cfg) in &self.configs {
            if s == stream_id
                && let Some(obs_idx) = cfg.kuramoto_obs_idx
                && seen_obs.insert(obs_idx)
            {
                updates.push(KuramotoObsUpdate {
                    obs_idx,
                    phase_rad: 0.0,
                    omega_rad_s: 0.0,
                    quality: 0.0,
                    latency_s: cfg.transport_latency_s,
                });
            }
        }
        updates
    }

    /// Return the number of currently active plugged `stream_id` sources.
    #[must_use]
    pub fn active_stream_count(&self) -> usize {
        self.active_streams.len()
    }

    /// Return Tier-3 empirical `PLV` and `wPLI` shrinkage summaries across active channel pairs.
    #[must_use]
    pub fn empirical_shrinkage_pairs(&self) -> Vec<EmpiricalShrinkagePair> {
        self.pairs
            .iter()
            .filter(|(_, acc)| acc.count > 0)
            .map(|((src_key, dst_key), acc)| {
                let n = acc.count as f64;
                let plv = (libm::hypot(acc.sum_cos, acc.sum_sin) / n).clamp(0.0, 1.0);
                let wpli = if acc.sum_abs_im > 1.0e-18 {
                    (libm::fabs(acc.sum_im) / acc.sum_abs_im).clamp(0.0, 1.0)
                } else {
                    0.0
                };
                let mean_phase_diff_rad = libm::atan2(acc.sum_sin, acc.sum_cos);
                EmpiricalShrinkagePair {
                    src_key: src_key.clone(),
                    dst_key: dst_key.clone(),
                    sample_count: acc.count,
                    plv,
                    wpli,
                    mean_phase_diff_rad,
                }
            })
            .collect()
    }

    /// Clear all active stream states and empirical shrinkage accumulators while keeping channel configs.
    pub fn reset(&mut self) {
        self.states.clear();
        self.active_streams.clear();
        self.pairs.clear();
        self.realtime_bank.reset();
    }

    /// Configure one preallocated zero-allocation real-time sensor slot (`0..8`) for audio worklets.
    ///
    /// Preserves existing causal filter/PLL state when reconfiguring latency or centre frequency
    /// mid-session so hot parameter updates introduce no discontinuity.
    ///
    /// # Errors
    ///
    /// Returns [`SensorProjectorError::InvalidConfig`] when `slot_idx >= MAX_REALTIME_SLOTS`,
    /// `nominal_center_hz` lies outside `(0.0, 2000.0]`, or `config` fails validation.
    pub fn configure_realtime_slot(
        &mut self,
        slot_idx: usize,
        config: ChannelProjectionConfig,
        default_mode: PhaseEstimatorMode,
        nominal_center_hz: f64,
        unit_is_seconds: bool,
    ) -> Result<(), SensorProjectorError> {
        self.realtime_bank.configure_realtime_slot(
            slot_idx,
            config,
            default_mode,
            nominal_center_hz,
            unit_is_seconds,
        )
    }

    /// Ingest contiguous `f64` samples into preallocated real-time slot `slot_idx` with zero heap allocations.
    ///
    /// Executes the identical causal quadrature Costas PLL or cardiac inter-beat-interval phase
    /// interpolator and $\Delta\phi_k \le \pi/6$ Tier-1 uncertainty gate as [`Self::ingest_frame`].
    ///
    /// # Errors
    ///
    /// Returns [`SensorProjectorError`] if `slot_idx >= MAX_REALTIME_SLOTS`, `samples` is empty or
    /// contains non-finite numbers, or `rate_hz` lies outside `[1.0, 4000.0]` Hz.
    pub fn ingest_realtime_slot(
        &mut self,
        slot_idx: usize,
        samples: &[f64],
        rate_hz: f64,
        clock_uncertainty_ns: u64,
        quality_flag: RealtimeQualityFlag,
    ) -> Result<RealtimeChannelProjection, SensorProjectorError> {
        self.realtime_bank.ingest_realtime_slot(
            slot_idx,
            samples,
            rate_hz,
            clock_uncertainty_ns,
            quality_flag,
        )
    }

    /// Hot-unplug preallocated real-time slot `slot_idx` without heap allocation, returning a
    /// zero-quality [`KuramotoObsUpdate`] when bound to a Kuramoto observation channel.
    pub fn unplug_realtime_slot(&mut self, slot_idx: usize) -> Option<KuramotoObsUpdate> {
        self.realtime_bank.unplug_realtime_slot(slot_idx)
    }

    fn accumulate_shrinkage(&mut self, touched_keys: &[(String, u16)]) {
        struct ActiveChannelRef {
            key: (String, u16),
            label: String,
            phase: f64,
            amp: f64,
            quality: f64,
        }
        let touched_set: BTreeSet<&(String, u16)> = touched_keys.iter().collect();
        let active: Vec<ActiveChannelRef> = self
            .states
            .iter()
            .filter(|((s, _), st)| {
                self.active_streams.contains(s) && st.last_quality >= MIN_ACTIVE_QUALITY
            })
            .map(|(k, st)| ActiveChannelRef {
                key: k.clone(),
                label: format!("{}:{}", k.0, k.1),
                phase: st.phase_est,
                amp: st.amp_est,
                quality: st.last_quality,
            })
            .collect();

        for i in 0..active.len() {
            for j in (i + 1)..active.len() {
                if !touched_set.contains(&active[i].key) && !touched_set.contains(&active[j].key) {
                    continue;
                }
                let (first, second) = if active[i].label <= active[j].label {
                    (&active[i], &active[j])
                } else {
                    (&active[j], &active[i])
                };
                let pair_key = (first.label.clone(), second.label.clone());
                if !self.pairs.contains_key(&pair_key) && self.pairs.len() >= MAX_SHRINKAGE_PAIRS {
                    continue;
                }
                let dtheta = first.phase - second.phase;
                let (sin_d, cos_d) = libm::sincos(dtheta);
                let weight = (first.amp * second.amp).max(1.0e-12) * first.quality * second.quality;
                let acc = self.pairs.entry(pair_key).or_default();
                acc.count += 1;
                acc.sum_cos += cos_d;
                acc.sum_sin += sin_d;
                acc.sum_im += weight * sin_d;
                acc.sum_abs_im += libm::fabs(weight * sin_d);
            }
        }
    }
}

#[inline]
fn sample_at(
    payload: &SamplePayload,
    layout: SampleLayout,
    chan_pos: usize,
    chan_count: usize,
    sample_count: usize,
    sample_idx: usize,
) -> f64 {
    let flat_idx = match layout {
        SampleLayout::ChannelMajor => chan_pos * sample_count + sample_idx,
        SampleLayout::SampleMajor => sample_idx * chan_count + chan_pos,
    };
    match payload {
        SamplePayload::Float32(v) => f64::from(v[flat_idx]),
        SamplePayload::Float64(v) => v[flat_idx],
        SamplePayload::Int16(v) => f64::from(v[flat_idx]),
        SamplePayload::Int32(v) => f64::from(v[flat_idx]),
    }
}

fn channel_quality_flags(frame: &SignalFrame, channel_index: u16) -> (bool, bool) {
    let mut invalid = false;
    let mut warning = false;
    for item in &frame.header.quality {
        if item.channel_index.is_none() || item.channel_index == Some(channel_index) {
            match item.severity {
                QualitySeverity::Invalid => invalid = true,
                QualitySeverity::Warning => warning = true,
                QualitySeverity::Information => {}
            }
        }
    }
    (invalid, warning)
}

fn resolve_mode_and_center_hz(
    cfg: &ChannelProjectionConfig,
    descriptor: &ChannelDescriptor,
    rate_hz: f64,
) -> (PhaseEstimatorMode, f64) {
    let m = descriptor.measure_id.to_ascii_lowercase();
    let u = descriptor.unit_ucum.to_ascii_lowercase();
    let mode = match cfg.mode {
        PhaseEstimatorMode::Auto => {
            if (m.contains("rr") || m.contains("ibi") || m.contains("interbeat"))
                && (u == "ms" || u == "s")
            {
                PhaseEstimatorMode::IntervalBeatToPhase
            } else {
                PhaseEstimatorMode::CausalQuadraturePll
            }
        }
        explicit => explicit,
    };
    let nominal_hz = cfg.center_hz.unwrap_or_else(|| infer_nominal_center_hz(&m));
    let clamped_hz = nominal_hz.clamp(0.02, 0.45 * rate_hz);
    (mode, clamped_hz)
}

fn infer_nominal_center_hz(measure_lower: &str) -> f64 {
    if measure_lower.contains("resp")
        || measure_lower.contains("breath")
        || measure_lower.contains("fnirs")
        || measure_lower.contains("hbo")
        || measure_lower.contains("hbr")
        || measure_lower.contains("eda")
        || measure_lower.contains("gsr")
        || measure_lower.contains("temp")
        || measure_lower.contains("pupil")
    {
        0.10
    } else if measure_lower.contains("hr")
        || measure_lower.contains("ppg")
        || measure_lower.contains("ecg")
        || measure_lower.contains("pulse")
        || measure_lower.contains("cardiac")
    {
        1.20
    } else if measure_lower.contains("delta")
        || measure_lower.contains("sws")
        || measure_lower.contains("slow_wave")
    {
        1.00
    } else if measure_lower.contains("theta") {
        6.00
    } else if measure_lower.contains("smr") {
        14.00
    } else if measure_lower.contains("beta") {
        20.00
    } else if measure_lower.contains("gamma") {
        40.00
    } else if measure_lower.contains("emg") {
        60.00
    } else {
        10.00
    }
}

#[inline]
fn dc_blocker_phase_lead(alpha_dc: f64, omega_rad_s: f64, dt: f64) -> f64 {
    // Exact discrete-time phase lead of H_dc(z) = a (1 - z^-1) / (1 - a z^-1) with a = 1 - alpha_dc:
    // arg H_dc(e^{j w dt}) = atan2(alpha_dc * cos(w dt / 2), (2 - alpha_dc) * sin(w dt / 2)).
    let w_dt = (omega_rad_s * dt).clamp(1.0e-12, PI - 1.0e-12);
    let (sin_h, cos_h) = libm::sincos(0.5 * w_dt);
    libm::atan2(alpha_dc * cos_h, (2.0 - alpha_dc) * sin_h)
}

#[inline]
fn step_ibi_sample(state: &mut ChannelState, ibi_ms: f64, fallback_dt: f64) {
    if (200.0..=3_000.0).contains(&ibi_ms) {
        let rr_s = ibi_ms * 1.0e-3;
        let omega_beat = TAU / rr_s;
        if state.valid_samples > 0 && state.amp_est > 0.0 {
            let rel_diff = libm::fabs(ibi_ms - state.amp_est) / state.amp_est;
            state.ibi_rel_jitter += 0.25 * (rel_diff - state.ibi_rel_jitter);
        }
        state.initialized = true;
        state.amp_est = ibi_ms;
        state.omega_est = omega_beat;
        // Each valid inter-beat interval spans one full cardiac cycle (omega_beat * rr_s == TAU),
        // anchoring beat arrival at phase 0 modulo 2*pi independently of transport frame rate.
        state.phase_est = 0.0;
        state.valid_samples += 1;
    } else if state.initialized {
        let elapsed_s = if ibi_ms.is_finite() && ibi_ms > 0.0 && ibi_ms <= 60_000.0 {
            ibi_ms * 1.0e-3
        } else {
            fallback_dt
        };
        state.phase_est = wrap_tau(state.phase_est + state.omega_est * elapsed_s);
    }
}

#[allow(clippy::too_many_arguments)]
fn update_pll_channel(
    state: &mut ChannelState,
    payload: &SamplePayload,
    layout: SampleLayout,
    chan_pos: usize,
    chan_count: usize,
    sample_count: usize,
    missing_mask: &[bool],
    rate_hz: f64,
    f0_eff: f64,
) {
    let dt = 1.0 / rate_hz;
    let omega0 = TAU * f0_eff;
    if !state.initialized || libm::fabs(state.last_omega0 - omega0) > 1.0e-9 {
        state.omega_nco = omega0;
        state.omega_est = omega0;
        state.last_omega0 = omega0;
    }

    let f_dc = (0.05 * f0_eff).min(0.5);
    let alpha_dc = -libm::expm1(-TAU * f_dc * dt);
    let b_lp = (0.35 * f0_eff).min(0.20 * rate_hz);
    let alpha_lp = 1.0 - libm::exp(-TAU * b_lp * dt);
    let w_pll = TAU * (0.15 * f0_eff).min(0.08 * rate_hz);
    let kp = SQRT_2 * w_pll;
    let ki = w_pll * w_pll;
    let alpha_q = 1.0 - libm::exp(-TAU * (0.20 * f0_eff).min(0.10 * rate_hz) * dt);

    for (s, &is_missing) in missing_mask.iter().enumerate().take(sample_count) {
        if is_missing {
            state.phi_nco = wrap_tau(state.phi_nco + state.omega_nco * dt);
            let phi_dc = dc_blocker_phase_lead(alpha_dc, state.omega_nco, dt);
            state.phase_est = wrap_tau(state.phi_nco - phi_dc);
            continue;
        }
        let x = sample_at(payload, layout, chan_pos, chan_count, sample_count, s);
        if !state.initialized {
            state.dc_mean = x;
            state.initialized = true;
        }
        state.dc_mean += alpha_dc * (x - state.dc_mean);
        let x_zero = x - state.dc_mean;
        let (sin_p, cos_p) = libm::sincos(state.phi_nco);
        let u_i = 2.0 * x_zero * cos_p;
        let u_q = -2.0 * x_zero * sin_p;

        state.i1 += alpha_lp * (u_i - state.i1);
        state.q1 += alpha_lp * (u_q - state.q1);
        state.i2 += alpha_lp * (state.i1 - state.i2);
        state.q2 += alpha_lp * (state.q1 - state.q2);

        let amp = libm::hypot(state.i2, state.q2);
        let err = if amp > 1.0e-12 {
            libm::atan2(state.q2, state.i2)
        } else {
            0.0
        };
        let (sin_e, cos_e) = libm::sincos(err);
        state.coh_cos += alpha_q * (cos_e - state.coh_cos);
        state.coh_sin += alpha_q * (sin_e - state.coh_sin);

        let phi_dc = dc_blocker_phase_lead(alpha_dc, state.omega_nco, dt);
        state.amp_est = amp;
        state.phase_est = wrap_tau(state.phi_nco + err - phi_dc);
        state.omega_nco = (state.omega_nco + ki * err * dt)
            .max(0.5 * omega0)
            .min(1.5 * omega0);
        let omega_inst = (state.omega_nco + kp * err)
            .max(0.25 * omega0)
            .min(2.0 * omega0);
        state.omega_est = omega_inst;
        state.phi_nco = wrap_tau(state.phi_nco + omega_inst * dt);
        state.valid_samples += 1;
    }
}

#[allow(clippy::too_many_arguments)]
fn update_ibi_channel(
    state: &mut ChannelState,
    payload: &SamplePayload,
    layout: SampleLayout,
    chan_pos: usize,
    chan_count: usize,
    sample_count: usize,
    missing_mask: &[bool],
    rate_hz: f64,
    unit_ucum: &str,
) {
    let unit_scale_ms = if unit_ucum.eq_ignore_ascii_case("s") {
        1_000.0
    } else {
        1.0
    };
    let dt = 1.0 / rate_hz;
    for (s, &is_missing) in missing_mask.iter().enumerate().take(sample_count) {
        if is_missing {
            state.phase_est = wrap_tau(state.phase_est + state.omega_est * dt);
            continue;
        }
        let ibi_ms =
            sample_at(payload, layout, chan_pos, chan_count, sample_count, s) * unit_scale_ms;
        step_ibi_sample(state, ibi_ms, dt);
    }
}

fn update_pll_slice(state: &mut ChannelState, samples: &[f64], rate_hz: f64, f0_eff: f64) {
    let dt = 1.0 / rate_hz;
    let omega0 = TAU * f0_eff;
    if !state.initialized || libm::fabs(state.last_omega0 - omega0) > 1.0e-9 {
        state.omega_nco = omega0;
        state.omega_est = omega0;
        state.last_omega0 = omega0;
    }

    let f_dc = (0.05 * f0_eff).min(0.5);
    let alpha_dc = -libm::expm1(-TAU * f_dc * dt);
    let b_lp = (0.35 * f0_eff).min(0.20 * rate_hz);
    let alpha_lp = 1.0 - libm::exp(-TAU * b_lp * dt);
    let w_pll = TAU * (0.15 * f0_eff).min(0.08 * rate_hz);
    let kp = SQRT_2 * w_pll;
    let ki = w_pll * w_pll;
    let alpha_q = 1.0 - libm::exp(-TAU * (0.20 * f0_eff).min(0.10 * rate_hz) * dt);

    for &x in samples {
        if !state.initialized {
            state.dc_mean = x;
            state.initialized = true;
        }
        state.dc_mean += alpha_dc * (x - state.dc_mean);
        let x_zero = x - state.dc_mean;
        let (sin_p, cos_p) = libm::sincos(state.phi_nco);
        let u_i = 2.0 * x_zero * cos_p;
        let u_q = -2.0 * x_zero * sin_p;

        state.i1 += alpha_lp * (u_i - state.i1);
        state.q1 += alpha_lp * (u_q - state.q1);
        state.i2 += alpha_lp * (state.i1 - state.i2);
        state.q2 += alpha_lp * (state.q1 - state.q2);

        let amp = libm::hypot(state.i2, state.q2);
        let err = if amp > 1.0e-12 {
            libm::atan2(state.q2, state.i2)
        } else {
            0.0
        };
        let (sin_e, cos_e) = libm::sincos(err);
        state.coh_cos += alpha_q * (cos_e - state.coh_cos);
        state.coh_sin += alpha_q * (sin_e - state.coh_sin);

        let phi_dc = dc_blocker_phase_lead(alpha_dc, state.omega_nco, dt);
        state.amp_est = amp;
        state.phase_est = wrap_tau(state.phi_nco + err - phi_dc);
        state.omega_nco = (state.omega_nco + ki * err * dt)
            .max(0.5 * omega0)
            .min(1.5 * omega0);
        let omega_inst = (state.omega_nco + kp * err)
            .max(0.25 * omega0)
            .min(2.0 * omega0);
        state.omega_est = omega_inst;
        state.phi_nco = wrap_tau(state.phi_nco + omega_inst * dt);
        state.valid_samples += 1;
    }
}

/// Carry a slot's phase over `count` samples that cannot be read, as over a missing span.
fn coast(state: &mut ChannelState, count: usize, rate_hz: f64) {
    let seconds = count as f64 / rate_hz;
    state.phi_nco = wrap_tau(state.phi_nco + state.omega_nco * seconds);
    state.phase_est = wrap_tau(state.phase_est + state.omega_est * seconds);
}

fn update_ibi_slice(state: &mut ChannelState, samples: &[f64], rate_hz: f64, unit_scale_ms: f64) {
    let dt = 1.0 / rate_hz;
    for &raw in samples {
        step_ibi_sample(state, raw * unit_scale_ms, dt);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use fluctara_types::frame::{
        FRAME_SCHEMA_V1, FrameHeader, MissingSpan, PrivacyClass, QualityAnnotation, SamplingRate,
        SourceIdentity,
    };
    use fluctara_types::time::{SCIENTIFIC_TIME_SCHEMA_V1, TimeOrigin, TimePoint, TimeRole};

    struct FrameSpec<'a> {
        stream_id: &'a str,
        seq: u64,
        rate: (u64, u64),
        uncertainty_ns: u64,
        layout: SampleLayout,
        channels: Vec<ChannelDescriptor>,
        samples: SamplePayload,
        missing: Vec<MissingSpan>,
        quality: Vec<QualityAnnotation>,
    }

    fn make_frame(spec: FrameSpec<'_>) -> SignalFrame {
        let chan_len = spec.channels.len().max(1);
        let flat_len = match &spec.samples {
            SamplePayload::Float32(v) => v.len(),
            SamplePayload::Float64(v) => v.len(),
            SamplePayload::Int16(v) => v.len(),
            SamplePayload::Int32(v) => v.len(),
        };
        SignalFrame {
            header: FrameHeader {
                schema: FRAME_SCHEMA_V1.into(),
                frame_id: format!("{}:{}", spec.stream_id, spec.seq),
                stream_id: spec.stream_id.into(),
                source: SourceIdentity {
                    source_id: format!("src-{}", spec.stream_id),
                    source_kind: "sensor.generic".into(),
                    manufacturer: None,
                    model: None,
                    firmware: None,
                    hardware_id_hash: None,
                    simulated: true,
                },
                time: TimePoint {
                    schema: SCIENTIFIC_TIME_SCHEMA_V1.into(),
                    role: TimeRole::SyntheticSimulation,
                    origin: TimeOrigin::Synthetic,
                    domain_id: format!("simulation:{}", spec.stream_id),
                    epoch_id: "ep-1".into(),
                    ticks: spec.seq * 100_000_000,
                    sequence: Some(spec.seq),
                    uncertainty_ns: spec.uncertainty_ns,
                },
                privacy_class: PrivacyClass::Health,
                authorization_refs: vec![],
                quality: spec.quality,
                calibration_refs: vec![],
                transformation_refs: vec![],
            },
            sampling_rate: SamplingRate {
                numerator_hz: spec.rate.0,
                denominator: spec.rate.1,
            },
            sample_count: (flat_len / chan_len) as u64,
            layout: spec.layout,
            channels: spec.channels,
            samples: spec.samples,
            missing: spec.missing,
            extensions: BTreeMap::new(),
        }
    }

    fn desc(index: u16, id: &str, measure: &str, unit: &str) -> ChannelDescriptor {
        ChannelDescriptor {
            index,
            channel_id: id.into(),
            measure_id: measure.into(),
            unit_ucum: unit.into(),
            axes: vec![],
            body_site: None,
        }
    }

    #[test]
    fn pll_tracks_phase_and_routes_tier1_vs_tier2_by_uncertainty() {
        let mut proj = SensorProjector::new();
        proj.configure_channel(
            "eeg",
            0,
            ChannelProjectionConfig {
                mode: PhaseEstimatorMode::CausalQuadraturePll,
                center_hz: Some(10.0),
                transport_latency_s: 0.003,
                transport_jitter_s: 0.001,
                kuramoto_obs_idx: Some(2),
            },
        )
        .unwrap();

        let fs = 250.0;
        let phase_offset = 1.05_f64;
        let samples: Vec<f64> = (0..500)
            .map(|n| 30.0 * libm::cos(TAU * 10.0 * (n as f64) / fs + phase_offset))
            .collect();
        let frame = make_frame(FrameSpec {
            stream_id: "eeg",
            seq: 1,
            rate: (250, 1),
            uncertainty_ns: 500_000,
            layout: SampleLayout::ChannelMajor,
            channels: vec![desc(0, "pz", "eeg.alpha", "uV")],
            samples: SamplePayload::Float64(samples),
            missing: vec![],
            quality: vec![],
        });
        let res = proj.ingest_frame(&frame).unwrap();
        let obs = &res.channels[0];
        assert_eq!(obs.tier, SensorRoutingTier::Tier1SubCyclePhaseLock);
        assert!(obs.quality > 0.85);
        assert!((obs.omega_rad_s - TAU * 10.0).abs() < 2.0);
        let expected_last = wrap_tau(TAU * 10.0 * (499.0 / fs) + phase_offset);
        let diff = libm::atan2(
            libm::sin(obs.phase_rad - expected_last),
            libm::cos(obs.phase_rad - expected_last),
        )
        .abs();
        assert!(diff < 0.15, "phase error {diff} rad exceeded 0.15 rad");
        assert_eq!(res.kuramoto_updates.len(), 1);
        assert_eq!(res.kuramoto_updates[0].obs_idx, 2);
        assert!(res.kuramoto_updates[0].quality > 0.85);

        let high_jitter_samples: Vec<f64> = (500..600)
            .map(|n| 30.0 * libm::cos(TAU * 10.0 * (n as f64) / fs + phase_offset))
            .collect();
        let frame_t2 = make_frame(FrameSpec {
            stream_id: "eeg",
            seq: 2,
            rate: (250, 1),
            uncertainty_ns: 20_000_000,
            layout: SampleLayout::ChannelMajor,
            channels: vec![desc(0, "pz", "eeg.alpha", "uV")],
            samples: SamplePayload::Float64(high_jitter_samples),
            missing: vec![],
            quality: vec![],
        });
        let res_t2 = proj.ingest_frame(&frame_t2).unwrap();
        assert_eq!(
            res_t2.channels[0].tier,
            SensorRoutingTier::Tier2MacroControl
        );
        assert_eq!(res_t2.kuramoto_updates[0].quality, 0.0);
    }

    #[test]
    fn supports_1hz_to_4000hz_all_encodings_layouts_missing_quality_and_hot_unplug() {
        let mut proj = SensorProjector::new();
        proj.configure_channel(
            "ibi.ble",
            0,
            ChannelProjectionConfig {
                mode: PhaseEstimatorMode::Auto,
                center_hz: None,
                transport_latency_s: 0.015,
                transport_jitter_s: 0.005,
                kuramoto_obs_idx: Some(5),
            },
        )
        .unwrap();

        let frame_1hz = make_frame(FrameSpec {
            stream_id: "ibi.ble",
            seq: 1,
            rate: (1, 1),
            uncertainty_ns: 2_000_000,
            layout: SampleLayout::ChannelMajor,
            channels: vec![desc(0, "rr", "cardiac.rr_interval", "ms")],
            samples: SamplePayload::Int16(vec![1000, 1005, 998, 1002]),
            missing: vec![],
            quality: vec![],
        });
        let r1 = proj.ingest_frame(&frame_1hz).unwrap();
        assert_eq!(
            r1.channels[0].resolved_mode,
            PhaseEstimatorMode::IntervalBeatToPhase
        );
        assert_eq!(
            r1.channels[0].tier,
            SensorRoutingTier::Tier1SubCyclePhaseLock
        );
        assert!(r1.channels[0].quality > 0.9);

        let mut interleaved = Vec::with_capacity(800);
        for n in 0..400 {
            let t = (n as f64) / 4000.0;
            let c0 = (20.0 * libm::cos(TAU * 40.0 * t)) as f32;
            let c1 = (15.0 * libm::cos(TAU * 40.0 * t - 0.6)) as f32;
            interleaved.push(c0);
            interleaved.push(c1);
        }
        let frame_4khz = make_frame(FrameSpec {
            stream_id: "fast.emg",
            seq: 1,
            rate: (4000, 1),
            uncertainty_ns: 100_000,
            layout: SampleLayout::SampleMajor,
            channels: vec![
                desc(0, "ch0", "eeg.gamma", "uV"),
                desc(1, "ch1", "eeg.gamma", "uV"),
            ],
            samples: SamplePayload::Float32(interleaved),
            missing: vec![MissingSpan {
                offset: 50,
                length: 10,
                reason: "packet_drop".into(),
            }],
            quality: vec![QualityAnnotation {
                code: "contact_impedance_elevated".into(),
                severity: QualitySeverity::Warning,
                channel_index: Some(1),
                detail: None,
            }],
        });
        let r4k = proj.ingest_frame(&frame_4khz).unwrap();
        assert_eq!(r4k.channels.len(), 2);
        assert!(r4k.channels[0].quality > r4k.channels[1].quality);

        let frame_invalid = make_frame(FrameSpec {
            stream_id: "eda.1",
            seq: 1,
            rate: (10, 1),
            uncertainty_ns: 1_000_000,
            layout: SampleLayout::ChannelMajor,
            channels: vec![desc(0, "eda", "autonomic.eda", "uS")],
            samples: SamplePayload::Int32(vec![12, 13, 14, 15, 16]),
            missing: vec![],
            quality: vec![QualityAnnotation {
                code: "lead_off".into(),
                severity: QualitySeverity::Invalid,
                channel_index: None,
                detail: None,
            }],
        });
        let r_inv = proj.ingest_frame(&frame_invalid).unwrap();
        assert_eq!(r_inv.channels[0].tier, SensorRoutingTier::Inactive);
        assert_eq!(r_inv.channels[0].quality, 0.0);

        let pairs = proj.empirical_shrinkage_pairs();
        assert!(!pairs.is_empty());
        let gamma_pair = pairs
            .iter()
            .find(|p| p.src_key == "fast.emg:0" && p.dst_key == "fast.emg:1")
            .unwrap();
        assert!(gamma_pair.plv > 0.9);
        assert!(gamma_pair.wpli > 0.9);

        assert_eq!(proj.active_stream_count(), 3);
        let detach = proj.unplug_stream("ibi.ble");
        assert_eq!(detach.len(), 1);
        assert_eq!(detach[0].obs_idx, 5);
        assert_eq!(detach[0].quality, 0.0);
        assert_eq!(proj.active_stream_count(), 2);
    }

    #[test]
    fn invalid_samples_move_no_realtime_filter() {
        for mode in [
            PhaseEstimatorMode::CausalQuadraturePll,
            PhaseEstimatorMode::IntervalBeatToPhase,
        ] {
            let after = |unusable: f64| {
                let mut bank = RealtimeSensorBank::new();
                let config = ChannelProjectionConfig {
                    mode,
                    center_hz: Some(10.0),
                    ..ChannelProjectionConfig::default()
                };
                bank.configure_realtime_slot(0, config, mode, 10.0, false)
                    .expect("slot");
                let good: Vec<f64> = (0..50)
                    .map(|k| 800.0 + 20.0 * libm::sin(TAU * 10.0 * f64::from(k) / 250.0))
                    .collect();
                let mut read = |samples: &[f64], flag| {
                    bank.ingest_realtime_slot(0, samples, 250.0, 0, flag)
                        .expect("packet")
                };
                let first = read(&good, RealtimeQualityFlag::Normal);
                let gap = read(&[unusable; 5], RealtimeQualityFlag::Invalid);
                assert_eq!(gap.quality, 0.0);
                assert_ne!(gap.phase_rad, first.phase_rad, "the phase runs on");
                let last = read(&good, RealtimeQualityFlag::Normal);
                (last.phase_rad, last.amplitude, last.quality)
            };
            assert_eq!(after(300.0), after(2_500.0));
        }
    }

    #[test]
    fn refuses_out_of_range_rates_bad_configs_and_invalid_json() {
        let mut proj = SensorProjector::new();
        assert!(matches!(
            proj.ingest_frame_json("{not-json"),
            Err(SensorProjectorError::InvalidJson)
        ));
        assert!(
            proj.configure_channel("", 0, ChannelProjectionConfig::default())
                .is_err()
        );
        assert!(
            proj.configure_channel(
                "s",
                0,
                ChannelProjectionConfig {
                    center_hz: Some(-1.0),
                    ..ChannelProjectionConfig::default()
                }
            )
            .is_err()
        );
        assert!(
            proj.configure_channel(
                "s",
                0,
                ChannelProjectionConfig {
                    kuramoto_obs_idx: Some(64),
                    ..ChannelProjectionConfig::default()
                }
            )
            .is_err()
        );

        let too_slow = make_frame(FrameSpec {
            stream_id: "slow",
            seq: 1,
            rate: (1, 2),
            uncertainty_ns: 0,
            layout: SampleLayout::ChannelMajor,
            channels: vec![desc(0, "c0", "resp", "au")],
            samples: SamplePayload::Float64(vec![1.0, 0.0]),
            missing: vec![],
            quality: vec![],
        });
        assert!(matches!(
            proj.ingest_frame(&too_slow),
            Err(SensorProjectorError::UnsupportedSamplingRate { .. })
        ));

        let too_fast = make_frame(FrameSpec {
            stream_id: "fast",
            seq: 1,
            rate: (4001, 1),
            uncertainty_ns: 0,
            layout: SampleLayout::ChannelMajor,
            channels: vec![desc(0, "c0", "emg", "uV")],
            samples: SamplePayload::Float64(vec![1.0, 0.0]),
            missing: vec![],
            quality: vec![],
        });
        assert!(matches!(
            proj.ingest_frame(&too_fast),
            Err(SensorProjectorError::UnsupportedSamplingRate { .. })
        ));
    }

    #[test]
    fn realtime_slot_matches_ingest_frame_bit_for_bit_and_unplugs_cleanly() {
        let mut frame_proj = SensorProjector::new();
        let mut slot_proj = SensorProjector::new();
        let cfg = ChannelProjectionConfig {
            mode: PhaseEstimatorMode::CausalQuadraturePll,
            center_hz: Some(6.0),
            transport_latency_s: 0.004,
            transport_jitter_s: 0.001,
            kuramoto_obs_idx: Some(1),
        };
        frame_proj
            .configure_channel("eeg.theta", 0, cfg.clone())
            .expect("frame config");
        slot_proj
            .configure_realtime_slot(0, cfg, PhaseEstimatorMode::Auto, 6.0, false)
            .expect("slot config");

        let fs = 250.0_f64;
        let samples: Vec<f64> = (0..125)
            .map(|n| 30.0 * libm::cos(TAU * 6.0 * (n as f64) / fs + 0.4))
            .collect();
        let frame = make_frame(FrameSpec {
            stream_id: "eeg.theta",
            seq: 1,
            rate: (250, 1),
            uncertainty_ns: 1_000_000,
            layout: SampleLayout::ChannelMajor,
            channels: vec![desc(0, "fz", "eeg.theta", "uV")],
            samples: SamplePayload::Float64(samples.clone()),
            missing: vec![],
            quality: vec![],
        });
        let f_res = frame_proj.ingest_frame(&frame).expect("frame ingest");
        let s_res = slot_proj
            .ingest_realtime_slot(0, &samples, fs, 1_000_000, RealtimeQualityFlag::Normal)
            .expect("slot ingest");

        assert_eq!(
            f_res.channels[0].phase_rad.to_bits(),
            s_res.phase_rad.to_bits()
        );
        assert_eq!(
            f_res.channels[0].amplitude.to_bits(),
            s_res.amplitude.to_bits()
        );
        assert_eq!(
            f_res.channels[0].omega_rad_s.to_bits(),
            s_res.omega_rad_s.to_bits()
        );
        assert_eq!(f_res.channels[0].quality.to_bits(), s_res.quality.to_bits());
        assert_eq!(f_res.channels[0].tier, s_res.tier);
        assert_eq!(f_res.channels[0].kuramoto_obs, s_res.kuramoto_obs);

        // Also verify IBI slot mode, warning/invalid flags, unplug, and validation bounds.
        slot_proj
            .configure_realtime_slot(
                1,
                ChannelProjectionConfig {
                    mode: PhaseEstimatorMode::IntervalBeatToPhase,
                    center_hz: None,
                    transport_latency_s: 0.015,
                    transport_jitter_s: 0.002,
                    kuramoto_obs_idx: Some(2),
                },
                PhaseEstimatorMode::IntervalBeatToPhase,
                1.0,
                true,
            )
            .expect("ibi slot config");
        let ibi_warn = slot_proj
            .ingest_realtime_slot(1, &[0.95, 1.02], 1.0, 0, RealtimeQualityFlag::Warning)
            .expect("ibi warn");
        assert!(ibi_warn.quality > 0.0 && ibi_warn.quality <= 0.5);
        let ibi_inv = slot_proj
            .ingest_realtime_slot(1, &[1.0], 1.0, 0, RealtimeQualityFlag::Invalid)
            .expect("ibi invalid");
        assert_eq!(ibi_inv.quality, 0.0);
        assert_eq!(ibi_inv.tier, SensorRoutingTier::Inactive);

        let detached = slot_proj.unplug_realtime_slot(0).expect("bound slot");
        assert_eq!(detached.obs_idx, 1);
        assert_eq!(detached.quality, 0.0);
        assert!(slot_proj.unplug_realtime_slot(MAX_REALTIME_SLOTS).is_none());

        assert!(
            slot_proj
                .configure_realtime_slot(
                    MAX_REALTIME_SLOTS,
                    ChannelProjectionConfig::default(),
                    PhaseEstimatorMode::Auto,
                    10.0,
                    false
                )
                .is_err()
        );
        assert!(
            slot_proj
                .configure_realtime_slot(
                    0,
                    ChannelProjectionConfig::default(),
                    PhaseEstimatorMode::Auto,
                    0.0,
                    false
                )
                .is_err()
        );
        assert!(
            slot_proj
                .ingest_realtime_slot(0, &[], 250.0, 0, RealtimeQualityFlag::Normal)
                .is_err()
        );
        assert!(
            slot_proj
                .ingest_realtime_slot(0, &[f64::NAN], 250.0, 0, RealtimeQualityFlag::Normal)
                .is_err()
        );
        assert!(
            slot_proj
                .ingest_realtime_slot(
                    MAX_REALTIME_SLOTS,
                    &[1.0],
                    250.0,
                    0,
                    RealtimeQualityFlag::Normal
                )
                .is_err()
        );
    }

    #[test]
    fn costas_pll_dc_blocker_phase_compensation_eliminates_low_frequency_bias() {
        let signed_diff = |a: f64, b: f64| libm::atan2(libm::sin(a - b), libm::cos(a - b));
        let cases = [
            // (fs, f_cfg, f_true, duration_s, dc_offset, max_abs_bias_deg)
            (250.0_f64, 0.85_f64, 0.85_f64, 180.0_f64, 100.0_f64, 0.5_f64),
            (250.0_f64, 1.00_f64, 0.85_f64, 180.0_f64, 50.0_f64, 0.5_f64),
            (25.0_f64, 0.10_f64, 0.10_f64, 1500.0_f64, 2.5_f64, 0.5_f64),
        ];

        for (fs, f_cfg, f_true, duration_s, dc_offset, max_bias_deg) in cases {
            let mut proj = SensorProjector::new();
            proj.configure_realtime_slot(
                0,
                ChannelProjectionConfig {
                    mode: PhaseEstimatorMode::CausalQuadraturePll,
                    center_hz: Some(f_cfg),
                    transport_latency_s: 0.0,
                    transport_jitter_s: 0.0,
                    kuramoto_obs_idx: Some(0),
                },
                PhaseEstimatorMode::CausalQuadraturePll,
                f_cfg,
                false,
            )
            .expect("slot config");

            let n_total = (duration_s * fs) as usize;
            let window = ((2.0 * fs / f_true).round() as usize).max(16);
            let warmup_n = n_total - window;
            let warmup: Vec<f64> = (0..warmup_n)
                .map(|n| dc_offset + 40.0 * libm::cos(TAU * f_true * (n as f64) / fs + 0.7))
                .collect();
            proj.ingest_realtime_slot(0, &warmup, fs, 0, RealtimeQualityFlag::Normal)
                .expect("warmup ingest");

            let mut sum_err = 0.0_f64;
            for n in warmup_n..n_total {
                let true_phase = TAU * f_true * (n as f64) / fs + 0.7;
                let x = dc_offset + 40.0 * libm::cos(true_phase);
                let out = proj
                    .ingest_realtime_slot(0, &[x], fs, 0, RealtimeQualityFlag::Normal)
                    .expect("sample ingest");
                sum_err += signed_diff(out.phase_rad, true_phase);
            }
            let mean_bias_deg = (sum_err / (window as f64)) * (180.0 / PI);
            assert!(
                mean_bias_deg.abs() <= max_bias_deg,
                "f_cfg={f_cfg} f_true={f_true} bias {mean_bias_deg:+.3} deg exceeded ±{max_bias_deg} deg"
            );
        }
    }

    #[test]
    fn ibi_advances_by_elapsed_interval_and_coasts_across_rejected_beats() {
        let signed_diff = |a: f64, b: f64| libm::atan2(libm::sin(a - b), libm::cos(a - b));
        let cfg = ChannelProjectionConfig {
            mode: PhaseEstimatorMode::IntervalBeatToPhase,
            center_hz: None,
            transport_latency_s: 0.015,
            transport_jitter_s: 0.002,
            kuramoto_obs_idx: Some(2),
        };

        // Valid beats anchor cleanly at R-peak phase 0 regardless of transport frame rate.
        let mut p_1hz = SensorProjector::new();
        let mut p_10hz = SensorProjector::new();
        p_1hz
            .configure_realtime_slot(
                2,
                cfg.clone(),
                PhaseEstimatorMode::IntervalBeatToPhase,
                1.0,
                false,
            )
            .expect("1 Hz slot");
        p_10hz
            .configure_realtime_slot(
                2,
                cfg.clone(),
                PhaseEstimatorMode::IntervalBeatToPhase,
                1.0,
                false,
            )
            .expect("10 Hz slot");
        let r1 = p_1hz
            .ingest_realtime_slot(
                2,
                &[800.0, 800.0, 800.0],
                1.0,
                0,
                RealtimeQualityFlag::Normal,
            )
            .expect("1 Hz ingest");
        let r10 = p_10hz
            .ingest_realtime_slot(
                2,
                &[800.0, 800.0, 800.0],
                10.0,
                0,
                RealtimeQualityFlag::Normal,
            )
            .expect("10 Hz ingest");
        assert!(signed_diff(r1.phase_rad, 0.0).abs() < 1.0e-12);
        assert!(signed_diff(r10.phase_rad, 0.0).abs() < 1.0e-12);
        assert!((r1.omega_rad_s - TAU / 0.8).abs() < 1.0e-12);

        // Rejected positive interval (100 ms false trigger) coasts forward by omega_est * 0.1 s.
        let coasted = p_1hz
            .ingest_realtime_slot(2, &[100.0], 1.0, 0, RealtimeQualityFlag::Normal)
            .expect("rejected 100 ms beat");
        let expected_coast = TAU * (100.0 / 800.0);
        assert!(
            signed_diff(coasted.phase_rad, expected_coast).abs() < 1.0e-12,
            "expected coast {expected_coast}, got {}",
            coasted.phase_rad
        );

        // Rejected non-positive sentinel coasts by fallback frame period 1/rate_hz (0.5 s @ 2 Hz).
        let coasted_fallback = p_1hz
            .ingest_realtime_slot(2, &[0.0], 2.0, 0, RealtimeQualityFlag::Normal)
            .expect("rejected 0 ms sentinel");
        let expected_after_fallback = wrap_tau(expected_coast + (TAU / 0.8) * 0.5);
        assert!(signed_diff(coasted_fallback.phase_rad, expected_after_fallback).abs() < 1.0e-12);

        // Subsequent valid R-peak re-synchronises cleanly to phase 0 and matches ingest_frame bit-for-bit.
        let resynced = p_1hz
            .ingest_realtime_slot(2, &[800.0], 1.0, 0, RealtimeQualityFlag::Normal)
            .expect("resynced beat");
        assert!(signed_diff(resynced.phase_rad, 0.0).abs() < 1.0e-12);

        let mut frame_proj = SensorProjector::new();
        let mut slot_proj = SensorProjector::new();
        frame_proj
            .configure_channel("ibi.p", 0, cfg.clone())
            .expect("frame cfg");
        slot_proj
            .configure_realtime_slot(0, cfg, PhaseEstimatorMode::IntervalBeatToPhase, 1.0, false)
            .expect("slot cfg");
        let ibi_seq = vec![800.0, 100.0, 0.0, 3_500.0];
        let frame = make_frame(FrameSpec {
            stream_id: "ibi.p",
            seq: 1,
            rate: (2, 1),
            uncertainty_ns: 0,
            layout: SampleLayout::ChannelMajor,
            channels: vec![desc(0, "rr", "cardiac.rr_interval", "ms")],
            samples: SamplePayload::Float64(ibi_seq.clone()),
            missing: vec![],
            quality: vec![],
        });
        let f_out = frame_proj.ingest_frame(&frame).expect("frame ibi");
        let s_out = slot_proj
            .ingest_realtime_slot(0, &ibi_seq, 2.0, 0, RealtimeQualityFlag::Normal)
            .expect("slot ibi");
        assert_eq!(
            f_out.channels[0].phase_rad.to_bits(),
            s_out.phase_rad.to_bits()
        );
        assert_eq!(
            f_out.channels[0].omega_rad_s.to_bits(),
            s_out.omega_rad_s.to_bits()
        );
    }
}
