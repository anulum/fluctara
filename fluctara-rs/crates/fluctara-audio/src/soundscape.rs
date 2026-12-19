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

mod balance;
mod probes;
mod validation;

use crate::convolution_ir::convolve_mirrored;
pub use balance::{observe_source_crest, solve_bed_carrier_balance};
use probes::observe_probe;
pub use probes::{
    LocalProbeObservation, LocalSignalChecks, MIN_OBSERVED_CYCLES, ObservationInterval,
    observe_probe_interval,
};
use std::f64::consts::{FRAC_PI_2, PI, TAU};
use validation::validate_mix_request;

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

const MIN_GAIN_DB: f64 = -120.0;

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
    Ok(convolve_mirrored(samples, &kernel))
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
mod tests;
