// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Online Artifact Subspace Reconstruction (ASR), IMU-RLS, Micro-Veto & Mains Notch

//! Multi-stage causal biosignal artefact suppression and micro-veto pipeline.
//!
//! Combines four deterministic, zero-external-dependency DSP stages designed for both
//! native (`x86_64`/PyO3) and browser WebAssembly (`wasm32`) real-time execution:
//!
//! 1. **Dual adaptive 50/60 Hz (+ harmonics) IIR mains notch bank** (Bristow-Johnson 2005):
//!    High-$Q$ ($Q = 35$) Direct Form II Transposed second-order sections suppressing
//!    power-line interference (`50 Hz` or `60 Hz`, plus sub-Nyquist 2nd/3rd harmonics) while
//!    keeping clean EEG band (`1–35 Hz`) phase distortion under `0.05 rad` (analytic worst case
//!    at `fs = 256 Hz`, `35 Hz`: `0.037 rad` for `50 Hz` + `100 Hz`, `0.019 rad` for `60 Hz`).
//!    In [`MainsLineMode::Auto50Or60Hz`], an accumulating `>= 0.5 s` per-channel ring buffer
//!    evaluates symmetric Goertzel narrowband power ratios (`45/55 Hz` for `50 Hz`; `55/65 Hz`
//!    for `60 Hz`) and locks onto the dominant mains frequency once prominence exceeds `6 dB`
//!    across any streaming packet length (including `25`-sample packets).
//! 2. **Multi-channel IMU-referenced Recursive Least Squares (RLS) / Normalised LMS motion
//!    canceller** (Haykin 2014, Ch. 10): Causally DC-blocks (`0.05 Hz` matched first-order
//!    high-pass initialised on sample `0` for zero startup impulse) both the synchronised
//!    3- or 6-axis IMU regressors (normalised by causal raw gravity/acceleration scale so `g`
//!    and `m/s²` behave identically) and the EEG channels before running constant-trace
//!    Sherman-Morrison Woodbury RLS (Lozano-Leal & Goodwin 1985) or NLMS in AC-RMS-normalised
//!    regressor coordinates with a dimensionless motionless sensor-noise dead-zone
//!    (`ac_var_ema <= 6.4e-5`, i.e. `<= 0.008 g` RMS).
//! 3. **Bounded-memory Online Artifact Subspace Reconstruction (ASR)** (Mullen et al. 2015,
//!    *IEEE Trans. Biomed. Eng.* 62(11):2553–2567; Chang et al. 2020, *IEEE Trans. Biomed.
//!    Eng.* 67(4):1114–1121): Active **strictly** when `n_channels >= 8`
//!    ([`ASR_MIN_CHANNELS`], e.g. OpenBCI Cyton/Daisy) and a clean baseline calibration
//!    segment has been verified (notched with the pipeline's configured mains bank prior to
//!    estimating `C_0`). Uses cyclic symmetric Jacobi eigendecomposition (Golub & Van Loan
//!    2013, §8.4 — the algorithm underlying LAPACK `DSYEVJ`) to compute the exact symmetric
//!    mixing root $M = C_0^{1/2}$ and truncated-SVD Moore-Penrose reconstruction operator
//!    $R = M (P_S V^\top M)^+ V^\top$ with raised-cosine boundary crossfading and zero
//!    steady-state heap allocation. Unlike EEGLAB `asr_process` (`maxdims` cap), up to `n - 1`
//!    components may be reconstructed; rejecting all `n` components zeroes and vetoes the
//!    block. When `n_channels < 8` (e.g. 4-channel consumer headbands), the pipeline **never**
//!    runs degenerate low-rank ASR and deterministically selects
//!    [`ArtifactCleaningMode::ChannelMicroVetoFallback`].
//! 4. **Real-time EOG/EMG kurtosis, amplitude, and high-frequency EMG micro-veto**
//!    (Delorme, Sejnowski & Makeig 2007, *NeuroImage* 34(4):1443–1449): Evaluates per-channel
//!    peak-to-peak amplitude ($\mu\text{V}$), excess kurtosis ([`crate::eeg::excess_kurtosis`]),
//!    and high-frequency EMG-to-EEG Goertzel power ratio (`32–44 Hz` / `2–24 Hz`) to flag
//!    transient artefacts that survive or bypass spatial reconstruction.
//!
//! ### References
//!
//! - Mullen, T. R., et al. (2015). Real-time neuroimaging and cognitive monitoring using
//!   wearable dry EEG. *IEEE Trans. Biomed. Eng.* 62(11):2553–2567.
//! - Chang, C.-Y., Hsu, S.-H., Pion-Tonachini, L., & Jung, T.-P. (2020). Evaluation of
//!   Artifact Subspace Reconstruction for automatic artifact components removal in
//!   multi-channel EEG recordings. *IEEE Trans. Biomed. Eng.* 67(4):1114–1121.
//! - Haykin, S. (2014). *Adaptive Filter Theory* (5th ed.). Pearson (Ch. 10, RLS).
//! - Delorme, A., Sejnowski, T., & Makeig, S. (2007). Enhanced detection of artifacts in
//!   EEG data using higher-order statistics and independent component analysis.
//!   *NeuroImage* 34(4):1443–1449.
//! - Golub, G. H., & Van Loan, C. F. (2013). *Matrix Computations* (4th ed.). Johns Hopkins
//!   University Press (§8.4, Symmetric Jacobi eigensolver).
//! - Bristow-Johnson, R. (2005). *Cookbook formulae for audio EQ biquad filter coefficients*.
//!
//! ### Scope Boundary
//!
//! Outputs are deterministic signal-conditioning estimates and artefact flags for closed-loop
//! gating; they do not establish clinical EEG interpretation, seizure detection, or diagnostic
//! validity.

use core::f64::consts::{PI, TAU};
use serde::{Deserialize, Serialize};
use thiserror::Error;

use crate::eeg::{DEFAULT_EXCESS_KURTOSIS_THRESHOLD, excess_kurtosis};
use crate::sensor_projector::RealtimeQualityFlag;

/// Minimum EEG channel count required to enable spatial Online ASR (Mullen et al. 2015).
///
/// Below `8` channels (e.g. 4-channel consumer headbands), spatial subspace dimensionality
/// is insufficient to separate cortical sources from ocular/muscular artefacts reliably, so
/// [`ArtifactPipeline`] deterministically selects [`ArtifactCleaningMode::ChannelMicroVetoFallback`].
pub const ASR_MIN_CHANNELS: usize = 8;

/// Maximum EEG channel count supported by bounded-memory [`ArtifactPipeline`].
pub const ARTIFACT_MAX_CHANNELS: usize = 32;

/// Maximum IMU reference axes supported by [`ImuMotionCanceller`] (`3` accel or `6` accel+gyro).
pub const ARTIFACT_MAX_IMU_AXES: usize = 6;

/// Maximum FIR tap delay line length per IMU axis (`1..=8`).
pub const ARTIFACT_MAX_IMU_TAPS: usize = 8;

/// Minimum sampling rate accepted by [`ArtifactPipeline`], in hertz ($\text{Hz}$).
pub const ARTIFACT_MIN_SAMPLE_RATE_HZ: f64 = 100.0;

/// Maximum sampling rate accepted by [`ArtifactPipeline`], in hertz ($\text{Hz}$).
pub const ARTIFACT_MAX_SAMPLE_RATE_HZ: f64 = 4_000.0;

/// Default ASR standard-deviation cutoff $k$ (`20.0` SD within the Chang et al. 2020 `20–30` SD range,
/// preserving strong eyes-closed alpha increases while reconstructing high-amplitude ocular/muscular bursts).
pub const DEFAULT_ASR_CUTOFF_SD: f64 = 20.0;

/// Default per-channel peak-to-peak micro-veto ceiling, in microvolts ($\mu\text{V}$).
pub const DEFAULT_MICRO_VETO_AMPLITUDE_UV: f64 = 150.0;

/// Default EMG high-frequency (`32–44 Hz`) to EEG (`2–24 Hz`) Goertzel power ratio veto threshold.
pub const DEFAULT_EMG_POWER_RATIO_THRESHOLD: f64 = 1.5;

/// Default high-$Q$ mains notch quality factor (dimensionless; `< 0.05 rad` worst-case skew in
/// `1–35 Hz`: `0.037 rad` at `35 Hz` for `50 Hz` + `100 Hz`, `0.019 rad` for `60 Hz` at `256 Hz`).
pub const DEFAULT_MAINS_NOTCH_Q: f64 = 35.0;

/// Default RLS exponential forgetting factor $\lambda \in [0.95, 0.9999]$.
pub const DEFAULT_RLS_FORGETTING: f64 = 0.999;

/// Default RLS diagonal initialisation regularisation $\delta > 0$ (`P_0 = (1 / delta) I`,
/// bounding initial and constant-trace inverse covariance in smooth AC-RMS-normalised
/// IMU coordinates so realistic `0.02–0.50 g` head motions converge within seconds while
/// uncorrelated slow tilts remain strictly below background EEG RMS).
pub const DEFAULT_RLS_DELTA: f64 = 15.0;

/// Dimensionless AC-variance stillness dead-zone (`ac_var_ema <= 6.4e-5`, corresponding to
/// `<= 0.008 g` RMS across all IMU axes — safely above `0.003 g` 3-axis motionless noise
/// (`0.0052 g` RMS) and below `0.02 g` gentle head nods (`0.0141 g` RMS)) below which
/// RLS/NLMS weights and inverse covariance are frozen.
pub const DEFAULT_IMU_STILLNESS_DEAD_ZONE: f64 = 6.4e-5;

/// Causal first-order DC-blocker corner frequency ($\text{Hz}$) applied identically to IMU
/// regressors and EEG targets inside [`ImuMotionCanceller`].
pub const DEFAULT_IMU_DC_BLOCK_HZ: f64 = 0.05;

/// Minimum calibration duration required to fit clean ASR statistics, in seconds ($\text{s}$).
pub const MIN_ASR_CALIBRATION_SECONDS: f64 = 2.0;

/// Relative SPD ridge added to covariance diagonals before Jacobi eigendecomposition.
const COV_RIDGE_REL: f64 = 1.0e-9;

/// Absolute SPD ridge floor preventing singular matrices on silent channels.
const COV_RIDGE_ABS: f64 = 1.0e-12;

/// Maximum cyclic Jacobi sweeps (quadratically converges well under 15 sweeps for $n \le 32$).
const JACOBI_MAX_SWEEPS: usize = 60;

/// Validation or runtime refusal emitted by [`ArtifactPipeline`].
#[derive(Debug, Error, Clone, PartialEq)]
pub enum ArtifactError {
    /// Sampling rate lies outside `[100, 4000] Hz` or is non-finite.
    #[error("sample_rate_hz ({0}) must be finite in [100, 4000] Hz")]
    InvalidSampleRate(f64),
    /// Channel count is zero or exceeds `ARTIFACT_MAX_CHANNELS`.
    #[error("n_channels ({0}) must be in 1..={ARTIFACT_MAX_CHANNELS}")]
    InvalidChannelCount(usize),
    /// IMU axis or tap configuration violates bounds.
    #[error("invalid IMU canceller config: axes={axes} (0..=6), taps={taps} (1..=8)")]
    InvalidImuConfig {
        /// Configured IMU reference axes.
        axes: usize,
        /// Configured FIR taps per IMU axis.
        taps: usize,
    },
    /// Numeric configuration parameter is out of physical bounds or non-finite.
    #[error("invalid parameter '{name}' = {value}")]
    InvalidParameter {
        /// Parameter field name.
        name: &'static str,
        /// Rejected value.
        value: f64,
    },
    /// Supplied EEG or IMU channel slices do not match configured dimensions or equal lengths.
    #[error("shape mismatch: expected {expected}, got {got}")]
    ShapeMismatch {
        /// Expected channel or sample count.
        expected: usize,
        /// Actual channel or sample count.
        got: usize,
    },
    /// Input contains `NaN` or infinite sample values.
    #[error("non-finite sample encountered in biosignal block")]
    NonFiniteInput,
    /// Calibration window is too short or contains too few clean segments to fit ASR.
    #[error("ASR calibration refused: {0}")]
    CalibrationRefused(&'static str),
}

/// Active spatial artefact cleaning policy determined strictly by montage channel count.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ArtifactCleaningMode {
    /// Spatial Online ASR active (`n_channels >= 8` with verified clean calibration).
    OnlineAsr,
    /// Deterministic channel-wise micro-veto + IMU-RLS + mains notch fallback (`n_channels < 8`
    /// or prior to ASR calibration). Never executes degenerate low-channel ASR.
    ChannelMicroVetoFallback,
}

/// Adaptive motion-cancellation algorithm driven by synchronised IMU axes.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ImuCancellerMode {
    /// Exact Sherman-Morrison Woodbury Recursive Least Squares (Haykin 2014).
    #[default]
    Rls,
    /// Normalised Least Mean Squares ($\mathcal{O}(d)$ per sample, low-CPU mode).
    Nlms,
}

/// Power-line mains notch filter policy.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum MainsLineMode {
    /// Mains notch bank bypassed.
    Off,
    /// Fixed `50 Hz` (+ sub-Nyquist 2nd/3rd harmonics).
    Fixed50Hz,
    /// Fixed `60 Hz` (+ sub-Nyquist 2nd/3rd harmonics).
    Fixed60Hz,
    /// Causal Goertzel power-ratio detector locking onto `50 Hz` or `60 Hz` once SNR > `6 dB`.
    #[default]
    Auto50Or60Hz,
}

/// Validated configuration for [`ArtifactPipeline`].
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct ArtifactPipelineConfig {
    /// EEG sampling rate $f_s$ in hertz (`100..=4000 Hz`).
    pub sample_rate_hz: f64,
    /// Number of EEG channels (`1..=32`; ASR requires `>= 8`).
    pub n_channels: usize,
    /// Number of synchronised IMU axes (`0..=6`; `0` disables IMU motion cancellation).
    pub imu_axes: usize,
    /// FIR delay taps per IMU axis (`1..=8`, default `4`).
    pub imu_taps: usize,
    /// IMU adaptive filter algorithm ([`ImuCancellerMode::Rls`] or [`ImuCancellerMode::Nlms`]).
    pub imu_mode: ImuCancellerMode,
    /// RLS exponential forgetting factor $\lambda \in [0.95, 0.9999]$ (default `0.999`).
    pub rls_forgetting: f64,
    /// NLMS step size $\mu \in (0.0, 1.0]$ (default `0.15`; used when `imu_mode == Nlms`).
    pub nlms_step_size: f64,
    /// Mains notch policy (`Off`, `Fixed50Hz`, `Fixed60Hz`, or `Auto50Or60Hz`).
    pub mains_mode: MainsLineMode,
    /// Mains notch quality factor $Q \in [5.0, 80.0]$ (default `35.0`).
    pub mains_notch_q: f64,
    /// Whether to include sub-Nyquist 2nd and 3rd mains harmonics (default `true`).
    pub notch_harmonics: bool,
    /// ASR robust standard-deviation cutoff $k \in [5.0, 50.0]$ (default `20.0`).
    pub asr_cutoff_sd: f64,
    /// Per-channel peak-to-peak amplitude micro-veto ceiling, in $\mu\text{V}$ (default `150.0`).
    pub amplitude_threshold_uv: f64,
    /// Per-channel single-window excess-kurtosis veto threshold (default `5.0`).
    pub kurtosis_threshold: f64,
    /// Per-channel EMG (`32–44 Hz` / `2–24 Hz`) Goertzel power-ratio micro-veto threshold (default `1.5`).
    pub emg_ratio_threshold: f64,
}

impl ArtifactPipelineConfig {
    /// Construct a validated default configuration for `n_channels` EEG channels at
    /// `sample_rate_hz` ($\text{Hz}$) with `imu_axes` synchronised motion channels (`0..=6`, e.g. `0`, `3`, or `6`).
    ///
    /// # Errors
    /// Returns [`ArtifactError`] if any dimension or sampling rate violates bounds.
    pub fn default_for(
        sample_rate_hz: f64,
        n_channels: usize,
        imu_axes: usize,
    ) -> Result<Self, ArtifactError> {
        let cfg = Self {
            sample_rate_hz,
            n_channels,
            imu_axes,
            imu_taps: 4,
            imu_mode: ImuCancellerMode::Rls,
            rls_forgetting: DEFAULT_RLS_FORGETTING,
            nlms_step_size: 0.15,
            mains_mode: MainsLineMode::Auto50Or60Hz,
            mains_notch_q: DEFAULT_MAINS_NOTCH_Q,
            notch_harmonics: true,
            asr_cutoff_sd: DEFAULT_ASR_CUTOFF_SD,
            amplitude_threshold_uv: DEFAULT_MICRO_VETO_AMPLITUDE_UV,
            kurtosis_threshold: DEFAULT_EXCESS_KURTOSIS_THRESHOLD,
            emg_ratio_threshold: DEFAULT_EMG_POWER_RATIO_THRESHOLD,
        };
        cfg.validate()?;
        Ok(cfg)
    }

    /// Validate all physical, dimensional, and stability bounds.
    ///
    /// # Errors
    /// Returns [`ArtifactError`] on any invalid field.
    pub fn validate(&self) -> Result<(), ArtifactError> {
        if !self.sample_rate_hz.is_finite()
            || !(ARTIFACT_MIN_SAMPLE_RATE_HZ..=ARTIFACT_MAX_SAMPLE_RATE_HZ)
                .contains(&self.sample_rate_hz)
        {
            return Err(ArtifactError::InvalidSampleRate(self.sample_rate_hz));
        }
        if self.n_channels == 0 || self.n_channels > ARTIFACT_MAX_CHANNELS {
            return Err(ArtifactError::InvalidChannelCount(self.n_channels));
        }
        if self.imu_axes > ARTIFACT_MAX_IMU_AXES
            || self.imu_taps == 0
            || self.imu_taps > ARTIFACT_MAX_IMU_TAPS
        {
            return Err(ArtifactError::InvalidImuConfig {
                axes: self.imu_axes,
                taps: self.imu_taps,
            });
        }
        if !self.rls_forgetting.is_finite() || !(0.95..=0.9999).contains(&self.rls_forgetting) {
            return Err(ArtifactError::InvalidParameter {
                name: "rls_forgetting",
                value: self.rls_forgetting,
            });
        }
        if !self.nlms_step_size.is_finite()
            || !(0.0 < self.nlms_step_size && self.nlms_step_size <= 1.0)
        {
            return Err(ArtifactError::InvalidParameter {
                name: "nlms_step_size",
                value: self.nlms_step_size,
            });
        }
        if !self.mains_notch_q.is_finite() || !(5.0..=80.0).contains(&self.mains_notch_q) {
            return Err(ArtifactError::InvalidParameter {
                name: "mains_notch_q",
                value: self.mains_notch_q,
            });
        }
        if !self.asr_cutoff_sd.is_finite() || !(5.0..=50.0).contains(&self.asr_cutoff_sd) {
            return Err(ArtifactError::InvalidParameter {
                name: "asr_cutoff_sd",
                value: self.asr_cutoff_sd,
            });
        }
        if !self.amplitude_threshold_uv.is_finite() || self.amplitude_threshold_uv <= 0.0 {
            return Err(ArtifactError::InvalidParameter {
                name: "amplitude_threshold_uv",
                value: self.amplitude_threshold_uv,
            });
        }
        if !self.kurtosis_threshold.is_finite() || self.kurtosis_threshold <= 0.0 {
            return Err(ArtifactError::InvalidParameter {
                name: "kurtosis_threshold",
                value: self.kurtosis_threshold,
            });
        }
        if !self.emg_ratio_threshold.is_finite() || self.emg_ratio_threshold <= 0.0 {
            return Err(ArtifactError::InvalidParameter {
                name: "emg_ratio_threshold",
                value: self.emg_ratio_threshold,
            });
        }
        Ok(())
    }
}

/// Per-block diagnostic telemetry emitted by [`ArtifactPipeline::process_block`].
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ArtifactBlockReport {
    /// Active cleaning policy (`online_asr` iff `n_channels >= 8` and calibrated, otherwise
    /// `channel_micro_veto_fallback`).
    pub mode: ArtifactCleaningMode,
    /// Number of spatial principal components reconstructed by Online ASR (`0` on clean blocks
    /// or when ASR is inactive).
    pub asr_rejected_components: usize,
    /// Active mains notch fundamental frequency in hertz (`50.0`, `60.0`, or `None` when off/unlocked).
    pub active_mains_hz: Option<f64>,
    /// Mean RMS power cancelled by the IMU-referenced RLS/NLMS stage across EEG channels ($\mu\text{V}$).
    pub imu_cancelled_rms: f64,
    /// Per-channel peak-to-peak amplitude measured after cleaning ($\mu\text{V}$).
    pub channel_peak_to_peak: Vec<f64>,
    /// Per-channel excess kurtosis measured after cleaning (dimensionless).
    pub channel_excess_kurtosis: Vec<f64>,
    /// Per-channel EMG (`32–44 Hz`) to EEG (`2–24 Hz`) Goertzel power ratio (dimensionless).
    pub channel_emg_ratio: Vec<f64>,
    /// Per-channel micro-veto flags (`true` when amplitude, kurtosis, or EMG ratio breached ceiling).
    pub micro_veto_channels: Vec<bool>,
    /// Overall block veto recommendation (`true` when any channel triggered micro-veto or ASR
    /// rejected all components).
    pub block_vetoed: bool,
}

impl ArtifactBlockReport {
    /// Map the cleaning telemetry for channel `ch` onto a [`RealtimeQualityFlag`] suitable
    /// for closed-loop sensor gating (`Invalid` on veto/out-of-range, `Warning` when ASR
    /// actively reconstructed components, `Normal` otherwise).
    #[must_use]
    pub fn channel_quality_flag(&self, ch: usize) -> RealtimeQualityFlag {
        if self.block_vetoed {
            return RealtimeQualityFlag::Invalid;
        }
        match self.micro_veto_channels.get(ch) {
            Some(true) | None => RealtimeQualityFlag::Invalid,
            Some(false) if self.asr_rejected_components > 0 => RealtimeQualityFlag::Warning,
            Some(false) => RealtimeQualityFlag::Normal,
        }
    }
}

/// Preallocated output workspace enabling strictly zero-allocation steady-state calls to
/// [`ArtifactPipeline::process_block_into`].
#[derive(Debug, Clone, PartialEq)]
pub struct ArtifactBlockScratch {
    /// Active cleaning policy (`online_asr` iff `n_channels >= 8` and calibrated).
    pub mode: ArtifactCleaningMode,
    /// Number of spatial principal components reconstructed by Online ASR.
    pub asr_rejected_components: usize,
    /// Active mains notch fundamental frequency in hertz (`50.0`, `60.0`, or `None`).
    pub active_mains_hz: Option<f64>,
    /// Mean RMS power cancelled by the IMU-referenced RLS/NLMS stage ($\mu\text{V}$).
    pub imu_cancelled_rms: f64,
    /// Preallocated per-channel peak-to-peak amplitude buffer ($\mu\text{V}$).
    pub channel_peak_to_peak: Vec<f64>,
    /// Preallocated per-channel excess-kurtosis buffer.
    pub channel_excess_kurtosis: Vec<f64>,
    /// Preallocated per-channel EMG (`32–44 Hz`) to EEG (`2–24 Hz`) Goertzel power-ratio buffer.
    pub channel_emg_ratio: Vec<f64>,
    /// Preallocated per-channel micro-veto flag buffer.
    pub micro_veto_channels: Vec<bool>,
    /// Overall block veto recommendation.
    pub block_vetoed: bool,
}

impl ArtifactBlockScratch {
    /// Allocate a reusable zero-allocation report workspace sized for `n_channels` EEG channels.
    #[must_use]
    pub fn new(n_channels: usize) -> Self {
        Self {
            mode: ArtifactCleaningMode::ChannelMicroVetoFallback,
            asr_rejected_components: 0,
            active_mains_hz: None,
            imu_cancelled_rms: 0.0,
            channel_peak_to_peak: vec![0.0; n_channels],
            channel_excess_kurtosis: vec![0.0; n_channels],
            channel_emg_ratio: vec![0.0; n_channels],
            micro_veto_channels: vec![false; n_channels],
            block_vetoed: false,
        }
    }

    /// Map channel `ch` status onto a [`RealtimeQualityFlag`] without heap allocation.
    #[must_use]
    pub fn channel_quality_flag(&self, ch: usize) -> RealtimeQualityFlag {
        if self.block_vetoed {
            return RealtimeQualityFlag::Invalid;
        }
        match self.micro_veto_channels.get(ch) {
            Some(true) | None => RealtimeQualityFlag::Invalid,
            Some(false) if self.asr_rejected_components > 0 => RealtimeQualityFlag::Warning,
            Some(false) => RealtimeQualityFlag::Normal,
        }
    }

    /// Convert the reusable workspace snapshot into an owned [`ArtifactBlockReport`].
    #[must_use]
    pub fn to_report(&self) -> ArtifactBlockReport {
        ArtifactBlockReport {
            mode: self.mode,
            asr_rejected_components: self.asr_rejected_components,
            active_mains_hz: self.active_mains_hz,
            imu_cancelled_rms: self.imu_cancelled_rms,
            channel_peak_to_peak: self.channel_peak_to_peak.clone(),
            channel_excess_kurtosis: self.channel_excess_kurtosis.clone(),
            channel_emg_ratio: self.channel_emg_ratio.clone(),
            micro_veto_channels: self.micro_veto_channels.clone(),
            block_vetoed: self.block_vetoed,
        }
    }
}

/// Pure-`libm` Direct Form II Transposed notch biquad section (Bristow-Johnson 2005).
#[derive(Debug, Clone, Copy)]
struct NotchSection {
    b0: f64,
    b1: f64,
    b2: f64,
    a1: f64,
    a2: f64,
    z1: f64,
    z2: f64,
}

impl NotchSection {
    const fn identity() -> Self {
        Self {
            b0: 1.0,
            b1: 0.0,
            b2: 0.0,
            a1: 0.0,
            a2: 0.0,
            z1: 0.0,
            z2: 0.0,
        }
    }

    fn new(sample_rate_hz: f64, notch_hz: f64, q: f64) -> Self {
        let w0 = TAU * notch_hz / sample_rate_hz;
        let (sin_w0, cos_w0) = libm::sincos(w0);
        let alpha = sin_w0 / (2.0 * q);
        let a0 = 1.0 + alpha;
        Self {
            b0: 1.0 / a0,
            b1: (-2.0 * cos_w0) / a0,
            b2: 1.0 / a0,
            a1: (-2.0 * cos_w0) / a0,
            a2: (1.0 - alpha) / a0,
            z1: 0.0,
            z2: 0.0,
        }
    }

    #[inline]
    fn step(&mut self, x: f64) -> f64 {
        let y = self.b0 * x + self.z1;
        self.z1 = self.b1 * x - self.a1 * y + self.z2;
        self.z2 = self.b2 * x - self.a2 * y;
        y
    }

    fn reset(&mut self) {
        self.z1 = 0.0;
        self.z2 = 0.0;
    }
}

/// Fixed-capacity multi-harmonic notch cascade (up to 3 harmonics: $f_0, 2 f_0, 3 f_0 < 0.45 f_s$).
#[derive(Debug, Clone, Copy)]
struct ChannelNotchBank {
    sections: [NotchSection; 3],
    count: usize,
}

impl ChannelNotchBank {
    const fn inactive() -> Self {
        Self {
            sections: [NotchSection::identity(); 3],
            count: 0,
        }
    }

    fn configure(&mut self, sample_rate_hz: f64, fundamental_hz: f64, q: f64, harmonics: bool) {
        let max_hz = 0.45 * sample_rate_hz;
        self.count = 0;
        let limit = if harmonics { 3 } else { 1 };
        for mult in 1..=limit {
            let f = fundamental_hz * (mult as f64);
            if f < max_hz && self.count < 3 {
                self.sections[self.count] = NotchSection::new(sample_rate_hz, f, q);
                self.count += 1;
            }
        }
    }

    fn clear_inactive(&mut self) {
        self.count = 0;
        for sec in &mut self.sections {
            sec.reset();
        }
    }

    #[inline]
    fn step(&mut self, mut x: f64) -> f64 {
        for sec in &mut self.sections[..self.count] {
            x = sec.step(x);
        }
        x
    }

    fn reset(&mut self) {
        for sec in &mut self.sections[..self.count] {
            sec.reset();
        }
    }
}

/// Goertzel single-frequency power estimator (pure-`libm`, zero heap allocation).
#[inline]
fn goertzel_power(samples: &[f64], sample_rate_hz: f64, target_hz: f64) -> f64 {
    if samples.is_empty() || target_hz <= 0.0 || target_hz >= 0.5 * sample_rate_hz {
        return 0.0;
    }
    let w = TAU * target_hz / sample_rate_hz;
    let coeff = 2.0 * libm::cos(w);
    let mut s1 = 0.0;
    let mut s2 = 0.0;
    for &x in samples {
        let s0 = x + coeff * s1 - s2;
        s2 = s1;
        s1 = s0;
    }
    let inv_n = 1.0 / (samples.len() as f64);
    (s1 * s1 + s2 * s2 - coeff * s1 * s2).max(0.0) * inv_n * inv_n
}

/// Goertzel single-frequency power estimator over a circular ring buffer in chronological order
/// (`ring[cursor..]` followed by `ring[..cursor]`), with zero heap allocation.
#[inline]
fn goertzel_power_ring(ring: &[f64], cursor: usize, sample_rate_hz: f64, target_hz: f64) -> f64 {
    if ring.is_empty() || target_hz <= 0.0 || target_hz >= 0.5 * sample_rate_hz {
        return 0.0;
    }
    let w = TAU * target_hz / sample_rate_hz;
    let coeff = 2.0 * libm::cos(w);
    let mut s1 = 0.0;
    let mut s2 = 0.0;
    let split = cursor % ring.len();
    for &x in &ring[split..] {
        let s0 = x + coeff * s1 - s2;
        s2 = s1;
        s1 = s0;
    }
    for &x in &ring[..split] {
        let s0 = x + coeff * s1 - s2;
        s2 = s1;
        s1 = s0;
    }
    let inv_n = 1.0 / (ring.len() as f64);
    (s1 * s1 + s2 * s2 - coeff * s1 * s2).max(0.0) * inv_n * inv_n
}

/// First-order causal DC blocker (`y[n] = x[n] - x[n-1] + r * y[n-1]`) initialised on the first
/// sample so constant gravity or static electrode DC offsets start at `0.0` with zero impulse.
#[derive(Debug, Clone, Copy)]
struct CausalDcBlocker {
    r: f64,
    x_prev: f64,
    y_prev: f64,
    initialized: bool,
}

impl CausalDcBlocker {
    fn new(sample_rate_hz: f64, cutoff_hz: f64) -> Self {
        Self {
            r: libm::exp(-TAU * cutoff_hz / sample_rate_hz),
            x_prev: 0.0,
            y_prev: 0.0,
            initialized: false,
        }
    }

    #[inline]
    fn step(&mut self, x: f64) -> f64 {
        if !self.initialized {
            self.x_prev = x;
            self.y_prev = 0.0;
            self.initialized = true;
            return 0.0;
        }
        let y = x - self.x_prev + self.r * self.y_prev;
        self.x_prev = x;
        self.y_prev = y;
        y
    }

    fn reset(&mut self) {
        self.x_prev = 0.0;
        self.y_prev = 0.0;
        self.initialized = false;
    }
}

/// Preallocated workspace enabling zero-allocation cyclic symmetric Jacobi eigendecomposition.
#[derive(Debug, Clone)]
struct JacobiWorkspace {
    a: Vec<f64>,
    v: Vec<f64>,
    order: Vec<usize>,
    evals: Vec<f64>,
    evecs: Vec<f64>,
}

impl JacobiWorkspace {
    fn new(n: usize) -> Self {
        Self {
            a: vec![0.0_f64; n * n],
            v: vec![0.0_f64; n * n],
            order: (0..n).collect(),
            evals: vec![0.0_f64; n],
            evecs: vec![0.0_f64; n * n],
        }
    }

    fn decompose(&mut self, a_in: &[f64], n: usize) {
        self.a[..n * n].copy_from_slice(&a_in[..n * n]);
        self.v[..n * n].fill(0.0);
        for i in 0..n {
            self.v[i * n + i] = 1.0;
            for j in (i + 1)..n {
                let sym = 0.5 * (self.a[i * n + j] + self.a[j * n + i]);
                self.a[i * n + j] = sym;
                self.a[j * n + i] = sym;
            }
        }

        let mut scale = 0.0_f64;
        for &val in &self.a[..n * n] {
            scale = scale.max(val.abs());
        }
        let tol = (scale * 1.0e-14).max(1.0e-30);

        for _sweep in 0..JACOBI_MAX_SWEEPS {
            let mut max_off = 0.0_f64;
            for p in 0..n {
                for q in (p + 1)..n {
                    let apq = self.a[p * n + q];
                    max_off = max_off.max(apq.abs());
                    if apq.abs() <= tol {
                        continue;
                    }
                    let app = self.a[p * n + p];
                    let aqq = self.a[q * n + q];
                    let tau = (aqq - app) / (2.0 * apq);
                    let t = if tau >= 0.0 {
                        1.0 / (tau + libm::hypot(1.0, tau))
                    } else {
                        -1.0 / (-tau + libm::hypot(1.0, tau))
                    };
                    let c = 1.0 / libm::hypot(1.0, t);
                    let s = t * c;

                    self.a[p * n + p] = app - t * apq;
                    self.a[q * n + q] = aqq + t * apq;
                    self.a[p * n + q] = 0.0;
                    self.a[q * n + p] = 0.0;

                    for k in 0..n {
                        if k == p || k == q {
                            continue;
                        }
                        let akp = self.a[k * n + p];
                        let akq = self.a[k * n + q];
                        let nkp = c * akp - s * akq;
                        let nkq = s * akp + c * akq;
                        self.a[k * n + p] = nkp;
                        self.a[p * n + k] = nkp;
                        self.a[k * n + q] = nkq;
                        self.a[q * n + k] = nkq;
                    }
                    for k in 0..n {
                        let vkp = self.v[k * n + p];
                        let vkq = self.v[k * n + q];
                        self.v[k * n + p] = c * vkp - s * vkq;
                        self.v[k * n + q] = s * vkp + c * vkq;
                    }
                }
            }
            if max_off <= tol {
                break;
            }
        }

        for (idx, slot) in self.order.iter_mut().enumerate().take(n) {
            *slot = idx;
        }
        // In-place insertion sort on small n <= 32 (zero heap allocation).
        for i in 1..n {
            let key = self.order[i];
            let key_val = self.a[key * n + key];
            let mut j = i;
            while j > 0 && self.a[self.order[j - 1] * n + self.order[j - 1]] < key_val {
                self.order[j] = self.order[j - 1];
                j -= 1;
            }
            self.order[j] = key;
        }

        for col_new in 0..n {
            let col_old = self.order[col_new];
            self.evals[col_new] = self.a[col_old * n + col_old];
            for row in 0..n {
                self.evecs[row * n + col_new] = self.v[row * n + col_old];
            }
        }
    }
}

/// Compute symmetric Jacobi eigendecomposition $A = V \Lambda V^\top$ of an $n \times n$
/// real symmetric matrix stored in row-major flat buffer `a_in` (Golub & Van Loan 2013, §8.4).
///
/// Exploits symmetry throughout, returning `(eigenvalues, eigenvectors_col_major)` sorted in
/// descending eigenvalue order (`V[row * n + col]` is entry `row` of eigenvector `col`).
pub fn symmetric_jacobi_eigen(a_in: &[f64], n: usize) -> (Vec<f64>, Vec<f64>) {
    let mut ws = JacobiWorkspace::new(n);
    ws.decompose(a_in, n);
    (ws.evals, ws.evecs)
}

/// Compute symmetric sample covariance $C = \frac{1}{T} X X^\top$ with relative SPD diagonal ridge.
fn sample_covariance(channels: &[&[f64]], n_samples: usize, out: &mut [f64]) {
    let n = channels.len();
    out.fill(0.0);
    if n_samples == 0 {
        for i in 0..n {
            out[i * n + i] = COV_RIDGE_ABS;
        }
        return;
    }
    let inv_t = 1.0 / (n_samples as f64);
    let mut trace = 0.0_f64;
    for i in 0..n {
        let ci = channels[i];
        let mut diag = 0.0_f64;
        for &v in ci.iter().take(n_samples) {
            diag += v * v;
        }
        let dval = diag * inv_t;
        out[i * n + i] = dval;
        trace += dval;
        for j in (i + 1)..n {
            let cj = channels[j];
            let mut dot = 0.0_f64;
            for (&vi, &vj) in ci.iter().zip(cj.iter()).take(n_samples) {
                dot += vi * vj;
            }
            let cval = dot * inv_t;
            out[i * n + j] = cval;
            out[j * n + i] = cval;
        }
    }
    let ridge = (COV_RIDGE_REL * (trace / (n as f64))).max(COV_RIDGE_ABS);
    for i in 0..n {
        out[i * n + i] += ridge;
    }
}

fn median_and_mad(values: &mut [f64]) -> (f64, f64) {
    if values.is_empty() {
        return (0.0, 0.0);
    }
    values.sort_by(|a, b| a.partial_cmp(b).unwrap_or(core::cmp::Ordering::Equal));
    let mid = values.len() / 2;
    let med = if values.len().is_multiple_of(2) {
        0.5 * (values[mid - 1] + values[mid])
    } else {
        values[mid]
    };
    let mut devs: Vec<f64> = values.iter().map(|v| (*v - med).abs()).collect();
    devs.sort_by(|a, b| a.partial_cmp(b).unwrap_or(core::cmp::Ordering::Equal));
    let mad = if devs.len().is_multiple_of(2) {
        0.5 * (devs[mid - 1] + devs[mid])
    } else {
        devs[mid]
    };
    (med, mad)
}

/// Multi-channel IMU-referenced RLS / NLMS adaptive motion canceller (Haykin 2014).
///
/// Causally DC-blocks both the IMU axes and EEG channels using matched `0.05 Hz` first-order
/// filters (initialised on sample `0` for zero startup impulse from static gravity or electrode
/// DC offsets) and normalises AC IMU regressors by the causal raw acceleration scale (`>= 1.0`)
/// so `g` and `m/s²` streams behave identically. Shares one inverse-correlation matrix
/// $P \in \mathbb{R}^{d \times d}$ ($d = n_{\text{imu}} \cdot L$) across all EEG channels.
#[derive(Debug, Clone)]
struct ImuMotionCanceller {
    n_channels: usize,
    imu_axes: usize,
    taps: usize,
    dim: usize,
    mode: ImuCancellerMode,
    forgetting: f64,
    nlms_step: f64,
    scale_ewma_alpha: f64,
    ref_scale: f64,
    ref_scale_initialized: bool,
    ac_ewma_alpha: f64,
    ac_var_ema: f64,
    ac_scale_attack_alpha: f64,
    ac_scale_decay_alpha: f64,
    ac_var_scale: f64,
    imu_dc: Vec<CausalDcBlocker>,
    eeg_dc: Vec<CausalDcBlocker>,
    // Tap delay line u[axis * taps + tap] (stationary gravity-normalised DC-blocked IMU)
    u_vec: Vec<f64>,
    // Preallocated AC-RMS-normalised regressor scratch u_s = u_vec / ac_rms
    u_scaled_scratch: Vec<f64>,
    // Per-EEG-channel FIR weights w[ch * dim + k] in dimensionless unit-scale u_s coordinates (uV)
    weights: Vec<f64>,
    // Shared RLS inverse covariance P[row * dim + col] (in unit-scale u_s coordinates)
    p_inv: Vec<f64>,
    // Preallocated scratch vectors (zero allocation in step)
    pu_scratch: Vec<f64>,
    gain_scratch: Vec<f64>,
}

impl ImuMotionCanceller {
    fn new(
        sample_rate_hz: f64,
        n_channels: usize,
        imu_axes: usize,
        taps: usize,
        mode: ImuCancellerMode,
        forgetting: f64,
        nlms_step: f64,
    ) -> Self {
        let dim = imu_axes * taps;
        let mut p_inv = vec![0.0_f64; dim * dim];
        let diag_init = 1.0 / DEFAULT_RLS_DELTA;
        for i in 0..dim {
            p_inv[i * dim + i] = diag_init;
        }
        Self {
            n_channels,
            imu_axes,
            taps,
            dim,
            mode,
            forgetting,
            nlms_step,
            scale_ewma_alpha: 1.0 - libm::exp(-1.0 / (2.0 * sample_rate_hz)),
            ref_scale: 1.0,
            ref_scale_initialized: false,
            ac_ewma_alpha: 1.0 - libm::exp(-1.0 / (0.20 * sample_rate_hz)),
            ac_var_ema: 0.0,
            ac_scale_attack_alpha: 1.0 - libm::exp(-1.0 / (0.04 * sample_rate_hz)),
            ac_scale_decay_alpha: 1.0 - libm::exp(-1.0 / (6.0 * sample_rate_hz)),
            ac_var_scale: 0.0,
            imu_dc: vec![CausalDcBlocker::new(sample_rate_hz, DEFAULT_IMU_DC_BLOCK_HZ); imu_axes],
            eeg_dc: vec![CausalDcBlocker::new(sample_rate_hz, DEFAULT_IMU_DC_BLOCK_HZ); n_channels],
            u_vec: vec![0.0_f64; dim],
            u_scaled_scratch: vec![0.0_f64; dim],
            weights: vec![0.0_f64; n_channels * dim],
            p_inv,
            pu_scratch: vec![0.0_f64; dim],
            gain_scratch: vec![0.0_f64; dim],
        }
    }

    fn reset(&mut self) {
        self.ref_scale = 1.0;
        self.ref_scale_initialized = false;
        self.ac_var_ema = 0.0;
        self.ac_var_scale = 0.0;
        for dc in &mut self.imu_dc {
            dc.reset();
        }
        for dc in &mut self.eeg_dc {
            dc.reset();
        }
        self.u_vec.fill(0.0);
        self.u_scaled_scratch.fill(0.0);
        self.weights.fill(0.0);
        self.p_inv.fill(0.0);
        let diag_init = 1.0 / DEFAULT_RLS_DELTA;
        for i in 0..self.dim {
            self.p_inv[i * self.dim + i] = diag_init;
        }
    }

    /// Return the current trace of the shared RLS inverse-covariance matrix $P$.
    fn rls_trace(&self) -> f64 {
        let mut trace = 0.0_f64;
        for i in 0..self.dim {
            trace += self.p_inv[i * self.dim + i];
        }
        trace
    }

    /// Process one aligned block in place and return mean cancelled RMS across EEG channels.
    fn process_block(&mut self, eeg: &mut [&mut [f64]], imu: &[&[f64]], n_samples: usize) -> f64 {
        if self.dim == 0 || n_samples == 0 {
            return 0.0;
        }
        let d = self.dim;
        let mut cancelled_sq = 0.0_f64;

        for t in 0..n_samples {
            // Update causal raw IMU norm scale (>= 1.0) so g (~1) and m/s^2 (~9.81) share
            // identical dimensionless regressor units.
            let mut raw_sq = 0.0_f64;
            for imu_ax in imu.iter().take(self.imu_axes) {
                let v = imu_ax[t];
                raw_sq += v * v;
            }
            let raw_norm = libm::sqrt(raw_sq);
            if !self.ref_scale_initialized {
                self.ref_scale = raw_norm.max(0.25);
                self.ref_scale_initialized = true;
            } else {
                self.ref_scale = (self.ref_scale
                    + self.scale_ewma_alpha * (raw_norm - self.ref_scale))
                    .max(0.25);
            }
            let inv_scale = 1.0 / self.ref_scale;

            // Causally DC-block every IMU axis into stationary relative-g delay line `u_vec`
            // and track slow per-sample relative AC variance `ac_var_ema` (tau = 0.25 s).
            let mut rel_ac_sq = 0.0_f64;
            for (ax, imu_ax) in imu.iter().enumerate().take(self.imu_axes) {
                let ac_imu = self.imu_dc[ax].step(imu_ax[t]) * inv_scale;
                rel_ac_sq += ac_imu * ac_imu;
                let base = ax * self.taps;
                for tap in (1..self.taps).rev() {
                    self.u_vec[base + tap] = self.u_vec[base + tap - 1];
                }
                self.u_vec[base] = ac_imu;
            }
            self.ac_var_ema += self.ac_ewma_alpha * (rel_ac_sq - self.ac_var_ema);
            let scale_alpha = if rel_ac_sq > self.ac_var_scale {
                self.ac_scale_attack_alpha
            } else {
                self.ac_scale_decay_alpha
            };
            self.ac_var_scale += scale_alpha * (rel_ac_sq - self.ac_var_scale);

            // Stillness dead-zone: freeze weights/covariance AND gate y_hat = 0 while relative
            // AC IMU variance sits at the motionless sensor noise floor (ac_var_ema <= 6.4e-5)
            // so frozen weights never leak accelerometer noise into clean EEG after motion stops.
            if self.ac_var_ema <= DEFAULT_IMU_STILLNESS_DEAD_ZONE {
                for (ch, ch_buf) in eeg.iter_mut().enumerate().take(self.n_channels) {
                    ch_buf[t] = self.eeg_dc[ch].step(ch_buf[t]);
                }
                continue;
            }

            // Dimensionless AC-RMS normalisation for BOTH prediction (y_hat = w · u_s) and
            // update (w += g_s * err): keeps ||u_s||^2 <= taps and weights in pure microvolt
            // units, guaranteeing exact g == m/s^2 invariance AND preventing rising-ramp
            // inv_ac gain overshoot during sudden steps or posture transitions.
            let ac_rms = libm::sqrt(self.ac_var_scale).max(0.008);
            let inv_ac = 1.0 / ac_rms;
            let mut u_scaled_norm_sq = 0.0_f64;
            for (dst, &uk) in self.u_scaled_scratch.iter_mut().zip(self.u_vec.iter()) {
                let us = (uk * inv_ac).clamp(-2.5, 2.5);
                *dst = us;
                u_scaled_norm_sq += us * us;
            }

            match self.mode {
                ImuCancellerMode::Rls => {
                    // Shared Kalman gain in unit-scale coordinates: g_s = (P u_s) / (lambda + u_s^T P u_s).
                    let mut ut_p_u = 0.0_f64;
                    for i in 0..d {
                        let row = &self.p_inv[i * d..(i + 1) * d];
                        let mut acc = 0.0_f64;
                        for (pij, uj) in row.iter().zip(self.u_scaled_scratch.iter()) {
                            acc += pij * uj;
                        }
                        self.pu_scratch[i] = acc;
                        ut_p_u += self.u_scaled_scratch[i] * acc;
                    }
                    let denom = (self.forgetting + ut_p_u).max(1.0e-12);
                    let inv_denom = 1.0 / denom;
                    for i in 0..d {
                        self.gain_scratch[i] = self.pu_scratch[i] * inv_denom;
                    }

                    // Dimensionless prediction & weight update: y_hat = w · u_s, w += g_s * err.
                    for (ch, ch_buf) in eeg.iter_mut().enumerate().take(self.n_channels) {
                        let d_ac = self.eeg_dc[ch].step(ch_buf[t]);
                        let w = &mut self.weights[ch * d..(ch + 1) * d];
                        let mut y_hat = 0.0_f64;
                        for (wk, usk) in w.iter().zip(self.u_scaled_scratch.iter()) {
                            y_hat += wk * usk;
                        }
                        let err = d_ac - y_hat;
                        ch_buf[t] = err;
                        cancelled_sq += y_hat * y_hat;
                        for (wk, gk) in w.iter_mut().zip(self.gain_scratch.iter()) {
                            *wk = (*wk + err * gk).clamp(-1.0e5, 1.0e5);
                        }
                    }

                    // Symmetrised Sherman-Morrison Woodbury inverse covariance update with
                    // constant-trace regularisation ceiling (Lozano-Leal & Goodwin 1985):
                    // bounds trace(P) <= d / DEFAULT_RLS_DELTA along unexcited IMU directions.
                    let inv_lam = 1.0 / self.forgetting;
                    let max_trace = (d as f64) * (1.0 / DEFAULT_RLS_DELTA);
                    let mut trace = 0.0_f64;
                    for i in 0..d {
                        let gi = self.gain_scratch[i];
                        let pui = self.pu_scratch[i];
                        for j in i..d {
                            let sym_rank1 =
                                0.5 * (gi * self.pu_scratch[j] + self.gain_scratch[j] * pui);
                            let mut val = (self.p_inv[i * d + j] - sym_rank1) * inv_lam;
                            if i == j {
                                val = val.max(1.0e-9);
                                trace += val;
                            }
                            self.p_inv[i * d + j] = val;
                            self.p_inv[j * d + i] = val;
                        }
                    }
                    if trace > max_trace {
                        let scale = max_trace / trace;
                        for v in &mut self.p_inv {
                            *v *= scale;
                        }
                    }
                }
                ImuCancellerMode::Nlms => {
                    let denom = u_scaled_norm_sq + 1.0e-3;
                    let step_over_denom = self.nlms_step / denom;
                    for (ch, ch_buf) in eeg.iter_mut().enumerate().take(self.n_channels) {
                        let d_ac = self.eeg_dc[ch].step(ch_buf[t]);
                        let w = &mut self.weights[ch * d..(ch + 1) * d];
                        let mut y_hat = 0.0_f64;
                        for (wk, usk) in w.iter().zip(self.u_scaled_scratch.iter()) {
                            y_hat += wk * usk;
                        }
                        let err = d_ac - y_hat;
                        ch_buf[t] = err;
                        cancelled_sq += y_hat * y_hat;
                        let coeff = step_over_denom * err;
                        for (wk, usk) in w.iter_mut().zip(self.u_scaled_scratch.iter()) {
                            *wk = (*wk + coeff * usk).clamp(-1.0e5, 1.0e5);
                        }
                    }
                }
            }
        }
        libm::sqrt(cancelled_sq / ((self.n_channels * n_samples) as f64))
    }
}

/// Verified clean-baseline spatial state for Online ASR (`n_channels >= 8`).
#[derive(Debug, Clone)]
struct AsrCalibration {
    /// Clean symmetric mixing root $M = U_0 \Lambda_0^{1/2} U_0^\top$ ($C \times C$).
    mixing_m: Vec<f64>,
    /// Clean calibration eigenvector matrix $U_0$ ($C \times C$, column-major eigenvectors).
    basis_u0: Vec<f64>,
    /// Per-component squared RMS thresholds $T_k^2$ in the clean calibration basis $U_0$.
    threshold_sq: Vec<f64>,
    /// True if at least one component's empirical MAD fell below the 5% median floor
    /// (typically indicating an artificially stationary calibration baseline).
    mad_floor_hit: bool,
}

/// Preallocated scratch matrices for zero-allocation steady-state Online ASR projection.
#[derive(Debug, Clone)]
struct AsrScratch {
    cov: Vec<f64>,
    r_curr: Vec<f64>,
    sample_col: Vec<f64>,
    keep: Vec<bool>,
    v_win: Vec<f64>,
    a_mat: Vec<f64>,
    gram: Vec<f64>,
    b_mat: Vec<f64>,
    a_pinv: Vec<f64>,
    m_apinv: Vec<f64>,
    jacobi: JacobiWorkspace,
}

impl AsrScratch {
    fn new(n: usize) -> Self {
        let mut r_curr = vec![0.0_f64; n * n];
        for i in 0..n {
            r_curr[i * n + i] = 1.0;
        }
        Self {
            cov: vec![0.0_f64; n * n],
            r_curr,
            sample_col: vec![0.0_f64; n],
            keep: vec![false; n],
            v_win: vec![0.0_f64; n * n],
            a_mat: vec![0.0_f64; n * n],
            gram: vec![0.0_f64; n * n],
            b_mat: vec![0.0_f64; n * n],
            a_pinv: vec![0.0_f64; n * n],
            m_apinv: vec![0.0_f64; n * n],
            jacobi: JacobiWorkspace::new(n),
        }
    }
}

/// Multi-stage causal biosignal artefact rejection pipeline.
///
/// Combines adaptive `50/60 Hz` mains notching, IMU-referenced RLS/NLMS motion cancellation,
/// Online Artifact Subspace Reconstruction (strictly when `n_channels >= 8` and calibrated),
/// and single-channel EOG/EMG kurtosis/amplitude/high-frequency micro-veto.
#[derive(Debug, Clone)]
pub struct ArtifactPipeline {
    config: ArtifactPipelineConfig,
    notch_banks: Vec<ChannelNotchBank>,
    active_mains_hz: Option<f64>,
    // Preallocated >= 0.5 s per-channel ring buffer for block-length-independent 50/60 Hz detection.
    mains_detect_ring: Vec<f64>,
    mains_detect_len: usize,
    mains_detect_cursor: usize,
    mains_detect_filled: usize,
    imu_canceller: ImuMotionCanceller,
    asr_calibration: Option<AsrCalibration>,
    // Previous block reconstruction matrix R_prev (C x C) for smooth cosine crossfading.
    r_prev: Vec<f64>,
    // Preallocated scratch matrices for zero-allocation steady-state Online ASR projection.
    asr_scratch: AsrScratch,
}

impl ArtifactPipeline {
    /// Construct a validated [`ArtifactPipeline`].
    ///
    /// # Errors
    /// Returns [`ArtifactError`] if any configuration parameter is invalid.
    pub fn new(config: ArtifactPipelineConfig) -> Result<Self, ArtifactError> {
        config.validate()?;
        let n = config.n_channels;
        let active_mains_hz = match config.mains_mode {
            MainsLineMode::Off | MainsLineMode::Auto50Or60Hz => None,
            MainsLineMode::Fixed50Hz => Some(50.0),
            MainsLineMode::Fixed60Hz => Some(60.0),
        };
        let mut notch_banks = vec![ChannelNotchBank::inactive(); n];
        if let Some(f0) = active_mains_hz {
            for bank in &mut notch_banks {
                bank.configure(
                    config.sample_rate_hz,
                    f0,
                    config.mains_notch_q,
                    config.notch_harmonics,
                );
            }
        }
        let mains_detect_len = (libm::round(0.5 * config.sample_rate_hz) as usize).max(128);
        let mut r_prev = vec![0.0_f64; n * n];
        for i in 0..n {
            r_prev[i * n + i] = 1.0;
        }
        Ok(Self {
            imu_canceller: ImuMotionCanceller::new(
                config.sample_rate_hz,
                n,
                config.imu_axes,
                config.imu_taps,
                config.imu_mode,
                config.rls_forgetting,
                config.nlms_step_size,
            ),
            config,
            notch_banks,
            active_mains_hz,
            mains_detect_ring: vec![0.0_f64; n * mains_detect_len],
            mains_detect_len,
            mains_detect_cursor: 0,
            mains_detect_filled: 0,
            asr_calibration: None,
            r_prev,
            asr_scratch: AsrScratch::new(n),
        })
    }

    /// Construct a validated [`ArtifactPipeline`] from a JSON-serialised
    /// [`ArtifactPipelineConfig`] string.
    ///
    /// # Errors
    /// Returns [`ArtifactError`] if JSON parsing or configuration validation fails.
    pub fn from_config_json(config_json: &str) -> Result<Self, ArtifactError> {
        let config: ArtifactPipelineConfig = serde_json::from_str(config_json).map_err(|_| {
            ArtifactError::CalibrationRefused("invalid ArtifactPipelineConfig JSON")
        })?;
        Self::new(config)
    }

    /// Borrow the validated [`ArtifactPipelineConfig`].
    #[must_use]
    pub const fn config(&self) -> &ArtifactPipelineConfig {
        &self.config
    }

    /// Return the currently active spatial cleaning mode.
    ///
    /// Always returns [`ArtifactCleaningMode::ChannelMicroVetoFallback`] when
    /// `n_channels < ASR_MIN_CHANNELS` (`8`) or before [`Self::calibrate_asr`] succeeds.
    #[must_use]
    pub const fn active_mode(&self) -> ArtifactCleaningMode {
        if self.config.n_channels >= ASR_MIN_CHANNELS && self.asr_calibration.is_some() {
            ArtifactCleaningMode::OnlineAsr
        } else {
            ArtifactCleaningMode::ChannelMicroVetoFallback
        }
    }

    /// Return whether Online ASR calibration is loaded and active (`n_channels >= 8`).
    #[must_use]
    pub const fn is_asr_calibrated(&self) -> bool {
        self.asr_calibration.is_some() && self.config.n_channels >= ASR_MIN_CHANNELS
    }

    /// Return the currently locked mains notch fundamental frequency (`50.0`, `60.0`, or `None`).
    #[must_use]
    pub const fn active_mains_hz(&self) -> Option<f64> {
        self.active_mains_hz
    }

    /// Return the current trace of the shared IMU-RLS inverse covariance matrix $P$ (`0.0` when
    /// `imu_axes == 0`).
    #[must_use]
    pub fn imu_rls_trace(&self) -> f64 {
        self.imu_canceller.rls_trace()
    }

    /// Return `true` when the loaded ASR calibration hit the 5% median MAD floor on at least one
    /// eigencomponent (indicating an unusually stationary baseline whose thresholds may be tight
    /// for large in-session state shifts; resting calibration should span expected session states).
    #[must_use]
    pub fn asr_calibration_mad_floor_hit(&self) -> bool {
        self.asr_calibration
            .as_ref()
            .is_some_and(|cal| cal.mad_floor_hit)
    }

    /// Reset filter states, adaptive IMU weights, auto-mains accumulator, and ASR crossfade
    /// memory (retaining calibration).
    pub fn reset_runtime(&mut self) {
        for bank in &mut self.notch_banks {
            if self.config.mains_mode == MainsLineMode::Auto50Or60Hz {
                bank.clear_inactive();
            } else {
                bank.reset();
            }
        }
        if self.config.mains_mode == MainsLineMode::Auto50Or60Hz {
            self.active_mains_hz = None;
        }
        self.mains_detect_ring.fill(0.0);
        self.mains_detect_cursor = 0;
        self.mains_detect_filled = 0;
        self.imu_canceller.reset();
        self.r_prev.fill(0.0);
        for i in 0..self.config.n_channels {
            self.r_prev[i * self.config.n_channels + i] = 1.0;
        }
    }

    /// Fit Online ASR clean-subspace statistics from a resting baseline recording.
    ///
    /// Refuses montages with fewer than `8` channels ([`ASR_MIN_CHANNELS`]), segments shorter
    /// than `2.0 s`, non-finite samples, or recordings where fewer than half of sliding
    /// calibration windows pass amplitude/kurtosis screening. When mains notching is enabled
    /// (`Fixed50Hz`, `Fixed60Hz`, or `Auto50Or60Hz`), the baseline copy is causally notched
    /// with the same bank before computing $C_0$ and thresholds so power-line hum does not
    /// inflate ASR thresholds. Calibration recordings should include the natural resting brain
    /// states expected during the session; if any component's empirical MAD hits the 5% median
    /// floor, [`Self::asr_calibration_mad_floor_hit`] reports `true`.
    ///
    /// # Errors
    /// Returns [`ArtifactError`] on invalid shape, `< 8` channels, non-finite inputs, or
    /// insufficient clean baseline data.
    pub fn calibrate_asr(&mut self, baseline_channels: &[&[f64]]) -> Result<(), ArtifactError> {
        let n = self.config.n_channels;
        if n < ASR_MIN_CHANNELS {
            return Err(ArtifactError::CalibrationRefused(
                "Online ASR requires at least 8 EEG channels; use ChannelMicroVetoFallback",
            ));
        }
        if baseline_channels.len() != n {
            return Err(ArtifactError::ShapeMismatch {
                expected: n,
                got: baseline_channels.len(),
            });
        }
        let n_samples = baseline_channels[0].len();
        if baseline_channels.iter().any(|c| c.len() != n_samples) {
            return Err(ArtifactError::ShapeMismatch {
                expected: n_samples,
                got: baseline_channels
                    .iter()
                    .find(|c| c.len() != n_samples)
                    .map_or(0, |c| c.len()),
            });
        }
        let min_samples =
            libm::ceil(MIN_ASR_CALIBRATION_SECONDS * self.config.sample_rate_hz) as usize;
        if n_samples < min_samples {
            return Err(ArtifactError::CalibrationRefused(
                "baseline shorter than minimum 2.0 s duration",
            ));
        }
        for ch in baseline_channels {
            if ch.iter().any(|v| !v.is_finite()) {
                return Err(ArtifactError::NonFiniteInput);
            }
        }

        // Preprocess calibration baseline through the configured mains notch bank (on a local
        // copy) so 50/60 Hz hum present during calibration does not inflate ASR thresholds.
        let fs = self.config.sample_rate_hz;
        let cal_mains_hz = match self.config.mains_mode {
            MainsLineMode::Off => None,
            MainsLineMode::Fixed50Hz => Some(50.0),
            MainsLineMode::Fixed60Hz => Some(60.0),
            MainsLineMode::Auto50Or60Hz => self.active_mains_hz.or_else(|| {
                let mut p50 = 0.0_f64;
                let mut ref50 = 0.0_f64;
                let mut p60 = 0.0_f64;
                let mut ref60 = 0.0_f64;
                let probe_len = n_samples.min(self.mains_detect_len);
                for ch in baseline_channels {
                    let seg = &ch[..probe_len];
                    p50 += goertzel_power(seg, fs, 50.0);
                    ref50 += 0.5 * (goertzel_power(seg, fs, 45.0) + goertzel_power(seg, fs, 55.0));
                    p60 += goertzel_power(seg, fs, 60.0);
                    ref60 += 0.5 * (goertzel_power(seg, fs, 55.0) + goertzel_power(seg, fs, 65.0));
                }
                let r50 = p50 / ref50.max(1.0e-18);
                let r60 = p60 / ref60.max(1.0e-18);
                if r60 > 4.0 && r60 > r50 && p60 > 1.0e-12 {
                    Some(60.0)
                } else if r50 > 4.0 && r50 >= r60 && p50 > 1.0e-12 {
                    Some(50.0)
                } else {
                    None
                }
            }),
        };
        let preprocessed_buf: Vec<Vec<f64>> = if let Some(f0) = cal_mains_hz {
            baseline_channels
                .iter()
                .map(|ch| {
                    let mut bank = ChannelNotchBank::inactive();
                    bank.configure(
                        fs,
                        f0,
                        self.config.mains_notch_q,
                        self.config.notch_harmonics,
                    );
                    ch.iter().map(|&v| bank.step(v)).collect()
                })
                .collect()
        } else {
            Vec::new()
        };
        let work_channels: Vec<&[f64]> = if preprocessed_buf.is_empty() {
            baseline_channels.to_vec()
        } else {
            preprocessed_buf.iter().map(Vec::as_slice).collect()
        };

        // Screen sliding 0.5 s calibration windows for gross amplitude/kurtosis bursts so
        // clean ASR statistics are not poisoned by blinks during calibration.
        let win_len = (libm::round(0.5 * self.config.sample_rate_hz) as usize).max(32);
        let hop = (win_len / 2).max(16);
        let mut clean_starts = Vec::new();
        let mut total_windows = 0_usize;
        let mut start = 0_usize;
        while start + win_len <= n_samples {
            total_windows += 1;
            let mut is_clean = true;
            for ch in &work_channels {
                let seg = &ch[start..start + win_len];
                let mut lo = f64::INFINITY;
                let mut hi = f64::NEG_INFINITY;
                for &v in seg {
                    lo = lo.min(v);
                    hi = hi.max(v);
                }
                if (hi - lo) > self.config.amplitude_threshold_uv
                    || excess_kurtosis(seg).is_some_and(|k| k > self.config.kurtosis_threshold)
                {
                    is_clean = false;
                    break;
                }
            }
            if is_clean {
                clean_starts.push(start);
            }
            start += hop;
        }
        if total_windows == 0 || clean_starts.len() * 2 < total_windows {
            return Err(ArtifactError::CalibrationRefused(
                "fewer than 50% of calibration windows passed artefact screening",
            ));
        }

        // Pool clean calibration windows into symmetric covariance C_0.
        let mut cov_sum = vec![0.0_f64; n * n];
        let mut win_cov = vec![0.0_f64; n * n];
        let mut slices: Vec<&[f64]> = Vec::with_capacity(n);
        for &s in &clean_starts {
            slices.clear();
            for ch in &work_channels {
                slices.push(&ch[s..s + win_len]);
            }
            sample_covariance(&slices, win_len, &mut win_cov);
            for (dst, &val) in cov_sum.iter_mut().zip(win_cov.iter()) {
                *dst += val;
            }
        }
        let inv_w = 1.0 / (clean_starts.len() as f64);
        for val in &mut cov_sum {
            *val *= inv_w;
        }

        // Symmetric Jacobi eigendecomposition: C_0 = U_0 Lambda_0 U_0^T -> M = U_0 Lambda_0^{1/2} U_0^T.
        let (evals, u0) = symmetric_jacobi_eigen(&cov_sum, n);
        let mut mixing_m = vec![0.0_f64; n * n];
        for i in 0..n {
            for j in i..n {
                let mut acc = 0.0_f64;
                for k in 0..n {
                    let s = libm::sqrt(evals[k].max(COV_RIDGE_ABS));
                    acc += u0[i * n + k] * s * u0[j * n + k];
                }
                mixing_m[i * n + j] = acc;
                mixing_m[j * n + i] = acc;
            }
        }

        // Project clean windows into eigenbasis U_0 to derive robust median + k * 1.4826 * MAD
        // RMS thresholds per component (Mullen et al. 2015 / Chang et al. 2020).
        let mut comp_rms: Vec<Vec<f64>> = (0..n)
            .map(|_| Vec::with_capacity(clean_starts.len()))
            .collect();
        for &s in &clean_starts {
            for k in 0..n {
                let mut sq = 0.0_f64;
                for t in s..(s + win_len) {
                    let mut proj = 0.0_f64;
                    for (ch, ch_buf) in work_channels.iter().enumerate() {
                        proj += u0[ch * n + k] * ch_buf[t];
                    }
                    sq += proj * proj;
                }
                comp_rms[k].push(libm::sqrt(sq / (win_len as f64)));
            }
        }

        let mut threshold_sq = vec![0.0_f64; n];
        let mut mad_floor_hit = false;
        for (k, rms_vals) in comp_rms.iter_mut().enumerate() {
            let (med, mad) = median_and_mad(rms_vals);
            let emp_sd = 1.4826 * mad;
            let floor_sd = 0.05 * med;
            if emp_sd < floor_sd {
                mad_floor_hit = true;
            }
            // Guard against zero-MAD synthetic stationary baselines with a 5% median floor.
            let robust_sd = emp_sd.max(floor_sd).max(1.0e-6);
            let thresh = med + self.config.asr_cutoff_sd * robust_sd;
            threshold_sq[k] = thresh * thresh;
        }

        self.asr_calibration = Some(AsrCalibration {
            mixing_m,
            basis_u0: u0,
            threshold_sq,
            mad_floor_hit,
        });
        Ok(())
    }

    /// Clean an aligned multi-channel EEG block in place and return [`ArtifactBlockReport`].
    ///
    /// Executes in causal sequence:
    /// 1. Adaptive or fixed `50/60 Hz` (+ harmonics) mains notch bank.
    /// 2. IMU-referenced RLS/NLMS motion cancellation (when `imu` is `Some` and `imu_axes > 0`).
    /// 3. Online ASR spatial reconstruction (strictly when `n_channels >= 8` and calibrated).
    /// 4. Per-channel amplitude, excess-kurtosis, and EMG high-frequency power micro-veto.
    ///
    /// For strictly zero-allocation real-time audio/worklet loops, use [`Self::process_block_into`]
    /// with a preallocated [`ArtifactBlockScratch`].
    ///
    /// # Errors
    /// Returns [`ArtifactError`] on dimension mismatch or non-finite samples.
    pub fn process_block(
        &mut self,
        eeg: &mut [&mut [f64]],
        imu: Option<&[&[f64]]>,
    ) -> Result<ArtifactBlockReport, ArtifactError> {
        let mut scratch = ArtifactBlockScratch::new(self.config.n_channels);
        self.process_block_into(eeg, imu, &mut scratch)?;
        Ok(scratch.to_report())
    }

    /// Clean an aligned multi-channel EEG block in place with **zero heap allocations**,
    /// writing per-channel telemetry into a preallocated [`ArtifactBlockScratch`].
    ///
    /// # Errors
    /// Returns [`ArtifactError`] on dimension mismatch, scratch size mismatch, or non-finite samples.
    pub fn process_block_into(
        &mut self,
        eeg: &mut [&mut [f64]],
        imu: Option<&[&[f64]]>,
        out: &mut ArtifactBlockScratch,
    ) -> Result<(), ArtifactError> {
        let n = self.config.n_channels;
        if eeg.len() != n {
            return Err(ArtifactError::ShapeMismatch {
                expected: n,
                got: eeg.len(),
            });
        }
        if out.channel_peak_to_peak.len() != n
            || out.channel_excess_kurtosis.len() != n
            || out.channel_emg_ratio.len() != n
            || out.micro_veto_channels.len() != n
        {
            return Err(ArtifactError::ShapeMismatch {
                expected: n,
                got: out.channel_peak_to_peak.len(),
            });
        }
        let n_samples = eeg[0].len();
        if n_samples == 0 {
            return Err(ArtifactError::ShapeMismatch {
                expected: 1,
                got: 0,
            });
        }
        for ch in eeg.iter() {
            if ch.len() != n_samples {
                return Err(ArtifactError::ShapeMismatch {
                    expected: n_samples,
                    got: ch.len(),
                });
            }
            if ch.iter().any(|v| !v.is_finite()) {
                return Err(ArtifactError::NonFiniteInput);
            }
        }
        if let Some(imu_ref) = imu
            && self.config.imu_axes > 0
        {
            if imu_ref.len() != self.config.imu_axes {
                return Err(ArtifactError::ShapeMismatch {
                    expected: self.config.imu_axes,
                    got: imu_ref.len(),
                });
            }
            for ax in imu_ref {
                if ax.len() != n_samples {
                    return Err(ArtifactError::ShapeMismatch {
                        expected: n_samples,
                        got: ax.len(),
                    });
                }
                if ax.iter().any(|v| !v.is_finite()) {
                    return Err(ArtifactError::NonFiniteInput);
                }
            }
        }

        // Stage 1: Adaptive 50/60 Hz detection & notch filtering (preallocated in-place banks).
        self.maybe_lock_auto_mains(eeg);
        if self.active_mains_hz.is_some() {
            for (ch, ch_buf) in eeg.iter_mut().enumerate() {
                let bank = &mut self.notch_banks[ch];
                for sample in ch_buf.iter_mut() {
                    *sample = bank.step(*sample);
                }
            }
        }

        // Stage 2: Synchronised IMU-referenced RLS / NLMS motion cancellation.
        let imu_cancelled_rms = match imu {
            Some(imu_ref) if self.config.imu_axes > 0 => {
                self.imu_canceller.process_block(eeg, imu_ref, n_samples)
            }
            _ => 0.0,
        };

        // Stage 3: Online ASR spatial reconstruction (strictly when n_channels >= 8 and calibrated).
        let mode = self.active_mode();
        let mut asr_rejected_components = 0_usize;
        let mut asr_all_rejected = false;
        if mode == ArtifactCleaningMode::OnlineAsr {
            let (rejected, all_rej) = self.apply_online_asr_block(eeg, n_samples);
            asr_rejected_components = rejected;
            asr_all_rejected = all_rej;
        }

        // Stage 4: Per-channel EOG/EMG amplitude, excess-kurtosis, and high-frequency micro-veto.
        let fs = self.config.sample_rate_hz;
        let mut any_veto = false;

        for (ch_idx, ch_buf) in eeg.iter().enumerate() {
            let mut lo = f64::INFINITY;
            let mut hi = f64::NEG_INFINITY;
            for &v in ch_buf.iter() {
                lo = lo.min(v);
                hi = hi.max(v);
            }
            let ptp = hi - lo;
            let kurt_opt = excess_kurtosis(ch_buf);
            let kurt = kurt_opt.unwrap_or(0.0);
            // Narrowband Goertzel probe grid spanning EEG (2–24 Hz) vs EMG (32–44 Hz).
            let mut eeg_pow = 0.0_f64;
            for &f in &[2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 16.0, 20.0, 24.0] {
                eeg_pow += goertzel_power(ch_buf, fs, f);
            }
            let mut emg_pow = 0.0_f64;
            for &f in &[32.0, 36.0, 40.0, 44.0] {
                emg_pow += goertzel_power(ch_buf, fs, f);
            }
            let emg_ratio = if eeg_pow > 1.0e-18 {
                emg_pow / eeg_pow
            } else if emg_pow > 1.0e-12 {
                1.0e6
            } else {
                0.0
            };
            let vetoed = ptp > self.config.amplitude_threshold_uv
                || kurt_opt.is_some_and(|k| k > self.config.kurtosis_threshold)
                || emg_ratio > self.config.emg_ratio_threshold;
            out.channel_peak_to_peak[ch_idx] = ptp;
            out.channel_excess_kurtosis[ch_idx] = kurt;
            out.channel_emg_ratio[ch_idx] = emg_ratio;
            out.micro_veto_channels[ch_idx] = vetoed;
            any_veto |= vetoed;
        }

        out.mode = mode;
        out.asr_rejected_components = asr_rejected_components;
        out.active_mains_hz = self.active_mains_hz;
        out.imu_cancelled_rms = imu_cancelled_rms;
        out.block_vetoed = asr_all_rejected || any_veto;
        Ok(())
    }

    fn maybe_lock_auto_mains(&mut self, eeg: &[&mut [f64]]) {
        if self.config.mains_mode != MainsLineMode::Auto50Or60Hz || self.active_mains_hz.is_some() {
            return;
        }
        let n_samples = eeg[0].len();
        let det_len = self.mains_detect_len;
        let mut cursor = self.mains_detect_cursor;
        for t in 0..n_samples {
            for (ch, ch_buf) in eeg.iter().enumerate() {
                self.mains_detect_ring[ch * det_len + cursor] = ch_buf[t];
            }
            cursor += 1;
            if cursor == det_len {
                cursor = 0;
            }
        }
        self.mains_detect_cursor = cursor;
        self.mains_detect_filled = (self.mains_detect_filled + n_samples).min(det_len);
        if self.mains_detect_filled < det_len {
            return;
        }

        let fs = self.config.sample_rate_hz;
        let mut p50 = 0.0_f64;
        let mut ref50 = 0.0_f64;
        let mut p60 = 0.0_f64;
        let mut ref60 = 0.0_f64;
        for ch in 0..self.config.n_channels {
            let ring = &self.mains_detect_ring[ch * det_len..(ch + 1) * det_len];
            p50 += goertzel_power_ring(ring, cursor, fs, 50.0);
            ref50 += 0.5
                * (goertzel_power_ring(ring, cursor, fs, 45.0)
                    + goertzel_power_ring(ring, cursor, fs, 55.0));
            p60 += goertzel_power_ring(ring, cursor, fs, 60.0);
            ref60 += 0.5
                * (goertzel_power_ring(ring, cursor, fs, 55.0)
                    + goertzel_power_ring(ring, cursor, fs, 65.0));
        }
        // Require >= 4x (+6 dB) narrowband prominence over symmetric adjacent reference bins
        // across the accumulated >= 0.5 s window (works identically for 25..=128+ sample packets).
        let ratio50 = p50 / ref50.max(1.0e-18);
        let ratio60 = p60 / ref60.max(1.0e-18);
        let chosen = if ratio60 > 4.0 && ratio60 > ratio50 && p60 > 1.0e-12 {
            Some(60.0)
        } else if ratio50 > 4.0 && ratio50 >= ratio60 && p50 > 1.0e-12 {
            Some(50.0)
        } else {
            None
        };
        if let Some(f0) = chosen {
            self.active_mains_hz = Some(f0);
            for bank in &mut self.notch_banks {
                bank.configure(
                    fs,
                    f0,
                    self.config.mains_notch_q,
                    self.config.notch_harmonics,
                );
            }
        }
    }

    fn apply_online_asr_block(
        &mut self,
        eeg: &mut [&mut [f64]],
        n_samples: usize,
    ) -> (usize, bool) {
        let n = self.config.n_channels;
        let Some(cal) = self.asr_calibration.as_ref() else {
            return (0, false);
        };
        let sc = &mut self.asr_scratch;

        // Compute window covariance C_w directly from &mut [&mut [f64]] with zero heap allocation.
        sc.cov.fill(0.0);
        let inv_t = 1.0 / (n_samples as f64);
        let mut trace = 0.0_f64;
        for i in 0..n {
            let ci = &eeg[i][..n_samples];
            let mut diag = 0.0_f64;
            for &v in ci {
                diag += v * v;
            }
            let dval = diag * inv_t;
            sc.cov[i * n + i] = dval;
            trace += dval;
            for (j, ch_j) in eeg.iter().enumerate().take(n).skip(i + 1) {
                let cj = &ch_j[..n_samples];
                let mut dot = 0.0_f64;
                for (&vi, &vj) in ci.iter().zip(cj.iter()) {
                    dot += vi * vj;
                }
                let cval = dot * inv_t;
                sc.cov[i * n + j] = cval;
                sc.cov[j * n + i] = cval;
            }
        }
        let ridge = (COV_RIDGE_REL * (trace / (n as f64))).max(COV_RIDGE_ABS);
        for i in 0..n {
            sc.cov[i * n + i] += ridge;
        }

        sc.jacobi.decompose(&sc.cov, n);
        sc.v_win.copy_from_slice(&sc.jacobi.evecs);

        // Evaluate directional clean-subspace threshold for every eigenvector v_j:
        // keep iff lambda_j <= sum_k (T_k * (U_0^T v_j)_k)^2  (Chang et al. 2020 Eq. 4).
        let mut kept_count = 0_usize;
        for (j, keep_slot) in sc.keep.iter_mut().enumerate().take(n) {
            let mut dir_thresh_sq = 0.0_f64;
            for k in 0..n {
                let mut dot = 0.0_f64;
                for row in 0..n {
                    dot += cal.basis_u0[row * n + k] * sc.v_win[row * n + j];
                }
                dir_thresh_sq += cal.threshold_sq[k] * dot * dot;
            }
            if sc.jacobi.evals[j] <= dir_thresh_sq {
                *keep_slot = true;
                kept_count += 1;
            } else {
                *keep_slot = false;
            }
        }
        let rejected = n - kept_count;

        if rejected == 0 {
            sc.r_curr.fill(0.0);
            for i in 0..n {
                sc.r_curr[i * n + i] = 1.0;
            }
        } else if kept_count == 0 {
            sc.r_curr.fill(0.0);
        } else {
            // Compute A = P_keep V^T M (n x n, zeroing rejected rows j where !keep[j]).
            sc.a_mat.fill(0.0);
            for j in 0..n {
                if !sc.keep[j] {
                    continue;
                }
                for col in 0..n {
                    let mut acc = 0.0_f64;
                    for r in 0..n {
                        acc += sc.v_win[r * n + j] * cal.mixing_m[r * n + col];
                    }
                    sc.a_mat[j * n + col] = acc;
                }
            }
            // Truncated-SVD Moore-Penrose pseudoinverse A^+ via symmetric Jacobi on G = A^T A:
            // G = W D W^T  =>  A^+ = W D^+ W^T A^T  (zero allocation, SPD-structured).
            for i in 0..n {
                for j in i..n {
                    let mut acc = 0.0_f64;
                    for row in 0..n {
                        acc += sc.a_mat[row * n + i] * sc.a_mat[row * n + j];
                    }
                    sc.gram[i * n + j] = acc;
                    sc.gram[j * n + i] = acc;
                }
            }
            sc.jacobi.decompose(&sc.gram, n);
            let max_g = sc.jacobi.evals[0].max(COV_RIDGE_ABS);
            let pinv_tol = max_g * 1.0e-8;

            for i in 0..n {
                for j in i..n {
                    let mut acc = 0.0_f64;
                    for k in 0..n {
                        if sc.jacobi.evals[k] > pinv_tol {
                            acc += sc.jacobi.evecs[i * n + k]
                                * (1.0 / sc.jacobi.evals[k])
                                * sc.jacobi.evecs[j * n + k];
                        }
                    }
                    sc.b_mat[i * n + j] = acc;
                    sc.b_mat[j * n + i] = acc;
                }
            }
            for i in 0..n {
                for j in 0..n {
                    let mut acc = 0.0_f64;
                    for k in 0..n {
                        acc += sc.b_mat[i * n + k] * sc.a_mat[j * n + k];
                    }
                    sc.a_pinv[i * n + j] = acc;
                }
            }
            for i in 0..n {
                for j in 0..n {
                    let mut acc = 0.0_f64;
                    for k in 0..n {
                        acc += cal.mixing_m[i * n + k] * sc.a_pinv[k * n + j];
                    }
                    sc.m_apinv[i * n + j] = acc;
                }
            }
            for i in 0..n {
                for j in 0..n {
                    let mut acc = 0.0_f64;
                    for k in 0..n {
                        acc += sc.m_apinv[i * n + k] * sc.v_win[j * n + k];
                    }
                    sc.r_curr[i * n + j] = acc;
                }
            }
        }

        // Apply a short raised-cosine de-click crossfade between R_prev and R_curr at the
        // block boundary (<= 8 samples, ~31 ms at 256 Hz) so sudden blink onsets inside the
        // current block receive full R_curr rejection rather than leaking through R_prev = I.
        let need_apply = rejected > 0
            || (0..n).any(|i| {
                (0..n).any(|j| {
                    let expected = if i == j { 1.0 } else { 0.0 };
                    (self.r_prev[i * n + j] - expected).abs() > 1.0e-12
                })
            });
        if need_apply {
            let ramp_len = n_samples.clamp(1, 8);
            let inv_ramp = 1.0 / (ramp_len as f64);
            for t in 0..n_samples {
                let blend = if t < ramp_len {
                    0.5 * (1.0 - libm::cos(PI * ((t + 1) as f64) * inv_ramp))
                } else {
                    1.0
                };
                let one_minus = 1.0 - blend;
                for (ch, ch_buf) in eeg.iter().enumerate() {
                    sc.sample_col[ch] = ch_buf[t];
                }
                for (i, ch_buf) in eeg.iter_mut().enumerate() {
                    let mut out = 0.0_f64;
                    let row_base = i * n;
                    for (j, &xj) in sc.sample_col.iter().enumerate() {
                        let r_ij =
                            one_minus * self.r_prev[row_base + j] + blend * sc.r_curr[row_base + j];
                        out += r_ij * xj;
                    }
                    ch_buf[t] = out;
                }
            }
        }
        self.r_prev.copy_from_slice(&sc.r_curr);
        (rejected, kept_count == 0)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Deterministic xorshift64 helper for synthetic multi-channel EEG ground-truth fixtures.
    struct TestRng(u64);
    impl TestRng {
        fn new(seed: u64) -> Self {
            Self(seed)
        }
        fn next_u64(&mut self) -> u64 {
            let mut x = self.0;
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            self.0 = x;
            x
        }
        fn normal(&mut self) -> f64 {
            let u1 = ((self.next_u64() >> 11) as f64 / ((1_u64 << 53) as f64)).max(1.0e-12);
            let u2 = (self.next_u64() >> 11) as f64 / ((1_u64 << 53) as f64);
            libm::sqrt(-2.0 * libm::log(u1)) * libm::cos(TAU * u2)
        }
    }

    fn circular_phase_error(clean: &[f64], test: &[f64], fs: f64, freq_hz: f64) -> f64 {
        let mut re_c = 0.0;
        let mut im_c = 0.0;
        let mut re_t = 0.0;
        let mut im_t = 0.0;
        for (n, (&c, &t)) in clean.iter().zip(test.iter()).enumerate() {
            let (s, cs) = libm::sincos(TAU * freq_hz * (n as f64) / fs);
            re_c += c * cs;
            im_c -= c * s;
            re_t += t * cs;
            im_t -= t * s;
        }
        let phi_c = libm::atan2(im_c, re_c);
        let phi_t = libm::atan2(im_t, re_t);
        let mut d = (phi_t - phi_c) % TAU;
        if d > PI {
            d -= TAU;
        } else if d < -PI {
            d += TAU;
        }
        d.abs()
    }

    fn snr_db(clean: &[f64], test: &[f64]) -> f64 {
        let mut sig = 0.0;
        let mut err = 0.0;
        for (&c, &t) in clean.iter().zip(test.iter()) {
            sig += c * c;
            let d = t - c;
            err += d * d;
        }
        10.0 * libm::log10(sig / err.max(1.0e-18))
    }

    #[test]
    fn symmetric_jacobi_reconstructs_spd_matrix_to_machine_precision() {
        let n = 8;
        let mut rng = TestRng::new(0x1234_5678);
        let mut b = vec![0.0_f64; n * n];
        for v in &mut b {
            *v = rng.normal();
        }
        let mut a = vec![0.0_f64; n * n];
        for i in 0..n {
            for j in 0..n {
                let mut acc = if i == j { 0.5 } else { 0.0 };
                for k in 0..n {
                    acc += b[i * n + k] * b[j * n + k];
                }
                a[i * n + j] = acc;
            }
        }
        let (evals, evecs) = symmetric_jacobi_eigen(&a, n);
        // Verify descending order and positive definiteness.
        for k in 0..(n - 1) {
            assert!(evals[k] >= evals[k + 1] && evals[k + 1] > 0.0);
        }
        // Verify V^T V = I and V Lambda V^T = A to < 1e-12.
        for i in 0..n {
            for j in 0..n {
                let mut ortho = 0.0;
                let mut recon = 0.0;
                for k in 0..n {
                    ortho += evecs[k * n + i] * evecs[k * n + j];
                    recon += evecs[i * n + k] * evals[k] * evecs[j * n + k];
                }
                let eye = if i == j { 1.0 } else { 0.0 };
                assert!(
                    (ortho - eye).abs() < 1.0e-12,
                    "orthogonality error at ({i},{j})"
                );
                assert!(
                    (recon - a[i * n + j]).abs() < 1.0e-12,
                    "reconstruction error at ({i},{j})"
                );
            }
        }
    }

    #[test]
    fn eight_channel_asr_imu_rls_and_60hz_notch_improve_snr_and_preserve_alpha_phase() {
        let fs = 256.0;
        let n_ch = 8_usize;
        let cal_len = 1_536_usize; // 6 s clean calibration
        let test_len = 1_024_usize; // 4 s corrupted test stream (8 blocks of 128)
        let mut rng = TestRng::new(0xA1B2_C3D4);

        // Build clean 8-channel correlated 10 Hz alpha + independent pink-like neural background.
        let mut cal_data: Vec<Vec<f64>> = vec![vec![0.0; cal_len]; n_ch];
        for t in 0..cal_len {
            let alpha = 14.0 * libm::sin(TAU * 10.0 * (t as f64) / fs);
            let theta = 6.0 * libm::sin(TAU * 6.0 * (t as f64) / fs + 0.4);
            for (ch, row) in cal_data.iter_mut().enumerate() {
                let spatial = 0.6 + 0.08 * (ch as f64);
                row[t] = spatial * alpha + 0.5 * theta + 1.8 * rng.normal();
            }
        }

        let cfg = ArtifactPipelineConfig::default_for(fs, n_ch, 3).expect("valid 8-ch config");
        let mut pipe = ArtifactPipeline::new(cfg).expect("pipeline");
        assert_eq!(
            pipe.active_mode(),
            ArtifactCleaningMode::ChannelMicroVetoFallback
        );
        let cal_refs: Vec<&[f64]> = cal_data.iter().map(Vec::as_slice).collect();
        pipe.calibrate_asr(&cal_refs).expect("8-ch ASR calibration");
        assert_eq!(pipe.active_mode(), ArtifactCleaningMode::OnlineAsr);

        // Generate clean ground-truth EEG + 60 Hz mains hum + 3-axis correlated IMU motion + localized blink.
        let mut clean_eeg: Vec<Vec<f64>> = vec![vec![0.0; test_len]; n_ch];
        let mut dirty_eeg: Vec<Vec<f64>> = vec![vec![0.0; test_len]; n_ch];
        let mut imu: Vec<Vec<f64>> = vec![vec![0.0; test_len]; 3];
        for t in 0..test_len {
            let time_s = (t as f64) / fs;
            let alpha = 14.0 * libm::sin(TAU * 10.0 * time_s);
            let theta = 6.0 * libm::sin(TAU * 6.0 * time_s + 0.4);
            // Smooth head-sway motion on 3 IMU axes (1.8 Hz, 2.7 Hz, 0.9 Hz).
            imu[0][t] = 1.2 * libm::sin(TAU * 1.8 * time_s) + 0.3 * rng.normal();
            imu[1][t] = 0.9 * libm::cos(TAU * 2.7 * time_s) + 0.2 * rng.normal();
            imu[2][t] = 0.7 * libm::sin(TAU * 0.9 * time_s + 0.7);
            let hum60 = 25.0 * libm::sin(TAU * 60.0 * time_s);
            // Strong frontal blink burst on channels 0 & 1 during block 5 (t in 640..704).
            let blink = if (640..704).contains(&t) {
                260.0 * libm::sin(PI * ((t - 640) as f64) / 64.0)
            } else {
                0.0
            };
            for ch in 0..n_ch {
                let spatial = 0.6 + 0.08 * (ch as f64);
                let c = spatial * alpha + 0.5 * theta + 1.5 * rng.normal();
                clean_eeg[ch][t] = c;
                let motion_couple = 22.0 * imu[0][t] - 15.0 * imu[1][t] + 10.0 * imu[2][t];
                let frontal_blink = if ch < 2 { blink } else { 0.0 };
                dirty_eeg[ch][t] = c + hum60 + motion_couple + frontal_blink;
            }
        }

        let mut cleaned = dirty_eeg.clone();
        let mut total_asr_rejected = 0_usize;
        let mut detected_60 = false;
        let mut mean_cancelled_rms = 0.0_f64;
        for blk in 0..8 {
            let s = blk * 128;
            let e = s + 128;
            let mut eeg_slices: Vec<&mut [f64]> =
                cleaned.iter_mut().map(|row| &mut row[s..e]).collect();
            let imu_slices: Vec<&[f64]> = imu.iter().map(|row| &row[s..e]).collect();
            let rep = pipe
                .process_block(&mut eeg_slices, Some(&imu_slices))
                .expect("process block");
            assert_eq!(rep.mode, ArtifactCleaningMode::OnlineAsr);
            total_asr_rejected += rep.asr_rejected_components;
            if rep.active_mains_hz == Some(60.0) {
                detected_60 = true;
            }
            mean_cancelled_rms += rep.imu_cancelled_rms;
        }
        assert!(detected_60, "auto mains detector must lock onto 60 Hz hum");
        assert!(
            total_asr_rejected >= 1,
            "8-ch ASR must reject at least one frontal blink component"
        );
        assert!(
            mean_cancelled_rms / 8.0 > 10.0,
            "IMU-RLS must cancel correlated motion artefact, got {}",
            mean_cancelled_rms / 8.0
        );

        // Evaluate after RLS & notch convergence (tail 2 s, t in 512..1024, on occipital ch 6 & frontal ch 0).
        let snr_before_ch6 = snr_db(&clean_eeg[6][512..], &dirty_eeg[6][512..]);
        let snr_after_ch6 = snr_db(&clean_eeg[6][512..], &cleaned[6][512..]);
        assert!(
            snr_after_ch6 > snr_before_ch6 + 10.0,
            "expected >10 dB SNR gain on ch 6: before={snr_before_ch6:.2} dB, after={snr_after_ch6:.2} dB"
        );
        let snr_before_ch0 = snr_db(&clean_eeg[0][512..], &dirty_eeg[0][512..]);
        let snr_after_ch0 = snr_db(&clean_eeg[0][512..], &cleaned[0][512..]);
        assert!(
            snr_after_ch0 > snr_before_ch0 + 10.0,
            "expected >10 dB SNR gain on blink-hit ch 0: before={snr_before_ch0:.2} dB, after={snr_after_ch0:.2} dB"
        );

        // Clean 10 Hz alpha phase preserved within < 0.05 rad after steady-state convergence.
        let phase_err = circular_phase_error(&clean_eeg[6][512..], &cleaned[6][512..], fs, 10.0);
        assert!(
            phase_err < 0.05,
            "expected clean-band 10 Hz phase error < 0.05 rad, got {phase_err:.4} rad"
        );
    }

    #[test]
    fn four_channel_muse_montage_refuses_asr_and_falls_back_to_micro_veto_plus_imu_rls() {
        let fs = 256.0;
        let cfg = ArtifactPipelineConfig::default_for(fs, 4, 3).expect("valid 4-ch Muse config");
        let mut pipe = ArtifactPipeline::new(cfg).expect("4-ch pipeline");
        assert_eq!(
            pipe.active_mode(),
            ArtifactCleaningMode::ChannelMicroVetoFallback
        );

        // Attempting to calibrate ASR on 4 channels MUST fail closed (never run degenerate 4-ch ASR).
        let baseline = vec![vec![1.0_f64; 512]; 4];
        let base_refs: Vec<&[f64]> = baseline.iter().map(Vec::as_slice).collect();
        assert!(matches!(
            pipe.calibrate_asr(&base_refs),
            Err(ArtifactError::CalibrationRefused(_))
        ));
        assert!(!pipe.is_asr_calibrated());

        // Blink burst on channel 0 triggers per-channel micro-veto while mode stays fallback,
        // and IMU-RLS must actually improve cleaned SNR by > 10 dB on motion-corrupted channels.
        let n_len = 1024_usize;
        let mut rng = TestRng::new(0x4C4D_5553);
        let mut clean: Vec<Vec<f64>> = vec![vec![0.0; n_len]; 4];
        let mut dirty: Vec<Vec<f64>> = vec![vec![0.0; n_len]; 4];
        let mut imu: Vec<Vec<f64>> = vec![vec![0.0; n_len]; 3];
        for t in 0..n_len {
            let s = (t as f64) / fs;
            imu[0][t] = 1.2 * libm::sin(TAU * 2.0 * s) + 0.3 * rng.normal();
            imu[1][t] = 0.8 * libm::cos(TAU * 1.3 * s) + 0.2 * rng.normal();
            imu[2][t] = 0.6 * libm::sin(TAU * 2.9 * s);
            let alpha = 10.0 * libm::sin(TAU * 10.0 * s);
            for (c_row, d_row) in clean.iter_mut().zip(dirty.iter_mut()) {
                c_row[t] = alpha;
                d_row[t] = alpha + 22.0 * imu[0][t] - 14.0 * imu[1][t] + 8.0 * imu[2][t];
            }
            if (800..824).contains(&t) {
                dirty[0][t] += 320.0 * libm::sin(PI * ((t - 800) as f64) / 24.0);
            }
        }
        let mut cleaned = dirty.clone();
        let mut blink_vetoed = false;
        let mut max_cancelled_rms = 0.0_f64;
        for blk in 0..(n_len / 128) {
            let s = blk * 128;
            let e = s + 128;
            let mut eeg_slices: Vec<&mut [f64]> =
                cleaned.iter_mut().map(|r| &mut r[s..e]).collect();
            let imu_slices: Vec<&[f64]> = imu.iter().map(|r| &r[s..e]).collect();
            let rep = pipe
                .process_block(&mut eeg_slices, Some(&imu_slices))
                .expect("4-ch block");
            assert_eq!(rep.mode, ArtifactCleaningMode::ChannelMicroVetoFallback);
            assert_eq!(rep.asr_rejected_components, 0);
            max_cancelled_rms = max_cancelled_rms.max(rep.imu_cancelled_rms);
            if blk == 6 {
                assert!(
                    rep.micro_veto_channels[0],
                    "blink channel must trigger micro-veto"
                );
                assert!(rep.block_vetoed);
                assert_eq!(rep.channel_quality_flag(0), RealtimeQualityFlag::Invalid);
                blink_vetoed = true;
            }
        }
        assert!(blink_vetoed);
        assert!(max_cancelled_rms > 10.0);
        // Non-blink channel 1 must show >10 dB actual output SNR improvement and <0.05 rad
        // 10 Hz alpha phase skew from IMU-RLS alone (ASR is strictly off on 4 channels).
        let snr_before = snr_db(&clean[1][512..], &dirty[1][512..]);
        let snr_after = snr_db(&clean[1][512..], &cleaned[1][512..]);
        assert!(
            snr_after > snr_before + 10.0,
            "4-ch IMU-RLS must improve output SNR >10 dB: before={snr_before:.2}, after={snr_after:.2}"
        );
        let phase_err = circular_phase_error(&clean[1][512..], &cleaned[1][512..], fs, 10.0);
        assert!(
            phase_err < 0.05,
            "4-ch IMU-RLS 10 Hz phase error {phase_err:.4} rad >= 0.05 rad"
        );
    }

    #[test]
    fn stationary_imu_never_winds_up_rls_covariance() {
        let fs = 256.0;
        let mut cfg = ArtifactPipelineConfig::default_for(fs, 4, 3).expect("valid config");
        cfg.mains_mode = MainsLineMode::Off;
        let mut pipe = ArtifactPipeline::new(cfg).expect("pipeline");
        let mut rng = TestRng::new(0x0011_2233);

        // 1. Stillness dead-zone (NC-13): 5 s of realistic 0.002 g motionless sensor noise
        //    riding on 1 g gravity -> ||u_norm||^2 <= 5e-4 => weights stay strictly 0.0 and
        //    imu_cancelled_rms == 0.0. Removing the dead-zone causes weights to drift > 0.
        for blk in 0..10 {
            let mut clean: Vec<Vec<f64>> = (0..4)
                .map(|ch| {
                    (0..128)
                        .map(|i| {
                            let t = ((blk * 128 + i) as f64) / fs;
                            12.0 * libm::sin(TAU * 10.0 * t + 0.1 * (ch as f64))
                        })
                        .collect()
                })
                .collect();
            let imu: Vec<Vec<f64>> = (0..3)
                .map(|ax| {
                    let g = if ax == 2 { 1.0 } else { 0.0 };
                    (0..128).map(|_| g + 0.0015 * rng.normal()).collect()
                })
                .collect();
            let mut slices: Vec<&mut [f64]> = clean.iter_mut().map(Vec::as_mut_slice).collect();
            let imu_refs: Vec<&[f64]> = imu.iter().map(Vec::as_slice).collect();
            let rep = pipe
                .process_block(&mut slices, Some(&imu_refs))
                .expect("stillness block");
            assert!(!rep.block_vetoed);
            assert_eq!(
                rep.imu_cancelled_rms, 0.0,
                "motionless sensor noise inside stillness dead-zone must freeze RLS weights"
            );
        }

        // 2. Constant-trace ceiling (NC-7): excite ONLY axis 0 while axes 1 & 2 remain idle
        //    for 10 s (2560 samples, 0.998^-2560 ~= 168x unguarded windup!). The Lozano-Leal
        //    constant-trace ceiling must keep trace(P) <= d / DEFAULT_RLS_DELTA = 0.12.
        let max_trace = (3 * cfg.imu_taps) as f64 / DEFAULT_RLS_DELTA;
        for blk in 0..20 {
            let mut eeg: Vec<Vec<f64>> = (0..4)
                .map(|_| {
                    (0..128)
                        .map(|i| {
                            let t = ((blk * 128 + i) as f64) / fs;
                            10.0 * libm::sin(TAU * 10.0 * t)
                        })
                        .collect()
                })
                .collect();
            let mut imu = vec![vec![0.0_f64; 128]; 3];
            let (imu_x, imu_rest) = imu.split_at_mut(1);
            for (i, (x_slot, z_slot)) in imu_x[0].iter_mut().zip(imu_rest[1].iter_mut()).enumerate()
            {
                let t = ((blk * 128 + i) as f64) / fs;
                *x_slot = 0.5 * libm::sin(TAU * 2.0 * t);
                *z_slot = 1.0; // static gravity on unexcited z-axis
            }
            let mut slices: Vec<&mut [f64]> = eeg.iter_mut().map(Vec::as_mut_slice).collect();
            let imu_refs: Vec<&[f64]> = imu.iter().map(Vec::as_slice).collect();
            let rep = pipe
                .process_block(&mut slices, Some(&imu_refs))
                .expect("single-axis block");
            assert!(rep.imu_cancelled_rms.is_finite());
        }
        let trace = pipe.imu_rls_trace();
        assert!(
            trace <= max_trace + 1.0e-6,
            "constant-trace ceiling violated: trace(P) = {trace:.4} > max_trace = {max_trace:.4}"
        );
    }

    #[test]
    fn imu_canceller_ignores_gravity_eeg_dc_offset_and_20deg_head_tilt_in_g_and_mps2() {
        // Witness B1/W4: static gravity + 0.003 g noise + 800 uV EEG electrode offset +
        // 20-degree head tilt over 1 s at t = 20 s with NO motion artefact in the EEG.
        let fs = 256.0;
        let n = 30 * 256;
        for &g in &[1.0_f64, 9.80665_f64] {
            for &offset_uv in &[0.0_f64, 800.0_f64] {
                let mut rng = TestRng::new(0x7777_0001);
                let mut imu = vec![vec![0.0_f64; n]; 3];
                let [imu_x, imu_y, imu_z] = &mut imu[..] else {
                    unreachable!();
                };
                for (t, ((sx, sy), sz)) in imu_x
                    .iter_mut()
                    .zip(imu_y.iter_mut())
                    .zip(imu_z.iter_mut())
                    .enumerate()
                {
                    let s = (t as f64) / fs;
                    let frac = ((s - 20.0) / 1.0).clamp(0.0, 1.0);
                    let tilt = frac * (20.0 * PI / 180.0);
                    let (sin_t, cos_t) = libm::sincos(tilt);
                    *sx = g * sin_t + 0.003 * g * rng.normal();
                    *sy = 0.003 * g * rng.normal();
                    *sz = g * cos_t + 0.003 * g * rng.normal();
                }
                let mut base = vec![vec![0.0_f64; n]; 4];
                for t in 0..n {
                    let s = (t as f64) / fs;
                    let sig = 4.0 * libm::sin(TAU * 10.0 * s) + 2.0 * libm::sin(TAU * 6.0 * s);
                    for (ch, row) in base.iter_mut().enumerate() {
                        row[t] = sig + 1.0 * rng.normal() + 0.2 * (ch as f64);
                    }
                }
                let mut eeg: Vec<Vec<f64>> = base
                    .iter()
                    .map(|row| row.iter().map(|&v| v + offset_uv).collect())
                    .collect();

                let mut cfg = ArtifactPipelineConfig::default_for(fs, 4, 3).expect("cfg");
                cfg.mains_mode = MainsLineMode::Off;
                let mut pipe = ArtifactPipeline::new(cfg).expect("pipe");
                let mut max_pre_cancelled = 0.0_f64;
                let mut max_post_err = 0.0_f64;
                for blk in 0..(n / 128) {
                    let s = blk * 128;
                    let e = s + 128;
                    let mut eeg_slices: Vec<&mut [f64]> =
                        eeg.iter_mut().map(|r| &mut r[s..e]).collect();
                    let imu_slices: Vec<&[f64]> = imu.iter().map(|r| &r[s..e]).collect();
                    let rep = pipe
                        .process_block(&mut eeg_slices, Some(&imu_slices))
                        .expect("tilt block");
                    if (34..40).contains(&blk) {
                        max_pre_cancelled = max_pre_cancelled.max(rep.imu_cancelled_rms);
                    }
                    if (40..46).contains(&blk) {
                        for t in s..e {
                            let err = (eeg[0][t] - base[0][t]).abs();
                            max_post_err = max_post_err.max(err);
                        }
                    }
                }
                assert!(
                    max_pre_cancelled < 0.05,
                    "g={g} offset={offset_uv}: motionless gravity must not inject artefact (got {max_pre_cancelled:.4} uV RMS)"
                );
                assert!(
                    max_post_err < 4.5,
                    "g={g} offset={offset_uv}: 20-deg tilt injected excessive error ({max_post_err:.2} uV)"
                );
            }
        }
    }

    #[test]
    fn auto_mains_locks_both_50hz_and_60hz_on_25_sample_packets() {
        // Witness B2/W3: live LSL packets deliver ~25 samples at 256 Hz; both 50 Hz and 60 Hz
        // must lock via the >= 0.5 s ring accumulator and suppress hum to < 0.5 uV.
        let fs = 256.0;
        let block = 25_usize;
        let total_blocks = 200_usize; // ~19.5 s
        let n = block * total_blocks;
        for &line_hz in &[50.0_f64, 60.0_f64] {
            let cfg = ArtifactPipelineConfig::default_for(fs, 4, 0).expect("cfg");
            let mut pipe = ArtifactPipeline::new(cfg).expect("pipe");
            let mut clean = vec![vec![0.0_f64; n]; 4];
            let mut dirty = vec![vec![0.0_f64; n]; 4];
            for t in 0..n {
                let s = (t as f64) / fs;
                let alpha = 10.0 * libm::sin(TAU * 10.0 * s);
                let hum = 25.0 * libm::sin(TAU * line_hz * s);
                for ch in 0..4 {
                    clean[ch][t] = alpha;
                    dirty[ch][t] = alpha + hum;
                }
            }
            let mut out = dirty.clone();
            for blk in 0..total_blocks {
                let s = blk * block;
                let e = s + block;
                let mut slices: Vec<&mut [f64]> = out.iter_mut().map(|r| &mut r[s..e]).collect();
                pipe.process_block(&mut slices, None)
                    .expect("25-sample block");
            }
            assert_eq!(
                pipe.active_mains_hz(),
                Some(line_hz),
                "auto mains failed to lock {line_hz} Hz on 25-sample packets"
            );
            let tail_hum_pow = goertzel_power(&out[0][n - 1024..], fs, line_hz);
            let tail_hum_amp = 2.0 * libm::sqrt(tail_hum_pow);
            assert!(
                tail_hum_amp < 0.5,
                "{line_hz} Hz hum residual on 25-sample packets too high: {tail_hum_amp:.3} uV"
            );
        }
    }

    #[test]
    fn asr_safeguards_crossfade_calibration_screening_and_mad_floor_are_active() {
        let fs = 256.0;
        let n_ch = 8_usize;

        // 1. Calibration screening (NC-12): a baseline where > 50% of windows carry 400 uV blinks
        //    must be refused with CalibrationRefused.
        let mut rng = TestRng::new(0x1357_2468);
        let mut poisoned: Vec<Vec<f64>> = (0..n_ch)
            .map(|_| (0..1536).map(|_| 4.0 * rng.normal()).collect())
            .collect();
        for (t, sample) in poisoned[0].iter_mut().enumerate().take(1100) {
            if t % 64 == 0 {
                *sample += 400.0;
            }
        }
        let pois_refs: Vec<&[f64]> = poisoned.iter().map(Vec::as_slice).collect();
        let mut cfg = ArtifactPipelineConfig::default_for(fs, n_ch, 0).expect("cfg");
        cfg.mains_mode = MainsLineMode::Off;
        let mut pipe_pois = ArtifactPipeline::new(cfg).expect("pipe");
        assert!(
            matches!(
                pipe_pois.calibrate_asr(&pois_refs),
                Err(ArtifactError::CalibrationRefused(_))
            ),
            "blink-poisoned baseline must be refused by calibration window screening"
        );

        // 2. Stationary baseline 5% MAD floor (NC-14): exact periodic 10 Hz sine has zero window
        //    MAD across 0.5 s windows (exact 5 cycles per window). Without the 5% median floor,
        //    robust_sd falls to 1e-6 and even a 1.05x fluctuation is falsely rejected!
        let mut stat_cal = vec![vec![0.0_f64; 1024]; n_ch];
        for t in 0..1024 {
            let s = (t as f64) / fs;
            for (ch, row) in stat_cal.iter_mut().enumerate() {
                let f = 10.0 + 2.0 * (ch as f64); // integer cycles per 0.5 s => zero MAD!
                row[t] = 10.0 * libm::sin(TAU * f * s);
            }
        }
        let stat_refs: Vec<&[f64]> = stat_cal.iter().map(Vec::as_slice).collect();
        let mut pipe_stat = ArtifactPipeline::new(cfg).expect("pipe_stat");
        pipe_stat.calibrate_asr(&stat_refs).expect("stationary cal");
        assert!(
            pipe_stat.asr_calibration_mad_floor_hit(),
            "stationary zero-MAD baseline must report asr_calibration_mad_floor_hit() == true"
        );
        // 1.15x amplitude fluctuation stays below med + 20 * 0.05 * med = 2.0 * med -> 0 rejections!
        let mut test_115: Vec<Vec<f64>> = stat_cal
            .iter()
            .map(|r| r[..128].iter().map(|&v| v * 1.15).collect())
            .collect();
        let mut t115_slices: Vec<&mut [f64]> = test_115.iter_mut().map(Vec::as_mut_slice).collect();
        let rep115 = pipe_stat
            .process_block(&mut t115_slices, None)
            .expect("1.15x block");
        assert_eq!(
            rep115.asr_rejected_components, 0,
            "5% median MAD floor must prevent rejecting a 1.15x amplitude change on stationary baseline"
        );

        // 3. ASR boundary cosine crossfade (NC-11): on the first block where a component jumps
        //    into rejection from R_prev = I, sample 0 uses blend = 0.5*(1 - cos(pi/8)) ~= 0.038
        //    (preserving ~96% of input continuity at sample 0) while sample 16 uses full R_curr!
        let mut burst: Vec<Vec<f64>> = stat_cal.iter().map(|r| r[..128].to_vec()).collect();
        for sample in &mut burst[0] {
            *sample += 120.0;
        }
        let raw_t0 = burst[0][0];
        let raw_t16 = burst[0][16];
        let mut b_slices: Vec<&mut [f64]> = burst.iter_mut().map(Vec::as_mut_slice).collect();
        let rep_b = pipe_stat
            .process_block(&mut b_slices, None)
            .expect("burst block");
        assert!(rep_b.asr_rejected_components >= 1);
        let atten_t0 = (raw_t0 - burst[0][0]).abs();
        let atten_t16 = (raw_t16 - burst[0][16]).abs();
        assert!(
            atten_t16 > 5.0 * atten_t0.max(1.0e-6),
            "cosine boundary crossfade must ramp smoothly from R_prev at t=0 (atten_t0={atten_t0:.2}) to R_curr by t=16 (atten_t16={atten_t16:.2})"
        );
    }

    #[test]
    fn auto_mains_locks_onto_50hz_european_hum_and_suppresses_harmonics() {
        let fs = 256.0;
        let cfg = ArtifactPipelineConfig::default_for(fs, 4, 0).expect("valid config");
        let mut pipe = ArtifactPipeline::new(cfg).expect("pipeline");
        let mut clean = vec![vec![0.0_f64; 1024]; 4];
        let mut dirty = vec![vec![0.0_f64; 1024]; 4];
        for t in 0..1024 {
            let s = (t as f64) / fs;
            let alpha = 12.0 * libm::sin(TAU * 10.0 * s);
            let hum = 30.0 * libm::sin(TAU * 50.0 * s) + 12.0 * libm::sin(TAU * 100.0 * s);
            for ch in 0..4 {
                clean[ch][t] = alpha;
                dirty[ch][t] = alpha + hum;
            }
        }
        let mut cleaned = dirty.clone();
        for blk in 0..8 {
            let s = blk * 128;
            let e = s + 128;
            let mut slices: Vec<&mut [f64]> = cleaned.iter_mut().map(|r| &mut r[s..e]).collect();
            let rep = pipe.process_block(&mut slices, None).expect("50 Hz block");
            assert_eq!(rep.active_mains_hz, Some(50.0));
        }
        assert_eq!(pipe.active_mains_hz(), Some(50.0));
        let snr_before = snr_db(&clean[0][512..], &dirty[0][512..]);
        let snr_after = snr_db(&clean[0][512..], &cleaned[0][512..]);
        assert!(
            snr_after > snr_before + 20.0,
            "expected >20 dB 50+100 Hz notch suppression: before={snr_before:.2}, after={snr_after:.2}"
        );
        let phase_err = circular_phase_error(&clean[0][512..], &cleaned[0][512..], fs, 10.0);
        assert!(
            phase_err < 0.02,
            "expected < 0.02 rad 10 Hz phase error, got {phase_err:.4}"
        );
    }

    #[test]
    fn imu_nlms_mode_cancels_correlated_motion_and_preserves_eeg() {
        let fs = 256.0;
        let mut cfg = ArtifactPipelineConfig::default_for(fs, 4, 3).expect("valid config");
        cfg.imu_mode = ImuCancellerMode::Nlms;
        cfg.mains_mode = MainsLineMode::Off;
        let mut pipe = ArtifactPipeline::new(cfg).expect("nlms pipeline");
        let mut rng = TestRng::new(0x55AA_1234);

        let n = 1536;
        let mut clean = vec![vec![0.0_f64; n]; 4];
        let mut dirty = vec![vec![0.0_f64; n]; 4];
        let mut imu = vec![vec![0.0_f64; n]; 3];
        for t in 0..n {
            let s = (t as f64) / fs;
            imu[0][t] = 1.1 * libm::sin(TAU * 1.5 * s) + 0.4 * rng.normal();
            imu[1][t] = 0.8 * libm::cos(TAU * 2.3 * s) + 0.3 * rng.normal();
            imu[2][t] = 0.6 * libm::sin(TAU * 3.1 * s) + 0.3 * rng.normal();
            let alpha = 10.0 * libm::sin(TAU * 10.0 * s);
            let motion = 24.0 * imu[0][t] - 16.0 * imu[1][t] + 12.0 * imu[2][t];
            for ch in 0..4 {
                clean[ch][t] = alpha;
                dirty[ch][t] = alpha + motion;
            }
        }
        let mut cleaned = dirty.clone();
        for blk in 0..(n / 128) {
            let s = blk * 128;
            let e = s + 128;
            let mut eeg_slices: Vec<&mut [f64]> =
                cleaned.iter_mut().map(|r| &mut r[s..e]).collect();
            let imu_slices: Vec<&[f64]> = imu.iter().map(|r| &r[s..e]).collect();
            pipe.process_block(&mut eeg_slices, Some(&imu_slices))
                .expect("nlms block");
        }
        let snr_before = snr_db(&clean[0][1024..], &dirty[0][1024..]);
        let snr_after = snr_db(&clean[0][1024..], &cleaned[0][1024..]);
        assert!(
            snr_after > snr_before + 10.0,
            "expected >10 dB NLMS SNR gain: before={snr_before:.2}, after={snr_after:.2}"
        );
    }

    #[test]
    fn emg_high_frequency_burst_triggers_micro_veto_and_invalid_quality_flag() {
        let fs = 256.0;
        let mut cfg = ArtifactPipelineConfig::default_for(fs, 4, 0).expect("valid config");
        cfg.mains_mode = MainsLineMode::Off;
        let mut pipe = ArtifactPipeline::new(cfg).expect("pipeline");

        let mut eeg = vec![vec![0.0_f64; 256]; 4];
        for t in 0..256 {
            let s = (t as f64) / fs;
            let alpha = 8.0 * libm::sin(TAU * 10.0 * s);
            for (ch, row) in eeg.iter_mut().enumerate() {
                row[t] = alpha;
                if ch == 2 {
                    // Moderate-amplitude jaw-clench EMG burst (36 + 40 Hz, < 150 uV ptp)
                    // must still be caught by the EMG/EEG power-ratio micro-veto.
                    row[t] += 18.0 * libm::sin(TAU * 36.0 * s) + 18.0 * libm::sin(TAU * 40.0 * s);
                }
            }
        }
        let mut slices: Vec<&mut [f64]> = eeg.iter_mut().map(Vec::as_mut_slice).collect();
        let rep = pipe.process_block(&mut slices, None).expect("emg block");
        assert!(!rep.micro_veto_channels[0]);
        assert!(rep.micro_veto_channels[2], "EMG channel must be vetoed");
        assert!(rep.channel_emg_ratio[2] > cfg.emg_ratio_threshold);
        assert!(rep.block_vetoed);
        assert_eq!(rep.channel_quality_flag(2), RealtimeQualityFlag::Invalid);
    }

    #[test]
    fn rejects_invalid_configs_shapes_and_non_finite_samples() {
        assert!(matches!(
            ArtifactPipelineConfig::default_for(50.0, 8, 3),
            Err(ArtifactError::InvalidSampleRate(_))
        ));
        assert!(matches!(
            ArtifactPipelineConfig::default_for(256.0, 0, 3),
            Err(ArtifactError::InvalidChannelCount(0))
        ));
        assert!(matches!(
            ArtifactPipelineConfig::default_for(256.0, 33, 0),
            Err(ArtifactError::InvalidChannelCount(33))
        ));
        assert!(matches!(
            ArtifactPipelineConfig::default_for(256.0, 4, 7),
            Err(ArtifactError::InvalidImuConfig { .. })
        ));
        let mut bad = ArtifactPipelineConfig::default_for(256.0, 4, 3).expect("valid");
        bad.rls_forgetting = 0.5;
        assert!(matches!(
            bad.validate(),
            Err(ArtifactError::InvalidParameter { .. })
        ));

        let cfg = ArtifactPipelineConfig::default_for(256.0, 4, 3).expect("valid");
        let mut pipe = ArtifactPipeline::new(cfg).expect("pipe");
        let mut eeg = vec![vec![0.0_f64; 64]; 4];
        eeg[1][5] = f64::NAN;
        let mut slices: Vec<&mut [f64]> = eeg.iter_mut().map(Vec::as_mut_slice).collect();
        assert!(matches!(
            pipe.process_block(&mut slices, None),
            Err(ArtifactError::NonFiniteInput)
        ));
        // Wrong scratch capacity refused cleanly.
        eeg[1][5] = 0.0;
        let mut bad_scratch = ArtifactBlockScratch::new(2);
        let mut slices2: Vec<&mut [f64]> = eeg.iter_mut().map(Vec::as_mut_slice).collect();
        assert!(matches!(
            pipe.process_block_into(&mut slices2, None, &mut bad_scratch),
            Err(ArtifactError::ShapeMismatch { .. })
        ));
    }

    #[test]
    fn reset_runtime_clears_filter_and_mains_lock_while_retaining_asr_calibration() {
        let fs = 256.0;
        let n_ch = 8;
        let mut rng = TestRng::new(0xBEEF_CAFE);
        let cal: Vec<Vec<f64>> = (0..n_ch)
            .map(|_| (0..1024).map(|_| 5.0 * rng.normal()).collect())
            .collect();
        let cal_refs: Vec<&[f64]> = cal.iter().map(Vec::as_slice).collect();
        let cfg = ArtifactPipelineConfig::default_for(fs, n_ch, 0).expect("valid");
        let mut pipe = ArtifactPipeline::new(cfg).expect("pipe");
        pipe.calibrate_asr(&cal_refs).expect("cal");
        assert!(pipe.is_asr_calibrated());

        let mut hum: Vec<Vec<f64>> = (0..n_ch)
            .map(|_| {
                (0..128)
                    .map(|t| 20.0 * libm::sin(TAU * 60.0 * (t as f64) / fs))
                    .collect()
            })
            .collect();
        let mut slices: Vec<&mut [f64]> = hum.iter_mut().map(Vec::as_mut_slice).collect();
        let rep = pipe.process_block(&mut slices, None).expect("60 Hz lock");
        assert_eq!(rep.active_mains_hz, Some(60.0));

        pipe.reset_runtime();
        assert!(
            pipe.is_asr_calibrated(),
            "calibration must survive runtime reset"
        );
        assert_eq!(
            pipe.active_mains_hz(),
            None,
            "auto mains lock resets cleanly"
        );
    }

    #[test]
    fn imu_canceller_achieves_10db_on_realistic_gentle_head_nods_in_both_units() {
        // Witness W4b (v3 B1): realistic 0.02 g, 0.05 g, and 0.20 g 1.5 Hz head nods on top of
        // gravity + 800 uV EEG offset with perfectly IMU-correlated motion artefact must achieve
        // >= 10 dB artefact reduction within 5 seconds in BOTH g and m/s^2.
        let fs = 256.0;
        let total_s = 15_usize;
        let n = total_s * 256;
        for nod_g in [0.02_f64, 0.05, 0.20] {
            for gravity in [1.0_f64, 9.80665] {
                let mut rng = TestRng::new(0x5A17_0001);
                let mut cfg = ArtifactPipelineConfig::default_for(fs, 4, 3).expect("valid");
                cfg.mains_mode = MainsLineMode::Off;
                let mut pipe = ArtifactPipeline::new(cfg).expect("pipe");

                let coupling_uv_per_g = 15.0 / nod_g; // 10.61 uV RMS artefact at every nod level
                let mut err_sq_5_10 = 0.0_f64;
                let mut art_sq_5_10 = 0.0_f64;
                let mut cnt_5_10 = 0_usize;

                let blk_len = 128_usize;
                for blk in 0..(n / blk_len) {
                    let mut clean = vec![vec![0.0_f64; blk_len]; 4];
                    let mut eeg = vec![vec![0.0_f64; blk_len]; 4];
                    let mut imu = vec![vec![0.0_f64; blk_len]; 3];
                    let mut art_blk = vec![0.0_f64; blk_len];
                    for i in 0..blk_len {
                        let idx = blk * blk_len + i;
                        let t = (idx as f64) / fs;
                        let nod_x = if t >= 5.0 {
                            nod_g * libm::sin(TAU * 1.5 * (t - 5.0))
                        } else {
                            0.0
                        };
                        let nod_z = if t >= 5.0 {
                            0.2 * nod_g * libm::cos(TAU * 1.5 * (t - 5.0))
                        } else {
                            0.0
                        };
                        imu[0][i] = gravity * (nod_x + 0.003 * rng.normal());
                        imu[1][i] = gravity * (0.003 * rng.normal());
                        imu[2][i] = gravity * (1.0 + nod_z + 0.003 * rng.normal());
                        let art = coupling_uv_per_g * nod_x;
                        art_blk[i] = art;
                        for ch in 0..4 {
                            let brain =
                                4.0 * libm::sin(TAU * (10.0 + ch as f64) * t) + rng.normal();
                            clean[ch][i] = brain;
                            eeg[ch][i] = 800.0 + brain + art;
                        }
                    }
                    let mut slices: Vec<&mut [f64]> =
                        eeg.iter_mut().map(Vec::as_mut_slice).collect();
                    let imu_refs: Vec<&[f64]> = imu.iter().map(Vec::as_slice).collect();
                    pipe.process_block(&mut slices, Some(&imu_refs))
                        .expect("nod block");
                    // Measure over 8..15 s (3..10 s after motion onset).
                    if blk * blk_len >= 8 * 256 {
                        for i in 0..blk_len {
                            let res = eeg[0][i] - clean[0][i];
                            err_sq_5_10 += res * res;
                            art_sq_5_10 += art_blk[i] * art_blk[i];
                            cnt_5_10 += 1;
                        }
                    }
                }
                let res_rms = libm::sqrt(err_sq_5_10 / (cnt_5_10 as f64));
                let art_rms = libm::sqrt(art_sq_5_10 / (cnt_5_10 as f64));
                let reduction_db = 20.0 * libm::log10(art_rms / res_rms.max(1e-9));
                assert!(
                    reduction_db >= 10.0,
                    "nod={nod_g}g gravity={gravity}: residual={res_rms:.2} uV vs art={art_rms:.2} uV ({reduction_db:.2} dB < 10 dB)"
                );
            }
        }
    }

    #[test]
    fn auto_mains_detector_stays_unlocked_without_prominent_line_hum() {
        // Kills NC-9 (prominence threshold ratio > 4.0 relaxed to > 0.0):
        // clean EEG with broadband noise and zero or genuinely sub-threshold (< 6 dB
        // narrowband prominence) 60 Hz power must never lock at either 25- or 128-sample packets.
        let fs = 256.0;
        for blk_len in [25_usize, 128_usize] {
            for hum_uv in [0.0_f64, 0.25_f64] {
                let mut rng = TestRng::new(0xC1EA_0009);
                let cfg = ArtifactPipelineConfig::default_for(fs, 4, 0).expect("valid");
                let mut pipe = ArtifactPipeline::new(cfg).expect("pipe");
                let n_blocks = (fs as usize * 3).div_ceil(blk_len);
                for blk in 0..n_blocks {
                    let mut eeg: Vec<Vec<f64>> = (0..4)
                        .map(|ch| {
                            (0..blk_len)
                                .map(|i| {
                                    let t = ((blk * blk_len + i) as f64) / fs;
                                    10.0 * libm::sin(TAU * (10.0 + ch as f64) * t)
                                        + 6.0 * rng.normal()
                                        + hum_uv * libm::sin(TAU * 60.0 * t)
                                })
                                .collect()
                        })
                        .collect();
                    let mut slices: Vec<&mut [f64]> =
                        eeg.iter_mut().map(Vec::as_mut_slice).collect();
                    pipe.process_block(&mut slices, None).expect("clean block");
                    assert_eq!(
                        pipe.active_mains_hz(),
                        None,
                        "sub-threshold hum ({hum_uv} uV) at blk_len={blk_len} must not falsely lock mains detector"
                    );
                }
            }
        }
    }

    #[test]
    fn imu_canceller_head_reorientations_without_artefact_stay_bounded_at_realistic_eeg() {
        // Closes B2: realistic scalp-like EEG (>= 10 uV RMS) with NO motion artefact under
        // 20/45/90 deg ramps (0.3-1.0 s) and 20/90 deg steps (in both g and m/s^2, with and
        // without 800 uV electrode offset). Over the 2 s window after onset (10-12 s),
        // injected RMS must stay <= pre-change floor + 0.5 * eeg_rms and peak <= 3.0 * eeg_rms,
        // and settled output (12-20 s) must match the clean DC-blocked EEG floor.
        let fs = 256.0;
        let total = 20 * 256;
        let blk = 128;
        let n_ch = 4;

        // Deterministic pink-like broadband EEG >= 10 uV RMS (no motion artefact).
        let mut rng = TestRng::new(0xB204_2026);
        let mut base_eeg = vec![vec![0.0_f64; total]; n_ch];
        for (ch, row) in base_eeg.iter_mut().enumerate().take(n_ch) {
            let mut slow = 0.0_f64;
            let mut mid = 0.0_f64;
            for (t, slot) in row.iter_mut().enumerate().take(total) {
                let ts = (t as f64) / fs;
                slow = 0.992 * slow + 0.95 * rng.normal();
                mid = 0.92 * mid + 3.2 * rng.normal();
                *slot = slow
                    + mid
                    + 9.0 * libm::sin(TAU * (9.5 + 0.4 * ch as f64) * ts + ch as f64)
                    + 5.5 * libm::sin(TAU * 1.4 * ts + 0.3 * ch as f64);
            }
        }
        let mut eeg_sq = 0.0_f64;
        for row in &base_eeg {
            for &v in row {
                eeg_sq += v * v;
            }
        }
        let eeg_rms = libm::sqrt(eeg_sq / ((n_ch * total) as f64));
        assert!(
            eeg_rms >= 10.0,
            "fixture EEG RMS must be >= 10 uV, got {eeg_rms:.2}"
        );

        // No-IMU reference output for exact diff measurement.
        let mut ref_out = base_eeg.clone();
        let mut ref_cfg = ArtifactPipelineConfig::default_for(fs, n_ch, 0).expect("valid");
        ref_cfg.mains_mode = MainsLineMode::Off;
        let mut ref_pipe = ArtifactPipeline::new(ref_cfg).expect("ref pipe");
        for start in (0..total).step_by(blk) {
            let mut slices: Vec<&mut [f64]> = ref_out
                .iter_mut()
                .map(|r| &mut r[start..start + blk])
                .collect();
            ref_pipe
                .process_block(&mut slices, None)
                .expect("ref block");
        }

        let scenarios: [(&str, f64, f64, f64, f64); 7] = [
            ("ramp20_0.5s", 20.0, 0.5, 1.0, 0.0),
            ("step20", 20.0, 0.0, 1.0, 0.0),
            ("ramp45_0.5s", 45.0, 0.5, 1.0, 0.0),
            ("ramp90_1.0s", 90.0, 1.0, 1.0, 0.0),
            ("ramp90_0.3s", 90.0, 0.3, 1.0, 0.0),
            ("step90_g_off800", 90.0, 0.0, 1.0, 800.0),
            ("step90_mps2_off800", 90.0, 0.0, 9.80665, 800.0),
        ];

        for (label, deg, ramp_s, g_unit, eeg_offset) in scenarios {
            let mut noise_rng = TestRng::new(0xB211_0001);
            let mut imu0 = vec![0.0_f64; total];
            let mut imu1 = vec![0.0_f64; total];
            let mut imu2 = vec![0.0_f64; total];
            let max_rad = deg * PI / 180.0;
            for t in 0..total {
                let ts = (t as f64) / fs;
                let frac = if ts < 10.0 {
                    0.0
                } else if ramp_s <= 0.0 {
                    1.0
                } else {
                    ((ts - 10.0) / ramp_s).clamp(0.0, 1.0)
                };
                let theta = max_rad * frac;
                imu0[t] = g_unit * (libm::sin(theta) + 0.003 * noise_rng.normal());
                imu1[t] = g_unit * (0.003 * noise_rng.normal());
                imu2[t] = g_unit * (libm::cos(theta) + 0.003 * noise_rng.normal());
            }
            let imu = [imu0, imu1, imu2];

            let mut cleaned: Vec<Vec<f64>> = base_eeg
                .iter()
                .map(|row| row.iter().map(|&v| v + eeg_offset).collect())
                .collect();
            let mut cfg = ArtifactPipelineConfig::default_for(fs, n_ch, 3).expect("valid");
            cfg.mains_mode = MainsLineMode::Off;
            let mut pipe = ArtifactPipeline::new(cfg).expect("pipe");

            for start in (0..total).step_by(blk) {
                let mut eeg_slices: Vec<&mut [f64]> = cleaned
                    .iter_mut()
                    .map(|r| &mut r[start..start + blk])
                    .collect();
                let imu_slices: Vec<&[f64]> = imu.iter().map(|r| &r[start..start + blk]).collect();
                pipe.process_block(&mut eeg_slices, Some(&imu_slices))
                    .expect("block");
            }

            let window_metrics = |s_sec: usize, e_sec: usize| -> (f64, f64) {
                let s0 = s_sec * 256;
                let s1 = e_sec * 256;
                let mut sq = 0.0_f64;
                let mut pk = 0.0_f64;
                let mut cnt = 0_usize;
                for ch in 0..n_ch {
                    for t in s0..s1 {
                        let d = (cleaned[ch][t] - ref_out[ch][t]).abs();
                        sq += d * d;
                        if d > pk {
                            pk = d;
                        }
                        cnt += 1;
                    }
                }
                (libm::sqrt(sq / (cnt as f64)), pk)
            };

            let (pre_rms, _pre_pk) = window_metrics(8, 10);
            let (post_rms, post_pk) = window_metrics(10, 12);
            let (settled_rms, _settled_pk) = window_metrics(13, 20);

            assert!(
                post_rms <= pre_rms + 0.5 * eeg_rms,
                "{label}: 10-12 s RMS {post_rms:.2} uV exceeded floor {pre_rms:.2} + 0.5*{eeg_rms:.2}"
            );
            assert!(
                post_pk <= 3.0 * eeg_rms,
                "{label}: 10-12 s peak {post_pk:.2} uV exceeded 3.0 * {eeg_rms:.2}"
            );
            assert!(
                settled_rms <= pre_rms + 0.5 * eeg_rms,
                "{label}: settled 13-20 s RMS {settled_rms:.2} uV stayed elevated above floor {pre_rms:.2}"
            );
        }
    }

    #[test]
    fn imu_canceller_gates_output_to_zero_after_motion_stops() {
        // Closes n1 (W4d): after a 0.2 g head nod ends at t = 15 s, once AC variance drops
        // into the stillness dead-zone the canceller must gate y_hat = 0 so frozen weights
        // inject strictly zero accelerometer sensor noise into clean EEG.
        let fs = 256.0;
        let total = 25 * 256;
        let blk = 128;
        let n_ch = 4;
        let mut rng = TestRng::new(0x0D14_2026);
        let mut eeg = vec![vec![0.0_f64; total]; n_ch];
        let mut imu = vec![vec![0.0_f64; total]; 3];
        for t in 0..total {
            let ts = (t as f64) / fs;
            let nod = if ts > 3.0 && ts < 15.0 {
                0.2 * libm::sin(TAU * 1.5 * ts)
            } else {
                0.0
            };
            imu[0][t] = nod + 0.003 * rng.normal();
            imu[1][t] = 0.003 * rng.normal();
            imu[2][t] = 1.0 + 0.2 * nod + 0.003 * rng.normal();
            for (ch, row) in eeg.iter_mut().enumerate().take(n_ch) {
                row[t] = 10.0 * libm::sin(TAU * 10.0 * ts + ch as f64) + 300.0 * nod;
            }
        }
        let mut cfg = ArtifactPipelineConfig::default_for(fs, n_ch, 3).expect("valid");
        cfg.mains_mode = MainsLineMode::Off;
        let mut pipe = ArtifactPipeline::new(cfg).expect("pipe");
        let mut active_cancelled = 0.0_f64;
        let mut post_still_max = 0.0_f64;
        for start in (0..total).step_by(blk) {
            let mut eeg_slices: Vec<&mut [f64]> =
                eeg.iter_mut().map(|r| &mut r[start..start + blk]).collect();
            let imu_slices: Vec<&[f64]> = imu.iter().map(|r| &r[start..start + blk]).collect();
            let rep = pipe
                .process_block(&mut eeg_slices, Some(&imu_slices))
                .expect("block");
            if (10 * 256..15 * 256).contains(&start) {
                active_cancelled = active_cancelled.max(rep.imu_cancelled_rms);
            }
            if start >= 18 * 256 {
                post_still_max = post_still_max.max(rep.imu_cancelled_rms);
            }
        }
        assert!(
            active_cancelled > 25.0,
            "canceller must actively cancel 0.2 g motion, got {active_cancelled:.2}"
        );
        assert_eq!(
            post_still_max, 0.0,
            "stillness dead-zone must gate y_hat = 0 after motion stops, got {post_still_max}"
        );
    }

    #[test]
    fn imu_canceller_cancels_slow_large_motion_across_0_3_to_0_8_hz() {
        // Verify slow large head nods / rocking (0.3-0.8 Hz, 0.20-0.50 g, 300 uV/g artefact)
        // achieve >= 19 dB cancellation over 20-30 s with no posture-hold stand-down.
        let sr = 256.0;
        let block = 128_usize;
        let total_blocks = 60_usize; // 30 s
        let cases = [
            (0.20_f64, 0.3_f64),
            (0.20_f64, 0.5_f64),
            (0.50_f64, 0.3_f64),
            (0.50_f64, 0.5_f64),
            (0.50_f64, 0.8_f64),
        ];
        for (amp_g, freq_hz) in cases {
            let mut cfg = ArtifactPipelineConfig::default_for(sr, 4, 3).expect("valid");
            cfg.mains_mode = MainsLineMode::Off;
            let mut pipe = ArtifactPipeline::new(cfg).expect("valid pipeline");
            let mut rng = TestRng::new(0x510B_2026);
            let mut art_sq = 0.0_f64;
            let mut res_sq = 0.0_f64;
            let mut count = 0_usize;
            for b in 0..total_blocks {
                let mut eeg = vec![vec![0.0_f64; block]; 4];
                let mut clean_ch0 = vec![0.0_f64; block];
                let mut art_ch0 = vec![0.0_f64; block];
                let mut imu = vec![vec![0.0_f64; block]; 3];
                for i in 0..block {
                    let t = (b * block + i) as f64 / sr;
                    let nod = amp_g * libm::sin(TAU * freq_hz * t);
                    let art = 300.0 * nod;
                    imu[0][i] = nod + 0.003 * rng.normal();
                    imu[1][i] = 0.003 * rng.normal();
                    imu[2][i] = 1.0 + 0.2 * nod + 0.003 * rng.normal();
                    let sig = 12.0 * libm::sin(TAU * 10.0 * t);
                    clean_ch0[i] = sig;
                    art_ch0[i] = art;
                    for ch_buf in &mut eeg {
                        ch_buf[i] = sig + art;
                    }
                }
                let mut eeg_refs: Vec<&mut [f64]> = eeg.iter_mut().map(Vec::as_mut_slice).collect();
                let imu_refs: Vec<&[f64]> = imu.iter().map(Vec::as_slice).collect();
                let _ = pipe
                    .process_block(&mut eeg_refs, Some(&imu_refs))
                    .expect("block");
                if b >= 40 {
                    // 20-30 s steady-state window
                    for i in 0..block {
                        let res = eeg[0][i] - clean_ch0[i];
                        art_sq += art_ch0[i] * art_ch0[i];
                        res_sq += res * res;
                        count += 1;
                    }
                }
            }
            let art_rms = libm::sqrt(art_sq / count as f64);
            let res_rms = libm::sqrt(res_sq / count as f64);
            let reduction_db = 20.0 * libm::log10(art_rms / res_rms.max(1e-12));
            assert!(
                reduction_db >= 19.0,
                "slow motion {amp_g} g @ {freq_hz} Hz must achieve >= 19 dB cancellation, got {reduction_db:.2} dB (res={res_rms:.2} uV vs art={art_rms:.2} uV)"
            );
        }
    }

    #[test]
    fn imu_canceller_handles_low_gravity_zero_dc_gyro_and_sudden_step_envelope() {
        // Exercises ref_scale floor (0.25) on pure zero-gravity AC gyro streams and verifies
        // the dimensionless normalised regressor converges cleanly without static gravity DC.
        let sr = 256.0;
        let block = 128_usize;
        let mut cfg = ArtifactPipelineConfig::default_for(sr, 4, 3).expect("valid");
        cfg.mains_mode = MainsLineMode::Off;
        let mut pipe = ArtifactPipeline::new(cfg).expect("valid pipeline");
        let mut art_sq = 0.0_f64;
        let mut res_sq = 0.0_f64;
        let mut count = 0_usize;
        for b in 0..40 {
            let mut eeg = vec![vec![0.0_f64; block]; 4];
            let mut clean0 = vec![0.0_f64; block];
            let mut art0 = vec![0.0_f64; block];
            let mut imu = vec![vec![0.0_f64; block]; 3];
            for i in 0..block {
                let t = (b * block + i) as f64 / sr;
                // Pure AC gyro-like stream (zero static gravity DC, amplitude 0.08 rad/s)
                let motion = if b >= 2 {
                    0.08 * libm::sin(TAU * 1.2 * t)
                } else {
                    0.0
                };
                let art = 400.0 * motion;
                imu[0][i] = motion;
                let sig = 12.0 * libm::sin(TAU * 10.0 * t);
                clean0[i] = sig;
                art0[i] = art;
                for ch_buf in &mut eeg {
                    ch_buf[i] = sig + art;
                }
            }
            let mut eeg_refs: Vec<&mut [f64]> = eeg.iter_mut().map(Vec::as_mut_slice).collect();
            let imu_refs: Vec<&[f64]> = imu.iter().map(Vec::as_slice).collect();
            let _ = pipe
                .process_block(&mut eeg_refs, Some(&imu_refs))
                .expect("block");
            if b >= 20 {
                for i in 0..block {
                    let res = eeg[0][i] - clean0[i];
                    art_sq += art0[i] * art0[i];
                    res_sq += res * res;
                    count += 1;
                }
            }
        }
        let reduction_db = 20.0
            * libm::log10(
                libm::sqrt(art_sq / count as f64) / libm::sqrt(res_sq / count as f64).max(1e-12),
            );
        assert!(
            reduction_db >= 15.0,
            "zero-gravity AC gyro stream must converge cleanly (>= 15 dB), got {reduction_db:.2} dB"
        );
    }
}
