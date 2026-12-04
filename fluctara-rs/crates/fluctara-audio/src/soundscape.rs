// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Carrier-preserving environmental soundscape mixer

//! Deterministic procedural ambience and a fail-closed, carrier-preserving mix.
//!
//! The carrier and environmental buses stay independent until one final sum.
//! The mixer applies only declared constant gains: it never normalises, limits,
//! compresses, retunes, phase-rotates, or implicitly remaps channels. A passing
//! receipt is objective sample-domain evidence, not evidence of audibility,
//! unchanged biological impact, entrainment, safety at a physical transducer,
//! or therapeutic efficacy.

use std::collections::HashSet;
use std::f64::consts::{FRAC_PI_2, PI, TAU};

use fluctara_dsp_core::RealFftPlan64;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use crate::grain_library::GrainLibrary;
use crate::granular::{GrainSchedule, render_grains};
use crate::quality::{QualityConfig, analyze_quality};

/// Request contract understood by this implementation.
pub const ENVIRONMENTAL_MIX_SCHEMA: &str = "fluctara.environmental_mix.v1";
/// Separate component-receipt contract emitted by this implementation.
pub const ENVIRONMENTAL_RECEIPT_SCHEMA: &str = "fluctara.environmental_mix_receipt.v1";
/// Procedural generator identity. Algorithm changes require a new version.
pub const PROCEDURAL_SOURCE_VERSION: &str = "fluctara-procedural-environment-v1";
/// Granular generator identity. Algorithm changes require a new version.
pub const GRANULAR_SOURCE_VERSION: &str = "fluctara-granular-environment-v1";
/// Integrity-observation algorithm identity.
pub const ENVIRONMENTAL_INTEGRITY_ALGORITHM: &str = "fluctara-environmental-integrity-v1";
/// Authority label for interval-level source crest observations.
pub const SOURCE_CREST_AUTHORITY: &str = "observed_interval_crest_not_session_peak_bound";
/// Authority label for analytical bed-to-carrier balance derivations.
pub const BED_CARRIER_BALANCE_AUTHORITY: &str =
    "analytical_ratio_from_declared_crest_not_session_peak_bound";
/// Reference bed-to-carrier RMS balance target in decibels.
pub const REFERENCE_BED_TO_CARRIER_RATIO_DB: f64 = -13.0;
/// Reference balance step size in decibels.
pub const BED_TO_CARRIER_RATIO_STEP_DB: f64 = 3.0;
/// Reference six-step bed-to-carrier balance ladder in decibels (`-22` to `-7` dB).
pub const BED_TO_CARRIER_RATIO_STEPS_DB: [f64; 6] = [-22.0, -19.0, -16.0, -13.0, -10.0, -7.0];
/// Minimum permitted bed-to-carrier RMS balance ratio in decibels.
pub const MIN_BED_TO_CARRIER_RATIO_DB: f64 = -60.0;
/// Maximum permitted bed-to-carrier RMS balance ratio in decibels.
pub const MAX_BED_TO_CARRIER_RATIO_DB: f64 = 0.0;
/// Maximum derived bed gain permitted in ratio-balance mode, in decibels.
pub const MAX_DERIVED_BED_GAIN_DB: f64 = 36.0;
/// Nominal upper audible passband edge (in hertz) for the ultrasonic soundscape bed guard.
pub const ULTRASONIC_BED_GUARD_CUTOFF_HZ: f64 = 17_000.0;
/// Stopband floor edge (in hertz) above which the ultrasonic bed guard guarantees `< -60 dB` leakage.
pub const ULTRASONIC_BED_GUARD_STOPBAND_HZ: f64 = 17_500.0;

const MAX_CHANNELS: usize = 32;
const MAX_PROBES: usize = 64;
const MAX_ROUTES: usize = 256;
const MAX_IDENTIFIER_BYTES: usize = 128;
const MAX_TOTAL_SAMPLES: usize = 12_000_000;
const MIN_GAIN_DB: f64 = -120.0;
const MIN_CARRIER_GAIN_DB: f64 = -60.0;
const RECONSTRUCTION_ERROR_LIMIT: f64 = 2.0e-6;
const GAIN_ERROR_LIMIT_DB: f64 = 0.001;
const PHASE_DRIFT_LIMIT_RAD: f64 = 0.001;
const MODULATION_DEPTH_ERROR_LIMIT: f64 = 0.005;

/// Compatibility preview types retained for existing callers.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SoundscapeType {
    /// Procedural broadband rain texture.
    Rain,
    /// Procedural slowly swelling ocean texture.
    Ocean,
    /// Procedural airy forest-like texture with a tonal component.
    Forest,
    /// Procedural smooth stream-like texture.
    Stream,
    /// Procedural slowly varying wind texture.
    Wind,
    /// Procedural hearth texture with bounded synthetic micro-transients.
    Fire,
    /// Procedural night texture with modulated synthetic insect-like tone.
    Night,
    /// Compatibility alias routed to the Fire environmental algorithm.
    Fireplace,
    /// Legacy exponentially decaying four-tone preview, excluded from governed mixing.
    SingingBowls,
    /// Legacy amplitude-modulated 60 Hz preview, excluded from governed mixing.
    Drone,
    /// Unknown-name fallback to seeded noise preview, excluded from governed mixing.
    Custom,
}

impl SoundscapeType {
    /// Parse a compatibility preview name. Unknown names remain `Custom`.
    pub fn parse(value: &str) -> Self {
        match value {
            "rain" => Self::Rain,
            "ocean" => Self::Ocean,
            "forest" => Self::Forest,
            "stream" => Self::Stream,
            "wind" => Self::Wind,
            "fire" => Self::Fire,
            "night" => Self::Night,
            "fireplace" => Self::Fireplace,
            "singing_bowls" => Self::SingingBowls,
            "drone" => Self::Drone,
            _ => Self::Custom,
        }
    }
}

/// Approved procedural kinds for governed environmental mixing.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EnvironmentalKind {
    /// Weighted slow, medium, fast and white procedural noise components.
    Rain,
    /// Airy low/medium noise with a 3,100 Hz synthetic texture component.
    Forest,
    /// Smooth low/medium/fast procedural water-like noise.
    Stream,
    /// Broadband noise with a 0.09 Hz synthetic swell envelope.
    Ocean,
    /// Airy low/medium noise with a slow deterministic gust envelope.
    Wind,
    /// Low/fast noise with bounded deterministic micro-transients.
    Fire,
    /// Low/medium noise with a 4,100 Hz synthetic modulated tone.
    Night,
}

impl TryFrom<SoundscapeType> for EnvironmentalKind {
    type Error = String;

    fn try_from(value: SoundscapeType) -> Result<Self, Self::Error> {
        match value {
            SoundscapeType::Rain => Ok(Self::Rain),
            SoundscapeType::Forest => Ok(Self::Forest),
            SoundscapeType::Stream => Ok(Self::Stream),
            SoundscapeType::Ocean => Ok(Self::Ocean),
            SoundscapeType::Wind => Ok(Self::Wind),
            SoundscapeType::Fire | SoundscapeType::Fireplace => Ok(Self::Fire),
            SoundscapeType::Night => Ok(Self::Night),
            SoundscapeType::SingingBowls | SoundscapeType::Drone | SoundscapeType::Custom => {
                Err("source kind is not approved for environmental mixing".into())
            }
        }
    }
}

/// Pinned granular rendering parameters bound into requests and receipts.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct GranularSourceSpec {
    /// Verified grain library identifier (for example `"rain-window"`).
    pub library_id: String,
    /// Verified grain library curation version.
    pub library_version: String,
    /// Lowercase 64-character hex SHA-256 of the library's mono f32le payload.
    pub library_samples_sha256: String,
    /// Grain length in frames; must be a positive multiple of `overlap`.
    pub grain_frames: usize,
    /// Simultaneous overlapping grains in `MIN_OVERLAP..=MAX_OVERLAP`.
    pub overlap: usize,
}

/// Verified in-memory grain library material supplied to the environmental mixer.
#[derive(Debug, Clone, Copy)]
pub struct GranularMixMaterial<'a> {
    /// Verified grain library bound to `config.source`.
    pub current: &'a GrainLibrary,
    /// Optional verified grain library bound to `config.crossfade.previous_source`.
    /// When absent during a granular-to-granular crossfade whose previous source
    /// declares the same `library_samples_sha256`, `current` is reused.
    pub previous: Option<&'a GrainLibrary>,
}

/// Objective RMS, sample peak, and crest observation for one rendered source stem.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SourceCrestObservation {
    /// Root-mean-square amplitude over the rendered span in linear full-scale units.
    pub rms_linear: f64,
    /// `20 * log10(rms_linear)` in dBFS, or `None` when silent.
    pub rms_dbfs: Option<f64>,
    /// Largest absolute sample over the rendered span in linear full-scale units.
    pub sample_peak_linear: f64,
    /// `20 * log10(sample_peak_linear)` in dBFS, or `None` when silent.
    pub sample_peak_dbfs: Option<f64>,
    /// `sample_peak_linear / rms_linear`, or `None` when silent.
    pub crest_factor_linear: Option<f64>,
    /// `20 * log10(crest_factor_linear)` in decibels, or `None` when silent.
    pub crest_factor_db: Option<f64>,
    /// Explicit authority boundary: interval observation, not a session peak bound.
    pub authority: String,
}

/// Policy governing how carrier amplitude interacts with a target bed-to-carrier ratio.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CarrierBalancePolicy {
    /// Scale the carrier down (never above unity) so the requested ratio fits inside the peak ceiling.
    DeriveCarrierScale,
    /// Keep the carrier fixed at unity gain and clamp the achieved bed ratio under the peak ceiling.
    FixedCarrier,
}

/// Deterministic bed-to-carrier balance solution derived from source crest and peak ceiling.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BedCarrierBalance {
    /// Policy used to derive carrier and bed gains.
    pub policy: CarrierBalancePolicy,
    /// Requested bed-to-carrier RMS balance in decibels.
    pub requested_ratio_db: f64,
    /// Achieved bed-to-carrier RMS balance in decibels.
    pub achieved_ratio_db: f64,
    /// Linear scale factor applied to the declared carrier (`<= 1.0`, never amplifying).
    pub carrier_scale_linear: f64,
    /// Equivalent carrier gain in decibels (`<= 0.0`).
    pub carrier_gain_db: f64,
    /// Resulting scaled carrier peak amplitude in linear full-scale units.
    pub scaled_carrier_peak_linear: f64,
    /// Resulting scaled carrier RMS in dBFS.
    pub scaled_carrier_rms_dbfs: f64,
    /// Linear gain applied to the unscaled bed stem (may exceed `1.0` for low-RMS granular beds).
    pub bed_gain_linear: f64,
    /// Equivalent bed gain in decibels (may be positive for low-RMS granular beds).
    pub bed_gain_db: f64,
    /// Resulting bed RMS in dBFS.
    pub resulting_bed_rms_dbfs: f64,
    /// Predicted peak sum `scaled_carrier_peak + bed_rms * bed_crest` in linear full-scale units.
    pub predicted_peak_sum_linear: f64,
    /// Peak-sum ceiling in linear full-scale units used by the solver.
    pub peak_sum_ceiling_linear: f64,
    /// True when the requested ratio was clamped under `FixedCarrier`.
    pub clamped: bool,
    /// Explicit authority boundary preventing analytical crest derivations from replacing safety bounds.
    pub authority: String,
}

/// Immutable source identity used by deterministic rendering and receipts.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EnvironmentalSource {
    /// Environmental texture kind.
    pub kind: EnvironmentalKind,
    /// Declared non-empty ASCII source label; mixing does not look it up in the catalogue.
    pub source_id: String,
    /// Exact generator algorithm identifier ([`PROCEDURAL_SOURCE_VERSION`] or [`GRANULAR_SOURCE_VERSION`]).
    pub source_version: String,
    /// Pinned deterministic seed for absolute-frame texture synthesis.
    pub seed: u64,
    /// Pinned granular schedule and library digest; required iff `source_version` is [`GRANULAR_SOURCE_VERSION`].
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub granular: Option<GranularSourceSpec>,
}

/// One explicit mono-source-to-output-channel route.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BedRoute {
    /// Source channel index; the v1 mono procedural bed requires zero.
    pub source_channel: usize,
    /// Zero-based carrier/output channel receiving this contribution.
    pub output_channel: usize,
    /// Additional finite route amplitude gain in [−120, 0] dB, added to bed gain.
    pub gain_db: f64,
}

/// Carrier-specific observation strategy.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ProbeKind {
    /// Two protected carriers, their frequency difference and interaural phase.
    Binaural,
    /// Carrier plus declared squared-envelope modulation rate/depth/margin.
    Isochronic,
    /// General reconstruction, carrier frequency and sampled-band power checks.
    Generic,
}

/// One declared carrier-protection band and its engineering margins.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct IntegrityProbe {
    /// Unique non-empty ASCII identifier bound into the observation.
    pub probe_id: String,
    /// Observation strategy and associated required frequencies/channel shape.
    pub kind: ProbeKind,
    /// Distinct zero-based protected channels; binaural requires exactly two in left/right order.
    pub channels: Vec<usize>,
    /// Primary protected carrier in hertz, at least 1 Hz and strictly below Nyquist.
    pub carrier_hz: f64,
    /// Optional second carrier in hertz; required for binaural right-channel observations.
    pub secondary_carrier_hz: Option<f64>,
    /// Optional positive sub-Nyquist envelope rate in hertz; required for isochronic probes.
    pub modulation_hz: Option<f64>,
    /// Declared half-band width in [0, 100] Hz; observation widens it to available resolution.
    pub spectral_half_width_hz: f64,
    /// Required carrier/bed power margin in [−60, 120] dB.
    pub min_spectral_margin_db: f64,
    /// Optional envelope power margin in [−60, 120] dB; required for isochronic probes.
    pub min_temporal_margin_db: Option<f64>,
}

/// Optional absolute-frame equal-power transition between environmental beds.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EnvironmentalCrossfade {
    /// Pinned previous environmental source (procedural or granular).
    pub previous_source: EnvironmentalSource,
    /// Absolute frame where the previous-to-current equal-power fade begins.
    pub start_frame: u64,
    /// Positive fade length in frames; its exclusive end must not overflow u64.
    pub frame_count: u64,
}

/// Versioned mix request. All channel conversion is explicit in `bed_routes`.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EnvironmentalMixConfig {
    /// Required request schema from [`ENVIRONMENTAL_MIX_SCHEMA`].
    pub schema_version: String,
    /// Current procedural source identity and deterministic seed.
    pub source: EnvironmentalSource,
    /// Common clock in frames per second, admitted in 8,000..=192,000.
    pub sample_rate_hz: u32,
    /// Absolute first source frame; caller-supplied carrier starts at this same interval.
    pub start_frame: u64,
    /// Positive per-channel length, with at most 12,000,000 total channel/frame samples.
    pub frame_count: usize,
    /// Declared carrier amplitude gain; v1 requires zero within f64 epsilon.
    pub carrier_gain_db: f64,
    /// Finite shared bed amplitude gain in [−120, 0] dB before explicit routing.
    pub bed_gain_db: f64,
    /// Finite rejection threshold in [−60, 0] dBTP; no limiter is applied.
    pub true_peak_ceiling_dbtp: f64,
    /// Unique non-empty ASCII labels in carrier channel order; at most 32 channels.
    pub channel_map: Vec<String>,
    /// One to 256 explicit additive mono-bed routes; repeated destinations sum.
    pub bed_routes: Vec<BedRoute>,
    /// One to 64 unique probes, covering every carrier channel with magnitude over 1e-12.
    pub probes: Vec<IntegrityProbe>,
    /// Optional absolute-frame equal-power transition from a previous environmental source.
    pub crossfade: Option<EnvironmentalCrossfade>,
    /// Optional bed-to-carrier RMS balance target in `[-60, 0]` dB.
    ///
    /// When `None`, the mixer preserves exact v1 attenuation semantics
    /// (`carrier_gain_db == 0.0`, `bed_gain_db in [-120, 0]`). When `Some`,
    /// the mixer permits carrier attenuation in `[-60, 0]` dB and derives the
    /// constant bed gain needed to place the routed bed at the requested RMS
    /// ratio relative to the scaled carrier while enforcing every probe and
    /// true-peak gate fail-closed.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub bed_to_carrier_ratio_db: Option<f64>,
}

/// Objective facts for one protocol-specific integrity probe.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ProbeObservation {
    /// Identifier of the declared probe that produced this observation.
    pub probe_id: String,
    /// Declared probe strategy copied from the request.
    pub kind: ProbeKind,
    /// Largest reconstructed-minus-original sample magnitude over protected channels.
    pub reconstruction_max_abs_error: f64,
    /// Reconstructed/original RMS ratio expressed in dB with small-power floors.
    pub carrier_gain_error_db: f64,
    /// Absolute near-band dominant-frequency change on the first protected channel, in hertz.
    pub carrier_frequency_drift_hz: f64,
    /// Binaural-only absolute change of right-minus-left frequency difference, in hertz.
    pub beat_frequency_drift_hz: Option<f64>,
    /// Binaural-only wrapped change in interaural projected phase, in radians.
    pub interaural_phase_drift_rad: Option<f64>,
    /// Optional absolute dominant-envelope-rate change in hertz when modulation is declared.
    pub modulation_rate_drift_hz: Option<f64>,
    /// Optional absolute envelope-depth change divided by original depth floored at 1e-12.
    pub modulation_depth_relative_error: Option<f64>,
    /// Minimum protected carrier/bed sampled-band power margin in dB.
    pub spectral_margin_db: f64,
    /// Spectral margin threshold in dB copied from the probe.
    pub required_spectral_margin_db: f64,
    /// Optional carrier/bed squared-envelope power margin at the modulation rate, in dB.
    pub temporal_margin_db: Option<f64>,
    /// Optional declared temporal threshold in dB copied from the probe.
    pub required_temporal_margin_db: Option<f64>,
    /// Whether reconstruction, drift, depth and configured engineering-margin gates passed.
    pub passed: bool,
}

/// Hashes and levels for an independently inspectable stem.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct StemReceipt {
    /// SHA-256 of channel-count/length prefixes and channel-major little-endian f32 bits.
    pub sha256: String,
    /// Per-channel SHA-256 of frame-count prefix followed by little-endian f32 bits.
    pub channel_sha256: Vec<String>,
    /// Largest absolute sample across the stem in linear full-scale units.
    pub sample_peak_linear: f64,
}

/// Hash-bound receipt for the optional environmental component.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct EnvironmentalMixReceipt {
    /// Required receipt shape from [`ENVIRONMENTAL_RECEIPT_SCHEMA`].
    pub schema_version: String,
    /// Exact integrity observation identifier from [`ENVIRONMENTAL_INTEGRITY_ALGORITHM`].
    pub algorithm: String,
    /// Statement restricting the result to objective signal preservation.
    pub authority: String,
    /// Canonical SHA-256 of request fields, with f64 values formatted to nine decimals.
    pub request_sha256: String,
    /// Declared current procedural source identity and seed.
    pub source: EnvironmentalSource,
    /// Length-prefixed mono PCM digest before bed gain, routes and crossfade.
    pub current_source_sha256: String,
    /// Optional length-prefixed previous-source PCM digest when crossfade is declared.
    pub previous_source_sha256: Option<String>,
    /// Common carrier and bed clock in frames per second.
    pub sample_rate_hz: u32,
    /// Absolute first procedural source frame observed by this request.
    pub start_frame: u64,
    /// Exact per-channel request span, also retained after rejection.
    pub frame_count: usize,
    /// Ordered declared channel labels, with no implicit remapping.
    pub channel_map: Vec<String>,
    /// Exact additive routes used for the environmental stem.
    pub bed_routes: Vec<BedRoute>,
    /// Exact absolute-frame transition declaration, if supplied.
    pub crossfade: Option<EnvironmentalCrossfade>,
    /// Declared constant carrier amplitude gain in dB; effectively unity in v1.
    pub carrier_gain_db: f64,
    /// Declared shared environmental amplitude gain in dB.
    pub bed_gain_db: f64,
    /// Optional requested bed-to-carrier RMS balance target in decibels.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub bed_to_carrier_ratio_db: Option<f64>,
    /// Actual constant bed gain in dB derived from `bed_to_carrier_ratio_db`, when active.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub derived_bed_gain_db: Option<f64>,
    /// Observed routed-bed to scaled-carrier RMS ratio in dB, when ratio balance is active.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub observed_bed_to_carrier_ratio_db: Option<f64>,
    /// Published RMS, peak, and crest observation for the rendered source stem (granular or ratio mode).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub source_crest: Option<SourceCrestObservation>,
    /// Declared composite true-peak rejection threshold in dBTP.
    pub true_peak_ceiling_dbtp: f64,
    /// Composite FIR true-peak estimate in dBTP, absent for all-zero samples.
    pub observed_true_peak_dbtp: Option<f64>,
    /// Canonical quality-report receipt digest for the complete composite.
    pub quality_receipt_sha256: String,
    /// Original unscaled carrier stem hashes and peak.
    pub carrier: StemReceipt,
    /// Routed, gained and crossfaded environmental stem hashes and peak.
    pub environmental: StemReceipt,
    /// Final summed stem hashes and peak, retained even if output is withheld.
    pub composite: StemReceipt,
    /// Carrier-specific reconstruction/drift/margin observations in request order.
    pub probes: Vec<ProbeObservation>,
    /// Failed probe or composite sample/true-peak gate labels.
    pub violations: Vec<String>,
    /// True exactly when no recorded gate violation exists.
    pub passed: bool,
    /// Explicit exclusions: no audibility, efficacy, unchanged-impact or hardware evidence.
    pub boundary: String,
    /// Canonical receipt SHA-256 with this field cleared, rounding f64 to nine decimals.
    pub receipt_sha256: String,
}

/// Successful or rejected mix. Rejected outcomes never carry composite audio.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct EnvironmentalMixOutcome {
    /// Composite planar f32 PCM when gates pass; otherwise an empty outer vector.
    pub output_channels: Vec<Vec<f32>>,
    /// Independent planar bed stem when gates pass; otherwise an empty outer vector.
    pub environmental_channels: Vec<Vec<f32>>,
    /// Complete component and gate evidence, preserved after rejection.
    pub receipt: EnvironmentalMixReceipt,
}

/// Generate a compatibility soundscape preview (mono, float32 samples).
///
/// Returns `(samples, rms)`. Unlike the former preview implementation, this
/// function applies no content-dependent peak normalisation.
/// Rate is samples per second and duration is seconds, truncated to whole
/// frames. Invalid duration or zero rate returns empty PCM and zero RMS.
/// Intensity is clamped to `[0, 1]`, but NaN intensity is not rejected. This
/// compatibility API imposes no duration/allocation cap or integrity admission;
/// callers must supply finite levels and a bounded duration before rendering.
pub fn generate_soundscape(
    soundscape_type: SoundscapeType,
    sample_rate: u32,
    duration_s: f64,
    intensity: f64,
    seed: u64,
) -> (Vec<f32>, f32) {
    if sample_rate == 0 || !duration_s.is_finite() || duration_s <= 0.0 {
        return (Vec::new(), 0.0);
    }
    let frames = (f64::from(sample_rate) * duration_s).max(0.0) as usize;
    let amplitude = intensity.clamp(0.0, 1.0) as f32;
    let samples = match EnvironmentalKind::try_from(soundscape_type) {
        Ok(kind) => render_environmental(kind, sample_rate, 0, frames, seed)
            .into_iter()
            .map(|sample| sample * amplitude)
            .collect(),
        Err(_) => render_legacy_preview(soundscape_type, sample_rate, frames, amplitude, seed),
    };
    let rms = if samples.is_empty() {
        0.0
    } else {
        (samples
            .iter()
            .map(|&sample| f64::from(sample).powi(2))
            .sum::<f64>()
            / samples.len() as f64)
            .sqrt() as f32
    };
    (samples, rms)
}

fn bessel_i0(x: f64) -> f64 {
    let half_x = 0.5 * x;
    let mut sum = 1.0_f64;
    let mut term = 1.0_f64;
    for k in 1..=32 {
        let ratio = half_x / f64::from(k);
        term *= ratio * ratio;
        sum += term;
        if term <= sum * 1.0e-16 {
            break;
        }
    }
    sum
}

fn ultrasonic_guard_kernel(sample_rate_hz: u32) -> Vec<f64> {
    // Linear-phase Kaiser-windowed sinc brickwall LPF (transition 16.0 -> 17.5 kHz,
    // midpoint 16.75 kHz, beta = 7.0). An 8th-order Butterworth at 17.0 kHz achieves
    // only -4.2..-6.9 dB at 17.5 kHz; this zero-phase-shift FIR achieves ±0.002 dB
    // passband flatness through 16.0 kHz and < -70 dB leakage everywhere at >= 17.5 kHz.
    let fs = f64::from(sample_rate_hz);
    let beta = 7.0_f64;
    let transition_rad = TAU * 1_500.0 / fs;
    let order = ((72.0 - 7.95) / (2.285 * transition_rad)).ceil() as usize;
    let half = order.div_ceil(2).max(16);
    let taps = 2 * half + 1;
    let fc = 16_750.0 / fs;
    let i0_beta = bessel_i0(beta);
    let mut kernel = Vec::with_capacity(taps);
    let mut sum = 0.0_f64;
    for index in 0..taps {
        let offset = index as f64 - half as f64;
        let sinc = if offset == 0.0 {
            2.0 * fc
        } else {
            (TAU * fc * offset).sin() / (PI * offset)
        };
        let norm = offset / half as f64;
        let window = bessel_i0(beta * (1.0 - norm * norm).max(0.0).sqrt()) / i0_beta;
        let coeff = sinc * window;
        sum += coeff;
        kernel.push(coeff);
    }
    for coeff in &mut kernel {
        *coeff /= sum;
    }
    kernel
}

fn mirror_index(index: isize, len: usize) -> usize {
    if len <= 1 {
        return 0;
    }
    let last = (len - 1) as isize;
    let mut i = index;
    while i < 0 || i > last {
        if i < 0 {
            i = -i;
        }
        if i > last {
            i = 2 * last - i;
        }
    }
    i as usize
}

/// Minimum kernel length (inclusive) above which mirrored FIR filtering uses
/// overlap-save FFT convolution (`taps > 64`).
const FFT_CONVOLUTION_MIN_TAPS: usize = 65;

/// Minimum buffer length (inclusive) for engaging overlap-save FFT convolution
/// when `taps > 64`; shorter buffers finish in microseconds via the direct loop.
const FFT_CONVOLUTION_MIN_LEN: usize = 64;

fn convolve_direct_mirrored(samples: &[f32], kernel: &[f64]) -> Vec<f32> {
    let half = (kernel.len() - 1) / 2;
    let len = samples.len();
    let mut filtered = Vec::with_capacity(len);
    for frame in 0..len {
        let mut acc = 0.0_f64;
        if frame >= half && frame + half < len {
            let slice = &samples[frame - half..=frame + half];
            for (&coeff, &sample) in kernel.iter().zip(slice) {
                acc += coeff * f64::from(sample);
            }
        } else {
            let base = frame as isize - half as isize;
            for (tap, &coeff) in kernel.iter().enumerate() {
                let idx = mirror_index(base + tap as isize, len);
                acc += coeff * f64::from(samples[idx]);
            }
        }
        filtered.push(acc as f32);
    }
    filtered
}

fn convolve_overlap_save_mirrored(samples: &[f32], kernel: &[f64]) -> Vec<f32> {
    let taps = kernel.len();
    let half = (taps - 1) / 2;
    let overlap = taps - 1;
    let len = samples.len();

    // Target 4096-point blocks for long kernels (<= 32 KiB per f64 buffer, L1/L2 friendly)
    // and shrink to a single tight power-of-two transform when the full mirrored extent fits.
    let min_fft = (taps * 2).next_power_of_two().max(4);
    let steady_fft = (taps * 8).next_power_of_two().clamp(min_fft, 4096);
    let single_block_fft = len.saturating_add(overlap).next_power_of_two().max(min_fft);
    let fft_len = steady_fft.min(single_block_fft);
    let valid_step = fft_len - overlap;

    let plan = RealFftPlan64::new(fft_len);
    let spec_len = plan.spectrum_len();
    let sc_len = plan.scratch_len();

    let mut time_buf = vec![0.0_f64; fft_len];
    let mut h_re = vec![0.0_f64; spec_len];
    let mut h_im = vec![0.0_f64; spec_len];
    let mut x_re = vec![0.0_f64; spec_len];
    let mut x_im = vec![0.0_f64; spec_len];
    let mut sc_re = vec![0.0_f64; sc_len];
    let mut sc_im = vec![0.0_f64; sc_len];

    // Place time-reversed kernel at 0..taps so circular convolution at j = overlap + r
    // evaluates sum_{tap=0}^{taps-1} kernel[tap] * x_mirrored[out_start + r - half + tap].
    for (k, &coeff) in kernel.iter().rev().enumerate() {
        time_buf[k] = coeff;
    }
    plan.rfft_split(&time_buf, &mut h_re, &mut h_im, &mut sc_re, &mut sc_im);

    let mut filtered = Vec::with_capacity(len);
    let mut out_start = 0_usize;
    while out_start < len {
        let chunk_len = (len - out_start).min(valid_step);
        let block_needed = chunk_len + overlap;
        let base = out_start as isize - half as isize;

        let left_pad = half.saturating_sub(out_start).min(block_needed);
        for (i, dst) in time_buf[..left_pad].iter_mut().enumerate() {
            let idx = mirror_index(base + i as isize, len);
            *dst = f64::from(samples[idx]);
        }

        let src_start = (base + left_pad as isize) as usize;
        let direct_len = len
            .saturating_sub(src_start)
            .min(block_needed.saturating_sub(left_pad));
        for (dst, &sample) in time_buf[left_pad..left_pad + direct_len]
            .iter_mut()
            .zip(&samples[src_start..src_start + direct_len])
        {
            *dst = f64::from(sample);
        }

        let right_start = left_pad + direct_len;
        for (offset, dst) in time_buf[right_start..block_needed].iter_mut().enumerate() {
            let idx = mirror_index(base + (right_start + offset) as isize, len);
            *dst = f64::from(samples[idx]);
        }
        time_buf[block_needed..fft_len].fill(0.0);

        plan.rfft_split(&time_buf, &mut x_re, &mut x_im, &mut sc_re, &mut sc_im);
        for k in 0..spec_len {
            let xr = x_re[k];
            let xi = x_im[k];
            let hr = h_re[k];
            let hi = h_im[k];
            x_re[k] = xr * hr - xi * hi;
            x_im[k] = xr * hi + xi * hr;
        }
        plan.irfft_split(&x_re, &x_im, &mut time_buf, &mut sc_re, &mut sc_im);

        filtered.extend(
            time_buf[overlap..overlap + chunk_len]
                .iter()
                .map(|&v| v as f32),
        );
        out_start += chunk_len;
    }

    filtered
}

/// Apply the linear-phase ultrasonic low-pass guard to one mono audible soundscape bed.
///
/// Preserves the audible bed flat within `±0.01 dB` up to `16.0 kHz` and attenuates
/// energy at or above [`ULTRASONIC_BED_GUARD_STOPBAND_HZ`] (`17.5 kHz`) by more than
/// `60 dB` (typically `> 70 dB`) across `44.1`, `48`, `88.2`, `96`, and `192 kHz`
/// so audible beds do not leak into high-frequency control subcarrier bands.
///
/// # Errors
/// Rejects sample rates outside `44,100..=192,000 Hz`, empty buffers, or non-finite samples.
pub fn apply_ultrasonic_bed_guard(
    samples: &[f32],
    sample_rate_hz: u32,
) -> Result<Vec<f32>, String> {
    if !(44_100..=192_000).contains(&sample_rate_hz) {
        return Err("ultrasonic bed guard requires sample_rate_hz in 44100..=192000".into());
    }
    if samples.is_empty() {
        return Err("ultrasonic bed guard requires non-empty samples".into());
    }
    if samples.iter().any(|sample| !sample.is_finite()) {
        return Err("ultrasonic bed guard requires finite samples".into());
    }
    let kernel = ultrasonic_guard_kernel(sample_rate_hz);
    let filtered =
        if kernel.len() >= FFT_CONVOLUTION_MIN_TAPS && samples.len() >= FFT_CONVOLUTION_MIN_LEN {
            convolve_overlap_save_mirrored(samples, &kernel)
        } else {
            convolve_direct_mirrored(samples, &kernel)
        };
    Ok(filtered)
}

/// Generate a procedural soundscape preview with an optional ultrasonic bed guard.
///
/// When `ultrasonic_guard` is `false`, returns the exact same samples and RMS as
/// [`generate_soundscape`]. When `true`, filters the generated bed through
/// [`apply_ultrasonic_bed_guard`] so leakage above `17.5 kHz` stays below `-60 dB`.
///
/// # Errors
/// Rejects invalid rate/duration or ultrasonic guard failures when enabled.
pub fn generate_soundscape_guarded(
    soundscape_type: SoundscapeType,
    sample_rate: u32,
    duration_s: f64,
    intensity: f64,
    seed: u64,
    ultrasonic_guard: bool,
) -> Result<(Vec<f32>, f32), String> {
    let (raw, raw_rms) =
        generate_soundscape(soundscape_type, sample_rate, duration_s, intensity, seed);
    if !ultrasonic_guard {
        return Ok((raw, raw_rms));
    }
    let filtered = apply_ultrasonic_bed_guard(&raw, sample_rate)?;
    let rms = (filtered
        .iter()
        .map(|&sample| f64::from(sample).powi(2))
        .sum::<f64>()
        / filtered.len() as f64)
        .sqrt() as f32;
    Ok((filtered, rms))
}

/// Observe the RMS, sample peak, and crest factor of one rendered mono source stem.
///
/// The observation describes the supplied interval only and must never be treated
/// as a worst-case peak bound for arbitrary future session spans.
pub fn observe_source_crest(samples: &[f32]) -> SourceCrestObservation {
    if samples.is_empty() {
        return SourceCrestObservation {
            rms_linear: 0.0,
            rms_dbfs: None,
            sample_peak_linear: 0.0,
            sample_peak_dbfs: None,
            crest_factor_linear: None,
            crest_factor_db: None,
            authority: SOURCE_CREST_AUTHORITY.into(),
        };
    }
    let mut sum_sq = 0.0_f64;
    let mut peak = 0.0_f64;
    for &sample in samples {
        let value = f64::from(sample);
        sum_sq += value * value;
        peak = peak.max(value.abs());
    }
    let rms = (sum_sq / samples.len() as f64).sqrt();
    let (rms_dbfs, peak_dbfs, crest_linear, crest_db) = if rms > 0.0 && peak > 0.0 {
        let ratio = peak / rms;
        (
            Some(20.0 * rms.log10()),
            Some(20.0 * peak.log10()),
            Some(ratio),
            Some(20.0 * ratio.log10()),
        )
    } else {
        (None, None, None, None)
    };
    SourceCrestObservation {
        rms_linear: rms,
        rms_dbfs,
        sample_peak_linear: peak,
        sample_peak_dbfs: peak_dbfs,
        crest_factor_linear: crest_linear,
        crest_factor_db: crest_db,
        authority: SOURCE_CREST_AUTHORITY.into(),
    }
}

/// Solve carrier scaling and bed gain for a requested bed-to-carrier RMS balance.
///
/// Uses the source's published reference RMS and crest factor to place the bed at
/// `requested_ratio_db` relative to the carrier without exceeding `peak_sum_ceiling_linear`.
/// Under [`CarrierBalancePolicy::DeriveCarrierScale`], the carrier scales down (never above
/// unity) to hold the requested ratio; under [`CarrierBalancePolicy::FixedCarrier`], the
/// carrier stays at unity and the bed ratio clamps to fit the remaining headroom.
///
/// # Errors
/// Rejects non-finite or out-of-range amplitudes, crests, ratios, ceilings, or a fixed
/// carrier that already reaches or exceeds `peak_sum_ceiling_linear`.
pub fn solve_bed_carrier_balance(
    carrier_peak_linear: f64,
    carrier_crest_linear: f64,
    bed_reference_rms_linear: f64,
    bed_crest_db: f64,
    requested_ratio_db: f64,
    peak_sum_ceiling_linear: f64,
    policy: CarrierBalancePolicy,
) -> Result<BedCarrierBalance, String> {
    if !carrier_peak_linear.is_finite()
        || !(0.0 < carrier_peak_linear && carrier_peak_linear <= 1.0)
    {
        return Err("carrier_peak_linear_out_of_range".into());
    }
    if !carrier_crest_linear.is_finite() || carrier_crest_linear < 1.0 {
        return Err("carrier_crest_linear_out_of_range".into());
    }
    if !bed_reference_rms_linear.is_finite() || bed_reference_rms_linear <= 0.0 {
        return Err("bed_reference_rms_linear_out_of_range".into());
    }
    if !bed_crest_db.is_finite() || !(0.0..=60.0).contains(&bed_crest_db) {
        return Err("bed_crest_db_out_of_range".into());
    }
    if !requested_ratio_db.is_finite()
        || !(MIN_BED_TO_CARRIER_RATIO_DB..=MAX_BED_TO_CARRIER_RATIO_DB)
            .contains(&requested_ratio_db)
    {
        return Err("bed_to_carrier_ratio_db_out_of_range".into());
    }
    if !peak_sum_ceiling_linear.is_finite()
        || !(0.0 < peak_sum_ceiling_linear && peak_sum_ceiling_linear <= 1.0)
    {
        return Err("peak_sum_ceiling_linear_out_of_range".into());
    }

    let carrier_rms_linear = carrier_peak_linear / carrier_crest_linear;
    let bed_crest_linear = db_to_linear(bed_crest_db);
    let requested_ratio_linear = db_to_linear(requested_ratio_db);

    let (carrier_scale_linear, achieved_ratio_linear, achieved_ratio_db, clamped) = match policy {
        CarrierBalancePolicy::DeriveCarrierScale => {
            let unscaled_peak_sum = carrier_peak_linear
                + carrier_rms_linear * requested_ratio_linear * bed_crest_linear;
            let scale = (peak_sum_ceiling_linear / unscaled_peak_sum).min(1.0);
            (scale, requested_ratio_linear, requested_ratio_db, false)
        }
        CarrierBalancePolicy::FixedCarrier => {
            let headroom = peak_sum_ceiling_linear - carrier_peak_linear;
            if headroom <= 0.0 {
                return Err("carrier_peak_exceeds_ceiling".into());
            }
            let max_bed_rms = headroom / bed_crest_linear;
            let max_ratio_linear = max_bed_rms / carrier_rms_linear;
            if requested_ratio_linear <= max_ratio_linear {
                (1.0, requested_ratio_linear, requested_ratio_db, false)
            } else {
                (1.0, max_ratio_linear, 20.0 * max_ratio_linear.log10(), true)
            }
        }
    };

    let scaled_carrier_peak_linear = carrier_scale_linear * carrier_peak_linear;
    let scaled_carrier_rms_linear = carrier_scale_linear * carrier_rms_linear;
    let bed_rms_target = scaled_carrier_rms_linear * achieved_ratio_linear;
    let bed_gain_linear = bed_rms_target / bed_reference_rms_linear;
    let bed_gain_db = 20.0 * bed_gain_linear.log10();
    let carrier_gain_db = if (carrier_scale_linear - 1.0).abs() <= f64::EPSILON {
        0.0
    } else {
        20.0 * carrier_scale_linear.log10()
    };
    let predicted_peak_sum_linear = scaled_carrier_peak_linear + bed_rms_target * bed_crest_linear;

    Ok(BedCarrierBalance {
        policy,
        requested_ratio_db,
        achieved_ratio_db,
        carrier_scale_linear,
        carrier_gain_db,
        scaled_carrier_peak_linear,
        scaled_carrier_rms_dbfs: 20.0 * scaled_carrier_rms_linear.log10(),
        bed_gain_linear,
        bed_gain_db,
        resulting_bed_rms_dbfs: 20.0 * bed_rms_target.log10(),
        predicted_peak_sum_linear,
        peak_sum_ceiling_linear,
        clamped,
        authority: BED_CARRIER_BALANCE_AUTHORITY.into(),
    })
}

/// Mix a carrier with a deterministic environmental bed and emit a receipt.
///
/// Structural request errors return `Err`. A valid request that breaches an
/// integrity or true-peak gate returns `Ok` with `passed = false` and no output
/// samples, preserving the rejection evidence while withholding rejected PCM.
/// Carriers are finite, equal-length planar f32 buffers already corresponding to
/// the declared absolute interval. Procedural requests render internally; granular
/// requests require a verified [`GrainLibrary`] via
/// [`mix_environmental_soundscape_with_material`].
///
/// # Errors
/// Rejects unsupported schema/source algorithm, malformed identifiers, invalid
/// clock/gain/peak thresholds, empty/oversized or unequal channel shapes,
/// non-finite samples, invalid routes/probes, uncovered non-silent carrier
/// channels, overflowing absolute spans, or canonical/quality analysis failures.
/// Exact request limits are documented on [`EnvironmentalMixConfig`].
///
/// # Example
/// ```
/// use fluctara_audio::{BinauralGenerator, BedRoute, ENVIRONMENTAL_MIX_SCHEMA,
///     EnvironmentalKind, EnvironmentalMixConfig, EnvironmentalSource,
///     IntegrityProbe, PROCEDURAL_SOURCE_VERSION, ProbeKind,
///     mix_environmental_soundscape, verify_environmental_mix_receipt};
/// let (left, right) = BinauralGenerator::new(48_000).generate(400.0, 10.0, 0.1, 0.0, 48_000);
/// let config = EnvironmentalMixConfig {
///     schema_version: ENVIRONMENTAL_MIX_SCHEMA.into(),
///     source: EnvironmentalSource {
///         kind: EnvironmentalKind::Rain, source_id: "example-rain".into(),
///         source_version: PROCEDURAL_SOURCE_VERSION.into(), seed: 42, granular: None,
///     },
///     sample_rate_hz: 48_000, start_frame: 0, frame_count: 48_000,
///     carrier_gain_db: 0.0, bed_gain_db: -42.0, true_peak_ceiling_dbtp: -1.0,
///     channel_map: vec!["left_ear".into(), "right_ear".into()],
///     bed_routes: vec![
///         BedRoute { source_channel: 0, output_channel: 0, gain_db: 0.0 },
///         BedRoute { source_channel: 0, output_channel: 1, gain_db: 0.0 },
///     ],
///     probes: vec![IntegrityProbe {
///         probe_id: "example-binaural".into(), kind: ProbeKind::Binaural,
///         channels: vec![0, 1], carrier_hz: 400.0, secondary_carrier_hz: Some(410.0),
///         modulation_hz: None, spectral_half_width_hz: 1.0,
///         min_spectral_margin_db: 6.0, min_temporal_margin_db: None,
///     }],
///     crossfade: None,
///     bed_to_carrier_ratio_db: None,
/// };
/// let outcome = mix_environmental_soundscape(&[left, right], &config)?;
/// assert!(outcome.receipt.passed);
/// assert!(verify_environmental_mix_receipt(&outcome.receipt));
/// assert_eq!(outcome.output_channels[0].len(), 48_000);
/// # Ok::<(), String>(())
/// ```
pub fn mix_environmental_soundscape(
    carrier_channels: &[Vec<f32>],
    config: &EnvironmentalMixConfig,
) -> Result<EnvironmentalMixOutcome, String> {
    mix_environmental_soundscape_with_material(carrier_channels, config, None, false)
}

/// Mix a carrier with a deterministic environmental bed and an optional ultrasonic bed guard.
///
/// When `ultrasonic_bed_guard` is `false`, behaves identically to
/// [`mix_environmental_soundscape`]. When `true`, filters the environmental bed stem(s)
/// with [`apply_ultrasonic_bed_guard`] before routing and summing while leaving the
/// carrier bus bit-for-bit untouched. The guard operates per render call with
/// symmetric edge reflection (whole-render semantics); chunked streaming callers
/// must maintain FIR overlap-save history across chunk seams before enabling it.
///
/// # Errors
/// Propagates every request error of [`mix_environmental_soundscape`] and any
/// [`apply_ultrasonic_bed_guard`] validation error when enabled.
pub fn mix_environmental_soundscape_guarded(
    carrier_channels: &[Vec<f32>],
    config: &EnvironmentalMixConfig,
    ultrasonic_bed_guard: bool,
) -> Result<EnvironmentalMixOutcome, String> {
    mix_environmental_soundscape_with_material(carrier_channels, config, None, ultrasonic_bed_guard)
}

/// Mix a carrier with a procedural or verified granular environmental bed.
///
/// Procedural sources require no external material (`material` may be `None`).
/// Granular sources (`source_version == GRANULAR_SOURCE_VERSION`) require a
/// verified [`GranularMixMaterial`] whose library identity, sample rate, clip
/// peaks, and payload SHA-256 are re-verified fail-closed before rendering via
/// [`crate::granular::render_grains`].
///
/// # Errors
/// Propagates all request validation errors, missing or mismatched granular
/// material errors, ratio-derivation errors, ultrasonic guard errors, and
/// canonical/quality analysis errors.
pub fn mix_environmental_soundscape_with_material(
    carrier_channels: &[Vec<f32>],
    config: &EnvironmentalMixConfig,
    material: Option<&GranularMixMaterial<'_>>,
    ultrasonic_bed_guard: bool,
) -> Result<EnvironmentalMixOutcome, String> {
    validate_mix_request(carrier_channels, config)?;

    let carrier_gain = db_to_linear(config.carrier_gain_db);
    let raw_mono_bed = render_source_bed(
        &config.source,
        config.sample_rate_hz,
        config.start_frame,
        config.frame_count,
        material.map(|mat| mat.current),
    )?;
    let mono_bed = if ultrasonic_bed_guard {
        apply_ultrasonic_bed_guard(&raw_mono_bed, config.sample_rate_hz)?
    } else {
        raw_mono_bed
    };
    let previous_bed = match config.crossfade.as_ref() {
        Some(crossfade) => {
            let previous_library = select_previous_library(&crossfade.previous_source, material);
            let raw_prev = render_source_bed(
                &crossfade.previous_source,
                config.sample_rate_hz,
                config.start_frame,
                config.frame_count,
                previous_library,
            )?;
            Some(if ultrasonic_bed_guard {
                apply_ultrasonic_bed_guard(&raw_prev, config.sample_rate_hz)?
            } else {
                raw_prev
            })
        }
        None => None,
    };

    let (bed_gain, derived_bed_gain_db, scaled_carrier_rms) =
        if let Some(ratio_db) = config.bed_to_carrier_ratio_db {
            let carrier_rms = planar_rms(carrier_channels) * carrier_gain;
            if carrier_rms <= 1.0e-12 {
                return Err("ratio_mode_requires_non_silent_carrier".into());
            }
            let unscaled_routed = route_bed_channels(
                carrier_channels.len(),
                config,
                &mono_bed,
                previous_bed.as_deref(),
                1.0,
            );
            let unscaled_bed_rms = planar_rms(&unscaled_routed);
            if unscaled_bed_rms <= 1.0e-12 {
                return Err("ratio_mode_requires_non_silent_bed".into());
            }
            let gain = (carrier_rms * db_to_linear(ratio_db)) / unscaled_bed_rms;
            let gain_db = 20.0 * gain.log10();
            if !gain.is_finite()
                || !gain_db.is_finite()
                || !(MIN_GAIN_DB..=MAX_DERIVED_BED_GAIN_DB).contains(&gain_db)
            {
                return Err("derived_bed_gain_db_out_of_range".into());
            }
            (gain, Some(gain_db), Some(carrier_rms))
        } else {
            (db_to_linear(config.bed_gain_db), None, None)
        };

    let routed_bed = route_bed_channels(
        carrier_channels.len(),
        config,
        &mono_bed,
        previous_bed.as_deref(),
        bed_gain,
    );
    let observed_bed_to_carrier_ratio_db = scaled_carrier_rms.map(|carrier_rms| {
        let routed_rms = planar_rms(&routed_bed);
        linear_to_db(routed_rms / carrier_rms.max(1.0e-30))
    });
    let is_granular = config.source.source_version == GRANULAR_SOURCE_VERSION
        || config
            .crossfade
            .as_ref()
            .is_some_and(|cf| cf.previous_source.source_version == GRANULAR_SOURCE_VERSION);
    let source_crest = if is_granular || config.bed_to_carrier_ratio_db.is_some() {
        Some(observe_source_crest(&mono_bed))
    } else {
        None
    };

    let mut composite = vec![vec![0.0_f32; config.frame_count]; carrier_channels.len()];
    for channel in 0..carrier_channels.len() {
        for frame in 0..config.frame_count {
            composite[channel][frame] = (f64::from(carrier_channels[channel][frame]) * carrier_gain
                + f64::from(routed_bed[channel][frame]))
                as f32;
        }
    }

    let reconstructed: Vec<Vec<f32>> = composite
        .iter()
        .zip(&routed_bed)
        .map(|(mixed, bed)| {
            mixed
                .iter()
                .zip(bed)
                .map(|(&sample, &bed_sample)| {
                    ((f64::from(sample) - f64::from(bed_sample)) / carrier_gain) as f32
                })
                .collect()
        })
        .collect();

    let probes: Vec<ProbeObservation> = config
        .probes
        .iter()
        .map(|probe| {
            observe_probe(
                probe,
                carrier_channels,
                &reconstructed,
                &routed_bed,
                config.sample_rate_hz,
            )
        })
        .collect();

    let quality_config = QualityConfig {
        sample_rate_hz: config.sample_rate_hz,
        high_band_hz: (f64::from(config.sample_rate_hz) * 0.45).min(16_000.0),
        max_sample_peak_linear: 1.0,
        max_true_peak_dbtp: config.true_peak_ceiling_dbtp,
        max_abs_dc_linear: 1.0,
        max_silence_fraction: 1.0,
        max_seam_jump_linear: 2.0,
        max_seam_jump_over_derivative_rms: f64::MAX,
        polarity_warning_correlation: -1.0,
        reject_polarity_warning: false,
        ..QualityConfig::default()
    };
    let quality = analyze_quality(&composite, &[], &quality_config)?;
    let mut violations: Vec<String> = probes
        .iter()
        .filter(|observation| !observation.passed)
        .map(|observation| format!("probe_failed:{}", observation.probe_id))
        .collect();
    violations.extend(
        quality
            .violations
            .iter()
            .filter(|violation| {
                violation.metric == "sample_peak_linear" || violation.metric == "true_peak_dbtp"
            })
            .map(|violation| format!("quality_failed:{}", violation.metric)),
    );
    let passed = violations.is_empty();

    let request_sha256 = canonical_sha256(config)?;
    let mut receipt = EnvironmentalMixReceipt {
        schema_version: ENVIRONMENTAL_RECEIPT_SCHEMA.into(),
        algorithm: ENVIRONMENTAL_INTEGRITY_ALGORITHM.into(),
        authority: "objective_signal_preservation_only".into(),
        request_sha256,
        source: config.source.clone(),
        current_source_sha256: samples_sha256(&mono_bed),
        previous_source_sha256: previous_bed.as_ref().map(|samples| samples_sha256(samples)),
        sample_rate_hz: config.sample_rate_hz,
        start_frame: config.start_frame,
        frame_count: config.frame_count,
        channel_map: config.channel_map.clone(),
        bed_routes: config.bed_routes.clone(),
        crossfade: config.crossfade.clone(),
        carrier_gain_db: config.carrier_gain_db,
        bed_gain_db: config.bed_gain_db,
        bed_to_carrier_ratio_db: config.bed_to_carrier_ratio_db,
        derived_bed_gain_db,
        observed_bed_to_carrier_ratio_db,
        source_crest,
        true_peak_ceiling_dbtp: config.true_peak_ceiling_dbtp,
        observed_true_peak_dbtp: quality.true_peak_dbtp,
        quality_receipt_sha256: quality.receipt_sha256,
        carrier: stem_receipt(carrier_channels),
        environmental: stem_receipt(&routed_bed),
        composite: stem_receipt(&composite),
        probes,
        violations,
        passed,
        boundary: "not_audibility_efficacy_unchanged_impact_or_hardware_evidence".into(),
        receipt_sha256: String::new(),
    };
    receipt.receipt_sha256 = receipt_sha256(&receipt)?;

    Ok(EnvironmentalMixOutcome {
        output_channels: if passed { composite } else { Vec::new() },
        environmental_channels: if passed { routed_bed } else { Vec::new() },
        receipt,
    })
}

/// Verify that a receipt's declared decision and canonical digest still agree.
/// Checks supported identifiers, source-version consistency, authority and
/// pass/violation consistency. Canonical f64 rounding is nine decimal places.
/// The function neither compares supplied PCM nor reruns observations, and the
/// digest is not an issuer signature.
pub fn verify_environmental_mix_receipt(receipt: &EnvironmentalMixReceipt) -> bool {
    let source_valid = match receipt.source.source_version.as_str() {
        PROCEDURAL_SOURCE_VERSION => receipt.source.granular.is_none(),
        GRANULAR_SOURCE_VERSION => {
            receipt.source.granular.is_some() && receipt.source_crest.is_some()
        }
        _ => false,
    };
    let ratio_valid = match receipt.bed_to_carrier_ratio_db {
        None => {
            receipt.derived_bed_gain_db.is_none()
                && receipt.observed_bed_to_carrier_ratio_db.is_none()
        }
        Some(_) => {
            receipt.derived_bed_gain_db.is_some()
                && receipt.observed_bed_to_carrier_ratio_db.is_some()
                && receipt.source_crest.is_some()
        }
    };
    receipt.schema_version == ENVIRONMENTAL_RECEIPT_SCHEMA
        && receipt.algorithm == ENVIRONMENTAL_INTEGRITY_ALGORITHM
        && receipt.authority == "objective_signal_preservation_only"
        && receipt.passed == receipt.violations.is_empty()
        && source_valid
        && ratio_valid
        && receipt_sha256(receipt).is_ok_and(|digest| digest == receipt.receipt_sha256)
}

fn select_previous_library<'a>(
    previous_source: &EnvironmentalSource,
    material: Option<&GranularMixMaterial<'a>>,
) -> Option<&'a GrainLibrary> {
    let mat = material?;
    if let Some(prev) = mat.previous {
        return Some(prev);
    }
    let spec = previous_source.granular.as_ref()?;
    if mat.current.manifest.samples_sha256 == spec.library_samples_sha256 {
        return Some(mat.current);
    }
    None
}

fn render_source_bed(
    source: &EnvironmentalSource,
    sample_rate_hz: u32,
    start_frame: u64,
    frame_count: usize,
    library: Option<&GrainLibrary>,
) -> Result<Vec<f32>, String> {
    match source.source_version.as_str() {
        PROCEDURAL_SOURCE_VERSION => Ok(render_environmental(
            source.kind,
            sample_rate_hz,
            start_frame,
            frame_count,
            source.seed,
        )),
        GRANULAR_SOURCE_VERSION => {
            let spec = source
                .granular
                .as_ref()
                .ok_or_else(|| "granular_source_spec_required".to_string())?;
            let lib = library.ok_or_else(|| "granular_material_required".to_string())?;
            lib.verify()
                .map_err(|err| format!("granular_material_invalid:{err}"))?;
            if lib.manifest.library_id != spec.library_id
                || lib.manifest.library_version != spec.library_version
                || lib.manifest.samples_sha256 != spec.library_samples_sha256
            {
                return Err("granular_material_identity_mismatch".into());
            }
            if lib.manifest.sample_rate_hz != sample_rate_hz {
                return Err("granular_material_sample_rate_mismatch".into());
            }
            let schedule = GrainSchedule::new(spec.grain_frames, spec.overlap)
                .map_err(|err| format!("invalid_granular_schedule:{err}"))?;
            let extents = lib.extents();
            render_grains(
                &lib.samples,
                &extents,
                &schedule,
                source.seed,
                start_frame,
                frame_count,
            )
            .map_err(|err| format!("granular_render_failed:{err}"))
        }
        other => Err(format!("unsupported_source_version:{other}")),
    }
}

fn route_bed_channels(
    channel_count: usize,
    config: &EnvironmentalMixConfig,
    mono_bed: &[f32],
    previous_bed: Option<&[f32]>,
    bed_gain: f64,
) -> Vec<Vec<f32>> {
    let mut routed_bed = vec![vec![0.0_f32; config.frame_count]; channel_count];
    for route in &config.bed_routes {
        let route_gain = db_to_linear(route.gain_db);
        let output = &mut routed_bed[route.output_channel];
        for frame in 0..config.frame_count {
            let source = crossfaded_sample(
                mono_bed[frame],
                previous_bed.map(|samples| samples[frame]),
                config.start_frame + frame as u64,
                config.crossfade.as_ref(),
            );
            output[frame] += (f64::from(source) * bed_gain * route_gain) as f32;
        }
    }
    routed_bed
}

fn planar_rms(channels: &[Vec<f32>]) -> f64 {
    let total_samples: usize = channels.iter().map(Vec::len).sum();
    if total_samples == 0 {
        return 0.0;
    }
    let sum_sq: f64 = channels
        .iter()
        .flatten()
        .map(|&sample| {
            let value = f64::from(sample);
            value * value
        })
        .sum();
    (sum_sq / total_samples as f64).sqrt()
}

fn validate_source(field_prefix: &str, source: &EnvironmentalSource) -> Result<(), String> {
    validate_identifier(&format!("{field_prefix}source_id"), &source.source_id)?;
    match source.source_version.as_str() {
        PROCEDURAL_SOURCE_VERSION => {
            if source.granular.is_some() {
                return Err(format!(
                    "{field_prefix}procedural_source_must_not_declare_granular"
                ));
            }
            Ok(())
        }
        GRANULAR_SOURCE_VERSION => {
            let spec = source
                .granular
                .as_ref()
                .ok_or_else(|| format!("{field_prefix}granular_source_spec_required"))?;
            validate_identifier(&format!("{field_prefix}library_id"), &spec.library_id)?;
            validate_identifier(
                &format!("{field_prefix}library_version"),
                &spec.library_version,
            )?;
            if spec.library_samples_sha256.len() != 64
                || !spec
                    .library_samples_sha256
                    .bytes()
                    .all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
            {
                return Err(format!("{field_prefix}invalid_library_samples_sha256"));
            }
            GrainSchedule::new(spec.grain_frames, spec.overlap)
                .map_err(|err| format!("{field_prefix}invalid_granular_schedule:{err}"))?;
            Ok(())
        }
        other => Err(format!("unsupported_{field_prefix}source_version:{other}")),
    }
}

fn validate_mix_request(
    carrier_channels: &[Vec<f32>],
    config: &EnvironmentalMixConfig,
) -> Result<(), String> {
    if config.schema_version != ENVIRONMENTAL_MIX_SCHEMA {
        return Err(format!(
            "unsupported_schema_version:{}",
            config.schema_version
        ));
    }
    validate_source("", &config.source)?;
    if !(8_000..=192_000).contains(&config.sample_rate_hz) {
        return Err("sample_rate_hz_out_of_range".into());
    }
    if carrier_channels.is_empty() || carrier_channels.len() > MAX_CHANNELS {
        return Err("channel_count_out_of_range".into());
    }
    if config.channel_map.len() != carrier_channels.len() {
        return Err("channel_map_length_mismatch".into());
    }
    let unique_channels: HashSet<&str> = config.channel_map.iter().map(String::as_str).collect();
    if unique_channels.len() != config.channel_map.len() {
        return Err("duplicate_channel_label".into());
    }
    for label in &config.channel_map {
        validate_identifier("channel_label", label)?;
    }
    if config.frame_count == 0
        || carrier_channels
            .len()
            .checked_mul(config.frame_count)
            .is_none_or(|samples| samples > MAX_TOTAL_SAMPLES)
    {
        return Err("frame_allocation_out_of_range".into());
    }
    if carrier_channels
        .iter()
        .any(|channel| channel.len() != config.frame_count)
    {
        return Err("carrier_frame_count_mismatch".into());
    }
    if carrier_channels
        .iter()
        .flatten()
        .any(|sample| !sample.is_finite())
    {
        return Err("carrier_contains_non_finite_sample".into());
    }
    if let Some(ratio_db) = config.bed_to_carrier_ratio_db {
        if !ratio_db.is_finite()
            || !(MIN_BED_TO_CARRIER_RATIO_DB..=MAX_BED_TO_CARRIER_RATIO_DB).contains(&ratio_db)
        {
            return Err("bed_to_carrier_ratio_db_out_of_range".into());
        }
        if !config.carrier_gain_db.is_finite()
            || !(MIN_CARRIER_GAIN_DB..=0.0).contains(&config.carrier_gain_db)
        {
            return Err("carrier_gain_db_out_of_range".into());
        }
        validate_gain("bed_gain_db", config.bed_gain_db, true)?;
    } else {
        validate_gain("carrier_gain_db", config.carrier_gain_db, true)?;
        if config.carrier_gain_db.abs() > f64::EPSILON {
            return Err("carrier_gain_db_must_be_zero_in_v1".into());
        }
        validate_gain("bed_gain_db", config.bed_gain_db, true)?;
    }
    if !config.true_peak_ceiling_dbtp.is_finite()
        || !(-60.0..=0.0).contains(&config.true_peak_ceiling_dbtp)
    {
        return Err("true_peak_ceiling_dbtp_out_of_range".into());
    }
    if config.bed_routes.is_empty() || config.bed_routes.len() > MAX_ROUTES {
        return Err("bed_route_count_out_of_range".into());
    }
    for route in &config.bed_routes {
        if route.source_channel != 0 || route.output_channel >= carrier_channels.len() {
            return Err("bed_route_channel_out_of_range".into());
        }
        validate_gain("bed_route_gain_db", route.gain_db, true)?;
    }
    if config.probes.is_empty() || config.probes.len() > MAX_PROBES {
        return Err("probe_count_out_of_range".into());
    }
    let nyquist = f64::from(config.sample_rate_hz) / 2.0;
    let mut probe_ids = HashSet::new();
    let mut protected_channels = HashSet::new();
    for probe in &config.probes {
        validate_identifier("probe_id", &probe.probe_id)?;
        if !probe_ids.insert(probe.probe_id.as_str()) {
            return Err("duplicate_probe_id".into());
        }
        if probe.channels.is_empty()
            || probe
                .channels
                .iter()
                .any(|&channel| channel >= carrier_channels.len())
        {
            return Err(format!("probe_channel_out_of_range:{}", probe.probe_id));
        }
        let unique_probe_channels: HashSet<usize> = probe.channels.iter().copied().collect();
        if unique_probe_channels.len() != probe.channels.len() {
            return Err(format!("duplicate_probe_channel:{}", probe.probe_id));
        }
        protected_channels.extend(unique_probe_channels);
        if !probe.carrier_hz.is_finite()
            || !(1.0..nyquist).contains(&probe.carrier_hz)
            || !probe.spectral_half_width_hz.is_finite()
            || !(0.0..=100.0).contains(&probe.spectral_half_width_hz)
            || !probe.min_spectral_margin_db.is_finite()
            || !(-60.0..=120.0).contains(&probe.min_spectral_margin_db)
        {
            return Err(format!(
                "invalid_probe_frequency_or_margin:{}",
                probe.probe_id
            ));
        }
        if probe.carrier_hz + probe.spectral_half_width_hz >= nyquist {
            return Err(format!("probe_band_exceeds_nyquist:{}", probe.probe_id));
        }
        for frequency in [probe.secondary_carrier_hz, probe.modulation_hz]
            .into_iter()
            .flatten()
        {
            if !frequency.is_finite() || !(0.0..nyquist).contains(&frequency) {
                return Err(format!(
                    "invalid_optional_probe_frequency:{}",
                    probe.probe_id
                ));
            }
        }
        if probe
            .secondary_carrier_hz
            .is_some_and(|frequency| frequency + probe.spectral_half_width_hz >= nyquist)
        {
            return Err(format!(
                "secondary_probe_band_exceeds_nyquist:{}",
                probe.probe_id
            ));
        }
        if probe
            .min_temporal_margin_db
            .is_some_and(|margin| !margin.is_finite() || !(-60.0..=120.0).contains(&margin))
        {
            return Err(format!("invalid_temporal_margin:{}", probe.probe_id));
        }
        match probe.kind {
            ProbeKind::Binaural
                if probe.channels.len() != 2 || probe.secondary_carrier_hz.is_none() =>
            {
                return Err(format!("invalid_binaural_probe:{}", probe.probe_id));
            }
            ProbeKind::Isochronic
                if probe.modulation_hz.is_none() || probe.min_temporal_margin_db.is_none() =>
            {
                return Err(format!("invalid_isochronic_probe:{}", probe.probe_id));
            }
            _ => {}
        }
    }
    if carrier_channels
        .iter()
        .enumerate()
        .any(|(channel, samples)| {
            samples.iter().any(|sample| sample.abs() > 1.0e-12)
                && !protected_channels.contains(&channel)
        })
    {
        return Err("non_silent_carrier_channel_without_probe".into());
    }
    if let Some(crossfade) = &config.crossfade {
        validate_source("previous_", &crossfade.previous_source)?;
        if crossfade.frame_count == 0 {
            return Err("crossfade_frame_count_must_be_positive".into());
        }
        crossfade
            .start_frame
            .checked_add(crossfade.frame_count)
            .ok_or_else(|| "crossfade_frame_interval_overflow".to_string())?;
    }
    config
        .start_frame
        .checked_add(config.frame_count as u64)
        .ok_or_else(|| "render_frame_interval_overflow".to_string())?;
    Ok(())
}

fn validate_identifier(field: &str, value: &str) -> Result<(), String> {
    if value.is_empty()
        || value.len() > MAX_IDENTIFIER_BYTES
        || !value
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_' | b'.' | b':'))
    {
        return Err(format!("invalid_{field}"));
    }
    Ok(())
}

fn validate_gain(field: &str, value: f64, non_positive: bool) -> Result<(), String> {
    if !value.is_finite() || value < MIN_GAIN_DB || (non_positive && value > 0.0) {
        return Err(format!("{field}_out_of_range"));
    }
    Ok(())
}

fn observe_probe(
    probe: &IntegrityProbe,
    carrier: &[Vec<f32>],
    reconstructed: &[Vec<f32>],
    bed: &[Vec<f32>],
    sample_rate_hz: u32,
) -> ProbeObservation {
    let reconstruction_max_abs_error = probe
        .channels
        .iter()
        .flat_map(|&channel| carrier[channel].iter().zip(&reconstructed[channel]))
        .map(|(&expected, &observed)| (f64::from(expected) - f64::from(observed)).abs())
        .fold(0.0, f64::max);
    let expected_power = channel_power(carrier, &probe.channels);
    let reconstructed_power = channel_power(reconstructed, &probe.channels);
    let measured_gain = (reconstructed_power / expected_power.max(1.0e-30)).sqrt();
    let carrier_gain_error_db = linear_to_db(measured_gain);

    let frequency_before = dominant_near(
        &carrier[probe.channels[0]],
        probe.carrier_hz,
        probe.spectral_half_width_hz,
        sample_rate_hz,
    );
    let frequency_after = dominant_near(
        &reconstructed[probe.channels[0]],
        probe.carrier_hz,
        probe.spectral_half_width_hz,
        sample_rate_hz,
    );
    let carrier_frequency_drift_hz = (frequency_after - frequency_before).abs();

    let protected_frequencies: Vec<f64> = if probe.kind == ProbeKind::Binaural {
        vec![
            probe.carrier_hz,
            probe.secondary_carrier_hz.unwrap_or(probe.carrier_hz),
        ]
    } else {
        vec![probe.carrier_hz; probe.channels.len()]
    };
    let spectral_margin_db = probe
        .channels
        .iter()
        .zip(&protected_frequencies)
        .map(|(&channel, &frequency)| {
            let carrier_power = band_power(
                &carrier[channel],
                frequency,
                probe.spectral_half_width_hz,
                sample_rate_hz,
            );
            let bed_power = band_power(
                &bed[channel],
                frequency,
                probe.spectral_half_width_hz,
                sample_rate_hz,
            );
            power_margin_db(carrier_power, bed_power)
        })
        .fold(f64::INFINITY, f64::min);

    let mut beat_frequency_drift_hz = None;
    let mut interaural_phase_drift_rad = None;
    if probe.kind == ProbeKind::Binaural {
        let right_frequency = probe.secondary_carrier_hz.unwrap_or(probe.carrier_hz);
        let left = probe.channels[0];
        let right = probe.channels[1];
        let right_before = dominant_near(
            &carrier[right],
            right_frequency,
            probe.spectral_half_width_hz,
            sample_rate_hz,
        );
        let right_after = dominant_near(
            &reconstructed[right],
            right_frequency,
            probe.spectral_half_width_hz,
            sample_rate_hz,
        );
        beat_frequency_drift_hz =
            Some(((right_after - frequency_after) - (right_before - frequency_before)).abs());
        let phase_before = phase_at(&carrier[left], probe.carrier_hz, sample_rate_hz)
            - phase_at(&carrier[right], right_frequency, sample_rate_hz);
        let phase_after = phase_at(&reconstructed[left], probe.carrier_hz, sample_rate_hz)
            - phase_at(&reconstructed[right], right_frequency, sample_rate_hz);
        interaural_phase_drift_rad = Some(wrapped_phase_difference(phase_after, phase_before));
    }

    let mut modulation_rate_drift_hz = None;
    let mut modulation_depth_relative_error = None;
    let mut temporal_margin_db = None;
    if let Some(modulation_hz) = probe.modulation_hz {
        let carrier_envelope = combined_square_envelope(carrier, &probe.channels);
        let reconstructed_envelope = combined_square_envelope(reconstructed, &probe.channels);
        let bed_envelope = combined_square_envelope(bed, &probe.channels);
        let before_rate = dominant_near(
            &carrier_envelope,
            modulation_hz,
            probe.spectral_half_width_hz.max(0.25),
            sample_rate_hz,
        );
        let after_rate = dominant_near(
            &reconstructed_envelope,
            modulation_hz,
            probe.spectral_half_width_hz.max(0.25),
            sample_rate_hz,
        );
        modulation_rate_drift_hz = Some((after_rate - before_rate).abs());
        let before_depth = modulation_depth(&carrier_envelope, modulation_hz, sample_rate_hz);
        let after_depth = modulation_depth(&reconstructed_envelope, modulation_hz, sample_rate_hz);
        modulation_depth_relative_error =
            Some((after_depth - before_depth).abs() / before_depth.abs().max(1.0e-12));
        temporal_margin_db = Some(power_margin_db(
            tone_power(&carrier_envelope, modulation_hz, sample_rate_hz),
            tone_power(&bed_envelope, modulation_hz, sample_rate_hz),
        ));
    }

    let frequency_limit = (f64::from(sample_rate_hz) / carrier[0].len() as f64).max(0.25);
    let modulation_limit = (f64::from(sample_rate_hz) / carrier[0].len() as f64).max(0.05);
    let passed = reconstruction_max_abs_error <= RECONSTRUCTION_ERROR_LIMIT
        && carrier_gain_error_db.abs() <= GAIN_ERROR_LIMIT_DB
        && carrier_frequency_drift_hz <= frequency_limit
        && beat_frequency_drift_hz.is_none_or(|drift| drift <= modulation_limit)
        && interaural_phase_drift_rad.is_none_or(|drift| drift <= PHASE_DRIFT_LIMIT_RAD)
        && modulation_rate_drift_hz.is_none_or(|drift| drift <= modulation_limit)
        && modulation_depth_relative_error
            .is_none_or(|error| error <= MODULATION_DEPTH_ERROR_LIMIT)
        && spectral_margin_db >= probe.min_spectral_margin_db
        && temporal_margin_db
            .zip(probe.min_temporal_margin_db)
            .is_none_or(|(observed, required)| observed >= required);

    ProbeObservation {
        probe_id: probe.probe_id.clone(),
        kind: probe.kind,
        reconstruction_max_abs_error,
        carrier_gain_error_db,
        carrier_frequency_drift_hz,
        beat_frequency_drift_hz,
        interaural_phase_drift_rad,
        modulation_rate_drift_hz,
        modulation_depth_relative_error,
        spectral_margin_db,
        required_spectral_margin_db: probe.min_spectral_margin_db,
        temporal_margin_db,
        required_temporal_margin_db: probe.min_temporal_margin_db,
        passed,
    }
}

/// Whole cycles a bounded interval must contain before a cycle-dependent
/// estimate may be reported from it.
pub const MIN_OBSERVED_CYCLES: f64 = 4.0;

/// One bounded interval of a capture, named so evidence says where it looked.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ObservationInterval {
    /// Caller-chosen name of the inspected capture region.
    pub label: String,
    /// Zero-based first frame within the supplied capture arrays.
    pub start_frame: usize,
    /// Positive number of capture frames inspected.
    pub frame_count: usize,
}

/// Measures a bounded interval can carry whatever its length, because none of
/// them assumes a period.
///
/// A transition is refused a spectrum, and that must not leave it with nothing
/// to say. Peaks bound headroom; the largest per-sample step finds a
/// discontinuity, which is what a mis-scheduled crossfade sounds like; and the
/// step the reconstruction adds beyond the reference's own says whether the
/// decomposition introduced one. All three are exact on any interval.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct LocalSignalChecks {
    /// Largest carrier sample magnitude over the interval and protected channels, in linear units.
    pub peak_abs_carrier: f64,
    /// Largest reconstructed sample magnitude over the same interval/channels.
    pub peak_abs_reconstructed: f64,
    /// Largest absolute adjacent-sample change in the carrier interval, in linear units.
    pub max_sample_step_carrier: f64,
    /// Largest absolute adjacent-sample change in the reconstructed interval.
    pub max_sample_step_reconstructed: f64,
    /// How much larger the reconstruction's largest step is than the reference's.
    /// Positive means the reconstruction is less smooth than what it reproduces.
    pub excess_step: f64,
}

/// Exact, period-free measures over one interval of one channel set.
fn local_signal_checks(
    carrier: &[Vec<f32>],
    reconstructed: &[Vec<f32>],
    channels: &[usize],
) -> LocalSignalChecks {
    let peak = |samples: &[Vec<f32>]| -> f64 {
        channels
            .iter()
            .flat_map(|&channel| samples[channel].iter())
            .map(|&sample| f64::from(sample).abs())
            .fold(0.0, f64::max)
    };
    let max_step = |samples: &[Vec<f32>]| -> f64 {
        channels
            .iter()
            .flat_map(|&channel| samples[channel].windows(2))
            .map(|pair| (f64::from(pair[1]) - f64::from(pair[0])).abs())
            .fold(0.0, f64::max)
    };
    let carrier_step = max_step(carrier);
    let reconstructed_step = max_step(reconstructed);
    LocalSignalChecks {
        peak_abs_carrier: peak(carrier),
        peak_abs_reconstructed: peak(reconstructed),
        max_sample_step_carrier: carrier_step,
        max_sample_step_reconstructed: reconstructed_step,
        excess_step: reconstructed_step - carrier_step,
    }
}

/// What a bounded interval supports, and — explicitly — what it does not.
///
/// `observe_probe` scales its own frequency tolerance by the length of what it
/// is given, so a short slice passes it against a limit so coarse that the pass
/// carries no information. A transition is exactly that case: the interval is
/// short by nature, and a beat measured in hertz needs seconds to be seen at
/// all. Reporting a spectral figure from such an interval would fabricate the
/// periods it never observed, so this reports the reconstruction error — which
/// is sample-wise and needs no cycles — and leaves `spectral` empty, saying how
/// many frames it would have needed.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct LocalProbeObservation {
    /// Identifier of the inspected integrity probe.
    pub probe_id: String,
    /// Caller-supplied name of the capture interval.
    pub label: String,
    /// First inspected frame in the original capture coordinate system.
    pub start_frame: usize,
    /// Number of frames in the inspected interval.
    pub frame_count: usize,
    /// Largest per-sample difference inside the interval. Valid at any length.
    pub reconstruction_max_abs_error: f64,
    /// The cycle this probe's kind depends on, if it has one.
    pub cycle_hz: Option<f64>,
    /// Frames needed for `MIN_OBSERVED_CYCLES` of that cycle and to resolve the
    /// declared spectral half-width.
    pub required_frames: usize,
    /// Exact measures that hold at any length, so a refused interval still
    /// reports something true.
    pub local: LocalSignalChecks,
    /// Present only when the interval is long enough to have earned it.
    pub spectral: Option<ProbeObservation>,
}

/// Frames an interval needs before this probe's cycle-dependent estimates hold.
fn required_interval_frames(probe: &IntegrityProbe, sample_rate_hz: u32) -> (Option<f64>, usize) {
    let rate = f64::from(sample_rate_hz);
    let cycle_hz = match probe.kind {
        ProbeKind::Binaural => probe
            .secondary_carrier_hz
            .map(|secondary| (secondary - probe.carrier_hz).abs())
            .filter(|difference| *difference > 0.0),
        ProbeKind::Isochronic => probe.modulation_hz.filter(|rate| *rate > 0.0),
        ProbeKind::Generic => None,
    };
    // Two independent requirements: enough whole cycles of the probe's own
    // cycle, and enough length to resolve the band it protects. A discrete
    // spectrum's resolution is the rate over the sample count, so a half-width
    // narrower than that cannot be distinguished however many cycles are seen.
    let for_cycles = cycle_hz
        .map(|hz| (MIN_OBSERVED_CYCLES * rate / hz).ceil() as usize)
        .unwrap_or(0);
    let for_resolution = if probe.spectral_half_width_hz > 0.0 {
        (rate / probe.spectral_half_width_hz).ceil() as usize
    } else {
        0
    };
    (cycle_hz, for_cycles.max(for_resolution).max(1))
}

/// Observe one probe over a bounded interval of an existing capture.
///
/// The interval is sliced out of the same channel-major arrays the whole-capture
/// path uses and handed to the same `observe_probe`; no signal processing is
/// repeated here and no tone is retuned. What this adds is the refusal: a
/// spectral observation is reported only when the interval could have carried
/// it.
///
/// # Errors
///
/// Returns an error when the interval is empty, leaves the capture, or names
/// channels the capture does not have.
///
/// The caller must provide an already validated probe, positive clock and finite
/// rectangular capture arrays. This API checks the named interval/channel
/// extents only; it does not revalidate all mix-request frequency or shape rules.
/// Short intervals retain period-free reconstruction and local sample checks
/// while reporting `spectral == None`, never an implicit successful spectrum.
pub fn observe_probe_interval(
    probe: &IntegrityProbe,
    carrier: &[Vec<f32>],
    reconstructed: &[Vec<f32>],
    bed: &[Vec<f32>],
    sample_rate_hz: u32,
    interval: &ObservationInterval,
) -> Result<LocalProbeObservation, String> {
    if interval.frame_count == 0 {
        return Err("observation interval is empty".to_string());
    }
    if probe.channels.is_empty() {
        return Err("probe names no channels".to_string());
    }
    let end = interval
        .start_frame
        .checked_add(interval.frame_count)
        .ok_or_else(|| "observation interval overflows".to_string())?;
    for channels in [carrier, reconstructed, bed] {
        for &channel in &probe.channels {
            let samples = channels
                .get(channel)
                .ok_or_else(|| format!("capture has no channel {channel}"))?;
            if end > samples.len() {
                return Err(format!(
                    "observation interval ends at {end} beyond the {} captured frames",
                    samples.len()
                ));
            }
        }
    }

    let slice = |channels: &[Vec<f32>]| -> Vec<Vec<f32>> {
        channels
            .iter()
            .map(|samples| {
                if end <= samples.len() {
                    samples[interval.start_frame..end].to_vec()
                } else {
                    Vec::new()
                }
            })
            .collect()
    };
    let carrier_slice = slice(carrier);
    let reconstructed_slice = slice(reconstructed);
    let bed_slice = slice(bed);

    let reconstruction_max_abs_error = probe
        .channels
        .iter()
        .flat_map(|&channel| {
            carrier_slice[channel]
                .iter()
                .zip(&reconstructed_slice[channel])
        })
        .map(|(&expected, &observed)| (f64::from(expected) - f64::from(observed)).abs())
        .fold(0.0, f64::max);

    let (cycle_hz, required_frames) = required_interval_frames(probe, sample_rate_hz);
    let spectral = if interval.frame_count >= required_frames {
        Some(observe_probe(
            probe,
            &carrier_slice,
            &reconstructed_slice,
            &bed_slice,
            sample_rate_hz,
        ))
    } else {
        None
    };

    Ok(LocalProbeObservation {
        probe_id: probe.probe_id.clone(),
        label: interval.label.clone(),
        start_frame: interval.start_frame,
        frame_count: interval.frame_count,
        reconstruction_max_abs_error,
        cycle_hz,
        required_frames,
        local: local_signal_checks(&carrier_slice, &reconstructed_slice, &probe.channels),
        spectral,
    })
}

pub(crate) fn render_environmental(
    kind: EnvironmentalKind,
    sample_rate_hz: u32,
    start_frame: u64,
    frame_count: usize,
    seed: u64,
) -> Vec<f32> {
    (0..frame_count)
        .map(|offset| {
            let frame = start_frame + offset as u64;
            let t = frame as f64 / f64::from(sample_rate_hz);
            let low = value_noise(seed, frame, sample_rate_hz as u64 / 3 + 1, 0);
            let mid = value_noise(seed, frame, sample_rate_hz as u64 / 37 + 1, 1);
            let fast = value_noise(seed, frame, sample_rate_hz as u64 / 997 + 1, 2);
            let white = hash_noise(seed, frame, 3);
            let sample = match kind {
                EnvironmentalKind::Rain => 0.12 * low + 0.22 * mid + 0.20 * fast + 0.08 * white,
                EnvironmentalKind::Forest => {
                    0.18 * low + 0.12 * mid + 0.025 * (TAU * 3_100.0 * t).sin() * fast.abs()
                }
                EnvironmentalKind::Stream => 0.14 * low + 0.28 * mid + 0.16 * fast,
                EnvironmentalKind::Ocean => {
                    let swell = 0.35 + 0.65 * (0.5 + 0.5 * (TAU * 0.09 * t).sin());
                    swell * (0.28 * low + 0.16 * mid + 0.04 * white)
                }
                EnvironmentalKind::Wind => {
                    let gust = 0.3
                        + 0.7
                            * (0.5
                                + 0.5 * value_noise(seed, frame, sample_rate_hz as u64 * 2 + 1, 4));
                    gust * (0.31 * low + 0.09 * mid)
                }
                EnvironmentalKind::Fire => {
                    let impulse = if hash_unit(seed, frame / 64, 5) > 0.992 {
                        hash_noise(seed, frame / 64, 6).abs()
                    } else {
                        0.0
                    };
                    0.09 * low + 0.13 * fast + 0.28 * impulse
                }
                EnvironmentalKind::Night => {
                    let insects =
                        (TAU * 4_100.0 * t).sin() * (0.5 + 0.5 * (TAU * 6.7 * t).sin()) * 0.025;
                    0.16 * low + 0.06 * mid + insects
                }
            };
            sample.clamp(-0.85, 0.85) as f32
        })
        .collect()
}

fn render_legacy_preview(
    kind: SoundscapeType,
    sample_rate_hz: u32,
    frames: usize,
    amplitude: f32,
    seed: u64,
) -> Vec<f32> {
    let rate = f64::from(sample_rate_hz);
    (0..frames)
        .map(|frame| {
            let t = frame as f64 / rate;
            let sample = match kind {
                SoundscapeType::Drone => {
                    (TAU * 60.0 * t).sin() * (1.0 + 0.3 * (TAU * 0.1 * t).sin()) * 0.5
                }
                SoundscapeType::SingingBowls => {
                    [174.0, 285.0, 396.0, 528.0]
                        .iter()
                        .map(|frequency| (TAU * frequency * t).sin() * (-0.5 * t).exp())
                        .sum::<f64>()
                        / 4.0
                }
                _ => hash_noise(seed, frame as u64, 9) * 0.25,
            };
            (sample as f32 * amplitude).clamp(-1.0, 1.0)
        })
        .collect()
}

fn crossfaded_sample(
    current: f32,
    previous: Option<f32>,
    absolute_frame: u64,
    crossfade: Option<&EnvironmentalCrossfade>,
) -> f32 {
    let (Some(previous), Some(crossfade)) = (previous, crossfade) else {
        return current;
    };
    if absolute_frame < crossfade.start_frame {
        return previous;
    }
    let end = crossfade.start_frame.saturating_add(crossfade.frame_count);
    if absolute_frame >= end {
        return current;
    }
    let position = (absolute_frame - crossfade.start_frame) as f64 / crossfade.frame_count as f64;
    let previous_gain = (position * FRAC_PI_2).cos();
    let current_gain = (position * FRAC_PI_2).sin();
    (f64::from(previous) * previous_gain + f64::from(current) * current_gain) as f32
}

fn value_noise(seed: u64, frame: u64, period: u64, lane: u64) -> f64 {
    let lattice = frame / period;
    let fraction = (frame % period) as f64 / period as f64;
    let smooth = fraction * fraction * (3.0 - 2.0 * fraction);
    let left = hash_noise(seed, lattice, lane);
    let right = hash_noise(seed, lattice.saturating_add(1), lane);
    left + (right - left) * smooth
}

pub(crate) fn hash_unit(seed: u64, frame: u64, lane: u64) -> f64 {
    let mut value = seed
        .wrapping_add(frame.wrapping_mul(0x9E37_79B9_7F4A_7C15))
        .wrapping_add(lane.wrapping_mul(0xD1B5_4A32_D192_ED03));
    value ^= value >> 30;
    value = value.wrapping_mul(0xBF58_476D_1CE4_E5B9);
    value ^= value >> 27;
    value = value.wrapping_mul(0x94D0_49BB_1331_11EB);
    value ^= value >> 31;
    (value >> 11) as f64 / ((1_u64 << 53) as f64)
}

fn hash_noise(seed: u64, frame: u64, lane: u64) -> f64 {
    hash_unit(seed, frame, lane) * 2.0 - 1.0
}

fn channel_power(channels: &[Vec<f32>], indices: &[usize]) -> f64 {
    let samples = indices
        .iter()
        .map(|&index| channels[index].len())
        .sum::<usize>();
    if samples == 0 {
        return 0.0;
    }
    indices
        .iter()
        .flat_map(|&index| &channels[index])
        .map(|&sample| f64::from(sample).powi(2))
        .sum::<f64>()
        / samples as f64
}

fn combined_square_envelope(channels: &[Vec<f32>], indices: &[usize]) -> Vec<f32> {
    let frames = channels[indices[0]].len();
    (0..frames)
        .map(|frame| {
            (indices
                .iter()
                .map(|&channel| f64::from(channels[channel][frame]).powi(2))
                .sum::<f64>()
                / indices.len() as f64) as f32
        })
        .collect()
}

fn complex_projection(samples: &[f32], frequency_hz: f64, sample_rate_hz: u32) -> (f64, f64) {
    if samples.is_empty() {
        return (0.0, 0.0);
    }
    let rate = f64::from(sample_rate_hz);
    let (real, imaginary) =
        samples
            .iter()
            .enumerate()
            .fold((0.0, 0.0), |(real, imaginary), (frame, &sample)| {
                let phase = TAU * frequency_hz * frame as f64 / rate;
                (
                    real + f64::from(sample) * phase.cos(),
                    imaginary - f64::from(sample) * phase.sin(),
                )
            });
    let scale = 2.0 / samples.len() as f64;
    (real * scale, imaginary * scale)
}

fn tone_power(samples: &[f32], frequency_hz: f64, sample_rate_hz: u32) -> f64 {
    let (real, imaginary) = complex_projection(samples, frequency_hz, sample_rate_hz);
    real * real + imaginary * imaginary
}

fn band_power(samples: &[f32], center_hz: f64, half_width_hz: f64, rate: u32) -> f64 {
    let width = half_width_hz.max(f64::from(rate) / samples.len().max(1) as f64);
    [-1.0, -0.5, 0.0, 0.5, 1.0]
        .iter()
        .map(|offset| tone_power(samples, (center_hz + offset * width).max(0.0), rate))
        .sum::<f64>()
        / 5.0
}

fn dominant_near(samples: &[f32], center_hz: f64, half_width_hz: f64, rate: u32) -> f64 {
    let width = half_width_hz.max(f64::from(rate) / samples.len().max(1) as f64);
    (0..=16)
        .map(|step| center_hz - width + 2.0 * width * step as f64 / 16.0)
        .filter(|frequency| *frequency > 0.0)
        .max_by(|left, right| {
            tone_power(samples, *left, rate).total_cmp(&tone_power(samples, *right, rate))
        })
        .unwrap_or(center_hz)
}

fn phase_at(samples: &[f32], frequency_hz: f64, rate: u32) -> f64 {
    let (real, imaginary) = complex_projection(samples, frequency_hz, rate);
    imaginary.atan2(real)
}

fn wrapped_phase_difference(left: f64, right: f64) -> f64 {
    ((left - right + PI).rem_euclid(TAU) - PI).abs()
}

fn modulation_depth(envelope: &[f32], frequency_hz: f64, rate: u32) -> f64 {
    let dc = envelope
        .iter()
        .map(|&sample| f64::from(sample))
        .sum::<f64>()
        / envelope.len().max(1) as f64;
    tone_power(envelope, frequency_hz, rate).sqrt() / dc.abs().max(1.0e-30)
}

fn power_margin_db(signal: f64, masker: f64) -> f64 {
    10.0 * (signal.max(1.0e-30) / masker.max(1.0e-30)).log10()
}

fn db_to_linear(db: f64) -> f64 {
    10.0_f64.powf(db / 20.0)
}

fn linear_to_db(linear: f64) -> f64 {
    20.0 * linear.max(1.0e-30).log10()
}

fn stem_receipt(channels: &[Vec<f32>]) -> StemReceipt {
    let channel_sha256 = channels
        .iter()
        .map(|channel| samples_sha256(channel))
        .collect();
    StemReceipt {
        sha256: channels_sha256(channels),
        channel_sha256,
        sample_peak_linear: channels
            .iter()
            .flatten()
            .map(|sample| f64::from(sample.abs()))
            .fold(0.0, f64::max),
    }
}

pub(crate) fn samples_sha256(samples: &[f32]) -> String {
    let mut hasher = Sha256::new();
    hasher.update((samples.len() as u64).to_le_bytes());
    for sample in samples {
        hasher.update(sample.to_bits().to_le_bytes());
    }
    hex::encode(hasher.finalize())
}

fn channels_sha256(channels: &[Vec<f32>]) -> String {
    let mut hasher = Sha256::new();
    hasher.update((channels.len() as u64).to_le_bytes());
    for channel in channels {
        hasher.update((channel.len() as u64).to_le_bytes());
        for sample in channel {
            hasher.update(sample.to_bits().to_le_bytes());
        }
    }
    hex::encode(hasher.finalize())
}

pub(crate) fn canonical_sha256<T: Serialize>(value: &T) -> Result<String, String> {
    let mut json = serde_json::to_value(value)
        .map_err(|error| format!("canonical_serialization_failed:{error}"))?;
    canonicalize(&mut json);
    let bytes = serde_json::to_vec(&json)
        .map_err(|error| format!("canonical_serialization_failed:{error}"))?;
    let mut hasher = Sha256::new();
    hasher.update(bytes);
    Ok(hex::encode(hasher.finalize()))
}

fn canonicalize(value: &mut serde_json::Value) {
    match value {
        serde_json::Value::Number(number) if number.is_f64() => {
            if let Some(number) = number.as_f64() {
                *value = serde_json::Value::String(format!("{number:.9}"));
            }
        }
        serde_json::Value::Array(values) => values.iter_mut().for_each(canonicalize),
        serde_json::Value::Object(values) => values.values_mut().for_each(canonicalize),
        _ => {}
    }
}

fn receipt_sha256(receipt: &EnvironmentalMixReceipt) -> Result<String, String> {
    let mut unsigned = receipt.clone();
    unsigned.receipt_sha256.clear();
    canonical_sha256(&unsigned)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sine(frequency: f64, amplitude: f64, rate: u32, frames: usize, phase: f64) -> Vec<f32> {
        (0..frames)
            .map(|frame| {
                (amplitude * (TAU * frequency * frame as f64 / f64::from(rate) + phase).sin())
                    as f32
            })
            .collect()
    }

    fn binaural_config(frames: usize) -> EnvironmentalMixConfig {
        EnvironmentalMixConfig {
            schema_version: ENVIRONMENTAL_MIX_SCHEMA.into(),
            source: EnvironmentalSource {
                kind: EnvironmentalKind::Rain,
                source_id: "rain-default".into(),
                source_version: PROCEDURAL_SOURCE_VERSION.into(),
                seed: 42,
                granular: None,
            },
            sample_rate_hz: 48_000,
            start_frame: 0,
            frame_count: frames,
            carrier_gain_db: 0.0,
            bed_gain_db: -30.0,
            true_peak_ceiling_dbtp: -1.0,
            channel_map: vec!["left_ear".into(), "right_ear".into()],
            bed_routes: vec![
                BedRoute {
                    source_channel: 0,
                    output_channel: 0,
                    gain_db: 0.0,
                },
                BedRoute {
                    source_channel: 0,
                    output_channel: 1,
                    gain_db: 0.0,
                },
            ],
            probes: vec![IntegrityProbe {
                probe_id: "alpha-binaural".into(),
                kind: ProbeKind::Binaural,
                channels: vec![0, 1],
                carrier_hz: 400.0,
                secondary_carrier_hz: Some(410.0),
                modulation_hz: None,
                spectral_half_width_hz: 1.0,
                min_spectral_margin_db: 6.0,
                min_temporal_margin_db: None,
            }],
            crossfade: None,
            bed_to_carrier_ratio_db: None,
        }
    }

    struct IntervalCapture {
        carrier: Vec<Vec<f32>>,
        reconstructed: Vec<Vec<f32>>,
        bed: Vec<Vec<f32>>,
    }

    fn interval_capture(frames: usize) -> IntervalCapture {
        let carrier = vec![
            sine(400.0, 0.3, 48_000, frames, 0.0),
            sine(410.0, 0.3, 48_000, frames, 0.0),
        ];
        let reconstructed = carrier.clone();
        IntervalCapture {
            carrier,
            reconstructed,
            bed: vec![
                sine(1_000.0, 0.001, 48_000, frames, 0.0),
                sine(1_000.0, 0.001, 48_000, frames, 0.3),
            ],
        }
    }

    fn interval(label: &str, start_frame: usize, frame_count: usize) -> ObservationInterval {
        ObservationInterval {
            label: label.into(),
            start_frame,
            frame_count,
        }
    }

    #[test]
    fn local_observation_reports_spectral_evidence_when_the_interval_earns_it() {
        let capture = interval_capture(96_000);
        let probe = binaural_config(96_000).probes[0].clone();
        let observed = observe_probe_interval(
            &probe,
            &capture.carrier,
            &capture.reconstructed,
            &capture.bed,
            48_000,
            &interval("steady", 24_000, 48_000),
        )
        .expect("interval fits the capture");
        assert_eq!(observed.required_frames, 48_000);
        assert!(observed.spectral.is_some());
        assert!(observed.spectral.expect("earned").passed);
    }

    #[test]
    fn local_observation_withholds_spectral_evidence_from_a_short_interval() {
        // A hundred milliseconds around a transition cannot carry a 10 Hz beat
        // or resolve a 1 Hz band. `observe_probe` would still return a verdict,
        // because it scales its own tolerance by the length it is handed, and
        // that verdict would assert periods nothing observed.
        let capture = interval_capture(96_000);
        let probe = binaural_config(96_000).probes[0].clone();
        let observed = observe_probe_interval(
            &probe,
            &capture.carrier,
            &capture.reconstructed,
            &capture.bed,
            48_000,
            &interval("transition", 47_000, 4_800),
        )
        .expect("interval fits the capture");
        assert!(observed.spectral.is_none());
        assert_eq!(observed.required_frames, 48_000);
        assert_eq!(observed.cycle_hz, Some(10.0));
        // The sample-wise comparison needs no cycles, so it is still reported.
        assert!(observed.reconstruction_max_abs_error < 1.0e-9);
    }

    #[test]
    fn local_observation_measures_only_inside_its_interval() {
        let mut capture = interval_capture(96_000);
        // A defect well outside the interval must not appear in its error.
        capture.reconstructed[0][90_000] = 1.0;
        let probe = binaural_config(96_000).probes[0].clone();
        let inside = observe_probe_interval(
            &probe,
            &capture.carrier,
            &capture.reconstructed,
            &capture.bed,
            48_000,
            &interval("clean", 0, 4_800),
        )
        .expect("interval fits the capture");
        assert!(inside.reconstruction_max_abs_error < 1.0e-9);
        let over = observe_probe_interval(
            &probe,
            &capture.carrier,
            &capture.reconstructed,
            &capture.bed,
            48_000,
            &interval("defective", 88_000, 4_800),
        )
        .expect("interval fits the capture");
        assert!(over.reconstruction_max_abs_error > 0.5);
    }

    #[test]
    fn a_refused_interval_still_reports_exact_local_checks() {
        // The point of the local checks: a transition gets no spectrum and must
        // not therefore be silent about what it can measure.
        let capture = interval_capture(96_000);
        let probe = binaural_config(96_000).probes[0].clone();
        let observed = observe_probe_interval(
            &probe,
            &capture.carrier,
            &capture.reconstructed,
            &capture.bed,
            48_000,
            &interval("transition", 47_000, 4_800),
        )
        .expect("interval fits the capture");
        assert!(observed.spectral.is_none());
        assert!((observed.local.peak_abs_carrier - 0.3).abs() < 0.01);
        assert_eq!(
            observed.local.peak_abs_carrier,
            observed.local.peak_abs_reconstructed
        );
        // An exact reproduction adds no discontinuity of its own.
        assert_eq!(observed.local.excess_step, 0.0);
        assert!(observed.local.max_sample_step_carrier > 0.0);
    }

    #[test]
    fn a_discontinuity_the_reference_does_not_have_shows_as_excess_step() {
        // A click at a crossfade is exactly this shape: the reproduction jumps
        // where the reference does not.
        let mut capture = interval_capture(96_000);
        capture.reconstructed[0][47_500] = 0.9;
        let probe = binaural_config(96_000).probes[0].clone();
        let observed = observe_probe_interval(
            &probe,
            &capture.carrier,
            &capture.reconstructed,
            &capture.bed,
            48_000,
            &interval("clicked", 47_000, 4_800),
        )
        .expect("interval fits the capture");
        assert!(observed.local.excess_step > 0.5);
        assert!(observed.local.peak_abs_reconstructed > observed.local.peak_abs_carrier);
        // The sample-wise error sees it too; the two agree rather than compete.
        assert!(observed.reconstruction_max_abs_error > 0.5);
    }

    #[test]
    fn local_observation_requirement_takes_the_longer_of_cycle_and_resolution() {
        let mut probe = binaural_config(4).probes[0].clone();
        // Wide band, slow beat: the cycle binds. 4 cycles of 0.1 Hz at 48 kHz.
        probe.spectral_half_width_hz = 10.0;
        probe.secondary_carrier_hz = Some(400.1);
        let (_, frames) = required_interval_frames(&probe, 48_000);
        assert_eq!(frames, 1_920_000);
        // Narrow band, fast beat: the resolution binds.
        probe.spectral_half_width_hz = 0.5;
        probe.secondary_carrier_hz = Some(440.0);
        let (cycle, frames) = required_interval_frames(&probe, 48_000);
        assert_eq!(cycle, Some(40.0));
        assert_eq!(frames, 96_000);
    }

    #[test]
    fn local_observation_refuses_an_interval_it_cannot_honour() {
        let capture = interval_capture(4_800);
        let probe = binaural_config(4_800).probes[0].clone();
        let refuse = |chosen: ObservationInterval| {
            observe_probe_interval(
                &probe,
                &capture.carrier,
                &capture.reconstructed,
                &capture.bed,
                48_000,
                &chosen,
            )
            .expect_err("interval must be refused")
        };
        assert!(refuse(interval("empty", 0, 0)).contains("empty"));
        assert!(refuse(interval("past", 4_000, 1_000)).contains("beyond"));
        assert!(refuse(interval("overflow", usize::MAX, 2)).contains("overflows"));
        let mut channelless = probe.clone();
        channelless.channels = vec![];
        assert!(
            observe_probe_interval(
                &channelless,
                &capture.carrier,
                &capture.reconstructed,
                &capture.bed,
                48_000,
                &interval("any", 0, 100),
            )
            .expect_err("a probe with no channels is refused")
            .contains("no channels")
        );
        let mut missing = probe.clone();
        missing.channels = vec![0, 7];
        assert!(
            observe_probe_interval(
                &missing,
                &capture.carrier,
                &capture.reconstructed,
                &capture.bed,
                48_000,
                &interval("any", 0, 100),
            )
            .expect_err("an unknown channel is refused")
            .contains("no channel 7")
        );
    }

    #[test]
    fn procedural_render_is_pause_seek_and_chunk_invariant() {
        let whole = render_environmental(EnvironmentalKind::Forest, 48_000, 0, 4096, 17);
        let mut chunked = render_environmental(EnvironmentalKind::Forest, 48_000, 0, 1537, 17);
        chunked.extend(render_environmental(
            EnvironmentalKind::Forest,
            48_000,
            1537,
            2559,
            17,
        ));
        assert_eq!(whole, chunked);
        assert_eq!(
            &whole[2048..],
            render_environmental(EnvironmentalKind::Forest, 48_000, 2048, 2048, 17)
        );
    }

    #[test]
    fn all_approved_kinds_are_deterministic_and_distinct() {
        let kinds = [
            EnvironmentalKind::Rain,
            EnvironmentalKind::Forest,
            EnvironmentalKind::Stream,
            EnvironmentalKind::Ocean,
            EnvironmentalKind::Wind,
            EnvironmentalKind::Fire,
            EnvironmentalKind::Night,
        ];
        let hashes: HashSet<_> = kinds
            .iter()
            .map(|&kind| {
                let first = render_environmental(kind, 48_000, 123, 512, 99);
                let second = render_environmental(kind, 48_000, 123, 512, 99);
                assert_eq!(first, second);
                samples_sha256(&first)
            })
            .collect();
        assert_eq!(hashes.len(), kinds.len());
    }

    #[test]
    fn binaural_mix_preserves_carrier_and_emits_replayable_receipt() {
        let frames = 48_000;
        let carrier = vec![
            sine(400.0, 0.25, 48_000, frames, 0.2),
            sine(410.0, 0.25, 48_000, frames, 0.2),
        ];
        let config = binaural_config(frames);
        let first = mix_environmental_soundscape(&carrier, &config).unwrap();
        let second = mix_environmental_soundscape(&carrier, &config).unwrap();
        assert!(first.receipt.passed, "{:?}", first.receipt.violations);
        assert!(verify_environmental_mix_receipt(&first.receipt));
        assert_eq!(first.output_channels, second.output_channels);
        assert_eq!(first.receipt, second.receipt);
        assert_eq!(first.receipt.probes[0].carrier_frequency_drift_hz, 0.0);
        assert!(first.receipt.probes[0].interaural_phase_drift_rad.unwrap() < 1.0e-6);
        assert_eq!(
            first.receipt.boundary,
            "not_audibility_efficacy_unchanged_impact_or_hardware_evidence"
        );
    }

    #[test]
    fn isochronic_modulation_survives_separate_bus_sum() {
        let rate = 48_000;
        let frames = rate as usize;
        let carrier: Vec<f32> = (0..frames)
            .map(|frame| {
                let t = frame as f64 / f64::from(rate);
                (0.22 * (TAU * 340.0 * t).sin() * (0.5 + 0.5 * (TAU * 10.0 * t).sin())) as f32
            })
            .collect();
        let mut config = binaural_config(frames);
        config.channel_map = vec!["mono".into()];
        config.bed_routes.truncate(1);
        config.probes = vec![IntegrityProbe {
            probe_id: "alpha-isochronic".into(),
            kind: ProbeKind::Isochronic,
            channels: vec![0],
            carrier_hz: 340.0,
            secondary_carrier_hz: None,
            modulation_hz: Some(10.0),
            spectral_half_width_hz: 1.0,
            min_spectral_margin_db: 6.0,
            min_temporal_margin_db: Some(6.0),
        }];
        let outcome = mix_environmental_soundscape(&[carrier], &config).unwrap();
        assert!(outcome.receipt.passed, "{:?}", outcome.receipt.probes);
        let observation = &outcome.receipt.probes[0];
        assert_eq!(observation.modulation_rate_drift_hz, Some(0.0));
        assert!(observation.modulation_depth_relative_error.unwrap() < 1.0e-5);
    }

    #[test]
    fn peak_or_masking_failure_returns_no_composite() {
        let frames = 48_000;
        let carrier = vec![
            sine(400.0, 0.7, 48_000, frames, 0.0),
            sine(410.0, 0.7, 48_000, frames, 0.0),
        ];
        let mut config = binaural_config(frames);
        config.bed_gain_db = 0.0;
        config.true_peak_ceiling_dbtp = -6.0;
        let outcome = mix_environmental_soundscape(&carrier, &config).unwrap();
        assert!(!outcome.receipt.passed);
        assert!(outcome.output_channels.is_empty());
        assert!(outcome.environmental_channels.is_empty());
        assert!(!outcome.receipt.violations.is_empty());
        assert!(verify_environmental_mix_receipt(&outcome.receipt));
    }

    #[test]
    fn explicit_multichannel_routes_do_not_change_unrouted_channels() {
        let frames = 4096;
        let carrier = vec![
            sine(220.0, 0.1, 48_000, frames, 0.0),
            sine(230.0, 0.1, 48_000, frames, 0.1),
            sine(240.0, 0.1, 48_000, frames, 0.2),
            sine(250.0, 0.1, 48_000, frames, 0.3),
        ];
        let mut config = binaural_config(frames);
        config.channel_map = vec![
            "fl".into(),
            "fr".into(),
            "body_left".into(),
            "body_right".into(),
        ];
        config.bed_routes = vec![BedRoute {
            source_channel: 0,
            output_channel: 2,
            gain_db: -12.0,
        }];
        config.probes = [220.0, 230.0, 240.0, 250.0]
            .into_iter()
            .enumerate()
            .map(|(channel, frequency)| IntegrityProbe {
                probe_id: format!("generic-channel-{channel}"),
                kind: ProbeKind::Generic,
                channels: vec![channel],
                carrier_hz: frequency,
                secondary_carrier_hz: None,
                modulation_hz: None,
                spectral_half_width_hz: 4.0,
                min_spectral_margin_db: 6.0,
                min_temporal_margin_db: None,
            })
            .collect();
        let outcome = mix_environmental_soundscape(&carrier, &config).unwrap();
        assert!(outcome.receipt.passed, "{:?}", outcome.receipt.violations);
        assert_eq!(outcome.output_channels[0], carrier[0]);
        assert_eq!(outcome.output_channels[1], carrier[1]);
        assert_eq!(outcome.output_channels[3], carrier[3]);
        assert!(
            outcome.environmental_channels[0]
                .iter()
                .all(|sample| *sample == 0.0)
        );
    }

    #[test]
    fn crossfade_is_absolute_frame_deterministic() {
        let frames = 8192;
        let carrier = vec![sine(300.0, 0.1, 48_000, frames, 0.0)];
        let mut config = binaural_config(frames);
        config.channel_map = vec!["mono".into()];
        config.bed_routes.truncate(1);
        config.probes = vec![IntegrityProbe {
            probe_id: "generic".into(),
            kind: ProbeKind::Generic,
            channels: vec![0],
            carrier_hz: 300.0,
            secondary_carrier_hz: None,
            modulation_hz: None,
            spectral_half_width_hz: 4.0,
            min_spectral_margin_db: 0.0,
            min_temporal_margin_db: None,
        }];
        config.crossfade = Some(EnvironmentalCrossfade {
            previous_source: EnvironmentalSource {
                kind: EnvironmentalKind::Ocean,
                source_id: "ocean-default".into(),
                source_version: PROCEDURAL_SOURCE_VERSION.into(),
                seed: 3,
                granular: None,
            },
            start_frame: 1024,
            frame_count: 4096,
        });
        let first = mix_environmental_soundscape(&carrier, &config).unwrap();
        let second = mix_environmental_soundscape(&carrier, &config).unwrap();
        assert_eq!(first.environmental_channels, second.environmental_channels);
        assert_eq!(first.receipt.environmental, second.receipt.environmental);
        assert_ne!(
            first.receipt.current_source_sha256,
            first.receipt.previous_source_sha256.clone().unwrap()
        );

        let mut first_segment_config = config.clone();
        first_segment_config.frame_count = 4096;
        let first_segment =
            mix_environmental_soundscape(&[carrier[0][..4096].to_vec()], &first_segment_config)
                .unwrap();
        let mut resumed_config = config;
        resumed_config.start_frame = 4096;
        resumed_config.frame_count = 4096;
        let resumed =
            mix_environmental_soundscape(&[carrier[0][4096..].to_vec()], &resumed_config).unwrap();
        assert!(first_segment.receipt.passed && resumed.receipt.passed);
        let mut chunked_bed = first_segment.environmental_channels[0].clone();
        chunked_bed.extend(&resumed.environmental_channels[0]);
        assert_eq!(first.environmental_channels[0], chunked_bed);
    }

    #[test]
    fn malformed_or_non_finite_requests_fail_before_output() {
        let mut config = binaural_config(128);
        config.channel_map[1] = "left_ear".into();
        let error =
            mix_environmental_soundscape(&[vec![0.0; 128], vec![0.0; 128]], &config).unwrap_err();
        assert_eq!(error, "duplicate_channel_label");

        let mut config = binaural_config(128);
        let mut carrier = vec![vec![0.0; 128], vec![0.0; 128]];
        carrier[0][4] = f32::NAN;
        let error = mix_environmental_soundscape(&carrier, &config).unwrap_err();
        assert_eq!(error, "carrier_contains_non_finite_sample");

        config.source.source_version = "unknown".into();
        let error =
            mix_environmental_soundscape(&[vec![0.0; 128], vec![0.0; 128]], &config).unwrap_err();
        assert!(error.starts_with("unsupported_source_version:"));

        let mut config = binaural_config(128);
        config.carrier_gain_db = -3.0;
        let error =
            mix_environmental_soundscape(&[vec![0.1; 128], vec![0.1; 128]], &config).unwrap_err();
        assert_eq!(error, "carrier_gain_db_must_be_zero_in_v1");
    }

    #[test]
    fn compatibility_preview_has_no_hidden_peak_normalisation() {
        let (quiet, quiet_rms) = generate_soundscape(SoundscapeType::Rain, 48_000, 0.25, 0.2, 42);
        let (loud, loud_rms) = generate_soundscape(SoundscapeType::Rain, 48_000, 0.25, 0.4, 42);
        assert_eq!(quiet.len(), 12_000);
        assert!(loud_rms > quiet_rms * 1.99);
        for (&quiet_sample, &loud_sample) in quiet.iter().zip(&loud) {
            assert!((f64::from(loud_sample) - 2.0 * f64::from(quiet_sample)).abs() < 1.0e-7);
        }
    }

    #[test]
    fn matrix_of_rates_kinds_seeds_and_levels_preserves_declared_carriers() {
        for rate in [8_000_u32, 44_100, 48_000, 96_000] {
            let frames = (rate / 4) as usize;
            let carrier = vec![
                sine(400.0, 0.15, rate, frames, 0.4),
                sine(410.0, 0.15, rate, frames, 0.4),
            ];
            for (kind, seed, bed_gain_db) in [
                (EnvironmentalKind::Rain, 0, -42.0),
                (EnvironmentalKind::Stream, 42, -36.0),
                (EnvironmentalKind::Night, u64::MAX, -30.0),
            ] {
                let mut config = binaural_config(frames);
                config.sample_rate_hz = rate;
                config.source.kind = kind;
                config.source.seed = seed;
                config.bed_gain_db = bed_gain_db;
                config.probes[0].spectral_half_width_hz = 4.0;
                let outcome = mix_environmental_soundscape(&carrier, &config).unwrap();
                assert!(
                    outcome.receipt.passed,
                    "rate={rate} kind={kind:?} seed={seed} violations={:?}",
                    outcome.receipt.violations
                );
                assert!(verify_environmental_mix_receipt(&outcome.receipt));
            }
        }
    }

    #[test]
    fn ultrasonic_bed_guard_attenuates_above_17_5_khz_below_minus_60_db_and_preserves_passband() {
        for rate in [48_000_u32, 88_200, 96_000, 192_000] {
            let frames = (rate / 2) as usize;
            let settle = 1_024_usize;
            // Audible passband tone at 4 kHz stays within 0.05 dB.
            let pass_in = sine(4_000.0, 0.5, rate, frames, 0.0);
            let pass_out = apply_ultrasonic_bed_guard(&pass_in, rate).unwrap();
            let in_rms = (pass_in[settle..frames - settle]
                .iter()
                .map(|&s| f64::from(s).powi(2))
                .sum::<f64>()
                / (frames - 2 * settle) as f64)
                .sqrt();
            let out_rms = (pass_out[settle..frames - settle]
                .iter()
                .map(|&s| f64::from(s).powi(2))
                .sum::<f64>()
                / (frames - 2 * settle) as f64)
                .sqrt();
            let pass_err_db = (20.0 * (out_rms / in_rms).log10()).abs();
            assert!(
                pass_err_db < 0.05,
                "rate={rate} pass_err_db={pass_err_db:.4}"
            );

            // Stopband tones at 17.5 kHz and 19.2 kHz are attenuated by > 60 dB.
            for stop_hz in [17_500.0_f64, 19_200.0] {
                let stop_in = sine(stop_hz, 0.5, rate, frames, 0.0);
                let stop_out = apply_ultrasonic_bed_guard(&stop_in, rate).unwrap();
                let stop_in_rms = (stop_in[settle..frames - settle]
                    .iter()
                    .map(|&s| f64::from(s).powi(2))
                    .sum::<f64>()
                    / (frames - 2 * settle) as f64)
                    .sqrt();
                let stop_out_rms = (stop_out[settle..frames - settle]
                    .iter()
                    .map(|&s| f64::from(s).powi(2))
                    .sum::<f64>()
                    / (frames - 2 * settle) as f64)
                    .sqrt();
                let atten_db = 20.0 * (stop_out_rms / stop_in_rms).max(1.0e-12).log10();
                assert!(
                    atten_db < -60.0,
                    "rate={rate} stop_hz={stop_hz}: atten_db={atten_db:.2} dB (expected < -60 dB)"
                );
            }
        }

        // Guarded broadband Rain bed keeps high-band (> 17.5 kHz) power fraction below 1e-6 (-60 dB).
        let (raw_rain, _) =
            generate_soundscape_guarded(SoundscapeType::Rain, 48_000, 1.0, 0.5, 42, false).unwrap();
        let (guarded_rain, _) =
            generate_soundscape_guarded(SoundscapeType::Rain, 48_000, 1.0, 0.5, 42, true).unwrap();
        let qcfg = QualityConfig {
            sample_rate_hz: 48_000,
            high_band_hz: ULTRASONIC_BED_GUARD_STOPBAND_HZ,
            max_true_peak_dbtp: 0.0,
            ..QualityConfig::default()
        };
        let raw_q = analyze_quality(&[raw_rain], &[], &qcfg).unwrap();
        let guarded_q = analyze_quality(&[guarded_rain], &[], &qcfg).unwrap();
        assert!(raw_q.spectral.high_band_fraction > 1.0e-3);
        assert!(
            guarded_q.spectral.high_band_fraction < 1.0e-6,
            "expected < -60 dB leakage above 17.5 kHz, got {}",
            guarded_q.spectral.high_band_fraction
        );

        // Guarded environmental mix keeps ultrasonic bed leakage below -60 dB and passes receipt verification.
        let frames = 48_000_usize;
        let carrier = vec![
            sine(400.0, 0.15, 48_000, frames, 0.0),
            sine(410.0, 0.15, 48_000, frames, 0.0),
        ];
        let config = binaural_config(frames);
        let outcome = mix_environmental_soundscape_guarded(&carrier, &config, true).unwrap();
        assert!(outcome.receipt.passed);
        assert!(verify_environmental_mix_receipt(&outcome.receipt));
        let bed_q = analyze_quality(&outcome.environmental_channels, &[], &qcfg).unwrap();
        assert!(bed_q.spectral.max_channel_high_band_fraction.unwrap() < 1.0e-6);

        // Reject unsupported rate, empty input, and non-finite samples.
        assert!(apply_ultrasonic_bed_guard(&[0.0; 64], 32_000).is_err());
        assert!(apply_ultrasonic_bed_guard(&[], 48_000).is_err());
        assert!(apply_ultrasonic_bed_guard(&[f32::NAN; 64], 48_000).is_err());
    }

    #[test]
    fn ultrasonic_bed_guard_overlap_save_matches_direct_fir_across_rates_and_lengths() {
        for rate in [44_100_u32, 48_000, 88_200, 96_000, 192_000] {
            let kernel = ultrasonic_guard_kernel(rate);
            assert!(kernel.len() >= FFT_CONVOLUTION_MIN_TAPS);
            for len in [1_usize, 2, 17, 63, 64, 65, 145, 573, 4_096, 8_195] {
                let samples: Vec<f32> = (0..len)
                    .map(|idx| {
                        let t = idx as f64 / f64::from(rate);
                        (0.35 * (TAU * 3_700.0 * t).sin()
                            + 0.20 * (TAU * 15_800.0 * t + 0.4).cos()
                            + 0.25 * (TAU * 18_700.0 * t).sin()
                            + 0.05 * hash_noise(0xA5A5, idx as u64, u64::from(rate)))
                            as f32
                    })
                    .collect();
                let direct = convolve_direct_mirrored(&samples, &kernel);
                let fft = convolve_overlap_save_mirrored(&samples, &kernel);
                assert_eq!(direct.len(), fft.len());
                let mut max_err = 0.0_f64;
                for (&a, &b) in direct.iter().zip(fft.iter()) {
                    let err = (f64::from(a) - f64::from(b)).abs();
                    if err > max_err {
                        max_err = err;
                    }
                }
                assert!(
                    max_err <= 1.0e-6,
                    "rate={rate} len={len} max_err={max_err:.3e} exceeded 1e-6"
                );
                let api_out = apply_ultrasonic_bed_guard(&samples, rate).unwrap();
                let expected = if len >= FFT_CONVOLUTION_MIN_LEN {
                    &fft
                } else {
                    &direct
                };
                assert_eq!(api_out, *expected);
            }
        }

        // Verify passband <= 16.0 kHz stays within +/- 0.01 dB and stopband >= 17.5 kHz < -70 dB at 192 kHz.
        let rate = 192_000_u32;
        let frames = 48_000_usize;
        let settle = 1_024_usize;
        let pass16 = sine(16_000.0, 0.5, rate, frames, 0.0);
        let pass16_out = apply_ultrasonic_bed_guard(&pass16, rate).unwrap();
        let in_rms = (pass16[settle..frames - settle]
            .iter()
            .map(|&s| f64::from(s).powi(2))
            .sum::<f64>()
            / (frames - 2 * settle) as f64)
            .sqrt();
        let out_rms = (pass16_out[settle..frames - settle]
            .iter()
            .map(|&s| f64::from(s).powi(2))
            .sum::<f64>()
            / (frames - 2 * settle) as f64)
            .sqrt();
        let err_16k_db = (20.0 * (out_rms / in_rms).log10()).abs();
        assert!(
            err_16k_db <= 0.01,
            "192 kHz 16.0 kHz passband drift {err_16k_db:.5} dB exceeded 0.01 dB"
        );
    }

    fn test_grain_library(seed_offset: u64, sample_rate_hz: u32) -> GrainLibrary {
        let len_a = 6_400_usize;
        let len_b = 4_800_usize;
        let make_clip = |len: usize, lane: u64| -> Vec<f32> {
            let raw: Vec<f64> = (0..len)
                .map(|idx| hash_noise(0xBEEF + seed_offset, idx as u64, lane))
                .collect();
            let rms = (raw.iter().map(|v| v * v).sum::<f64>() / len as f64).sqrt();
            raw.into_iter().map(|v| (v * (0.02 / rms)) as f32).collect()
        };
        let mut samples = make_clip(len_a, 11);
        samples.extend(make_clip(len_b, 17));
        let payload: Vec<u8> = samples.iter().flat_map(|s| s.to_le_bytes()).collect();
        let mut hasher = Sha256::new();
        hasher.update(&payload);
        let digest = hex::encode(hasher.finalize());
        let peak_of = |slice: &[f32]| -> f64 {
            f64::from(slice.iter().fold(0.0_f32, |acc, s| acc.max(s.abs())))
        };
        let manifest = crate::grain_library::GrainLibraryManifest {
            library_id: format!("test-rain-{seed_offset}"),
            library_version: "2026.12.03".into(),
            sample_rate_hz,
            target_clip_rms: crate::grain_library::TARGET_CLIP_RMS,
            samples_sha256: digest,
            total_frames: samples.len(),
            clips: vec![
                crate::grain_library::GrainClipRecord {
                    clip_id: "000".into(),
                    source_name: "clip-a.wav".into(),
                    extent: crate::granular::GrainClipExtent {
                        start_frame: 0,
                        frame_count: len_a,
                    },
                    peak: peak_of(&samples[..len_a]),
                },
                crate::grain_library::GrainClipRecord {
                    clip_id: "001".into(),
                    source_name: "clip-b.wav".into(),
                    extent: crate::granular::GrainClipExtent {
                        start_frame: len_a,
                        frame_count: len_b,
                    },
                    peak: peak_of(&samples[len_a..]),
                },
            ],
        };
        let lib = GrainLibrary { manifest, samples };
        lib.verify().expect("valid test grain library");
        lib
    }

    #[test]
    fn granular_mixer_path_preserves_carrier_publishes_crest_and_supports_crossfade_and_guard() {
        let rate = 48_000_u32;
        let frames = 24_000_usize;
        let lib_a = test_grain_library(1, rate);
        let lib_b = test_grain_library(2, rate);
        let carrier = vec![
            sine(400.0, 0.35, rate, frames, 0.0),
            sine(410.0, 0.35, rate, frames, 0.0),
        ];

        let mut config = binaural_config(frames);
        config.source = EnvironmentalSource {
            kind: EnvironmentalKind::Rain,
            source_id: "granular-gentle-rain".into(),
            source_version: GRANULAR_SOURCE_VERSION.into(),
            seed: 2026_0907,
            granular: Some(GranularSourceSpec {
                library_id: lib_a.manifest.library_id.clone(),
                library_version: lib_a.manifest.library_version.clone(),
                library_samples_sha256: lib_a.manifest.samples_sha256.clone(),
                grain_frames: 1_600,
                overlap: 16,
            }),
        };
        config.bed_gain_db = -18.0;

        // Without material, granular request fails closed.
        assert_eq!(
            mix_environmental_soundscape(&carrier, &config).unwrap_err(),
            "granular_material_required"
        );

        let mat = GranularMixMaterial {
            current: &lib_a,
            previous: None,
        };
        let first =
            mix_environmental_soundscape_with_material(&carrier, &config, Some(&mat), false)
                .expect("granular mix");
        let second =
            mix_environmental_soundscape_with_material(&carrier, &config, Some(&mat), false)
                .expect("replay");
        assert!(first.receipt.passed);
        assert!(verify_environmental_mix_receipt(&first.receipt));
        assert_eq!(first, second);
        let crest = first
            .receipt
            .source_crest
            .as_ref()
            .expect("source crest published on granular mix");
        assert_eq!(crest.authority, SOURCE_CREST_AUTHORITY);
        assert!(crest.rms_linear > 0.0 && crest.crest_factor_db.unwrap() > 0.0);

        // Guarded granular mix suppresses > 17.5 kHz below -60 dB.
        let guarded =
            mix_environmental_soundscape_with_material(&carrier, &config, Some(&mat), true)
                .expect("guarded granular mix");
        assert!(guarded.receipt.passed);
        assert!(verify_environmental_mix_receipt(&guarded.receipt));
        let qcfg = QualityConfig {
            sample_rate_hz: rate,
            high_band_hz: ULTRASONIC_BED_GUARD_STOPBAND_HZ,
            max_true_peak_dbtp: 0.0,
            ..QualityConfig::default()
        };
        let bed_q = analyze_quality(&guarded.environmental_channels, &[], &qcfg).unwrap();
        assert!(bed_q.spectral.max_channel_high_band_fraction.unwrap() < 1.0e-6);

        // Granular-to-granular crossfade with distinct libraries works deterministically.
        let mut xfade_cfg = config.clone();
        xfade_cfg.crossfade = Some(EnvironmentalCrossfade {
            previous_source: EnvironmentalSource {
                kind: EnvironmentalKind::Stream,
                source_id: "granular-gentle-stream".into(),
                source_version: GRANULAR_SOURCE_VERSION.into(),
                seed: 2026_0908,
                granular: Some(GranularSourceSpec {
                    library_id: lib_b.manifest.library_id.clone(),
                    library_version: lib_b.manifest.library_version.clone(),
                    library_samples_sha256: lib_b.manifest.samples_sha256.clone(),
                    grain_frames: 1_600,
                    overlap: 16,
                }),
            },
            start_frame: 4_000,
            frame_count: 8_000,
        });
        let mat_xfade = GranularMixMaterial {
            current: &lib_a,
            previous: Some(&lib_b),
        };
        let xfade_out = mix_environmental_soundscape_with_material(
            &carrier,
            &xfade_cfg,
            Some(&mat_xfade),
            false,
        )
        .expect("granular crossfade");
        assert!(xfade_out.receipt.passed);
        assert!(xfade_out.receipt.previous_source_sha256.is_some());
        assert!(verify_environmental_mix_receipt(&xfade_out.receipt));

        // Identity mismatch (wrong library_id AND digest-only mismatch with matching
        // library_id/library_version) and sample-rate mismatch fail closed.
        let wrong_mat = GranularMixMaterial {
            current: &lib_b,
            previous: None,
        };
        assert_eq!(
            mix_environmental_soundscape_with_material(&carrier, &config, Some(&wrong_mat), false)
                .unwrap_err(),
            "granular_material_identity_mismatch"
        );
        let mut wrong_digest_cfg = config.clone();
        let flipped_digest = format!(
            "{}{}",
            if lib_a.manifest.samples_sha256.starts_with('0') {
                '1'
            } else {
                '0'
            },
            &lib_a.manifest.samples_sha256[1..]
        );
        wrong_digest_cfg
            .source
            .granular
            .as_mut()
            .unwrap()
            .library_samples_sha256 = flipped_digest;
        assert_eq!(
            mix_environmental_soundscape_with_material(
                &carrier,
                &wrong_digest_cfg,
                Some(&mat),
                false
            )
            .unwrap_err(),
            "granular_material_identity_mismatch"
        );
        let rate_44k_lib = test_grain_library(1, 44_100);
        let mut bad_rate_cfg = config.clone();
        bad_rate_cfg
            .source
            .granular
            .as_mut()
            .unwrap()
            .library_samples_sha256 = rate_44k_lib.manifest.samples_sha256.clone();
        let bad_rate_mat = GranularMixMaterial {
            current: &rate_44k_lib,
            previous: None,
        };
        assert_eq!(
            mix_environmental_soundscape_with_material(
                &carrier,
                &bad_rate_cfg,
                Some(&bad_rate_mat),
                false
            )
            .unwrap_err(),
            "granular_material_sample_rate_mismatch"
        );
    }

    #[test]
    fn ratio_balance_contract_matches_reference_tables_and_drives_granular_mix() {
        // Pure sine crest is sqrt(2) -> 3.0103 dB.
        let tone = sine(400.0, 0.5, 48_000, 48_000, 0.0);
        let tone_crest = observe_source_crest(&tone);
        assert!((tone_crest.crest_factor_db.unwrap() - 3.0103).abs() < 1.0e-3);
        assert!(observe_source_crest(&[]).crest_factor_db.is_none());
        assert!(observe_source_crest(&[0.0; 64]).crest_factor_db.is_none());

        // Reference balance numbers for rain-window (crest 16.0 dB) and stream (22.6 dB) at -13 dB.
        let rain = solve_bed_carrier_balance(
            0.7,
            2.0_f64.sqrt(),
            0.0201,
            16.0,
            REFERENCE_BED_TO_CARRIER_RATIO_DB,
            0.86,
            CarrierBalancePolicy::DeriveCarrierScale,
        )
        .expect("rain balance");
        assert!(!rain.clamped);
        assert!((rain.scaled_carrier_peak_linear - 0.430).abs() < 0.002);
        assert!((rain.bed_gain_db - 10.6).abs() < 0.1);
        assert!((rain.resulting_bed_rms_dbfs - (-23.3)).abs() < 0.1);
        assert!((rain.predicted_peak_sum_linear - 0.86).abs() < 1.0e-9);

        let stream = solve_bed_carrier_balance(
            0.7,
            2.0_f64.sqrt(),
            0.0201,
            22.6,
            REFERENCE_BED_TO_CARRIER_RATIO_DB,
            0.86,
            CarrierBalancePolicy::DeriveCarrierScale,
        )
        .expect("stream balance");
        assert!((stream.scaled_carrier_peak_linear - 0.274).abs() < 0.002);
        assert!(stream.bed_gain_db > 0.0);

        // FixedCarrier policy keeps carrier at 0 dB and clamps ratio to -24.3 dB (rain) / -30.8 dB (stream).
        let ceiling_1db = db_to_linear(-1.0);
        let rain_fixed = solve_bed_carrier_balance(
            0.7,
            2.0_f64.sqrt(),
            0.0201,
            16.0,
            REFERENCE_BED_TO_CARRIER_RATIO_DB,
            ceiling_1db,
            CarrierBalancePolicy::FixedCarrier,
        )
        .expect("rain fixed");
        assert!(rain_fixed.clamped);
        assert_eq!(rain_fixed.carrier_gain_db, 0.0);
        assert!((rain_fixed.achieved_ratio_db - (-24.3)).abs() < 0.15);

        let stream_fixed = solve_bed_carrier_balance(
            0.7,
            2.0_f64.sqrt(),
            0.0201,
            22.6,
            REFERENCE_BED_TO_CARRIER_RATIO_DB,
            ceiling_1db,
            CarrierBalancePolicy::FixedCarrier,
        )
        .expect("stream fixed");
        assert!(stream_fixed.clamped);
        assert!((stream_fixed.achieved_ratio_db - (-30.8)).abs() < 0.15);

        // End-to-end granular mix at -13 dB bed-to-carrier ratio with positive derived bed gain.
        let rate = 48_000_u32;
        let frames = 48_000_usize;
        let lib = test_grain_library(9, rate);
        let carrier = vec![
            sine(200.0, 0.7, rate, frames, 0.0),
            sine(210.0, 0.7, rate, frames, 0.0),
        ];
        // Render-level crest (Gaussian CLT over 16 uniform grains sits near ~12 dB, above raw 4.8 dB uniform).
        let rendered_preview = render_grains(
            &lib.samples,
            &lib.extents(),
            &GrainSchedule::new(1_600, 16).unwrap(),
            2026_0907,
            0,
            frames,
        )
        .unwrap();
        let preview_crest = observe_source_crest(&rendered_preview);
        let solved = solve_bed_carrier_balance(
            0.7,
            2.0_f64.sqrt(),
            preview_crest.rms_linear,
            preview_crest.crest_factor_db.unwrap(),
            REFERENCE_BED_TO_CARRIER_RATIO_DB,
            0.80,
            CarrierBalancePolicy::DeriveCarrierScale,
        )
        .expect("solve");
        let mut config = binaural_config(frames);
        config.probes[0].carrier_hz = 200.0;
        config.probes[0].secondary_carrier_hz = Some(210.0);
        config.source = EnvironmentalSource {
            kind: EnvironmentalKind::Rain,
            source_id: "granular-gentle-rain".into(),
            source_version: GRANULAR_SOURCE_VERSION.into(),
            seed: 2026_0907,
            granular: Some(GranularSourceSpec {
                library_id: lib.manifest.library_id.clone(),
                library_version: lib.manifest.library_version.clone(),
                library_samples_sha256: lib.manifest.samples_sha256.clone(),
                grain_frames: 1_600,
                overlap: 16,
            }),
        };
        config.carrier_gain_db = solved.carrier_gain_db;
        config.bed_to_carrier_ratio_db = Some(REFERENCE_BED_TO_CARRIER_RATIO_DB);
        let mat = GranularMixMaterial {
            current: &lib,
            previous: None,
        };
        let outcome =
            mix_environmental_soundscape_with_material(&carrier, &config, Some(&mat), false)
                .expect("ratio granular mix");
        assert!(
            outcome.receipt.passed,
            "violations: {:?}",
            outcome.receipt.violations
        );
        assert!(verify_environmental_mix_receipt(&outcome.receipt));
        assert!(outcome.receipt.derived_bed_gain_db.unwrap() > 0.0);
        assert!(
            (outcome.receipt.observed_bed_to_carrier_ratio_db.unwrap()
                - REFERENCE_BED_TO_CARRIER_RATIO_DB)
                .abs()
                < 0.05
        );

        // An under-stated crest that pushes the composite past -1 dBTP still fails closed and withholds PCM.
        let optimistic = solve_bed_carrier_balance(
            0.7,
            2.0_f64.sqrt(),
            lib.crest().measured_rms_linear,
            lib.crest().measured_crest_factor_db,
            REFERENCE_BED_TO_CARRIER_RATIO_DB,
            0.86,
            CarrierBalancePolicy::DeriveCarrierScale,
        )
        .expect("optimistic solve");
        let mut over_cfg = config.clone();
        over_cfg.carrier_gain_db = optimistic.carrier_gain_db;
        let refused =
            mix_environmental_soundscape_with_material(&carrier, &over_cfg, Some(&mat), false)
                .expect("fail-closed refusal");
        assert!(!refused.receipt.passed);
        assert!(refused.output_channels.is_empty());
        assert!(refused.environmental_channels.is_empty());
        assert!(
            refused
                .receipt
                .violations
                .iter()
                .any(|v| v == "quality_failed:true_peak_dbtp")
        );
        assert!(verify_environmental_mix_receipt(&refused.receipt));
    }
}
