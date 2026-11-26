// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lib

//! Numeric signal-processing primitives.
//!
//! FFT/PSD, persistent filters, HRV, EEG band summaries, correlation, coherence,
//! voice features, EDF bytes and experimental integrated information live here.
//! Sampling rates and frequencies are in hertz; RR intervals are milliseconds.
//! FFT bin power and Welch density have different normalisations. Read each API
//! for input shape, state and return units; bare slices carry no clocks,
//! calibration, missingness or acquisition metadata.
//!
//! Callers supply finite values and valid dimensions at external boundaries.
//! Several routines assert shapes; others return zero for degenerate inputs,
//! and zero can mean unavailable rather than an observed absence.
//! A numeric feature or heuristic state label does not establish diagnosis,
//! consciousness, causation, hardware delivery or entrainment.

#![deny(missing_docs)]

/// Online Artifact Subspace Reconstruction (ASR >= 8 ch), IMU-RLS motion cancellation,
/// kurtosis/EMG micro-veto, and adaptive 50/60 Hz mains notch pipeline.
pub mod artifact;
pub mod coherence;
pub mod correlation;
pub mod edf;
pub mod eeg;
pub mod fft;
pub mod filters;
pub mod hrv;
pub mod integrated_information;
/// Causal State-Space Harmonic Oscillator Phase Estimator (SSPE) and Burg AR(p) predictor.
pub mod phase_forecaster;
/// Causal phase, amplitude, quality and timing-uncertainty projection of canonical sensor frames.
pub mod sensor_projector;
pub mod voice_analysis;

pub use artifact::{
    ARTIFACT_MAX_CHANNELS, ARTIFACT_MAX_IMU_AXES, ARTIFACT_MAX_IMU_TAPS,
    ARTIFACT_MAX_SAMPLE_RATE_HZ, ARTIFACT_MIN_SAMPLE_RATE_HZ, ASR_MIN_CHANNELS,
    ArtifactBlockReport, ArtifactBlockScratch, ArtifactCleaningMode, ArtifactError,
    ArtifactPipeline, ArtifactPipelineConfig, DEFAULT_ASR_CUTOFF_SD,
    DEFAULT_EMG_POWER_RATIO_THRESHOLD, DEFAULT_MAINS_NOTCH_Q, DEFAULT_MICRO_VETO_AMPLITUDE_UV,
    DEFAULT_RLS_DELTA, DEFAULT_RLS_FORGETTING, ImuCancellerMode, MIN_ASR_CALIBRATION_SECONDS,
    MainsLineMode, symmetric_jacobi_eigen,
};
pub use coherence::{CoherenceAnalyzer, heart_brain_coherence, phase_locking_value};
pub use eeg::{
    ArtifactType, BandPower, BrainwaveBand, DEFAULT_EXCESS_KURTOSIS_THRESHOLD, EEGProcessor,
    MOVEMENT_STEP_ROBUST_Z, classify_artifact, excess_kurtosis, max_step_robust_z,
    permutation_entropy,
};
pub use fft::{FFTProcessor, welch_psd};
pub use filters::{BiquadFilter, ButterworthBandpass, FilterType};
pub use hrv::{HRVAnalyzer, HRVMetrics, HRVState};
pub use integrated_information::{integrated_information, integrated_information_nats};
pub use phase_forecaster::{
    BurgArPredictor, DEFAULT_MAX_PHASE_VARIANCE_RAD2, FORECASTER_MAX_SAMPLE_RATE_HZ,
    FORECASTER_MIN_SAMPLE_RATE_HZ, MAX_BURG_ORDER, MAX_BURG_REFLECTION_ABS, MAX_BURG_WINDOW,
    PhaseForecasterError, SspeConfig, SspePhaseForecast, SspePhaseForecaster, SspeScaleMode,
};
pub use sensor_projector::{
    ChannelProjectionConfig, EmpiricalShrinkagePair, FrameProjectionResult, KuramotoObsUpdate,
    MAX_KURAMOTO_OBS_CHANNELS, MAX_REALTIME_SLOTS, MAX_SAMPLING_RATE_HZ, MAX_SENSOR_STREAMS,
    MIN_ACTIVE_QUALITY, MIN_SAMPLING_RATE_HZ, PhaseEstimatorMode, ProjectedChannelObservation,
    RealtimeChannelProjection, RealtimeQualityFlag, SENSOR_PROJECTOR_SCHEMA_V1, SensorProjector,
    SensorProjectorError, SensorRoutingTier, TIER1_MAX_PHASE_UNCERTAINTY_RAD,
};
