// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Guided Acoustic Round-Trip Loopback Qualification

//! Complementary Golay pair and Maximum Length Sequence (MLS) acoustic
//! round-trip latency qualification for browser and host audio routes.
//!
//! An acoustic loopback measures combined **round-trip (output + input)**
//! latency, not isolated one-way output latency. Every measurement emitted by
//! this module is explicitly recorded as a **user-attested conservative upper
//! bound** on output latency: if the full round-trip is strictly below
//! `40.0 ms` with acceptable multi-run jitter and peak-to-sidelobe SNR, true
//! one-way output latency is guaranteed below `40.0 ms`.
//!
//! All trigonometric, logarithmic, and square-root operations use `libm` so
//! `x86_64`, PyO3, and `wasm32` targets produce identical IEEE-754 results.
//! Outputs are route-timing estimates, never hardware cryptographic
//! attestation or clinical instrumentation.

mod analysis;
mod probe;
mod report;
#[cfg(test)]
mod tests;

pub use analysis::{analyze_loopback_capture, analyze_loopback_capture_f32};
pub use probe::{build_loopback_probe, generate_golay_pair, generate_mls_11};
pub use report::{
    LoopbackReportMeta, analyze_loopback_bundle_from_meta_json, build_loopback_bundle_json,
    build_loopback_timing_report_json, loopback_exact_setup_ref,
};

use serde::{Deserialize, Serialize};
use thiserror::Error;

/// Canonical length of each sequence in the complementary Golay pair (`2^11`).
pub const GOLAY_PAIR_LEN: usize = 2048;

/// Register degree of the Maximum Length Sequence (`2^11 - 1 = 2047`).
pub const MLS_ORDER: u32 = 11;

/// Exact period of the 11-stage Maximum Length Sequence (`2^11 - 1`).
pub const MLS_LEN: usize = (1usize << MLS_ORDER) - 1;

/// Strict linear amplitude ceiling corresponding to `-20.0 dBFS` (`10^(-20/20)`).
pub const LOOPBACK_MAX_AMPLITUDE: f64 = 0.1;

/// Minimum acceptable peak-to-sidelobe ratio (dB) required to trust a correlation peak.
pub const LOOPBACK_MIN_PSLR_DB: f64 = 18.0;

/// Conservative upper-bound round-trip latency limit (ms) for Tier-1 phase-locking admission.
pub const LOOPBACK_TIER1_MAX_ROUND_TRIP_MS: f64 = 40.0;

/// Maximum acceptable multi-run latency standard deviation (ms).
pub const LOOPBACK_MAX_JITTER_MS: f64 = 5.0;

/// Default number of independent probe bursts within one 3-second qualification capture.
pub const LOOPBACK_DEFAULT_REPEATS: usize = 3;

/// Maximum permitted probe burst repeats in one capture.
pub const LOOPBACK_MAX_REPEATS: usize = 5;

/// Minimum supported audio sample rate in hertz.
pub const LOOPBACK_MIN_SAMPLE_RATE_HZ: u32 = 16_000;

/// Maximum supported audio sample rate in hertz.
pub const LOOPBACK_MAX_SAMPLE_RATE_HZ: u32 = 192_000;

/// Maximum searched round-trip lag in milliseconds (covers A2DP Bluetooth up to 350 ms).
pub const LOOPBACK_MAX_SEARCH_LATENCY_MS: f64 = 350.0;

/// Schema identifier of canonical timing qualification reports.
pub const LOOPBACK_TIMING_SCHEMA_V1: &str = "fluctara.timing-qualification.v1";

/// Budget identifier for user-attested acoustic round-trip upper-bound reports.
pub const LOOPBACK_ROUND_TRIP_UPPER_BOUND_BUDGET_ID: &str = "loopback-round-trip-upper-bound.v1";

/// Measure-qualification identifier for user-attested acoustic round-trip reports.
pub const LOOPBACK_ROUND_TRIP_UPPER_BOUND_MEASURE_ID: &str =
    "audio.loopback.round-trip-upper-bound";

/// Canonical qualification kind label for conservative round-trip upper-bound checks.
pub const LOOPBACK_ROUND_TRIP_UPPER_BOUND: &str = "loopback_round_trip_upper_bound";

/// Strict nanosecond latency ceiling (`< 40 ms`) enforced on the actuator stage.
pub const LOOPBACK_MAX_LATENCY_NS: u64 = 39_999_999;

/// Strict nanosecond uncertainty ceiling (`<= 5 ms` jitter) enforced on the actuator stage.
pub const LOOPBACK_MAX_UNCERTAINTY_NS: u64 = 5_000_000;

/// Target guided capture duration in seconds for the default 3-repeat qualification plan.
pub const LOOPBACK_TARGET_DURATION_SECONDS: f64 = 3.0;

/// Conservative render-alignment and parabolic sub-sample interpolation uncertainty in samples.
pub const LOOPBACK_ALIGNMENT_UNCERTAINTY_SAMPLES: f64 = 2.0;

/// Return conservative alignment and sub-sample interpolation uncertainty in milliseconds.
#[must_use]
pub fn loopback_alignment_uncertainty_ms(sample_rate_hz: u32) -> f64 {
    (LOOPBACK_ALIGNMENT_UNCERTAINTY_SAMPLES * 1000.0) / f64::from(sample_rate_hz.max(1))
}

const LEAD_IN_SECONDS: f64 = 0.100;
const GOLAY_GUARD_SECONDS: f64 = 0.450;
const MLS_GUARD_SECONDS: f64 = 1.150;
const CAPTURE_TAIL_SECONDS: f64 = 0.360;
const MAIN_LOBE_EXCLUSION_SECONDS: f64 = 0.0015;
const DIRECT_PATH_LOOKBACK_SECONDS: f64 = 0.025;
const MAX_REPORTED_PSLR_DB: f64 = 120.0;
const BASE_REVISION_TAG: &[u8] = b"fluctara.audio.loopback.round-trip-upper-bound.v1";
const ANALYSIS_CODE_TAG: &[u8] = b"fluctara-signal::loopback_qual::v1";

/// Validation and analysis error type for acoustic loopback qualification.
#[derive(Debug, Error, Clone, PartialEq)]
pub enum LoopbackQualError {
    /// Sample rate is outside `[LOOPBACK_MIN_SAMPLE_RATE_HZ, LOOPBACK_MAX_SAMPLE_RATE_HZ]`.
    #[error(
        "sample_rate_hz ({0}) must be in {LOOPBACK_MIN_SAMPLE_RATE_HZ}..={LOOPBACK_MAX_SAMPLE_RATE_HZ}"
    )]
    InvalidSampleRate(u32),

    /// Probe amplitude exceeds `-20 dBFS` (`0.1`) or is not positive finite.
    #[error("amplitude ({0}) must be finite in (0.0, {LOOPBACK_MAX_AMPLITUDE}] (<= -20 dBFS)")]
    InvalidAmplitude(f64),

    /// Repeat count is outside `1..=LOOPBACK_MAX_REPEATS`.
    #[error("repeats ({0}) must be in 1..={LOOPBACK_MAX_REPEATS}")]
    InvalidRepeats(usize),

    /// Requested Golay length is not a supported power of two.
    #[error("Golay length ({0}) must be a power of two in 2..=16384")]
    InvalidGolayLength(usize),

    /// Recorded capture buffer is shorter than the required probe + search window.
    #[error("recorded capture length ({actual}) is shorter than required ({required}) samples")]
    CaptureTooShort {
        /// Number of samples supplied by the caller.
        actual: usize,
        /// Minimum samples needed to correlate every burst up to `LOOPBACK_MAX_SEARCH_LATENCY_MS`.
        required: usize,
    },

    /// Recorded capture contains `NaN` or infinite sample values.
    #[error("recorded capture contains non-finite sample values")]
    NonFiniteCapture,

    /// Metadata string (device label or UTC timestamp) failed validation.
    #[error("invalid loopback report metadata: {0}")]
    InvalidMetadata(String),
}

/// Probe waveform family supported by acoustic loopback qualification.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum LoopbackProbeKind {
    /// Complementary Golay sequence pair (`A`, `B`) of length `2048` each (exact sidelobe cancellation).
    #[serde(rename = "golay_pair_2048")]
    GolayPair2048,
    /// Single 11-stage Maximum Length Sequence of length `2047` (`x^11 + x^2 + 1`).
    #[serde(rename = "mls_2047")]
    Mls2047,
}

impl LoopbackProbeKind {
    /// Return the canonical wire identifier for this probe family.
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::GolayPair2048 => "golay_pair_2048",
            Self::Mls2047 => "mls_2047",
        }
    }

    /// Parse a wire identifier (`"golay_pair_2048"` or `"mls_2047"`).
    pub fn from_wire(value: &str) -> Result<Self, LoopbackQualError> {
        match value {
            "golay_pair_2048" => Ok(Self::GolayPair2048),
            "mls_2047" => Ok(Self::Mls2047),
            other => Err(LoopbackQualError::InvalidMetadata(format!(
                "unknown probe_kind {other:?}; expected 'golay_pair_2048' or 'mls_2047'"
            ))),
        }
    }
}

/// Machine-readable refusal code emitted by the conservative round-trip gate.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum LoopbackRefusalReason {
    /// Measurement satisfied SNR, `< 40 ms` upper bound, and `<= 5 ms` jitter criteria.
    #[serde(rename = "none")]
    None,
    /// Peak-to-sidelobe ratio fell below `18.0 dB` (noise, silence, or decoupled mic).
    #[serde(rename = "insufficient_snr")]
    InsufficientSnr,
    /// Measured conservative round-trip latency reached or exceeded `40.0 ms` (e.g., A2DP Bluetooth).
    #[serde(rename = "round_trip_exceeded_40ms")]
    RoundTripExceeded40ms,
    /// Multi-run latency standard deviation exceeded `5.0 ms`.
    #[serde(rename = "excessive_jitter")]
    ExcessiveJitter,
}

impl LoopbackRefusalReason {
    /// Return the canonical snake_case wire string for this refusal code.
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::None => "none",
            Self::InsufficientSnr => "insufficient_snr",
            Self::RoundTripExceeded40ms => "round_trip_exceeded_40ms",
            Self::ExcessiveJitter => "excessive_jitter",
        }
    }
}

/// Configuration for building and correlating a guided acoustic loopback probe.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct LoopbackProbeConfig {
    /// Probe sequence family (`GolayPair2048` by default).
    pub probe_kind: LoopbackProbeKind,
    /// AudioContext / host sample rate in hertz.
    pub sample_rate_hz: u32,
    /// Peak linear sample amplitude, strictly bounded to `<= 0.1` (`<= -20 dBFS`).
    pub amplitude: f64,
    /// Number of independent measurement bursts (`1..=5`, default `3`).
    pub repeats: usize,
}

impl LoopbackProbeConfig {
    /// Default 3-second complementary Golay probe at `sample_rate_hz` capped at `-20 dBFS`.
    pub fn default_for(sample_rate_hz: u32) -> Result<Self, LoopbackQualError> {
        let cfg = Self {
            probe_kind: LoopbackProbeKind::GolayPair2048,
            sample_rate_hz,
            amplitude: LOOPBACK_MAX_AMPLITUDE,
            repeats: LOOPBACK_DEFAULT_REPEATS,
        };
        cfg.validate()?;
        Ok(cfg)
    }

    /// Validate all sample-rate, safety-ceiling, and repeat bounds.
    pub fn validate(&self) -> Result<(), LoopbackQualError> {
        if !(LOOPBACK_MIN_SAMPLE_RATE_HZ..=LOOPBACK_MAX_SAMPLE_RATE_HZ)
            .contains(&self.sample_rate_hz)
        {
            return Err(LoopbackQualError::InvalidSampleRate(self.sample_rate_hz));
        }
        if !self.amplitude.is_finite()
            || self.amplitude <= 0.0
            || self.amplitude > LOOPBACK_MAX_AMPLITUDE + 1e-12
        {
            return Err(LoopbackQualError::InvalidAmplitude(self.amplitude));
        }
        if self.repeats == 0 || self.repeats > LOOPBACK_MAX_REPEATS {
            return Err(LoopbackQualError::InvalidRepeats(self.repeats));
        }
        Ok(())
    }
}

/// Exact sample emission offsets for one probe run inside the generated stimulus.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct LoopbackRunOffsets {
    /// Zero-based index of the primary burst (`A` for Golay, `M` for MLS).
    pub offset_a: usize,
    /// Zero-based index of the complementary burst `B` (`Some` for Golay, `None` for MLS).
    pub offset_b: Option<usize>,
}

/// Generated stimulus waveform and correlation geometry for one loopback test.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct LoopbackProbePlan {
    /// Validated configuration that produced this stimulus.
    pub config: LoopbackProbeConfig,
    /// Mono playback samples strictly bounded within `[-0.1, +0.1]` (`<= -20 dBFS`).
    pub samples: Vec<f32>,
    /// Total recording length in samples required to capture the last burst plus search tail.
    pub total_capture_samples: usize,
    /// Exact start offsets of each burst inside `samples`.
    pub run_offsets: Vec<LoopbackRunOffsets>,
    /// Maximum correlation lag searched in samples (`ceil(350 ms * sample_rate_hz)`).
    pub max_search_lag_samples: usize,
    /// Total guided capture duration in seconds (`total_capture_samples / sample_rate_hz`).
    pub duration_s: f64,
}

/// Deterministic outcome of correlating a recorded acoustic loopback capture.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct LoopbackQualificationResult {
    /// Probe sequence family used for this capture.
    pub probe_kind: LoopbackProbeKind,
    /// Sample rate in hertz.
    pub sample_rate_hz: u32,
    /// Number of independent bursts correlated.
    pub repeats: usize,
    /// Median measured round-trip (output + input) latency in milliseconds.
    pub round_trip_latency_ms: f64,
    /// Arithmetic mean round-trip latency across repeats in milliseconds.
    pub mean_round_trip_latency_ms: f64,
    /// Conservative maximum round-trip latency across repeats in milliseconds.
    pub max_round_trip_latency_ms: f64,
    /// Sample standard deviation of round-trip latency across repeats in milliseconds.
    pub jitter_ms: f64,
    /// Conservative minimum peak-to-sidelobe ratio across repeats in decibels.
    pub min_pslr_db: f64,
    /// Individual round-trip latency estimate (ms) for each repeat.
    pub per_run_latencies_ms: Vec<f64>,
    /// Individual peak-to-sidelobe ratio (dB) for each repeat.
    pub per_run_pslr_db: Vec<f64>,
    /// True iff SNR >= 18 dB, median and max round-trip < 40 ms, and jitter <= 5 ms.
    pub upper_bound_admitted: bool,
    /// Machine-readable refusal reason (`None` when `upper_bound_admitted` is true).
    pub refusal_reason: LoopbackRefusalReason,
}
